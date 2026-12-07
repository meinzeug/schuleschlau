"""Read-only learning status for one current auto-notebook source."""
import pytest
from conftest import create_child
from schulpilot import notebook_auto
from schulpilot.db import DB, Attempt, Job, LearningUnit, Material, UnitSource, Usage
from schulpilot.notebook_auto_models import NotebookAutoIntent
from sqlalchemy import func, select
from test_notebook_auto import prepare as arm

pytest_plugins = ["test_notebook_practice", "test_material_auto_review"]


def prepare(book):
    from schulpilot.db import now
    result = arm(book)
    with DB.begin() as db:
        db.get(LearningUnit, book.old_id).completed = int(now())
    return result


def counts(child):
    with DB() as db:
        return tuple(db.scalar(select(func.count()).select_from(model).where(
            model.child_id == child)) for model in (Job, Usage, LearningUnit))


def item(book):
    response = book.client.get(f"/api/children/{book.child['id']}/learning?section=ready")
    assert response.status_code == 200, response.text
    return next(row for row in response.json()["items"] if row["kind"] == "material" and row["id"] == book.refs[0]["id"])


def test_pending_is_read_only_and_old_client_cannot_make_duplicate_job(notebook):
    intent_id, _ = prepare(notebook)
    assert intent_id
    before = counts(notebook.child["id"])
    for _ in range(3):
        assert item(notebook)["automatic_preparation"] == {"status": "pending"}
    response = notebook.client.post(f"/api/children/{notebook.child['id']}/units",
        json={"material_id": notebook.refs[0]["id"]}, headers={"Idempotency-Key": "stale-list-00000001"})
    assert response.status_code == 409
    assert counts(notebook.child["id"]) == before


@pytest.mark.parametrize("job_status,expected", [("queued", "queued"), ("running", "running"),
                                                ("failed", "blocked"), ("completed", "ready")])
def test_matching_auto_job_status_is_scoped_and_read_only(notebook, job_status, expected):
    intent_id, _ = prepare(notebook)
    notebook_auto.advance_one()
    with DB.begin() as db:
        intent = db.get(NotebookAutoIntent, intent_id)
        job = db.get(Job, intent.job_id)
        assert job and job.child_id == notebook.child["id"]
        job.status = job_status
        if job_status == "completed":
            job.result = {"unit_id": notebook.old_id}
            db.add(UnitSource(unit_id=notebook.old_id, material_id=intent.material_id, revision=intent.revision))
        job_id = job.id
    before = counts(notebook.child["id"])
    status = item(notebook)["automatic_preparation"]
    assert status == {"status": expected, "job_id": job_id}
    assert counts(notebook.child["id"]) == before


def test_failed_unreserved_intent_has_no_job_link_or_silent_retry(notebook):
    intent_id, _ = prepare(notebook)
    with DB.begin() as db:
        db.get(NotebookAutoIntent, intent_id).status = "blocked"
    before = counts(notebook.child["id"])
    assert item(notebook)["automatic_preparation"] == {"status": "blocked"}
    assert counts(notebook.child["id"]) == before


def test_completed_job_without_matching_saved_round_is_not_reported_ready(notebook):
    intent_id, _ = prepare(notebook)
    notebook_auto.advance_one()
    with DB.begin() as db:
        intent = db.get(NotebookAutoIntent, intent_id)
        job = db.get(Job, intent.job_id)
        job.status, job.result = "completed", {"unit_id": notebook.old_id}
    assert item(notebook)["automatic_preparation"] == {"status": "blocked"}


@pytest.mark.parametrize("unit_id", [None, 42, True, [], {"malformed": "unit"}])
def test_completed_job_with_invalid_unit_id_stays_readable_and_blocked(notebook, unit_id):
    intent_id, _ = prepare(notebook)
    notebook_auto.advance_one()
    with DB.begin() as db:
        intent = db.get(NotebookAutoIntent, intent_id)
        job = db.get(Job, intent.job_id)
        job.status, job.result = "completed", {"unit_id": unit_id}
    before = counts(notebook.child["id"])
    assert item(notebook)["automatic_preparation"] == {"status": "blocked"}
    assert counts(notebook.child["id"]) == before


