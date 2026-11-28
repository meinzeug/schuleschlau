"""Explicit removal of stored rounds and their derived learning evidence.

Callers acquire all selected Unit locks in ID order before Child. Usage and
budget reservations remain untouched. Restore replay uses the same cleanup.
"""

import hashlib
import json

from sqlalchemy import delete, or_, select

from .db import (
    Activity,
    Attempt,
    Job,
    LanguageProject,
    LearningMemory,
    LearningUnit,
    LocalProcessingFailure,
    Mastery,
    SchoolDay,
    UnitCoaching,
    UnitSource,
    VocabularyReview,
    VocabularyReviewEvent,
)


def word_source_revisions(db, child_id):
    """Exact historical word revisions; never rebind a begun round to an edit."""
    from .db import VocabularyItem

    revisions = {}
    for word in db.execute(select(VocabularyItem.id, VocabularyItem.revision, VocabularyItem.source_revisions,
                                  VocabularyItem.history).where(VocabularyItem.child_id == child_id)):
        for value in [*word.history, {"revision": word.revision, "source_revisions": word.source_revisions}]:
            revisions[(word.id, value.get("revision"))] = {source.get("id") for source in value.get("source_revisions", [])}
    return revisions


def linked_ids(db, child_id, material_ids):
    if not material_ids:
        return []
    selected = set(
        db.scalars(
            select(LearningUnit.id).where(
                LearningUnit.child_id == child_id,
                or_(
                    LearningUnit.material_id.in_(material_ids),
                    LearningUnit.id.in_(select(UnitSource.unit_id).where(UnitSource.material_id.in_(material_ids))),
                ),
            )
        )
    )
    # Older imports/projects/orders can retain an explicit source snapshot but
    # lack UnitSource rows. Match only saved IDs and exact word revisions.
    from .db import Assignment

    source_ids = set(material_ids)
    assignment_ids = {row.id for row in db.execute(select(Assignment.id, Assignment.material_id, Assignment.source_revisions)
                      .where(Assignment.child_id == child_id))
                      if row.material_id in source_ids or any(source.get("id") in source_ids for source in row.source_revisions)}
    selected.update(db.scalars(select(LearningUnit.id).where(LearningUnit.child_id == child_id,
                    LearningUnit.assignment_id.in_(assignment_ids))))
    matched_projects = {project.unit_id for project in db.execute(select(LanguageProject.unit_id, LanguageProject.source_revisions)
                        .where(LanguageProject.child_id == child_id))
                        if any(source.get("id") in source_ids for source in project.source_revisions)}
    selected.update(db.scalars(select(LearningUnit.id).where(LearningUnit.child_id == child_id,
                    LearningUnit.id.in_(matched_projects))))
    words = word_source_revisions(db, child_id)
    for unit in db.scalars(select(LearningUnit).where(LearningUnit.child_id == child_id, LearningUnit.round_kind == "vocabulary")):
        if any(source_ids & words.get((q.get("language", {}).get("vocabulary_item_id"),
                                      q.get("language", {}).get("vocabulary_revision")), set())
               for q in unit.questions if isinstance(q, dict) and isinstance(q.get("language"), dict)):
            selected.add(unit.id)
    # Legacy follow-ups may have only their predecessor/root reference.
    rows = list(
        db.execute(
            select(
                LearningUnit.id, LearningUnit.review_of, LearningUnit.followup_of, LearningUnit.learning_root_id
            ).where(LearningUnit.child_id == child_id)
        )
    )
    while True:
        extra = {row.id for row in rows if any(value in selected for value in row[1:])} - selected
        if not extra:
            return sorted(selected)
        selected.update(extra)


def snapshot(db, ids):
    digest = hashlib.sha256()
    for model, condition in (
        (LearningUnit, LearningUnit.id.in_(ids)),
        (LocalProcessingFailure, LocalProcessingFailure.unit_id.in_(ids)),
        (Attempt, Attempt.unit_id.in_(ids)),
        (Activity, Activity.unit_id.in_(ids)),
        (UnitSource, UnitSource.unit_id.in_(ids)),
        (UnitCoaching, UnitCoaching.unit_id.in_(ids)),
        (LearningMemory, LearningMemory.unit_id.in_(ids)),
    ):
        for row in db.scalars(select(model).where(condition).order_by(*model.__table__.primary_key.columns)):
            values = {c.name: getattr(row, c.name) for c in model.__table__.columns}
            digest.update(json.dumps(values, sort_keys=True, separators=(",", ":")).encode())
            digest.update(b"\n")
    return digest.hexdigest()


def counts(db, ids):
    from sqlalchemy import func

    return {
        "unit_count": len(ids),
        "answer_count": db.scalar(select(func.count()).select_from(Attempt).where(Attempt.unit_id.in_(ids))) or 0,
    }


def references(value, ids):
    if isinstance(value, str):
        return value in ids
    if isinstance(value, dict):
        return any(references(v, ids) for v in value.values())
    if isinstance(value, list):
        return any(references(v, ids) for v in value)
    return False


