"""Bind the normal usage reservation to one approved pilot Math request."""
from sqlalchemy import select

from .db import PrivatePilotGrant, ProviderConfig, Usage
from .model_routing import selection
from .private_pilot_decision import matches_package_decision
from .private_pilot_package_selection import PackageSelection
from .private_pilot_route import package_route


def approved_reservation(db, selected, prepared):
    """Return the exact current route for one existing reservation, read-only.

    This neither makes a second reservation nor consumes the pilot allowance.
    The transport must recheck the package scope, charge the pilot ledger, and
    verify these terms again before dispatch and under the publication lock.
    """
    if not isinstance(selected, PackageSelection):
        return None
    bound = selected.scope.binding
    with db.no_autoflush:
        grant = db.get(PrivatePilotGrant, bound.family_id, populate_existing=True)
        current = db.get(ProviderConfig, 1, populate_existing=True)
        route = package_route(prepared, current) if current is not None else None
        if not matches_package_decision(grant, selected.decision, route):
            return None
        rows = list(db.scalars(select(Usage).where(Usage.job_id == bound.job_id).limit(2)
                               .execution_options(populate_existing=True)))
        if len(rows) != 1:
            return None
        usage = rows[0]
        if (usage.status != "reserved" or usage.function != "package"
                or usage.family_id != bound.family_id or usage.child_id != bound.source.child_id
                or usage.provider != prepared.provider or usage.model != prepared.model
                or usage.config_revision != prepared.revision or usage.reserved_micros != route.reserve_micros
                or not isinstance(usage.route_snapshot, dict)):
            return None
        evidence = selection(prepared)
        if not evidence or any(usage.route_snapshot.get(key) != value for key, value in evidence.items()):
            return None
    return route