@pytest.mark.parametrize("legacy", [False, True])
def test_failed_job_exposes_only_current_source_and_explicit_manual_start(notebook, legacy):
    intent_id, _ = prepare(notebook)
    notebook_auto.advance_one()
    with DB.begin() as db:
        intent = db.get(NotebookAutoIntent, intent_id)
        job = db.get(Job, intent.job_id)
        if legacy:
            job.payload = {key: value for key, value in job.payload.items() if key != "automatic_notebook_intent"}
        job.status = "failed"
        job_id = job.id
    notebook_auto.advance_one()
    before = counts(notebook.child["id"])
    for _ in range(2):
        status = notebook.client.get(f"/api/jobs/{job_id}")
        assert status.status_code == 200
        assert status.json()["notebook_retry_material_id"] == notebook.refs[0]["id"]
    assert counts(notebook.child["id"]) == before
    response = notebook.client.post(f"/api/children/{notebook.child['id']}/units",
        json={"material_id": notebook.refs[0]["id"]}, headers={"Idempotency-Key": "explicit-later-123456"})
    assert response.status_code == 202, response.text
    assert counts(notebook.child["id"])[0] == before[0] + 1
    with DB.begin() as db:
        db.get(Material, notebook.refs[0]["id"]).revision += 1
    assert notebook.client.get(f"/api/jobs/{job_id}").json()["notebook_retry_material_id"] is None


@pytest.mark.parametrize("inconsistency", ["origin", "idempotency", "duplicate"])
def test_failed_job_with_unverified_origin_has_no_retry_link(notebook, inconsistency):
    intent_id, _ = prepare(notebook)
    notebook_auto.advance_one()
    with DB.begin() as db:
        intent = db.get(NotebookAutoIntent, intent_id)
        job = db.get(Job, intent.job_id)
        job.status = "failed"
        job_id = job.id
        if inconsistency == "origin":
            job.payload = {**job.payload, "completion_origin": {}}
        elif inconsistency == "idempotency":
            job.idempotency = "inconsistent-notebook-job"
        else:
            db.add(NotebookAutoIntent(child_id=intent.child_id, material_id=notebook.refs[1]["id"],
                revision=notebook.refs[1]["revision"], user_id=intent.user_id, session_id=intent.session_id,
                family_id=intent.family_id, selection={}, status="blocked", job_id=job_id))
    before = counts(notebook.child["id"])
    assert item(notebook)["automatic_preparation"] == {"status": "blocked"}
    response = notebook.client.get(f"/api/jobs/{job_id}")
    assert response.status_code == 200
    assert response.json()["notebook_retry_material_id"] is None
    assert counts(notebook.child["id"]) == before


def test_explicit_parent_assignment_not_blocked_by_pending_auto_intent(notebook):
    from schulpilot.db import Assignment

    prepare(notebook)
    with DB.begin() as db:
        assignment = Assignment(child_id=notebook.child["id"], material_id=notebook.refs[0]["id"],
                                kind="parent", subject="Mathematik", topic="Brüche")
        db.add(assignment)
        db.flush()
        assignment_id = assignment.id
    response = notebook.client.post(f"/api/children/{notebook.child['id']}/units",
        json={"assignment_id": assignment_id}, headers={"Idempotency-Key": "explicit-parent-12345"})
    assert response.status_code == 202, response.text


def test_explicit_multi_page_practice_not_blocked_by_pending_auto_intent(notebook):
    from test_notebook_practice import post

    prepare(notebook)
    response = post(notebook, key="explicit-multiple-pages-12345")
    assert response.status_code == 202, response.text


def test_old_revision_and_foreign_job_never_become_a_status_link(api, notebook):
    intent_id, _ = prepare(notebook)
    sibling = create_child(api, notebook.parent, username="auto-status-sibling")
    with DB.begin() as db:
        intent = db.get(NotebookAutoIntent, intent_id)
        foreign = Job(child_id=sibling["id"], kind="unit", status="running", idempotency="foreign-status-job",
                      payload={"material_id": intent.material_id, "material_revision": intent.revision})
        db.add(foreign)
        db.flush()
        intent.status, intent.job_id = "queued", foreign.id
        foreign_id = foreign.id
    status = item(notebook)["automatic_preparation"]
    assert status == {"status": "blocked"}
    assert foreign_id not in str(status)
    with DB.begin() as db:
        intent = db.get(NotebookAutoIntent, intent_id)
        db.get(Material, intent.material_id).revision += 1
    assert "automatic_preparation" not in item(notebook)


