"""Synthetic graphical positions must serialize against session revocation."""
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest
from conftest import HEADERS, register
from fastapi.testclient import TestClient
from schulpilot import visual_positions
from schulpilot.db import DB, LearningUnit, Membership, Session, User, engine
from schulpilot.main import app
from schulpilot.visual_reference_models import UnitVisualPosition
from sqlalchemy import event, select, text, update
from sqlalchemy.exc import OperationalError
from test_stage_evidence_writer_lock import wait_for_db_lock
from test_visual_positions import value
from test_visual_positions import visual as visual

pytestmark = pytest.mark.skipif(engine.dialect.name != 'postgresql', reason='PostgreSQL row locks')


def test_visual_position_serializes_session_revocation(api, visual, household, monkeypatch):
    owner, _ = household
    uid, _, _ = visual
    body = value(api, uid)
    with DB() as db:
        session_id = db.scalar(select(Session.id).where(Session.user_id == owner['id'], Session.revoked.is_(False)))
    entered, release = Event(), Event()
    original = visual_positions.checked

    def pause(*args, **kwargs):
        entered.set()
        assert release.wait(15)
        return original(*args, **kwargs)

    monkeypatch.setattr(visual_positions, 'checked', pause)
    blocked = False
    with ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(api.put, f'/api/units/{uid}/visual-position', json=body)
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
    assert blocked, 'revocation committed after checking the session and before saving the position'


@pytest.mark.parametrize('locked_row', ['user', 'session'])
def test_busy_account_returns_conflict_without_saving_position(api, visual, household, locked_row):
    owner, _ = household
    uid, _, _ = visual
    body = value(api, uid)
    with DB() as db:
        session_id = db.scalar(select(Session.id).where(Session.user_id == owner['id'], Session.revoked.is_(False)))
    with DB.begin() as blocker:
        statement = select(User).where(User.id == owner['id']) if locked_row == 'user' else select(Session).where(Session.id == session_id)
        blocker.scalar(statement.with_for_update())
        response = api.put(f'/api/units/{uid}/visual-position', json=body)
        assert response.status_code == 409, response.text
    with DB() as db:
        assert db.get(UnitVisualPosition, (uid, owner['id'])) is None


def test_revoked_session_while_waiting_on_unit_never_saves(api, visual, household):
    owner, _ = household
    uid, _, _ = visual
    body = value(api, uid)
    with DB() as db:
        session_id = db.scalar(select(Session.id).where(Session.user_id == owner['id'], Session.revoked.is_(False)))
    waiting, pids = Event(), []

    def before(_conn, cursor, statement, _parameters, _context, _executemany):
        if statement.lstrip().lower().startswith('update learning_units'):
            pids.append(cursor.connection.info.backend_pid)
            waiting.set()

    event.listen(engine, 'before_cursor_execute', before)
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            with DB.begin() as blocker:
                blocker.scalar(select(LearningUnit).where(LearningUnit.id == uid).with_for_update())
                future = pool.submit(api.put, f'/api/units/{uid}/visual-position', json=body)
                assert waiting.wait(15)
                wait_for_db_lock(pids[0])
                with DB.begin() as db:
                    db.execute(update(Session).where(Session.id == session_id).values(revoked=True))
            response = future.result(timeout=15)
        assert response.status_code == 401, response.text
    finally:
        event.remove(engine, 'before_cursor_execute', before)
    with DB() as db:
        assert db.get(UnitVisualPosition, (uid, owner['id'])) is None


@pytest.mark.parametrize('revoke_first', [False, True])
def test_visual_position_and_membership_revocation_serialize(api, visual, household, mailbox, monkeypatch, revoke_first):
    owner, _ = household
    uid, _, child_id = visual
    body = value(api, uid)
    family_id = owner['families'][0]['id']
    with TestClient(app, headers=HEADERS) as reader:
        other = register(reader, mailbox, 'synthetic-visual-member@example.org')
        reader.headers['X-Schulpilot-Account'] = other['id']
        with DB.begin() as db:
            member = Membership(user_id=other['id'], family_id=family_id, permission='view')
            db.add(member)
            db.flush()
            member_id = member.id
        first, release, waiting = Event(), Event(), Event()
        pids = []
        original = visual_positions.checked

        def pause(*args, **kwargs):
            if not revoke_first:
                first.set()
                assert release.wait(15)
            return original(*args, **kwargs)

        def after(_conn, _cursor, statement, _parameters, _context, _executemany):
            if revoke_first and not first.is_set() and statement.lstrip().lower().startswith('update children'):
                first.set()
                assert release.wait(15)

        def before(_conn, cursor, statement, _parameters, _context, _executemany):
            if first.is_set() and not release.is_set() and statement.lstrip().lower().startswith('update children'):
                pids.append(cursor.connection.info.backend_pid)
                waiting.set()

        monkeypatch.setattr(visual_positions, 'checked', pause)
        event.listen(engine, 'after_cursor_execute', after)
        event.listen(engine, 'before_cursor_execute', before)
        try:
            with ThreadPoolExecutor(max_workers=2) as pool:
                def save():
                    return reader.put(f'/api/units/{uid}/visual-position', json=body)

                def revoke():
                    return api.delete(f'/api/families/{family_id}/members/{member_id}')

                leading = pool.submit(revoke if revoke_first else save)
                assert first.wait(15)
                trailing = pool.submit(save if revoke_first else revoke)
                try:
                    assert waiting.wait(15)
                    wait_for_db_lock(pids[0])
                finally:
                    release.set()
                first_response, second_response = leading.result(timeout=15), trailing.result(timeout=15)
                assert first_response.status_code == 200, first_response.text
                assert second_response.status_code in ((401, 404) if revoke_first else (200,)), second_response.text
        finally:
            event.remove(engine, 'after_cursor_execute', after)
            event.remove(engine, 'before_cursor_execute', before)
        with DB() as db:
            assert db.get(Membership, member_id) is None
            position = db.get(UnitVisualPosition, (uid, other['id']))
            assert (position is None) == revoke_first
            if position:
                assert position.revision == 1
