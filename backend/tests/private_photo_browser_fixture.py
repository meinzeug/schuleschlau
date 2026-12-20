"""Exercise the private pilot with artificial pixels and a local HTTP transport."""

import base64
import hashlib
import json
import tempfile
from copy import deepcopy
from dataclasses import asdict
from pathlib import Path

import httpx
from schulpilot import material_review, providers, school_preparation, worker
from schulpilot.commerce import usage_terms
from schulpilot.config import settings
from schulpilot.db import (
    DB,
    Attempt,
    Child,
    Family,
    Job,
    LearningUnit,
    Material,
    PrivatePilotCall,
    PrivatePilotGrant,
    ProviderConfig,
    SchoolDay,
    UnitSource,
    Usage,
    now,
    uid,
)
from schulpilot.model_routing import policy_hash, select_route
from schulpilot.private_pilot_decision import MathPackageDecision
from schulpilot.private_pilot_photo_preflight import FIRST, SECOND, submitted_photo_evidence
from schulpilot.private_pilot_route import package_route, photo_route
from schulpilot.security import encrypt
from schulpilot.subject_registry import identity
from sqlalchemy import select
from test_extraction import transcription
from test_model_routing import setup_policy
from test_package_mixed_fraction_evidence import OCR_EXAMPLES
from test_package_mixed_fraction_wire import INTRO


def configure(household):
    assert settings.environment == "test" and not settings.openrouter_api_key
    owner, child = household
    family_id = owner["families"][0]["id"]
    setup_policy(family_id)
    with DB.begin() as db:
        db.get(Family, family_id).commerce_required = True
        learner = db.get(Child, child["id"])
        learner.preferences = {**learner.preferences, "subject_question_counts": {identity("mathematik"): 5}}
        config = db.get(ProviderConfig, 1)
        # Match the private pilot's evaluated-route fixture. The only HTTP
        # client during processing uses MockTransport, with no external I/O.
        config.openrouter_free_only = False
        config.openrouter_require_zdr = True
        config.encrypted_key = encrypt(uid())
        policy = deepcopy(config.routing_policy)
        for route in policy["routes"].values():
            route["vision_budget"] = {
                "model": route["model"], "upstreams": ["azure"], "basis": "operator_estimate",
                "max_side": 3200, "max_pixels": 16_000_000, "image_tokens": 30_000,
                "evidence": "Artificial route profile", "approved_at": int(now()),
            }
        config.routing_policy = policy


def authorize_upload(household, observed):
    owner, child = household
    family_id = owner["families"][0]["id"]
    upload = observed["upload"]
    with DB.begin() as db:
        day = db.get(SchoolDay, upload["day"])
        page = db.get(Material, upload["id"])
        assert page.child_id == child["id"] == day.child_id
        assert page.school_day_id == day.id == observed["preparation"]["day"]
        assert page.revision == upload["revision"] and not page.confirmed
        state = day.preparation
        assert state["status"] == "blocked" and state["error_code"] == "access_changed"
        assert not state.get("job_id") and not db.scalar(select(Job.id)) and not db.scalar(select(Usage.id))
        proof = submitted_photo_evidence(day.id, day.revision, state["run_id"], page.id, page.revision, page.image_digest)
        assert proof
        config = db.get(ProviderConfig, 1)

        def route(function, tier):
            return select_route(config, function, snapshot={
                "policy_hash": policy_hash(config.routing_policy), "tier": tier, "reason": "pilot_preflight",
            })

        first = photo_route(FIRST, route("extract", "luna"), config)
        second = photo_route(SECOND, route("extract", "sol"), config)
        text = package_route(route("package", "luna"), config)
        assert first and second and text
        budget = sum(item.reserve_micros for item in (first, second, text))
        stamp = int(now())
        record = MathPackageDecision(family_id, child["id"], owner["id"], stamp-1, stamp+900, 3, budget,
                                     proof, first.digest, second.digest, text.digest)
        db.add(PrivatePilotGrant(family_id=family_id, child_id=child["id"], owner_user_id=owner["id"],
                                 starts=record.starts, ends=record.ends, call_limit=3, budget_micros=budget,
                                 decision_digest=record.digest()))
        return record, page.image_digest, state["run_id"]


