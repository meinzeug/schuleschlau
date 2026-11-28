"""Child password changes must retain the initiating parent's authority."""
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest
from conftest import HEADERS
from fastapi.testclient import TestClient
from schulpilot import families
from schulpilot.db import DB, Child, Family, Membership, Session, User, engine
from schulpilot.main import app
from schulpilot.security import digest, password_hash
from sqlalchemy import event, select, update
from test_stage_evidence_writer_lock import wait_for_db_lock


@pytest.mark.parametrize('change', ['session', 'permission', 'membership', 'reinvite', 'parent_password',
                                    'disabled', 'role', 'child_family', 'child_user'])
def test_lost_authority_cannot_change_child_password(api, household, monkeypatch, change):
    owner, child = household
    parent_token = api.headers['Authorization'].split(' ', 1)[1]
    with TestClient(app, headers=HEADERS) as kid:
        login = kid.post('/api/auth/login', json={'username': 'test-child', 'password': 'secure-child-pass-123'})
        assert login.status_code == 200
        with DB() as db:
            parent_session = db.scalar(select(Session.id).where(Session.token_hash == digest(parent_token)))
            child_session = db.scalar(select(Session.id).where(Session.token_hash == digest(login.json()['token'])))
            child_user = db.get(Child, child['id']).user_id
            original_hash = db.get(User, child_user).password_hash
            membership = db.scalar(select(Membership.id).where(Membership.user_id == owner['id'],
                Membership.family_id == owner['families'][0]['id']))
        reached, resume = Event(), Event()
        original = families.child_access

        def paused_access(*args, **kwargs):
            result = original(*args, **kwargs)
            if not reached.is_set():
                reached.set()
                assert resume.wait(20)
            return result

        monkeypatch.setattr(families, 'child_access', paused_access)
        with ThreadPoolExecutor(max_workers=1) as pool:
            pending = pool.submit(api.put, f'/api/children/{child["id"]}/password',
                                  json={'password': 'synthetic-new-child-123', 'parent_password': 'secure-parent-pass-123'})
            try:
                assert reached.wait(15)
                with DB.begin() as db:
                    if change == 'session':
                        db.get(Session, parent_session).revoked = True
                    elif change == 'permission':
                        db.get(Membership, membership).permission = 'view'
                    elif change in ('membership', 'reinvite'):
                        db.delete(db.get(Membership, membership))
                        if change == 'reinvite':
                            db.flush()
                            db.add(Membership(user_id=owner['id'], family_id=owner['families'][0]['id'], permission='owner'))
                    elif change == 'parent_password':
                        db.get(User, owner['id']).password_hash = password_hash('synthetic-new-parent-123')
                    elif change == 'disabled':
                        db.get(User, owner['id']).disabled = True
                    elif change == 'role':
                        db.get(User, owner['id']).role = 'child'
                    elif change == 'child_family':
                        family = Family(name='Synthetic other family')
                        db.add(family)
                        db.flush()
                        db.get(Child, child['id']).family_id = family.id
                    else:
                        replacement = User(username='synthetic-replacement-child', display_name='Synthetic',
                                           password_hash='synthetic', role='child', verified=True)
                        db.add(replacement)
                        db.flush()
                        db.get(Child, child['id']).user_id = replacement.id
            finally:
                resume.set()
            response = pending.result(timeout=20)
        assert response.status_code in (401, 403, 404, 409)
        with DB() as db:
            assert db.get(User, child_user).password_hash == original_hash
            assert not db.get(Session, child_session).revoked


@pytest.mark.skipif(engine.dialect.name != 'postgresql', reason='PostgreSQL transaction ordering')
@pytest.mark.parametrize('change', ['session', 'membership', 'parent_password', 'child_family'])
def test_password_change_finishes_before_later_authority_change(api, household, monkeypatch, change):
    owner, child = household
    parent_token = api.headers['Authorization'].split(' ', 1)[1]
    with DB.begin() as db:
        session_id = db.scalar(select(Session.id).where(Session.token_hash == digest(parent_token)))
        membership_id = db.scalar(select(Membership.id).where(Membership.user_id == owner['id'],
            Membership.family_id == owner['families'][0]['id']))
        other = Family(name='Synthetic other family')
        db.add(other)
        db.flush()
        other_id = other.id
    replacement_hash = password_hash('synthetic-new-parent-123')
    reached, resume, waiting = Event(), Event(), Event()
    original, calls, pids = families.verify_password, [], []

    def pause_verification(*args):
        result = original(*args)
        calls.append(True)
        if len(calls) == 2:
            reached.set()
            assert resume.wait(20)
        return result

    def observe(_conn, cursor, statement, _parameters, _context, _executemany):
        prefix = {'session': 'update sessions', 'membership': 'update memberships',
                  'parent_password': 'update users', 'child_family': 'update children'}[change]
        if reached.is_set() and not resume.is_set() and statement.lstrip().lower().startswith(prefix):
            pids.append(cursor.connection.info.backend_pid)
            waiting.set()

    def alter():
        with DB.begin() as db:
            if change == 'session':
                db.execute(update(Session).where(Session.id == session_id).values(revoked=True))
            elif change == 'membership':
                db.execute(update(Membership).where(Membership.id == membership_id).values(permission='view'))
            elif change == 'parent_password':
                db.execute(update(User).where(User.id == owner['id']).values(password_hash=replacement_hash))
            else:
                db.execute(update(Child).where(Child.id == child['id']).values(family_id=other_id))

    monkeypatch.setattr(families, 'verify_password', pause_verification)
    event.listen(engine, 'before_cursor_execute', observe)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            changing = pool.submit(api.put, f'/api/children/{child["id"]}/password',
                                   json={'password': 'synthetic-new-child-123', 'parent_password': 'secure-parent-pass-123'})
            try:
                assert reached.wait(15)
                concurrent = pool.submit(alter)
                assert waiting.wait(15)
                wait_for_db_lock(pids[0])
            finally:
                resume.set()
            assert changing.result(timeout=20).status_code == 200
            concurrent.result(timeout=20)
    finally:
        event.remove(engine, 'before_cursor_execute', observe)


@pytest.mark.skipif(engine.dialect.name != 'postgresql', reason='PostgreSQL transaction ordering')
def test_family_lock_conflict_aborts_without_changing_password(api, household):
    owner, child = household
    with DB() as db:
        child_user_id = db.get(Child, child['id']).user_id
        before = db.get(User, child_user_id).password_hash
    with DB.begin() as locked, ThreadPoolExecutor(max_workers=1) as pool:
        locked.scalar(select(Family).where(Family.id == owner['families'][0]['id']).with_for_update())
        response = pool.submit(api.put, f'/api/children/{child["id"]}/password',
            json={'password': 'synthetic-new-child-123', 'parent_password': 'secure-parent-pass-123'}).result(timeout=15)
        assert response.status_code == 409
    with DB() as db:
        assert db.get(User, child_user_id).password_hash == before
