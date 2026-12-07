"""One finite background preparation for a newly confirmed standalone page.

The originating session and exact safe source selection remain bound to the job.
Neither listing pages nor reopening a status page schedules paid work.
"""
import re
import time

from fastapi import HTTPException
from sqlalchemy import and_, case, delete, func, or_, select, update
from sqlalchemy.orm import aliased, load_only

from .db import (
    DB,
    Assignment,
    Child,
    Job,
    LearningMemory,
    LearningUnit,
    Material,
    RateBucket,
    Session,
    UnitSource,
    User,
)
from .material_vocabulary import preview
from .notebook_auto_models import NotebookAutoIntent
from .notebook_practice import selection
from .providers import ProviderError
from .security import Principal

_cursor = None


def arm(db, child, material, authority):
    """Persist an intent in the same transaction as a new source confirmation."""
    if (material.child_id != child.id or material.school_day_id is not None
            or material.purpose != "notebook" or not material.confirmed
            or material.synthetic or material.fixture_id
            or preview(material.subject, material.topic, material.content, material.source_blocks)):
        return
    db.flush()  # resolve known subject and persist the immutable source snapshot
    if db.scalar(select(NotebookAutoIntent.id).where(
            NotebookAutoIntent.material_id == material.id, NotebookAutoIntent.revision == material.revision)):
        return
    refs = [{"id": material.id, "revision": material.revision}]
    try:
        from .subject_round_counts import for_subject

        chosen = selection(db, child, material.id, refs, for_subject(child, material.subject_id, 3))
    except HTTPException:
        return  # unusable/uncertain sources remain available for parent review
    db.add(NotebookAutoIntent(child_id=child.id, material_id=material.id, revision=material.revision,
                              user_id=authority["user_id"], session_id=authority["session_id"],
                              family_id=authority["family_id"], selection=chosen))


def _includes_source(payload, material):
    """Include non-primary pages of an existing multi-page job, too."""
    if not isinstance(payload, dict):
        return False
    if (payload.get("material_id") == material.id
            and type(payload.get("material_revision")) is int
            and payload.get("material_revision") == material.revision):
        return True
    refs = payload.get("sources")
    return isinstance(refs, list) and any(
        isinstance(ref, dict) and ref.get("id") == material.id
        and type(ref.get("revision")) is int and ref["revision"] == material.revision
        for ref in refs
    )


def _open_round_scope(child_id, today):
    # The source-card row shows only one page of a saved round. Treat any
    # stored secondary page without a matching current, confirmed source as
    # not startable through this projection; do not perform per-card reads.
    bound = aliased(UnitSource)
    page = aliased(Material)
    invalid_source = (select(bound.unit_id).select_from(bound).outerjoin(
        page, and_(page.id == bound.material_id, page.child_id == child_id,
                   page.revision == bound.revision, page.confirmed.is_(True), page.purpose != "exam"),
    ).where(bound.unit_id == LearningUnit.id, page.id.is_(None)).correlate(LearningUnit).exists())
    return and_(
        LearningUnit.child_id == child_id,
        ~invalid_source,
        LearningUnit.round_kind != "vocabulary",
        or_(LearningUnit.not_before.is_(None), LearningUnit.not_before <= today),
        or_(LearningUnit.assignment_id.is_(None),
            and_(Assignment.child_id == child_id,
                 or_(Assignment.scheduled_for.is_(None), Assignment.scheduled_for <= today))),
        LearningMemory.working["round_deferral"].as_string().is_(None),
    )


