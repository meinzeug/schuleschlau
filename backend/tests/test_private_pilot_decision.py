"""No database setup, keys or provider requests are needed for these decision fixtures."""
from dataclasses import replace
from types import SimpleNamespace

import pytest
from schulpilot.private_pilot_decision import PhotoDecision, matches_photo_decision
from schulpilot.private_pilot_route import RouteBinding

FIRST, SECOND = "notebook_first_read", "notebook_countercheck"
APPROVAL = PhotoDecision("a"*32, "b"*32, "c"*32, 123, 123+604800, 4, 25_000,
                         "d"*64, "e"*64, "f"*64)


def grant(**changes):
    return SimpleNamespace(**({
        key: getattr(APPROVAL, key) for key in (
            "family_id", "child_id", "owner_user_id", "starts", "ends", "call_limit", "budget_micros")
    } | {"decision_digest": APPROVAL.digest(), "stopped_at": None} | changes))


@pytest.mark.parametrize("purpose,digest", [(FIRST, "e"*64), (SECOND, "f"*64)])
def test_exact_route_for_each_phase_matches(purpose, digest):
    assert matches_photo_decision(grant(), APPROVAL, RouteBinding(purpose, digest, 10_000))


@pytest.mark.parametrize("key,other", [
    ("family_id", "0"*32), ("child_id", "0"*32), ("owner_user_id", "0"*32),
    ("starts", 124), ("ends", 125), ("call_limit", 8), ("budget_micros", 50_000),
    ("decision_digest", "0"*64), ("stopped_at", 124),
])
def test_changed_grant_is_not_authorized_by_old_decision(key, other):
    assert not matches_photo_decision(grant(**{key: other}), APPROVAL, RouteBinding(FIRST, "e"*64, 10_000))


@pytest.mark.parametrize("approval", [
    replace(APPROVAL, ends=APPROVAL.ends+1), replace(APPROVAL, budget_micros=True),
    replace(APPROVAL, evidence_digest="missing"), replace(APPROVAL, evidence_digest="c"*64),
    replace(APPROVAL, first_read_route=APPROVAL.countercheck_route),
])
def test_invalid_or_different_record_does_not_match(approval):
    assert not matches_photo_decision(grant(), approval, RouteBinding(FIRST, "e"*64, 10_000))


@pytest.mark.parametrize("route", [
    RouteBinding(SECOND, "e"*64, 10_000), RouteBinding(FIRST, "0"*64, 10_000),
    RouteBinding("notebook_package", "e"*64, 10_000), RouteBinding(FIRST, "e"*64, 25_001),
    RouteBinding(FIRST, "e"*64, True), RouteBinding(FIRST, "e"*64, 0), None,
    RouteBinding([], "e"*64, 1000),
])
def test_unsupported_scope_model_or_reservation_never_matches(route):
    assert not matches_photo_decision(grant(), APPROVAL, route)
