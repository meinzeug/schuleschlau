"""Editorial decisions over existing public media candidates only.

This API does not import metadata, search external providers, or access family
or child data. A human decision is not evidence of a provider's availability.
"""
import hashlib
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import Field, model_validator
from sqlalchemy import func, select, update

from .curriculum_models import CurriculumDocument, CurriculumTopic
from .db import Subject, get_db, now
from .media_explorer_models import MediaCurriculumLink, MediaCurriculumLinkEvent, MediaEditorialReview, MediaResource
from .media_explorer_policy import METADATA_MAX_AGE, public_media_url
from .media_youtube_metadata import curated_query
from .operator_incidents import reauthorize
from .schemas import Strict
from .security import admin, audit, rate_limit

router = APIRouter(tags=["Medienredaktion"])


class EditorialDecision(Strict):
    resource_revision: int = Field(ge=1, strict=True)
    previous_review: int = Field(ge=0, strict=True)
    decision: Literal["approved", "rejected", "blocked"]
    evidence_scope: Literal["metadata", "content"]
    content_kind: Literal["general", "historical_source", "propaganda", "sensitive"]
    min_age: int = Field(ge=0, le=99, strict=True)
    context: str = Field(default="", max_length=2000)
    counterpoint: str = Field(default="", max_length=2000)
    content_reviewed: bool = Field(default=False, strict=True)

    @model_validator(mode="after")
    def validate_decision(self):
        if self.decision == "approved":
            if self.evidence_scope != "content" or not self.content_reviewed:
                raise ValueError("Für eine Freigabe muss der Inhalt tatsächlich geprüft und bestätigt sein.")
            if self.content_kind != "general" and not self.context.strip():
                raise ValueError("Für diese Quelle ist eine altersgerechte Einordnung erforderlich.")
            if self.content_kind in ("propaganda", "sensitive") and not self.counterpoint.strip():
                raise ValueError("Für diesen Inhalt ist eine Gegenperspektive erforderlich.")
        return self


class TopicAssignment(Strict):
    resource_revision: int = Field(ge=1, strict=True)
    topic_digest: str = Field(pattern=r"^[a-f0-9]{64}$")
    min_level: int = Field(ge=1, le=13, strict=True)
    max_level: int = Field(ge=1, le=13, strict=True)


class TopicAssignmentUpdate(TopicAssignment):
    assignment_revision: int = Field(ge=1, le=2147483646, strict=True)


class TopicAssignmentRemoval(Strict):
    resource_revision: int = Field(ge=1, strict=True)
    assignment_revision: int = Field(ge=1, le=2147483646, strict=True)


def _topic_assignment_source(db, topic_id, *, refresh=True):
    """A link may only use an intact, public, grade-bound curriculum source."""
    topic = db.get(CurriculumTopic, topic_id, populate_existing=refresh)
    if topic is None:
        raise HTTPException(404, "Lehrplanthema nicht gefunden.")
    try:
        curated_query(db, topic.id)
    except ValueError:
        raise HTTPException(409, "Der Lehrplanbeleg ist nicht mehr gültig.") from None
    data = topic.data
    grades = data.get("grades")
    if (data.get("grade_kind") not in ("exact", "band") or not isinstance(grades, list)
            or not grades or any(type(grade) is not int or not 1 <= grade <= 13 for grade in grades)):
        raise HTTPException(409, "Für dieses Thema ist keine passende Klassenstufe belegt.")
    return topic, sorted(set(grades))


def _event(db, link, actor_id, action):
    db.add(MediaCurriculumLinkEvent(resource_id=link.resource_id, topic_id=link.topic_id,
        revision=link.revision, actor_id=actor_id, action=action, topic_digest=link.topic_digest,
        min_level=link.min_level, max_level=link.max_level))


def _record_inherited_if_needed(db, link):
    exists = db.scalar(select(MediaCurriculumLinkEvent.id).where(
        MediaCurriculumLinkEvent.resource_id == link.resource_id,
        MediaCurriculumLinkEvent.topic_id == link.topic_id,
        MediaCurriculumLinkEvent.revision == link.revision))
    if exists:
        return
    if link.revision != 1:
        raise HTTPException(409, "Die Zuordnungshistorie ist unvollständig. Bitte administrativ prüfen.")
    # Only an observed pre-migration snapshot, not a claim about who created it
    # or when the original editorial decision was made.
    _event(db, link, None, "inherited")


