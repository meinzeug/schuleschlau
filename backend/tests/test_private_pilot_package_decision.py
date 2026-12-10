"""Artificial scope decisions; no operator credentials or provider requests."""
import json
from dataclasses import asdict, replace

from schulpilot.private_pilot_decision import (
    MathPackageDecision,
    decode_operator_record,
    matches_package_decision,
    matches_photo_decision,
)
from schulpilot.private_pilot_route import RouteBinding
from test_private_pilot_decision import APPROVAL, FIRST, SECOND, grant

V2 = MathPackageDecision(**asdict(APPROVAL), package_route="0"*64)
PACKAGE = RouteBinding("notebook_package", "0"*64, 10_000)


def record(approval, version):
    return json.dumps({"version": version, **asdict(approval)}).encode()


def test_old_photo_record_keeps_exact_scope_and_no_package():
    v1_grant = grant()
    v1 = decode_operator_record(record(APPROVAL, 1), v1_grant)
    assert v1 == APPROVAL
    assert matches_photo_decision(v1_grant, v1, RouteBinding(FIRST, "e"*64, 10_000))
    assert not matches_package_decision(v1_grant, v1, PACKAGE)
    assert decode_operator_record(record(V2, 2), v1_grant) is None


def test_new_record_explicitly_authorizes_three_distinct_routes():
    v2_grant = grant(decision_digest=V2.digest())
    v2 = decode_operator_record(record(V2, 2), v2_grant)
    assert v2 == V2 and V2.digest() != APPROVAL.digest()
    for purpose, digest in ((FIRST, "e"*64), (SECOND, "f"*64)):
        route = RouteBinding(purpose, digest, 10_000)
        assert matches_photo_decision(v2_grant, v2, route)
        assert not matches_package_decision(v2_grant, v2, route)
    assert matches_package_decision(v2_grant, v2, PACKAGE)
    assert not matches_photo_decision(v2_grant, v2, PACKAGE)


def test_wrong_or_missing_version_and_duplicate_route_are_rejected():
    v2_grant = grant(decision_digest=V2.digest())
    exact = record(V2, 2)
    for invalid in (
        record(V2, True), record(V2, 1), record(APPROVAL, 2),
        exact.replace(b'{"version": 2, ', b'{'), b'{"version": 2, ' + exact[1:],
        b'{"package_route": "extra", ' + exact[1:],
    ):
        assert decode_operator_record(invalid, v2_grant) is None


def test_changed_terms_evidence_or_route_cannot_reuse_decision():
    v2_grant = grant(decision_digest=V2.digest())
    for key, value in (
        ("package_route", "1"*64), ("evidence_digest", "1"*64),
        ("child_id", "1"*32), ("owner_user_id", "1"*32), ("ends", V2.ends-1),
        ("first_read_route", "1"*64), ("countercheck_route", "1"*64),
    ):
        assert decode_operator_record(record(replace(V2, **{key: value}), 2), v2_grant) is None
    assert not matches_package_decision(grant(decision_digest=V2.digest(), stopped_at=124), V2, PACKAGE)


def test_distinct_routes_and_three_calls_minimum_are_enforced():
    for approval in (
        replace(V2, package_route=V2.first_read_route), replace(V2, package_route=V2.countercheck_route),
        replace(V2, package_route="not a digest"), replace(V2, call_limit=2),
    ):
        assert approval.digest() is None


def test_route_price_and_purpose_bound_before_matching():
    v2_grant = grant(decision_digest=V2.digest())
    for route in (
        replace(PACKAGE, digest="1"*64), replace(PACKAGE, purpose="notebook_coach"),
        replace(PACKAGE, reserve_micros=V2.budget_micros+1), replace(PACKAGE, reserve_micros=True),
        replace(PACKAGE, reserve_micros=0),
    ):
        assert not matches_package_decision(v2_grant, V2, route)