def test_other_family_cannot_read_status(api, notebook, mailbox):
    intent_id, _ = prepare(notebook)
    assert intent_id
    from conftest import HEADERS, register
    from fastapi.testclient import TestClient
    from schulpilot.main import app
    with TestClient(app, headers=HEADERS) as other:
        register(other, mailbox, email="auto-status-outsider@example.org")
        result = other.get(f"/api/children/{notebook.child['id']}/learning?section=ready")
        assert result.status_code in (403, 404)


def test_preexisting_saved_round_remains_a_separate_item(notebook):
    prepare(notebook)
    with DB.begin() as db:
        unit = db.get(LearningUnit, notebook.old_id)
        unit.status = "paused"
    response = notebook.client.get(f"/api/children/{notebook.child['id']}/learning?section=ready")
    assert response.status_code == 200
    entries = response.json()["items"]
    assert any(row["kind"] == "unit" and row["id"] == notebook.old_id for row in entries)
    assert any(row["kind"] == "material" and row.get("automatic_preparation", {}).get("status") == "pending" for row in entries)
    with DB() as db:
        assert db.scalar(select(func.count()).select_from(Attempt).where(Attempt.unit_id == notebook.old_id)) == 1


def test_random_selection_never_starts_pending_material_and_keeps_saved_round(notebook):
    from schulpilot.subject_registry import identity

    prepare(notebook)
    subject = identity("mathematik")
    url = f"/api/children/{notebook.child['id']}/learning/subjects/{subject}/random"
    before = counts(notebook.child["id"])
    response = notebook.client.get(url)
    assert response.status_code == 409
    assert counts(notebook.child["id"]) == before
    with DB.begin() as db:
        db.get(LearningUnit, notebook.old_id).status = "paused"
    response = notebook.client.get(url)
    assert response.status_code == 200, response.text
    assert response.json()["item"]["kind"] == "unit"
    assert response.json()["item"]["id"] == notebook.old_id
    assert counts(notebook.child["id"]) == before


def test_pending_intent_added_during_stale_post_blocks_before_reservation(notebook):
    import threading
    import time
    from concurrent.futures import ThreadPoolExecutor

    from schulpilot.db import Child, Session, engine
    from sqlalchemy import event, text, update

    if engine.dialect.name != "postgresql":
        pytest.skip("PostgreSQL transaction ordering")
    material_id = notebook.refs[0]["id"]
    before = counts(notebook.child["id"])
    waiting, writer_pid = threading.Event(), []
    def gate(_conn, cursor, statement, _parameters, _context, _executemany):
        if statement.lstrip().lower().startswith("update children"):
            writer_pid.append(cursor.connection.info.backend_pid)
            waiting.set()
    with DB() as db:
        db.execute(update(Child).where(Child.id == notebook.child["id"]).values(grade=Child.grade))
        child = db.get(Child, notebook.child["id"])
        page = db.get(Material, material_id)
        page.school_day_id = None
        session = db.scalar(select(Session).where(Session.user_id == notebook.actor_id).order_by(Session.created.desc()))
        notebook_auto.arm(db, child, page, {"user_id": notebook.actor_id, "session_id": session.id,
                                          "family_id": child.family_id})
        db.flush()
        event.listen(engine, "before_cursor_execute", gate)
        try:
            with ThreadPoolExecutor(max_workers=1) as pool:
                task = pool.submit(notebook.client.post, f"/api/children/{child.id}/units",
                    json={"material_id": material_id}, headers={"Idempotency-Key": "stale-wait-1234567"})
                try:
                    assert waiting.wait(15)
                    deadline = time.monotonic() + 10
                    blocked = False
                    while time.monotonic() < deadline:
                        with DB() as observer:
                            blocked = bool(observer.scalar(text("select cardinality(pg_blocking_pids(:pid)) > 0"),
                                                           {"pid": writer_pid[0]}))
                        if blocked:
                            break
                        threading.Event().wait(.02)
                    assert blocked
                finally:
                    db.commit()
                response = task.result(timeout=15)
        finally:
            event.remove(engine, "before_cursor_execute", gate)
    assert response.status_code == 409, response.text
    assert counts(notebook.child["id"]) == before


