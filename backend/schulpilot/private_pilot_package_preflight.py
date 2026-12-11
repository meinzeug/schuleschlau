"""Narrow lock order and evidence check before creating a pilot package."""
from dataclasses import dataclass

from sqlalchemy import update

from .db import Child, now
from .private_pilot_calls import _lock_grant
from .private_pilot_package_source import PackageSource, _read_pair_scope, pending_package_source
from .private_pilot_photo_scope import _identifier
from .private_pilot_policy import Scope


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