def _remaining_automatic_rounds(db, day, child, removed_blocks):
    """Reconcile only a still-current explicitly deleted saved auto stage.

    The caller holds the usual Child lock and has verified that no job is
    active. This never rearms a blocked/old preparation or an erasure replay.
    """
    from .providers import ProviderError
    from .school_day import planning_fingerprint
    from .school_preparation import _check_sources, _state
    from .study_path import plan_sources_current

    state = _state(day)
    auto = state.get("auto_rounds")
    if not isinstance(auto, dict) or auto.get("status") != "pending" or state.get("status") != "ready":
        return None
    queue, position = auto.get("blocks"), auto.get("position")
    if (not isinstance(queue, list) or any(not isinstance(value, str) or not value for value in queue)
            or len(set(queue)) != len(queue) or type(position) is not int or not 0 <= position <= len(queue)
            or auto.get("run_id") != state.get("run_id") or not state.get("run_id")
            or not removed_blocks or not removed_blocks <= set(queue)
            or auto.get("source_hash") != (day.learning_plan or {}).get("source_hash")
            or db.scalar(select(Job.id).where(Job.child_id == child.id, Job.status.in_(("queued", "running"))))):
        return None
    try:
        _check_sources(db, day, state)
        if not plan_sources_current(db, day) or planning_fingerprint(db, child) != auto.get("planning"):
            return None
    except ProviderError:
        return None
    remaining = [value for value in queue if value not in removed_blocks]
    new_position = position - sum(value in removed_blocks for value in queue[:position])
    adjusted = {**auto, "blocks": remaining, "position": new_position}
    if new_position == len(remaining):
        adjusted["status"] = "complete"
    return {**state, "auto_rounds": adjusted}


def remove(db, child, ids, *, journal=True, preserve_remaining_auto=False):
    """Remove only selected rounds; preserve other rounds and parent orders."""
    from .assessments import rebuild_mastery
    from .erasure import request

    ids = set(ids)
    if not ids:
        return 0
    from .schulbuddy import purge_units as purge_buddy_units

    purge_buddy_units(db, child.id, ids)
    from .parent_insights import invalidate

    invalidate(db, child.id)
    rows = list(
        db.scalars(
            select(LearningUnit)
            .where(LearningUnit.child_id == child.id, LearningUnit.id.in_(ids))
            .order_by(LearningUnit.id)
        )
    )
    topics = {(u.subject, u.topic) for u in rows}
    reviews = set(db.scalars(select(VocabularyReviewEvent.review_id).join(Attempt).where(Attempt.unit_id.in_(ids))))
    for day in db.scalars(select(SchoolDay).where(SchoolDay.child_id == child.id)):
        from .package_publication import mark_deleted

        mark_deleted(db, day, ids)
        plan = day.learning_plan or {}
        blocks = [b for b in plan.get("blocks", []) if b.get("unit_id") not in ids]
        if blocks != plan.get("blocks", []):
            removed_blocks = {b.get("id") for b in plan.get("blocks", []) if b.get("unit_id") in ids}
            state = (_remaining_automatic_rounds(db, day, child, removed_blocks)
                     if preserve_remaining_auto else None)
            # Do not turn deleted blocks back into pending generation requests.
            day.learning_plan = {**plan, "blocks": blocks}
            day.revision += 1
            if state is not None:
                # Only the explicitly removed round changed: keep the source
                # snapshot and original authority, but align the day revision.
                day.preparation = {**state, "day_revision": day.revision}
    for project in db.scalars(
        select(LanguageProject).where(LanguageProject.child_id == child.id, LanguageProject.unit_id.in_(ids))
    ):
        # Keep the request tombstone and dialog chain. Deleting a project row
        # would cascade to later independent dialog steps and free its key.
        project.unit_id, project.result = None, None
        project.inputs = {"goal": "", "draft": "", "item_ids": [], "grammar_topic": None}
        project.source_revisions, project.item_revisions = [], []
        project.status = "failed"
        project.error = "Die zugehörige Lernrunde wurde gelöscht. Öffne eine andere gespeicherte Runde oder bereite bewusst neu vor."
    # Keep job/idempotency and financial history, erase content-bearing outputs.
    for job in db.scalars(select(Job).where(Job.child_id == child.id)):
        if references(job.payload, ids) or references(job.result, ids):
            job.payload, job.result, job.error = {}, {"deleted": True}, None
    for unit in rows:
        if journal:
            request(db, "unit", unit.id)
        db.delete(unit)
    db.flush()
    # Database SET NULL actions may have changed surviving predecessor/root
    # links. Derived reviews must read those persisted values, not ORM caches.
    db.expire_all()
    for subject, topic in topics:
        db.execute(
            delete(Mastery).where(Mastery.child_id == child.id, Mastery.subject == subject, Mastery.topic == topic)
        )
        rebuild_mastery(db, child, subject, topic)
    for review_id in sorted(reviews):
        row = db.get(VocabularyReview, review_id)
        if row is None:
            continue
        events = list(
            db.scalars(
                select(VocabularyReviewEvent)
                .join(Attempt)
                .where(VocabularyReviewEvent.review_id == review_id)
                .order_by(Attempt.created, Attempt.id)
            )
        )
        if not events:
            db.delete(row)
            continue
        # Rebuild the finite policy from surviving attempts, including daily cap.
        from datetime import date, timedelta

        from .vocabulary_review import INTERVALS

        row.stage, row.last_promoted = 0, None
        for event in events:
            attempt = db.get(Attempt, event.attempt_id)
            independent = attempt.outcome == "correct" and not attempt.assisted
            advanced = independent and row.last_promoted != event.day
            if advanced:
                row.stage = min(len(INTERVALS), row.stage + 1)
                row.last_promoted = event.day
                row.due = (date.fromisoformat(event.day) + timedelta(days=INTERVALS[row.stage - 1])).isoformat()
            elif not independent:
                row.stage = 0
                row.due = (date.fromisoformat(event.day) + timedelta(days=1)).isoformat()
            row.needs_clarification = attempt.outcome == "uncertain"
            event.advanced, event.stage, event.due = advanced, row.stage, row.due
    return len(rows)