@pytest.mark.parametrize("with_known_blocked", [True, False])
def test_many_completed_intents_use_batched_source_validation(notebook, with_known_blocked):
    from schulpilot.db import Child, Session, engine
    from sqlalchemy import event

    material_ids = []
    with DB.begin() as db:
        child = db.get(Child, notebook.child["id"])
        session = db.scalar(select(Session).where(Session.user_id == notebook.actor_id)
                            .order_by(Session.created.desc()))
        for index in range(35):
            material = Material(child_id=child.id, subject="Mathematik", topic=f"Künstlich {index}",
                title="Künstliche Seite", content="Künstlicher Inhalt", confirmed=True,
                status="confirmed", purpose="notebook")
            db.add(material)
            db.flush()
            unit = LearningUnit(child_id=child.id, subject="Mathematik", topic=f"Künstlich {index}",
                explanation="Künstlich", questions=[], status="not_started", provider="fixture")
            db.add(unit)
            db.flush()
            db.add(UnitSource(unit_id=unit.id, material_id=material.id, revision=material.revision))
            job = Job(child_id=child.id, kind="unit", status="completed",
                      idempotency=f"{notebook.actor_id}:notebook-auto:{material.id}:{material.revision}",
                      payload={"material_id": material.id, "material_revision": material.revision,
                               "notebook_practice": True, "completion_origin": {"user_id": notebook.actor_id,
                                   "session_id": session.id, "family_id": child.family_id}},
                      result={"unit_id": unit.id})
            db.add(job)
            db.flush()
            db.add(NotebookAutoIntent(child_id=child.id, material_id=material.id, revision=material.revision,
                user_id=notebook.actor_id, session_id=session.id, family_id=child.family_id,
                selection={}, status="completed", job_id=job.id))
            material_ids.append(material.id)
    with DB() as db:
        child = db.get(Child, notebook.child["id"])
        rows = [{"id": ident, "kind": "material"} for ident in material_ids]
        statements = []
        def count_sql(_conn, _cursor, statement, _parameters, _context, _executemany):
            if statement.lstrip().upper().startswith("SELECT"):
                statements.append(statement)
        event.listen(engine, "before_cursor_execute", count_sql)
        try:
            notebook_auto.annotate_plan(db, child, [rows], blocked_unit_ids=set() if with_known_blocked else None)
        finally:
            event.remove(engine, "before_cursor_execute", count_sql)
        assert len(statements) <= (2 if with_known_blocked else 3)
        assert len(rows) == 35
        assert all(row["automatic_preparation"]["status"] == "ready" for row in rows)


@pytest.mark.parametrize("unit_status", ["active", "paused", "not_started"])
def test_existing_open_round_for_secondary_page_is_directly_reachable(notebook, unit_status):
    intent_id, _ = prepare(notebook)
    with DB.begin() as db:
        unit = db.get(LearningUnit, notebook.old_id)
        unit.status, unit.completed, unit.material_id = unit_status, None, None
        page = db.get(Material, notebook.refs[0]["id"])
        db.add(UnitSource(unit_id=unit.id, material_id=page.id, revision=page.revision))
        original_answer = db.scalar(select(Attempt.answer).where(Attempt.unit_id == unit.id))
    before = counts(notebook.child["id"])
    notebook_auto.advance_one()
    with DB() as db:
        intent = db.get(NotebookAutoIntent, intent_id)
        assert intent.status == "completed" and intent.job_id is None
    for _ in range(3):
        notebook_auto.advance_one()
        assert item(notebook)["automatic_preparation"] == {"status": "ready", "unit_id": notebook.old_id}
    assert counts(notebook.child["id"]) == before
    with DB() as db:
        assert db.scalar(select(Attempt.answer).where(Attempt.unit_id == notebook.old_id)) == original_answer


