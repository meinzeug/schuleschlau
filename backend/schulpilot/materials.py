import hashlib
import io
import re

from fastapi import APIRouter, Depends, File, Header, HTTPException, UploadFile
from fastapi.responses import Response
from PIL import Image
from sqlalchemy import func, or_, select, update

from . import private_images
from . import schemas as s
from .config import runtime_settings, settings
from .db import (
    Assignment,
    Child,
    Family,
    Installation,
    Job,
    LearningUnit,
    Material,
    MaterialUploadAlias,
    ProviderConfig,
    UnitSource,
    get_db,
    now,
    uid,
)
from .fixtures import FIXTURE_ID, LIVE_FIXTURE_IDS, worksheet
from .image_memory_guard import SYNC_IMAGE_SLOT as _SYNC_PHOTO_SLOT
from .learning import material_data as learning_material_data
from .learning import record
from .photo_isolation import normalize_photo
from .providers import ProviderError, config_for_function, external_allowed, reserve
from .security import authenticated, child_access, lock_session_after_child, rate_limit

# This marker applies only to the per-user job-creation limiter, before a
# job or provider reservation exists. API clients keep the same 429 response.
JOB_RATE_LIMIT = 30
JOB_RATE_SECONDS = 60


class JobRateLimitExceeded(HTTPException):
    pass


router = APIRouter(tags=["Materialien und KI-Aufträge"])
_MAX_SOURCE_IMAGE_PIXELS = 16_000_000
Image.MAX_IMAGE_PIXELS = _MAX_SOURCE_IMAGE_PIXELS


def _stored_image_matches(material, digest):
    # Database paths are not capabilities: reject links, special files,
    # oversized files and traversal before comparing the actual image bytes.
    return private_images.matches_digest(material.path, digest)


def material_data(material):
    value = learning_material_data(material)
    if material.purpose == "exam":
        value.update(vocabulary_preview=None, task_preview=[], confirmed_tasks=[], supports_task_confirmation=False)
    return value


@router.post("/children/{child_id}/materials/synthetic-fixture", status_code=201)
def synthetic_fixture(child_id: str, p=Depends(authenticated), db=Depends(get_db)):
    child = child_access(db, p, child_id, write=p.user.role == "parent")
    if not db.get(Family, child.family_id).synthetic:
        raise HTTPException(403, "Der externe KI-Test ist ausschließlich im synthetischen Testraum verfügbar.")
    try:
        external_allowed(config_for_function(db.get(ProviderConfig, 1), "extract"), image=True, synthetic_fixture=True, db=db)
    except ProviderError as error:
        raise HTTPException(503, str(error)) from None
    rate_limit(db, "fixture:" + p.user.id, 3, 3600)
    directory = settings.data_dir / "uploads"
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    path = uid() + ".jpg"
    destination = directory / path
    destination.write_bytes(worksheet())
    destination.chmod(0o600)
    material = Material(
        child_id=child.id, title="Synthetisches KI-Testblatt: Brüche", path=path, synthetic=True, fixture_id=FIXTURE_ID
    )
    db.add(material)
    record(db, child.id, "material_uploaded", {"synthetic_fixture": FIXTURE_ID})
    try:
        db.commit()
    except Exception:
        destination.unlink(missing_ok=True)
        raise
    return material_data(material)


@router.post("/children/{child_id}/materials", status_code=201)
def upload(
    child_id: str,
    file: UploadFile = File(...),
    school_day_id: str | None = None,
    purpose: str = "notebook",
    idempotency_key: str | None = Header(None),
    p=Depends(authenticated),
    db=Depends(get_db),
    exam_id: str | None = None,
    exam_revision: int | None = None,
):
    if not _SYNC_PHOTO_SLOT.acquire(blocking=False):
        raise HTTPException(503, "Viele Fotos werden gerade verarbeitet. Bitte versuche es gleich noch einmal.",
                            headers={"Retry-After": "2"})
    try:
        return _upload_under_slot(child_id, file, school_day_id, purpose, idempotency_key, p, db, exam_id, exam_revision)
    finally:
        _SYNC_PHOTO_SLOT.release()


