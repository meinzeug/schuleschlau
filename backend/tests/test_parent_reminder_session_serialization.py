"""Personal reminder changes must serialize against revocation."""
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest
from conftest import HEADERS, register
from fastapi.testclient import TestClient
from schulpilot import parent_goal_reminders as reminders
from schulpilot.db import DB, Child, Membership, Session, engine
from schulpilot.main import app
from schulpilot.parent_reminder_models import ParentGoalReminder, ParentGoalReminderChange
from sqlalchemy import event, select, text, update
from sqlalchemy.exc import OperationalError
from test_parent_goal_reminders import body, headers, route
from test_stage_evidence_writer_lock import wait_for_db_lock

pytestmark = pytest.mark.skipif(engine.dialect.name != 'postgresql', reason='PostgreSQL row locks')


def test_reminder_save_serializes_session_revocation(api, household, monkeypatch):
    owner, child = household
    with DB() as db:
        session_id = db.scalar(select(Session.id).where(Session.user_id == owner['id'], Session.revoked.is_(False)))
    entered, release = Event(), Event()
    original = reminders.digest

    def pause(*args, **kwargs):
        entered.set()
        assert release.wait(15)
        return original(*args, **kwargs)

    monkeypatch.setattr(reminders, 'digest', pause)

    def save():
        with TestClient(app, headers=dict(api.headers)) as client:
            return client.put(route(child), headers=headers(owner, 'synthetic-reminder-race'), json=body())

    blocked = False
    with ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(save)
        try:
            assert entered.wait(15)
            try:
                with DB.begin() as db:
                    db.execute(text("SET LOCAL lock_timeout = '400ms'"))
                    db.execute(update(Session).where(Session.id == session_id).values(revoked=True))
            except OperationalError as error:
                assert getattr(error.orig, 'sqlstate', None) == '55P03'
                blocked = True
        finally:
            release.set()
        response = future.result(timeout=15)
    assert response.status_code == 200, response.text
    assert blocked, 'session revocation committed before reminder settings'


@pytest.mark.parametrize('replay', [False, True])
def test_locked_session_never_saves_or_replays_reminder(api, household, replay):
    owner, child = household
    key = 'synthetic-reminder-existing'
    if replay:
        assert api.put(route(child), headers=headers(owner, key), json=body()).status_code == 200
    with DB() as db:
        session_id = db.scalar(select(Session.id).where(Session.user_id == owner['id'], Session.revoked.is_(False)))
    with DB.begin() as blocker:
        blocker.scalar(select(Session).where(Session.id == session_id).with_for_update())
        response = api.put(route(child), headers=headers(owner, key), json=body())
        assert response.status_code == 409, response.text
    with DB() as db:
        rows = list(db.scalars(select(ParentGoalReminderChange).where(ParentGoalReminderChange.user_id == owner['id'])))
        assert len(rows) == int(replay)
        if replay:
            assert db.get(ParentGoalReminder, (owner['id'], child['id'])).revision == 1
        else:
            assert db.get(ParentGoalReminder, (owner['id'], child['id'])) is None


def test_session_revocation_during_child_lock_wait_rejects_reminder(api, household, monkeypatch):
    owner, child = household
    with DB() as db:
        session_id = db.scalar(select(Session.id).where(Session.user_id == owner['id'], Session.revoked.is_(False)))
    entered = Event()
    original = reminders.child_access

    def signal(*args, **kwargs):
        result = original(*args, **kwargs)
        entered.set()
        return result

    monkeypatch.setattr(reminders, 'child_access', signal)
    with ThreadPoolExecutor(max_workers=1) as executor:
        with DB.begin() as blocker:
            blocker.scalar(select(Child).where(Child.id == child['id']).with_for_update())
            future = executor.submit(api.put, route(child), headers=headers(owner, 'synthetic-waiting-session'), json=body())
            assert entered.wait(15)
            with DB.begin() as db:
                db.execute(update(Session).where(Session.id == session_id).values(revoked=True))
        response = future.result(timeout=15)
    assert response.status_code == 401, response.text
    with DB() as db:
        assert db.get(ParentGoalReminder, (owner['id'], child['id'])) is None
        assert db.scalar(select(ParentGoalReminderChange.id).where(ParentGoalReminderChange.user_id == owner['id'])) is None