@pytest.mark.parametrize("unit_status", ["active", "paused", "not_started"])
def test_reused_round_projection_excludes_foreign_stale_future_and_deferred(api, notebook, unit_status):
    from schulpilot.db import Assignment, Child, LearningMemory
    from schulpilot.learning import local_day

    intent_id, _ = prepare(notebook)
    sibling = create_child(api, notebook.parent, username="auto-other-child")
    with DB.begin() as db:
        intent = db.get(NotebookAutoIntent, intent_id)
        intent.status, intent.job_id = "completed", None
        child = db.get(Child, notebook.child["id"])
        page = db.get(Material, notebook.refs[0]["id"])
        unit = db.get(LearningUnit, notebook.old_id)
        unit.status, unit.completed, unit.material_id = unit_status, None, None
        ref = UnitSource(unit_id=unit.id, material_id=page.id, revision=page.revision)
        db.add(ref)
        db.flush()

        def view():
            rows = [{"id": page.id, "kind": "material"}]
            notebook_auto.annotate_plan(db, child, [rows])
            return rows[0].get("automatic_preparation")

        assert view() == {"status": "ready", "unit_id": unit.id}
        unit.not_before = "9999-12-31"
        assert view() is None
        unit.not_before = None
        future = Assignment(child_id=child.id, kind="parent", subject="Mathematik", topic="Künstlich",
                            scheduled_for="9999-12-31")
        db.add(future)
        db.flush()
        unit.assignment_id = future.id
        assert view() is None
        future.scheduled_for = "2000-01-01"
        assert view() == {"status": "ready", "unit_id": unit.id}
        future.scheduled_for = local_day(child).isoformat()
        assert view() == {"status": "ready", "unit_id": unit.id}
        future.scheduled_for = None
        assert view() == {"status": "ready", "unit_id": unit.id}
        future.child_id = sibling["id"]
        assert view() is None
        future.child_id = child.id
        unit.assignment_id = None
        ref.revision += 1
        assert view() is None
        ref.revision -= 1
        unit.child_id = sibling["id"]
        assert view() is None
        unit.child_id = child.id
        unit.status = "completed"
        assert view() is None
        unit.status = unit_status
        original_kind = unit.round_kind
        unit.round_kind = "vocabulary"
        assert view() is None
        unit.round_kind = original_kind
        original_explanation = unit.explanation
        unit.explanation = "oops bad character need fix"
        assert view() is None
        unit.explanation = original_explanation
        blocked_rows = [{"id": page.id, "kind": "material"}]
        notebook_auto.annotate_plan(db, child, [blocked_rows], blocked_unit_ids={unit.id})
        assert "automatic_preparation" not in blocked_rows[0]
        memory = LearningMemory(unit_id=unit.id, child_id=child.id, source_signature="a" * 64,
                                working={"round_deferral": {"reason": "already_done"}})
        db.add(memory)
        db.flush()
        assert view() is None


def test_many_reused_ready_rounds_keep_batched_status_queries(notebook):
    from schulpilot.db import Child, engine
    from sqlalchemy import event

    page_ids = []
    with DB.begin() as db:
        child = db.get(Child, notebook.child["id"])
        for index in range(35):
            page = Material(child_id=child.id, subject="Mathematik", topic=f"Künstlich {index}",
                            title="Künstliche Seite", content="Künstlicher Inhalt", confirmed=True,
                            status="confirmed", purpose="notebook")
            db.add(page)
            db.flush()
            unit = LearningUnit(child_id=child.id, subject="Mathematik", topic=f"Künstlich {index}",
                                explanation="Künstlich", questions=[], status="not_started", provider="fixture")
            db.add(unit)
            db.flush()
            db.add(UnitSource(unit_id=unit.id, material_id=page.id, revision=page.revision))
            db.add(NotebookAutoIntent(child_id=child.id, material_id=page.id, revision=page.revision,
                                     family_id=child.family_id, selection={}, status="completed", job_id=None))
            page_ids.append(page.id)
    with DB() as db:
        child = db.get(Child, notebook.child["id"])
        rows = [{"id": page_id, "kind": "material"} for page_id in page_ids]
        statements = []
        def count_sql(_conn, _cursor, statement, _parameters, _context, _executemany):
            if statement.lstrip().upper().startswith("SELECT"):
                statements.append(statement)
        event.listen(engine, "before_cursor_execute", count_sql)
        try:
            notebook_auto.annotate_plan(db, child, [rows], blocked_unit_ids=set())
        finally:
            event.remove(engine, "before_cursor_execute", count_sql)
        assert len(statements) <= 2
        assert all(row["automatic_preparation"]["status"] == "ready" for row in rows)


@pytest.mark.parametrize("unit_status,newer_status", [
    ("active", "paused"), ("active", "not_started"), ("paused", "not_started"),
])
def test_reused_active_round_takes_precedence_over_newer_unstarted_round(notebook, unit_status, newer_status):
    from schulpilot.db import Child

    intent_id, _ = prepare(notebook)
    with DB.begin() as db:
        intent = db.get(NotebookAutoIntent, intent_id)
        intent.status, intent.job_id = "completed", None
        child = db.get(Child, notebook.child["id"])
        page = db.get(Material, notebook.refs[0]["id"])
        active = db.get(LearningUnit, notebook.old_id)
        active.status, active.completed, active.material_id, active.created = unit_status, None, None, 100
        newer = LearningUnit(child_id=child.id, subject=page.subject, topic="Künstliche neue Runde",
                             explanation="Künstlich", questions=[], status=newer_status, provider="fixture",
                             created=200)
        db.add(newer)
        db.flush()
        db.add_all([UnitSource(unit_id=unit.id, material_id=page.id, revision=page.revision)
                    for unit in (active, newer)])
        db.flush()
        rows = [{"id": page.id, "kind": "material"}]
        notebook_auto.annotate_plan(db, child, [rows], blocked_unit_ids=set())
        assert rows[0]["automatic_preparation"] == {"status": "ready", "unit_id": active.id}


