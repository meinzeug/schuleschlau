"""Read-only admission for a bounded Math package; no reservations or network."""
from dataclasses import dataclass

from .db import Child, Job, PrivatePilotGrant
from .private_pilot_decision import MathPackageDecision, decode_operator_record
from .private_pilot_package_source import ScopedPackage, package_scope
from .private_pilot_photo_scope import _identifier


class PrivatePackageNotPermitted(Exception):
    """The package must not fall through to an unscoped provider call."""


@dataclass(frozen=True)
class PackageSelection:
    scope: ScopedPackage
    decision: MathPackageDecision


def select_package(db, job_id, *, load_record):
    """Load the operator record only for a current bounded Math package job.

    None means an ordinary package without a pilot grant. Selection alone
    grants neither a send nor permission to publish any result.
    """
    with db.no_autoflush:
        job = db.get(Job, job_id, populate_existing=True) if _identifier(job_id) else None
        if not job or job.kind != "package" or job.status != "running":
            raise PrivatePackageNotPermitted()
        child = db.get(Child, job.child_id, populate_existing=True)
        if child is None:
            raise PrivatePackageNotPermitted()
        grant = db.get(PrivatePilotGrant, child.family_id, populate_existing=True)
        if grant is None:
            return None
        scoped = package_scope(db, job.id)
        if (scoped is None or scoped.binding.family_id != child.family_id
                or scoped.binding.source.child_id != child.id or scoped.binding.job_id != job.id):
            raise PrivatePackageNotPermitted()
        decision = decode_operator_record(load_record(), grant)
        if type(decision) is not MathPackageDecision:
            raise PrivatePackageNotPermitted()
        return PackageSelection(scoped, decision)
