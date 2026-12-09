"""Private photo pilot decision records, matched read-only against an existing grant."""
import hmac
import json
import re
from dataclasses import dataclass, fields

from .model_routing import policy_hash
from .private_pilot_route import RouteBinding

_FIRST = "notebook_first_read"
_SECOND = "notebook_countercheck"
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


def _matching_grant(grant, approval):
    if not isinstance(approval, PhotoDecision):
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


def decode_operator_record(raw, grant):
    """Match one bounded record from protected operator storage, never request JSON.

    This reads no file, grants no access and never overrides session, source,
    route or accounting checks. The caller must enforce storage provenance.
    """
    if type(raw) is not bytes or not 0 < len(raw) <= 1024:
        return None
    try:
        values = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_pairs)
        if not isinstance(values, dict):
            return None
        version = values.pop("version", None)
        if type(version) is not int or version != 1 or values.keys() != {f.name for f in fields(PhotoDecision)}:
            return None
        approval = PhotoDecision(**values)
    except (ValueError, RecursionError):
        return None
    return approval if _matching_grant(grant, approval) else None


def matches_photo_decision(grant, approval, route):
    """Match current grant and phase route; this does not reserve or allow a send."""
    if (not isinstance(route, RouteBinding) or not isinstance(route.purpose, str)
            or not _matching_grant(grant, approval)):
        return False
    route_digest = {_FIRST: approval.first_read_route, _SECOND: approval.countercheck_route}.get(route.purpose)
    return (route_digest is not None and _matches(_DIGEST, route.digest)
            and hmac.compare_digest(route_digest, route.digest)
            and type(route.reserve_micros) is int and 0 < route.reserve_micros <= grant.budget_micros)