def _assignment_audit(db, actor, link, action):
    topic_hash = hashlib.sha256(link.topic_id.encode("utf-8")).hexdigest()[:32]
    audit(db, actor, "media.topic_" + action, f"{link.resource_id}:{topic_hash}:{link.revision}")


def _claim_link(db, p, resource_id, topic_id, resource_revision, assignment_revision):
    reauthorize(db, p, lock=True)
    if p.session.user_id != p.user.id:
        raise HTTPException(401, "Bitte erneut anmelden.")
    rate_limit(db, "media-topic:" + p.user.id, 120, 60, commit=False)
    resource_claim = db.execute(update(MediaResource).where(MediaResource.id == resource_id,
        MediaResource.revision == resource_revision).values(revision=MediaResource.revision))
    if resource_claim.rowcount != 1:
        raise HTTPException(409, "Das Medium wurde geändert oder ist nicht mehr vorhanden. Bitte neu laden.")
    link_claim = db.execute(update(MediaCurriculumLink).where(MediaCurriculumLink.resource_id == resource_id,
        MediaCurriculumLink.topic_id == topic_id, MediaCurriculumLink.revision == assignment_revision)
        .values(revision=MediaCurriculumLink.revision))
    if link_claim.rowcount != 1:
        raise HTTPException(409, "Die Zuordnung wurde geändert oder ist nicht mehr vorhanden. Bitte neu laden.")
    return (db.get(MediaResource, resource_id, populate_existing=True),
            db.get(MediaCurriculumLink, (resource_id, topic_id), populate_existing=True))


def _review_data(review):
    if not review:
        return None
    return {key: getattr(review, key) for key in (
        "resource_revision", "review_number", "decision", "evidence_scope", "content_kind",
        "min_age", "context", "counterpoint", "reviewed_at",
    )}


def _resource_data(row, review):
    return {
        "id": row.id, "provider": row.provider, "title": row.title, "channel": row.channel,
        "url": row.url if public_media_url(row.provider, row.provider_id, row.url) else None,
        "available": row.available, "checked_region": row.checked_region,
        "checked_at": row.checked_at, "duration_seconds": row.duration_seconds,
        "revision": row.revision, "review": _review_data(review),
    }


def _latest_review(db, resource_id):
    return db.scalar(select(MediaEditorialReview).where(MediaEditorialReview.resource_id == resource_id)
                     .order_by(MediaEditorialReview.review_number.desc()).limit(1))


@router.get("/admin/media-explorer")
def list_candidates(after: str = Query("", max_length=32), limit: int = Query(30, ge=1, le=50),
                    p=Depends(admin), db=Depends(get_db)):
    # Bounded keyset: no page walks or child-specific data in the shared index.
    rows = list(db.scalars(select(MediaResource).where(MediaResource.id > after)
                           .order_by(MediaResource.id).limit(limit + 1)))
    page = rows[:limit]
    if not page:
        return {"items": [], "next": None}
    ids = [row.id for row in page]
    latest = (select(MediaEditorialReview.resource_id, func.max(MediaEditorialReview.review_number).label("number"))
              .where(MediaEditorialReview.resource_id.in_(ids))
              .group_by(MediaEditorialReview.resource_id).subquery())
    reviews = {row.resource_id: row for row in db.scalars(
        select(MediaEditorialReview).join(latest, (MediaEditorialReview.resource_id == latest.c.resource_id)
                                         & (MediaEditorialReview.review_number == latest.c.number))
    )}
    return {"items": [_resource_data(row, reviews.get(row.id)) for row in page],
            "next": page[-1].id if len(rows) > limit else None}


@router.get("/admin/media-explorer/{resource_id}")
def get_candidate(resource_id: str, p=Depends(admin), db=Depends(get_db)):
    row = db.get(MediaResource, resource_id)
    if not row:
        raise HTTPException(404, "Medium nicht gefunden.")
    return _resource_data(row, _latest_review(db, row.id))


