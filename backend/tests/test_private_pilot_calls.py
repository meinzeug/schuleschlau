"""Accounting tests with fictitious job identities; real binding tested separately."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Barrier

import pytest
from schulpilot import private_pilot_calls as ledger
from schulpilot.db import DB, FamilyTrial, PrivatePilotCall, PrivatePilotGrant
from sqlalchemy import select
from test_pilot_trial_preview import _grant, candidate  # noqa: F401

FIRST, SECOND, THIRD = ("1" * 32, "2" * 32, "3" * 32)


@pytest.fixture
def bound(candidate, monkeypatch):  # noqa: F811
    request, _, _ = candidate
    family, child = request["family_id"], request["child_id"]
    with DB.begin() as db:
        db.add(_grant(request, starts=1000, ends=1010, call_limit=2, budget_micros=100))
    monkeypatch.setattr(ledger, "now", lambda: 1001)
    monkeypatch.setattr(ledger, "photo_purpose", lambda _db, job: (
        family, child, "notebook_countercheck" if job == SECOND else "notebook_first_read"
    ) if job in {FIRST, SECOND, THIRD} else None)
    return family


def test_exact_cost_boundary_and_no_replay(bound):
    assert not ledger.claim_photo_attempt(bound, FIRST, 101)
    assert ledger.claim_photo_attempt(bound, FIRST, 80)
    assert not ledger.claim_photo_attempt(bound, FIRST, 1)
    assert not ledger.claim_photo_attempt(bound, SECOND, 21)
    assert ledger.claim_photo_attempt(bound, SECOND, 20)
    assert not ledger.claim_photo_attempt(bound, THIRD, 1)
    with DB() as db:
        second = db.get(PrivatePilotCall, SECOND)
        assert (second.purpose, second.charged_micros, second.claimed_at) == ("notebook_countercheck", 20, 1001)
        assert db.get(FamilyTrial, bound) is None


@pytest.mark.parametrize("quote", [True, None, 2.5, 0, -1, 2**31])
def test_bad_quote_never_charges(bound, quote):
    assert not ledger.claim_photo_attempt(bound, FIRST, quote)
    with DB() as db:
        assert db.get(PrivatePilotCall, FIRST) is None


@pytest.mark.parametrize("reason", ["expired", "not_started", "stop", "unbound", "wrong_family", "no_quote_capacity"])
def test_failed_checks_leave_no_charge(bound, reason, monkeypatch):
    family, job, quote = bound, FIRST, 1
    if reason in {"expired", "not_started"}:
        monkeypatch.setattr(ledger, "now", lambda: 1010 if reason == "expired" else 999)
    if reason == "stop":
        with DB.begin() as db:
            db.get(PrivatePilotGrant, family).stopped_at = 1001
    if reason == "unbound":
        job = "4" * 32
    if reason == "wrong_family":
        family = "a" * 32
    if reason == "no_quote_capacity":
        quote = 101
    assert not ledger.claim_photo_attempt(family, job, quote)
    with DB() as db:
        assert db.scalar(select(PrivatePilotCall).where(PrivatePilotCall.family_id == bound)) is None


@pytest.mark.parametrize("jobs", [(FIRST, FIRST), (FIRST, SECOND)])
@pytest.mark.parametrize("limiting", ["calls", "cost"])
def test_parallel_claims_do_not_double_spend(bound, jobs, limiting):
    if limiting == "calls":
        with DB.begin() as db:
            db.get(PrivatePilotGrant, bound).call_limit = 1
    barrier = Barrier(2)

    def try_claim(job):
        barrier.wait(timeout=5)
        return bool(ledger.claim_photo_attempt(bound, job, 10 if limiting == "calls" else 75))

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(try_claim, jobs)) == [False, True]
    with DB() as db:
        assert len(db.scalars(select(PrivatePilotCall).where(PrivatePilotCall.family_id == bound)).all()) == 1


def test_matching_attempt_can_publish_without_increasing_charge(bound):
    attempt = ledger.claim_photo_attempt(bound, FIRST, 60)
    assert ledger.photo_attempt_ready(attempt)
    with DB.begin() as db:
        assert ledger.lock_photo_result(db, attempt)
        assert not ledger.lock_photo_result(db, replace(attempt, purpose="notebook_countercheck"))
        assert not ledger.lock_photo_result(db, replace(attempt, charged_micros=59))
        assert not ledger.lock_photo_result(db, replace(attempt, job_id=SECOND))
        assert db.get(PrivatePilotCall, FIRST).charged_micros == 60


@pytest.mark.parametrize("reason", ["stop", "expiry", "lineage", "no_record"])
def test_claimed_attempt_rechecked_before_send_and_when_reply_returns(bound, reason, monkeypatch):
    attempt = ledger.claim_photo_attempt(bound, FIRST, 60)
    assert ledger.photo_attempt_ready(attempt)
    if reason == "stop":
        with DB.begin() as db:
            db.get(PrivatePilotGrant, bound).stopped_at = 1001
    elif reason == "expiry":
        monkeypatch.setattr(ledger, "now", lambda: 1010)
    elif reason == "lineage":
        monkeypatch.setattr(ledger, "photo_purpose", lambda _db, _job: None)
    else:
        with DB.begin() as db:
            row = db.get(PrivatePilotCall, FIRST)
            db.delete(row)
    assert not ledger.photo_attempt_ready(attempt)
    with DB.begin() as db:
        assert not ledger.lock_photo_result(db, attempt)
        charge = db.get(PrivatePilotCall, FIRST)
        if reason == "no_record":
            assert charge is None
        else:
            assert charge.charged_micros == 60
