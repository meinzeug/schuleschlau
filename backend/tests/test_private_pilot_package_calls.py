"""Isolated package ledger tests. Actual notebook binding is tested separately."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Barrier

import pytest
from schulpilot import private_pilot_package_calls as ledger
from schulpilot.db import DB, Job, PrivatePilotCall, PrivatePilotGrant
from schulpilot.private_pilot_package_source import PackageBinding, PackageSource, ScopedPackage
from schulpilot.private_pilot_policy import current_scope
from sqlalchemy import select
from test_pilot_trial_preview import _grant, candidate  # noqa: F401

FIRST, SECOND, MATH, EXTRA = (str(index) * 32 for index in range(1, 5))


@pytest.fixture
def package_calls(candidate, monkeypatch):  # noqa: F811
    request, _, _ = candidate
    family, child = request["family_id"], request["child_id"]
    source = PackageSource(child, "a"*32, "b"*32, "c"*32, 2, "d"*64, FIRST, SECOND, "e"*32, "f"*64)
    bindings = {job: PackageBinding(family, job, "a"*64, source) for job in (MATH, EXTRA)}
    with DB.begin() as db:
        db.add(_grant(request, starts=1000, ends=1100, call_limit=4, budget_micros=100))
        db.flush()
        for index, (job, purpose) in enumerate(((FIRST, "notebook_first_read"), (SECOND, "notebook_countercheck"))):
            db.add(PrivatePilotCall(job_id=job, family_id=family, purpose=purpose, charged_micros=20,
                                    claimed_at=1001 + index))
        for job in bindings:
            db.add(Job(id=job, child_id=child, kind="package", status="running", payload={},
                       idempotency="synthetic-pilot-math:" + job))
    monkeypatch.setattr(ledger, "now", lambda: 1003)

    def test_scope(db, job, *, current):
        terms = current_scope(db, family, child, ledger.PURPOSE, current=current)
        return ScopedPackage(bindings[job], terms) if terms and job in bindings else None

    monkeypatch.setattr(ledger, "package_scope", test_scope)
    return family, bindings


def record(fixture, job=MATH, quote=60):
    family, bindings = fixture
    return ledger.claim_package_attempt(family, job, quote, expected_binding=bindings[job])


def test_package_cost_shares_the_photo_budget_and_cannot_replay(package_calls):
    family, bindings = package_calls
    assert record(package_calls, quote=61) is None
    assert ledger.claim_package_attempt(family, MATH, 1, expected_binding=bindings[EXTRA]) is None
    ticket = record(package_calls)
    assert ticket and ledger.package_attempt_ready(ticket)
    assert record(package_calls, quote=1) is None
    assert record(package_calls, EXTRA, 1) is None
    with DB.begin() as db:
        assert ledger.lock_package_result(db, ticket)
        assert not ledger.lock_package_result(db, replace(ticket, charged_micros=59))
        assert {(row.purpose, row.charged_micros) for row in db.scalars(select(PrivatePilotCall))} == {
            ("notebook_first_read", 20), ("notebook_countercheck", 20), ("notebook_package", 60),
        }


@pytest.mark.parametrize("reason", ["stop", "expiry", "queued", "revision", "call_limit"])
def test_changed_package_cannot_send_or_publish(package_calls, monkeypatch, reason):
    family, bindings = package_calls
    if reason == "call_limit":
        with DB.begin() as db:
            db.get(PrivatePilotGrant, family).call_limit = 2
        assert record(package_calls, quote=1) is None
        return
    ticket = record(package_calls)
    assert ticket
    if reason == "expiry":
        monkeypatch.setattr(ledger, "now", lambda: 1100)
    elif reason == "revision":
        bindings[MATH] = replace(bindings[MATH], source=replace(bindings[MATH].source, revision=3))
    else:
        with DB.begin() as db:
            if reason == "stop":
                db.get(PrivatePilotGrant, family).stopped_at = 1003
            else:
                db.get(Job, MATH).status = "queued"
    assert not ledger.package_attempt_ready(ticket)
    with DB.begin() as db:
        assert not ledger.lock_package_result(db, ticket)
        assert db.get(PrivatePilotCall, MATH).charged_micros == 60


def test_new_job_cannot_repeat_package_charge_even_with_unused_capacity(package_calls):
    barrier = Barrier(2)

    def claim(job):
        barrier.wait(timeout=5)
        return record(package_calls, job, quote=10) is not None

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(claim, (MATH, EXTRA))) == [False, True]
    with DB() as db:
        [row] = db.scalars(select(PrivatePilotCall).where(PrivatePilotCall.purpose == ledger.PURPOSE))
        assert row.charged_micros == 10
