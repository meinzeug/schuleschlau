"""An explicit new child action may continue a stopped synthetic photo day."""

import os
import secrets
from dataclasses import replace
from pathlib import Path

import pytest
from photo_browser_processing_fixture import MIXED_FRACTION_TEXT
from schulpilot import job_failures, material_review, security, worker
from schulpilot.config import settings
from schulpilot.db import DB, Attempt, Child, Family, Job, LearningUnit, Material, SchoolDay, Session, Usage, User
from schulpilot.school_preparation import advance_one
from schulpilot.source_lineage import learning_source
from sqlalchemy import select
from sqlalchemy.engine import make_url
from test_daily_planner import login_child
from test_material_auto_review import mode, reading, upload
from test_material_auto_review import pipeline as pipeline
from test_school_preparation import step, submit


def stop_after_reading(pipeline, monkeypatch, reads):
    monkeypatch.setattr(worker, "settings", replace(settings, mixed_fraction_entry_enabled=True))
    pipeline["outputs"][:] = [reading(MIXED_FRACTION_TEXT, topic="Unechte Brüche als gemischte Zahlen")]
    child_id = pipeline["child"]["id"]
    with login_child() as learner:
        day = learner.post(f"/api/children/{child_id}/school-day/today").json()
        page = upload({**pipeline, "api": learner}, day)
        first = submit(learner, day, "one-photo-before-logout")["job"]["id"]
        if reads == 2:
            assert step() == first
        with DB() as db:
            job_id = worker.claim(db)
            assert job_id
        worker.process(job_id)
        with DB() as db:
            original = db.get(SchoolDay, day["id"]).preparation
            assert original["status"] == "processing"
            assert db.get(Job, job_id).status == "completed"
        assert learner.post("/api/auth/logout").status_code == 200
        assert learner.get(f"/api/school-days/{day['id']}").status_code == 401

    # Recover the interrupted chain before the next login. No client polling.
    for _ in range(3):
        advance_one()
    with DB() as db:
        state = db.get(SchoolDay, day["id"]).preparation
        assert state["run_id"] == original["run_id"] and state["status"] == "blocked"
        assert db.get(Session, original["session_id"]).revoked
        assert len(list(db.scalars(select(Job)))) == len(list(db.scalars(select(Usage)))) == reads
        assert db.scalar(select(LearningUnit.id)) is None
        photo = db.get(Material, page["id"])
        assert photo.confirmed is (reads == 2)
        assert bool(learning_source(db, photo)["content"]) is (reads == 2)
    assert len(pipeline["calls"]) == reads
    return day, original, first


def verify_resume(pipeline, reads, day, original, first, resumed, *, second_device=None):
    with DB() as db:
        assert worker.claim(db) == resumed
    worker.process(resumed)
    if second_device:
        # The worker has committed its result but has not advanced the chain.
        conflict = second_device.post(
            f"/api/school-days/{day['id']}/prepare", headers={"Idempotency-Key": "between-steps"}
        )
        assert conflict.status_code == 409
    advance_one()
    if reads == 1:
        assert step()
    assert step() is None
    assert len(pipeline["calls"]) == 2
    with DB() as db:
        state = db.scalars(select(SchoolDay)).one().preparation
        assert state["run_id"] != original["run_id"] and state["session_id"] != original["session_id"]
        assert db.get(Session, original["session_id"]).revoked
        assert state["status"] == "ready"
        assert db.get(Job, resumed).payload["preparation_id"] == state["run_id"]
        jobs = list(db.scalars(select(Job)))
        assert sorted(j.kind for j in jobs) == ["extract", "extract", "package"]
        assert all(j.status == "completed" and j.attempts == 1 for j in jobs)
        [check] = [j for j in jobs if material_review.KEY in j.payload]
        assert check.payload[material_review.KEY]["first_job_id"] == first
        receipts = list(db.scalars(select(Usage)))
        assert sorted(u.job_id for u in receipts) == sorted(j.id for j in jobs)
        assert all(u.settlement_version == 1 for u in receipts)
        assert sorted(u.cost_micros for u in receipts) == [0, 17, 17]
        unit = db.scalars(select(LearningUnit)).one()
        assert unit.school_day_id == day["id"] and unit.status == "not_started" and unit.active_seconds == 0
        assert db.scalar(select(Attempt.id)) is None


