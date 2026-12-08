"""Grade writers take the same Child lock as automatic stage publication."""
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from schulpilot import learning_evidence_marker, worker
from schulpilot.db import DB, Assignment, Child, Job, SchoolGrade, Session, User, engine
from schulpilot.school_day import planning_fingerprint
from sqlalchemy import event, select, update
from test_grades import mark
from test_notebook_practice import stored_learning_evidence
from test_stage_evidence_writer_lock import start, wait_for_db_lock

pytest_plugins = ["test_study_path"]
pytestmark = pytest.mark.skipif(engine.dialect.name != "postgresql", reason="PostgreSQL locking")


def write_grade(api, action, child_id, grade):
    path = f"/api/children/{child_id}/grades"
    match action:
        case "create":
            return api.post(path, json=mark(child_id, value=2))
        case "edit":
            return api.put(path + "/" + grade["id"], json=mark(child_id, value=2, revision=grade["revision"]))
        case "settings":
            return api.put(f"/api/children/{child_id}/grade-settings", json={"enabled": False})
        case "goal":
            return api.post(path + "/" + grade["id"] + "/goal", json={"revision": grade["revision"]})
        case _:
            pytest.fail(f"Unknown synthetic scenario: {action}")


@pytest.mark.parametrize("action", ["create", "edit", "settings", "goal"])
def test_grade_writer_rechecks_revoked_parent_after_child_lock(api, household, action):
    child_id = household[1]["id"]
    existing = api.post(f"/api/children/{child_id}/grades", json=mark(child_id))
    assert existing.status_code == 201
    grade = existing.json()
    waiting = threading.Event()
    pids = []

    def gate(_conn, cursor, statement, _params, _context, _executemany):
        if statement.lstrip().lower().startswith("update children"):
            pids.append(cursor.connection.info.backend_pid)
            waiting.set()

    with DB() as holder:
        child = holder.get(Child, child_id)
        before = planning_fingerprint(holder, child)
        holder.execute(update(Child).where(Child.id == child_id).values(grade=Child.grade))
        event.listen(engine, "before_cursor_execute", gate)
        try:
            with ThreadPoolExecutor(max_workers=1) as writers:
                result = writers.submit(write_grade, api, action, child_id, grade)
                try:
                    assert waiting.wait(8), "The grade endpoint did not attempt the Child lock"
                    wait_for_db_lock(pids[0])
                    # The writer has passed initial authentication but cannot write yet.
                    with DB.begin() as auth:
                        user_id = auth.scalar(select(User.id).where(User.email == "parent@example.org"))
                        assert user_id
                        auth.execute(update(Session).where(Session.user_id == user_id).values(revoked=True))
                finally:
                    holder.rollback()
                response = result.result(timeout=15)
        finally:
            holder.rollback()
            event.remove(engine, "before_cursor_execute", gate)
    assert response.status_code == 401, response.text
    with DB() as db:
        child = db.get(Child, child_id)
        assert planning_fingerprint(db, child) == before
        row = db.get(SchoolGrade, grade["id"])
        assert (row.revision, row.assignment_id) == (grade["revision"], None)
        assert not db.scalars(select(Assignment.id).where(Assignment.child_id == child_id)).all()


@pytest.mark.parametrize("first", ["publication", "edit"])
def test_grade_edit_and_stage_publication_serialize(api, study, stage_transport, monkeypatch, first):
    child_id = study["child"]["id"]
    existing = api.post(f"/api/children/{child_id}/grades", json=mark(child_id))
    assert existing.status_code == 201
    grade = existing.json()
    _unit_id, job_id = start(study)
    evidence = stored_learning_evidence()
    provider_entered, release_provider, locked, release_writer, waiting = (
        threading.Event() for _ in range(5)
    )
    pids = []
    actual_snapshot = learning_evidence_marker.snapshot

    def held_snapshot(db, *args, **kwargs):
        marker = actual_snapshot(db, *args, **kwargs)
        if first == "publication" and stage_transport["calls"] and on_worker():
            locked.set()
            assert release_writer.wait(15)
        return marker

    def on_worker():
        return threading.current_thread().name.startswith("grade-stage-worker")

    def hold_provider():
        provider_entered.set()
        assert release_provider.wait(15)

    def after_statement(_conn, _cursor, statement, _params, _context, _executemany):
        if first == "edit" and statement.lstrip().lower().startswith("update school_grades"):
            locked.set()
            assert release_writer.wait(15)

    def before_statement(_conn, cursor, statement, _params, _context, _executemany):
        if (locked.is_set() and not waiting.is_set()
                and on_worker() == (first == "edit")
                and statement.lstrip().lower().startswith("update children")):
            pids.append(cursor.connection.info.backend_pid)
            waiting.set()

    if first == "edit":
        stage_transport["effect"] = hold_provider
    monkeypatch.setattr(learning_evidence_marker, "snapshot", held_snapshot)
    event.listen(engine, "before_cursor_execute", before_statement)
    event.listen(engine, "after_cursor_execute", after_statement)
    try:
        with ThreadPoolExecutor(max_workers=1, thread_name_prefix="grade-stage-worker") as stages, \
             ThreadPoolExecutor(max_workers=1) as writers:
            stage = stages.submit(worker.process, job_id)
            try:
                assert (locked if first == "publication" else provider_entered).wait(15)
                response = writers.submit(write_grade, api, "edit", child_id, grade)
                assert locked.wait(15)
                release_provider.set()
                assert waiting.wait(15)
                wait_for_db_lock(pids[0])
            finally:
                release_provider.set()
                release_writer.set()
            saved = response.result(timeout=15)
            stage.result(timeout=15)
    finally:
        event.remove(engine, "before_cursor_execute", before_statement)
        event.remove(engine, "after_cursor_execute", after_statement)

    assert saved.status_code == 200, saved.text
    assert saved.json()["revision"] == grade["revision"] + 1
    after = stored_learning_evidence()
    assert after["attempts"] == evidence["attempts"]
    assert len(stage_transport["calls"]) == 1
    with DB() as db:
        job = db.get(Job, job_id)
        if first == "edit":
            assert job.status == "failed" and "Planung" in job.error
            assert not job.result
            assert after == evidence
        else:
            assert job.status == "completed" and job.result["unit_id"], job.error
            new_id = job.result["unit_id"]
            units = after["learning_units"]
            assert [row for row in units if row["id"] != new_id] == evidence["learning_units"]
            [new] = [row for row in units if row["id"] == new_id]
            assert new["status"] == "not_started"
            assert [row for row in after["unit_sources"] if row["unit_id"] != new_id] == evidence["unit_sources"]
