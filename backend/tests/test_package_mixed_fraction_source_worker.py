"""Normal five-slot package worker and publication; only HTTP is intercepted."""

import json

import httpx
import pytest
from schulpilot import providers, school_preparation, worker
from schulpilot.db import DB, Child, Job, LearningUnit, Material, SchoolDay, Usage
from schulpilot.package_mixed_fraction_snapshot import SOURCE_PROBE
from schulpilot.package_mixed_fraction_wire import schema
from schulpilot.subject_registry import identity
from schulpilot.visual_reference_models import UnitVisualSnapshot
from sqlalchemy import select
from test_package_mixed_fraction_evidence import OCR_EXAMPLES
from test_package_mixed_fraction_wire import INTRO
from test_package_parts_worker import preparation
from test_school_preparation_parts import make_day


@pytest.mark.parametrize("fault", [None, "bad_prose", "source_changes", "change_before_publish"])
def test_worker_binds_realistic_source_probe_and_publishes_only_current_work(api, household, monkeypatch, fault):
    day_id = make_day(household, count=1)
    with DB.begin() as db:
        child = db.get(Child, household[1]["id"])
        math = identity("mathematik")
        child.preferences = {**child.preferences, "subject_question_counts": {math: 5}}
        page = db.scalar(select(Material).where(Material.school_day_id == day_id))
        page.subject, page.subject_id, page.topic = "Mathematik", math, "Gemischte Zahlen"
        page.content = OCR_EXAMPLES.replace("Unechte Brüche als gemischte Zahlen", "GEMISCHTE ZAHLEN")
        mid = page.id
        # The default-off two-slot route cannot be accidentally used here.
        assert not worker.settings.mixed_fraction_entry_enabled

    preparation(api, day_id, "mixed-source-worker-test")
    with DB() as db:
        job_id = worker.claim(db)
    calls = []
    real_client = httpx.Client

    def handle(request):
        body = json.loads(request.content)
        assert body["response_format"]["json_schema"]["schema"] == schema()
        assert body["max_tokens"] <= 1500
        calls.append(body)
        if fault == "source_changes":
            with DB.begin() as db:
                page = db.get(Material, mid)
                page.content += " Späterer Zusatz."
                page.revision += 1
        intro = "Zwei Ganze und ein Viertel sind die Antwort." if fault == "bad_prose" else INTRO
        return httpx.Response(200, json={
            "choices": [{"finish_reason": "stop", "message": {"content": json.dumps({"introduction": intro})}}],
            "usage": {"prompt_tokens": 112, "completion_tokens": 20, "cost": 0.000123},
        })

    monkeypatch.setattr(providers.httpx, "Client", lambda **kw: real_client(transport=httpx.MockTransport(handle)))
    monkeypatch.setattr(providers, "external_allowed", lambda *a, **kw: None)
    monkeypatch.setattr(providers, "decrypt", lambda _: "synthetic-no-network-key")
    worker.process(job_id)
    with DB() as db:
        job = db.get(Job, job_id)
        usage = db.scalar(select(Usage).where(Usage.job_id == job_id))
        assert len(calls) == 1, (job.status, job.error_code, job.error)
        state = db.get(SchoolDay, day_id).preparation
        if fault in ("bad_prose", "source_changes"):
            assert job.status == "failed"
            assert usage.status == "failed_billed" and usage.cost_micros == 123
            assert not state.get("package_outputs")
            assert db.scalar(select(LearningUnit).where(LearningUnit.school_day_id == day_id)) is None
            return
        assert job.status == "completed", (job.error_code, job.error)
        assert usage.status == "completed" and usage.cost_micros == 123
        receipt = state["package_outputs"]["0"]
        assert receipt["provider"] == "openrouter" and receipt["model"] == usage.model
        assert SOURCE_PROBE in receipt["context"]["learning_entry"]
    if fault == "change_before_publish":
        with DB.begin() as db:
            page = db.get(Material, mid)
            page.content += " Späterer Zusatz."
            page.revision += 1
    school_preparation.advance_one()
    with DB() as db:
        unit = db.scalar(select(LearningUnit).where(LearningUnit.school_day_id == day_id))
        if fault == "change_before_publish":
            assert unit is None
            return
        assert unit is not None, db.get(SchoolDay, day_id).preparation.get("error")
        assert unit.provider == "openrouter" and len(unit.questions) == 5
        assert unit.explanation == INTRO
        visuals = db.get(UnitVisualSnapshot, unit.id)
        assert visuals.status == "ready" and len(visuals.receipts) == 3
