"""Synthetic private source images must not outlive authorization or revision."""
import hashlib
import io
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest
from conftest import HEADERS, register
from fastapi.testclient import TestClient
from PIL import Image
from schulpilot import materials, private_images
from schulpilot.config import settings
from schulpilot.db import DB, Material, Membership, Session, engine
from schulpilot.main import app
from sqlalchemy import event, select, update
from test_stage_evidence_writer_lock import wait_for_db_lock

pytestmark = pytest.mark.skipif(engine.dialect.name != 'postgresql', reason='PostgreSQL transaction ordering')


@pytest.fixture
def source(household):
    _, child = household
    folder = settings.data_dir / 'uploads'
    folder.mkdir(exist_ok=True)
    path = folder / 'synthetic-auth-photo.jpg'
    Image.new('RGB', (200, 120), 'blue').save(path, 'JPEG')
    with DB.begin() as db:
        row = Material(child_id=child['id'], title='Synthetic photo', path=path.name,
            content='Synthetic diagram', source_blocks=[{'kind': 'diagram_text', 'text': 'Synthetic diagram',
                'image_region': {'left': 100, 'top': 100, 'right': 900, 'bottom': 900}}])
        db.add(row)
        db.flush()
        return row.id


def source_path(source, view):
    if view == 'image':
        return f'/api/materials/{source}/image'
    if view == 'figure':
        return f'/api/materials/{source}/figures/0?revision=1'
    from schulpilot.source_lineage import block_data

    with DB() as db:
        block_id = block_data(db.get(Material, source))[0]['block_id']
    return f'/api/materials/{source}/source-blocks/{block_id}/image?revision=1'


@pytest.mark.parametrize('view', ['image', 'figure', 'block'])
@pytest.mark.parametrize('change', ['session', 'source', 'path', 'region', 'block'])
def test_revocation_or_source_revision_during_image_read_blocks_delivery(api, household, source, monkeypatch, view, change):
    if view == 'image' and change == 'region':
        pytest.skip('The full photo does not depend on crop geometry')
    if view != 'block' and change == 'block':
        pytest.skip('Only the block-ID endpoint binds the full literal block')
    parent, _ = household
    with DB() as db:
        session_id = db.scalar(select(Session.id).where(Session.user_id == parent['id'], Session.revoked.is_(False)))
    entered, release = Event(), Event()
    original = private_images.read

    def pause(*args, **kwargs):
        data = original(*args, **kwargs)
        entered.set()
        assert release.wait(15)
        return data

    monkeypatch.setattr(private_images, 'read', pause)
    path = source_path(source, view)
    with ThreadPoolExecutor(max_workers=1) as pool:
        downloading = pool.submit(api.get, path)
        try:
            assert entered.wait(15)
            with DB.begin() as db:
                if change == 'session':
                    db.execute(update(Session).where(Session.id == session_id).values(revoked=True))
                elif change == 'source':
                    db.execute(update(Material).where(Material.id == source).values(revision=Material.revision + 1))
                elif change == 'path':
                    db.execute(update(Material).where(Material.id == source).values(path='new-artificial-photo.jpg'))
                elif change == 'region':
                    row = db.get(Material, source)
                    row.source_blocks = [{**row.source_blocks[0], 'image_region':
                        {'left': 150, 'top': 100, 'right': 900, 'bottom': 900}}]
                else:
                    row = db.get(Material, source)
                    row.source_blocks = [{**row.source_blocks[0], 'purpose': 'diagram'}]
        finally:
            release.set()
        result = downloading.result(timeout=15)
    assert result.status_code == (401 if change == 'session' else 409)
    assert result.headers.get('content-type') != 'image/jpeg'


@pytest.mark.parametrize('view', ['image', 'figure', 'block'])
def test_actual_membership_revocation_during_image_read_prevents_delivery(api, household, mailbox, source, monkeypatch, view):
    parent, _ = household
    family_id = parent['families'][0]['id']
    with TestClient(app, headers=HEADERS) as reader:
        other = register(reader, mailbox, 'synthetic-photo-reader@example.org')
        with DB.begin() as db:
            member = Membership(user_id=other['id'], family_id=family_id, permission='view')
            db.add(member)
            db.flush()
            member_id = member.id
        entered, release = Event(), Event()
        original = private_images.read

        def pause(*args, **kwargs):
            data = original(*args, **kwargs)
            entered.set()
            assert release.wait(15)
            return data

        monkeypatch.setattr(private_images, 'read', pause)
        with ThreadPoolExecutor(max_workers=1) as pool:
            downloading = pool.submit(reader.get, source_path(source, view))
            try:
                assert entered.wait(15)
                assert api.delete(f'/api/families/{family_id}/members/{member_id}').status_code == 200
            finally:
                release.set()
            result = downloading.result(timeout=15)
        assert result.status_code in (401, 404, 409)
        assert result.headers.get('content-type') != 'image/jpeg'


