"""Private pilot finishes its single Math package in one result transaction."""
from fastapi import HTTPException

from .commerce import usage_terms
from .db import Family, Job, PrivatePilotGrant, SchoolDay
from .private_pilot_credential import operator_record
from .private_pilot_decision import decode_operator_record
from .private_pilot_package_admission import checked_staged_package
from .private_pilot_package_selection import PrivatePackageNotPermitted, select_package
from .private_pilot_package_transport import PackageTransport
from .private_pilot_policy import current_scope
from .providers import ProviderError


def unavailable():
    return ProviderError(
        "Diese Mathe-Runde ist für die Vorbereitung nicht mehr verfügbar. Dein Heft bleibt gespeichert.",
        code="access_changed",
    )


def prepare(db, job_id):
    try:
        selected = select_package(db, job_id, load_record=operator_record)
    except PrivatePackageNotPermitted:
        raise unavailable() from None
    return PackageTransport(selected) if selected is not None else None


def enforce_package_job_access(db, family, job):
    try:
        usage_terms(db, family, enforce=True)
    except HTTPException as error:
        if error.status_code != 403 or checked_staged_package(db, family, job, load_record=operator_record) is None:
            raise


def publication_job(db, job_id, prepared, transport, result):
    """Acquire the pilot grant lock before any source/Child locks."""
    bound = transport.selected.scope.binding
    if job_id != bound.job_id or not transport.publication_allowed(db, prepared, result):
        raise unavailable()
    job = db.get(Job, job_id, populate_existing=True)
    if not job or job.kind != "package" or job.status != "running" or job.child_id != bound.source.child_id:
        raise unavailable()
    return job


def lock_result_authority(db, job, prepared, transport, result):
    """Call after taking Child, before any result mutations or Usage settles."""
    from .school_preparation import _state
    from .schulbuddy import lock_provider_for_commit, lock_sender_after_child

    day = db.get(SchoolDay, transport.selected.scope.binding.source.day_id)
    if day is None or day.child_id != job.child_id:
        raise unavailable()
    state = _state(day)
    lock_sender_after_child(db, state.get("user_id"), state.get("session_id"))
    lock_provider_for_commit(db)
    if not transport.publication_allowed(db, prepared, result):
        raise unavailable()


def finish(db, job, transport):
    """Publish instead of committing an intermediate, later-visible result."""
    from .school_preparation import (
        _advance_parts,
        _check_sources,
        _state,
        _submission_identity,
    )
    from .schulbuddy import lock_installation_for_commit

    selected = transport.selected
    bound = selected.scope.binding
    if (not db.in_transaction() or job.id != bound.job_id or job.status != "completed"
            or job.child_id != bound.source.child_id):
        raise unavailable()
    day = db.get(SchoolDay, bound.source.day_id)
    if day is None or day.child_id != job.child_id or day.stage != "review":
        raise unavailable()
    state = _state(day)
    plan, outputs = state.get("package_plan"), state.get("package_outputs")
    if (state.get("status") != "processing" or state.get("phase") != "package"
            or state.get("job_id") != job.id or state.get("run_id") != bound.source.preparation_id
            or not isinstance(plan, dict) or plan.get("digest") != bound.plan_digest
            or not isinstance(plan.get("parts"), list) or len(plan["parts"]) != 1
            or not isinstance(outputs, dict) or set(outputs) != {"0"}
            or not isinstance(outputs["0"], dict) or outputs["0"].get("job_id") != job.id
            or state.get("package_publications")):
        raise unavailable()
    lock_installation_for_commit(db)
    child, family = _submission_identity(db, day, state)
    if (child.id, family.id) != (bound.source.child_id, bound.family_id):
        raise unavailable()
    if not isinstance(family, Family):
        raise unavailable()
    grant = db.get(PrivatePilotGrant, bound.family_id, populate_existing=True)
    if decode_operator_record(operator_record(), grant) != selected.decision:
        raise unavailable()
    _check_sources(db, day, state)
    _advance_parts(db, day, child, family, state, job, arm_rounds=False)
    grant = db.get(PrivatePilotGrant, bound.family_id, populate_existing=True)
    if (grant is None or grant.decision_digest != selected.decision.digest()
            or current_scope(db, bound.family_id, child.id, "notebook_package") != selected.scope.terms
            or _state(day).get("status") != "ready" or len((job.result or {}).get("unit_ids", [])) != 1):
        raise unavailable()