def annotate_plan(db, child, lists, *, blocked_unit_ids=None):
    """Project existing auto preparation, never create work while reading.

    The only disclosed job identifier must match the same child's exact
    current source revision. Intent authority and raw provider details stay
    private; an orphaned or inconsistent job is not made into a link.
    """
    items = [item for entries in lists for item in entries if item.get("kind") == "material"]
    ids = {item.get("id") for item in items if isinstance(item.get("id"), str)}
    if not ids:
        return
    from .learning import local_day
    from .legacy_learning_content import blocked_open_ids

    today = local_day(child).isoformat()
    open_round = _open_round_scope(child.id, today)
    identifiers = sorted(ids)
    statuses = {}
    for start in range(0, len(identifiers), 500):
        batch = identifiers[start:start + 500]
        linked_intent = aliased(NotebookAutoIntent)
        link_count = (select(func.count()).select_from(linked_intent)
                      .where(linked_intent.job_id == Job.id).correlate(Job).scalar_subquery())
        rows = list(db.execute(select(NotebookAutoIntent, Material, Job, link_count).select_from(NotebookAutoIntent).join(
            Material, Material.id == NotebookAutoIntent.material_id).outerjoin(
            Job, and_(Job.id == NotebookAutoIntent.job_id, Job.child_id == child.id, Job.kind == "unit")).where(
            NotebookAutoIntent.child_id == child.id, NotebookAutoIntent.family_id == child.family_id,
            Material.id.in_(batch), Material.child_id == child.id,
            Material.confirmed.is_(True), Material.revision == NotebookAutoIntent.revision,
            Material.purpose == "notebook", Material.school_day_id.is_(None),
        ).options(load_only(NotebookAutoIntent.id, NotebookAutoIntent.status, NotebookAutoIntent.job_id,
                            NotebookAutoIntent.user_id, NotebookAutoIntent.session_id,
                            NotebookAutoIntent.family_id, NotebookAutoIntent.child_id,
                            NotebookAutoIntent.material_id, NotebookAutoIntent.revision),
                  load_only(Material.id, Material.revision),
                  load_only(Job.id, Job.child_id, Job.kind, Job.status, Job.payload, Job.result, Job.idempotency))))
        # A completed job is ready only when its claimed result still exists
        # for this child and binds the precise page revision. Query the entire
        # page of job results at once; never fetch one unit per result card.
        completed_ids = {job.result.get("unit_id") for _, _, job, _ in rows
                         if job is not None and job.status == "completed" and isinstance(job.result, dict)
                         and isinstance(job.result.get("unit_id"), str)}
        sources = set()
        if completed_ids:
            if blocked_unit_ids is None:
                blocked_unit_ids = blocked_open_ids(db, child.id)
            completed_sources = db.execute(select(UnitSource.unit_id, UnitSource.material_id, UnitSource.revision)
                .join(LearningUnit, LearningUnit.id == UnitSource.unit_id)
                .outerjoin(LearningMemory, LearningMemory.unit_id == LearningUnit.id)
                .outerjoin(Assignment, Assignment.id == LearningUnit.assignment_id)
                .where(UnitSource.unit_id.in_(completed_ids), UnitSource.material_id.in_(batch), open_round,
                       LearningUnit.status.in_(("active", "paused", "not_started", "completed"))))
            sources = {tuple(ref) for ref in completed_sources if ref.unit_id not in blocked_unit_ids}
        # A previous round can already contain this page as a secondary
        # source. In that case the scheduler completes the intent without
        # creating a job. Offer the saved open round directly, with no new
        # provider work; never link a foreign, stale, future or deferred one.
        existing_materials = {material.id for intent, material, job, _ in rows
                              if intent.status == "completed" and intent.job_id is None and job is None}
        existing_units = {}
        if existing_materials:
            if blocked_unit_ids is None:
                blocked_unit_ids = blocked_open_ids(db, child.id)
            matches = db.execute(select(UnitSource.material_id, UnitSource.revision, LearningUnit.id)
                .join(LearningUnit, LearningUnit.id == UnitSource.unit_id)
                .outerjoin(LearningMemory, LearningMemory.unit_id == LearningUnit.id)
                .outerjoin(Assignment, Assignment.id == LearningUnit.assignment_id)
                .where(UnitSource.material_id.in_(existing_materials), open_round,
                       LearningUnit.status.in_(("active", "paused", "not_started")))
                .order_by(UnitSource.material_id,
                          case((LearningUnit.status == "active", 0), (LearningUnit.status == "paused", 1), else_=2),
                          LearningUnit.created.desc(), LearningUnit.id.desc())
                .execution_options(yield_per=100))
            for material_id, revision, unit_id in matches:
                if unit_id not in blocked_unit_ids:
                    existing_units.setdefault((material_id, revision), unit_id)
        for intent, material, job, linked_count in rows:
            valid_job = (job is not None and job.child_id == child.id and job.kind == "unit"
                         and linked_count == 1 and _includes_source(job.payload, material)
                         and _bound_job_origin(intent, job, allowed_status=("queued", "blocked", "completed")) is not None)
            if valid_job and job.status == "completed":
                result = job.result if isinstance(job.result, dict) else {}
                unit_id = result.get("unit_id")
                valid_job = isinstance(unit_id, str) and (unit_id, material.id, material.revision) in sources
            if intent.status == "pending":
                status = "pending"
            elif intent.status == "queued":
                status = job.status if valid_job and job.status in ("queued", "running") else (
                    "ready" if valid_job and job.status == "completed" else "blocked")
            elif intent.status == "blocked":
                status = "blocked"
            elif intent.status == "completed" and valid_job and job.status == "completed":
                status = "ready"
            elif intent.status == "completed" and intent.job_id is not None:
                status = "blocked"
            elif intent.status == "completed" and intent.job_id is None and job is None:
                unit_id = existing_units.get((material.id, material.revision))
                if unit_id:
                    statuses[material.id] = {"status": "ready", "unit_id": unit_id}
                continue
            else:
                continue
            value = {"status": status}
            # A completed/running job can be the reason this intent is
            # blocked (for example a mismatched saved result or origin).
            # Linking its preparation page would reopen it as ready. Failed
            # jobs retain their existing, explicitly selected retry path.
            if (valid_job and intent.status != "pending"
                    and (status != "blocked" or job.status == "failed")):
                value["job_id"] = job.id
            statuses[material.id] = value
    for item in items:
        if item.get("id") in statuses:
            item["automatic_preparation"] = dict(statuses[item["id"]])


