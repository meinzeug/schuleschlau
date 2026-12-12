"""Versioned private pilot decisions, matched read-only against an existing grant."""
import hmac
import json
import re
from dataclasses import dataclass, fields

from .model_routing import policy_hash
from .private_pilot_route import RouteBinding

_FIRST = "notebook_first_read"
_SECOND = "notebook_countercheck"
_PACKAGE = "notebook_package"
_ID = re.compile(r"[a-f0-9]{32}")
_DIGEST = re.compile(r"[a-f0-9]{64}")


def _matches(pattern, value):
    return isinstance(value, str) and pattern.fullmatch(value) is not None


@dataclass(frozen=True)
class PhotoDecision:
    # IDs identify only the approved technical scope; the evidence remains in
    # its approved storage. No names, forms, images, or account keys go here.
    family_id: str
    child_id: str
    owner_user_id: str
    starts: int
    ends: int
    call_limit: int
    budget_micros: int
    evidence_digest: str
    first_read_route: str
    countercheck_route: str

    def digest(self):
        if (not all(_matches(_ID, value) for value in (self.family_id, self.child_id, self.owner_user_id))
                or not all(_matches(_DIGEST, value) for value in (
                    self.evidence_digest, self.first_read_route, self.countercheck_route))
                or self.first_read_route == self.countercheck_route
                or not all(type(value) is int for value in (
                    self.starts, self.ends, self.call_limit, self.budget_micros))
                or not 0 < self.starts < self.ends <= self.starts + 604_800
                or not 0 < self.call_limit <= 2_147_483_647
                or not 0 < self.budget_micros <= 2_147_483_647):
            return None
        return policy_hash({
            "version": 1, "type": "single_child_two_read_notebook",
            "family": self.family_id, "child": self.child_id, "owner": self.owner_user_id,
            "starts": self.starts, "ends": self.ends, "call_limit": self.call_limit,
            "budget_micros": self.budget_micros, "evidence_digest": self.evidence_digest,
            "routes": {_FIRST: self.first_read_route, _SECOND: self.countercheck_route},
        })


@dataclass(frozen=True)
class MathPackageDecision(PhotoDecision):
    """Explicitly adds one Math package route to the two photo phases."""

    package_route: str

    def digest(self):
        photo_digest = super().digest()
        if (photo_digest is None or not _matches(_DIGEST, self.package_route)
                or self.package_route in (self.first_read_route, self.countercheck_route)
                or self.call_limit < 3):
            return None
        return policy_hash({
            "version": 2, "type": "single_child_two_read_math_package",
            "photo_decision_digest": photo_digest, "routes": {_PACKAGE: self.package_route},
        })


def _matching_grant(grant, approval):
    if type(approval) not in (PhotoDecision, MathPackageDecision):
        return False
    expected = approval.digest()
    return (
        expected is not None and grant is not None and _matches(_DIGEST, grant.decision_digest)
        and hmac.compare_digest(expected, grant.decision_digest)
        and all(getattr(approval, key) == getattr(grant, key) for key in (
            "family_id", "child_id", "owner_user_id", "starts", "ends", "call_limit", "budget_micros"))
        and grant.stopped_at is None
    )


def _unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate approval field")
        result[key] = value
    return result


def _parse_operator_record(raw):
    """Parse only the versioned format; this does not establish authority."""
    if type(raw) is not bytes or not 0 < len(raw) <= 1024:
        return None
    try:
        values = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_pairs)
        if not isinstance(values, dict):
            return None
        version = values.pop("version", None)
        if type(version) is not int or version not in (1, 2):
            return None
        record_type = PhotoDecision if version == 1 else MathPackageDecision
        if values.keys() != {f.name for f in fields(record_type)}:
            return None
        approval = record_type(**values)
    except (ValueError, RecursionError):
        return None
    return approval if approval.digest() is not None else None


def decode_operator_record(raw, grant):
    """Match one bounded record from protected operator storage, never request JSON.

    This grants no access and never overrides session, source or cost checks.
    """
    approval = _parse_operator_record(raw)
    return approval if _matching_grant(grant, approval) else None


def matches_photo_decision(grant, approval, route):
    """Match current grant and phase route; this does not reserve or allow a send."""
    if (not isinstance(route, RouteBinding) or not isinstance(route.purpose, str)
            or not _matching_grant(grant, approval)):
        return False
    route_digest = {_FIRST: approval.first_read_route, _SECOND: approval.countercheck_route}.get(route.purpose)
    return _matches_route(grant, route, route_digest)


def matches_package_decision(grant, approval, route):
    """Only the exact version-two decision can bind a package route."""
    return (
        type(approval) is MathPackageDecision and isinstance(route, RouteBinding)
        and route.purpose == _PACKAGE and _matching_grant(grant, approval)
        and _matches_route(grant, route, approval.package_route)
    )


def _matches_route(grant, route, route_digest):
    return (route_digest is not None and _matches(_DIGEST, route.digest)
            and hmac.compare_digest(route_digest, route.digest)
            and type(route.reserve_micros) is int and 0 < route.reserve_micros <= grant.budget_micros)
