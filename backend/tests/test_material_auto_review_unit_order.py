"""Synthetic countercheck, stored learning evidence and real PostgreSQL locks."""
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from schulpilot import material_review as review
from schulpilot.db import DB, Attempt, Child, Job, LearningUnit, Material, Session, UnitSource, Usage, User, engine
from schulpilot.providers import ProviderError, Result
from schulpilot.source_lineage_models import SourceInvalidation, SourceRevision
from sqlalchemy import event, func, select, update
from test_material_auto_review import first, upload
from test_stage_evidence_writer_lock import wait_for_db_lock

pytest_plugins = ["test_material_auto_review"]
pytestmark = pytest.mark.skipif(engine.dialect.name != "postgresql", reason="PostgreSQL real lock ordering")


def queued(pipeline):
    page = upload(pipeline)
    first(pipeline, page)
    review.advance_one()
    from schulpilot.worker import claim
    with DB() as db:
        identifier = claim(db)
        assert identifier and db.get(Job, identifier).payload.get(review.KEY)
    return page["id"], identifier


def add_unit(db, child_id, material_id):
    material = db.get(Material, material_id)
    unit = LearningUnit(child_id=child_id, material_id=material_id, subject=material.subject or "Mathematik",
        topic=material.topic or "Künstlich", explanation="Künstlich", status="paused", provider="fixture",
        questions=[{"id": "q1", "type": "short", "prompt": "Was ist ein Nenner?", "answer": "unten",
                    "options": [], "accepted": [], "hints": [], "explanation": "Künstlich."}])
    db.add(unit)
    db.flush()
    db.add(UnitSource(unit_id=unit.id, material_id=material.id, revision=material.revision))
    attempt = Attempt(unit_id=unit.id, question_id="q1", answer="synthetische Antwort", outcome="incorrect",
                      assisted=False, evaluation={"attempt_number": 1})
    db.add(attempt)
    db.flush()
    return unit.id, attempt.id, material.revision


def test_success_waits_for_unit_then_marks_old_source_without_changing_answers(pipeline):
    page_id, job_id = queued(pipeline)
    with DB.begin() as db:
        unit_id, attempt_id, revision = add_unit(db, pipeline["child"]["id"], page_id)
    waiting, pids = threading.Event(), []
    def gate(_conn, cursor, statement, _params, _context, _executemany):
        if "from learning_units" in statement.lower() and "for update" in statement.lower():
            pids.append(cursor.connection.info.backend_pid)
            waiting.set()
    with DB() as holder:
        holder.execute(update(LearningUnit).where(LearningUnit.id == unit_id).values(status=LearningUnit.status))
        event.listen(engine, "before_cursor_execute", gate)
        try:
            with ThreadPoolExecutor(max_workers=1) as workers:
                pending = workers.submit(review.process, job_id)
                try:
                    assert waiting.wait(15)
                    wait_for_db_lock(pids[0])
                    assert len(pipeline["calls"]) == 2  # No Unit lock over the provider call.
                finally:
                    holder.rollback()
                pending.result(timeout=15)
        finally:
            holder.rollback()
            event.remove(engine, "before_cursor_execute", gate)
    with DB() as db:
        job, page, attempt = db.get(Job, job_id), db.get(Material, page_id), db.get(Attempt, attempt_id)
        assert job.status == "completed", job.error
        assert page.confirmed and page.revision == revision + 1
        assert (attempt.answer, attempt.outcome, attempt.assisted) == ("synthetische Antwort", "incorrect", False)
        assert db.scalar(select(SourceInvalidation.id).where(SourceInvalidation.unit_id == unit_id,
            SourceInvalidation.material_id == page_id, SourceInvalidation.current_revision == page.revision))
        usage = db.scalar(select(Usage).where(Usage.job_id == job_id))
        assert usage.status == "completed" and usage.cost_micros == 17


def test_new_unit_before_child_lock_prevents_stale_publication_and_keeps_cost(pipeline):
    page_id, job_id = queued(pipeline)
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
                pending = workers.submit(review.process, job_id)
                try:
                    assert waiting.wait(15)
                    wait_for_db_lock(pids[0])
                    unit_id, attempt_id, revision = add_unit(holder, pipeline["child"]["id"], page_id)
                finally:
                    holder.commit()
                pending.result(timeout=15)
        finally:
            holder.rollback()
            event.remove(engine, "before_cursor_execute", gate)
    with DB() as db:
        job, page, attempt = db.get(Job, job_id), db.get(Material, page_id), db.get(Attempt, attempt_id)
        assert job.status == "failed" and not page.confirmed and page.revision == revision
        assert db.get(UnitSource, (unit_id, page_id)) is not None
        assert (attempt.answer, attempt.outcome) == ("synthetische Antwort", "incorrect")
        usage = db.scalar(select(Usage).where(Usage.job_id == job_id))
        assert usage.status == "failed_billed" and usage.cost_micros == 17
        count = db.scalar(select(func.count()).select_from(Job).where(Job.child_id == pipeline["child"]["id"]))
    review.advance_one()
    with DB() as db:
        assert db.scalar(select(func.count()).select_from(Job).where(Job.child_id == pipeline["child"]["id"])) == count
    assert len(pipeline["calls"]) == 2


