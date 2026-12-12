"""Atomically reserve one scoped Math package after two completed readings."""

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, OperationalError

from .commerce import usage_terms
from .db import (
    Family,
    Installation,
    Job,
    Material,
    PrivatePilotCall,
    PrivatePilotGrant,
    ProviderConfig,
    SchoolDay,
    Usage,
    uid,
)
from .model_routing import enabled, job_config, policy_hash, select_route, selection
from .package_mixed_fraction_authority import source_probe_current
from .private_pilot_credential import operator_record
from .private_pilot_decision import decode_operator_record, matches_photo_decision
from .private_pilot_exact_photo import FIRST, SECOND, submitted_photo_evidence
from .private_pilot_package_plan import pending_package_plan
from .private_pilot_package_preflight import preview_pending_package
from .private_pilot_package_reservation import approved_reservation
from .private_pilot_package_selection import PackageSelection
from .private_pilot_package_source import package_scope, pending_package_source
from .private_pilot_route import photo_route


def _prepared(config, function, tier):
    return select_route(config, function, snapshot={
        "policy_hash": policy_hash(config.routing_policy), "tier": tier, "reason": "pilot_preflight",
    })


def _verified_read_pair(db, day, config, proof, grant):
    source, family = proof.scope.source, proof.scope.family_id
    original = db.get(Job, source.first_job_id, populate_existing=True)
    if original is None or not isinstance(original.payload, dict):
        return False
    evidence = submitted_photo_evidence(
        day.id, day.revision - 1, source.preparation_id, source.material_id,
        original.payload.get("material_revision"), source.image_digest,
    )
    if evidence is None or evidence != proof.decision.evidence_digest:
        return False
    for purpose, tier, job_id in ((FIRST, "luna", source.first_job_id),
                                  (SECOND, "sol", source.countercheck_job_id)):
        prepared = _prepared(config, "extract", tier)
        route = photo_route(purpose, prepared, config)
        if not matches_photo_decision(grant, proof.decision, route):
            return False
        usage = db.scalar(select(Usage).where(Usage.job_id == job_id).execution_options(populate_existing=True))
        call = db.get(PrivatePilotCall, job_id, populate_existing=True)
        if (usage is None or call is None
                or (call.family_id, call.purpose, call.charged_micros) != (family, purpose, route.reserve_micros)
                or (usage.family_id, usage.child_id, usage.function, usage.status, usage.settlement_version)
                != (family, source.child_id, "extract", "completed", 1)
                or usage.bucket_ids != [] or usage.reserved_micros != route.reserve_micros
                or usage.reservation_key != policy_hash([family, source.child_id, job_id, "extract"])
                or usage.route_snapshot != selection(prepared)):
            return False
    return True


class PackageAdmissionBusy(Exception):
    """Another writer holds a required lock; retry without closing the photo."""


def stage_package(db, day_id, family_id, *, load_record=operator_record, retry_on_contention=False):
    """Stage Job, plan, and Usage together. Do not send or unlock family access."""
    if db.new or db.dirty or db.deleted:
        return None
    try:
        with db.begin_nested() as trial:
            family = db.get(Family, family_id)
            source = pending_package_source(db, day_id)
            config = db.get(ProviderConfig, 1)
            if (family is None or source is None or config is None or not enabled(config)
                    or usage_terms(db, family) != (f"{family_id}:inactive", 0, 0)):
                trial.rollback()
                return None
            prepared = _prepared(config, "package", "luna")
            proof = preview_pending_package(db, family_id, source, prepared, load_record=load_record)
            if proof is None:
                trial.rollback()
                return None
            for model, ident in ((SchoolDay, day_id), (Material, source.material_id), (Installation, 1)):
                if db.scalar(select(model.id).where(model.id == ident).with_for_update(nowait=True)) is None:
                    trial.rollback()
                    return None
            day = db.get(SchoolDay, day_id, populate_existing=True)
            grant = db.get(PrivatePilotGrant, family_id, populate_existing=True)
            seed = pending_package_plan(db, source)
            if (seed is None or day.preparation.get("learning_entry_enabled") is not True
                    or seed.plan["parts"][0].get("learning_entry_enabled") is not True
                    or not _verified_read_pair(db, day, config, proof, grant)
                    or db.scalar(select(Job.id).where(Job.child_id == source.child_id,
                        Job.status.in_(("queued", "running"))).limit(1)) is not None):
                trial.rollback()
                return None
            job = Job(id=uid(), kind="package", child_id=source.child_id,
                      idempotency=f"prepare:{source.preparation_id}:package:{source.material_id}:pilot",
                      payload={**seed.payload(), "school_day_id": day.id, "preparation_id": source.preparation_id,
                               "material_revision": source.revision, "learning_entry_enabled": True})
            day.preparation = {**day.preparation, **seed.state_patch(), "job_id": job.id,
                               "phase": "package", "error": None, "error_code": None}
            db.add(job)
            db.add(Usage(family_id=family_id, child_id=job.child_id, job_id=job.id, provider=prepared.provider,
                         model=prepared.model, config_revision=prepared.revision, function="package",
                         reserved_micros=proof.route.reserve_micros, bucket_ids=[], route_snapshot=selection(prepared),
                         reservation_key=policy_hash([family_id, job.child_id, job.id, "package"])))
            db.flush()
            try:
                probe = source_probe_current(db, job, seed.plan, queued=True)
            except ValueError:
                probe = None
            if probe is None:
                trial.rollback()
                return None
            scoped = package_scope(db, job.id)
            decision = decode_operator_record(load_record(), grant)
            if (scoped is None or scoped.terms != proof.scope.terms or scoped.binding.source != source
                    or decision != proof.decision
                    or approved_reservation(db, PackageSelection(scoped, decision), prepared) != proof.route):
                trial.rollback()
                return None
            return job.id
    except IntegrityError:
        return None
    except HTTPException as error:
        if error.status_code != 409:
            raise
        if retry_on_contention:
            raise PackageAdmissionBusy from error
        return None
    except OperationalError as error:
        if getattr(error.orig, "sqlstate", None) != "55P03":
            raise
        if retry_on_contention:
            raise PackageAdmissionBusy from error
        return None


def checked_staged_package(db, family, job, *, load_record=operator_record):
    """Recognize the reserved single Math job, not an ordinary entitlement."""
    if (job is None or job.kind != "package" or job.status not in ("queued", "running")
            or usage_terms(db, family) != (f"{family.id}:inactive", 0, 0)):
        return None
    with db.no_autoflush:
        scoped = package_scope(db, job.id)
        if scoped is None or scoped.binding.family_id != family.id:
            return None
        grant = db.get(PrivatePilotGrant, family.id, populate_existing=True)
        decision = decode_operator_record(load_record(), grant)
        if decision is None:
            return None
        usage = db.scalar(select(Usage).where(Usage.job_id == job.id).execution_options(populate_existing=True))
        if (usage is None or usage.bucket_ids != [] or usage.settlement_version != 0
                or usage.reservation_key != policy_hash([family.id, job.child_id, job.id, "package"])):
            return None
        try:
            prepared = job_config(db, job, "package")
        except HTTPException:
            return None
        selected = PackageSelection(scoped, decision)
        if usage.route_snapshot != selection(prepared) or approved_reservation(db, selected, prepared) is None:
            return None
        return selected
