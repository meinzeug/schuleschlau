"""Synthetic profile writes serialize against parent session revocation."""
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest
from conftest import HEADERS, register
from fastapi.testclient import TestClient
from schulpilot import curriculum
from schulpilot.curriculum_models import ChildCurriculumChange, ChildCurriculumProfile
from schulpilot.db import DB, Child, Membership, Session, engine
from schulpilot.main import app
from sqlalchemy import event, select, text, update
from sqlalchemy.exc import OperationalError
from test_curriculum import headers, payload, url
from test_stage_evidence_writer_lock import wait_for_db_lock

pytestmark = pytest.mark.skipif(engine.dialect.name != 'postgresql', reason='PostgreSQL row locks')


def test_curriculum_save_serializes_session_revocation(api, household, monkeypatch):
    parent, child = household
    value = payload(api, household)
    with DB() as db:
        session_id = db.scalar(select(Session.id).where(Session.user_id == parent['id'], Session.revoked.is_(False)))
    entered, release = Event(), Event()
    original = curriculum.fingerprint

    def pause(*args, **kwargs):
        entered.set()
        assert release.wait(15)
        return original(*args, **kwargs)

    monkeypatch.setattr(curriculum, 'fingerprint', pause)

    def save():
        return api.put(url(child), headers=headers(parent, 'synthetic-profile-race'), json=value)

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
    assert blocked, 'session revocation committed before the curriculum profile'


@pytest.mark.parametrize('replay', [False, True])
def test_profile_save_and_replay_do_not_proceed_under_locked_session(api, household, replay):
    parent, child = household
    value = payload(api, household)
    key = 'synthetic-existing-profile-key'
    if replay:
        assert api.put(url(child), headers=headers(parent, key), json=value).status_code == 200
    with DB() as db:
        session_id = db.scalar(select(Session.id).where(Session.user_id == parent['id'], Session.revoked.is_(False)))
    with DB.begin() as blocker:
        blocker.scalar(select(Session).where(Session.id == session_id).with_for_update())
        response = api.put(url(child), headers=headers(parent, key), json=value)
        assert response.status_code == 409, response.text
    with DB() as db:
        rows = list(db.scalars(select(ChildCurriculumChange).where(ChildCurriculumChange.child_id == child['id'])))
        assert len(rows) == int(replay)
        assert (db.get(ChildCurriculumProfile, child['id']) is not None) == replay


def test_revoked_session_while_child_locked_never_saves_profile(api, household):
    parent, child = household
    value = payload(api, household)
    with DB() as db:
        session_id = db.scalar(select(Session.id).where(Session.user_id == parent['id'], Session.revoked.is_(False)))
    waiting = Event()
    pids = []

    def before(_conn, cursor, statement, _parameters, _context, _executemany):
        if statement.lstrip().lower().startswith('update children'):
            pids.append(cursor.connection.info.backend_pid)
            waiting.set()

    event.listen(engine, 'before_cursor_execute', before)
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            with DB.begin() as blocker:
                blocker.scalar(select(Child).where(Child.id == child['id']).with_for_update())
                future = pool.submit(api.put, url(child), headers=headers(parent, 'synthetic-waiting-profile'), json=value)
                assert waiting.wait(15)
                wait_for_db_lock(pids[0])
                with DB.begin() as db:
                    db.execute(update(Session).where(Session.id == session_id).values(revoked=True))
            response = future.result(timeout=15)
        assert response.status_code == 401, response.text
    finally:
        event.remove(engine, 'before_cursor_execute', before)
    with DB() as db:
        assert db.get(ChildCurriculumProfile, child['id']) is None
        assert db.scalar(select(ChildCurriculumChange.id).where(ChildCurriculumChange.child_id == child['id'])) is None


@pytest.mark.parametrize('revoke_first', [False, True])
def test_profile_save_and_actual_family_revocation_serialize(api, household, mailbox, monkeypatch, revoke_first):
    owner, child = household
    family_id = owner['families'][0]['id']
    with TestClient(app, headers=HEADERS) as member_client:
        other = register(member_client, mailbox, 'synthetic-profile-member@example.org')
        with DB.begin() as db:
            member = Membership(user_id=other['id'], family_id=family_id, permission='manage')
            db.add(member)
            db.flush()
            member_id = member.id
        value = payload(member_client, (other, child))
        first, release, waiting = Event(), Event(), Event()
        pids = []
        original = curriculum.fingerprint

        def pause_profile(value):
            if isinstance(value, dict) and 'profile_revision' in value:
                first.set()
                assert release.wait(15)
            return original(value)

        def after(_conn, _cursor, statement, _parameters, _context, _executemany):
            if revoke_first and not first.is_set() and statement.lstrip().lower().startswith('update children'):
                first.set()
                assert release.wait(15)

        def before(_conn, cursor, statement, _parameters, _context, _executemany):
            if first.is_set() and not release.is_set() and statement.lstrip().lower().startswith('update children'):
                pids.append(cursor.connection.info.backend_pid)
                waiting.set()

        monkeypatch.setattr(curriculum, 'fingerprint', pause_profile)
        event.listen(engine, 'after_cursor_execute', after)
        event.listen(engine, 'before_cursor_execute', before)
        try:
            with ThreadPoolExecutor(max_workers=2) as pool:
                def save():
                    return member_client.put(url(child), headers=headers(other, 'synthetic-member-profile'), json=value)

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
            profile = db.get(ChildCurriculumProfile, child['id'])
            assert (profile is None) == revoke_first
            assert db.get(Child, child['id']) is not None