def _upload_under_slot(child_id, file, school_day_id, purpose, idempotency_key, p, db, exam_id, exam_revision):
    child = child_access(db, p, child_id, write=p.user.role == "parent")
    if purpose not in ("notebook", "homework", "exam") or (purpose in ("homework", "exam") and school_day_id):
        raise HTTPException(422, "Bitte einen gültigen Fotobereich wählen.")
    if purpose == "exam":
        from .exam_review import preflight_upload_access

        if not exam_id or type(exam_revision) is not int or exam_revision < 1:
            raise HTTPException(422, "Bitte das Foto einer aktuellen schriftlichen Arbeit zuordnen.")
        exam, owner = preflight_upload_access(db, p, exam_id)
        if owner.id != child.id:
            raise HTTPException(404, "Arbeit nicht gefunden.")
    elif exam_id is not None or exam_revision is not None:
        raise HTTPException(422, "Diese Fotozuordnung gehört zu einer schriftlichen Arbeit.")
    if purpose in ("homework", "exam") and not isinstance(idempotency_key, str):
        raise HTTPException(422, "Für dieses Foto wird ein Upload-Schlüssel benötigt.")
    family = db.get(Family, child.family_id)
    if family.synthetic:
        raise HTTPException(
            403,
            "Der synthetische Testraum verwendet nur das mitgelieferte Beispiel. Bitte hier keine echten Kinderfotos hochladen.",
        )
    site = runtime_settings(db)
    if not (site.real_data_approved and site.privacy_evidence):
        raise HTTPException(503, "Materialimport echter Daten ist bis zur dokumentierten Datenschutzfreigabe gesperrt.")
    if idempotency_key is not None and not re.fullmatch(r"[A-Za-z0-9_-]{16,80}", idempotency_key):
        raise HTTPException(422, "Bitte einen gültigen Upload-Schlüssel verwenden.")
    try:
        raw = file.file.read(10 * 1024 * 1024 + 1)
    finally:
        # The decoder receives the bounded byte string, not the multipart
        # spool. Release the duplicate temporary file before starting it.
        file.file.close()
    try:
        if len(raw) > 10 * 1024 * 1024:
            raise HTTPException(413, "Das Bild darf höchstens 10 MB groß sein.")
        output, upload_geometry, warnings = normalize_photo(raw)
    except HTTPException as error:
        code = {413: "photo_too_large", 422: "photo_invalid", 503: "photo_unavailable"}.get(error.status_code)
        if code:
            from .local_processing_failures import record_failure

            receipt = record_failure(db, p, child.id, "upload", code)
            if receipt:
                error.headers = {**(error.headers or {}), "X-Processing-Receipt": receipt}
        raise
    finally:
        # The normalized JPEG and its digest are sufficient for all later
        # authorization, idempotency and persistence checks.
        del raw
    digest = hashlib.sha256(output).hexdigest()
    # One lock per child also serializes replay checks, day state and file ownership.
    db.execute(update(Child).where(Child.id == child.id).values(grade=Child.grade))
    # The bounded decoder can outlive a session or family permission. Serialize
    # with revocation in the established Child -> Session order and discard the
    # pre-decode ORM snapshot before returning a replay or persisting anything.
    lock_session_after_child(db, p.user.id, p.session.id)
    db.expire_all()
    child = child_access(db, p, child_id, write=p.user.role == "parent")
    # Serialize with operator approval changes before saving or returning a replay.
    db.execute(update(Installation).where(Installation.id == 1).values(revision=Installation.revision))
    family = db.get(Family, child.family_id, populate_existing=True)
    site = runtime_settings(db, fresh=True)
    if family.synthetic or not (site.real_data_approved and site.privacy_evidence):
        raise HTTPException(503, "Der Materialimport ist gerade nicht freigegeben.")
    if idempotency_key:
        alias = db.get(MaterialUploadAlias, (child.id, idempotency_key))
        if alias:
            if (alias.image_digest != digest or alias.school_day_id != school_day_id
                    or alias.purpose != purpose):
                raise HTTPException(409, "Dieser Upload-Schlüssel gehört bereits zu einem anderen Foto.")
            existing = db.get(Material, alias.material_id, populate_existing=True)
            if (not existing or existing.child_id != child.id or existing.image_digest != digest
                    or existing.school_day_id != school_day_id or existing.purpose != purpose):
                raise HTTPException(409, "Diese gespeicherte Seite hat sich geändert. Bitte neu laden.")
            if not _stored_image_matches(existing, digest):
                raise HTTPException(409, "Das gespeicherte Foto ist nicht verfügbar. Bitte wähle es erneut aus.")
            return material_data(existing) | {"already_saved": True}
        existing = db.scalar(
            select(Material).where(Material.child_id == child.id, Material.upload_key == idempotency_key)
        )
        if existing:
            if existing.image_digest != digest or existing.school_day_id != school_day_id or existing.purpose != purpose:
                raise HTTPException(409, "Dieser Upload-Schlüssel gehört bereits zu einem anderen Foto.")
            if not _stored_image_matches(existing, digest):
                raise HTTPException(409, "Das gespeicherte Foto ist nicht verfügbar. Bitte wähle es erneut aus.")
            if purpose == "exam":
                from .exam_review import validate_upload

                validate_upload(db, p, child, exam_id, exam_revision, existing=existing)
            return material_data(existing)
    if purpose == "exam":
        from .exam_review import validate_upload

        validate_upload(db, p, child, exam_id, exam_revision)
    rate_limit(db, "upload:" + p.user.id, 30, 3600, commit=False)
    # Modern school-day retries may assign a new key to the exact same image.
    # Reuse only within the same child, day and notebook purpose; similar or
    # differently cropped photos, standalone pages, homework and exams remain
    # separate. Keep every accepted key so subsequent retries stay idempotent.
    if idempotency_key and school_day_id and purpose == "notebook":
        candidates = db.scalars(select(Material).where(
            Material.child_id == child.id, Material.school_day_id == school_day_id,
            Material.purpose == purpose, Material.image_digest == digest,
        ).order_by(Material.created.desc(), Material.id.desc()).limit(10))
        # Old damaged copies must not hide a newer valid replacement. Keep
        # the scan bounded; no source outside this child's day is considered.
        duplicate = next((item for item in candidates if _stored_image_matches(item, digest)), None)
        if duplicate:
            from .school_day import get_day, idle

            day, _ = get_day(db, p, school_day_id, write=True)
            if day.child_id != child.id:
                raise HTTPException(404, "Schultag nicht gefunden.")
            idle(db, child.id)
            if day.stage != "collecting":
                raise HTTPException(409, "Bitte zuerst zum Schritt „Seiten sammeln“ zurückgehen.")
            alias_count = db.scalar(select(func.count()).select_from(MaterialUploadAlias).where(
                MaterialUploadAlias.material_id == duplicate.id))
            if alias_count >= 64:
                raise HTTPException(409, "Dieses Foto ist bereits gespeichert. Bitte die vorhandene Seite öffnen.")
            db.add(MaterialUploadAlias(child_id=child.id, upload_key=idempotency_key,
                material_id=duplicate.id, image_digest=digest, school_day_id=school_day_id, purpose=purpose))
            db.commit()
            return material_data(duplicate) | {"already_saved": True}
    page_number = None
    if school_day_id:
        from .school_day import append_page

        _, page_number = append_page(db, p, child, school_day_id)
    duplicate = db.scalar(
        select(Material.id).where(
            Material.child_id == child.id, Material.school_day_id == school_day_id, Material.image_digest == digest
        )
    )
    if duplicate:
        warnings.append(
            "Ein identisches Foto ist bereits gespeichert. Bitte prüfen und eine doppelte Seite gegebenenfalls entfernen."
        )
    directory = settings.data_dir / "uploads"
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    path = uid() + ".jpg"
    destination = directory / path
    material = Material(
        purpose=purpose,
        child_id=child.id,
        school_day_id=school_day_id,
        page_number=page_number,
        upload_key=idempotency_key,
        image_digest=digest,
        quality_warnings=warnings,
        title=f"Heftseite {page_number}" if page_number else "Unterrichtsmaterial",
        path=path,
        synthetic=False,
    )
    try:
        destination.write_bytes(output)
        destination.chmod(0o600)
        db.add(material)
        db.flush()
        from .source_lineage import PREPROCESS_VERSION
        from .source_lineage_models import SourceImageReceipt

        db.add(SourceImageReceipt(material_id=material.id, image_digest=digest, geometry=upload_geometry,
                                  normalization_version=PREPROCESS_VERSION))
        if purpose == "exam":
            from .exam_review import attach_uploaded

            db.flush()
            attach_uploaded(db, p, child, material, exam_id, exam_revision)
        record(db, child.id, "material_uploaded")
        db.commit()
    except Exception:
        destination.unlink(missing_ok=True)
        raise
    return material_data(material)


def get_material(db, p, material_id, write=False):
    material = db.get(Material, material_id)
    if not material:
        raise HTTPException(404, "Material nicht gefunden.")
    child = child_access(db, p, material.child_id, write=write and p.user.role == "parent")
    if write:
        db.execute(update(Child).where(Child.id == child.id).values(grade=Child.grade))
        material = db.get(Material, material_id, populate_existing=True)
        if not material:
            raise HTTPException(404, "Material nicht gefunden.")
    return material, child


def image_source_snapshot(material, child):
    return (material.id, child.id, child.family_id, material.path, material.revision, material.image_digest)


def check_material_image_bytes(data, snapshot):
    digest = snapshot[-1]
    if digest is not None and (not isinstance(digest, str) or not re.fullmatch(r"[a-f0-9]{64}", digest)
                               or hashlib.sha256(data).hexdigest() != digest):
        raise HTTPException(409, "Das Heftfoto wurde geändert. Bitte die aktuelle Seite öffnen.")


