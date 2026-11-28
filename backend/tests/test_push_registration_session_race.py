"""A revoked session cannot take over another device's push registration."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from threading import Event

import pytest
from conftest import HEADERS
from fastapi.testclient import TestClient
from schulpilot import notifications
from schulpilot.db import DB, PushDelivery, PushDevice, Session, User, engine
from schulpilot.main import app
from schulpilot.security import digest
from sqlalchemy import event, select, update
from test_notifications import device, enable
from test_stage_evidence_writer_lock import wait_for_db_lock


@pytest.mark.parametrize('actor', ['parent', 'child'])
def test_session_revoked_while_register_waits_cannot_steal_device(api, household, tmp_path, monkeypatch, actor):
    enable(tmp_path)
    token = 'SYNTHETIC_REUSED_FCM_' + 'x' * 40
    credentials = ({'username': 'parent@example.org', 'password': 'secure-parent-pass-123'}
                   if actor == 'parent' else {'username': 'test-child', 'password': 'secure-child-pass-123'})
    with ExitStack() as stack:
        old = api if actor == 'parent' else stack.enter_context(TestClient(app, headers=HEADERS))
        if actor == 'child':
            login = old.post('/api/auth/login', json=credentials)
            assert login.status_code == 200
            old.headers['Authorization'] = 'Bearer ' + login.json()['token']
        old_bearer = old.headers['Authorization'].split(' ', 1)[1]
        with DB() as db:
            old_id = db.scalar(select(Session.id).where(Session.token_hash == digest(old_bearer)))
        other = stack.enter_context(TestClient(app, headers=HEADERS))
        login = other.post('/api/auth/login', json=credentials)
        assert login.status_code == 200
        other.headers['Authorization'] = 'Bearer ' + login.json()['token']
        current = device(other, token)
        with DB.begin() as db:
            delivery = PushDelivery(device_id=current['id'], dedup_key='synthetic-session-race',
                                    kind='help', status='queued')
            db.add(delivery)
            db.flush()
            delivery_id = delivery.id
        reached, resume = Event(), Event()
        original = notifications.public_config

        def paused_config(**kwargs):
            result = original(**kwargs)
            reached.set()
            assert resume.wait(15)
            return result

        monkeypatch.setattr(notifications, 'public_config', paused_config)
        with ThreadPoolExecutor(max_workers=1) as pool:
            pending = pool.submit(old.put, '/api/notifications/device',
                                  json={'token': token, 'platform': 'android'})
            try:
                assert reached.wait(15)
                with DB.begin() as db:
                    db.get(Session, old_id).revoked = True
            finally:
                resume.set()
            result = pending.result(timeout=15)
        assert result.status_code == 401
        with DB() as db:
            saved = db.scalar(select(PushDevice).where(PushDevice.token_hash == digest(token)))
            assert saved is not None and saved.id == current['id'] and saved.session_id != old_id
            assert db.get(PushDelivery, delivery_id).status == 'queued'


@pytest.mark.skipif(engine.dialect.name != 'postgresql', reason='PostgreSQL transaction ordering')
def test_registration_first_serializes_concurrent_revocation(api, household, tmp_path, monkeypatch):
    enable(tmp_path)
    token = 'SYNTHETIC_REUSED_FCM_' + 'x' * 40
    bearer = api.headers['Authorization'].split(' ', 1)[1]
    with DB() as db:
        session_id = db.scalar(select(Session.id).where(Session.token_hash == digest(bearer)))
    entered, release, waiting = Event(), Event(), Event()
    original, pids = notifications.digest, []

    def pause(value):
        if value == token:
            entered.set()
            assert release.wait(15)
        return original(value)

    def observe(_conn, cursor, statement, _parameters, _context, _executemany):
        if entered.is_set() and not release.is_set() and statement.lstrip().lower().startswith('update sessions'):
            pids.append(cursor.connection.info.backend_pid)
            waiting.set()

    def revoke():
        with DB.begin() as db:
            db.execute(update(Session).where(Session.id == session_id).values(revoked=True))

    monkeypatch.setattr(notifications, 'digest', pause)
    event.listen(engine, 'before_cursor_execute', observe)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            registering = pool.submit(api.put, '/api/notifications/device',
                                      json={'token': token, 'platform': 'android'})
            try:
                assert entered.wait(15)
                revoking = pool.submit(revoke)
                assert waiting.wait(15)
                wait_for_db_lock(pids[0])
            finally:
                release.set()
            assert registering.result(timeout=15).status_code == 200
            revoking.result(timeout=15)
        with DB() as db:
            assert db.get(Session, session_id).revoked is True
    finally:
        event.remove(engine, 'before_cursor_execute', observe)


@pytest.mark.skipif(engine.dialect.name != 'postgresql', reason='PostgreSQL transaction ordering')
def test_account_change_lock_fails_fast_before_push_registration(api, household, tmp_path, monkeypatch):
    enable(tmp_path)
    user, _ = household
    token = 'SYNTHETIC_REUSED_FCM_' + 'x' * 40
    reached, resume = Event(), Event()
    original = notifications.public_config

    def pause_config(**kwargs):
        result = original(**kwargs)
        reached.set()
        assert resume.wait(15)
        return result

    monkeypatch.setattr(notifications, 'public_config', pause_config)
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(api.put, '/api/notifications/device', json={'token': token, 'platform': 'android'})
        try:
            assert reached.wait(15)
            with DB.begin() as db:
                db.scalar(select(User).where(User.id == user['id']).with_for_update())
                resume.set()
                response = pending.result(timeout=4)
                assert response.status_code == 409
        finally:
            resume.set()
    with DB() as db:
        assert db.scalar(select(PushDevice).where(PushDevice.token_hash == digest(token))) is None


@pytest.mark.skipif(engine.dialect.name != 'postgresql', reason='PostgreSQL transaction ordering')
@pytest.mark.parametrize('old_role,new_role', [('parent', 'child'), ('child', 'parent')])
def test_changed_role_cannot_register_with_stale_permissions(api, household, tmp_path, monkeypatch, old_role, new_role):
    enable(tmp_path)
    user, _ = household
    token = 'SYNTHETIC_REUSED_FCM_' + 'x' * 40
    old = TestClient(app, headers=HEADERS, raise_server_exceptions=False)
    with old:
        if old_role == 'parent':
            old.headers['Authorization'] = api.headers['Authorization']
            user_id = user['id']
        else:
            login = old.post('/api/auth/login', json={'username': 'test-child', 'password': 'secure-child-pass-123'})
            assert login.status_code == 200
            old.headers['Authorization'] = 'Bearer ' + login.json()['token']
            with DB() as db:
                session = db.scalar(select(Session).where(Session.token_hash == digest(login.json()['token'])))
                user_id = session.user_id
        reached, resume = Event(), Event()
        original = notifications.public_config

        def pause_config(**kwargs):
            result = original(**kwargs)
            reached.set()
            assert resume.wait(15)
            return result

        monkeypatch.setattr(notifications, 'public_config', pause_config)
        with ThreadPoolExecutor(max_workers=1) as pool:
            pending = pool.submit(old.put, '/api/notifications/device',
                                  json={'token': token, 'platform': 'android', 'family_calls': old_role == 'parent',
                                        'call_binding': 'a' * 64 if old_role == 'parent' else None})
            try:
                assert reached.wait(15)
                with DB.begin() as db:
                    db.get(User, user_id).role = new_role
            finally:
                resume.set()
            response = pending.result(timeout=15)
        assert response.status_code in (401, 409)
        with DB() as db:
            assert db.scalar(select(PushDevice).where(PushDevice.token_hash == digest(token))) is None