def test_future_parent_round_is_not_advertised_ready_in_learning_api(notebook):
    from schulpilot.db import Assignment

    intent_id, _ = prepare(notebook)
    with DB.begin() as db:
        unit = db.get(LearningUnit, notebook.old_id)
        unit.status, unit.completed, unit.material_id = "not_started", None, None
        page = db.get(Material, notebook.refs[0]["id"])
        future = Assignment(child_id=notebook.child["id"], kind="parent", subject="Mathematik",
                            topic="Künstlich", scheduled_for="9999-12-31")
        db.add(future)
        db.flush()
        unit.assignment_id = future.id
        db.add(UnitSource(unit_id=unit.id, material_id=page.id, revision=page.revision))
        original_answer = db.scalar(select(Attempt.answer).where(Attempt.unit_id == unit.id))
    before = counts(notebook.child["id"])
    notebook_auto.advance_one()
    with DB() as db:
        assert db.get(NotebookAutoIntent, intent_id).status == "completed"
    for _ in range(3):
        assert "automatic_preparation" not in item(notebook)
        notebook_auto.advance_one()
    assert counts(notebook.child["id"]) == before
    with DB() as db:
        assert db.scalar(select(Attempt.answer).where(Attempt.unit_id == notebook.old_id)) == original_answer


def test_future_assigned_round_does_not_hide_another_due_round(notebook):
    from schulpilot.db import Assignment, Child

    intent_id, _ = prepare(notebook)
    with DB.begin() as db:
        intent = db.get(NotebookAutoIntent, intent_id)
        intent.status, intent.job_id = "completed", None
        child = db.get(Child, notebook.child["id"])
        page = db.get(Material, notebook.refs[0]["id"])
        future = Assignment(child_id=child.id, kind="parent", subject="Mathematik", topic="Künstlich",
                            scheduled_for="9999-12-31")
        db.add(future)
        db.flush()
        deferred = db.get(LearningUnit, notebook.old_id)
        deferred.status, deferred.completed, deferred.assignment_id = "active", None, future.id
        ready = LearningUnit(child_id=child.id, subject="Mathematik", topic="Künstliche Runde",
                             explanation="Künstlich", questions=[], status="not_started", provider="fixture")
        db.add(ready)
        db.flush()
        db.add_all([UnitSource(unit_id=unit.id, material_id=page.id, revision=page.revision)
                    for unit in (deferred, ready)])
        db.flush()
        rows = [{"id": page.id, "kind": "material"}]
        notebook_auto.annotate_plan(db, child, [rows], blocked_unit_ids=set())
        assert rows[0]["automatic_preparation"] == {"status": "ready", "unit_id": ready.id}


