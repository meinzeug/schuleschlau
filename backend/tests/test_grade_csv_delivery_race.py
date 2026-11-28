"""Synthetic grade CSV exports must honor revocation and erased grades."""
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest
from conftest import HEADERS, register
from fastapi.testclient import TestClient
from schulpilot import grades
from schulpilot.db import DB, Membership, Session, engine
from schulpilot.main import app
from sqlalchemy import event, select, update
from test_grades import mark
from test_stage_evidence_writer_lock import wait_for_db_lock

pytestmark = pytest.mark.skipif(engine.dialect.name != 'postgresql', reason='PostgreSQL transaction ordering')


@pytest.mark.parametrize('change', ['membership', 'grade', 'revision', 'session'])
def test_revocation_or_grade_erasure_during_csv_construction_blocks_delivery(api, household, mailbox, monkeypatch, change):
    owner, child = household
    family_id = owner['families'][0]['id']
    created = api.post(f'/api/children/{child["id"]}/grades', json=mark(child['id']))
    assert created.status_code == 201
    grade_id = created.json()['id']
    with TestClient(app, headers=HEADERS) as reader:
        other = register(reader, mailbox, 'synthetic-grade-reader@example.org')
        with DB.begin() as db:
            membership = Membership(user_id=other['id'], family_id=family_id, permission='view')
            db.add(membership)
            db.flush()
            member_id = membership.id
            session_id = db.scalar(select(Session.id).where(Session.user_id == other['id'], Session.revoked.is_(False)))
        entered, release = Event(), Event()
        original = grades.csv_cell

        def pause(*args, **kwargs):
            if not entered.is_set():
                entered.set()
                assert release.wait(15)
            return original(*args, **kwargs)

        monkeypatch.setattr(grades, 'csv_cell', pause)
        with ThreadPoolExecutor(max_workers=1) as pool:
            downloading = pool.submit(reader.get, f'/api/children/{child["id"]}/grades-export.csv')
            try:
                assert entered.wait(15)
                if change == 'membership':
                    result = api.delete(f'/api/families/{family_id}/members/{member_id}')
                elif change == 'grade':
                    result = api.delete(f'/api/children/{child["id"]}/grades/{grade_id}')
                elif change == 'revision':
                    result = api.put(f'/api/children/{child["id"]}/grades/{grade_id}',
                        json=mark(child['id'], value=1, revision=created.json()['revision']))
                else:
                    with DB.begin() as db:
                        db.execute(update(Session).where(Session.id == session_id).values(revoked=True))
                    result = None
                if result is not None:
                    assert result.status_code == 200, result.text
            finally:
                release.set()
            response = downloading.result(timeout=15)
        assert response.status_code in (401, 404, 409)
        assert not response.headers.get('content-type', '').startswith('text/csv')


@pytest.mark.parametrize('change', ['grade', 'session', 'membership'])
def test_late_erasure_or_revocation_waits_for_csv_release(api, household, mailbox, monkeypatch, change):
    owner, child = household
    family_id = owner['families'][0]['id']
    created = api.post(f'/api/children/{child["id"]}/grades', json=mark(child['id']))
    assert created.status_code == 201
    grade_id = created.json()['id']
    with TestClient(app, headers=HEADERS) as reader:
        other = register(reader, mailbox, 'synthetic-grade-final@example.org')
        with DB.begin() as db:
            membership = Membership(user_id=other['id'], family_id=family_id, permission='view')
            db.add(membership)
            db.flush()
            member_id = membership.id
            session_id = db.scalar(select(Session.id).where(Session.user_id == other['id'], Session.revoked.is_(False)))
        entered, release, waiting = Event(), Event(), Event()
        original, calls, pids = grades.csv_grade_snapshot, [], []

        def pause(row):
            result = original(row)
            calls.append(True)
            if len(calls) == 2:
                entered.set()
                assert release.wait(15)
            return result

        def before(_conn, cursor, statement, _parameters, _context, _executemany):
            prefix = {'session': ('update sessions',), 'grade': ('update children',),
                      'membership': ('update families', 'update children')}[change]
            if entered.is_set() and not release.is_set() and statement.lstrip().lower().startswith(prefix):
                pids.append(cursor.connection.info.backend_pid)
                waiting.set()

        monkeypatch.setattr(grades, 'csv_grade_snapshot', pause)
        event.listen(engine, 'before_cursor_execute', before)
        try:
            with ThreadPoolExecutor(max_workers=2) as pool:
                downloading = pool.submit(reader.get, f'/api/children/{child["id"]}/grades-export.csv')
                assert entered.wait(15)

                def alter():
                    if change == 'grade':
                        return api.delete(f'/api/children/{child["id"]}/grades/{grade_id}').status_code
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
                response = downloading.result(timeout=15)
                assert response.status_code == 200 and response.headers['content-type'].startswith('text/csv')
                assert changing.result(timeout=15) == 200
        finally:
            event.remove(engine, 'before_cursor_execute', before)


def test_parallel_csv_exports_of_same_child_can_finish(api, household, monkeypatch):
    _, child = household
    assert api.post(f'/api/children/{child["id"]}/grades', json=mark(child['id'])).status_code == 201
    entered, release = Event(), Event()
    original, calls = grades.csv_grade_snapshot, []

    def pause(row):
        result = original(row)
        calls.append(True)
        if len(calls) == 2:
            entered.set()
            assert release.wait(15)
        return result

    monkeypatch.setattr(grades, 'csv_grade_snapshot', pause)
    path = f'/api/children/{child["id"]}/grades-export.csv'
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(api.get, path)
        try:
            assert entered.wait(15)
            second = pool.submit(api.get, path)
            assert second.result(timeout=10).status_code == 200
        finally:
            release.set()
        assert first.result(timeout=15).status_code == 200
