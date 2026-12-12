"""Advance one exact private notebook job without admitting its whole family."""
from enum import Enum, auto

from fastapi import HTTPException
from sqlalchemy import select

from .commerce import usage_terms
from .db import Child, Family, Job, PrivatePilotGrant, SchoolDay, Usage, now
from .model_routing import job_config
from .private_pilot_countercheck_preflight import draft_countercheck, stage_countercheck
from .private_pilot_credential import operator_record
from .private_pilot_decision import _parse_operator_record, decode_operator_record
from .private_pilot_exact_photo import FIRST, SECOND
from .private_pilot_first_photo_admission import stage_first_photo_admission
from .private_pilot_package_admission import (
    PackageAdmissionBusy,
    checked_staged_package,
    stage_package,
)
from .private_pilot_photo_reservation import approved_photo_reservation
from .providers import ProviderError


class PhotoTick(Enum):
    ORDINARY = auto()
    WAITING = auto()
    QUEUED = auto()


def _active_reservation(db, family, job, phase, load_record):
    """Only keep the exact private job active; a state marker is insufficient."""
    if job is None or job.kind != "extract" or job.status not in ("queued", "running"):
        return False
    usage = db.scalar(select(Usage).where(Usage.job_id == job.id))
    if usage is None or usage.family_id != family.id or usage.bucket_ids != []:
        return False
    try:
        prepared = job_config(db, job, "extract")
    except (HTTPException, ProviderError):
        return False
    return approved_photo_reservation(
        db, job.id, prepared,
        purpose=FIRST if phase == "extract" else SECOND,
        boundary="reservation" if job.status == "queued" else "dispatch",
        load_record=load_record,
    ) is not None


def tick_private_photo(db, day_id, *, load_record=operator_record):
    """Make at most one transition in a fresh transaction; never dispatch."""
    if db.new or db.dirty or db.deleted:
        return PhotoTick.ORDINARY
    day = db.get(SchoolDay, day_id)
    state = day.preparation if day is not None else None
    if day is None or day.stage != "review" or not isinstance(state, dict):
        return PhotoTick.ORDINARY
    phase, status = state.get("phase"), state.get("status")
    if phase not in ("extract", "material_check", "package") or status not in ("blocked", "processing"):
        return PhotoTick.ORDINARY
    if not isinstance(state.get("review_origin"), dict):
        return PhotoTick.ORDINARY
    child = db.get(Child, day.child_id)
    family = db.get(Family, child.family_id) if child is not None else None
    if family is None or usage_terms(db, family) != (f"{family.id}:inactive", 0, 0):
        return PhotoTick.ORDINARY
    grant = db.get(PrivatePilotGrant, family.id)
    if grant is None or grant.child_id != child.id or grant.stopped_at is not None:
        return PhotoTick.ORDINARY
    if status == "blocked" and phase == "extract" and state.get("error_code") == "access_changed":
        if state.get("job_id") is None and stage_first_photo_admission(
            db, day.id, family.id, load_record=load_record,
        ):
            return PhotoTick.QUEUED
        return PhotoTick.ORDINARY
    if status != "processing" or not isinstance(state.get("job_id"), str):
        return PhotoTick.ORDINARY
    job = db.get(Job, state["job_id"])
    if job is None or job.child_id != child.id:
        return PhotoTick.ORDINARY
    if phase == "package":
        if checked_staged_package(db, family, job, load_record=load_record) is not None:
            return PhotoTick.WAITING
        return PhotoTick.ORDINARY
    if _active_reservation(db, family, job, phase, load_record):
        return PhotoTick.WAITING
    if phase == "material_check" and job.kind == "extract" and job.status == "completed":
        try:
            staged = stage_package(db, day.id, family.id, load_record=load_record, retry_on_contention=True)
        except PackageAdmissionBusy:
            return PhotoTick.WAITING
        if staged:
            return PhotoTick.QUEUED
    if (phase == "extract" and job.kind == "extract" and job.status == "completed"
            and draft_countercheck(db, day.id, family.id, load_record=load_record) is not None):
        # Do not let an ordinary tariff error replace a valid first result if
        # another worker holds the second-reading lock. The next tick rechecks.
        result = stage_countercheck(db, day.id, family.id, load_record=load_record)
        return PhotoTick.QUEUED if result else PhotoTick.WAITING
    return PhotoTick.ORDINARY


def resume_private_photo(db, *, load_record=operator_record):
    """Resume one protected child's original upload; never search other families."""
    raw = load_record()
    proposed = _parse_operator_record(raw)
    if proposed is None or not proposed.starts <= int(now()) < proposed.ends:
        return False
    grant = db.get(PrivatePilotGrant, proposed.family_id, populate_existing=True)
    decision = decode_operator_record(raw, grant)
    if decision != proposed:
        return False
    # The credential selects only this bounded child; the database does not
    # disclose photo content. Each candidate must independently match the exact
    # original upload and session before its Job and Usage can be inserted.
    candidates = list(db.scalars(
        select(SchoolDay.id)
        .where(SchoolDay.child_id == decision.child_id, SchoolDay.stage == "review",
               SchoolDay.preparation["status"].as_string() == "blocked",
               SchoolDay.preparation["phase"].as_string() == "extract",
               SchoolDay.preparation["error_code"].as_string() == "access_changed")
        .order_by(SchoolDay.created.desc(), SchoolDay.id.desc()).limit(4)
    ))
    for day_id in candidates:
        if stage_first_photo_admission(db, day_id, decision.family_id, load_record=load_record):
            return True
    return False
