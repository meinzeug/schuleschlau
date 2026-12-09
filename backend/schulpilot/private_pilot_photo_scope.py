"""Recognize a private pilot's exact automatic photo job; not a dispatch gate."""
import re
from dataclasses import dataclass

from .db import Child, Job, Material, SchoolDay
from .material_review import KEY, VERSION
from .private_pilot_policy import current_scope
from .source_lineage_models import SourceRevision


def _identifier(value):
    return isinstance(value, str) and re.fullmatch(r"[a-f0-9]{32}", value) is not None


@dataclass(frozen=True)
class PhotoBinding:
    family_id: str
    child_id: str
    purpose: str
    material_id: str
    revision: int
    image_digest: str

    def purpose_key(self):
        return self.family_id, self.child_id, self.purpose


def photo_binding(db, job_id):
    """Derive exact source identity from stored lineage, not a request label."""
    if not _identifier(job_id):
        return None
    with db.no_autoflush:
        job = db.get(Job, job_id, populate_existing=True)
        if not job or job.kind != "extract" or job.status not in {"queued", "running"}:
            return None
        payload = job.payload
        if not isinstance(payload, dict) or not all(
            _identifier(payload.get(key)) for key in ("material_id", "school_day_id", "preparation_id")
        ):
            return None
        child = db.get(Child, job.child_id, populate_existing=True)
        day = db.get(SchoolDay, payload["school_day_id"], populate_existing=True)
        material = db.get(Material, payload["material_id"], populate_existing=True)
        if (
            not child or not day or day.child_id != child.id or day.stage != "review"
            or not material or material.child_id != child.id or material.school_day_id != day.id
            or material.purpose != "notebook" or material.synthetic or material.fixture_id
            or material.confirmed or not isinstance(material.image_digest, str)
            or re.fullmatch(r"[a-f0-9]{64}", material.image_digest) is None
            or type(payload.get("material_revision")) is not int
            or payload["material_revision"] != material.revision
            or payload.get("reprocess_guard") is not None
        ):
            return None
        state = day.preparation
        phase = "material_check" if KEY in payload else "extract"
        if (
            not isinstance(state, dict) or state.get("status") != "processing" or state.get("phase") != phase
            or state.get("run_id") != payload["preparation_id"] or state.get("job_id") != job.id
            or state.get("day_revision") != day.revision
            or state.get("user_id") != child.user_id or state.get("family_id") != child.family_id
            or not isinstance(state.get("review_origin"), dict)
            or not isinstance(state.get("sources"), list)
            or {"id": material.id, "revision": material.revision} not in state["sources"]
        ):
            return None
        origin = state["review_origin"]
        if (type(origin.get("version")) is not int or origin["version"] != VERSION
                or type(origin.get("policy_revision")) is not int or origin["policy_revision"] < 1
                or origin.get("user_id") != child.user_id or origin.get("family_id") != child.family_id
                or not _identifier(origin.get("session_id")) or origin["session_id"] != state.get("session_id")):
            return None
        if KEY not in payload:
            expected = f"prepare:{state['run_id']}:extract:{material.id}"
            if payload.get("auto_review_origin") != origin or job.idempotency != expected:
                return None
            return PhotoBinding(child.family_id, child.id, "notebook_first_read",
                                material.id, material.revision, material.image_digest)
        marker = payload[KEY]
        if (
            not isinstance(marker, dict) or type(marker.get("version")) is not int or marker["version"] != VERSION
            or marker.get("origin") != origin or marker.get("image_digest") != material.image_digest
            or not _identifier(marker.get("first_job_id")) or not _identifier(marker.get("snapshot_id"))
            or job.idempotency != f"material-check:{material.id}:{material.revision}"
        ):
            return None
        first = db.get(Job, marker["first_job_id"], populate_existing=True)
        snapshot = db.get(SourceRevision, marker["snapshot_id"], populate_existing=True)
        if (
            not first or first.child_id != child.id or first.kind != "extract" or first.status != "completed"
            or first.idempotency != f"prepare:{state['run_id']}:extract:{material.id}"
            or not isinstance(first.payload, dict) or KEY in first.payload
            or first.payload.get("auto_review_origin") != origin or first.payload.get("material_id") != material.id
            or first.payload.get("material_revision") != material.revision
            or not isinstance(first.result, dict) or first.result.get("source_snapshot_id") != marker["snapshot_id"]
            or not snapshot or snapshot.material_id != material.id or snapshot.child_id != child.id
            or snapshot.revision != material.revision or snapshot.digest != marker.get("snapshot_digest")
            or not isinstance(snapshot.receipt, dict) or snapshot.receipt.get("job_id") != first.id
            or snapshot.receipt.get("image_digest") != material.image_digest
        ):
            return None
        return PhotoBinding(child.family_id, child.id, "notebook_countercheck",
                            material.id, material.revision, material.image_digest)


def photo_purpose(db, job_id):
    binding = photo_binding(db, job_id)
    return binding.purpose_key() if binding is not None else None


def photo_scope(db, job_id, *, current=None):
    """Read the scoped terms; authentication and accounting still belong to their existing guards."""
    bound = photo_purpose(db, job_id)
    return current_scope(db, *bound, current=current) if bound else None