def _current_standalone_source(material, child, intent):
    return (material is not None and material.child_id == child.id and material.confirmed is True
            and material.purpose == "notebook" and material.school_day_id is None
            and material.revision == intent.revision)


def failed_source(db, job, child):
    """Return only the still-current source of this failed auto intent."""
    if job.kind != "unit" or job.status != "failed" or job.child_id != child.id:
        return None
    # Check every link before filtering by source; a hidden, stale or
    # foreign second intent still makes the job's origin ambiguous.
    intents = list(db.scalars(select(NotebookAutoIntent).where(
        NotebookAutoIntent.job_id == job.id,
    ).limit(2)))
    if len(intents) != 1:
        return None
    intent = intents[0]
    if intent.family_id != child.family_id or _bound_job_origin(
            intent, job, allowed_status=("queued", "blocked")) is None:
        return None
    material = db.get(Material, intent.material_id)
    if _current_standalone_source(material, child, intent):
        return material.id
    return None


def completed_hold(db, job, child):
    """A saved child link must agree with the current automatic-round card."""
    if job.kind != "unit" or job.status != "completed" or job.child_id != child.id:
        return None
    payload = job.payload if isinstance(job.payload, dict) else {}
    legacy = isinstance(job.idempotency, str) and _legacy_auto_key(job.idempotency)
    # As in the worker, a persisted link is enough to recognize an
    # apparently ordinary job as automatic, even when both markers are gone.
    intents = list(db.scalars(select(NotebookAutoIntent).where(NotebookAutoIntent.job_id == job.id).limit(2)))
    if not intents and "automatic_notebook_intent" not in payload and not legacy:
        return None
    hold = {"material_id": None}
    if len(intents) != 1:
        return hold
    intent = intents[0]
    if intent.family_id != child.family_id or _bound_job_origin(
            intent, job, allowed_status=("queued", "blocked", "completed")) is None:
        return hold
    material = db.get(Material, intent.material_id, options=(load_only(
        Material.child_id, Material.confirmed, Material.purpose, Material.revision, Material.school_day_id,
    ),))
    if not _current_standalone_source(material, child, intent):
        return hold
    item = {"id": material.id, "kind": "material"}
    annotate_plan(db, child, [[item]])
    if item.get("automatic_preparation") == {"status": "ready", "job_id": job.id}:
        return None
    return {"material_id": material.id}


def _legacy_auto_key(value):
    return bool(re.fullmatch(r"[a-f0-9]{32}:notebook-auto:[a-f0-9]{32}:[1-9][0-9]*", value))


def _bound_job_origin(intent, job, *, allowed_status):
    """Match one preloaded auto intent and job without a database query."""
    payload = job.payload if isinstance(job.payload, dict) else {}
    material_id, revision = payload.get("material_id"), payload.get("material_revision")
    marker = payload.get("automatic_notebook_intent")
    marked = "automatic_notebook_intent" in payload
    if (not intent or intent.status not in allowed_status or not payload.get("notebook_practice")
            or not material_id or type(revision) is not int
            or intent.material_id != material_id or intent.revision != revision
            or intent.child_id != job.child_id):
        return None
    if marked and (not isinstance(marker, dict) or set(marker) != {"version", "id"}
                   or type(marker.get("version")) is not int or marker["version"] != 1
                   or not isinstance(marker.get("id"), str)
                   or not re.fullmatch(r"[a-f0-9]{32}", marker["id"]) or marker["id"] != intent.id):
        return None
    if job.idempotency != f"{intent.user_id}:notebook-auto:{intent.material_id}:{intent.revision}":
        return None
    origin = payload.get("completion_origin")
    if (not isinstance(origin, dict) or not isinstance(origin.get("user_id"), str)
            or not isinstance(origin.get("session_id"), str)
            or (origin.get("user_id"), origin.get("session_id"), origin.get("family_id"))
            != (intent.user_id, intent.session_id, intent.family_id)):
        return None
    return origin


