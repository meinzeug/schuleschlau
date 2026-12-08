"""Artificial parent/PDF exercises on the real transactional paths."""

import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from pdf_fixture import pdf
from schulpilot.db import DB, Child, GradeImport, SchoolGrade, Session, User, engine
from sqlalchemy import event, select, update
from test_grade_pdf_imports import confirm, today_year, upload
from test_stage_evidence_writer_lock import wait_for_db_lock

pytestmark = pytest.mark.skipif(engine.dialect.name != "postgresql", reason="PostgreSQL locking")


@pytest.mark.parametrize("replay", [False, True])
def test_waiting_pdf_confirmation_rechecks_revoked_parent(api, household, replay):
    _, child = household
    child_id = child["id"]
    document = pdf(today_year(child_id), [("Mathematik", 1, "other", 1, "2")])
    uploaded = upload(api, child, document)
    assert uploaded.status_code == 201
    preview = uploaded.json()
    if replay:
        assert confirm(api, child, preview).status_code == 200
    with DB() as db:
        initial_status = db.get(GradeImport, preview["id"]).status
        initial_grades = db.execute(select(SchoolGrade.id, SchoolGrade.value, SchoolGrade.revision)
                                    .where(SchoolGrade.child_id == child_id)).all()
    waiting = threading.Event()
    pids = []

    def sql_gate(_conn, cursor, statement, _params, _context, _executemany):
        if statement.lstrip().lower().startswith("update children"):
            pids.append(cursor.connection.info.backend_pid)
            waiting.set()

    with DB() as holder:
        holder.execute(update(Child).where(Child.id == child_id).values(grade=Child.grade))
        event.listen(engine, "before_cursor_execute", sql_gate)
        try:
            with ThreadPoolExecutor(max_workers=1) as pool:
                request = pool.submit(confirm, api, child, preview)
                try:
                    assert waiting.wait(15)
                    wait_for_db_lock(pids[0])
                    with DB.begin() as revoker:
                        user_id = revoker.scalar(select(User.id).where(User.email == "parent@example.org"))
                        assert user_id
                        revoker.execute(update(Session).where(Session.user_id == user_id).values(revoked=True))
                finally:
                    holder.rollback()
                response = request.result(timeout=15)
        finally:
            holder.rollback()
            event.remove(engine, "before_cursor_execute", sql_gate)
    assert response.status_code == 401, response.status_code
    assert "updated" not in response.json()
    with DB() as db:
        assert db.get(GradeImport, preview["id"]).status == initial_status
        assert db.execute(select(SchoolGrade.id, SchoolGrade.value, SchoolGrade.revision)
                          .where(SchoolGrade.child_id == child_id)).all() == initial_grades