@pytest.mark.parametrize("reads", [1, 2], ids=["before-countercheck", "before-package"])
def test_logout_needs_current_access_and_one_explicit_submission(pipeline, monkeypatch, reads):
    day, original, first = stop_after_reading(pipeline, monkeypatch, reads)
    calls = []
    availability = job_failures.generation_availability

    def observe(db, family, function, **kwargs):
        calls.append((function, kwargs["routing_features"].get("transcription_review", False)))
        return availability(db, family, function, **kwargs)

    monkeypatch.setattr(job_failures, "generation_availability", observe)
    expected = ("extract", True) if reads == 1 else ("package", False)
    with login_child() as learner, login_child() as tablet:
        for inactive in (True, False):
            with DB.begin() as db:
                db.get(Family, original["family_id"]).commerce_required = inactive
            current = learner.get(f"/api/school-days/{day['id']}").json()["preparation"]
            assert current["status"] == "blocked" and current["error_code"] == "access_changed"
            assert current["retry_kind"] == expected[0]
            assert current["can_retry"] is not inactive
            if inactive:
                assert current["retry_blocker"]["code"] == "access_changed"
            else:
                assert current["retry_blocker"] is None
            assert step() is None
        assert calls == [expected, expected]
        with DB() as db:
            assert len(list(db.scalars(select(Usage)))) == reads
        url = f"/api/school-days/{day['id']}"
        assert tablet.get(url).json()["preparation"]["can_retry"] is True
        resumed = submit(learner, day, "resume-photo-after-logout")["job"]["id"]
        assert submit(learner, day, "resume-photo-after-logout")["job"]["id"] == resumed
        assert tablet.post(url + "/prepare", headers={"Idempotency-Key": "second-device"}).status_code == 409
        verify_resume(pipeline, reads, day, original, first, resumed, second_device=tablet)

        # An action from the still-open second screen must not turn a ready
        # day into a deferred one or rebind the preparation to its session.
        with DB() as db:
            ready = db.get(SchoolDay, day["id"])
            before = ready.revision, ready.preparation, ready.learning_plan
        assert submit(tablet, day, "second-device")["status"] == "ready"
        assert step() is None
        with DB() as db:
            saved = db.scalars(select(SchoolDay)).one()
            assert (saved.revision, saved.preparation, saved.learning_plan) == before
            assert len(list(db.scalars(select(Job)))) == len(list(db.scalars(select(Usage)))) == 3
            assert db.scalars(select(LearningUnit)).one().status == "not_started"
        assert len(pipeline["calls"]) == 2


@pytest.mark.parametrize("change", ["manual", "revision", "missing-snapshot", "different-run"])
def test_unverified_first_reading_does_not_offer_countercheck(pipeline, monkeypatch, change):
    day, _, first = stop_after_reading(pipeline, monkeypatch, 1)
    if change == "manual":
        mode("manual")
    else:
        with DB.begin() as db:
            job = db.get(Job, first)
            if change == "revision":
                db.get(Material, job.payload["material_id"]).revision += 1
            elif change == "missing-snapshot":
                job.result = {}
            else:
                job.payload = {**job.payload, "preparation_id": "unrelated"}
    with login_child() as learner:
        current = learner.get(f"/api/school-days/{day['id']}").json()["preparation"]
        assert current["status"] == "blocked" and current["retry_kind"] is None
        assert step() is None
    assert len(pipeline["calls"]) == 1


@pytest.mark.skipif(os.getenv("NOTEBOOK_LOCAL_BROWSER") != "1", reason="Requires the isolated web runner")
@pytest.mark.parametrize("reads", [1, 2], ids=["before-countercheck", "before-package"])
def test_child_explicitly_resumes_after_logout_in_browser(pipeline, monkeypatch, reads, tmp_path):
    from test_seven_day_browser import browser_step, local_web

    assert settings.environment == "test" and not os.getenv("TEST_DATABASE_URL")
    assert make_url(settings.database_url).get_backend_name() == "sqlite"
    assert settings.web_dir and (Path(settings.web_dir) / "main.dart.js").is_file()
    day, original, first = stop_after_reading(pipeline, monkeypatch, reads)
    child_id = pipeline["child"]["id"]
    secret = secrets.token_hex(12)
    with DB.begin() as db:
        db.get(User, db.get(Child, child_id).user_id).password_hash = security.password_hash(secret)
    with local_web(monkeypatch) as base:
        result = browser_step(base, tmp_path, child=child_id, password=secret, resumePhoto=day["id"], reads=reads)
    verify_resume(pipeline, reads, day, original, first, result["resumed"])
