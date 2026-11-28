"""Synthetic exports must not succeed after their family access is revoked."""
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest
from conftest import HEADERS, register
from fastapi.testclient import TestClient
from schulpilot import families
from schulpilot.db import DB, Family, Membership, Session, engine
from schulpilot.main import app
from sqlalchemy import event, select, update
from test_stage_evidence_writer_lock import wait_for_db_lock

pytestmark = pytest.mark.skipif(engine.dialect.name != 'postgresql', reason='PostgreSQL transaction ordering')


@pytest.mark.parametrize('scope', ['family', 'child'])
def test_membership_revoked_during_export_prevents_delivery(api, household, mailbox, monkeypatch, scope):
    owner, child = household
    family_id = owner['families'][0]['id']
    with TestClient(app, headers=HEADERS) as member_client:
        member_user = register(member_client, mailbox, 'synthetic-export-member@example.org')
        with DB.begin() as db:
            member = Membership(user_id=member_user['id'], family_id=family_id, permission='view')
            db.add(member)
            db.flush()
            member_id = member.id
        entered, release = Event(), Event()
        original = families.add_material_photos

        def pause(*args, **kwargs):
            entered.set()
            assert release.wait(15)
            return original(*args, **kwargs)

        monkeypatch.setattr(families, 'add_material_photos', pause)
        path = f'/api/families/{family_id}/export' if scope == 'family' else f'/api/children/{child["id"]}/export'
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(member_client.get, path)
            try:
                assert entered.wait(15)
                assert api.delete(f'/api/families/{family_id}/members/{member_id}').status_code == 200
            finally:
                release.set()
            response = future.result(timeout=15)
        assert response.status_code in (401, 404, 409)
        assert response.headers.get('content-type', '') != 'application/zip'
        from schulpilot.config import settings

        assert not list((settings.data_dir / 'exports').glob('family-*.zip'))
        assert not list((settings.data_dir / 'exports').glob('child-*.zip'))


@pytest.mark.parametrize('scope', ['family', 'child'])
def test_membership_revocation_waits_for_final_export_commit(api, household, mailbox, monkeypatch, scope):
    owner, child = household
    family_id = owner['families'][0]['id']
    with TestClient(app, headers=HEADERS) as reader:
        other = register(reader, mailbox, 'synthetic-final-export@example.org')
        with DB.begin() as db:
            member = Membership(user_id=other['id'], family_id=family_id, permission='view')
            db.add(member)
            db.flush()
            member_id = member.id
        entered, release, waiting = Event(), Event(), Event()
        original, pids = families.lock_export_authority, []

        def pause(*args, **kwargs):
            original(*args, **kwargs)
            entered.set()
            assert release.wait(15)

        def before(_conn, cursor, statement, _parameters, _context, _executemany):
            if entered.is_set() and not release.is_set() and statement.lstrip().lower().startswith(('update families', 'update children')):
                pids.append(cursor.connection.info.backend_pid)
                waiting.set()

        monkeypatch.setattr(families, 'lock_export_authority', pause)
        event.listen(engine, 'before_cursor_execute', before)
        try:
            path = f'/api/families/{family_id}/export' if scope == 'family' else f'/api/children/{child["id"]}/export?include_photos=false'
            with ThreadPoolExecutor(max_workers=2) as pool:
                exporting = pool.submit(reader.get, path)
                assert entered.wait(15)
                revoking = pool.submit(api.delete, f'/api/families/{family_id}/members/{member_id}')
                try:
                    assert waiting.wait(15)
                    wait_for_db_lock(pids[0])
                finally:
                    release.set()
                assert exporting.result(timeout=15).status_code == 200
                assert revoking.result(timeout=15).status_code == 200
        finally:
            event.remove(engine, 'before_cursor_execute', before)


@pytest.mark.parametrize('scope', ['family', 'child'])
@pytest.mark.parametrize('change', ['session', 'permission', 'family'])
def test_authority_change_during_export_discards_zip(api, household, monkeypatch, scope, change):
    owner, child = household
    family_id = owner['families'][0]['id']
    with DB() as db:
        session_id = db.scalar(select(Session.id).where(Session.user_id == owner['id'], Session.revoked.is_(False)))
        member_id = db.scalar(select(Membership.id).where(Membership.user_id == owner['id'], Membership.family_id == family_id))
    entered, release = Event(), Event()
    original = families.export_child

    def pause(*args, **kwargs):
        result = original(*args, **kwargs)
        entered.set()
        assert release.wait(15)
        return result

    monkeypatch.setattr(families, 'export_child', pause)
    path = f'/api/families/{family_id}/export' if scope == 'family' else f'/api/children/{child["id"]}/export?include_photos=false'
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(api.get, path)
        try:
            assert entered.wait(15)
            with DB.begin() as db:
                if change == 'session':
                    db.execute(update(Session).where(Session.id == session_id).values(revoked=True))
                elif change == 'permission':
                    db.execute(update(Membership).where(Membership.id == member_id).values(permission='view'))
                else:
                    db.execute(update(Family).where(Family.id == family_id).values(expires=1))
        finally:
            release.set()
        response = future.result(timeout=15)
    assert response.status_code == {'session': 401, 'permission': 409, 'family': 410}[change]
    assert response.headers.get('content-type', '') != 'application/zip'


