"""Narrow lock order and evidence check before creating a pilot package."""
from dataclasses import dataclass

from fastapi import HTTPException
from sqlalchemy import select, update

from .db import Child, PrivatePilotGrant, ProviderConfig, SchoolDay, now
from .private_pilot_calls import _lock_grant
from .private_pilot_credential import operator_record
from .private_pilot_decision import MathPackageDecision, decode_operator_record, matches_package_decision
from .private_pilot_package_calls import package_quote_available
from .private_pilot_package_source import PackageSource, _read_pair_scope, pending_package_source
from .private_pilot_photo_scope import _identifier
from .private_pilot_policy import Scope
from .private_pilot_route import RouteBinding, package_route


@dataclass(frozen=True)
class LockedPackageSource:
    family_id: str
    source: PackageSource
    terms: Scope


def lock_pending_package(db, family_id, expected):
    """Recheck an exact source under grant -> child, before other row locks.

    This is not a reservation or provider permission. The caller must keep
    the transaction open, and validate the sender, plan, route, and costs.
    """
    if (not db.in_transaction() or not _identifier(family_id) or not isinstance(expected, PackageSource)
            or not _identifier(expected.child_id) or not _identifier(expected.day_id)):
        return None
    if not _lock_grant(db, family_id):
        return None
    if not db.execute(update(Child).where(Child.id == expected.child_id, Child.family_id == family_id)
                      .values(grade=Child.grade)).rowcount:
        return None
    source = pending_package_source(db, expected.day_id)
    if source != expected:
        return None
    terms = _read_pair_scope(db, family_id, source, current=int(now()))
    return LockedPackageSource(family_id, source, terms) if terms is not None else None


def _locked_submitter_is_current(db, scope):
    """Use the original child session, with the Child lock already held."""
    from .school_preparation import _submission_identity
    from .schulbuddy import lock_sender_after_child

    source = scope.source
    day = db.get(SchoolDay, source.day_id, populate_existing=True)
    state = day.preparation if day and day.child_id == source.child_id else None
    if (not isinstance(state, dict) or state.get("run_id") != source.preparation_id
            or state.get("job_id") != source.countercheck_job_id or state.get("family_id") != scope.family_id
            or not _identifier(state.get("user_id")) or not _identifier(state.get("session_id"))):
        return False
    try:
        lock_sender_after_child(db, state["user_id"], state["session_id"])
        child, family = _submission_identity(db, day, state)
    except HTTPException as error:
        # A concurrent admin operation may already have rolled back; let the
        # caller handle that abort rather than proceeding with lost locks.
        if error.status_code == 409:
            raise
        return False
    return bool(family and child.id == source.child_id and child.user_id == state["user_id"]
                and family.id == scope.family_id)


@dataclass(frozen=True)
class PackagePreflight:
    scope: LockedPackageSource
    decision: MathPackageDecision
    route: RouteBinding


def preview_pending_package(db, family_id, expected, prepared, *, load_record=operator_record):
    """Recheck designated operator and provider route before staging a job.

    This is not permission to reserve or send: it makes no Job, Usage, or
    ledger write. Keep grant, child, and provider locks until caller commit.
    """
    if not isinstance(prepared, ProviderConfig):
        return None
    locked = lock_pending_package(db, family_id, expected)
    if locked is None or not _locked_submitter_is_current(db, locked):
        return None
    grant = db.get(PrivatePilotGrant, family_id, populate_existing=True)
    decision = decode_operator_record(load_record(), grant)
    if type(decision) is not MathPackageDecision:
        return None
    current = db.scalar(select(ProviderConfig).where(ProviderConfig.id == 1).with_for_update()
                        .execution_options(populate_existing=True))
    route = package_route(prepared, current) if current is not None else None
    # Provider settings can wait behind a change. Recheck the grant's time
    # window after taking that lock, not only before waiting for it.
    if (not matches_package_decision(grant, decision, route)
            or _read_pair_scope(db, family_id, locked.source, current=int(now())) != locked.terms
            or not package_quote_available(db, family_id, locked.terms, route.reserve_micros)):
        return None
    return PackagePreflight(locked, decision, route)
