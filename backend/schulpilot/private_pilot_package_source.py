"""Private pilot source evidence only: no admission, reservation or provider call."""
from dataclasses import dataclass

from sqlalchemy import select

from .db import Child, Job, Material, PrivatePilotCall, SchoolDay, now
from .material_review import KEY, VERSION
from .package_partitions import check_plan
from .private_pilot_photo_scope import _identifier
from .private_pilot_policy import Scope, current_scope
from .source_lineage import auto_reading_snapshots, digest, learning_source


@dataclass(frozen=True)
class PackageSource:
    child_id: str
    day_id: str
    preparation_id: str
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
        return PackageSource(child_id, day_id, preparation, material_id, revision, material.image_digest,
                             first_id, second_id, merged.id, digest(safe))


def _origin_matches(db, state, child, source):
    first = db.get(Job, source.first_job_id, populate_existing=True)
    origin = first.payload.get("auto_review_origin") if first and isinstance(first.payload, dict) else None
    return bool(isinstance(origin, dict) and state.get("review_origin") == origin
                and origin.get("user_id") == child.user_id and origin.get("family_id") == child.family_id
                and _identifier(origin.get("session_id")) and origin["session_id"] == state.get("session_id"))


def pending_package_source(db, day_id):
    """Recognize the single verified Math page before a package exists.

    This is only preliminary evidence: no pilot grant, billing decision, or
    permission to reserve or send. A coordinator would recheck under locks.
    """
    if not _identifier(day_id):
        return None
    with db.no_autoflush:
        day = db.get(SchoolDay, day_id, populate_existing=True)
        state = day.preparation if day and day.stage == "review" else None
        if (not isinstance(state, dict) or state.get("status") != "processing"
                or state.get("phase") != "material_check" or state.get("day_revision") != day.revision
                or not _identifier(state.get("run_id")) or not _identifier(state.get("job_id"))
                or state.get("package_plan") is not None):
            return None
        child = db.get(Child, day.child_id, populate_existing=True)
        if not child or state.get("user_id") != child.user_id or state.get("family_id") != child.family_id:
            return None
        rows = list(db.execute(select(Material.id, Material.revision)
                              .where(Material.school_day_id == day.id).limit(2)))
        if len(rows) != 1:
            return None
        material_id, revision = rows[0]
        if state.get("sources") != [{"id": material_id, "revision": revision}]:
            return None
        source = package_source(db, child.id, day.id, material_id, revision)
        if (source is None or state["run_id"] != source.preparation_id
                or state["job_id"] != source.countercheck_job_id or not _origin_matches(db, state, child, source)):
            return None
        return source


@dataclass(frozen=True)
class PackageBinding:
    family_id: str
    job_id: str
    plan_digest: str
    source: PackageSource


def package_binding(db, job_id):
    """Recognize the pilot's first Math part with one verified notebook source."""
    if not _identifier(job_id):
        return None
    with db.no_autoflush:
        job = db.get(Job, job_id, populate_existing=True)
        if not job or job.kind != "package" or job.status not in {"queued", "running"}:
            return None
        payload = job.payload
        if not isinstance(payload, dict) or not all(
            _identifier(payload.get(key)) for key in ("material_id", "school_day_id", "preparation_id")
        ):
            return None
        if (type(payload.get("package_partition")) is not int or payload["package_partition"] != 0
                or type(payload.get("day_revision")) is not int or type(payload.get("material_revision")) is not int):
            return None
        child = db.get(Child, job.child_id, populate_existing=True)
        day = db.get(SchoolDay, payload["school_day_id"], populate_existing=True)
        if not child or not day or day.child_id != child.id or day.stage != "review":
            return None
        state = day.preparation
        if (not isinstance(state, dict) or state.get("status") != "processing" or state.get("phase") != "package"
                or state.get("job_id") != job.id or state.get("run_id") != payload["preparation_id"]
                or state.get("user_id") != child.user_id or state.get("family_id") != child.family_id
                or state.get("day_revision") != day.revision or payload["day_revision"] != day.revision):
            return None
        source = package_source(db, child.id, day.id, payload["material_id"], payload["material_revision"])
        if source is None or source.preparation_id != state["run_id"]:
            return None
        ref = {"id": source.material_id, "revision": source.revision}
        plan = state.get("package_plan")
        if (not isinstance(plan, dict) or plan.get("status") != "ready"
                or not isinstance(plan.get("parts"), list) or len(plan["parts"]) != 1
                or not isinstance(plan["parts"][0], dict) or not isinstance(plan.get("digest"), str)
                or plan.get("digest") != payload.get("package_plan_digest")
                or plan.get("config_revision") != state.get("package_config_revision")
                or plan.get("planning_fingerprint") != payload.get("planning_fingerprint")
                or payload.get("sources") != [ref] or state.get("sources") != [ref]):
            return None
        part = plan["parts"][0]
        group = part.get("group")
        if (type(part.get("index")) is not int or part["index"] != 0 or part.get("sources") != [ref]
                or payload.get("package_partition_sources") != [ref] or not isinstance(group, dict)
                or group.get("subject") != "Mathematik" or group.get("material_ids") != [source.material_id]
                or payload.get("groups") != [group]
                or state.get("package_outputs") != {}):
            return None
        try:
            if not check_plan(db, day, child, plan):
                return None
        except (ValueError, KeyError, TypeError, IndexError):
            return None
        if not _origin_matches(db, state, child, source):
            return None
        return PackageBinding(child.family_id, job.id, plan["digest"], source)


@dataclass(frozen=True)
class ScopedPackage:
    binding: PackageBinding
    terms: Scope


def _read_pair_scope(db, family_id, source, *, current):
    """Check only the grant and receipts for an already validated source."""
    terms = current_scope(db, family_id, source.child_id, "notebook_package", current=current)
    if terms is None:
        return None
    with db.no_autoflush:
        first = db.get(PrivatePilotCall, source.first_job_id, populate_existing=True)
        second = db.get(PrivatePilotCall, source.countercheck_job_id, populate_existing=True)
        for row, purpose in ((first, "notebook_first_read"), (second, "notebook_countercheck")):
            if row is None or row.family_id != family_id or row.purpose != purpose:
                return None
        if not terms.starts <= first.claimed_at <= second.claimed_at <= current < terms.ends:
            return None
    return terms


def package_scope(db, job_id, *, current=None):
    """Recognize pilot evidence; no reservation, provider call or entitlement."""
    binding = package_binding(db, job_id)
    if binding is None:
        return None
    stamp = int(now()) if current is None else current
    terms = _read_pair_scope(db, binding.family_id, binding.source, current=stamp)
    return ScopedPackage(binding, terms) if terms is not None else None
