"""Atomic package publication using an isolated DB and intercepted HTTP."""
import json
from dataclasses import asdict

import httpx
import pytest
from schulpilot import private_pilot_package_calls as ledger
from schulpilot import private_pilot_package_dispatch as dispatch
from schulpilot import private_pilot_package_selection as selection
from schulpilot import private_pilot_package_worker as private
from schulpilot import providers, worker
from schulpilot.db import (
    DB,
    Child,
    Job,
    LearningUnit,
    Material,
    PrivatePilotCall,
    PrivatePilotGrant,
    ProviderConfig,
    SchoolDay,
    Usage,
    now,
)
from schulpilot.model_routing import job_config
from schulpilot.private_pilot_decision import MathPackageDecision
from schulpilot.private_pilot_package_source import PackageBinding, PackageSource, ScopedPackage
from schulpilot.private_pilot_policy import Scope
from schulpilot.private_pilot_route import package_route
from schulpilot.subject_registry import identity
from sqlalchemy import select
from test_package_mixed_fraction_evidence import OCR_EXAMPLES
from test_package_mixed_fraction_wire import INTRO
from test_package_parts_worker import preparation
from test_school_preparation_parts import make_day


@pytest.mark.parametrize("fault", [None, "stop_after_http", "expiry_at_commit"])
def test_worker_publishes_only_inside_the_response_transaction(api, household, monkeypatch, fault):
    day_id = make_day(household, count=1)
    with DB.begin() as db:
        child = db.get(Child, household[1]["id"])
        math = identity("mathematik")
        child.preferences = {**child.preferences, "subject_question_counts": {math: 5}}
        page = db.scalar(select(Material).where(Material.school_day_id == day_id))
        page.subject, page.subject_id, page.topic = "Mathematik", math, "Gemischte Zahlen"
        page.content = OCR_EXAMPLES.replace("Unechte Brüche als gemischte Zahlen", "GEMISCHTE ZAHLEN")
        cfg = db.get(ProviderConfig, 1)
        cfg.routing_policy = {**cfg.routing_policy, "economy_mode": True}
        cfg.openrouter_free_only = False
    preparation(api, day_id, "private-mixed-math-worker")
    with DB() as db:
        job_id = worker.claim(db)
    with DB.begin() as db:
        job = db.get(Job, job_id)
        child = db.get(Child, job.child_id)
        day = db.get(SchoolDay, day_id)
        cfg = db.get(ProviderConfig, 1)
        prepared = job_config(db, job)
        route = package_route(prepared, cfg)
        assert route is not None, prepared.model
        expires = int(now()) + 600
        terms = Scope(expires - 1200, expires, 3, 100_000)
        source = PackageSource(child.id, day.id, day.preparation["run_id"], job.payload["material_id"],
                               job.payload["material_revision"], "a"*64, "b"*32, "c"*32, "d"*32, "e"*64)
        scope = ScopedPackage(PackageBinding(child.family_id, job.id, job.payload["package_plan_digest"], source), terms)
        decision = MathPackageDecision(child.family_id, child.id, day.preparation["user_id"],
                                       terms.starts, terms.ends, terms.call_limit, terms.budget_micros,
                                       "1"*64, "2"*64, "3"*64, route.digest)
        grant_fields = {key: getattr(decision, key) for key in
                        ("family_id", "child_id", "owner_user_id", "starts", "ends", "call_limit", "budget_micros")}
        db.add(PrivatePilotGrant(**grant_fields, decision_digest=decision.digest()))
        db.flush()
        db.add_all([PrivatePilotCall(job_id=photo_id, family_id=child.family_id, purpose=purpose,
                                   charged_micros=50, claimed_at=int(now()) - delay)
                    for photo_id, purpose, delay in (
                        (source.first_job_id, "notebook_first_read", 2),
                        (source.countercheck_job_id, "notebook_countercheck", 1),
                    )])

    def allowed(db, fid, cid, *, finished=False):
        grant = db.get(PrivatePilotGrant, fid, populate_existing=True)
        return bool(fid == scope.binding.family_id and cid == source.child_id and grant is not None
                    and grant.stopped_at is None and (not finished or fault != "expiry_at_commit"))

    def scoped(db, received_id, *, current=None):
        # The independently tested OCR proof is replaced with this exact
        # fixture so this test isolates the real result transaction, not OCR.
        return scope if received_id == job_id and allowed(db, scope.binding.family_id, source.child_id) else None

    monkeypatch.setattr(selection, "package_scope", scoped)
    monkeypatch.setattr(dispatch, "package_scope", scoped)
    monkeypatch.setattr(ledger, "package_scope", scoped)
    monkeypatch.setattr(private, "current_scope", lambda db, fid, cid, purpose:
                        terms if purpose == "notebook_package" and allowed(db, fid, cid, finished=True) else None)
    monkeypatch.setattr(private, "operator_record", lambda: json.dumps({"version": 2, **asdict(decision)}).encode())
    calls = []
    actual_client = httpx.Client

    def handle(request):
        body = json.loads(request.content)
        assert body["model"] == prepared.model
        assert set(json.loads(body["messages"][1]["content"][0]["text"])) == {"thema", "stufe", "methode"}
        with DB.begin() as db:
            assert db.get(PrivatePilotCall, job_id).charged_micros == route.reserve_micros
            assert not db.get(SchoolDay, day_id).preparation.get("package_outputs")
            if fault == "stop_after_http":
                db.get(PrivatePilotGrant, scope.binding.family_id).stopped_at = int(now())
        calls.append(body)
        return httpx.Response(200, json={
            "id": "gen-synthetic-math", "provider": "Azure", "model": prepared.model,
            "choices": [{"finish_reason": "stop", "message": {"content": json.dumps({"introduction": INTRO})}}],
            "usage": {"prompt_tokens": 112, "completion_tokens": 20, "cost": 0.000123},
        })

    monkeypatch.setattr(providers, "external_allowed", lambda *a, **kw: None)
    monkeypatch.setattr(providers, "decrypt", lambda _: "synthetic-no-network-key")
    monkeypatch.setattr(providers.httpx, "Client", lambda **kw: actual_client(transport=httpx.MockTransport(handle)))
    worker.process(job_id)
    with DB() as db:
        job = db.get(Job, job_id)
        usage = db.scalar(select(Usage).where(Usage.job_id == job_id))
        state = db.get(SchoolDay, day_id).preparation
        units = list(db.scalars(select(LearningUnit).where(LearningUnit.school_day_id == day_id)))
        assert len(calls) == 1, (job.status, job.error_code, job.error)
        assert not state.get("package_outputs") and not state.get("auto_rounds")
        assert usage.cost_micros == 123 and usage.settlement_version == 1
        if fault is None:
            assert job.status == usage.status == "completed", (job.error_code, job.error)
            assert state["status"] == "ready" and len(units) == 1
            assert len(units[0].questions) == 5 and job.result["unit_ids"] == [units[0].id]
        else:
            assert job.status == "failed" and usage.status == "failed_billed", (job.error_code, job.error)
            assert not units and not state.get("package_publications")
    worker.process(job_id)
    assert len(calls) == 1
