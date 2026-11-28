"""Synthetic avatar delivery must not outlive a revoked account session."""
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest
from schulpilot import profile_images
from schulpilot.db import DB, Session, User, engine
from sqlalchemy import event, select, update
from test_profile_images import headers, picture, register, upload
from test_stage_evidence_writer_lock import wait_for_db_lock

pytestmark = pytest.mark.skipif(engine.dialect.name != 'postgresql', reason='PostgreSQL transaction ordering')


def test_revoked_session_during_file_read_never_delivers_avatar(api, mailbox, monkeypatch):
    user = register(api, mailbox)
    saved = upload(api).json()
    with DB() as db:
        session_id = db.scalar(select(Session.id).where(Session.user_id == user['id'], Session.revoked.is_(False)))
    entered, release = Event(), Event()
    original = profile_images.image_bytes

    def pause(*args, **kwargs):
        image = original(*args, **kwargs)
        entered.set()
        assert release.wait(15)
        return image

    monkeypatch.setattr(profile_images, 'image_bytes', pause)
    with ThreadPoolExecutor(max_workers=1) as pool:
        downloading = pool.submit(api.get, '/api' + saved['avatar_url'])
        try:
            assert entered.wait(15)
            with DB.begin() as db:
                db.execute(update(Session).where(Session.id == session_id).values(revoked=True))
        finally:
            release.set()
        response = downloading.result(timeout=15)
    assert response.status_code == 401
    assert response.headers.get('content-type') != 'image/jpeg'


@pytest.mark.parametrize('change', ['disable', 'replace', 'delete'])
def test_changed_avatar_or_disabled_account_during_read_is_not_delivered(api, mailbox, monkeypatch, change):
    user = register(api, mailbox)
    saved = upload(api).json()
    entered, release = Event(), Event()
    original = profile_images.image_bytes

    def pause(*args, **kwargs):
        image = original(*args, **kwargs)
        entered.set()
        assert release.wait(15)
        return image

    monkeypatch.setattr(profile_images, 'image_bytes', pause)
    with ThreadPoolExecutor(max_workers=1) as pool:
        downloading = pool.submit(api.get, '/api' + saved['avatar_url'])
        try:
            assert entered.wait(15)
            if change == 'disable':
                with DB.begin() as db:
                    db.execute(update(User).where(User.id == user['id']).values(disabled=True))
            elif change == 'replace':
                assert upload(api, picture(color=(3, 4, 5)), saved['avatar_revision']).status_code == 200
            else:
                assert api.delete('/api/auth/me/avatar', headers=headers(saved['avatar_revision'])).status_code == 200
        finally:
            release.set()
        result = downloading.result(timeout=15)
    assert result.status_code == (401 if change == 'disable' else 404)
    assert result.headers.get('content-type') != 'image/jpeg'


@pytest.mark.parametrize('change', ['session', 'delete'])
def test_final_avatar_authority_remains_locked_until_response(api, mailbox, monkeypatch, change):
    from schulpilot import schulbuddy

    user = register(api, mailbox)
    saved = upload(api).json()
    with DB() as db:
        session_id = db.scalar(select(Session.id).where(Session.user_id == user['id'], Session.revoked.is_(False)))
    entered, release, waiting = Event(), Event(), Event()
    original, pids = schulbuddy.lock_sender_after_child, []

    def pause(*args, **kwargs):
        result = original(*args, **kwargs)
        entered.set()
        assert release.wait(15)
        return result

    def before(_conn, cursor, statement, _parameters, _context, _executemany):
        prefix = 'update sessions' if change == 'session' else 'update users'
        if entered.is_set() and not release.is_set() and statement.lstrip().lower().startswith(prefix):
            pids.append(cursor.connection.info.backend_pid)
            waiting.set()

    monkeypatch.setattr(schulbuddy, 'lock_sender_after_child', pause)
    event.listen(engine, 'before_cursor_execute', before)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            downloading = pool.submit(api.get, '/api' + saved['avatar_url'])
            assert entered.wait(15)

            def alter():
                if change == 'delete':
                    return api.delete('/api/auth/me/avatar', headers=headers(saved['avatar_revision'])).status_code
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
            assert result.status_code == 200 and result.headers['content-type'] == 'image/jpeg'
            assert changing.result(timeout=15) == 200
    finally:
        event.remove(engine, 'before_cursor_execute', before)
