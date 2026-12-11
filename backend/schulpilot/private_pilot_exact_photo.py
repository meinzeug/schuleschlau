"""Read-only, fail-closed proof for a single pilot photo job at both boundaries."""
import hmac
import re
from dataclasses import dataclass

from sqlalchemy import select

from .db import Child, Job, Material, PrivatePilotGrant, ProviderConfig, SchoolDay, Session, User, now
from .material_review import VERSION, policy
from .model_routing import policy_hash
from .private_pilot_credential import operator_record
from .private_pilot_decision import PhotoDecision, decode_operator_record, matches_photo_decision
from .private_pilot_photo_scope import PhotoBinding, _identifier, photo_binding
from .private_pilot_policy import current_scope
from .private_pilot_route import RouteBinding, photo_route

FIRST = "notebook_first_read"
SECOND = "notebook_countercheck"


@dataclass(frozen=True)
class ExactPhotoProof:
    decision: PhotoDecision
    binding: PhotoBinding
    route: RouteBinding


def submitted_photo_evidence(day_id, day_revision, run_id, material_id, revision, image_digest):
    """Fingerprint one operator-reviewed image and its exact persisted submission."""
    if (any(not _identifier(key) for key in (day_id, run_id, material_id))
            or any(type(value) is not int or value < 1 for value in (day_revision, revision))
            or not isinstance(image_digest, str) or re.fullmatch(r"[a-f0-9]{64}", image_digest) is None):
        return None
    return policy_hash({
        "kind": "private_pilot_submitted_photo_v1",
        "day_id": day_id,
        "day_revision": day_revision,
        "run_id": run_id,
        "material_id": material_id,
        "material_revision": revision,
        "image_digest": image_digest,
    })


def exact_photo_proof(db, job_id, prepared, *, purpose, boundary, load_record=operator_record):
    """Require a flushed queued job or a running job before any private path consideration.

    This proof does not reserve, dispatch, bypass tariffs or authorize fallback.
    Callers retain normal usage, source, route, locking and transport checks.
    Re-read the protected credential on each invocation; never take record bytes
    from a request, job payload or prior proof.
    """
    if not _identifier(job_id) or purpose not in (FIRST, SECOND) or prepared is None:
        return None
    if boundary not in ("reservation", "dispatch"):
        return None
    expected_status = "queued" if boundary == "reservation" else "running"
    with db.no_autoflush:
        job = db.get(Job, job_id, populate_existing=True)
        if job is None or job.status != expected_status:
            return None
        bound = photo_binding(db, job_id)
        if bound is None or bound.purpose != purpose:
            return None
        day = db.get(SchoolDay, job.payload["school_day_id"], populate_existing=True)
        child = db.get(Child, bound.child_id, populate_existing=True)
        if day is None or child is None or not isinstance(day.preparation, dict):
            return None
        state = day.preparation
        if (job.status != expected_status or state.get("job_id") != job_id
                or state.get("run_id") != job.payload["preparation_id"]
                or state.get("day_revision") != day.revision
                or not _identifier(state.get("session_id"))):
            return None
        source = {"id": bound.material_id, "revision": bound.revision}
        sources = list(db.execute(select(Material.id, Material.revision)
            .where(Material.school_day_id == day.id).limit(2)))
        if state.get("sources") != [source] or sources != [(bound.material_id, bound.revision)]:
            return None
        stamp = int(now())
        actor = db.get(User, child.user_id, populate_existing=True)
        session = db.get(Session, state["session_id"], populate_existing=True)
        auto = policy(db)
        if (actor is None or actor.role != "child" or actor.disabled or not actor.verified
                or session is None or session.user_id != actor.id or session.revoked
                or session.expires <= stamp or stamp - session.seen > 7 * 86400
                or auto["mode"] != "automatic" or state.get("review_origin") != {
                    "version": VERSION, "session_id": session.id, "user_id": actor.id,
                    "family_id": bound.family_id, "policy_revision": auto["revision"],
                }
                or current_scope(db, bound.family_id, bound.child_id, purpose, current=stamp) is None):
            return None
        grant = db.get(PrivatePilotGrant, bound.family_id, populate_existing=True)
        approval = decode_operator_record(load_record(), grant)
        evidence = submitted_photo_evidence(
            day.id, day.revision, state["run_id"], bound.material_id, bound.revision, bound.image_digest,
        )
        if approval is None or evidence is None or not hmac.compare_digest(evidence, approval.evidence_digest):
            return None
        cfg = db.get(ProviderConfig, 1, populate_existing=True)
        route = photo_route(purpose, prepared, cfg) if cfg is not None else None
        if not matches_photo_decision(grant, approval, route):
            return None
        return ExactPhotoProof(approval, bound, route)
