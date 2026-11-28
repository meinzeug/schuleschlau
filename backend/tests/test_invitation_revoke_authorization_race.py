"""Invitation changes must not outlive the owner's authority."""
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest
from schulpilot import admin_users, families
from schulpilot.db import DB, Membership, Session, Token, engine, now
from schulpilot.security import digest
from sqlalchemy import event, select, update
from test_stage_evidence_writer_lock import wait_for_db_lock


@pytest.mark.parametrize('change', ['session', 'permission', 'membership', 'reinvite'])
def test_lost_authority_cannot_revoke_invitation(api, household, monkeypatch, change):
    owner, _ = household
    family_id = owner['families'][0]['id']
    bearer = api.headers['Authorization'].split(' ', 1)[1]
    with DB.begin() as db:
        session_id = db.scalar(select(Session.id).where(Session.token_hash == digest(bearer)))
        membership = db.scalar(select(Membership).where(Membership.user_id == owner['id'],
                                                        Membership.family_id == family_id))
        membership_id = membership.id
        invite = Token(digest=digest('SYNTHETIC_PRIVATE_INVITE'), purpose='invite', family_id=family_id,
                       email='synthetic-invited@example.org', permission='view', expires=int(now()) + 3600)
        db.add(invite)
        db.flush()
        invite_id = invite.id
    reached, resume = Event(), Event()
    original = families.family_access

    def paused_access(*args, **kwargs):
        result = original(*args, **kwargs)
        if not reached.is_set():
            reached.set()
            assert resume.wait(15)
        return result

    monkeypatch.setattr(families, 'family_access', paused_access)
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(api.delete, f'/api/families/{family_id}/invitations/{invite_id}')
        try:
            assert reached.wait(15)
            with DB.begin() as db:
                if change == 'session':
                    db.get(Session, session_id).revoked = True
                elif change == 'permission':
                    db.get(Membership, membership_id).permission = 'view'
                else:
                    db.delete(db.get(Membership, membership_id))
                    if change == 'reinvite':
                        db.flush()
                        db.add(Membership(user_id=owner['id'], family_id=family_id, permission='owner'))
        finally:
            resume.set()
        result = pending.result(timeout=15)
    assert result.status_code in (401, 403, 404, 409)
    with DB() as db:
        assert not db.get(Token, invite_id).used


@pytest.mark.skipif(engine.dialect.name != 'postgresql', reason='PostgreSQL transaction ordering')
@pytest.mark.parametrize('change', ['session', 'membership', 'token'])
def test_authorized_invitation_revoke_completes_before_concurrent_change(api, household, monkeypatch, change):
    owner, _ = household
    family_id = owner['families'][0]['id']
    bearer = api.headers['Authorization'].split(' ', 1)[1]
    with DB.begin() as db:
        session_id = db.scalar(select(Session.id).where(Session.token_hash == digest(bearer)))
        membership_id = db.scalar(select(Membership.id).where(Membership.user_id == owner['id'],
                                                              Membership.family_id == family_id))
        invite = Token(digest=digest('SYNTHETIC_PRIVATE_INVITE'), purpose='invite', family_id=family_id,
                       email='synthetic-invited@example.org', permission='view', expires=int(now()) + 3600)
        db.add(invite)
        db.flush()
        invite_id = invite.id
    reached, resume, waiting = Event(), Event(), Event()
    original, calls, pids = admin_users._target_rows, [], []

    def paused_lock(*args, **kwargs):
        result = original(*args, **kwargs)
        calls.append(True)
        if len(calls) == 3:
            reached.set()
            assert resume.wait(15)
        return result

    def observe(_conn, cursor, statement, _parameters, _context, _executemany):
        prefix = {'session': 'update sessions', 'membership': 'update memberships', 'token': 'update tokens'}[change]
        if reached.is_set() and not resume.is_set() and statement.lstrip().lower().startswith(prefix):
            pids.append(cursor.connection.info.backend_pid)
            waiting.set()

    def alter():
        with DB.begin() as db:
            if change == 'session':
                db.execute(update(Session).where(Session.id == session_id).values(revoked=True))
            elif change == 'membership':
                db.execute(update(Membership).where(Membership.id == membership_id).values(permission='view'))
            else:
                db.execute(update(Token).where(Token.id == invite_id).values(expires=Token.expires + 1))

    monkeypatch.setattr(admin_users, '_target_rows', paused_lock)
    event.listen(engine, 'before_cursor_execute', observe)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            revoking = pool.submit(api.delete, f'/api/families/{family_id}/invitations/{invite_id}')
            try:
                assert reached.wait(15)
                concurrent = pool.submit(alter)
                assert waiting.wait(15)
                wait_for_db_lock(pids[0])
            finally:
                resume.set()
            assert revoking.result(timeout=15).status_code == 200
            concurrent.result(timeout=15)
        with DB() as db:
            assert db.get(Token, invite_id).used
    finally:
        event.remove(engine, 'before_cursor_execute', observe)
