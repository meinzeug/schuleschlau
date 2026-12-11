"""One capped package attempt per private pilot grant; no network access."""
from dataclasses import dataclass

from sqlalchemy import func, select

from .db import DB, Job, PrivatePilotCall, now
from .private_pilot_calls import _lock_grant
from .private_pilot_package_source import PackageBinding, ScopedPackage, package_scope
from .private_pilot_photo_scope import _identifier

PURPOSE = "notebook_package"


@dataclass(frozen=True)
class PackageAttempt:
    scope: ScopedPackage
    charged_micros: int
    claimed_at: int


def _running_scope(db, job_id, stamp):
    job = db.get(Job, job_id, populate_existing=True)
    if not job or job.kind != "package" or job.status != "running":
        return None
    return package_scope(db, job_id, current=stamp)


def package_quote_available(db, family_id, terms, quote_micros):
    """Check shared ledger headroom while the caller holds the grant lock."""
    if type(quote_micros) is not int or not 0 < quote_micros <= 2_147_483_647:
        return False
    call = PrivatePilotCall
    count, charged, packages = db.execute(select(
        func.count(call.job_id), func.coalesce(func.sum(call.charged_micros), 0),
        func.count(call.job_id).filter(call.purpose == PURPOSE),
    ).where(call.family_id == family_id)).one()
    return not packages and count < terms.call_limit and charged + quote_micros <= terms.budget_micros


def claim_package_attempt(family_id, job_id, quote_micros, *, expected_binding):
    """Charge before dispatch; only a separate transport may verify and send."""
    if (not _identifier(family_id) or not _identifier(job_id) or not isinstance(expected_binding, PackageBinding)
            or (expected_binding.family_id, expected_binding.job_id) != (family_id, job_id)
            or type(quote_micros) is not int or not 0 < quote_micros <= 2_147_483_647):
        return None
    with DB.begin() as db:
        if not _lock_grant(db, family_id):
            return None
        stamp = int(now())
        scoped = _running_scope(db, job_id, stamp)
        if scoped is None or scoped.binding != expected_binding or db.get(PrivatePilotCall, job_id) is not None:
            return None
        if not package_quote_available(db, family_id, scoped.terms, quote_micros):
            return None
        db.add(PrivatePilotCall(job_id=job_id, family_id=family_id, purpose=PURPOSE,
                    charged_micros=quote_micros, claimed_at=stamp))
    return PackageAttempt(scoped, quote_micros, stamp)


def _matches(db, attempt):
    binding = attempt.scope.binding
    row = db.get(PrivatePilotCall, binding.job_id, populate_existing=True)
    stamp = int(now())
    return bool(row and row.claimed_at <= stamp
        and (row.family_id, row.purpose, row.charged_micros, row.claimed_at) == (
            binding.family_id, PURPOSE, attempt.charged_micros, attempt.claimed_at,
        ) and _running_scope(db, binding.job_id, stamp) == attempt.scope)


def package_attempt_ready(attempt):
    """Read-only recheck. The handle still requires canonical send authorization."""
    if not isinstance(attempt, PackageAttempt):
        return False
    with DB() as db:
        return _matches(db, attempt)


def lock_package_result(db, attempt):
    """Take the same grant lock before publishing, never across network I/O."""
    return bool(db.in_transaction() and isinstance(attempt, PackageAttempt)
                and _lock_grant(db, attempt.scope.binding.family_id) and _matches(db, attempt))
