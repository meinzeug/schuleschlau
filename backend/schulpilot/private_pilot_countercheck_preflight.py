"""Preview an independent second reading of the exact approved first photo."""

from dataclasses import dataclass

from fastapi import HTTPException
from sqlalchemy import select

from .commerce import usage_terms
from .db import (
    Child,
    Family,
    Job,
    Material,
    PrivatePilotCall,
    PrivatePilotGrant,
    ProviderConfig,
    SchoolDay,
    Usage,
)
from .material_review import KEY, VERSION, _first, policy
from .model_routing import policy_hash, select_route, selection
from .private_pilot_credential import operator_record
from .private_pilot_decision import decode_operator_record, matches_photo_decision
from .private_pilot_exact_photo import FIRST, SECOND, submitted_photo_evidence
from .private_pilot_photo_scope import _identifier
from .private_pilot_policy import current_scope
from .private_pilot_route import photo_route
from .providers import ProviderError
from .school_preparation import _submission_identity


@dataclass(frozen=True)
class CountercheckDraft:
    payload: dict
    idempotency: str
    reserve_micros: int


def draft_countercheck(db, day_id, family_id, *, load_record=operator_record):
    """No mutation. A future caller must replay under admission locks."""
    if not _identifier(day_id) or not _identifier(family_id):
        return None
    with db.no_autoflush:
        day = db.get(SchoolDay, day_id, populate_existing=True)
        if day is None or day.stage != "review" or not isinstance(day.preparation, dict):
            return None
        state = day.preparation
        auto = policy(db)
        if (state.get("status"), state.get("phase"), state.get("day_revision")) != (
                "processing", "extract", day.revision
        ) or auto["mode"] != "automatic" or not _identifier(state.get("job_id")):
            return None
        try:
            child, family = _submission_identity(db, day, state)
        except HTTPException:
            return None
        if not isinstance(child, Child) or not isinstance(family, Family) or family.id != family_id:
            return None
        if usage_terms(db, family) != (f"{family.id}:inactive", 0, 0):
            return None
        origin = {"version": VERSION, "session_id": state.get("session_id"), "user_id": child.user_id,
                  "family_id": family_id, "policy_revision": auto["revision"]}
        if state.get("review_origin") != origin or state.get("user_id") != child.user_id:
            return None
        first = db.get(Job, state["job_id"], populate_existing=True)
        if first is None or (first.child_id, first.kind, first.status) != (child.id, "extract", "completed"):
            return None
        material = db.get(Material, first.payload.get("material_id"), populate_existing=True)
        if (material is None or material.child_id != child.id or material.school_day_id != day.id
                or material.purpose != "notebook" or material.synthetic or material.fixture_id
                or material.status != "review" or material.confirmed):
            return None
        if (first.idempotency != f"prepare:{state.get('run_id')}:extract:{material.id}"
                or first.payload.get("auto_review_origin") != origin
                or first.payload.get("preparation_id") != state.get("run_id")
                or first.payload.get("school_day_id") != day.id
                or first.payload.get("material_revision") != material.revision
                or state.get("sources") != [{"id": material.id, "revision": material.revision}]
                or list(db.execute(select(Material.id, Material.revision)
                                  .where(Material.school_day_id == day.id).limit(2))) != [(material.id, material.revision)]):
            return None
        idem = f"material-check:{material.id}:{material.revision}"
        if db.scalar(select(Job.id).where(Job.idempotency == idem).limit(1)) is not None:
            return None
        if db.scalar(select(Job.id).where(Job.child_id == child.id, Job.status.in_(("queued", "running"))).limit(1)):
            return None
        try:
            actual_first, snapshot = _first(db, material)
        except ProviderError:
            return None
        if (actual_first.id != first.id or snapshot.receipt.get("image_digest") != material.image_digest):
            return None
        grant = db.get(PrivatePilotGrant, family.id, populate_existing=True)
        decision = decode_operator_record(load_record(), grant)
        config = db.get(ProviderConfig, 1, populate_existing=True)
        bound = submitted_photo_evidence(day.id, day.revision, state.get("run_id"),
                                         material.id, material.revision, material.image_digest)
        scope = current_scope(db, family.id, child.id, SECOND)
        if decision is None or bound is None or decision.evidence_digest != bound or scope is None or config is None:
            return None
        try:
            read_config, check_config = (select_route(config, "extract", snapshot={
                "policy_hash": policy_hash(config.routing_policy), "tier": tier, "reason": "pilot_preflight",
            }) for tier in ("luna", "sol"))
            read_route, check_route = photo_route(FIRST, read_config, config), photo_route(SECOND, check_config, config)
        except (HTTPException, KeyError, TypeError, ValueError):
            return None
        if (not matches_photo_decision(grant, decision, read_route)
                or not matches_photo_decision(grant, decision, check_route)):
            return None
        usages = list(db.scalars(select(Usage).where(Usage.job_id == first.id).limit(2)))
        calls = list(db.scalars(select(PrivatePilotCall).where(PrivatePilotCall.family_id == family.id).limit(2)))
        if len(usages) != 1 or len(calls) != 1:
            return None
        usage, call = usages[0], calls[0]
        if ((call.job_id, call.purpose, call.charged_micros) != (first.id, FIRST, read_route.reserve_micros)
                or (usage.family_id, usage.child_id, usage.function, usage.status, usage.settlement_version)
                != (family.id, child.id, "extract", "completed", 1)
                or usage.bucket_ids != [] or usage.reserved_micros != read_route.reserve_micros
                or usage.reservation_key != policy_hash([family_id, child.id, first.id, "extract"])
                or usage.route_snapshot != selection(read_config)
                or (usage.provider, usage.model, usage.config_revision)
                != (read_config.provider, read_config.model, read_config.revision)
                or call.charged_micros + check_route.reserve_micros > scope.budget_micros
                or scope.call_limit < 2):
            return None
        return CountercheckDraft({
            "material_id": material.id, "material_revision": material.revision,
            "preparation_id": state["run_id"], "school_day_id": day.id,
            KEY: {"version": VERSION, "origin": origin, "first_job_id": first.id,
                  "snapshot_id": snapshot.id, "snapshot_digest": snapshot.digest, "image_digest": material.image_digest},
        }, idem, check_route.reserve_micros)


