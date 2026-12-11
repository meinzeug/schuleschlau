"""Prove pre-admission revalidation without creating a job or usage."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from queue import Queue
from time import monotonic, sleep

import pytest
from schulpilot import private_pilot_package_preflight as gate
from schulpilot.db import DB, Child, Job, PrivatePilotCall, PrivatePilotGrant, Usage, engine
from sqlalchemy import select, text
from test_pilot_trial_preview import candidate  # noqa: F401
from test_private_pilot_package_calls import MATH, package_calls  # noqa: F401


@pytest.fixture
def before_package(package_calls, monkeypatch):  # noqa: F811
    family, bindings = package_calls
    source = bindings[MATH].source
    with DB.begin() as db:
        for job in bindings:
            db.delete(db.get(Job, job))
    monkeypatch.setattr(gate, "pending_package_source", lambda _db, day: source if day == source.day_id else None)
    monkeypatch.setattr(gate, "now", lambda: 1003)
    return family, source


def check(family_id, source):
    with DB.begin() as db:
        return gate.lock_pending_package(db, family_id, source)


def assert_no_admission():
    with DB() as db:
        assert db.scalars(select(Job)).all() == []
        assert db.scalars(select(Usage)).all() == []
        assert len(db.scalars(select(PrivatePilotCall)).all()) == 2


def test_exact_receipts_return_scope_but_never_admit(before_package):
    family, source = before_package
    with DB() as db:
        assert gate.lock_pending_package(db, family, source) is None
    assert check(family, replace(source, revision=source.revision + 1)) is None
    assert check("0" * 32, source) is None
    result = check(family, source)
    assert result.family_id == family and result.source == source and result.terms.ends == 1100
    assert_no_admission()


def test_grant_stop_commits_before_waiting_pre_admission(before_package, monkeypatch):
    if engine.dialect.name != "postgresql":
        pytest.skip("Requires real PostgreSQL row locks")
    family, source = before_package
    pid_queue = Queue(maxsize=1)
    original = gate._lock_grant

    def tagged(db, family_id):
        db.execute(text("SET LOCAL lock_timeout = '10s'"))
        pid_queue.put(db.scalar(text("SELECT pg_backend_pid()")), timeout=1)
        return original(db, family_id)

    monkeypatch.setattr(gate, "_lock_grant", tagged)
    with ThreadPoolExecutor(max_workers=1) as pool:
        with DB.begin() as stopper:
            stopper_pid = stopper.scalar(text("SELECT pg_backend_pid()"))
            grant = stopper.get(PrivatePilotGrant, family, with_for_update=True)
            grant.stopped_at = 1003
            stopper.flush()
            waiting = pool.submit(check, family, source)
            contender = pid_queue.get(timeout=5)
            with engine.connect() as observer:
                assert len({observer.scalar(text("SELECT pg_backend_pid()")), stopper_pid, contender}) == 3
                deadline = monotonic() + 4
                while not observer.scalar(text("SELECT :stopper = ANY(pg_blocking_pids(:contender))"),
                                          {"stopper": stopper_pid, "contender": contender}):
                    assert monotonic() < deadline and not waiting.done(), "preflight did not await grant lock"
                    sleep(0.025)
                # While blocked on the grant the contender must not hold Child.
                fresh_child = select(Child.id).where(Child.id == source.child_id).with_for_update(nowait=True)
                assert observer.scalar(fresh_child) == source.child_id
        assert waiting.result(timeout=5) is None
    assert_no_admission()
