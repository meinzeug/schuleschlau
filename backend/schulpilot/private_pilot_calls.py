"""Internal one-shot photo-call accounting; not a provider or entitlement switch."""
import hashlib
from dataclasses import dataclass

from sqlalchemy import func, select, update

from .db import DB, PrivatePilotCall, PrivatePilotGrant, now
from .private_pilot_photo_scope import PhotoBinding, _identifier, photo_binding
from .private_pilot_policy import current_scope


@dataclass(frozen=True)
class _Attempt:
    family_id: str
    child_id: str
    job_id: str
    purpose: str
    charged_micros: int
    claimed_at: int
    source: PhotoBinding


def _lock_grant(db, family_id):
    grant = PrivatePilotGrant
    return db.execute(update(grant).where(grant.family_id == family_id)
                      .values(call_limit=grant.call_limit)).rowcount == 1


def claim_photo_attempt(family_id, job_id, quote_micros, *, image_bytes, expected_binding=None):
    """Durably charge once. No refund or replay even if the caller loses its result.

    For future dispatch integration, the worker still has to verify that the
    route is permitted and the quote covers the call, then check scope before
    network use and again on receipt. This function never starts a call.
    """
    if (not _identifier(family_id) or not _identifier(job_id)
            or type(image_bytes) is not bytes or not image_bytes
            or type(quote_micros) is not int or not 0 < quote_micros <= 2_147_483_647):
        return None

    digest = hashlib.sha256(image_bytes).hexdigest()
    with DB.begin() as db:
        # Force a real transaction lock on both supported databases. An update
        # of the same grant to stop it must wait for this accounting decision.
        if not _lock_grant(db, family_id):
            return None
        bound = photo_binding(db, job_id)
        if (not bound or bound.family_id != family_id or bound.image_digest != digest
                or (expected_binding is not None and bound != expected_binding)):
            return None
        stamp = int(now())
        scope = current_scope(db, *bound.purpose_key(), current=stamp)
        if scope is None or db.get(PrivatePilotCall, job_id) is not None:
            return None
        count, charged = db.execute(select(
            func.count(PrivatePilotCall.job_id), func.coalesce(func.sum(PrivatePilotCall.charged_micros), 0)
        ).where(PrivatePilotCall.family_id == family_id)).one()
        if count >= scope.call_limit or charged + quote_micros > scope.budget_micros:
            return None
        db.add(PrivatePilotCall(job_id=job_id, family_id=family_id, purpose=bound.purpose,
                                charged_micros=quote_micros, claimed_at=stamp))
    return _Attempt(family_id, bound.child_id, job_id, bound.purpose, quote_micros, stamp, bound)


def _matches_active_attempt(db, attempt):
    row = db.get(PrivatePilotCall, attempt.job_id, populate_existing=True)
    if row is None or (row.family_id, row.purpose, row.charged_micros, row.claimed_at) != (
        attempt.family_id, attempt.purpose, attempt.charged_micros, attempt.claimed_at,
    ):
        return False
    bound = photo_binding(db, attempt.job_id)
    return (
        bound is not None and bound == attempt.source
        and bound.purpose_key() == (attempt.family_id, attempt.child_id, attempt.purpose)
        and current_scope(db, *bound.purpose_key(), current=int(now())) is not None
    )


def photo_attempt_ready(attempt, *, image_bytes):
    """Recheck the committed attempt just before starting the provider request.

    Use only the handle returned by a successful claim in the current flow.
    This read does not mint a claim or make a second send safe.
    """
    if (not isinstance(attempt, _Attempt) or type(image_bytes) is not bytes or not image_bytes
            or hashlib.sha256(image_bytes).hexdigest() != attempt.source.image_digest):
        return False
    with DB() as db:
        return _matches_active_attempt(db, attempt)


def lock_photo_result(db, attempt):
    """Permit storing a response only under the grant lock, in its write transaction.

    Call before other row locks and before any result mutations. Keep the
    transaction open through publication, without network I/O. If this check
    denies publication, retain the original charge for the attempted call.
    """
    if not isinstance(attempt, _Attempt) or not _lock_grant(db, attempt.family_id):
        return False
    return _matches_active_attempt(db, attempt)