@pytest.mark.parametrize("reason", ["date", "assignment", "deferred", "vocabulary", "legacy_content"])
def test_completed_auto_job_cannot_offer_a_saved_round_that_is_not_open(notebook, reason):
    from schulpilot.db import Assignment, LearningMemory

    intent_id, _ = prepare(notebook)
    notebook_auto.advance_one()
    with DB.begin() as db:
        intent = db.get(NotebookAutoIntent, intent_id)
        job = db.get(Job, intent.job_id)
        assert job is not None
        unit = db.get(LearningUnit, notebook.old_id)
        unit.status, unit.completed = "not_started", None
        job.status, job.result = "completed", {"unit_id": unit.id}
        db.add(UnitSource(unit_id=unit.id, material_id=intent.material_id, revision=intent.revision))
        job_id = job.id
    before = counts(notebook.child["id"])
    assert item(notebook)["automatic_preparation"] == {"status": "ready", "job_id": job_id}
    with DB.begin() as db:
        unit = db.get(LearningUnit, notebook.old_id)
        original_explanation = unit.explanation
        original_kind = unit.round_kind
        if reason == "date":
            unit.not_before = "9999-12-31"
        elif reason == "assignment":
            assignment = Assignment(child_id=unit.child_id, kind="parent", subject=unit.subject,
                                    topic="Künstlicher Auftrag", scheduled_for="9999-12-31")
            db.add(assignment)
            db.flush()
            unit.assignment_id = assignment.id
        elif reason == "deferred":
            db.add(LearningMemory(unit_id=unit.id, child_id=unit.child_id, source_signature="a" * 64,
                                 working={"round_deferral": {"reason": "already_done"}}))
        elif reason == "vocabulary":
            unit.round_kind = "vocabulary"
        else:
            unit.explanation = "oops bad character need fix"

    # The source remains available; it no longer links to an unavailable
    # learning round. Reading this status does not rerun or rewrite the job.
    for _ in range(2):
        assert item(notebook)["automatic_preparation"] == {"status": "blocked"}
        response = notebook.client.get(f"/api/jobs/{job_id}")
        assert response.status_code == 200
        shown = response.json()
        assert shown["status"] == "completed" and shown["result"] is None
        assert shown["notebook_hold"] == {"material_id": notebook.refs[0]["id"]}
    if reason == "date":
        parent = notebook.parent_api.get(f"/api/jobs/{job_id}")
        assert parent.status_code == 200
        assert "notebook_hold" not in parent.json() and parent.json()["result"] == {"unit_id": notebook.old_id}
    assert counts(notebook.child["id"]) == before
    with DB.begin() as db:
        saved = db.get(Job, job_id)
        assert saved.status == "completed" and saved.result == {"unit_id": notebook.old_id}
        assert db.get(NotebookAutoIntent, intent_id).status == "queued"
        unit = db.get(LearningUnit, notebook.old_id)
        unit.not_before, unit.assignment_id = None, None
        unit.round_kind, unit.explanation = original_kind, original_explanation
        memory = db.get(LearningMemory, unit.id)
        if memory:
            memory.working = {}
    assert item(notebook)["automatic_preparation"] == {"status": "ready", "job_id": job_id}
    shown = notebook.client.get(f"/api/jobs/{job_id}").json()
    assert "notebook_hold" not in shown and shown["result"] == {"unit_id": notebook.old_id}
    assert counts(notebook.child["id"]) == before


def test_completed_old_job_link_never_offers_a_changed_source(notebook):
    intent_id, _ = prepare(notebook)
    notebook_auto.advance_one()
    with DB.begin() as db:
        intent = db.get(NotebookAutoIntent, intent_id)
        job = db.get(Job, intent.job_id)
        unit = db.get(LearningUnit, notebook.old_id)
        unit.status, unit.completed = "not_started", None
        job.status, job.result = "completed", {"unit_id": unit.id}
        db.add(UnitSource(unit_id=unit.id, material_id=intent.material_id, revision=intent.revision))
        db.get(Material, intent.material_id).revision += 1
        job_id = job.id
    before = counts(notebook.child["id"])
    shown = notebook.client.get(f"/api/jobs/{job_id}").json()
    assert shown["notebook_hold"] == {"material_id": None} and shown["result"] is None
    with DB() as db:
        assert db.get(Job, job_id).result == {"unit_id": notebook.old_id}
    assert counts(notebook.child["id"]) == before


