"""Stage one exact private-pilot reading without admitting an ordinary paid route."""

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from .commerce import usage_terms
from .db import Family, Job, ProviderConfig, SchoolDay, Usage, uid
from .model_routing import job_config, policy_hash, select_route, selection
from .private_pilot_credential import operator_record
from .private_pilot_exact_photo import FIRST, exact_photo_proof
from .private_pilot_photo_preflight import draft_first_photo_admission
from .private_pilot_photo_reservation import approved_photo_reservation
from .providers import ProviderError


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


def checked_staged_photo(db, job, family_id, *, purpose, load_record=operator_record):
    """Recognize only the current private reservation, not ordinary provider access."""
    if job is None or job.kind != "extract" or job.status != "running":
        return None
    with db.no_autoflush:
        family = db.get(Family, family_id, populate_existing=True)
        if family is None or usage_terms(db, family) != (f"{family.id}:inactive", 0, 0):
            return None
        usage = db.scalar(select(Usage).where(Usage.job_id == job.id)
                          .execution_options(populate_existing=True))
        if usage is None or usage.family_id != family.id or usage.bucket_ids != []:
            return None
        try:
            prepared = job_config(db, job, "extract")
        except (HTTPException, ProviderError):
            return None
        return approved_photo_reservation(db, job.id, prepared, purpose=purpose, boundary="dispatch",
                                          load_record=load_record)


def checked_staged_first_photo(db, job, family_id, *, load_record=operator_record):
    return checked_staged_photo(db, job, family_id, purpose=FIRST, load_record=load_record)


def enforce_photo_job_access(db, family, job, *, purpose=FIRST):
    """Preserve the ordinary tariff; accept only the exact reserved photo reading."""
    try:
        usage_terms(db, family, enforce=True)
    except HTTPException as error:
        if error.status_code != 403 or checked_staged_photo(db, job, family.id, purpose=purpose) is None:
            raise
