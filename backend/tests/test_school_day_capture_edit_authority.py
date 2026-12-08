"""Artificial stage/order changes cannot finish after session revocation."""

import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from schulpilot.db import DB, Activity, Child, Job, Material, SchoolDay, Session, Usage, engine
from schulpilot.learning import local_day
from sqlalchemy import event, select, update
from test_daily_planner import login_child
from test_stage_evidence_writer_lock import wait_for_db_lock

pytestmark = pytest.mark.skipif(engine.dialect.name != "postgresql", reason="PostgreSQL locking")


@pytest.mark.parametrize("operation", ["extend", "reorder", "stage"])
def test_waiting_capture_edit_requires_current_child_session(api, household, operation):
    _, child = household
    child_id = child["id"]
    initial_stage = "ready" if operation == "extend" else "collecting"
    with DB.begin() as db:
        school_day = SchoolDay(child_id=child_id, school_date=local_day(db.get(Child, child_id)).isoformat(),
                               stage=initial_stage)
        db.add(school_day)
        db.flush()
        day_id, initial_revision = school_day.id, school_day.revision
        source_ids = []
        for number in (1, 2):
            page = Material(child_id=child_id, school_day_id=day_id, page_number=number,
                            title=f"Künstliche Seite {number}", subject="Mathematik", content="Beispiel")
            db.add(page)
            db.flush()
            source_ids.append(page.id)

    waiting = threading.Event()
    pids = []

    def sql_gate(_conn, cursor, statement, _params, _context, _executemany):
        if statement.lstrip().lower().startswith("update children"):
            pids.append(cursor.connection.info.backend_pid)
            waiting.set()

    def edit(client):
        endpoint = f"/api/school-days/{day_id}"
        if operation == "extend":
            return client.post(endpoint + "/extend")
        if operation == "reorder":
            return client.put(endpoint + "/page-order", json={"material_ids": list(reversed(source_ids))})
        return client.put(endpoint + "/stage", json={"stage": "review"})

    with login_child() as learner, DB() as holder:
        holder.execute(update(Child).where(Child.id == child_id).values(grade=Child.grade))
        event.listen(engine, "before_cursor_execute", sql_gate)
        try:
            with ThreadPoolExecutor(max_workers=1) as pool:
                request = pool.submit(edit, learner)
                try:
                    assert waiting.wait(15)
                    wait_for_db_lock(pids[0])
                    with DB.begin() as revoker:
                        user_id = revoker.get(Child, child_id).user_id
                        revoker.execute(update(Session).where(Session.user_id == user_id).values(revoked=True))
                finally:
                    holder.rollback()
                response = request.result(timeout=15)
        finally:
            holder.rollback()
            event.remove(engine, "before_cursor_execute", sql_gate)
    assert response.status_code == 401, response.status_code
    assert "id" not in response.json()
    with DB() as db:
        school_day = db.get(SchoolDay, day_id)
        assert (school_day.stage, school_day.revision) == (initial_stage, initial_revision)
        assert db.scalars(select(Material.id).where(Material.school_day_id == day_id)
                          .order_by(Material.page_number)).all() == source_ids
        assert not db.scalar(select(Activity.id).where(
            Activity.child_id == child_id, Activity.kind.in_(["school_day_extended", "school_day_reordered"])))
        assert not db.scalar(select(Job.id))
        assert not db.scalar(select(Usage.id))