@pytest.mark.parametrize("linked_job", [True, False], ids=["job", "reused"])
@pytest.mark.parametrize("damage", ["revision", "unconfirmed", "foreign", "exam"])
def test_secondary_source_must_be_current_before_offering_round(api, notebook, linked_job, damage):
    sibling = create_child(api, notebook.parent, username="synthetic-secondary-other") if damage == "foreign" else None
    intent_id, _ = prepare(notebook)
    if linked_job:
        notebook_auto.advance_one()
    with DB.begin() as db:
        intent = db.get(NotebookAutoIntent, intent_id)
        unit = db.get(LearningUnit, notebook.old_id)
        unit.status, unit.completed = "not_started", None
        for ref in notebook.refs:
            db.add(UnitSource(unit_id=unit.id, material_id=ref["id"], revision=ref["revision"]))
        if linked_job:
            job = db.get(Job, intent.job_id)
            job.status, job.result = "completed", {"unit_id": unit.id}
            job_id = job.id
        original = list(db.execute(select(Attempt.id, Attempt.answer).where(Attempt.unit_id == unit.id)))
    if not linked_job:
        notebook_auto.advance_one()
    ready = {"status": "ready", **({"job_id": job_id} if linked_job else {"unit_id": notebook.old_id})}
    assert item(notebook)["automatic_preparation"] == ready
    before = counts(notebook.child["id"])
    second = notebook.refs[1]
    with DB.begin() as db:
        page = db.get(Material, second["id"])
        if damage == "revision":
            page.revision += 1
        elif damage == "unconfirmed":
            page.confirmed = False
        elif damage == "exam":
            page.purpose = "exam"
        else:
            page.child_id = sibling["id"]

    for _ in range(2):
        result = item(notebook).get("automatic_preparation")
        if linked_job:
            assert result == {"status": "blocked"}
            response = notebook.client.get(f"/api/jobs/{job_id}")
            assert response.status_code == 200
            assert response.json()["result"] is None
            assert response.json()["notebook_hold"] == {"material_id": notebook.refs[0]["id"]}
        else:
            assert result is None

    with DB.begin() as db:
        page = db.get(Material, second["id"])
        page.child_id, page.revision, page.confirmed = notebook.child["id"], second["revision"], True
        page.purpose = "notebook"
        assert list(db.execute(select(Attempt.id, Attempt.answer).where(Attempt.unit_id == notebook.old_id))) == original
        if linked_job:
            assert db.get(Job, job_id).result == {"unit_id": notebook.old_id}
    assert item(notebook)["automatic_preparation"] == ready
    assert counts(notebook.child["id"]) == before



@pytest.mark.parametrize("final_job_status", ["completed", "failed"])
@pytest.mark.parametrize("change", ["exam", "school_day"])
def test_standalone_auto_links_stop_after_primary_source_moves(notebook, final_job_status, change):
    from schulpilot.db import Child, SchoolDay

    intent_id, _ = prepare(notebook)
    notebook_auto.advance_one()
    with DB.begin() as db:
        intent = db.get(NotebookAutoIntent, intent_id)
        page = db.get(Material, intent.material_id)
        job = db.get(Job, intent.job_id)
        job.status = final_job_status
        job_id, page_id, revision = job.id, page.id, page.revision
        if final_job_status == "completed":
            unit = db.get(LearningUnit, notebook.old_id)
            unit.status, unit.completed = "not_started", None
            job.result = {"unit_id": unit.id}
            db.add(UnitSource(unit_id=unit.id, material_id=page_id, revision=revision))
    before = counts(notebook.child["id"])
    shown = notebook.client.get(f"/api/jobs/{job_id}").json()
    if final_job_status == "completed":
        assert shown["result"] == {"unit_id": notebook.old_id}
    else:
        assert shown["notebook_retry_material_id"] == page_id

    with DB.begin() as db:
        page = db.get(Material, page_id)
        if change == "exam":
            page.purpose = "exam"
        else:
            day = SchoolDay(child_id=page.child_id, school_date="2000-01-03")
            db.add(day)
            db.flush()
            page.school_day_id = day.id
        db.flush()
        child = db.get(Child, page.child_id)
        row = {"kind": "material", "id": page_id}
        notebook_auto.annotate_plan(db, child, [[row]])
        assert "automatic_preparation" not in row
    shown = notebook.client.get(f"/api/jobs/{job_id}").json()
    assert shown["notebook_retry_material_id"] is None
    if final_job_status == "completed":
        assert shown["result"] is None and shown["notebook_hold"] == {"material_id": None}
        notebook_auto.advance_one()
        with DB() as db:
            assert db.get(NotebookAutoIntent, intent_id).status == "blocked"
            assert db.get(Job, job_id).result == {"unit_id": notebook.old_id}

    with DB.begin() as db:
        page = db.get(Material, page_id)
        assert page.revision == revision
        page.purpose, page.school_day_id = "notebook", None
    shown = notebook.client.get(f"/api/jobs/{job_id}").json()
    if final_job_status == "completed":
        # Reconciliation has already quarantined this receipt; moving the
        # material back does not silently reopen it or schedule another job.
        assert shown["result"] is None and shown["notebook_hold"] == {"material_id": page_id}
        with DB() as db:
            assert db.get(Job, job_id).result == {"unit_id": notebook.old_id}
    else:
        assert shown["notebook_retry_material_id"] == page_id
    with DB() as db:
        assert db.scalar(select(Attempt.answer).where(Attempt.unit_id == notebook.old_id)) == "Eigene künstliche Altantwort"
    assert counts(notebook.child["id"]) == before
