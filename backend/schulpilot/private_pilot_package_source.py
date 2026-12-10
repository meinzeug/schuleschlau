"""Private pilot source evidence only: no admission, reservation or provider call."""
from dataclasses import dataclass

from .db import Job, Material
from .material_review import KEY, VERSION
from .private_pilot_photo_scope import _identifier
from .source_lineage import auto_reading_snapshots, digest, learning_source


@dataclass(frozen=True)
class PackageSource:
    child_id: str
    day_id: str
    material_id: str
    revision: int
    image_digest: str
    first_job_id: str
    countercheck_job_id: str
    merged_snapshot_id: str
    learning_digest: str


def package_source(db, child_id, day_id, material_id, revision):
    """Return bounded evidence, not source text or permission to dispatch."""
    if not all(_identifier(value) for value in (child_id, day_id, material_id)) or type(revision) is not int:
        return None
    with db.no_autoflush:
        material = db.get(Material, material_id, populate_existing=True)
        if (material is None or material.child_id != child_id or material.school_day_id != day_id
                or material.revision != revision or material.purpose != "notebook" or material.synthetic
                or material.fixture_id or not material.confirmed or material.confirmation_digest is not None
                or material.subject != "Mathematik"):
            return None
        readings = auto_reading_snapshots(db, material)
        if readings is None:
            return None
        first, second, merged = readings
        first_id, second_id = first.receipt.get("job_id"), second.receipt.get("job_id")
        if (not _identifier(first_id) or not _identifier(second_id) or first_id == second_id
                or any(row.receipt.get("image_digest") != material.image_digest for row in readings)):
            return None
        a = db.get(Job, first_id, populate_existing=True)
        b = db.get(Job, second_id, populate_existing=True)
        if any(job is None or job.kind != "extract" or job.status != "completed" or job.child_id != child_id
               or not isinstance(job.payload, dict) or not isinstance(job.result, dict) for job in (a, b)):
            return None
        marker = b.payload.get(KEY)
        preparation = a.payload.get("preparation_id")
        origin = a.payload.get("auto_review_origin")
        if (KEY in a.payload or a.payload.get("material_id") != material.id
                or type(a.payload.get("material_revision")) is not int
                or a.payload["material_revision"] != first.revision
                or a.payload.get("school_day_id") != day_id
                or a.result.get("source_snapshot_id") != first.id
                or not _identifier(preparation) or b.payload.get("preparation_id") != preparation
                or b.payload.get("material_id") != material.id or b.payload.get("school_day_id") != day_id
                or type(b.payload.get("material_revision")) is not int
                or b.payload["material_revision"] != second.revision
                or not isinstance(origin, dict) or not isinstance(marker, dict)
                or type(marker.get("version")) is not int or marker["version"] != VERSION
                or marker.get("origin") != origin or marker.get("first_job_id") != a.id
                or marker.get("snapshot_id") != first.id or marker.get("snapshot_digest") != first.digest
                or marker.get("image_digest") != material.image_digest
                or b.result.get("source_snapshot_id") != merged.id or b.result.get("check_status") != "checked"):
            return None
        safe = learning_source(db, material, revision)
        if not safe["content"].strip():
            return None
        return PackageSource(child_id, day_id, material_id, revision, material.image_digest, first_id, second_id,
                             merged.id, digest(safe))
