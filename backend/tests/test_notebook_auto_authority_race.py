"""PostgreSQL interleavings for autonomous reservation and publication."""
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from schulpilot import notebook_auto, study_authority
from schulpilot.db import DB, Attempt, Child, Job, Material, Session, Usage, User, engine
from schulpilot.notebook_auto_models import NotebookAutoIntent
from sqlalchemy import event, func, select, update
from test_notebook_auto import prepare
from test_notebook_practice import process
from test_stage_evidence_writer_lock import wait_for_db_lock

pytest_plugins = ["test_notebook_practice", "test_material_auto_review"]
pytestmark = pytest.mark.skipif(engine.dialect.name != "postgresql", reason="PostgreSQL real row locks")


@pytest.mark.parametrize("actor", ["user", "session"])
def test_reservation_holds_current_authority_until_commit(notebook, monkeypatch, actor):
    intent_id, session_id = prepare(notebook)
    validated, release, waiting, pids = threading.Event(), threading.Event(), threading.Event(), []
    original = study_authority.validate

    def checked(db, child, authority):
        result = original(db, child, authority)
        if not validated.is_set():
            validated.set()
            assert release.wait(15)
        return result

    def gate(_conn, cursor, statement, _params, _context, _executemany):
        if statement.lstrip().lower().startswith("update " + ("users" if actor == "user" else "sessions")):
            pids.append(cursor.connection.info.backend_pid)
            waiting.set()

    def revoke():
        with DB.begin() as db:
            if actor == "user":
                db.execute(update(User).where(User.id == notebook.actor_id).values(disabled=True))
            else:
                db.execute(update(Session).where(Session.id == session_id).values(revoked=True))

    monkeypatch.setattr(study_authority, "validate", checked)
    event.listen(engine, "before_cursor_execute", gate)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            scheduled = pool.submit(notebook_auto.advance_one)
            try:
                assert validated.wait(15)
                revoked = pool.submit(revoke)
                assert waiting.wait(15)
                wait_for_db_lock(pids[0])
            finally:
                release.set()
            scheduled.result(timeout=15)
            revoked.result(timeout=15)
    finally:
        release.set()
        event.remove(engine, "before_cursor_execute", gate)
    with DB() as db:
        intent = db.get(NotebookAutoIntent, intent_id)
        assert intent.status == "queued"
        job_id = intent.job_id
        assert db.scalar(select(func.count()).select_from(Usage).where(Usage.job_id == job_id)) == 1
        old_answers = db.scalar(select(func.count()).select_from(Attempt))
    result, calls = process(notebook, monkeypatch, job_id, 3)
    assert result["status"] == "failed" and result["cost"] == 0 and calls == []
    with DB() as db:
        assert db.scalar(select(func.count()).select_from(Attempt)) == old_answers


@pytest.mark.parametrize("actor", ["user", "session"])
def test_busy_account_defers_reservation_without_job_or_cost(notebook, actor):
    intent_id, session_id = prepare(notebook)
    with DB() as holder:
        if actor == "user":
            holder.execute(update(User).where(User.id == notebook.actor_id).values(disabled=User.disabled))
        else:
            holder.execute(update(Session).where(Session.id == session_id).values(revoked=Session.revoked))
        try:
            with ThreadPoolExecutor(max_workers=1) as pool:
                pool.submit(notebook_auto.advance_one).result(timeout=15)
            with DB() as db:
                assert db.get(NotebookAutoIntent, intent_id).status == "pending"
                assert db.scalar(select(func.count()).select_from(Job).where(Job.child_id == notebook.child["id"])) == 0
                assert db.scalar(select(func.count()).select_from(Usage).where(Usage.child_id == notebook.child["id"])) == 0
        finally:
            holder.rollback()
    notebook_auto.advance_one()
    with DB() as db:
        assert db.get(NotebookAutoIntent, intent_id).status == "queued"


