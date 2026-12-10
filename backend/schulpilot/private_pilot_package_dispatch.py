"""One private-pilot package attempt; the caller owns the actual wire contract."""
from dataclasses import dataclass

from .db import DB
from .private_pilot_package_calls import (
    PackageAttempt,
    claim_package_attempt,
    lock_package_result,
    package_attempt_ready,
)
from .private_pilot_package_reservation import approved_reservation
from .private_pilot_package_selection import PackageSelection
from .private_pilot_package_source import package_scope
from .private_pilot_route import RouteBinding


@dataclass(frozen=True)
class PackageDispatch:
    selection: PackageSelection
    route: RouteBinding
    attempt: PackageAttempt


def _current_route(db, selected, prepared):
    if not isinstance(selected, PackageSelection):
        return None
    if package_scope(db, selected.scope.binding.job_id) != selected.scope:
        return None
    return approved_reservation(db, selected, prepared)


def claim_dispatch(selected, prepared, *, quote):
    """Charge the full approved reservation once. Does not send anything."""
    if (not isinstance(quote, dict) or type(quote.get("projected_micros")) is not int
            or type(quote.get("reserved_micros")) is not int):
        return None
    with DB() as db:
        route = _current_route(db, selected, prepared)
    if (route is None or quote["reserved_micros"] != route.reserve_micros
            or not 0 < quote["projected_micros"] <= route.reserve_micros):
        return None
    binding = selected.scope.binding
    attempt = claim_package_attempt(binding.family_id, binding.job_id, route.reserve_micros,
                                    expected_binding=binding)
    if attempt is None or attempt.scope != selected.scope:
        return None
    return PackageDispatch(selected, route, attempt)


def ready_to_send(dispatch, prepared):
    """Recheck the attempt and route just before the approved transport sends."""
    if not isinstance(dispatch, PackageDispatch):
        return False
    with DB() as db:
        route = _current_route(db, dispatch.selection, prepared)
    return (dispatch.attempt.scope == dispatch.selection.scope and route == dispatch.route
            and package_attempt_ready(dispatch.attempt))


def lock_dispatch_result(db, dispatch, prepared):
    """Take the grant lock before source/usage locks, then recheck before saving."""
    return (
        isinstance(dispatch, PackageDispatch) and dispatch.attempt.scope == dispatch.selection.scope
        and lock_package_result(db, dispatch.attempt)
        and _current_route(db, dispatch.selection, prepared) == dispatch.route
    )
