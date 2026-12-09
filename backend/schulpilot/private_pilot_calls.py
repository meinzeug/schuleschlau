"""Internal one-shot photo-call accounting; not a provider or entitlement switch."""
from sqlalchemy import func, select, update

from .db import DB, PrivatePilotCall, PrivatePilotGrant, now
from .private_pilot_photo_scope import _identifier, photo_purpose
from .private_pilot_policy import current_scope


def claim_photo_attempt(family_id, job_id, quote_micros):
    """Durably charge once. No refund or replay even if the caller loses its result.

    For future dispatch integration, the worker still has to verify that the
    route is permitted and the quote covers the call, then check scope before
    network use and again on receipt. This function never starts a call.
    """
    if (not _identifier(family_id) or not _identifier(job_id)
            or type(quote_micros) is not int or not 0 < quote_micros <= 2_147_483_647):
        return False

    grant = PrivatePilotGrant
    with DB.begin() as db:
        # Force a real transaction lock on both supported databases. An update
        # of the same grant to stop it must wait for this accounting decision.
        if not db.execute(update(grant).where(grant.family_id == family_id)
                          .values(call_limit=grant.call_limit)).rowcount:
            return False
        bound = photo_purpose(db, job_id)
        if not bound or bound[0] != family_id:
            return False
        stamp = int(now())
        scope = current_scope(db, *bound, current=stamp)
        if scope is None or db.get(PrivatePilotCall, job_id) is not None:
            return False
        count, charged = db.execute(select(
            func.count(PrivatePilotCall.job_id), func.coalesce(func.sum(PrivatePilotCall.charged_micros), 0)
        ).where(PrivatePilotCall.family_id == family_id)).one()
        if count >= scope.call_limit or charged + quote_micros > scope.budget_micros:
            return False
        db.add(PrivatePilotCall(job_id=job_id, family_id=family_id, purpose=bound[2],
                                charged_micros=quote_micros, claimed_at=stamp))
    return True