def release_material_image(db, user_id, session_id, snapshot, *, block_index=None, region=None, block_id=None):
    """Revalidate after image IO; serialize only the final delivery decision."""
    from sqlalchemy.exc import OperationalError

    from .db import Session, User
    from .security import Principal

    material_id, child_id, family_id, path, revision, digest = snapshot
    db.rollback()  # Discard the authorization snapshot held during filesystem IO.
    if db.bind.dialect.name == "sqlite":
        db.execute(update(User).where(User.id == user_id).values(display_name=User.display_name))
    elif db.bind.dialect.name != "postgresql":
        raise RuntimeError("Image authorization requires PostgreSQL or SQLite")

    def read_locked(statement):
        if db.bind.dialect.name == "postgresql":
            statement = statement.with_for_update(read=True, nowait=True)
        try:
            return db.scalar(statement.execution_options(populate_existing=True))
        except OperationalError as error:
            if getattr(error.orig, "sqlstate", None) != "55P03":
                raise
            db.rollback()
            raise HTTPException(409, "Die Seite wird gerade geändert. Bitte versuche es erneut.") from None

    # Shared locks prevent writes, deletion and revocation but let several
    # notebook thumbnails from the same session load concurrently.
    user = read_locked(select(User).where(User.id == user_id))
    session = read_locked(select(Session).where(Session.id == session_id))
    if (not user or user.disabled or not user.verified or not session or session.user_id != user_id
            or session.revoked or session.expires <= now() or now() - session.seen > 7 * 86400):
        raise HTTPException(401, "Bitte erneut anmelden.")
    child = read_locked(select(Child).where(Child.id == child_id, Child.family_id == family_id))
    current = read_locked(select(Material).where(Material.id == material_id, Material.child_id == child_id))
    family = read_locked(select(Family).where(Family.id == family_id))
    if not child or not current or not family:
        raise HTTPException(404, "Material nicht gefunden.")
    child_access(db, Principal(user, session), child_id)
    if not current or (current.child_id, current.path, current.revision, current.image_digest) != (child_id, path, revision, digest):
        raise HTTPException(409, "Die Heftseite wurde geändert. Bitte die aktuelle Seite öffnen.")
    if block_index is not None:
        blocks = material_data(current)["source_blocks"]
        if not 0 <= block_index < min(len(blocks), 80) or blocks[block_index].get("image_region") != region:
            raise HTTPException(409, "Die Abbildung wurde geändert. Bitte die aktuelle Seite öffnen.")
    if block_id is not None:
        from .source_lineage import block_data

        if not any(item["block_id"] == block_id and item["block_index"] == block_index for item in block_data(current)):
            raise HTTPException(409, "Der Quellenabschnitt wurde geändert. Bitte die aktuelle Seite öffnen.")
    # Release locks before transmitting bytes to a potentially slow client.
    db.commit()


@router.get("/materials/{material_id}/image")
def image(material_id: str, p=Depends(authenticated), db=Depends(get_db)):
    user_id, session_id = p.user.id, p.session.id
    material, child = get_material(db, p, material_id)
    if not material.path:
        raise HTTPException(404, "Dieses synthetische Beispiel hat keinen Foto-Upload.")
    from .private_images import read

    snapshot = image_source_snapshot(material, child)
    data = read(material.path)
    if data is None:
        raise HTTPException(404, "Bild nicht mehr vorhanden.")
    check_material_image_bytes(data, snapshot)
    release_material_image(db, user_id, session_id, snapshot)
    return Response(data, media_type="image/jpeg",
        headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})


def visual_review_data(db, material):
    from .source_lineage import digest
    from .source_lineage_models import VisualObservationReview

    fingerprint = digest(material.visual_observations or [])
    rows = db.scalars(select(VisualObservationReview).where(
        VisualObservationReview.material_id == material.id,
        VisualObservationReview.source_revision == material.revision,
        VisualObservationReview.image_digest == material.image_digest,
        VisualObservationReview.observations_digest == fingerprint,
    ).order_by(VisualObservationReview.observation_index, VisualObservationReview.version.desc()))
    latest = {}
    for row in rows:
        latest.setdefault(row.observation_index, row)
    return {"image_digest": material.image_digest, "visual_observations_digest": fingerprint,
            "visual_observation_reviews": [
                {"index": row.observation_index, "decision": row.decision,
                 "observation": row.observation, "review_version": row.version, "reviewed_at": row.created}
                for row in latest.values()]}


@router.put("/materials/{material_id}/visual-observations/{index}/review")
def review_visual_observation(material_id: str, index: int, data: s.VisualObservationReviewInput,
                              p=Depends(authenticated), db=Depends(get_db)):
    from .db import Session, User
    from .security import audit
    from .source_lineage import digest
    from .source_lineage_models import VisualObservationReview

    if p.user.role != "parent":
        raise HTTPException(403, "Bildhinweise können nur Eltern prüfen.")
    session_id, user_id = p.session.id, p.user.id
    material, child = get_material(db, p, material_id, write=True)
    child_id = child.id
    # A status change or logout must not commit between the parent check and
    # the revision-bound confirmation of this child's provisional drawing.
    # Do not wait for User/Session while holding Child: the existing guard
    # uses the established User SHARE NOWAIT -> Session order.
    from .schulbuddy import lock_sender_after_child

    lock_sender_after_child(db, user_id, session_id)
    db.expire_all()
    session = db.get(Session, session_id, populate_existing=True)
    user = db.get(User, user_id, populate_existing=True)
    if (not session or session.user_id != user_id or session.revoked or session.expires <= now()
            or now() - session.seen > 7 * 86400 or not user or user.disabled or not user.verified
            or user.role != "parent"):
        raise HTTPException(401, "Bitte erneut anmelden.")
    child = child_access(db, p, child_id, write=True)
    material = db.scalar(select(Material).where(Material.id == material_id).with_for_update())
    if not material or material.child_id != child.id:
        raise HTTPException(404, "Heftseite nicht mehr vorhanden.")
    db.expire_all()
    session = db.get(Session, session_id, populate_existing=True)
    user = db.get(User, user_id, populate_existing=True)
    if (not session or session.user_id != user_id or session.revoked or session.expires <= now()
            or now() - session.seen > 7 * 86400 or not user or user.disabled or not user.verified
            or user.role != "parent"):
        raise HTTPException(401, "Bitte erneut anmelden.")
    child_access(db, p, child_id, write=True)
    if material.synthetic or material.fixture_id:
        raise HTTPException(403, "Feste Testseiten erlauben keine freien Bildbefunde.")
    if material.status not in ("review", "confirmed"):
        raise HTTPException(409, "Bitte zuerst die Materialerkennung abschließen.")
    if not material.image_digest:
        raise HTTPException(409, "Das ursprüngliche Foto ist nicht eindeutig zugeordnet.")
    originals = material.visual_observations or []
    fingerprint = digest(originals)
    if (material.revision != data.revision or material.image_digest != data.image_digest
            or fingerprint != data.observations_digest):
        raise HTTPException(409, "Die Seite oder ihre Bildbefunde haben sich geändert. Bitte neu laden.")
    if index < 0 or index >= len(originals):
        raise HTTPException(404, "Bildbefund nicht gefunden.")
    value = data.observation.model_dump(mode="json")
    if value.get("image_region") != originals[index].get("image_region"):
        raise HTTPException(422, "Der Bildausschnitt gehört zum ursprünglichen Foto und kann hier nicht geändert werden.")
    original = s.SourceVisualObservation.model_validate(originals[index]).model_dump(mode="json")
    if data.decision == "confirmed" and value != original:
        raise HTTPException(422, "Eine Änderung bitte als Korrektur kennzeichnen.")
    row = db.scalar(select(VisualObservationReview).where(
        VisualObservationReview.material_id == material.id,
        VisualObservationReview.source_revision == material.revision,
        VisualObservationReview.observations_digest == fingerprint,
        VisualObservationReview.observation_index == index,
    ).order_by(VisualObservationReview.version.desc()).limit(1).with_for_update())
    if row and row.image_digest != material.image_digest:
        raise HTTPException(409, "Das Foto hat sich geändert. Bitte die Seite neu laden.")
    current = row.version if row else 0
    if data.review_version != current:
        if row and data.review_version == current - 1 and row.decision == data.decision and row.observation == value:
            return material_view(material_id, p, db)
        raise HTTPException(409, "Dieser Bildbefund wurde inzwischen geprüft. Bitte neu laden.")
    row = VisualObservationReview(material_id=material.id, child_id=child.id,
        source_revision=material.revision, image_digest=material.image_digest,
        observations_digest=fingerprint, observation_index=index, version=current + 1,
        actor_id=p.user.id, decision=data.decision, observation=value)
    db.add(row)
    audit(db, p.user.id, "material.visual_observation_review", material.id)
    db.commit()
    return material_view(material_id, p, db)