def test_actual_membership_revocation_waits_then_disables_reminder(api, household, mailbox, monkeypatch):
    owner, child = household
    family_id = owner['families'][0]['id']
    with TestClient(app, headers=HEADERS) as reader:
        other = register(reader, mailbox, 'synthetic-reminder-member@example.org')
        with DB.begin() as db:
            member = Membership(user_id=other['id'], family_id=family_id, permission='view')
            db.add(member)
            db.flush()
            member_id = member.id
        entered, release, writer_update = Event(), Event(), Event()
        pids = []
        original = reminders.digest

        def pause(*args, **kwargs):
            entered.set()
            assert release.wait(15)
            return original(*args, **kwargs)

        def sql_gate(_conn, cursor, statement, _parameters, _context, _executemany):
            if entered.is_set() and not release.is_set() and statement.lstrip().lower().startswith('update children'):
                pids.append(cursor.connection.info.backend_pid)
                writer_update.set()

        monkeypatch.setattr(reminders, 'digest', pause)
        event.listen(engine, 'before_cursor_execute', sql_gate)
        try:
            with ThreadPoolExecutor(max_workers=1, thread_name_prefix='save-reminder') as saves, \
                 ThreadPoolExecutor(max_workers=1, thread_name_prefix='revoke-member') as removals:
                saving = saves.submit(reader.put, route(child), headers=headers(other, 'synthetic-shared-reminder'), json=body())
                assert entered.wait(15)
                removing = removals.submit(api.delete, f'/api/families/{family_id}/members/{member_id}')
                try:
                    assert writer_update.wait(15)
                    wait_for_db_lock(pids[0])
                finally:
                    release.set()
                assert saving.result(timeout=15).status_code == 200
                assert removing.result(timeout=15).status_code == 200
        finally:
            event.remove(engine, 'before_cursor_execute', sql_gate)
        with DB() as db:
            assert db.get(Membership, member_id) is None
            rule = db.get(ParentGoalReminder, (other['id'], child['id']))
            assert not rule.enabled and rule.revision == 2
            assert db.get(Child, child['id']) is not None
        assert reader.put(route(child), headers=headers(other, 'synthetic-after-revocation'), json=body()).status_code in (401, 404)


def test_membership_revoked_while_reminder_waits_never_saves(api, household, mailbox):
    owner, child = household
    family_id = owner['families'][0]['id']
    with TestClient(app, headers=HEADERS) as reader:
        other = register(reader, mailbox, 'synthetic-reminder-revoked@example.org')
        with DB.begin() as db:
            member = Membership(user_id=other['id'], family_id=family_id, permission='view')
            db.add(member)
            db.flush()
            member_id = member.id
        locked, release, waiting = Event(), Event(), Event()
        pids = []

        def after(_conn, _cursor, statement, _parameters, _context, _executemany):
            if not locked.is_set() and statement.lstrip().lower().startswith('update children'):
                locked.set()
                assert release.wait(15)

        def before(_conn, cursor, statement, _parameters, _context, _executemany):
            if locked.is_set() and not release.is_set() and statement.lstrip().lower().startswith('update children'):
                pids.append(cursor.connection.info.backend_pid)
                waiting.set()

        event.listen(engine, 'after_cursor_execute', after)
        event.listen(engine, 'before_cursor_execute', before)
        try:
            with ThreadPoolExecutor(max_workers=1, thread_name_prefix='remove-first') as removals, \
                 ThreadPoolExecutor(max_workers=1, thread_name_prefix='save-after') as saves:
                removing = removals.submit(api.delete, f'/api/families/{family_id}/members/{member_id}')
                assert locked.wait(15)
                saving = saves.submit(reader.put, route(child), headers=headers(other, 'synthetic-waiting-reminder'), json=body())
                try:
                    assert waiting.wait(15)
                    wait_for_db_lock(pids[0])
                finally:
                    release.set()
                assert removing.result(timeout=15).status_code == 200
                assert saving.result(timeout=15).status_code in (401, 404)
        finally:
            event.remove(engine, 'after_cursor_execute', after)
            event.remove(engine, 'before_cursor_execute', before)
        with DB() as db:
            assert db.get(Membership, member_id) is None
            assert db.get(ParentGoalReminder, (other['id'], child['id'])) is None
            assert db.scalar(select(ParentGoalReminderChange.id).where(ParentGoalReminderChange.user_id == other['id'])) is None
