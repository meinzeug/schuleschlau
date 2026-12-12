"""Identify an exact prepared photo route; does not establish approval or send anything."""
from dataclasses import dataclass

from fastapi import HTTPException
from pydantic import ValidationError

from .ai_accounting import eur_amount
from .model_routing import (
    PRIVATE_NOTEBOOK_MAX_EUR_MICROS,
    enabled,
    policy_hash,
    select_route,
    selection,
    validate_ready,
)

_TIER = {
    "notebook_first_read": "luna",
    "notebook_countercheck": "sol",
}
_WIRE_FIELDS = (
    "revision", "provider", "model", "reasoning_effort", "image_capable", "structured_capable",
    "privacy_approved", "privacy_evidence", "production_block_reason", "emergency_stop",
    "openrouter_free_only", "openrouter_require_zdr", "max_output_tokens", "reserve_micros",
    "input_per_million_micros", "output_per_million_micros",
)


@dataclass(frozen=True)
class RouteBinding:
    purpose: str
    digest: str
    reserve_micros: int


def photo_route(purpose, prepared, current):
    """Match the worker's exact selected route to fresh operator settings.

    This is only an identity check. A separate approval must name the returned
    digest; the runtime consent, wire flags, cost, and source checks still apply.
    """
    if not isinstance(purpose, str) or purpose not in _TIER:
        return None
    return _fixed_route(purpose, "extract", _TIER[purpose], prepared, current, image=True)


def package_route(prepared, current):
    """Match the first, single-source Math package to one reviewed text route."""
    return _fixed_route("notebook_package", "package", "luna", prepared, current, image=False)


def _fixed_route(purpose, function, tier, prepared, current, *, image):
    if (not isinstance(current.routing_policy, dict) or not enabled(current)
            or not isinstance(prepared.routing_policy, dict)):
        return None
    if not (current.privacy_approved and current.privacy_evidence
            and not current.emergency_stop and not current.production_block_reason
            and not current.openrouter_free_only):
        return None
    try:
        # Keep the purpose bound to one evaluated route. Never silently reroute
        # a first reading to the model doing the independent second reading.
        actual = selection(prepared)
        if not isinstance(actual, dict) or actual.get("tier") != tier:
            return None
        current_hash = policy_hash(current.routing_policy)
        if policy_hash(prepared.routing_policy) != current_hash:
            return None
        canonical = select_route(current, function, snapshot={
            "policy_hash": current_hash,
            "tier": tier,
            "reason": actual["reason"],
        })
        evidence = selection(canonical)
        validate_ready(canonical, image=image)
    except (HTTPException, ValidationError, KeyError, TypeError, ValueError):
        return None
    route = evidence["route"]
    if (actual != evidence or len(route["upstreams"]) != 1
            or not canonical.openrouter_require_zdr or canonical.model.endswith(":free")
            or (function == "package" and not canonical.structured_capable)
            or type(canonical.reserve_micros) is not int or canonical.reserve_micros <= 0
            or eur_amount(canonical.reserve_micros, evidence["budget"], reserve=True)
            > PRIVATE_NOTEBOOK_MAX_EUR_MICROS):
        return None
    wire = {key: getattr(canonical, key) for key in _WIRE_FIELDS}
    if any(wire[key] != getattr(prepared, key) for key in _WIRE_FIELDS):
        return None
    # Worker reason is not needed in a consent record. Credential material is
    # neither included in the hash input nor present in the returned proof.
    return RouteBinding(purpose, policy_hash({
        "version": 1, "purpose": purpose, "wire": wire,
        "policy_hash": evidence["policy_hash"], "region": evidence["region"],
        "routing_version": evidence["routing_version"], "prompt_version": evidence["prompt_version"],
        "upstreams": route["upstreams"],
    }), canonical.reserve_micros)
