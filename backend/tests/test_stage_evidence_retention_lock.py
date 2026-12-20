"""Automatic publication and ordinary retention, with artificial evidence only."""

import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from schulpilot import learning_evidence_marker, study_path, worker
from schulpilot.db import DB, Activity, Attempt, ErasureRequest, Job, LearningUnit, Usage, engine
from sqlalchemy import select
from test_stage_evidence_writer_lock import start

pytest_plugins = ["test_study_path"]
pytestmark = pytest.mark.skipif(engine.dialect.name != "postgresql", reason="PostgreSQL locking")


@pytest.mark.parametrize("expire", ["unit", "hint"])
@pytest.mark.parametrize("first", ["publication", "retention"])
def test_expiry_and_automatic_stage_use_same_child_lock(study, stage_transport, monkeypatch, expire, first):
    unit_id, job_id = start(study)
    with DB.begin() as db:
        if expire == "unit":
            db.get(LearningUnit, unit_id).created = 100
        else:
            db.add(Activity(child_id=study["child"]["id"], unit_id=unit_id,
                            kind="hint", created=100))
    hold_reached, release = threading.Event(), threading.Event()

    def hold():
        hold_reached.set()
        assert release.wait(25), "The test did not release its barrier"

    if first == "retention":
        stage_transport["effect"] = hold
        provider = study_path.request_provider

        def simulated_invoice(*args, **kwargs):
            result = provider(*args, **kwargs)
            result.cost_micros, result.cost_source = 1234, "reported"
            return result

        monkeypatch.setattr(study_path, "request_provider", simulated_invoice)
    else:
        snapshot = learning_evidence_marker.snapshot

        def publication_snapshot(db, *args, **kwargs):
            marker = snapshot(db, *args, **kwargs)
            if stage_transport["calls"] and threading.current_thread().name.startswith("test-stage"):
                hold()
            return marker

        monkeypatch.setattr(learning_evidence_marker, "snapshot", publication_snapshot)

    def verify_evidence(db, *, expired):
        assert (db.get(LearningUnit, unit_id) is None) is (expired and expire == "unit")
        attempts = list(db.scalars(select(Attempt).where(Attempt.unit_id == unit_id)))
        assert [attempt.answer for attempt in attempts] == (
            [] if expired and expire == "unit" else ["KÜNSTLICHE PRIVATANTWORT"]
        )
        events = list(db.scalars(select(Activity.id).where(Activity.unit_id == unit_id, Activity.kind == "hint")))
        if expire == "hint":
            assert len(events) == (0 if expired else 1)
        requests = list(db.scalars(select(ErasureRequest.id).where(
            ErasureRequest.scope == "unit", ErasureRequest.target == unit_id
        )))
        assert len(requests) == (1 if expired and expire == "unit" else 0)

    with ThreadPoolExecutor(max_workers=1, thread_name_prefix="test-stage") as executor:
        stage = executor.submit(worker.process, job_id)
        try:
            assert hold_reached.wait(15), "The stage did not reach the selected barrier"
            worker._expire_learning_evidence(101)
            with DB() as db:
                verify_evidence(db, expired=first == "retention")
        finally:
            release.set()
        stage.result(timeout=15)

    with DB() as db:
        job = db.get(Job, job_id)
        if first == "retention":
            assert job.status == "failed" and "Lernstand" in job.error
            usage = db.scalar(select(Usage).where(Usage.job_id == job_id))
            assert (usage.status, usage.cost_micros) == ("failed_billed", 1234)
            assert "automatic_evidence_observation" not in job.payload
        else:
            assert job.status == "completed", job.error
            prepared_id = job.result["unit_id"]
    assert len(stage_transport["calls"]) == 1

    if first == "publication":
        worker._expire_learning_evidence(101)
        with DB() as db:
            verify_evidence(db, expired=True)
        detail = study["client"].get(f"/api/units/{prepared_id}")
        assert detail.status_code == 200
        assert detail.json()["practice_evidence_may_have_changed"] is True