@router.get("/materials/{material_id}")
def material_view(material_id: str, p=Depends(authenticated), db=Depends(get_db)):
    from .material_tasks import duplicate_sources

    material, _ = get_material(db, p, material_id)
    extraction = db.scalar(select(Job).where(Job.child_id == material.child_id, Job.kind == "extract",
        Job.payload["material_id"].as_string() == material.id).order_by(Job.created.desc(), Job.id.desc()).limit(1))
    linked_exam = None
    if material.purpose == "exam":
        from .exam_review_models import ExamReviewPage
        linked_exam = db.scalar(select(ExamReviewPage.exam_id).where(ExamReviewPage.material_id == material.id))
    from .material_review import public_status
    from .source_lineage import block_data, learning_source
    from .subject_round_counts import for_subject

    child = db.get(Child, material.child_id)
    count = for_subject(child, material.subject_id, None) if material.purpose == "notebook" else None
    return material_data(material) | visual_review_data(db, material) | {"round_question_count": count, "material_review": public_status(db, material), "source_learning": learning_source(db, material), "source_block_refs": block_data(material), "supports_source_history": True} | ({"exam_id": linked_exam} if material.purpose == "exam" else {}) | {"duplicate_candidates": duplicate_sources(db, material),
        "has_image": bool(material.path), "fixed_example": bool(material.fixture_id),
        "processing_job": ({"id": extraction.id, "kind": extraction.kind, "status": extraction.status,
                            "error": extraction.error, "error_code": extraction.error_code} if extraction else None)}


@router.get("/materials/{material_id}/revisions")
def source_history(material_id: str, offset: int = 0, p=Depends(authenticated), db=Depends(get_db)):
    from .source_lineage_models import SourceRevision
    material, _ = get_material(db, p, material_id)
    if not 0 <= offset <= 100000:
        raise HTTPException(422, "Bitte eine gültige Quellenposition verwenden.")
    rows = list(db.scalars(select(SourceRevision).where(SourceRevision.material_id == material.id,
        SourceRevision.child_id == material.child_id).order_by(SourceRevision.sequence.desc()).offset(offset).limit(21)))
    return {"items": [{"id": row.id, "revision": row.revision, "sequence": row.sequence, "digest": row.digest,
        "cause": row.cause, "created": row.created} for row in rows[:20]],
        "next_offset": offset + 20 if len(rows) > 20 else None}


@router.get("/materials/{material_id}/revisions/{snapshot_id}")
def source_history_item(material_id: str, snapshot_id: str, p=Depends(authenticated), db=Depends(get_db)):
    from .source_lineage import snapshot_data
    from .source_lineage_models import SourceRevision
    material, _ = get_material(db, p, material_id)
    row = db.get(SourceRevision, snapshot_id)
    if not row or row.material_id != material.id or row.child_id != material.child_id:
        raise HTTPException(404, "Quellenfassung nicht gefunden.")
    return snapshot_data(row)


@router.get("/materials/{material_id}/figures/{block_index}")
@router.get("/materials/{material_id}/regions/{block_index}")
def source_figure(material_id: str, block_index: int, revision: int,
                  p=Depends(authenticated), db=Depends(get_db)):
    return render_source_figure(material_id, block_index, revision, p, db)


def render_source_figure(material_id, block_index, revision, p, db, *, block_id=None):
    user_id, session_id = p.user.id, p.session.id
    material, child = get_material(db, p, material_id)
    if material.revision != revision:
        raise HTTPException(409, "Die Heftseite wurde geändert. Bitte die aktuelle Seite öffnen.")
    blocks = material_data(material)["source_blocks"]
    if not 0 <= block_index < min(len(blocks), 80) or not material.path:
        raise HTTPException(404, "Die Abbildung ist nicht mehr verfügbar.")
    region = blocks[block_index].get("image_region")
    if not region:
        raise HTTPException(404, "Diesen Abschnitt findest du im vollständigen Heftfoto.")
    snapshot = image_source_snapshot(material, child)
    from .private_images import read

    # Decoding a large source region in the API can temporarily allocate far
    # more than the JPEG size. Share the synchronous upload slot so requests
    # cannot overlap the synchronous upload work or another crop in this API
    # process. Multipart parsing occurs earlier and has its own intake limit.
    # Never wait while holding a request thread or expose another family's data.
    if not _SYNC_PHOTO_SLOT.acquire(blocking=False):
        raise HTTPException(503, "Die Abbildung ist gerade beschäftigt. Bitte versuche es gleich noch einmal.",
                            headers={"Retry-After": "2", "Cache-Control": "no-store"})
    try:
        data = read(material.path)
        if data is None:
            raise HTTPException(404, "Das Heftfoto ist nicht mehr verfügbar.")
        check_material_image_bytes(data, snapshot)
        try:
            with Image.open(io.BytesIO(data)) as original:
                # Old or damaged stored sources did not necessarily pass the
                # current decoder. Refuse oversize before Pillow loads pixels.
                if original.width * original.height > _MAX_SOURCE_IMAGE_PIXELS:
                    raise HTTPException(422, "Bitte die Abbildung im vollständigen Heftfoto ansehen.")
                # A small margin protects labels against approximate OCR bounds.
                bounds = (max(0, region["left"] - 12), max(0, region["top"] - 12),
                          min(1000, region["right"] + 12), min(1000, region["bottom"] + 12))
                box = (bounds[0] * original.width // 1000, bounds[1] * original.height // 1000,
                       (bounds[2] * original.width + 999) // 1000, (bounds[3] * original.height + 999) // 1000)
                crop = original.crop(box).convert("RGB")
                crop.thumbnail((1600, 2000))
                output = io.BytesIO()
                crop.save(output, format="JPEG", quality=92)
        except (OSError, ValueError, Image.DecompressionBombError, Image.DecompressionBombWarning):
            raise HTTPException(422, "Bitte die Abbildung im vollständigen Heftfoto ansehen.") from None
        # Derived on demand from authenticated original pixels; no disk copy,
        # provider call, progress write, or public image cache.
        release_material_image(db, user_id, session_id, snapshot, block_index=block_index, region=region, block_id=block_id)
        return Response(output.getvalue(), media_type="image/jpeg",
            headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})
    finally:
        _SYNC_PHOTO_SLOT.release()


@router.get("/materials/{material_id}/source-blocks/{block_id}/image")
def source_block_image(material_id: str, block_id: str, revision: int,
                       p=Depends(authenticated), db=Depends(get_db)):
    from .source_lineage import block_data
    material, _ = get_material(db, p, material_id)
    if material.revision != revision:
        raise HTTPException(409, "Die Quellenfassung wurde geändert. Bitte die aktuelle Seite öffnen.")
    block = next((row for row in block_data(material) if row["block_id"] == block_id), None)
    if not block:
        raise HTTPException(404, "Quellenabschnitt nicht gefunden.")
    return render_source_figure(material_id, block["block_index"], revision, p, db, block_id=block_id)


@router.post("/materials/{material_id}/task-preview")
def task_preview(material_id: str, data: s.MaterialConfirm, p=Depends(authenticated), db=Depends(get_db)):
    from .material_tasks import duplicate_sources, preview

    material, _ = get_material(db, p, material_id)
    if data.revision is not None and data.revision != material.revision:
        raise HTTPException(409, "Die Seite wurde geändert. Bitte die aktuelle Seite neu laden.")
    if material.purpose == "exam":
        return {"items": [], "duplicates": []}
    return {"items": preview(data.content, data.homework, material.task_decisions), "duplicates": duplicate_sources(db, material)}