@router.get("/admin/media-explorer/{resource_id}/topics/{topic_id}")
def assignment_preview(resource_id: str, topic_id: str, p=Depends(admin), db=Depends(get_db)):
    """Inspect only public curriculum information; this does not fetch media."""
    resource = db.get(MediaResource, resource_id)
    if resource is None:
        raise HTTPException(404, "Medium nicht gefunden.")
    topic, grades = _topic_assignment_source(db, topic_id)
    document = db.get(CurriculumDocument, topic.document_id)
    if document is None:
        raise HTTPException(409, "Der Lehrplanbeleg ist nicht mehr gültig.")
    existing = db.get(MediaCurriculumLink, (resource_id, topic_id))
    return {"resource_revision": resource.revision, "topic_id": topic.id, "topic_digest": topic.digest,
            "title": topic.title, "subject_id": topic.subject_id, "state_code": topic.state_code,
            "school_form_id": topic.school_form_id, "grades": grades,
            "source": {"title": document.data.get("title"), "edition": document.data.get("edition"),
                       "status": document.data.get("source_status"), "section": topic.data.get("section"),
                       "page": topic.data.get("page")},
            "region_matches": resource.checked_region == topic.state_code[:2],
            "assignment": None if existing is None else {"topic_digest": existing.topic_digest,
                "level_kind": existing.level_kind, "min_level": existing.min_level, "max_level": existing.max_level,
                "active": existing.active, "revision": existing.revision}}


@router.get("/admin/media-explorer/{resource_id}/topics")
def list_assignments(resource_id: str, after: str = Query("", max_length=140),
                     limit: int = Query(30, ge=1, le=50), p=Depends(admin), db=Depends(get_db)):
    """Bounded list of existing public mappings, without any learner lookup."""
    resource = db.get(MediaResource, resource_id)
    if resource is None:
        raise HTTPException(404, "Medium nicht gefunden.")
    rows = list(db.scalars(select(MediaCurriculumLink).where(MediaCurriculumLink.resource_id == resource_id,
        MediaCurriculumLink.topic_id > after).order_by(MediaCurriculumLink.topic_id).limit(limit + 1)))
    page = rows[:limit]
    if not page:
        return {"resource_revision": resource.revision, "items": [], "next": None}
    # Keep the bounded public source rows in the identity map while validating
    # each mapping. This avoids several separate SELECTs per visible card.
    topics = list(db.scalars(select(CurriculumTopic).where(CurriculumTopic.id.in_([row.topic_id for row in page]))))
    documents = list(db.scalars(select(CurriculumDocument).where(
        CurriculumDocument.id.in_([topic.document_id for topic in topics]))))
    subjects = list(db.scalars(select(Subject).where(Subject.id.in_([topic.subject_id for topic in topics]))))
    items = []
    for row in page:
        try:
            topic, grades = _topic_assignment_source(db, row.topic_id, refresh=False)
        except HTTPException:
            topic = None
            grades = []
        source_matches = (topic is not None and row.topic_digest == topic.digest
            and resource.checked_region == topic.state_code[:2] and row.level_kind == "klasse"
            and type(row.min_level) is int and type(row.max_level) is int
            and 1 <= row.min_level <= row.max_level <= 13
            and set(range(row.min_level, row.max_level + 1)).issubset(grades))
        items.append({"topic_id": row.topic_id, "topic_digest": row.topic_digest, "level_kind": row.level_kind,
                      "min_level": row.min_level, "max_level": row.max_level,
                      "active": row.active, "revision": row.revision,
                      "topic_title": topic.title if topic else None,
                      "source_matches": source_matches,
                      "state_code": topic.state_code if topic else None,
                      "school_form_id": topic.school_form_id if topic else None})
    # Keep strong references until validation is finished; the session's
    # identity map otherwise holds weak references to clean ORM instances.
    del topics, documents, subjects
    return {"resource_revision": resource.revision,
            "items": items,
            "next": page[-1].topic_id if len(rows) > limit else None}


