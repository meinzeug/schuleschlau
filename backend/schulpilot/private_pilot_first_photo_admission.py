"""Stage one exact private-pilot reading without admitting an ordinary paid route."""

from sqlalchemy.exc import IntegrityError

from .db import Job, ProviderConfig, SchoolDay, Usage, uid
from .model_routing import policy_hash, select_route, selection
from .private_pilot_credential import operator_record
from .private_pilot_exact_photo import FIRST, exact_photo_proof
from .private_pilot_photo_preflight import draft_first_photo_admission
from .private_pilot_photo_reservation import approved_photo_reservation


def stage_first_photo_admission(db, day_id, family_id, *, load_record=operator_record):
    """Stage the bound Job, day and Usage together; the caller owns the commit.

    No entitlement changes, commercial bucket bypass, or request transport are
    exposed. The independent private ledger remains mandatory before dispatch.
    A stale record or revalidation failure discards every staged change.
    """
    if db.new or db.dirty or db.deleted:
        return None
    try:
        with db.begin_nested() as trial:
            draft = draft_first_photo_admission(db, day_id, family_id, load_record=load_record)
            if draft is None:
                trial.rollback()
                return None
            day = db.get(SchoolDay, day_id)
            cfg = db.get(ProviderConfig, 1)
            prepared = select_route(cfg, "extract", snapshot={
                "policy_hash": policy_hash(cfg.routing_policy), "tier": "luna", "reason": "pilot_preflight",
            })
            job = Job(id=uid(), kind="extract", child_id=draft.proof.decision.child_id,
                      payload=draft.payload(), idempotency=draft.idempotency)
            day.preparation = {
                **day.preparation, "status": "processing", "job_id": job.id, "error": None, "error_code": None,
            }
            db.add(job)
            db.flush()
            exact = exact_photo_proof(db, job.id, prepared, purpose=FIRST, boundary="reservation",
                                      load_record=load_record)
            if exact is None or exact.decision != draft.proof.decision or exact.route != draft.proof.first:
                trial.rollback()
                return None
            db.add(Usage(
                family_id=family_id, child_id=job.child_id, job_id=job.id, provider=prepared.provider,
                model=prepared.model, config_revision=prepared.revision, function="extract",
                reserved_micros=exact.route.reserve_micros, bucket_ids=[], route_snapshot=selection(prepared),
                reservation_key=policy_hash([family_id, job.child_id, job.id, "extract"]),
            ))
            db.flush()
            if approved_photo_reservation(db, job.id, prepared, purpose=FIRST, boundary="reservation",
                                          load_record=load_record) != exact:
                trial.rollback()
                return None
            return job.id
    except IntegrityError:
        # A conflicting unique job or reservation never receives a second row.
        return None