@router.put("/materials/{material_id}/confirm")
def confirm(material_id: str, data: s.MaterialConfirm, p=Depends(authenticated), db=Depends(get_db)):
    from . import material_tasks, material_vocabulary

    user_id, session_id = p.user.id, p.session.id
    material, child = get_material(db, p, material_id)
    child_access(db, p, child.id, write=p.user.role == "parent")
    if p.user.role == "child":
        raise HTTPException(403, "Die Überprüfung dieser Seite übernehmen deine Eltern.")
    locked_units = lock_material_units(db, child.id, material_id)
    db.execute(update(Child).where(Child.id == child.id).values(grade=Child.grade))
    # The Unit/Child locks may have blocked while the parent session or family
    # membership was revoked. Revalidate under the same Unit -> Child ->
    # nonblocking Session order as material deletion before any source write.
    db.expire_all()
    # Confirmation can create an auto intent or vocabulary import with User
    # and Session foreign keys. Use the existing NOWAIT User -> Session
    # guard before either FK is inserted; never wait backwards on User.
    from .schulbuddy import lock_sender_after_child

    lock_sender_after_child(db, user_id, session_id)
    if p.user.role != "parent":
        raise HTTPException(403, "Die Überprüfung dieser Seite übernehmen deine Eltern.")
    material = db.get(Material, material_id, populate_existing=True)
    if not material:
        raise HTTPException(404, "Heftseite nicht mehr vorhanden.")
    child = child_access(db, p, material.child_id, write=True)
    # A unit publisher may have held Child while the initial ordered Unit
    # query ran. It can commit a newly linked round before we acquire Child;
    # never touch that new Unit after Child (which reverses the lock order).
    # Abort and let an explicit retry lock the complete set in stable order.
    current_units = set(db.scalars(material_unit_query(child.id, material_id)))
    if not current_units.issubset(locked_units):
        raise HTTPException(409, "Zu dieser Seite ist eine neue Runde hinzugekommen. Bitte die Seite erneut öffnen.")
    if material.purpose == "exam" and (data.task_decisions or data.vocabulary):
        raise HTTPException(422, "Aus einer korrigierten Arbeit werden keine Hausaufgaben oder Wörter übernommen.")
    from .extraction import canonical_subject

    # Normalize only a known catalogue alias; the confirmed transcript and
    # unrecognized family-specific subject names are retained verbatim.
    data = data.model_copy(update={"subject": canonical_subject(data.subject)})
    confirmation_digest = material_tasks.fingerprint(data.model_dump(mode="json", exclude={"revision"}))
    if (material.confirmed and material.confirmation_digest == confirmation_digest
            and all(getattr(data, key) == getattr(material, key) for key in ("subject", "topic", "content", "homework"))):
        from .source_lineage import digest as source_digest
        from .source_lineage import save_snapshot, source_snapshot

        # An explicit replay can record the already supplied reading consent
        # for a legacy page; it never changes text, revision or assessments.
        from .source_lineage_models import SourceRevision

        current = source_snapshot(material)
        existing_confirmation = db.scalar(select(SourceRevision).where(
            SourceRevision.material_id == material.id, SourceRevision.revision == material.revision,
            SourceRevision.cause == "confirmation").order_by(SourceRevision.sequence.desc()).limit(1))
        if not (existing_confirmation and existing_confirmation.snapshot == current
                and existing_confirmation.receipt.get("reading_resolution") == "explicit_user_confirmation"
                and existing_confirmation.receipt.get("confirmed_literal_digest") == source_digest(current)):
            save_snapshot(db, material, "confirmation", {"version": 1,
                "origin": "explicit_transcript_confirmation", "factual_validation": "not_assessed",
                "reading_resolution": "explicit_user_confirmation", "confirmed_literal_digest": source_digest(current)})
            db.commit()
        return material_data(material)
    if data.revision is not None and data.revision != material.revision:
        # A lost response can be replayed without another source/item revision.
        if (data.vocabulary and data.vocabulary.revision == data.revision and material.confirmed
                and material.revision == data.revision + 1
                and all(getattr(data, k) == getattr(material, k) for k in ("subject", "topic", "content", "homework"))):
            word_data = data.vocabulary.model_copy(update={"revision": material.revision})
            result = material_vocabulary.transfer(db, p, child, material, word_data)
            db.commit()
            return material_data(material) | {"vocabulary_transfer": result}
        raise HTTPException(409, "Diese Heftseite wurde inzwischen geändert. Bitte die aktuelle Seite neu laden.")
    if data.vocabulary and data.vocabulary.revision != material.revision:
        raise HTTPException(409, "Die Wortpaare gehören zu einer anderen Seitenrevision.")
    if p.user.role == "child" and material.confirmed:
        raise HTTPException(
            403,
            "Bereits bestätigten Lernstoff und notierte Hausaufgaben passen deine Eltern an. Du kannst eine Änderung im Familienbereich vorschlagen.",
        )
    if material.status not in ("review", "confirmed"):
        raise HTTPException(409, "Bitte zuerst die Materialerkennung abschließen.")
    if material.fixture_id:
        if any(getattr(data, k) != getattr(material, k) for k in ("subject", "topic", "content", "homework")):
            raise HTTPException(
                422,
                "Das feste KI-Testblatt erlaubt keine freien Texteingaben. Bitte den erkannten Beispielstoff bestätigen oder den Test abbrechen.",
            )
    elif material.synthetic:
        from .synthetic import CONTENT

        if data.subject != "Mathematik" or data.topic != "Brüche" or data.content != CONTENT or data.homework:
            raise HTTPException(
                422,
                "Das synthetische Beispiel hat einen festen Beispieltext ohne notierte Hausaufgaben. Freie Eingaben sind hier nicht als KI-Demo auswertbar.",
            )
    from .source_lineage import invalidate_dependents, save_snapshot

    previous_revision = material.revision
    before_source = save_snapshot(db, material, "before_confirmation")
    source_changed = material.confirmed and any(getattr(data, k) != getattr(material, k) for k in ("subject", "topic", "content", "homework"))
    if data.content != material.content:
        from .source_lineage import REVIEW_MARKS_AFTER_EDIT, blocks_after_text_edit

        # Preserve still-exact marks, never silently promote a changed or
        # detached student answer/correction into an unmarked learning source.
        material.source_blocks, quarantined = blocks_after_text_edit(material, data.content)
        if quarantined:
            warnings = material.uncertainties
            # Older malformed JSON must not crash confirmation or erase the
            # fact that its previous reading warnings are unknown.
            malformed = not isinstance(warnings, list) or any(not isinstance(w, str) or not w.strip() for w in warnings)
            safe_warnings = [w for w in warnings if isinstance(w, str) and w.strip()] if isinstance(warnings, list) else []
            if malformed:
                safe_warnings.append("Frühere Lesehinweise konnten nicht vollständig übernommen werden.")
            if REVIEW_MARKS_AFTER_EDIT not in safe_warnings:
                safe_warnings.append(REVIEW_MARKS_AFTER_EDIT)
            material.uncertainties = safe_warnings
        elif isinstance(material.uncertainties, list) and REVIEW_MARKS_AFTER_EDIT in material.uncertainties:
            # Exact restoration is the only automatic way out of the
            # quarantine; the original marks then match the literal text.
            material.uncertainties = [w for w in material.uncertainties if w != REVIEW_MARKS_AFTER_EDIT]
    for key in ("subject", "topic", "content", "homework"):
        setattr(material, key, getattr(data, key))
    # Transcription confirmation is not a subject-quality certificate. Keep
    # unresolved OCR warnings in sources and subsequent generator payloads.
    material.revision += 1
    material.confirmed = True
    material.confirmation_digest = confirmation_digest
    material.status = "confirmed"
    from .source_lineage import digest as source_digest
    from .source_lineage import source_snapshot

    save_snapshot(db, material, "confirmation", {"version": 1, "origin": "explicit_transcript_confirmation",
        "previous_snapshot_id": before_source.id if before_source else None,
        "factual_validation": "not_assessed", "reading_resolution": "explicit_user_confirmation",
        "confirmed_literal_digest": source_digest(source_snapshot(material))})
    if source_changed:
        invalidate_dependents(db, material, previous_revision)
    if source_changed:
        from .learning_controller import observe

        db.flush()
        units = list(db.scalars(select(LearningUnit).where(LearningUnit.child_id == child.id,
            (LearningUnit.material_id == material.id) | LearningUnit.id.in_(
                select(UnitSource.unit_id).where(UnitSource.material_id == material.id))).order_by(LearningUnit.id)))
        for unit in units:
            observe(db, unit, "material_revised", "source:" + material.id + ":" + str(material.revision),
                ["material:" + material.id + ":" + str(material.revision)])
    tasks = ({"added": 0, "duplicates": 0, "unplanned": 0} if material.purpose == "exam" else
             material_tasks.apply_decisions(db, material, child, data.task_decisions, source_changed=source_changed))
    material.task_decisions = [row.model_dump(mode="json") for row in data.task_decisions]
    record(
        db,
        material.child_id,
        "material_confirmed",
        {"subject": material.subject, "topic": material.topic, "homework_count": len(data.homework)},
    )
    words = None
    if data.vocabulary and (data.vocabulary.selections is not None or material_vocabulary.preview(material.subject, material.topic, material.content, material.source_blocks)):
        words = material_vocabulary.transfer(db, p, child, material,
            data.vocabulary.model_copy(update={"revision": material.revision}))
    from .notebook_auto import arm

    if not data.vocabulary:
        arm(db, child, material, {"version": 1, "user_id": p.user.id, "session_id": p.session.id, "family_id": child.family_id})
    db.commit()
    return material_data(material) | {"task_transfer": tasks} | ({"vocabulary_transfer": words} if words is not None else {})


