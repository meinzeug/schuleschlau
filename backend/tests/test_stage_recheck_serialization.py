"""Concurrent explicit reassessment and automatic stage publication, synthetic only."""
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from schulpilot import learning_evidence_marker, worker
from schulpilot.db import DB, Attempt, AttemptAssessment, Child, Job, Session, User, engine
from schulpilot.main import app
from sqlalchemy import event, select, update
from test_stage_evidence_writer_lock import start, wait_for_db_lock

pytest_plugins = ["test_study_path"]
pytestmark = pytest.mark.skipif(engine.dialect.name != "postgresql", reason="PostgreSQL locking")


def recheck(study, unit_id):
    with TestClient(app, headers=dict(study["client"].headers)) as client:
        return client.post(f"/api/units/{unit_id}/questions/evidence/recheck", json={})


def test_recheck_after_publication_waits_and_marks_prepared_round(study, stage_transport, monkeypatch):
    unit_id, job_id = start(study)
    reached, release, waiter = threading.Event(), threading.Event(), threading.Event()
    pids = []
    original = learning_evidence_marker.snapshot
    def snapshot(db, *args, **kwargs):
        result = original(db, *args, **kwargs)
        if threading.current_thread().name.startswith("stage-publish") and stage_transport["calls"]:
            reached.set()
            assert release.wait(15)
        return result
    def gate(_conn, cursor, statement, _parameters, _context, _executemany):
        if reached.is_set() and statement.lstrip().lower().startswith("update children"):
            pids.append(cursor.connection.info.backend_pid)
            waiter.set()
    monkeypatch.setattr(learning_evidence_marker, "snapshot", snapshot)
    event.listen(engine, "before_cursor_execute", gate)
    try:
        with ThreadPoolExecutor(max_workers=1, thread_name_prefix="stage-publish") as stages, \
             ThreadPoolExecutor(max_workers=1) as writers:
            stage = stages.submit(worker.process, job_id)
            assert reached.wait(15)
            result = writers.submit(recheck, study, unit_id)
            try:
                assert waiter.wait(15)
                wait_for_db_lock(pids[0])
            finally:
                release.set()
            stage.result(timeout=15)
            response = result.result(timeout=15)
    finally:
        release.set()
        event.remove(engine, "before_cursor_execute", gate)
    assert response.status_code == 200, response.text
    with DB() as db:
        job = db.get(Job, job_id)
        assert job.status == "completed", job.error
        generated = job.result["unit_id"]
        attempt = db.scalar(select(Attempt).where(Attempt.unit_id == unit_id))
        assert len(list(db.scalars(select(AttemptAssessment).where(AttemptAssessment.attempt_id == attempt.id)))) == 1
    assert study["client"].get(f"/api/units/{generated}").json()["practice_evidence_may_have_changed"] is True
    assert len(stage_transport["calls"]) == 1


def test_recheck_before_publication_blocks_stale_result(study, stage_transport):
    unit_id, job_id = start(study)
    in_provider, provider_release, written, commit_release, blocked = (threading.Event() for _ in range(5))
    pids = []
    def provider_hold():
        in_provider.set()
        assert provider_release.wait(15)
    stage_transport["effect"] = provider_hold
    def after(_conn, _cursor, statement, _params, _context, _executemany):
        if statement.lstrip().lower().startswith("insert into attempt_assessments"):
            written.set()
            assert commit_release.wait(15)
    def before(_conn, cursor, statement, _params, _context, _executemany):
        if (threading.current_thread().name.startswith("stage-publish") and stage_transport["calls"]
                and statement.lstrip().lower().startswith("update children")):
            pids.append(cursor.connection.info.backend_pid)
            blocked.set()
    event.listen(engine, "after_cursor_execute", after)
    event.listen(engine, "before_cursor_execute", before)
    try:
        with ThreadPoolExecutor(max_workers=1, thread_name_prefix="stage-publish") as stages, \
             ThreadPoolExecutor(max_workers=1) as writers:
            stage = stages.submit(worker.process, job_id)
            assert in_provider.wait(15)
            result = writers.submit(recheck, study, unit_id)
            try:
                assert written.wait(15)
                provider_release.set()
                assert blocked.wait(15)
                wait_for_db_lock(pids[0])
            finally:
                provider_release.set()
                commit_release.set()
            response = result.result(timeout=15)
            stage.result(timeout=15)
    finally:
        provider_release.set()
        commit_release.set()
        event.remove(engine, "after_cursor_execute", after)
        event.remove(engine, "before_cursor_execute", before)
    assert response.status_code == 200, response.text
    with DB() as db:
        job = db.get(Job, job_id)
        assert job.status == "failed" and "Lernstand" in job.error
        attempt = db.scalar(select(Attempt).where(Attempt.unit_id == unit_id))
        assert len(list(db.scalars(select(AttemptAssessment).where(AttemptAssessment.attempt_id == attempt.id)))) == 1
    assert len(stage_transport["calls"]) == 1


@pytest.mark.parametrize("replay", [False, True])
def test_recheck_waiting_for_child_revalidates_session_and_replay(study, replay):
    unit_id, _ = start(study)
    # An idempotent replay, like a first assessment, must still revalidate
    # after waiting for the Child lock.
    if replay:
        assert recheck(study, unit_id).status_code == 200
    waiting, pids = threading.Event(), []
    def gate(_conn, cursor, statement, _params, _context, _executemany):
        if statement.lstrip().lower().startswith("update children"):
            pids.append(cursor.connection.info.backend_pid)
            waiting.set()
    with DB() as db:
        db.execute(update(Child).where(Child.id == study["child"]["id"]).values(grade=Child.grade))
        event.listen(engine, "before_cursor_execute", gate)
        try:
            with ThreadPoolExecutor(max_workers=1) as writers:
                result = writers.submit(recheck, study, unit_id)
                try:
                    assert waiting.wait(15)
                    wait_for_db_lock(pids[0])
                    with DB.begin() as auth:
                        user = auth.scalar(select(User).where(User.username == "test-child"))
                        auth.execute(update(Session).where(Session.user_id == user.id).values(revoked=True))
                finally:
                    db.rollback()
                response = result.result(timeout=15)
        finally:
            db.rollback()
            event.remove(engine, "before_cursor_execute", gate)
    assert response.status_code == 401, response.text
    with DB() as db:
        attempt = db.scalar(select(Attempt).where(Attempt.unit_id == unit_id))
        assert len(list(db.scalars(select(AttemptAssessment).where(AttemptAssessment.attempt_id == attempt.id)))) == int(replay)


def test_recheck_does_not_wait_on_locked_user_before_actor_fk(study):
    unit_id, _ = start(study)
    with DB() as holder:
        user = holder.scalar(select(User).where(User.username == "test-child").with_for_update())
        assert user
        with ThreadPoolExecutor(max_workers=1) as writers:
            result = writers.submit(recheck, study, unit_id)
            try:
                response = result.result(timeout=8)
            finally:
                holder.rollback()
    assert response.status_code == 409, response.text
    with DB() as db:
        attempt = db.scalar(select(Attempt).where(Attempt.unit_id == unit_id))
        assert not list(db.scalars(select(AttemptAssessment).where(AttemptAssessment.attempt_id == attempt.id)))