@pytest.mark.parametrize('scope', ['family', 'child'])
@pytest.mark.parametrize('change', ['session', 'permission', 'family'])
def test_final_export_authority_is_held_through_commit(api, household, monkeypatch, scope, change):
    owner, child = household
    family_id = owner['families'][0]['id']
    with DB() as db:
        session_id = db.scalar(select(Session.id).where(Session.user_id == owner['id'], Session.revoked.is_(False)))
        member_id = db.scalar(select(Membership.id).where(Membership.user_id == owner['id'], Membership.family_id == family_id))
    entered, release, waiting = Event(), Event(), Event()
    original, pids = families.lock_export_authority, []

    def pause(*args, **kwargs):
        original(*args, **kwargs)
        entered.set()
        assert release.wait(15)

    def before(_conn, cursor, statement, _parameters, _context, _executemany):
        prefix = {'session': 'update sessions', 'permission': 'update memberships', 'family': 'update families'}[change]
        if entered.is_set() and not release.is_set() and statement.lstrip().lower().startswith(prefix):
            pids.append(cursor.connection.info.backend_pid)
            waiting.set()

    monkeypatch.setattr(families, 'lock_export_authority', pause)
    event.listen(engine, 'before_cursor_execute', before)
    try:
        path = f'/api/families/{family_id}/export' if scope == 'family' else f'/api/children/{child["id"]}/export?include_photos=false'
        with ThreadPoolExecutor(max_workers=2) as pool:
            exporting = pool.submit(api.get, path)
            assert entered.wait(15)

            def alter():
                with DB.begin() as db:
                    if change == 'session':
                        db.execute(update(Session).where(Session.id == session_id).values(revoked=True))
                    elif change == 'permission':
                        db.execute(update(Membership).where(Membership.id == member_id).values(permission='view'))
                    else:
                        db.execute(update(Family).where(Family.id == family_id).values(expires=1))

            changing = pool.submit(alter)
            try:
                assert waiting.wait(15)
                wait_for_db_lock(pids[0])
            finally:
                release.set()
            assert exporting.result(timeout=15).status_code == 200
            changing.result(timeout=15)
    finally:
        event.remove(engine, 'before_cursor_execute', before)


@pytest.mark.parametrize('scope', ['family', 'child'])
def test_child_deleted_during_export_prevents_delivery(api, household, mailbox, monkeypatch, scope):
    owner, child = household
    family_id = owner['families'][0]['id']
    with TestClient(app, headers=HEADERS) as reader:
        other = register(reader, mailbox, 'synthetic-export-reader@example.org')
        with DB.begin() as db:
            db.add(Membership(user_id=other['id'], family_id=family_id, permission='view'))
        entered, release = Event(), Event()
        original = families.export_child

        def pause(*args, **kwargs):
            result = original(*args, **kwargs)
            entered.set()
            assert release.wait(15)
            return result

        monkeypatch.setattr(families, 'export_child', pause)
        path = f'/api/families/{family_id}/export' if scope == 'family' else f'/api/children/{child["id"]}/export?include_photos=false'
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(reader.get, path)
            try:
                assert entered.wait(15)
                response = api.request('DELETE', f'/api/children/{child["id"]}', json={'password': 'secure-parent-pass-123'})
                assert response.status_code == 200, response.text
            finally:
                release.set()
            result = future.result(timeout=15)
        assert result.status_code in (404, 409)
        assert result.headers.get('content-type', '') != 'application/zip'


@pytest.mark.parametrize('scope', ['family', 'child'])
def test_child_erasure_waits_until_final_export_commit(api, household, monkeypatch, scope):
    owner, child = household
    family_id = owner['families'][0]['id']
    entered, release, waiting = Event(), Event(), Event()
    original, pids = families.lock_export_authority, []

    def pause(*args, **kwargs):
        original(*args, **kwargs)
        entered.set()
        assert release.wait(15)

    def before(_conn, cursor, statement, _parameters, _context, _executemany):
        sql = statement.lower()
        if entered.is_set() and not release.is_set() and 'from children' in sql and 'for update' in sql:
            pids.append(cursor.connection.info.backend_pid)
            waiting.set()

    monkeypatch.setattr(families, 'lock_export_authority', pause)
    event.listen(engine, 'before_cursor_execute', before)
    try:
        path = f'/api/families/{family_id}/export' if scope == 'family' else f'/api/children/{child["id"]}/export?include_photos=false'
        with ThreadPoolExecutor(max_workers=2) as pool:
            exporting = pool.submit(api.get, path)
            assert entered.wait(15)
            deleting = pool.submit(api.request, 'DELETE', f'/api/children/{child["id"]}',
                                   json={'password': 'secure-parent-pass-123'})
            try:
                assert waiting.wait(15)
                wait_for_db_lock(pids[0])
            finally:
                release.set()
            assert exporting.result(timeout=15).status_code == 200
            assert deleting.result(timeout=15).status_code == 200
    finally:
        event.remove(engine, 'before_cursor_execute', before)
