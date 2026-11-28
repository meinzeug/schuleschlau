"""Real PostgreSQL account races against synthetic image publication."""
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from schulpilot import public_image_jobs, worker
from schulpilot.db import DB, Job, Session, Usage, User, engine
from schulpilot.public_image_models import PublicImage
from sqlalchemy import event, select, update
from test_public_image_jobs import case as case
from test_public_image_jobs import image_case as image_case
from test_public_image_jobs import prepared as prepared
from test_public_image_jobs import start
from test_stage_evidence_writer_lock import wait_for_db_lock

pytestmark = pytest.mark.skipif(engine.dialect.name != "postgresql", reason="PostgreSQL real row locks")


@pytest.mark.parametrize("row", ["user", "session"])
def test_account_change_cannot_commit_between_final_guard_and_image(api, image_case, monkeypatch, row):
    case_data, _, _ = image_case
    assert start(api, case_data).status_code == 202
    with DB() as db:
        job_id = worker.claim(db)
    checked, release, waiting, pids = threading.Event(), threading.Event(), threading.Event(), []
    original = public_image_jobs.authority
    seen = []

    def guard(db, job):
        value = original(db, job)
        seen.append(True)
        if len(seen) == 2:
            checked.set()
            assert release.wait(15)
        return value

    def gate(_conn, cursor, statement, _params, _context, _executemany):
        if statement.lstrip().lower().startswith("update " + ("users" if row == "user" else "sessions")):
            pids.append(cursor.connection.info.backend_pid)
            waiting.set()

    def change():
        with DB.begin() as db:
            if row == "user":
                db.execute(update(User).where(User.id == case_data["parent"]).values(disabled=True))
            else:
                db.execute(update(Session).where(Session.id == case_data["session"]).values(revoked=True))

    monkeypatch.setattr(public_image_jobs, "authority", guard)
    event.listen(engine, "before_cursor_execute", gate)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            pending = pool.submit(public_image_jobs.process, job_id)
            try:
                assert checked.wait(15)
                changed = pool.submit(change)
                assert waiting.wait(15)
                wait_for_db_lock(pids[0])
            finally:
                release.set()
            pending.result(timeout=15)
            changed.result(timeout=15)
    finally:
        release.set()
        event.remove(engine, "before_cursor_execute", gate)
    with DB() as db:
        assert db.get(Job, job_id).status == "completed"
        assert db.scalar(select(Usage).where(Usage.job_id == job_id)).cost_micros == 3000


@pytest.mark.parametrize("row", ["user", "session"])
def test_busy_account_discards_image_without_waiting_or_losing_cost(api, image_case, monkeypatch, row):
    case_data, _, _ = image_case
    assert start(api, case_data).status_code == 202
    with DB() as db:
        job_id = worker.claim(db)
    entered, release = threading.Event(), threading.Event()
    original = public_image_jobs.request_resolved_image

    def request(*args, **kwargs):
        result = original(*args, **kwargs)
        entered.set()
        assert release.wait(15)
        return result

    monkeypatch.setattr(public_image_jobs, "request_resolved_image", request)
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(public_image_jobs.process, job_id)
        assert entered.wait(15)
        with DB() as holder:
            if row == "user":
                holder.execute(update(User).where(User.id == case_data["parent"]).values(disabled=User.disabled))
            else:
                holder.execute(update(Session).where(Session.id == case_data["session"]).values(revoked=Session.revoked))
            try:
                release.set()
                pending.result(timeout=15)
            finally:
                holder.rollback()
    with DB() as db:
        assert db.get(Job, job_id).status == "failed"
        usage = db.scalar(select(Usage).where(Usage.job_id == job_id))
        assert usage.status == "failed_billed" and usage.cost_micros == 3000
        assert db.scalar(select(PublicImage.cache_key)) is None
