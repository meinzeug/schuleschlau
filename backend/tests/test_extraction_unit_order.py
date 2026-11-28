"""Synthetic OCR publication against actual PostgreSQL row locks."""
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from schulpilot import material_review, worker
from schulpilot.db import DB, Attempt, Child, Job, Material, Session, Usage, User, engine
from sqlalchemy import event, select, update
from test_material_auto_review import upload
from test_material_auto_review_unit_order import add_unit
from test_stage_evidence_writer_lock import wait_for_db_lock

pytest_plugins = ["test_material_auto_review"]
pytestmark = pytest.mark.skipif(engine.dialect.name != "postgresql", reason="PostgreSQL real lock ordering")


def start(pipeline):
    page = upload(pipeline)
    response = pipeline["api"].post(f"/api/materials/{page['id']}/extract",
        headers={"Idempotency-Key": "ocr-race-" + page["id"]})
    assert response.status_code == 202, response.text
    with DB() as db:
        assert worker.claim(db) == response.json()["id"]
    return page["id"], response.json()["id"]


def test_ocr_rejects_new_link_while_waiting_child_and_bills_once(pipeline):
    page_id, job_id = start(pipeline)
    waiting, pids = threading.Event(), []

    def gate(_conn, cursor, statement, _params, _context, _executemany):
        if statement.lstrip().lower().startswith("update children"):
            pids.append(cursor.connection.info.backend_pid)
            waiting.set()

    with DB() as holder:
        holder.execute(update(Child).where(Child.id == pipeline["child"]["id"]).values(grade=Child.grade))
        event.listen(engine, "before_cursor_execute", gate)
        try:
            with ThreadPoolExecutor(max_workers=1) as workers:
                pending = workers.submit(worker._process, job_id)
                try:
                    assert waiting.wait(15)
                    wait_for_db_lock(pids[0])
                    _, attempt_id, revision = add_unit(holder, pipeline["child"]["id"], page_id)
                finally:
                    holder.commit()
                pending.result(timeout=15)
        finally:
            holder.rollback()
            event.remove(engine, "before_cursor_execute", gate)
    with DB() as db:
        job, page, attempt = db.get(Job, job_id), db.get(Material, page_id), db.get(Attempt, attempt_id)
        assert job.status == "failed" and not page.confirmed and page.revision == revision
        assert (attempt.answer, attempt.outcome) == ("synthetische Antwort", "incorrect")
        usage = db.scalar(select(Usage).where(Usage.job_id == job_id))
        assert usage.status == "failed_billed" and usage.cost_micros == 17
    assert len(pipeline["calls"]) == 1


def test_ocr_session_revocation_waits_until_publication(pipeline, monkeypatch):
    page_id, job_id = start(pipeline)
    checked, release = threading.Event(), threading.Event()
    original = material_review.validate_first

    def guarded(db, job):
        result = original(db, job)
        if pipeline["calls"]:
            checked.set()
            assert release.wait(15)
        return result

    monkeypatch.setattr(material_review, "validate_first", guarded)
    waiting, pids = threading.Event(), []

    def gate(_conn, cursor, statement, _params, _context, _executemany):
        if statement.lstrip().lower().startswith("update sessions"):
            pids.append(cursor.connection.info.backend_pid)
            waiting.set()

    with DB() as db:
        session_id = db.get(Job, job_id).payload["auto_review_origin"]["session_id"]
    event.listen(engine, "before_cursor_execute", gate)
    try:
        with ThreadPoolExecutor(max_workers=2) as workers:
            pending = workers.submit(worker._process, job_id)
            try:
                assert checked.wait(15)
                def revoke():
                    with DB.begin() as db:
                        db.execute(update(Session).where(Session.id == session_id).values(revoked=True))
                revoked = workers.submit(revoke)
                assert waiting.wait(15)
                wait_for_db_lock(pids[0])
            finally:
                release.set()
            pending.result(timeout=15)
            revoked.result(timeout=15)
    finally:
        release.set()
        event.remove(engine, "before_cursor_execute", gate)
    with DB() as db:
        assert db.get(Job, job_id).status == "completed"
        assert db.get(Material, page_id).status == "review"
        assert db.get(Session, session_id).revoked
        assert db.scalar(select(Usage).where(Usage.job_id == job_id)).cost_micros == 17


def test_ocr_session_revoked_during_provider_does_not_publish(pipeline, monkeypatch):
    page_id, job_id = start(pipeline)
    entered, release = threading.Event(), threading.Event()
    original = worker.request_provider

    def delayed(*args, **kwargs):
        result = original(*args, **kwargs)
        entered.set()
        assert release.wait(15)
        return result

    monkeypatch.setattr(worker, "request_provider", delayed)
    with DB() as db:
        session_id = db.get(Job, job_id).payload["auto_review_origin"]["session_id"]
    with ThreadPoolExecutor(max_workers=1) as workers:
        pending = workers.submit(worker._process, job_id)
        try:
            assert entered.wait(15)
            with DB.begin() as db:
                db.execute(update(Session).where(Session.id == session_id).values(revoked=True))
        finally:
            release.set()
        pending.result(timeout=15)
    with DB() as db:
        assert db.get(Job, job_id).status == "failed"
        assert not db.get(Material, page_id).content
        usage = db.scalar(select(Usage).where(Usage.job_id == job_id))
        assert usage.status == "failed_billed" and usage.cost_micros == 17
    assert len(pipeline["calls"]) == 1


def test_ocr_busy_user_fails_without_losing_provider_charge(pipeline, monkeypatch):
    page_id, job_id = start(pipeline)
    entered, release = threading.Event(), threading.Event()
    original = worker.request_provider

    def delayed(*args, **kwargs):
        result = original(*args, **kwargs)
        entered.set()
        assert release.wait(15)
        return result

    monkeypatch.setattr(worker, "request_provider", delayed)
    with DB() as db:
        user_id = db.get(Job, job_id).payload["auto_review_origin"]["user_id"]
    with ThreadPoolExecutor(max_workers=1) as workers:
        pending = workers.submit(worker._process, job_id)
        assert entered.wait(15)
        with DB() as holder:
            holder.execute(update(User).where(User.id == user_id).values(disabled=User.disabled))
            try:
                release.set()
                pending.result(timeout=15)
            finally:
                holder.rollback()
    with DB() as db:
        assert db.get(Job, job_id).status == "failed"
        assert not db.get(Material, page_id).content
        usage = db.scalar(select(Usage).where(Usage.job_id == job_id))
        assert usage.status == "failed_billed" and usage.cost_micros == 17
    assert len(pipeline["calls"]) == 1


def test_ocr_rejects_changed_photo_after_provider(pipeline, monkeypatch):
    page_id, job_id = start(pipeline)
    original = worker.request_provider

    def changed_photo(*args, **kwargs):
        result = original(*args, **kwargs)
        from schulpilot.config import settings

        with DB() as db:
            image = settings.data_dir / "uploads" / db.get(Material, page_id).path
        image.write_bytes(b"different synthetic image")
        return result

    monkeypatch.setattr(worker, "request_provider", changed_photo)
    worker._process(job_id)
    with DB() as db:
        assert db.get(Job, job_id).status == "failed"
        assert not db.get(Material, page_id).content
        usage = db.scalar(select(Usage).where(Usage.job_id == job_id))
        assert usage.status == "failed_billed" and usage.cost_micros == 17
    assert len(pipeline["calls"]) == 1