@router.get("/materials/{material_id}/vocabulary")
def material_words_status(material_id: str, p=Depends(authenticated), db=Depends(get_db)):
    from .material_vocabulary import source_status

    material, _ = get_material(db, p, material_id)
    if material.purpose == "exam":
        return {"confirmed_words": 0, "review_words": 0, "unpaired_lines": 0, "imports": []}
    return source_status(db, material)


@router.post("/materials/{material_id}/vocabulary-preview")
def material_words_preview(material_id: str, data: s.MaterialVocabularyPreview,
                           p=Depends(authenticated), db=Depends(get_db)):
    from .material_vocabulary import preview

    material, _ = get_material(db, p, material_id)
    return {"preview": None if material.purpose == "exam" else preview(data.subject, data.topic, data.content)}


@router.post("/materials/{material_id}/vocabulary")
def material_words(material_id: str, data: s.MaterialWords, p=Depends(authenticated), db=Depends(get_db)):
    from .material_vocabulary import transfer

    material, child = get_material(db, p, material_id, True)
    db.execute(update(Child).where(Child.id == child.id).values(grade=Child.grade))
    material = db.get(Material, material_id, populate_existing=True)
    if not material:
        raise HTTPException(404, "Heftseite nicht mehr vorhanden.")
    if material.purpose == "exam":
        raise HTTPException(409, "Die alte Antwort aus einer Arbeit ist keine bestätigte Vokabelquelle.")
    result = transfer(db, p, child, material, data)
    db.commit()
    return result


@router.delete("/materials/{material_id}")
def delete_material(material_id: str, p=Depends(authenticated), db=Depends(get_db)):
    user_id, session_id = p.user.id, p.session.id
    material, child = get_material(db, p, material_id)
    if p.user.role == "child" and material.school_day_id and not material.confirmed:
        # The same day/source/preparation checks apply from either UI entry.
        from .school_day import remove_page

        return remove_page(material.school_day_id, material.id, p=p, db=db)
    from .erasure import journal_write_lock

    with journal_write_lock():
        material, child = get_material(db, p, material_id)
        if p.user.role == "child" and material.school_day_id and not material.confirmed:
            raise HTTPException(409, "Die Seite wurde inzwischen geändert. Bitte erneut auswählen.")
        child_access(db, p, child.id, write=p.user.role == "parent")
        # Older clients promise that answers survive. Require the new counted
        # preview/confirmation whenever removal also affects saved learning rounds.
        from .material_actions import delete_rows, ensure_child_deletable, ensure_idle, remove_files, snapshot
        from .unit_erasure import linked_ids

        original_snapshot = snapshot([material])
        ensure_child_deletable(db, p, child, [material], [])
        lock_material_units(db, child.id, material_id)
        material, child = get_material(db, p, material_id, True)
        db.expire_all()
        from .security import lock_session_after_child

        lock_session_after_child(db, user_id, session_id)
        material, child = get_material(db, p, material_id)
        child_access(db, p, child.id, write=p.user.role == "parent")
        if snapshot([material]) != original_snapshot:
            raise HTTPException(409, "Die Seite wurde inzwischen geändert. Bitte neu laden und erneut auswählen.")
        ensure_idle(db, child.id)
        linked = linked_ids(db, child.id, [material_id])
        ensure_child_deletable(db, p, child, [material], linked)
        if linked:
            raise HTTPException(409, "Diese Seite hat verknüpfte Übungen. Bitte die App aktualisieren und die Löschvorschau in deinen Heften verwenden.")
        paths = delete_rows(db, child, [material])
        db.commit()
    remove_files(paths)
    return {"message": "Heftseite und Foto gelöscht."}


def material_unit_query(child_id, material_id):
    return select(LearningUnit.id).where(LearningUnit.child_id == child_id,
        or_(LearningUnit.material_id == material_id, LearningUnit.id.in_(
            select(UnitSource.unit_id).where(UnitSource.material_id == material_id)))).order_by(LearningUnit.id)


def lock_material_units(db, child_id, material_id):
    """Lock currently linked units in stable Unit -> Child order."""
    return set(db.scalars(material_unit_query(child_id, material_id).with_for_update()))