def test_source_revised_before_child_lock_cannot_reserve(notebook):
    intent_id, _ = prepare(notebook)
    waiting, pids = threading.Event(), []

    def gate(_conn, cursor, statement, _params, _context, _executemany):
        if statement.lstrip().lower().startswith("update children"):
            pids.append(cursor.connection.info.backend_pid)
            waiting.set()

    with DB() as holder:
        holder.execute(update(Child).where(Child.id == notebook.child["id"]).values(grade=Child.grade))
        event.listen(engine, "before_cursor_execute", gate)
        try:
            with ThreadPoolExecutor(max_workers=1) as pool:
                pending = pool.submit(notebook_auto.advance_one)
                try:
                    assert waiting.wait(15)
                    wait_for_db_lock(pids[0])
                    holder.get(Material, notebook.refs[0]["id"]).revision += 1
                finally:
                    holder.commit()
                pending.result(timeout=15)
        finally:
            holder.rollback()
            event.remove(engine, "before_cursor_execute", gate)
    with DB() as db:
        assert db.get(NotebookAutoIntent, intent_id).status == "blocked"
        assert db.scalar(select(func.count()).select_from(Job).where(Job.child_id == notebook.child["id"])) == 0
        assert db.scalar(select(func.count()).select_from(Usage).where(Usage.child_id == notebook.child["id"])) == 0


def test_publication_holds_user_against_disabling_after_final_check(notebook, monkeypatch):
    from schulpilot import worker

    intent_id, _ = prepare(notebook)
    notebook_auto.advance_one()
    with DB() as db:
        job_id = db.get(NotebookAutoIntent, intent_id).job_id
        before = db.scalar(select(func.count()).select_from(Attempt))
    original = worker.validate_submission_authority
    calls, waiting, pids = [], threading.Event(), []

    def gate(_conn, cursor, statement, _params, _context, _executemany):
        if statement.lstrip().lower().startswith("update users"):
            pids.append(cursor.connection.info.backend_pid)
            waiting.set()

    def disable():
        with DB.begin() as db:
            db.execute(update(User).where(User.id == notebook.actor_id).values(disabled=True))

    with ThreadPoolExecutor(max_workers=1) as pool:
        def checked(db, job):
            original(db, job)
            calls.append(True)
            if len(calls) == 2:
                pending.append(pool.submit(disable))
                assert waiting.wait(15)
                wait_for_db_lock(pids[0])

        pending = []
        monkeypatch.setattr(worker, "validate_submission_authority", checked)
        event.listen(engine, "before_cursor_execute", gate)
        try:
            result, provider_calls = process(notebook, monkeypatch, job_id, 3)
            assert result["status"] == "completed" and result["cost"] == 200
            assert len(provider_calls) == 1
            pending[0].result(timeout=15)
        finally:
            event.remove(engine, "before_cursor_execute", gate)
    with DB() as db:
        assert db.get(User, notebook.actor_id).disabled
        assert db.scalar(select(func.count()).select_from(Attempt)) == before


def test_publication_rejects_another_valid_family_actor(notebook, monkeypatch):
    intent_id, _ = prepare(notebook)
    notebook_auto.advance_one()
    with DB.begin() as db:
        intent = db.get(NotebookAutoIntent, intent_id)
        job = db.get(Job, intent.job_id)
        parent_session = db.scalar(select(Session).where(Session.user_id == notebook.parent["id"]))
        job.payload = {**job.payload, "completion_origin": {"version": 1,
            "user_id": notebook.parent["id"], "session_id": parent_session.id, "family_id": intent.family_id}}
        job_id = job.id
        before = db.scalar(select(func.count()).select_from(Attempt))
    result, calls = process(notebook, monkeypatch, job_id, 3)
    assert result["status"] == "failed" and result["cost"] == 0 and calls == []
    with DB() as db:
        assert db.scalar(select(func.count()).select_from(Attempt)) == before