def process(household, observed, monkeypatch, request_provider):
    record, digest, run_id = authorize_upload(household, observed)
    calls = []

    def intercept(request):
        body = json.loads(request.content)
        assert request.url == "https://openrouter.ai/api/v1/chat/completions"
        route = body["provider"]
        assert route["only"] == ["azure"] and route["allow_fallbacks"] is False
        assert route["data_collection"] == "deny" and route["zdr"] is True
        assert request.headers.get("X-OpenRouter-Cache") == "false"
        content = body["messages"][1]["content"]
        with DB() as db:
            job = db.scalars(select(Job).where(Job.status == "running")).one()
            receipt = db.get(PrivatePilotCall, job.id)
            assert receipt and receipt.family_id == record.family_id
            calls.append(receipt.purpose)
        if calls[-1] in (FIRST, SECOND):
            [image] = [part["image_url"]["url"] for part in content if part["type"] == "image_url"]
            pixels = base64.b64decode(image.split(",", 1)[1], validate=True)
            assert hashlib.sha256(pixels).hexdigest() == digest
            # Use the pilot's two equations with the headings of the artificial page.
            examples = ("KUENSTLICHE TESTSEITE\n\n"
                        + OCR_EXAMPLES.replace("Unechte Brüche als gemischte Zahlen",
                                               "GEMISCHTE ZAHLEN\n\nNEUN VIERTEL UMRECHNEN")
                        + "\n\nNEUN VIERTEL IM BILD\n\nKEINE ECHTEN SCHUELERDATEN")
            output = transcription(topic="Gemischte Zahlen", blocks=[dict(kind="paragraph", text=examples)])
        else:
            assert calls == [FIRST, SECOND, "notebook_package"]
            assert len(content) == 1 and set(json.loads(content[0]["text"])) == {"thema", "stufe", "methode"}
            assert "image_url" not in request.content.decode() and "9/4" not in request.content.decode()
            output = {"introduction": INTRO}
        return httpx.Response(200, json={
            "id": f"gen-synthetic-private-{len(calls)}", "provider": "azure", "model": body["model"],
            "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(output)}}],
            "usage": {"prompt_tokens": 112, "completion_tokens": 20, "cost": 0.000123},
        })

    client = httpx.Client
    with tempfile.TemporaryDirectory() as folder, monkeypatch.context() as local:
        credential = Path(folder) / "schuleschlau-photo-pilot-v1"
        credential.write_text(json.dumps({"version": 2, **asdict(record)}))
        credential.chmod(0o400)
        local.setenv("CREDENTIALS_DIRECTORY", folder)
        local.setattr(providers.httpx, "Client", lambda **kw: client(transport=httpx.MockTransport(intercept)))
        local.setattr(worker, "request_provider", request_provider)
        local.setattr(material_review, "request_provider", request_provider)
        for expected in (FIRST, SECOND, "notebook_package"):
            assert school_preparation.advance_one(), expected
            with DB() as db:
                identifier = worker.claim(db)
                assert identifier
            worker.process(identifier)
            with DB() as db:
                job = db.get(Job, identifier)
                assert job.status == "completed", (expected, job.error_code)
                assert calls[-1] == expected
        assert not school_preparation.advance_one()
        assert calls == [FIRST, SECOND, "notebook_package"]
        with DB() as db:
            state = db.get(SchoolDay, observed["upload"]["day"]).preparation
            assert state["status"] == "ready" and state["run_id"] == run_id
            unit = db.scalars(select(LearningUnit)).one()
            assert len(unit.questions) == 5 and unit.status == "not_started"
            assert not unit.active_seconds and not db.scalar(select(Attempt.id))
            return unit.id


def verify(evidence, child_id):
    assert evidence["confirmRequests"] == 0 and evidence["submitRequests"] == evidence["startRequests"] == 1
    [upload] = evidence["uploads"]
    with DB() as db:
        family = db.get(Family, db.get(Child, child_id).family_id)
        assert usage_terms(db, family) == (f"{family.id}:inactive", 0, 0)
        grant = db.get(PrivatePilotGrant, family.id)
        charges = list(db.scalars(select(PrivatePilotCall)))
        assert len(charges) == grant.call_limit == 3
        assert sum(charge.charged_micros for charge in charges) == grant.budget_micros
        page = db.get(Material, upload["id"])
        assert page.confirmed and page.revision == upload["revision"] + 1 and page.confirmation_digest is None
        unit = db.scalars(select(LearningUnit)).one()
        assert unit.id == evidence["readyUnit"] and unit.status == "active"
        assert unit.child_id == child_id == page.child_id
        source = db.scalars(select(UnitSource)).one()
        assert (source.unit_id, source.material_id, source.revision) == (unit.id, page.id, page.revision)
        answer = db.scalars(select(Attempt)).one()
        assert answer.unit_id == unit.id and answer.question_id == unit.questions[0]["id"]
        assert answer.outcome == "correct" and answer.answer == "4"
        jobs = list(db.scalars(select(Job)))
        assert len(jobs) == 3 and all(job.status == "completed" and job.attempts == 1 for job in jobs)
        assert {charge.job_id for charge in charges} == {job.id for job in jobs}
        usage = list(db.scalars(select(Usage)))
        assert len(usage) == 3 and {row.job_id for row in usage} == {job.id for job in jobs}
        assert all(row.cost_micros == 123 and row.settlement_version == 1 for row in usage)