@pytest.mark.parametrize('view', ['image', 'figure', 'block'])
def test_bytes_mismatching_saved_image_digest_are_not_delivered(api, source, monkeypatch, view):
    original = private_images.read
    with DB.begin() as db:
        row = db.get(Material, source)
        row.image_digest = hashlib.sha256(original(row.path)).hexdigest()
    output = io.BytesIO()
    Image.new('RGB', (200, 120), 'red').save(output, 'JPEG')
    monkeypatch.setattr(private_images, 'read', lambda *_args, **_kwargs: output.getvalue())
    result = api.get(source_path(source, view))
    assert result.status_code == 409
    assert result.headers.get('content-type') != 'image/jpeg'


@pytest.mark.parametrize('view', ['image', 'figure', 'block'])
def test_membership_revocation_waits_for_final_image_decision(api, household, mailbox, source, monkeypatch, view):
    parent, _ = household
    family_id = parent['families'][0]['id']
    with TestClient(app, headers=HEADERS) as reader:
        other = register(reader, mailbox, 'synthetic-photo-final@example.org')
        with DB.begin() as db:
            member = Membership(user_id=other['id'], family_id=family_id, permission='view')
            db.add(member)
            db.flush()
            member_id = member.id
        entered, release, waiting = Event(), Event(), Event()
        original, pids, calls = materials.child_access, [], []

        def pause(*args, **kwargs):
            result = original(*args, **kwargs)
            calls.append(True)
            if len(calls) == (3 if view == 'block' else 2):
                entered.set()
                assert release.wait(15)
            return result

        def before(_conn, cursor, statement, _parameters, _context, _executemany):
            if entered.is_set() and not release.is_set() and statement.lstrip().lower().startswith(('update families', 'update children')):
                pids.append(cursor.connection.info.backend_pid)
                waiting.set()

        monkeypatch.setattr(materials, 'child_access', pause)
        event.listen(engine, 'before_cursor_execute', before)
        try:
            with ThreadPoolExecutor(max_workers=2) as pool:
                downloading = pool.submit(reader.get, source_path(source, view))
                assert entered.wait(15)
                revoking = pool.submit(api.delete, f'/api/families/{family_id}/members/{member_id}')
                try:
                    assert waiting.wait(15)
                    wait_for_db_lock(pids[0])
                finally:
                    release.set()
                assert downloading.result(timeout=15).status_code == 200
                assert revoking.result(timeout=15).status_code == 200
        finally:
            event.remove(engine, 'before_cursor_execute', before)


@pytest.mark.parametrize('view', ['image', 'figure', 'block'])
@pytest.mark.parametrize('change', ['session', 'source'])
def test_final_image_decision_blocks_late_revocation_or_revision(api, household, source, monkeypatch, view, change):
    parent, _ = household
    with DB() as db:
        session_id = db.scalar(select(Session.id).where(Session.user_id == parent['id'], Session.revoked.is_(False)))
    entered, release, waiting = Event(), Event(), Event()
    original, pids, calls = materials.child_access, [], []

    def pause(*args, **kwargs):
        result = original(*args, **kwargs)
        calls.append(True)
        # The block-ID route performs one extra access before source_figure.
        if len(calls) == (3 if view == 'block' else 2):
            entered.set()
            assert release.wait(15)
        return result

    def before(_conn, cursor, statement, _parameters, _context, _executemany):
        prefix = 'update sessions' if change == 'session' else 'update materials'
        if entered.is_set() and not release.is_set() and statement.lstrip().lower().startswith(prefix):
            pids.append(cursor.connection.info.backend_pid)
            waiting.set()

    monkeypatch.setattr(materials, 'child_access', pause)
    event.listen(engine, 'before_cursor_execute', before)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            downloading = pool.submit(api.get, source_path(source, view))
            assert entered.wait(15)

            def alter():
                with DB.begin() as db:
                    if change == 'session':
                        db.execute(update(Session).where(Session.id == session_id).values(revoked=True))
                    else:
                        db.execute(update(Material).where(Material.id == source).values(revision=Material.revision + 1))

            changing = pool.submit(alter)
            try:
                assert waiting.wait(15)
                wait_for_db_lock(pids[0])
            finally:
                release.set()
            assert downloading.result(timeout=15).status_code == 200
            changing.result(timeout=15)
    finally:
        event.remove(engine, 'before_cursor_execute', before)


def test_same_session_can_load_two_images_concurrently(api, source, monkeypatch):
    entered, release = Event(), Event()
    original, calls = materials.child_access, []

    def pause(*args, **kwargs):
        result = original(*args, **kwargs)
        calls.append(True)
        if len(calls) == 2:
            entered.set()
            assert release.wait(15)
        return result

    monkeypatch.setattr(materials, 'child_access', pause)
    path = source_path(source, 'image')
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(api.get, path)
        try:
            assert entered.wait(15)
            second = pool.submit(api.get, path)
            assert second.result(timeout=10).status_code == 200
        finally:
            release.set()
        assert first.result(timeout=15).status_code == 200
