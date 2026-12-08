"""Preparing a synthetic notebook day must still have a current actor."""

import copy
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from schulpilot import school_preparation
from schulpilot.db import DB, Activity, Child, Job, Material, SchoolDay, Session, Usage, engine
from schulpilot.learning import local_day
from sqlalchemy import event, select, update
from test_daily_planner import login_child
from test_stage_evidence_writer_lock import wait_for_db_lock

pytestmark = pytest.mark.skipif(engine.dialect.name != "postgresql", reason="PostgreSQL locking")


@pytest.mark.parametrize("replay", [False, True])
def test_waiting_prepare_admission_rechecks_revoked_session(api, household, monkeypatch, replay):
    _, child = household
    child_id = child["id"]
    with DB.begin() as db:
        day = SchoolDay(child_id=child_id, school_date=local_day(db.get(Child, child_id)).isoformat(),
                        stage="collecting")
        db.add(day)
        db.flush()
        day_id = day.id
        db.add(Material(child_id=child_id, school_day_id=day_id, page_number=1, title="Künstliche Seite",
                        subject="Mathematik", content="Ein künstlicher Beispielsatz.", status="uploaded",
                        synthetic=False))
    advances = []
    monkeypatch.setattr(school_preparation, "advance", advances.append)
    route = f"/api/school-days/{day_id}/prepare"
    headers = {"Idempotency-Key": "capture-prepare-authority-001"}
    waiting = threading.Event()
    pids = []

    def sql_gate(_conn, cursor, statement, _params, _context, _executemany):
        if statement.lstrip().lower().startswith("update children"):
            pids.append(cursor.connection.info.backend_pid)
            waiting.set()

    with login_child() as learner, DB() as holder:
        if replay:
            assert learner.post(route, headers=headers).status_code == 202
            assert advances == [day_id]
            advances.clear()
        day = holder.get(SchoolDay, day_id)
        before = (day.stage, day.revision, copy.deepcopy(day.preparation))
        holder.execute(update(Child).where(Child.id == child_id).values(grade=Child.grade))
        event.listen(engine, "before_cursor_execute", sql_gate)
        try:
            with ThreadPoolExecutor(max_workers=1) as pool:
                request = pool.submit(learner.post, route, headers=headers)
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
    assert "preparation" not in response.json()
    assert not advances
    with DB() as db:
        day = db.get(SchoolDay, day_id)
        assert (day.stage, day.revision, day.preparation) == before
        events = db.scalars(select(Activity.id).where(
            Activity.child_id == child_id, Activity.kind == "school_day_submitted")).all()
        assert len(events) == int(replay)
        assert not db.scalar(select(Job.id))
        assert not db.scalar(select(Usage.id))