@router.post("/admin/media-explorer/{resource_id}/topics/{topic_id}")
def assign_topic(resource_id: str, topic_id: str, data: TopicAssignment, p=Depends(admin), db=Depends(get_db)):
    """Create one immutable curriculum mapping; it never approves a resource."""
    reauthorize(db, p, lock=True)
    if p.session.user_id != p.user.id:
        raise HTTPException(401, "Bitte erneut anmelden.")
    rate_limit(db, "media-topic:" + p.user.id, 120, 60, commit=False)
    # Serialize assignments and editorial decisions in the same resource order.
    claimed = db.execute(update(MediaResource).where(MediaResource.id == resource_id,
        MediaResource.revision == data.resource_revision).values(revision=MediaResource.revision))
    if claimed.rowcount != 1:
        raise HTTPException(409, "Das Medium wurde geändert oder ist nicht mehr vorhanden. Bitte neu laden.")
    resource = db.get(MediaResource, resource_id, populate_existing=True)
    topic_claimed = db.execute(update(CurriculumTopic).where(CurriculumTopic.id == topic_id,
        CurriculumTopic.digest == data.topic_digest).values(digest=CurriculumTopic.digest))
    if topic_claimed.rowcount != 1:
        raise HTTPException(409, "Das Lehrplanthema wurde geändert oder ist nicht mehr vorhanden. Bitte neu laden.")
    topic, grades = _topic_assignment_source(db, topic_id)
    if resource.checked_region != topic.state_code[:2]:
        raise HTTPException(409, "Die geprüfte Medienregion passt nicht zum Lehrplan.")
    if data.min_level > data.max_level or not set(range(data.min_level, data.max_level + 1)).issubset(grades):
        raise HTTPException(422, "Der Klassenbereich muss im Lehrplanbeleg enthalten sein.")
    existing = db.get(MediaCurriculumLink, (resource_id, topic_id))
    if existing:
        if not existing.active:
            raise HTTPException(409, "Die Zuordnung wurde entfernt. Bitte gezielt wiederherstellen.")
        if (existing.topic_digest, existing.level_kind, existing.min_level, existing.max_level) != (
                topic.digest, "klasse", data.min_level, data.max_level):
            raise HTTPException(409, "Für dieses Medium und Thema besteht bereits eine andere Zuordnung.")
        return {"created": False, "topic_id": topic.id, "resource_revision": resource.revision,
                "assignment_revision": existing.revision}
    link = MediaCurriculumLink(resource_id=resource.id, topic_id=topic.id, topic_digest=topic.digest,
                               level_kind="klasse", min_level=data.min_level, max_level=data.max_level,
                               revision=1, active=True)
    db.add(link)
    _event(db, link, p.user.id, "created")
    _assignment_audit(db, p.user.id, link, "assigned")
    db.flush()
    result = {"created": True, "topic_id": topic.id, "resource_revision": resource.revision,
              "assignment_revision": link.revision}
    db.commit()
    return result


@router.post("/admin/media-explorer/{resource_id}/topics/{topic_id}/change")
def change_assignment(resource_id: str, topic_id: str, data: TopicAssignmentUpdate,
                      p=Depends(admin), db=Depends(get_db)):
    """Explicitly change or restore one revision-bound assignment."""
    resource, link = _claim_link(db, p, resource_id, topic_id, data.resource_revision, data.assignment_revision)
    topic_claim = db.execute(update(CurriculumTopic).where(CurriculumTopic.id == topic_id,
        CurriculumTopic.digest == data.topic_digest).values(digest=CurriculumTopic.digest))
    if topic_claim.rowcount != 1:
        raise HTTPException(409, "Das Lehrplanthema wurde geändert oder ist nicht mehr vorhanden. Bitte neu laden.")
    topic, grades = _topic_assignment_source(db, topic_id)
    if resource.checked_region != topic.state_code[:2]:
        raise HTTPException(409, "Die geprüfte Medienregion passt nicht zum Lehrplan.")
    if data.min_level > data.max_level or not set(range(data.min_level, data.max_level + 1)).issubset(grades):
        raise HTTPException(422, "Der Klassenbereich muss im Lehrplanbeleg enthalten sein.")
    if (link.active and link.topic_digest == topic.digest and link.level_kind == "klasse"
            and link.min_level == data.min_level and link.max_level == data.max_level):
        return {"changed": False, "active": True, "assignment_revision": link.revision}
    _record_inherited_if_needed(db, link)
    action = "updated" if link.active else "restored"
    link.active = True
    link.topic_digest = topic.digest
    link.level_kind = "klasse"
    link.min_level = data.min_level
    link.max_level = data.max_level
    link.revision += 1
    _event(db, link, p.user.id, action)
    _assignment_audit(db, p.user.id, link, action)
    db.flush()
    result = {"changed": True, "active": True, "assignment_revision": link.revision}
    db.commit()
    return result