def enqueue(db, p, child, kind, payload, idempotency, *, commit=True):
    if kind in ("unit", "package") and "labs-v1" in getattr(p.session, "request_capabilities", ()):
        payload = {**payload, "labs_enabled": True}
    if not idempotency or len(idempotency) > 80:
        raise HTTPException(422, "Ein eindeutiger Idempotency-Key (max. 80 Zeichen) ist erforderlich.")
    key = p.user.id + ":" + idempotency
    # Use the same lock order as the multi-page wizard and its worker.
    db.execute(update(Child).where(Child.id == child.id).values(grade=Child.grade))
    payload = dict(payload)
    if payload.get("notebook_practice"):
        from .notebook_practice import guard

        guard(db, child, payload)
    if payload.get("material_id"):
        # The source may have changed while this request waited for Child.
        source = db.get(Material, payload["material_id"], populate_existing=True)
        if not source or source.child_id != child.id:
            raise HTTPException(404, "Material nicht gefunden.")
        payload["material_revision"] = source.revision
    if payload.get("assignment_id"):
        payload["assignment_revision"] = db.get(Assignment, payload["assignment_id"]).revision
    existing = db.scalar(select(Job).where(Job.idempotency == key))
    if existing:
        comparable = {k: v for k, v in existing.payload.items() if k not in ("controller_guard", "learning_entry_enabled", "labs_enabled", "auto_review_origin", "completion_origin", "ready_notice_receipts")}
        payload_comparable = {k: v for k, v in payload.items() if k not in ("learning_entry_enabled", "labs_enabled")}
        if existing.child_id != child.id or existing.kind != kind or comparable != payload_comparable:
            raise HTTPException(409, "Dieser Anfrageschlüssel wurde bereits für einen anderen Auftrag verwendet.")
        return {"id": existing.id, "status": existing.status}
    if (kind == "unit" and payload.get("material_id") and not payload.get("notebook_practice")
            and not payload.get("assignment_id") and not payload.get("review_of")):
        # Old clients and a tap on a stale list must not reserve another paid
        # job for the same source while the automatic one is still pending.
        # The Child lock above serializes this check with the auto scheduler.
        from .notebook_auto_models import NotebookAutoIntent

        if db.scalar(select(NotebookAutoIntent.id).where(
                NotebookAutoIntent.child_id == child.id, NotebookAutoIntent.family_id == child.family_id,
                NotebookAutoIntent.material_id == payload["material_id"],
                NotebookAutoIntent.revision == payload.get("material_revision"),
                NotebookAutoIntent.status.in_(("pending", "queued"))).limit(1)):
            raise HTTPException(409, "Deine Runde wird schon vorbereitet. Bitte öffne den aktuellen Lernstand.")
    if kind in ("unit", "package"):
        from .source_lineage import usable_source

        if payload.get("assignment_id"):
            from .material_tasks import homework_note_supported

            assignment = db.get(Assignment, payload["assignment_id"])
            if not assignment or not homework_note_supported(db, assignment):
                raise HTTPException(409, "Die Hausaufgabe stammt aus einer ungeklärten Quellenstelle. Bitte die Originalseite und den Auftrag gemeinsam prüfen.")

        source_ids = [row["id"] for row in payload.get("sources", [])] or ([payload["material_id"]] if payload.get("material_id") else [])
        source_pages = [db.get(Material, identifier, populate_existing=True) for identifier in source_ids]
        if source_pages and not any(material and material.child_id == child.id and usable_source(db, material) for material in source_pages):
            raise HTTPException(409, "Diese Seiten sind noch nicht zum Lernen bereit. Deine Eltern können sie prüfen.")
    if kind in ("unit", "coach_practice", "controller_check", "package"):
        from .study_authority import bind

        payload["completion_origin"] = bind(db, p, child)
    reprocess = payload.get("reprocess_guard")
    if (kind == "extract" and (reprocess is None or (isinstance(reprocess, dict) and not reprocess.get("in_place")))
            and db.get(Material, payload["material_id"]).purpose == "notebook"):
        from .material_review import origin

        review_origin = origin(db, p, child)
        if review_origin:
            payload["auto_review_origin"] = review_origin
    try:
        rate_limit(db, "job:" + p.user.id, JOB_RATE_LIMIT, JOB_RATE_SECONDS, commit=False)
    except HTTPException as error:
        if error.status_code == 429 and error.detail == "Zu viele Anfragen. Bitte später erneut versuchen.":
            raise JobRateLimitExceeded(status_code=error.status_code, detail=error.detail, headers=error.headers) from None
        raise
    # Atomically limit each child to one pending paid operation.
    if db.scalar(select(Job.id).where(Job.child_id == child.id, Job.status.in_(["queued", "running"]))):
        raise HTTPException(409, "Für dieses Kind wird bereits ein Auftrag verarbeitet.")
    job = Job(id=uid(), child_id=child.id, kind=kind, payload=payload, idempotency=key)
    db.add(job)
    db.flush()
    material = db.get(Material, payload.get("material_id")) if payload.get("material_id") else None
    synthetic = bool(material and material.synthetic)
    if synthetic and not material.fixture_id:
        if kind == "extract":
            raise HTTPException(
                409, "Das Beispiel wurde bereits synthetisch vorbereitet. Es wurde keine Bilderkennung ausgeführt."
            )
    else:
        family = db.get(Family, child.family_id)
        reserve(
            db,
            family,
            child.id,
            job.id,
            kind,
            synthetic_fixture=bool(material and material.fixture_id in LIVE_FIXTURE_IDS and family.synthetic),
        )
    if commit:
        db.commit()
    return {"id": job.id, "status": job.status}


@router.post("/materials/{material_id}/extract", status_code=202)
def extract(
    material_id: str,
    idempotency: str = Header(alias="Idempotency-Key", default=""),
    p=Depends(authenticated),
    db=Depends(get_db),
):
    material, child = get_material(db, p, material_id, True)
    if material.purpose == "exam":
        raise HTTPException(409, "Bitte Arbeitsfotos über die gemeinsame Fotoabgabe lesen lassen.")
    if material.confirmed:
        raise HTTPException(409, "Bestätigtes Material wird nicht erneut überschrieben.")
    return enqueue(db, p, child, "extract", {"material_id": material.id}, idempotency)


