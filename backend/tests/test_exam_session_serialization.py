"""Concurrent session revocation around synthetic exam planning."""
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest
from fastapi.testclient import TestClient
from schulpilot import exams
from schulpilot.db import DB, Child, Job, Session, Usage, engine
from schulpilot.exam_models import Exam
from schulpilot.main import app
from sqlalchemy import select, text, update
from sqlalchemy.exc import OperationalError
from test_exams import body, create
from test_exams import book as book

pytestmark = pytest.mark.skipif(engine.dialect.name != 'postgresql', reason='PostgreSQL row locks')


@pytest.mark.parametrize('role', ['parent', 'child'])
def test_exam_plan_serializes_session_revocation(api, book, monkeypatch, role):
    client = api if role == 'parent' else book['client']
    with DB() as db:
        user_id = book['parent']['id'] if role == 'parent' else db.get(Child, book['child']['id']).user_id
        session_id = db.scalar(select(Session.id).where(Session.user_id == user_id, Session.revoked.is_(False)))
    entered, release = Event(), Event()
    original = exams.plan_values

    def pause(*args, **kwargs):
        entered.set()
        assert release.wait(15)
        return original(*args, **kwargs)

    monkeypatch.setattr(exams, 'plan_values', pause)

    def create():
        with TestClient(app, headers=dict(client.headers)) as request:
            return request.post(f'/api/children/{book["child"]["id"]}/exams', json=body(book),
                                headers={'Idempotency-Key': 'artificial-session-race'})

    blocked = False
    with ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(create)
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
    assert response.status_code == 201, response.text
    assert blocked, 'revocation committed after the last session check and before the plan commit'


@pytest.mark.parametrize('role', ['parent', 'child'])
@pytest.mark.parametrize('action', ['create', 'update', 'replay'])
def test_exam_mutations_and_replays_fail_closed_when_session_is_locked(api, book, role, action):
    client = api if role == 'parent' else book['client']
    key = 'synthetic-existing-exam-key'
    existing = create(client, book, key=key) if action != 'create' else None
    with DB() as db:
        user_id = book['parent']['id'] if role == 'parent' else db.get(Child, book['child']['id']).user_id
        session_id = db.scalar(select(Session.id).where(Session.user_id == user_id, Session.revoked.is_(False)))
    with DB.begin() as blocker:
        blocker.scalar(select(Session).where(Session.id == session_id).with_for_update())
        if action == 'update':
            response = client.put(f'/api/exams/{existing["id"]}', json={**body(book), 'revision': existing['revision']})
        else:
            response = client.post(f'/api/children/{book["child"]["id"]}/exams', json=body(book),
                                   headers={'Idempotency-Key': key})
        assert response.status_code == 409, response.text
    with DB() as db:
        exams_after = list(db.scalars(select(Exam).where(Exam.child_id == book['child']['id'])))
        assert len(exams_after) == (1 if existing else 0)
        if existing:
            assert exams_after[0].revision == existing['revision']


@pytest.mark.parametrize('role', ['parent', 'child'])
def test_revocation_while_waiting_for_child_rejects_exam_plan(api, book, monkeypatch, role):
    client = api if role == 'parent' else book['client']
    with DB() as db:
        user_id = book['parent']['id'] if role == 'parent' else db.get(Child, book['child']['id']).user_id
        session_id = db.scalar(select(Session.id).where(Session.user_id == user_id, Session.revoked.is_(False)))
    entered = Event()
    original = exams.child_access

    def signal(*args, **kwargs):
        result = original(*args, **kwargs)
        entered.set()
        return result

    monkeypatch.setattr(exams, 'child_access', signal)

    def submit():
        with TestClient(app, headers=dict(client.headers)) as request:
            return request.post(f'/api/children/{book["child"]["id"]}/exams', json=body(book),
                                headers={'Idempotency-Key': 'synthetic-revoked-wait'})

    with ThreadPoolExecutor(max_workers=1) as executor:
        with DB.begin() as blocker:
            blocker.scalar(select(Child).where(Child.id == book['child']['id']).with_for_update())
            future = executor.submit(submit)
            assert entered.wait(15)
            with DB.begin() as db:
                db.execute(update(Session).where(Session.id == session_id).values(revoked=True))
        response = future.result(timeout=15)
    assert response.status_code == 401, response.text
    with DB() as db:
        assert db.scalar(select(Exam.id).where(Exam.child_id == book['child']['id'])) is None


def test_exam_preparation_never_reserves_under_locked_child_session(api, book):
    exam = create(book['client'], book)
    with DB() as db:
        user_id = db.get(Child, book['child']['id']).user_id
        session_id = db.scalar(select(Session.id).where(Session.user_id == user_id, Session.revoked.is_(False)))
    with DB.begin() as blocker:
        blocker.scalar(select(Session).where(Session.id == session_id).with_for_update())
        response = book['client'].post(
            f'/api/exams/{exam["id"]}/sessions/{exam["sessions"][0]["id"]}/prepare',
            headers={'Idempotency-Key': 'synthetic-blocked-preparation'})
        assert response.status_code == 409, response.text
    with DB() as db:
        assert db.scalar(select(Job.id).where(Job.child_id == book['child']['id'])) is None
        assert db.scalar(select(Usage.id).where(Usage.child_id == book['child']['id'])) is None
