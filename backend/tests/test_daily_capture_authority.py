"""Isolated synthetic races at the two daily capture entry points."""

import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from schulpilot.db import DB, Activity, Child, Family, Job, Membership, SchoolDay, Session, Usage, User, engine
from sqlalchemy import event, select, update
from test_daily_planner import login_child
from test_stage_evidence_writer_lock import wait_for_db_lock

pytestmark = pytest.mark.skipif(engine.dialect.name != "postgresql", reason="PostgreSQL locking")


@pytest.mark.parametrize(("flow", "change", "expected"), [
    ("child_check_in", "revoked", 401),
    ("child_begin", "revoked", 401),
    ("parent_begin", "revoked", 401),
    ("parent_resume", "revoked", 401),
    ("parent_resume", "view_only", 403),
    ("child_begin", "family_expired", 410),
])
def test_waiting_daily_capture_requires_current_actor(api, household, flow, change, expected):
    _, child = household
    child_id = child["id"]
    is_parent = flow.startswith("parent")
    ending = "day-check-in" if flow == "child_check_in" else "school-day/today"
    endpoint = f"/api/children/{child_id}/{ending}"
    if flow == "parent_resume":
        first = api.post(endpoint)
        assert first.status_code == 201
    waiting = threading.Event()
    pids = []

    def sql_gate(_conn, cursor, statement, _params, _context, _executemany):
        if statement.lstrip().lower().startswith("update children"):
            pids.append(cursor.connection.info.backend_pid)
            waiting.set()

    with login_child() as learner, DB() as holder:
        client = api if is_parent else learner
        holder.execute(update(Child).where(Child.id == child_id).values(grade=Child.grade))
        event.listen(engine, "before_cursor_execute", sql_gate)
        try:
            with ThreadPoolExecutor(max_workers=1) as pool:
                request = pool.submit(client.post, endpoint)
                try:
                    assert waiting.wait(15)
                    wait_for_db_lock(pids[0])
                    with DB.begin() as revoker:
                        user_id = (revoker.scalar(select(User.id).where(User.email == "parent@example.org"))
                                   if is_parent else revoker.get(Child, child_id).user_id)
                        assert user_id
                        family_id = revoker.get(Child, child_id).family_id
                        if change == "view_only":
                            revoker.execute(update(Membership).where(
                                Membership.family_id == family_id, Membership.user_id == user_id
                            ).values(permission="view"))
                        elif change == "family_expired":
                            revoker.execute(update(Family).where(Family.id == family_id).values(expires=1))
                        else:
                            revoker.execute(update(Session).where(Session.user_id == user_id).values(revoked=True))
                finally:
                    holder.rollback()
                response = request.result(timeout=15)
        finally:
            holder.rollback()
            event.remove(engine, "before_cursor_execute", sql_gate)

    assert response.status_code == expected, response.status_code
    assert "id" not in response.json()
    with DB() as db:
        days = db.scalars(select(SchoolDay.id).where(SchoolDay.child_id == child_id)).all()
        activity = db.scalars(select(Activity.kind).where(
            Activity.child_id == child_id, Activity.kind.in_(["daily_checkin", "school_day_started"]))).all()
        if flow == "parent_resume":
            assert days == [first.json()["id"]]
            assert activity == ["school_day_started"]
        else:
            assert not days and not activity
        assert not db.scalar(select(Job.id))
        assert not db.scalar(select(Usage.id))