def stage_countercheck(db, day_id, family_id, *, load_record=operator_record):
    """Atomically stage the second reading and its own exact usage reservation."""
    from sqlalchemy.exc import IntegrityError, OperationalError

    from .db import Installation, Session, User, uid
    from .private_pilot_calls import _lock_grant
    from .private_pilot_photo_reservation import approved_photo_reservation

    if db.new or db.dirty or db.deleted:
        return None
    try:
        with db.begin_nested() as trial:
            if not _identifier(day_id) or not _identifier(family_id) or not _lock_grant(db, family_id):
                trial.rollback()
                return None
            initial = draft_countercheck(db, day_id, family_id, load_record=load_record)
            if initial is None:
                trial.rollback()
                return None
            grant = db.get(PrivatePilotGrant, family_id, populate_existing=True)
            marker = initial.payload[KEY]
            for model, identifier in (
                (Child, grant.child_id), (ProviderConfig, 1), (SchoolDay, day_id),
                (Material, initial.payload["material_id"]), (Job, marker["first_job_id"]),
                (User, marker["origin"]["user_id"]), (Session, marker["origin"]["session_id"]),
                (Installation, 1),
            ):
                if db.scalar(select(model.id).where(model.id == identifier).with_for_update(nowait=True)) is None:
                    trial.rollback()
                    return None
            locked = draft_countercheck(db, day_id, family_id, load_record=load_record)
            if locked != initial:
                trial.rollback()
                return None
            day = db.get(SchoolDay, day_id, populate_existing=True)
            cfg = db.get(ProviderConfig, 1, populate_existing=True)
            route = select_route(cfg, "extract", snapshot={
                "policy_hash": policy_hash(cfg.routing_policy), "tier": "sol", "reason": "pilot_preflight",
            })
            job = Job(id=uid(), kind="extract", child_id=day.child_id,
                      payload=locked.payload, idempotency=locked.idempotency)
            day.preparation = {**day.preparation, "phase": "material_check", "job_id": job.id,
                               "error": None, "error_code": None}
            db.add(job)
            db.flush()
            db.add(Usage(
                family_id=family_id, child_id=job.child_id, job_id=job.id, provider=route.provider,
                model=route.model, config_revision=route.revision, function="extract",
                reserved_micros=locked.reserve_micros, bucket_ids=[], route_snapshot=selection(route),
                reservation_key=policy_hash([family_id, job.child_id, job.id, "extract"]),
            ))
            db.flush()
            if approved_photo_reservation(db, job.id, route, purpose=SECOND, boundary="reservation",
                                          load_record=load_record) is None:
                trial.rollback()
                return None
            return job.id
    except IntegrityError:
        return None
    except OperationalError as error:
        if getattr(error.orig, "sqlstate", None) != "55P03":
            raise
        return None
