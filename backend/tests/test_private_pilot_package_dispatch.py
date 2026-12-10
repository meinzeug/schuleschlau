"""Artificial DB-only tests for send and publication decisions, without HTTP."""
from dataclasses import replace

import pytest
from schulpilot import private_pilot_package_calls as ledger
from schulpilot import private_pilot_package_dispatch as dispatch
from schulpilot.db import DB, PrivatePilotCall, PrivatePilotGrant, Usage
from test_pilot_trial_preview import candidate  # noqa: F401
from test_private_pilot_package_calls import MATH, package_calls  # noqa: F401
from test_private_pilot_package_reservation import reservation  # noqa: F401
from test_private_pilot_package_selection import prepared  # noqa: F401


@pytest.fixture
def payable(reservation, monkeypatch):  # noqa: F811
    selected, request, route, usage_id = reservation

    def current(db, job):
        return ledger._running_scope(db, job, 1003)

    monkeypatch.setattr(dispatch, "package_scope", current)
    with DB() as db:
        scoped = current(db, MATH)
    assert scoped is not None
    selected = replace(selected, scope=scoped)
    return selected, request, route, usage_id


def claim(payable):
    selected, request, route, _ = payable
    return dispatch.claim_dispatch(selected, request, quote={
        "projected_micros": 1, "reserved_micros": route.reserve_micros,
    })


def test_single_exact_attempt_and_publication_keep_ordinary_usage(payable):
    selected, request, route, usage_id = payable
    ticket = claim(payable)
    assert ticket and claim(payable) is None
    assert dispatch.ready_to_send(ticket, request)
    with DB.begin() as db:
        assert dispatch.lock_dispatch_result(db, ticket, request)
        assert not dispatch.lock_dispatch_result(db, replace(ticket, route=replace(route, digest="1"*64)), request)
        assert db.get(PrivatePilotCall, MATH).charged_micros == route.reserve_micros
        assert db.get(Usage, usage_id).status == "reserved"
        assert not db.new and not db.deleted
    assert ticket.selection == selected


def test_bad_quote_never_charges(payable):
    selected, request, route, _ = payable
    for quote in (
        {}, {"projected_micros": True, "reserved_micros": route.reserve_micros},
        {"projected_micros": route.reserve_micros + 1, "reserved_micros": route.reserve_micros},
        {"projected_micros": 1, "reserved_micros": route.reserve_micros - 1},
    ):
        assert dispatch.claim_dispatch(selected, request, quote=quote) is None
    with DB() as db:
        assert db.get(PrivatePilotCall, MATH) is None


@pytest.mark.parametrize("reason", ["stop", "usage", "decision"])
def test_changed_terms_never_send_or_publish_and_charge_is_retained(payable, reason):
    selected, request, route, usage_id = payable
    ticket = claim(payable)
    assert ticket
    with DB.begin() as db:
        grant = db.get(PrivatePilotGrant, selected.scope.binding.family_id)
        if reason == "stop":
            grant.stopped_at = 1003
        elif reason == "decision":
            grant.decision_digest = "0"*64
        else:
            db.get(Usage, usage_id).status = "failed"
    assert not dispatch.ready_to_send(ticket, request)
    with DB.begin() as db:
        assert not dispatch.lock_dispatch_result(db, ticket, request)
        assert db.get(PrivatePilotCall, MATH).charged_micros == route.reserve_micros
