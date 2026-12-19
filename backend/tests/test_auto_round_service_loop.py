"""Normal service scheduling, synthetic transport; no manual round request."""

from time import time
from types import SimpleNamespace

import pytest
import test_material_auto_review as review_tests
import test_notebook_practice as notebook_tests
from conftest import HEADERS
from fastapi.testclient import TestClient
from schulpilot import worker
from schulpilot.db import DB, Activity, Attempt, Job, LearningUnit, Material, UnitSource, Usage
from schulpilot.main import app
from schulpilot.notebook_auto_models import NotebookAutoIntent
from schulpilot.providers import Result
from sqlalchemy import func, select
from test_school_day import image_bytes

pytest_plugins = ["test_material_auto_review"]


@pytest.fixture
def child_api(pipeline):
    with TestClient(app, headers=HEADERS) as client:
        login = client.post("/api/auth/login", json={"username": "test-child", "password": "secure-child-pass-123"})
        assert login.status_code == 200
        client.headers["Authorization"] = "Bearer " + login.json()["token"]
        yield client


@pytest.mark.parametrize("stale_during_generation", [False, True], ids=["published", "stale"])
def test_worker_entrypoint_prepares_notebook_round_once(pipeline, child_api, monkeypatch, stale_during_generation):
    api = child_api
    child_id = pipeline["child"]["id"]
    pipeline["outputs"][:] = [review_tests.reading(notebook_tests.CONTENT, topic="Brüche")]
    with DB.begin() as db:
        old_unit = LearningUnit(child_id=child_id, subject="Mathematik", topic="Alter Test",
                                explanation="Alttext", questions=notebook_tests.output(3)["questions"],
                                status="completed", completed=int(time()), provider="synthetic-fixture", active_seconds=87)
        db.add(old_unit)
        db.flush()
        old_id = old_unit.id
        old_answer = Attempt(unit_id=old_id, question_id="new0", answer="13", outcome="correct", assisted=False)
        db.add(old_answer)
        db.flush()
        answer_id = old_answer.id
    url = f"/api/children/{child_id}/materials"
    image = image_bytes()
    key = {"Idempotency-Key": "worker-loop-photo-fixture-1"}
    first = api.post(url, headers=key, files={"file": ("synthetic.jpg", image, "image/jpeg")})
    duplicate = api.post(url, headers=key, files={"file": ("synthetic.jpg", image, "image/jpeg")})
    assert first.status_code == duplicate.status_code == 201
    page_id = first.json()["id"]
    assert duplicate.json()["id"] == page_id
    assert api.get(f"/api/materials/{page_id}").status_code == 200
    with DB() as db:
        assert db.scalar(select(func.count()).select_from(Job).where(Job.child_id == child_id)) == 0
    extract = api.post(f"/api/materials/{page_id}/extract",
                       headers={"Idempotency-Key": "worker-loop-extract-fixture-1"})
    assert extract.status_code == 202, extract.text

    # Only the external responses are simulated. No direct scheduler advance,
    # worker.process(), status fabrication or /prepare request is used.
    original_provider = worker.request_provider
    original_claim = worker.claim
    unit_calls = []
    loop_steps = []

    def provider(config, function, payload, *args, **kwargs):
        if function == "extract":
            return original_provider(config, function, payload, *args, **kwargs)
        assert function == "unit"
        unit_calls.append(function)
        if stale_during_generation:
            with DB.begin() as db:
                db.get(Material, page_id).revision += 1
        return Result(notebook_tests.output(3), 100, 100, 200, cost_source="reported")

    def count_cycle(db):
        loop_steps.append(None)
        new_job = original_claim(db)
        if len(loop_steps) >= 8:
            assert new_job is None, "scheduler kept creating duplicate jobs"
            worker.stop()
        return new_job

    def no_wait(seconds):
        if seconds != 1:
            pytest.fail("worker service hit unexpected error")

    monkeypatch.setattr(worker, "running", True)
    monkeypatch.setattr(worker, "time", SimpleNamespace(sleep=no_wait))
    monkeypatch.setattr(worker.signal, "signal", lambda *_: None)
    monkeypatch.setattr(worker, "request_provider", provider)
    monkeypatch.setattr(worker, "claim", count_cycle)
    # This optional background metadata refresh is unrelated to the test and
    # would otherwise use the network. All other app schedulers remain real.
    monkeypatch.setattr("schulpilot.market_data.refresh_if_due", lambda: None)
    worker.main()
    assert len(loop_steps) == 8
    for _ in range(3):
        assert api.get(f"/api/materials/{page_id}").status_code == 200
    assert len(pipeline["calls"]) == 2  # both transcription and countercheck
    assert unit_calls == ["unit"]
    with DB() as db:
        assert db.scalar(select(func.count()).select_from(Material).where(Material.child_id == child_id)) == 1
        intent = db.scalar(select(NotebookAutoIntent).where(NotebookAutoIntent.material_id == page_id))
        job = db.get(Job, intent.job_id)
        assert db.scalar(select(func.count()).select_from(Job).where(Job.child_id == child_id, Job.kind == "unit")) == 1
        assert db.scalar(select(func.count()).select_from(Usage).where(Usage.job_id == job.id)) == 1
        assert db.scalar(select(func.count()).select_from(Attempt)) == 1
        assert (db.get(Attempt, answer_id).answer, db.get(Attempt, answer_id).outcome) == ("13", "correct")
        assert (db.get(LearningUnit, old_id).active_seconds, db.get(LearningUnit, old_id).status) == (87, "completed")
        assert db.scalar(select(func.count()).select_from(Activity).where(
            Activity.kind.in_(("unit_started", "unit_completed", "hint", "introduction_read", "explanation")))) == 0
        new_units = list(db.scalars(select(LearningUnit).where(LearningUnit.id != old_id)))
        if stale_during_generation:
            assert job.status == "failed"
            assert intent.status == "blocked"
            assert not new_units
        else:
            assert job.status == intent.status == "completed"
            assert len(new_units) == 1
            unit = new_units[0]
            assert unit.status == "not_started" and unit.active_seconds == 0
            refs = [(r.material_id, r.revision) for r in db.scalars(select(UnitSource).where(UnitSource.unit_id == unit.id))]
            assert refs == [(page_id, db.get(Material, page_id).revision)]
            unit_id = unit.id
    assert api.get(f"/api/units/{old_id}").status_code == 200
    if not stale_during_generation:
        assert api.get(f"/api/units/{unit_id}").status_code == 200
        with DB() as db:
            assert db.get(LearningUnit, unit_id).status == "not_started"