@router.post("/children/{child_id}/units", status_code=202)
def create_unit(
    child_id: str,
    data: s.UnitCreate,
    idempotency: str = Header(alias="Idempotency-Key", default=""),
    p=Depends(authenticated),
    db=Depends(get_db),
    capabilities: str | None = Header(None, alias="X-Schulpilot-Capabilities"),
    account: str = Header(default="", alias="X-Schulpilot-Account"),
):
    child = child_access(db, p, child_id, write=p.user.role == "parent")
    if data.notebook_sources is not None and account != p.user.id:
        raise HTTPException(409, "Der angemeldete Zugang wurde geändert. Bitte neu laden.")
    material_id = data.material_id
    review_sources = []
    notebook_selection = None
    if data.notebook_sources is not None:
        from .notebook_practice import selection
        from .subject_round_counts import for_subject

        # Compare under the same Child lock used by parent preference writes
        # and by reservation. Never silently generate a newly changed size.
        db.execute(update(Child).where(Child.id == child.id).values(grade=Child.grade))
        db.refresh(child)
        lock_session_after_child(db, p.user.id, p.session.id)
        child = child_access(db, p, child_id, write=p.user.role == "parent")
        source = db.get(Material, material_id, populate_existing=True)
        if not source or source.child_id != child.id:
            raise HTTPException(404, "Material nicht gefunden.")
        previous = db.scalar(select(Job).where(Job.idempotency == p.user.id + ":" + idempotency))
        request_snapshot = {"material_id": material_id, "sources": [ref.model_dump() for ref in data.notebook_sources],
                            "question_count": data.question_count,
                            "expected_present": "expected_round_question_count" in data.model_fields_set,
                            "expected_count": data.expected_round_question_count}
        if previous and previous.payload.get("notebook_request") is not None:
            if (previous.child_id != child.id or previous.kind != "unit"
                    or previous.payload["notebook_request"] != request_snapshot):
                raise HTTPException(409, "Dieser Anfrageschlüssel wurde bereits für einen anderen Auftrag verwendet.")
            return {"id": previous.id, "status": previous.status}
        if (not previous and "expected_round_question_count" in data.model_fields_set
                and data.expected_round_question_count != for_subject(child, source.subject_id, None)):
            raise HTTPException(409, "Die Aufgabenanzahl wurde geändert. Bitte die Runde erneut auswählen.")

        notebook_selection = selection(db, child, material_id,
            [ref.model_dump() for ref in data.notebook_sources], data.question_count)
        review_sources = notebook_selection["sources"]
    if data.assignment_id:
        assignment = db.get(Assignment, data.assignment_id)
        if not assignment or assignment.child_id != child.id:
            raise HTTPException(404, "Lernauftrag nicht gefunden.")
        if assignment.source_status != "confirmed":
            raise HTTPException(409, "Bitte den Auftrag nach der Quellenänderung zuerst prüfen.")
        from .learning import local_day

        if assignment.scheduled_for and assignment.scheduled_for > local_day(child).isoformat():
            raise HTTPException(
                409, f"Dieser Lernauftrag beginnt am {assignment.scheduled_for}. Deine Eltern können ihn neu planen."
            )
        if assignment.material_id:
            material_id = assignment.material_id
        if assignment.source_revisions:
            for ref in assignment.source_revisions:
                source = db.get(Material, ref["id"])
                if not source or source.child_id != child.id or not source.confirmed or source.revision != ref["revision"]:
                    raise HTTPException(409, "Die Auftragsquellen wurden geändert. Bitte das Lernziel zuerst prüfen.")
            review_sources = assignment.source_revisions
    if data.review_of:
        previous = db.get(LearningUnit, data.review_of)
        if not previous or previous.child_id != child.id or previous.status != "completed":
            raise HTTPException(404, "Abgeschlossene Lerneinheit nicht gefunden.")
        from .coaching import root_and_units

        if any(u.status != "completed" for u in root_and_units(db, previous)[1]):
            raise HTTPException(409, "Für diese Lernfolge steht bereits eine Runde bereit. Bitte dort fortsetzen.")
        material_id = previous.material_id
        for source_id in db.scalars(
            select(UnitSource.material_id)
            .join(Material, Material.id == UnitSource.material_id)
            .where(UnitSource.unit_id == previous.id)
            .order_by(Material.page_number, Material.id)
        ):
            source = db.get(Material, source_id)
            if not source or source.child_id != child.id or not source.confirmed:
                raise HTTPException(409, "Bitte die Quellen der Wiederholung zuerst gemeinsam prüfen.")
            review_sources.append({"id": source.id, "revision": source.revision})
        if sum(len(db.get(Material, source["id"]).content) for source in review_sources) > 60_000:
            raise HTTPException(422, "Die Quellen sind für eine gemeinsame Wiederholung zu umfangreich.")
    if material_id:
        material = db.get(Material, material_id)
        if not material or material.child_id != child.id:
            raise HTTPException(404, "Material nicht gefunden.")
        if material.purpose == "exam":
            raise HTTPException(409, "Für neue Übungen bitte bestätigte Heftseiten aus der Arbeitsbesprechung auswählen.")
        if not material.confirmed:
            raise HTTPException(409, "Bitte den erkannten Stoff und unsichere Stellen zuerst bestätigen.")
        if material.fixture_id and data.assignment_id:
            raise HTTPException(
                422,
                "Der feste KI-Test verarbeitet keine frei eingegebenen Elternaufträge. Bitte die Testeinheit ohne zusätzlichen Auftrag starten.",
            )
        if material.synthetic and data.assignment_id:
            assignment = db.get(Assignment, data.assignment_id)
            if assignment.subject != "Mathematik" or "br" not in assignment.topic.lower():
                raise HTTPException(
                    422,
                    "Die synthetische Übungsquelle unterstützt nur Brüche. Für andere Themen ist ein freigegebener KI-Anbieter erforderlich.",
                )
        if material.school_day_id and not review_sources:
            review_sources = [
                {"id": m.id, "revision": m.revision}
                for m in db.scalars(
                    select(Material)
                    .where(
                        Material.child_id == child.id,
                        Material.school_day_id == material.school_day_id,
                        Material.confirmed.is_(True),
                    )
                    .order_by(Material.page_number, Material.id)
                )
                if m.subject.casefold() == material.subject.casefold()
            ]
            if sum(len(db.get(Material, source["id"]).content) for source in review_sources) > 60_000:
                raise HTTPException(422, "Die zusammengehörigen Seiten sind für eine Einheit zu umfangreich.")
    elif not data.assignment_id:
        raise HTTPException(422, "Bitte bestätigtes Material oder einen Elternauftrag auswählen.")
    payload = {"material_id": material_id, "assignment_id": data.assignment_id, "review_of": data.review_of,
        "learning_entry_enabled": isinstance(capabilities, str) and "learning-entry-v1" in capabilities.split(",")}
    if data.review_of:
        from .coaching import progress

        payload["learning_root_id"] = previous.learning_root_id or previous.id
        payload["not_before"] = progress(db, previous)["next_review"]
        # Continue the original binding goal; the child cannot replace it.
        payload["assignment_id"] = previous.assignment_id
    if review_sources:
        payload["sources"] = review_sources
    if notebook_selection:
        payload["notebook_practice"] = notebook_selection["notebook_practice"]
        payload["notebook_request"] = request_snapshot
    return enqueue(db, p, child, "unit", payload, idempotency)


@router.get("/jobs/{job_id}")
def job_view(job_id: str, p=Depends(authenticated), db=Depends(get_db)):
    job = db.get(Job, job_id)
    if not job:
        raise HTTPException(404, "Auftrag nicht gefunden.")
    child = child_access(db, p, job.child_id)
    # A deliberate, audited repair may replace a failed preparation. Reading
    # the old link only discovers that existing job; it never starts another.
    recovery = None
    if job.kind == "unit" and job.status == "failed":
        recovery = db.scalar(select(Job.id).where(Job.child_id == job.child_id, Job.kind == job.kind,
            Job.payload["repairs_failed_job_id"].as_string() == job.id)
            .order_by(Job.created.desc(), Job.id).limit(1))
    # A source link is just a navigation aid, not a claim that this page is
    # wrong. Never disclose an ID from stale, unversioned or foreign job
    # metadata: material_id alone does not bind the page to this attempt.
    review_material_id = None
    if job.kind == "unit" and job.status == "failed" and job.error_code == "visual_unavailable":
        payload = job.payload if isinstance(job.payload, dict) else {}
        sources = payload.get("sources")
        if isinstance(sources, list):
            for source in sources:
                if not isinstance(source, dict) or not isinstance(source.get("id"), str):
                    continue
                material = db.get(Material, source["id"])
                if (material and material.child_id == job.child_id and material.confirmed
                        and material.purpose == "notebook" and material.revision == source.get("revision")):
                    review_material_id = material.id
                    break
    from .notebook_auto import completed_hold, failed_source

    retry_material_id = failed_source(db, job, child)
    held = completed_hold(db, job, child) if p.user.role == "child" else None
    return {
        "id": job.id,
        "kind": job.kind,
        "material_id": job.payload.get("material_id") if job.kind == "extract" else None,
        "review_material_id": review_material_id,
        "notebook_retry_material_id": retry_material_id,
        **({"notebook_hold": held} if held is not None else {}),
        "status": job.status,
        "result": None if held is not None else job.result,
        "error": job.error,
        "error_code": job.error_code,
        "attempts": job.attempts,
        "recovery_job_id": recovery,
    }


# Explicit notebook operations share the existing authenticated material API.
from . import material_actions  # noqa: E402

router.add_api_route("/children/{child_id}/materials/delete-preview", material_actions.delete_preview, methods=["POST"])
router.add_api_route("/children/{child_id}/materials/bulk-delete", material_actions.bulk_delete, methods=["POST"])
router.add_api_route("/materials/{material_id}/reprocess", material_actions.reprocess, methods=["POST"], status_code=202)

# Read-only metadata for the authorized family; no new jobs or provider calls.
from . import (  # noqa: E402
    local_processing_failures,
    processing_trace,
)

router.include_router(processing_trace.router)
router.include_router(local_processing_failures.router)