def validate_job_origin(db, job):
    """Reject an auto job whose persisted intent names a different sender."""
    payload = job.payload if isinstance(job.payload, dict) else {}
    material_id, revision = payload.get("material_id"), payload.get("material_revision")
    marker = payload.get("automatic_notebook_intent")
    marked = "automatic_notebook_intent" in payload
    # Older automatic jobs predate the explicit marker but used this exact,
    # internal deterministic idempotency-key namespace. A matching manual
    # key is conservatively subject to the same origin check.
    legacy_auto = isinstance(job.idempotency, str) and _legacy_auto_key(job.idempotency)
    linked = list(db.scalars(select(NotebookAutoIntent).where(NotebookAutoIntent.job_id == job.id).limit(2)))
    if len(linked) > 1:
        raise ProviderError("Die Anmeldung für diese Runde ist nicht mehr gültig.")
    intent = linked[0] if linked else None
    if marked and (not isinstance(marker, dict) or set(marker) != {"version", "id"}
                   or type(marker.get("version")) is not int or marker["version"] != 1
                   or not isinstance(marker.get("id"), str)
                   or not re.fullmatch(r"[a-f0-9]{32}", marker["id"])):
        raise ProviderError("Die Anmeldung für diese Runde ist nicht mehr gültig.")
    if not payload.get("notebook_practice") or not material_id or type(revision) is not int:
        if marked or legacy_auto or intent:
            raise ProviderError("Die Anmeldung für diese Runde ist nicht mehr gültig.")
        return
    if not intent:
        if marked or legacy_auto:
            raise ProviderError("Die Anmeldung für diese Runde ist nicht mehr gültig.")
        return
    origin = _bound_job_origin(intent, job, allowed_status=("queued",))
    if origin is None:
        raise ProviderError("Die Anmeldung für diese Runde ist nicht mehr gültig.")
    return origin


def lock_publication_session(db, job):
    """Serialize an auto-round publication with revocation, never the AI call.

    The worker already holds the child lock. Restrict this to a persisted
    automatic intent so older manual notebook jobs retain their contract.
    """
    origin = validate_job_origin(db, job)
    if not origin:
        return
    from .schulbuddy import lock_sender_after_child

    lock_sender_after_child(db, origin["user_id"], origin["session_id"])


def _try_lock_authority(db, intent):
    """Defer a busy account without reserving a job or holding a stale check."""
    from .security import try_lock_sender_after_child

    return try_lock_sender_after_child(db, intent.user_id, intent.session_id)