@router.post("/admin/media-explorer/{resource_id}/topics/{topic_id}/remove")
def remove_assignment(resource_id: str, topic_id: str, data: TopicAssignmentRemoval,
                      p=Depends(admin), db=Depends(get_db)):
    """Remove availability immediately, preserving history and version."""
    _, link = _claim_link(db, p, resource_id, topic_id, data.resource_revision, data.assignment_revision)
    if not link.active:
        return {"changed": False, "active": False, "assignment_revision": link.revision}
    _record_inherited_if_needed(db, link)
    link.active = False
    link.revision += 1
    _event(db, link, p.user.id, "removed")
    _assignment_audit(db, p.user.id, link, "removed")
    db.flush()
    result = {"changed": True, "active": False, "assignment_revision": link.revision}
    db.commit()
    return result


@router.get("/admin/media-explorer/{resource_id}/topics/{topic_id}/history")
def assignment_history(resource_id: str, topic_id: str, after: int = Query(0, ge=0),
                       limit: int = Query(30, ge=1, le=50), p=Depends(admin), db=Depends(get_db)):
    link = db.get(MediaCurriculumLink, (resource_id, topic_id))
    if not link:
        raise HTTPException(404, "Zuordnung nicht gefunden.")
    rows = list(db.scalars(select(MediaCurriculumLinkEvent).where(MediaCurriculumLinkEvent.resource_id == resource_id,
        MediaCurriculumLinkEvent.topic_id == topic_id, MediaCurriculumLinkEvent.revision > after)
        .order_by(MediaCurriculumLinkEvent.revision).limit(limit + 1)))
    page = rows[:limit]
    return {"current_revision": link.revision, "active": link.active,
        "items": [{"revision": row.revision, "action": row.action, "actor_id": row.actor_id,
                   "topic_digest": row.topic_digest, "min_level": row.min_level, "max_level": row.max_level,
                   "recorded_at": row.created} for row in page],
        "next": page[-1].revision if len(rows) > limit else None}


@router.post("/admin/media-explorer/{resource_id}/decisions")
def decide(resource_id: str, data: EditorialDecision, p=Depends(admin), db=Depends(get_db)):
    # Lock the same admin identity and session used for authentication. Then
    # serialize all decisions for one resource, including on SQLite where
    # FOR UPDATE is ignored. The revision remains the provider's revision.
    reauthorize(db, p, lock=True)
    if p.session.user_id != p.user.id:
        raise HTTPException(401, "Bitte erneut anmelden.")
    rate_limit(db, "media-editor:" + p.user.id, 120, 60, commit=False)
    claimed = db.execute(update(MediaResource).where(MediaResource.id == resource_id,
        MediaResource.revision == data.resource_revision).values(revision=MediaResource.revision))
    if claimed.rowcount != 1:
        db.rollback()
        raise HTTPException(409, "Das Medium wurde geändert oder ist nicht mehr vorhanden. Bitte neu laden.")
    resource = db.get(MediaResource, resource_id, populate_existing=True)
    current = _latest_review(db, resource_id)
    if (current.review_number if current else 0) != data.previous_review:
        raise HTTPException(409, "Die redaktionelle Prüfung wurde geändert. Bitte neu laden.")
    if data.decision == "approved":
        timestamp = int(now())
        if (not resource.available or not public_media_url(resource.provider, resource.provider_id, resource.url)
                or resource.checked_at > timestamp or timestamp - resource.checked_at >= METADATA_MAX_AGE):
            raise HTTPException(409, "Das Medium ist nicht aktuell verfügbar. Bitte zuerst die Quelle prüfen.")
    row = MediaEditorialReview(resource_id=resource.id, resource_revision=resource.revision,
        review_number=data.previous_review + 1, reviewer_id=p.user.id, decision=data.decision,
        evidence_scope=data.evidence_scope, content_kind=data.content_kind, min_age=data.min_age,
        context=data.context, counterpoint=data.counterpoint)
    db.add(row)
    audit(db, p.user.id, "media.editorial_" + data.decision, resource.id + ":" + str(row.review_number))
    db.flush()
    result = _resource_data(resource, row)
    db.commit()
    return result
