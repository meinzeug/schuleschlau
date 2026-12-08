"""Private calendar delivery must honor revoked access and removed goals."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Event

import pytest
from conftest import HEADERS, register
from fastapi.testclient import TestClient
from schulpilot import parent_plans
from schulpilot.db import DB, Activity, Assignment, Child, Membership, Session, engine
from schulpilot.learning import local_day
from schulpilot.main import app
from sqlalchemy import event, select, update
from test_stage_evidence_writer_lock import wait_for_db_lock

pytestmark = pytest.mark.skipif(engine.dialect.name != 'postgresql', reason='PostgreSQL transaction ordering')


@pytest.mark.parametrize('change', ['membership', 'assignment', 'revision', 'session'])
def test_revocation_or_goal_deletion_during_calendar_construction_blocks_delivery(api, household, mailbox, monkeypatch, change):
    owner, child = household
    family_id = owner['families'][0]['id']
    with DB.begin() as db:
        value = Assignment(child_id=child['id'], kind='parent', subject='Synthetic', topic='Synthetic topic',
            due=(local_day(db.get(Child, child['id'])) + timedelta(days=1)).isoformat())
        db.add(value)
        db.flush()
        assignment_id = value.id
    with TestClient(app, headers=HEADERS) as reader:
        other = register(reader, mailbox, 'synthetic-calendar-reader@example.org')
        with DB.begin() as db:
            member = Membership(user_id=other['id'], family_id=family_id, permission='view')
            db.add(member)
            db.flush()
            member_id = member.id
            session_id = db.scalar(select(Session.id).where(Session.user_id == other['id'], Session.revoked.is_(False)))
        entered, release = Event(), Event()
        original = parent_plans.calendar_text

        def pause(value):
            if not entered.is_set():
                entered.set()
                assert release.wait(15)
            return original(value)

        monkeypatch.setattr(parent_plans, 'calendar_text', pause)
        with ThreadPoolExecutor(max_workers=1) as pool:
            downloading = pool.submit(reader.get, f'/api/children/{child["id"]}/learning-deadlines.ics')
            try:
                assert entered.wait(15)
                if change == 'membership':
                    response = api.delete(f'/api/families/{family_id}/members/{member_id}')
                elif change == 'assignment':
                    response = api.delete(f'/api/children/{child["id"]}/assignments/{assignment_id}')
                elif change == 'revision':
                    with DB.begin() as db:
                        db.execute(update(Assignment).where(Assignment.id == assignment_id)
                                   .values(topic='Other synthetic topic', revision=Assignment.revision + 1))
                    response = None
                else:
                    with DB.begin() as db:
                        db.execute(update(Session).where(Session.id == session_id).values(revoked=True))
                    response = None
                if response is not None:
                    assert response.status_code == 200, response.text
            finally:
                release.set()
            result = downloading.result(timeout=15)
        assert result.status_code in (401, 404, 409)
        assert not result.headers.get('content-type', '').startswith('text/calendar')


@pytest.mark.parametrize('change', ['membership', 'assignment', 'session'])
def test_late_revocation_or_goal_deletion_waits_until_calendar_release(api, household, mailbox, monkeypatch, change):
    owner, child = household
    family_id = owner['families'][0]['id']
    with DB.begin() as db:
        value = Assignment(child_id=child['id'], kind='parent', subject='Synthetic', topic='Synthetic topic',
            due=(local_day(db.get(Child, child['id'])) + timedelta(days=1)).isoformat())
        db.add(value)
        db.flush()
        assignment_id = value.id
    with TestClient(app, headers=HEADERS) as reader:
        other = register(reader, mailbox, 'synthetic-calendar-final@example.org')
        with DB.begin() as db:
            member = Membership(user_id=other['id'], family_id=family_id, permission='view')
            db.add(member)
            db.flush()
            member_id = member.id
            session_id = db.scalar(select(Session.id).where(Session.user_id == other['id'], Session.revoked.is_(False)))
        entered, release, waiting = Event(), Event(), Event()
        original, calls, pids = parent_plans.calendar_assignment_snapshot, [], []

        def pause(row):
            result = original(row)
            calls.append(True)
            if len(calls) == 2:
                entered.set()
                assert release.wait(15)
            return result

        def before(_conn, cursor, statement, _parameters, _context, _executemany):
            prefix = {'session': ('update sessions',), 'assignment': ('update children',),
                      'membership': ('update families', 'update children')}[change]
            if entered.is_set() and not release.is_set() and statement.lstrip().lower().startswith(prefix):
                pids.append(cursor.connection.info.backend_pid)
                waiting.set()

        monkeypatch.setattr(parent_plans, 'calendar_assignment_snapshot', pause)
        event.listen(engine, 'before_cursor_execute', before)
        try:
            with ThreadPoolExecutor(max_workers=2) as pool:
                downloading = pool.submit(reader.get, f'/api/children/{child["id"]}/learning-deadlines.ics')
                assert entered.wait(15)

                def alter():
                    if change == 'assignment':
                        return api.delete(f'/api/children/{child["id"]}/assignments/{assignment_id}').status_code
                    if change == 'membership':
                        return api.delete(f'/api/families/{family_id}/members/{member_id}').status_code
                    with DB.begin() as db:
                        db.execute(update(Session).where(Session.id == session_id).values(revoked=True))
                    return 200

                changing = pool.submit(alter)
                try:
                    assert waiting.wait(15)
                    wait_for_db_lock(pids[0])
                finally:
                    release.set()
                result = downloading.result(timeout=15)
                assert result.status_code == 200 and result.headers['content-type'].startswith('text/calendar')
                assert changing.result(timeout=15) == 200
        finally:
            event.remove(engine, 'before_cursor_execute', before)


def test_parallel_calendar_downloads_of_same_child_can_finish(api, household, monkeypatch):
    _, child = household
    with DB.begin() as db:
        db.add(Assignment(child_id=child['id'], kind='parent', subject='Synthetic', topic='Synthetic topic',
            due=(local_day(db.get(Child, child['id'])) + timedelta(days=1)).isoformat()))
    entered, release = Event(), Event()
    original, calls = parent_plans.calendar_assignment_snapshot, []

    def pause(row):
        result = original(row)
        calls.append(True)
        if len(calls) == 2:
            entered.set()
            assert release.wait(15)
        return result

    monkeypatch.setattr(parent_plans, 'calendar_assignment_snapshot', pause)
    path = f'/api/children/{child["id"]}/learning-deadlines.ics'
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(api.get, path)
        try:
            assert entered.wait(15)
            second = pool.submit(api.get, path)
            assert second.result(timeout=10).status_code == 200
        finally:
            release.set()
        assert first.result(timeout=15).status_code == 200


def test_calendar_checks_more_than_one_lock_batch(api, household):
    _, child = household
    with DB.begin() as db:
        due = (local_day(db.get(Child, child['id'])) + timedelta(days=1)).isoformat()
        db.add_all(Assignment(child_id=child['id'], kind='parent', subject='Synthetic',
                              topic=f'Synthetic {index}', due=due) for index in range(501))
    response = api.get(f'/api/children/{child["id"]}/learning-deadlines.ics')
    assert response.status_code == 200
    assert response.text.count('BEGIN:VEVENT') == 501


@pytest.mark.parametrize('session_change', ['revoked', 'expired'])
def test_waiting_assignment_delete_rechecks_parent_session(api, household, session_change):
    owner, child = household
    child_id = child['id']
    with DB.begin() as db:
        assignment = Assignment(child_id=child_id, kind='parent', subject='Synthetic', topic='Synthetic goal')
        db.add(assignment)
        db.flush()
        assignment_id, revision = assignment.id, assignment.revision

    waiting, pids = Event(), []

    def before(_conn, cursor, statement, _parameters, _context, _executemany):
        if statement.lstrip().lower().startswith('update children'):
            pids.append(cursor.connection.info.backend_pid)
            waiting.set()

    with DB() as holder:
        holder.execute(update(Child).where(Child.id == child_id).values(grade=Child.grade))
        event.listen(engine, 'before_cursor_execute', before)
        try:
            with ThreadPoolExecutor(max_workers=1) as pool:
                deleting = pool.submit(api.delete, f'/api/children/{child_id}/assignments/{assignment_id}',
                                       params={'revision': revision})
                try:
                    assert waiting.wait(15)
                    wait_for_db_lock(pids[0])
                    values = {'revoked': True} if session_change == 'revoked' else {'expires': 1}
                    with DB.begin() as auth:
                        auth.execute(update(Session).where(Session.user_id == owner['id']).values(**values))
                finally:
                    holder.rollback()
                response = deleting.result(timeout=15)
        finally:
            holder.rollback()
            event.remove(engine, 'before_cursor_execute', before)

    assert response.status_code == 401, response.status_code
    with DB() as db:
        row = db.get(Assignment, assignment_id)
        assert row and row.revision == revision and not row.done
        assert db.scalar(select(Activity.id).where(Activity.child_id == child_id, Activity.kind == 'assignment_removed')) is None