def _advance(db, intent_id):
    from .materials import JOB_RATE_LIMIT, JOB_RATE_SECONDS, enqueue
    from .notebook_practice import guard
    from .study_authority import validate

    intent = db.get(NotebookAutoIntent, intent_id)
    if not intent:
        return
    # All writers and the standard provider reservation serialize per child.
    db.execute(update(Child).where(Child.id == intent.child_id).values(grade=Child.grade))
    db.refresh(intent)
    child = db.get(Child, intent.child_id, populate_existing=True)
    if not child:
        return
    if intent.status == "queued":
        job = db.get(Job, intent.job_id) if intent.job_id else None
        if (not job or job.child_id != child.id or job.kind != "unit"
                or job.status not in ("queued", "running", "completed")):
            intent.status = "blocked"
            return
        try:
            origin = validate_job_origin(db, job)
        except ProviderError:
            origin = None
        if origin is None:
            intent.status = "blocked"
            return
        if job.status == "completed":
            # A finished transport is not proof that the expected saved round
            # exists. Preserve the receipt and do not reserve a second job if
            # an old or inconsistent result no longer binds this source.
            material = db.get(Material, intent.material_id)
            result = job.result if isinstance(job.result, dict) else {}
            unit_id = result.get("unit_id")
            saved = (_current_standalone_source(material, child, intent)
                and _includes_source(job.payload, material)
                and isinstance(unit_id, str) and bool(db.scalar(
                    select(UnitSource.unit_id).join(LearningUnit, LearningUnit.id == UnitSource.unit_id).where(
                        UnitSource.unit_id == unit_id, UnitSource.material_id == material.id,
                        UnitSource.revision == intent.revision, LearningUnit.child_id == child.id).limit(1))))
            intent.status = "completed" if saved else "blocked"
        return
    if intent.status != "pending":
        return
    if not _try_lock_authority(db, intent):
        return
    authority = {"version": 1, "user_id": intent.user_id, "session_id": intent.session_id, "family_id": intent.family_id}
    validate(db, child, authority)
    material = db.get(Material, intent.material_id, populate_existing=True)
    if (not material or material.child_id != child.id or material.school_day_id is not None
            or material.revision != intent.revision or material.purpose != "notebook"
            or preview(material.subject, material.topic, material.content, material.source_blocks)):
        intent.status = "blocked"
        return
    # A pending intent has no job or reservation yet. Rebind it to the latest
    # parent preference under the child lock; queued work is never rewritten.
    from .subject_round_counts import for_subject

    if (intent.selection or {}).get("notebook_practice", {}).get("question_count") != for_subject(child, material.subject_id, 3):
        refs = [{"id": material.id, "revision": material.revision}]
        intent.selection = selection(db, child, material.id, refs, for_subject(child, material.subject_id, 3))
    payload = {"material_id": material.id, "assignment_id": None, "review_of": None,
               **intent.selection, "automatic_notebook_intent": {"version": 1, "id": intent.id}}
    guard(db, child, payload)
    # An existing round or a failed attempt is evidence, never a reason to
    # silently pay for a second provider call for the same source revision.
    existing_unit = db.scalar(select(UnitSource.unit_id).join(
        LearningUnit, LearningUnit.id == UnitSource.unit_id).where(
        LearningUnit.child_id == child.id, UnitSource.material_id == material.id,
        UnitSource.revision == material.revision).limit(1))
    if existing_unit:
        intent.status = "completed"
        return
    # Jobs may contain this page as a secondary source. Check all the child's
    # retained unit payloads without loading the complete history into memory.
    # A multi-page failure must not silently become another paid auto request.
    previous = False
    for status, job_payload in db.execute(
        select(Job.status, Job.payload).where(Job.child_id == child.id, Job.kind == "unit")
        .execution_options(yield_per=100)
    ):
        if _includes_source(job_payload, material):
            if status in ("queued", "running"):
                return
            previous = True
    if previous:
        intent.status = "blocked"
        return
    if db.scalar(select(Job.id).where(Job.child_id == child.id, Job.status.in_(("queued", "running")))):
        return
    # Read-only advisory check: avoid writing the same exhausted bucket once
    # per worker tick. The atomic limiter in enqueue remains authoritative.
    tick = int(time.time()) // JOB_RATE_SECONDS
    bucket = db.get(RateBucket, f"job:{intent.user_id}:{tick}")
    if bucket and bucket.count >= JOB_RATE_LIMIT:
        return
    principal = Principal(db.get(User, intent.user_id), db.get(Session, intent.session_id))
    result = enqueue(db, principal, child, "unit", payload,
                     "notebook-auto:" + material.id + ":" + str(material.revision), commit=False)
    intent.job_id, intent.status = result["id"], "queued"


def advance_one():
    from .materials import JobRateLimitExceeded

    # The cursor is only a bounded scheduling hint. Each intent is still
    # checked and serialized afresh; wrap around after the last page.
    global _cursor
    with DB() as db:
        query = (select(NotebookAutoIntent.created, NotebookAutoIntent.id)
                 .where(NotebookAutoIntent.status.in_(("pending", "queued")))
                 .order_by(NotebookAutoIntent.created, NotebookAutoIntent.id).limit(100))
        if _cursor is not None:
            created, intent_id = _cursor
            query = query.where(or_(NotebookAutoIntent.created > created,
                                    and_(NotebookAutoIntent.created == created, NotebookAutoIntent.id > intent_id)))
        rows = list(db.execute(query))
        if not rows and _cursor is not None:
            _cursor = None
            return
        _cursor = tuple(rows[-1]) if len(rows) == 100 else None
    for _, intent_id in rows:
        try:
            with DB.begin() as db:
                _advance(db, intent_id)
        except JobRateLimitExceeded:
            # Transaction rolls back before a job/reservation exists. A later
            # window may reserve it once; this is never a provider retry.
            continue
        except (ProviderError, HTTPException, ValueError, TypeError):
            # Reservation and intent update roll back together; never retry a
            # rejected reservation or provider failure automatically.
            with DB.begin() as db:
                intent = db.get(NotebookAutoIntent, intent_id)
                if intent:
                    db.execute(update(Child).where(Child.id == intent.child_id).values(grade=Child.grade))
                    db.refresh(intent)
                    if intent.status == "pending":
                        intent.status = "blocked"


def purge_expired(db, cutoff):
    """Remove terminal receipts after retention; preserve active idempotency."""
    db.execute(delete(NotebookAutoIntent).where(
        NotebookAutoIntent.created < cutoff,
        NotebookAutoIntent.status.in_(("blocked", "completed"))))