def test_revocation_while_waiting_unit_prevents_publication_and_preserves_charge(pipeline):
    page_id, job_id = queued(pipeline)
    with DB.begin() as db:
        unit_id, attempt_id, revision = add_unit(db, pipeline["child"]["id"], page_id)
    waiting, pids = threading.Event(), []
    def gate(_conn, cursor, statement, _params, _context, _executemany):
        if "from learning_units" in statement.lower() and "for update" in statement.lower():
            pids.append(cursor.connection.info.backend_pid)
            waiting.set()
    with DB() as holder:
        holder.execute(update(LearningUnit).where(LearningUnit.id == unit_id).values(status=LearningUnit.status))
        event.listen(engine, "before_cursor_execute", gate)
        try:
            with ThreadPoolExecutor(max_workers=1) as workers:
                pending = workers.submit(review.process, job_id)
                try:
                    assert waiting.wait(15)
                    wait_for_db_lock(pids[0])
                    with DB.begin() as db:
                        job = db.get(Job, job_id)
                        db.get(Session, job.payload[review.KEY]["origin"]["session_id"]).revoked = True
                finally:
                    holder.rollback()
                pending.result(timeout=15)
        finally:
            holder.rollback()
            event.remove(engine, "before_cursor_execute", gate)
    with DB() as db:
        job, page, attempt = db.get(Job, job_id), db.get(Material, page_id), db.get(Attempt, attempt_id)
        assert job.status == "failed" and not page.confirmed and page.revision == revision
        assert attempt.answer == "synthetische Antwort"
        assert not list(db.scalars(select(SourceRevision.id).where(SourceRevision.material_id == page_id,
            SourceRevision.cause.in_(("auto_check", "auto_check_failed")))))
        usage = db.scalar(select(Usage).where(Usage.job_id == job_id))
        assert usage.status == "failed_billed" and usage.cost_micros == 17


@pytest.mark.parametrize("held", ["user", "session"])
def test_failed_provider_settles_without_waiting_for_locked_actor(pipeline, monkeypatch, held):
    page_id, job_id = queued(pipeline)
    started, release = threading.Event(), threading.Event()
    def failure(*_args, **_kwargs):
        started.set()
        assert release.wait(15)
        raise ProviderError("Künstlicher Anbieterfehler", billing_result=Result({}, 5, 7, 19, cost_source="reported"))
    monkeypatch.setattr(review, "request_provider", failure)
    with DB() as holder:
        job = holder.get(Job, job_id)
        actor = job.payload[review.KEY]["origin"]
        model, identifier = (User, actor["user_id"]) if held == "user" else (Session, actor["session_id"])
        holder.scalar(select(model).where(model.id == identifier).with_for_update())
        with ThreadPoolExecutor(max_workers=1) as workers:
            pending = workers.submit(review.process, job_id)
            try:
                assert started.wait(15)
                release.set()
                pending.result(timeout=8)
                with DB() as db:
                    assert db.get(Job, job_id).status == "failed"
                    usage = db.scalar(select(Usage).where(Usage.job_id == job_id))
                    assert usage.status == "failed_billed" and usage.cost_micros == 19
                    assert not list(db.scalars(select(SourceRevision.id).where(SourceRevision.material_id == page_id,
                        SourceRevision.cause == "auto_check_failed")))
            finally:
                release.set()
                holder.rollback()


def test_revocation_cannot_commit_between_final_check_and_publication(pipeline, monkeypatch):
    page_id, job_id = queued(pipeline)
    reached, release, waiting = threading.Event(), threading.Event(), threading.Event()
    pids = []
    original = review.guard
    def checked(db, job, **kwargs):
        result = original(db, job, **kwargs)
        if len(pipeline["calls"]) == 2:
            reached.set()
            assert release.wait(15)
        return result
    def gate(_conn, cursor, statement, _params, _context, _executemany):
        if statement.lstrip().lower().startswith("update sessions"):
            pids.append(cursor.connection.info.backend_pid)
            waiting.set()
    def revoke():
        with DB.begin() as db:
            job = db.get(Job, job_id)
            db.execute(update(Session).where(Session.id == job.payload[review.KEY]["origin"]["session_id"])
                       .values(revoked=True))
    monkeypatch.setattr(review, "guard", checked)
    event.listen(engine, "before_cursor_execute", gate)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            result = pool.submit(review.process, job_id)
            assert reached.wait(15)
            changed = pool.submit(revoke)
            try:
                assert waiting.wait(15)
                wait_for_db_lock(pids[0])
            finally:
                release.set()
            result.result(timeout=15)
            changed.result(timeout=15)
    finally:
        release.set()
        event.remove(engine, "before_cursor_execute", gate)
    with DB() as db:
        job = db.get(Job, job_id)
        assert job.status == "completed", job.error
        assert db.get(Material, page_id).confirmed
        assert db.get(Session, job.payload[review.KEY]["origin"]["session_id"]).revoked
        usage = db.scalar(select(Usage).where(Usage.job_id == job_id))
        assert usage.status == "completed" and usage.cost_micros == 17
    assert len(pipeline["calls"]) == 2
