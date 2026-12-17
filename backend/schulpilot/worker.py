"""Durable DB queue. At most one provider attempt; abandoned jobs never replay."""

import copy
import logging
import re
import signal
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy import delete, or_, select, text, update
from sqlalchemy.exc import OperationalError

from . import schemas as s
from .config import local_mixed_fraction_enabled, local_mixed_fraction_qa_scoped, settings
from .db import (
    DB,
    Activity,
    Assignment,
    Audit,
    Child,
    Family,
    GoogleFlow,
    Job,
    LearningUnit,
    Material,
    Message,
    OperatorJob,
    ProviderConfig,
    RateBucket,
    SchoolDay,
    ServiceState,
    Session,
    Token,
    UnitSource,
    Usage,
    UsageBucket,
    init_db,
    now,
)
from .families import remove_family, unlink_uploads
from .fixtures import FIXTURE_ID, LIVE_FIXTURE_IDS, PACKAGE_FIXTURE_ID
from .learning import record
from .model_routing import job_config, selection
from .notifications import deliver_one
from .notifications import prepare as prepare_notifications
from .providers import ProviderError, request_provider, settle
from .synthetic import sample_unit

log = logging.getLogger("schulpilot.worker")
running = True
_FAMILY_RETENTION_BATCH = 8
_FAMILY_CURSOR_PREFIX = "frc:"
_FAMILY_CURSOR_LOCK = "family-retention-cursor"


def unit_sources(db, job):
    sources = []
    for snapshot in job.payload.get("sources", []):
        material = db.get(Material, snapshot["id"])
        if (
            not material
            or material.child_id != job.child_id
            or not material.confirmed
            or (job.kind in ("unit", "package") and material.purpose == "exam")
            or material.revision != snapshot["revision"]
        ):
            raise ProviderError("Eine Quelle der Wiederholung wurde geändert oder gelöscht. Bitte neu vorbereiten.")
        sources.append(material)
    return sources


def validate_submission_authority(db, job):
    # New explicit unit/package jobs carry the original server-bound session.
    # Older jobs and the separate preparation coordinator use their existing
    # contracts; its own validate_job checks the preparing session and family.
    if job.kind == "unit":
        from .notebook_auto import validate_job_origin

        validate_job_origin(db, job)
    if job.kind in ("unit", "package") and "completion_origin" in job.payload:
        from .study_authority import validate

        child = db.get(Child, job.child_id)
        if not child:
            raise ProviderError("Dieser Kinderzugang ist nicht mehr vorhanden.")
        validate(db, child, job.payload["completion_origin"])


def lock_extraction_authority(db, job):
    """Serialize the explicitly bound OCR sender with revocation after Child."""
    if job.kind != "extract":
        return
    origins = [job.payload[key] for key in ("auto_review_origin", "reprocess_guard")
               if key in job.payload and job.payload[key] is not None]
    if job.payload.get("preparation_id"):
        from .school_preparation import _state

        day = db.get(SchoolDay, job.payload.get("school_day_id"))
        if not day or day.child_id != job.child_id:
            raise ProviderError("Dieser Schultag ist nicht mehr vorhanden.")
        origins.append(_state(day))
    if not origins:
        return  # Historical standalone extractions have no bound session.
    if any(not isinstance(origin, dict) or not all(isinstance(origin.get(k), str) and origin[k]
                                                   for k in ("user_id", "session_id")) for origin in origins):
        raise ProviderError("Die Anmeldung für diese Fotoerkennung ist nicht mehr verfügbar.")
    actors = {(origin["user_id"], origin["session_id"]) for origin in origins}
    if len(actors) != 1:
        raise ProviderError("Die Anmeldung für diese Fotoerkennung hat sich geändert.")
    from .schulbuddy import lock_sender_after_child

    lock_sender_after_child(db, *next(iter(actors)))


def check_extract_publication(db, job, fixture, *, validated_usd=None):
    """Recheck the reserved route and privacy with operator rows locked."""
    from .providers import external_allowed

    base = db.get(ProviderConfig, 1)
    if not base:
        raise ProviderError("Die KI-Einstellung ist nicht mehr verfügbar.")
    db.refresh(base)
    config = job_config(db, job, "extract")
    usage = db.scalar(select(Usage).where(Usage.job_id == job.id))
    from .notebook_photo_pair_reservation import checked_reserved_usd

    expected_usd = (checked_reserved_usd(db, job, usage, base, config.reserve_micros)
                    if validated_usd is None else validated_usd)
    if (not usage or usage.child_id != job.child_id or usage.function != "extract"
            or (usage.provider, usage.model, usage.config_revision, usage.reserved_micros)
            != (config.provider, config.model, config.revision, expected_usd)):
        raise ProviderError("Die KI-Einstellung wurde während der Erkennung geändert.")
    external_allowed(config, image=True, synthetic_fixture=fixture, db=db)
    return expected_usd


def claim(db):
    query = select(Job).where(Job.status == "queued").order_by(Job.created).limit(1)
    if db.bind.dialect.name == "postgresql":
        query = query.with_for_update(skip_locked=True)
    job = db.scalar(query)
    if not job:
        return None
    result = db.execute(
        update(Job)
        .where(Job.id == job.id, Job.status == "queued")
        .values(status="running", started=int(now()), attempts=Job.attempts + 1)
    )
    if not result.rowcount:
        db.rollback()
        return None
    db.commit()
    return job.id


def process(job_id):
    _process(job_id)
    # A notice failure cannot roll back an already committed learning round.
    try:
        from .ready_notifications import ROUND_KINDS, remember

        with DB.begin() as db:
            job = db.get(Job, job_id)
            if job and job.status == "completed":
                db.execute(update(Child).where(Child.id == job.child_id).values(grade=Child.grade))
                db.refresh(job)
                remember(db, job)
                if job.kind == "unit_visuals" and job.payload.get("unit_id"):
                    creator = db.scalar(select(Job).where(Job.child_id == job.child_id,
                        Job.kind.in_(ROUND_KINDS), Job.status == "completed", Job.result["unit_id"].as_string() == job.payload["unit_id"])
                        .order_by(Job.finished.desc(), Job.id).limit(1))
                    remember(db, creator)
    except Exception as error:
        log.warning("ready_notice_failed type=%s", type(error).__name__)


def _process(job_id):
    with DB() as db:
        candidate = db.get(Job, job_id)
        kind = candidate.kind if candidate else None
    if candidate and "material_check" in candidate.payload:
        from .material_review import process as process_material_check

        process_material_check(job_id)
        return
    if kind == "learning_asset":
        from .learning_assets import process as process_asset

        process_asset(job_id)
        return
    if kind == "public_image":
        from .public_image_jobs import process as process_public_image

        process_public_image(job_id)
        try:
            from .public_image_review import enqueue_after_image

            enqueue_after_image(job_id)
        except Exception as error:
            # The saved illustration and its billed receipt survive an
            # unavailable reviewer; there is no automatic repeat.
            log.warning("public_image_review_not_queued type=%s", type(error).__name__)
        return
    if kind == "public_image_review":
        from .public_image_review import process as process_public_review

        process_public_review(job_id)
        return
    if kind == "unit_visuals":
        from .visual_jobs import process as process_visuals

        process_visuals(job_id)
        return
    if kind == "exam_review":
        from .exam_review import process as process_exam_review

        process_exam_review(job_id)
        return
    if kind == "vocabulary_import":
        from .vocabulary import process as process_vocabulary

        process_vocabulary(job_id)
        return
    if kind == "language_project":
        from .language_projects import process as process_language

        process_language(job_id)
        return
    if kind == "schulbuddy":
        from .schulbuddy import process as process_buddy

        process_buddy(job_id)
        return
    if kind in ("coach", "coach_practice", "study_block", "tutor", "controller_check", "decision", "parent_review"):
        from . import coaching, controller_jobs, instructional_decisions, parent_insights, study_path, tutor

        {
            "coach": coaching.process,
            "coach_practice": coaching.process_practice,
            "study_block": study_path.process,
            "tutor": tutor.process,
            "controller_check": controller_jobs.process,
            "decision": instructional_decisions.process,
            "parent_review": parent_insights.process,
        }[kind](job_id)
        return
    result = None
    provider_requested = False
    review_composition = None
    circuit_entry = None
    mixed_entry = None
    mixed_source_probe = None
    private_photo = None
    photo_tariff = None
    private_package = None
    try:
        with DB() as db:
            job = db.get(Job, job_id)
            if not job or job.status != "running":
                return
            from .school_preparation import defer_package, validate_job

            validate_job(db, job)
            validate_submission_authority(db, job)
            from .material_review import validate_first

            validate_first(db, job)
            from .material_actions import validate_reprocess_job

            validate_reprocess_job(db, job)
            if job.payload.get("exam_scan_id"):
                from .exam_review import validate_scan_job

                validate_scan_job(db, job)
            from .homework import validate_practice_job

            validate_practice_job(db, job)

            if job.payload.get("exam_round_id"):
                from .exams import guard_preparation

                guard_preparation(db, job)
            if job.payload.get("exam_review_practice"):
                from .exam_review import validate_practice_job as validate_exam_practice

                validate_exam_practice(db, job)
            child = db.get(Child, job.child_id)
            family = db.get(Family, child.family_id)
            if family.expires and family.expires < now():
                raise ProviderError("Synthetischer Testraum abgelaufen.")
            material = db.get(Material, job.payload["material_id"]) if job.payload.get("material_id") else None
            assignment = db.get(Assignment, job.payload["assignment_id"]) if job.payload.get("assignment_id") else None
            if job.payload.get("material_id") and (
                not material or material.revision != job.payload.get("material_revision")
            ):
                raise ProviderError(
                    "Das Material wurde seit Auftragserstellung geändert oder gelöscht. Bitte neu vorbereiten."
                )
            if job.payload.get("assignment_id") and (
                not assignment or assignment.source_status != "confirmed" or assignment.revision != job.payload.get("assignment_revision")
            ):
                raise ProviderError(
                    "Der Elternauftrag wurde inzwischen geändert oder gelöscht. Bitte den aktuellen Plan öffnen."
                )
            if assignment:
                from .material_tasks import homework_note_supported

                if not homework_note_supported(db, assignment):
                    raise ProviderError("Die Hausaufgabe stammt aus einer ungeklärten Quellenstelle. Bitte die Originalseite und den Auftrag gemeinsam prüfen.")
            if job.kind == "unit" and ((material and not material.confirmed) or (not material and not assignment)):
                raise ProviderError("Bestätigtes Material oder Elternauftrag ist nicht mehr vorhanden.")
            if job.kind == "package":
                from .private_pilot_package_worker import prepare as prepare_private_package
                from .school_day import validate_package_sources

                private_package = prepare_private_package(db, job.id)
                _, source_pages = validate_package_sources(db, job)
                if private_package is None and defer_package(db, job, before_call=True):
                    db.commit()
                    return
                if job.payload.get("package_partition") is not None:
                    part_ids = {item["id"] for item in job.payload["package_partition_sources"]}
                    source_pages = [source for source in source_pages if source.id in part_ids]
                    if len(source_pages) != len(part_ids):
                        raise ProviderError("Die Quellen des Lernpaketteils wurden geändert.")
            elif job.kind == "unit":
                source_pages = unit_sources(db, job)
                if not source_pages and material:
                    # The same already checked single source must reach visual,
                    # curriculum and entry validation before dispatch as well.
                    source_pages = [material]
                if job.payload.get("notebook_practice"):
                    from .notebook_practice import guard

                    source_pages = guard(db, child, job.payload)
            config = job_config(db, job, job.kind)
            usage = db.scalar(select(Usage).where(Usage.job_id == job.id))
            if usage and (
                usage.provider != config.provider
                or usage.model != config.model
                or usage.config_revision != config.revision
            ):
                raise ProviderError(
                    "Die Providerkonfiguration wurde seit Auftragserstellung geändert. Bitte neuen Auftrag anlegen."
                )
            preferences = s.Preferences(**child.preferences).model_dump(mode="json")
            feedback = [
                e.detail.get("kind")
                for e in db.scalars(
                    select(Activity)
                    .where(Activity.child_id == child.id, Activity.kind == "feedback")
                    .order_by(Activity.created.desc())
                    .limit(3)
                )
            ]
            previous = [
                {"topic": u.topic, "status": u.status}
                for u in db.scalars(
                    select(LearningUnit)
                    .where(LearningUnit.child_id == child.id)
                    .order_by(LearningUnit.created.desc())
                    .limit(5)
                )
            ]
            difficulties = [
                {"question_id": a.detail.get("question_id"), "outcome": a.detail.get("outcome")}
                for a in db.scalars(
                    select(Activity)
                    .where(Activity.child_id == child.id, Activity.kind == "answer")
                    .order_by(Activity.created.desc())
                    .limit(12)
                )
            ]
            payload = {
                "function": job.kind,
                **({"labs_enabled": True} if job.kind in ("unit", "package") and job.payload.get("labs_enabled") else {}),
                "grade": child.grade,
                "material": {"subject": material.subject, "topic": material.topic, "content": material.content,
                             "uncertainties": material.uncertainties}
                if material and job.kind != "extract"
                else None,
                "goal": {
                    "subject": assignment.subject,
                    "topic": assignment.topic,
                    "note": assignment.note,
                    "mandatory": assignment.mandatory,
                    "due": assignment.due,
                }
                if assignment
                else None,
                "preferences": preferences,
                "feedback": feedback,
                "recent_units": previous,
                "recent_outcomes": difficulties,
                "review": bool(job.payload.get("review_of")),
            }
            if assignment and job.kind == "unit":
                payload.update(required_subject=assignment.subject, required_topic=assignment.topic,
                               parent_topic=not material and not source_pages)
            if job.kind in ("unit", "package"):
                from .source_lineage import learning_source

                safe_contents = {page.id: learning_source(db, page)["content"] for page in source_pages}
                if payload.get("material") and material:
                    payload["material"]["content"] = safe_contents.get(material.id, "")
            if job.kind in ("unit", "package"):
                from .grades import subject_key
                from .learning_guidance import strategies

                # Only an instructional strategy is sent; no school grades,
                # parent notes, averages or grade records leave our database.
                teaching_strategies = strategies(db, child)
                payload["instructional_support"] = teaching_strategies.get(subject_key(material.subject if material else ""), "practice_and_retrieval")
            if job.kind == "extract":
                from .extraction import request_payload

                payload = request_payload()
            if job.kind == "package":
                payload["material"] = None
                if job.payload.get("package_partition") is not None:
                    payload.update(package_partition=job.payload["package_partition"],
                                   package_plan_digest=job.payload["package_plan_digest"])
                payload["materials"] = [
                    {
                        "page_number": m.page_number,
                        "group_id": g["id"],
                        "subject": m.subject,
                        "topic": m.topic,
                        "content": safe_contents[m.id],
                        "uncertainties": m.uncertainties,
                    }
                    for g in job.payload["groups"]
                    for m in source_pages
                    if m.id in g["material_ids"]
                ]
                payload["selected_groups"] = [
                    {"id": g["id"], "subject": g["subject"], "estimated_minutes": g["estimated_minutes"],
                     **({"round_question_count": g["round_question_count"]} if "round_question_count" in g else {}),
                     "instructional_support": teaching_strategies.get(subject_key(g["subject"]), "practice_and_retrieval")}
                    for g in job.payload["groups"]
                ]
            elif job.kind == "unit" and source_pages:
                payload["material"]["content"] = "\n\n".join(
                    f"Heftseite {m.page_number or i + 1}:\n{safe_contents[m.id]}" for i, m in enumerate(source_pages)
                )
                payload["material"]["uncertainties"] = [warning for m in source_pages for warning in m.uncertainties]
            if job.kind == "unit" and job.payload.get("exam_round_id"):
                from .exams import preparation_context

                selected_exam = preparation_context(db, job)
                selected_exam.pop("previous_unit_ids", None)
                payload.update(selected_exam, exam_preparation=True,
                    study_block={"mode": "recall", "question_count": selected_exam["requested_question_count"]})
            if job.kind == "unit" and job.payload.get("exam_review_practice"):
                from .exam_review import add_practice_context

                payload = add_practice_context(db, job, payload)
            if job.kind == "unit" and job.payload.get("homework_practice"):
                from .homework import provider_practice_exclusions

                payload.update(homework_practice=True, required_subject=material.subject, required_topic=material.topic,
                               previous_prompts=[prompt[:1600] for prompt in provider_practice_exclusions(db, material)[-24:]])
            if job.kind == "unit" and job.payload.get("review_of"):
                from .coaching import focus_ids, goals_for, root_and_units

                previous_unit = db.get(LearningUnit, job.payload["review_of"])
                if not previous_unit or previous_unit.child_id != child.id:
                    raise ProviderError("Die ursprüngliche Lernfolge ist nicht mehr vorhanden.")
                _, chain = root_and_units(db, previous_unit)
                payload.update(
                    required_subject=previous_unit.subject,
                    required_topic=previous_unit.topic,
                    previous_prompts=[q["prompt"] for u in chain for q in u.questions][-80:],
                    learning_goals=goals_for(db, previous_unit),
                    focus_goal_ids=focus_ids(db, previous_unit, "check"),
                )
                if len(source_pages) == 1 and source_pages[0].purpose == "homework":
                    # Provider context only. The existing review job and its
                    # authority/revision checks are not turned into a new job.
                    payload.update(homework_practice=True, homework_original_prompts=[safe_contents[source_pages[0].id]])
            if job.kind == "unit" and job.payload.get("notebook_practice"):
                from .notebook_practice import provider_context

                payload.update(provider_context(db, child, job.payload))
            from . import unit_novelty

            novelty_prompts = []
            if job.kind in ("unit", "package"):
                from .package_decimal_addition import HISTORY
                from .package_decimal_addition import evidence as decimal_evidence
                from .package_decimal_addition import history as decimal_history

                if any(m.subject == "Mathematik" and decimal_evidence(safe_contents[m.id]) for m in source_pages):
                    payload[HISTORY] = decimal_history(db, child.id)
                from .package_multiples_sequence import HISTORY as SEQUENCE_HISTORY
                from .package_multiples_sequence import evidence as sequence_evidence
                from .package_multiples_sequence import history as sequence_history

                if job.kind == "package" and any(m.subject == "Mathematik" and sequence_evidence(safe_contents[m.id]) for m in source_pages):
                    payload[SEQUENCE_HISTORY] = sequence_history(db, child.id)
            if unit_novelty.applies(job, material):
                novelty_prompts = unit_novelty.previous_prompts(db, child.id, source_pages)
                payload["previous_prompts"] = unit_novelty.provider_context(novelty_prompts)
            image_bytes = None
            if job.kind == "extract" and material and material.path:
                from .private_images import read

                image_bytes = read(material.path)
                if image_bytes is None:
                    raise ProviderError("Das Heftfoto ist nicht verfügbar. Bitte fotografiere die Seite erneut.")
            synthetic = bool(material and material.synthetic)
            fixture = bool(synthetic and material.fixture_id in LIVE_FIXTURE_IDS and family.synthetic)
            fixture_value = (True if material.fixture_id == FIXTURE_ID else material.fixture_id) if fixture else False
            if fixture and job.kind == "package":
                fixture_value = PACKAGE_FIXTURE_ID
            variant = len(previous)
            config_values = {c.name: getattr(config, c.name) for c in ProviderConfig.__table__.columns}
            # Carry the reserved decision across the transaction boundary too.
            # Persistent columns retain the model, but lose its original reason.
            route_snapshot = copy.deepcopy(selection(config))
            function = job.kind
            from .catalog_ai import with_catalog_context

            if job.kind in ("unit", "package"):
                from .visual_references import with_visual_context

                payload = with_visual_context(db, child, payload, source_pages, groups=job.payload.get("groups"))
                if job.kind == "unit" and config.provider == "openrouter" and route_snapshot.get("reason") == "material_graphic_teaching":
                    from .material_fraction_expansions import add_reference as add_material_expansion

                    payload = add_material_expansion(db, payload)
                from .learning_entry import limit_partition_probes, with_learning_entry
                from .visual_references import with_foundation_context

                payload = with_learning_entry(db, child, payload, source_pages, groups=job.payload.get("groups"),
                    enabled=bool(job.payload.get("learning_entry_enabled")) and not synthetic)
                payload = limit_partition_probes(payload)
                payload = with_foundation_context(db, payload)
                from .review_fraction_compositions import prepare as prepare_review_composition

                try:
                    payload, review_composition = prepare_review_composition(
                        db, job, child, material, source_pages, config, route_snapshot, payload)
                except ValueError as error:
                    from .fraction_practice_plan import ERROR as REVIEW_POOL_ERROR
                    from .fraction_practice_plan import INVALID as REVIEW_PLAN_ERROR
                    from .review_divisibility_plan import SOURCE_ERROR as REVIEW_DIVISIBILITY_SOURCE_ERROR

                    if error.args not in ((REVIEW_POOL_ERROR,), (REVIEW_PLAN_ERROR,), (REVIEW_DIVISIBILITY_SOURCE_ERROR,)):
                        raise
                    raise ProviderError(error.args[0], code="invalid_output") from None
                if job.kind == "unit" and config.provider == "openrouter" and route_snapshot.get("reason") == "material_graphic_teaching":
                    from .material_fraction_expansions import eligible as material_expansion_eligible
                    from .material_fraction_expansions import prepare as prepare_material_expansion
                    from .material_fraction_expansions import with_history as material_expansion_history

                    if material_expansion_eligible(payload):
                        from .material_fraction_expansions import ERROR as MATERIAL_EXPANSION_ERROR
                        from .material_fraction_expansions import EXHAUSTED as MATERIAL_EXPANSION_EXHAUSTED

                        try:
                            payload = prepare_material_expansion(material_expansion_history(payload, novelty_prompts))
                        except ValueError as error:
                            if error.args not in ((MATERIAL_EXPANSION_ERROR,), (MATERIAL_EXPANSION_EXHAUSTED,)):
                                raise
                            raise ProviderError(error.args[0], code="invalid_output") from None
                if job.kind == "unit" and job.payload.get("notebook_practice"):
                    from .notebook_fraction_comparison import ERROR as COMPARISON_ERROR
                    from .notebook_fraction_comparison import EXHAUSTED as COMPARISON_EXHAUSTED
                    from .notebook_fraction_comparison import prepare as prepare_comparison
                    from .notebook_fraction_comparison import with_history as with_comparison_history

                    try:
                        local_comparison_history = (unit_novelty.previous_questions(db, child.id, source_pages)
                            if unit_novelty.applies(job, material) else [])
                        payload = prepare_comparison(with_comparison_history(payload, local_comparison_history))
                    except ValueError as error:
                        if error.args == (COMPARISON_EXHAUSTED,):
                            raise ProviderError(error.args[0], code="practice_exhausted") from None
                        if error.args != (COMPARISON_ERROR,):
                            raise
                        raise ProviderError(error.args[0], code="invalid_output") from None
                    from .notebook_fraction_expansions import with_history

                    payload = with_history(payload, novelty_prompts)
                    from .notebook_fraction_compositions import ERROR as COMPOSITION_ERROR
                    from .notebook_fraction_compositions import EXHAUSTED as COMPOSITION_EXHAUSTED
                    from .notebook_fraction_compositions import prepare as prepare_composition
                    from .notebook_fraction_compositions import with_history as with_composition_history

                    try:
                        payload = prepare_composition(with_composition_history(payload, novelty_prompts))
                    except ValueError as error:
                        if error.args not in ((COMPOSITION_ERROR,), (COMPOSITION_EXHAUSTED,)):
                            raise
                        raise ProviderError(error.args[0], code="invalid_output") from None
                    from .unit_multiples_common import ERROR as MULTIPLES_ERROR
                    from .unit_multiples_common import EXHAUSTED as MULTIPLES_EXHAUSTED
                    from .unit_multiples_common import RULE_ERROR as MULTIPLES_RULE_ERROR
                    from .unit_multiples_common import prepare as prepare_multiples
                    from .unit_multiples_common import with_history as with_multiples_history

                    try:
                        payload = prepare_multiples(with_multiples_history(payload, novelty_prompts))
                    except ValueError as error:
                        if error.args not in ((MULTIPLES_ERROR,), (MULTIPLES_EXHAUSTED,), (MULTIPLES_RULE_ERROR,)):
                            raise
                        raise ProviderError(error.args[0], code="invalid_output") from None
                    if not synthetic or fixture:
                        # Keep the exact request plan in the worker as well as
                        # the provider's verified copy for the post-call check.
                        from .notebook_fraction_expansions import ERROR as EXPANSION_ERROR
                        from .notebook_fraction_expansions import EXHAUSTED as EXPANSION_EXHAUSTED
                        from .notebook_fraction_expansions import UNCLEAR as EXPANSION_UNCLEAR
                        from .notebook_fraction_expansions import prepare as prepare_expansion

                        try:
                            payload = prepare_expansion(payload)
                        except ValueError as error:
                            if error.args not in ((EXPANSION_ERROR,), (EXPANSION_EXHAUSTED,), (EXPANSION_UNCLEAR,)):
                                raise
                            raise ProviderError(error.args[0], code="invalid_output") from None
            payload = with_catalog_context(db, child, payload)
            if (settings.physics_circuit_entry_enabled and function == "package" and not synthetic
                    and payload.get("package_partition") == 0 and not previous):
                from .physics_circuit_entry_plan import entry_plan
                from .school_preparation import _state

                plan = _state(db.get(SchoolDay, job.payload["school_day_id"])).get("package_plan") or {}
                if len(plan.get("parts", [])) == 1:
                    circuit_entry = entry_plan(payload, novelty_prompts)
            if (local_mixed_fraction_enabled(settings, job.child_id) and function == "package" and not synthetic
                    and private_package is None
                    and payload.get("package_partition") == 0 and not previous):
                from .package_mixed_fraction_authority import prepare_current
                from .package_mixed_fraction_receipt import ERROR as MIXED_ERROR
                from .school_preparation import _state

                plan = _state(db.get(SchoolDay, job.payload["school_day_id"])).get("package_plan") or {}
                try:
                    mixed_entry = prepare_current(db, job, plan, expected_entry=payload.get("learning_entry"))
                except ValueError as error:
                    if error.args != (MIXED_ERROR,):
                        raise
            if (function == "package" and not synthetic
                    and local_mixed_fraction_qa_scoped(settings, job.child_id) and mixed_entry is None):
                # The exact QA account may only exercise the source-bound local path.
                # Any ineligible/rejected recipe fails here, before external dispatch.
                raise ProviderError("Die lokale QA-Teilrunde konnte nicht sicher erstellt werden.",
                                    code="invalid_output")
            if (function == "package" and not synthetic and not fixture
                    and config_values["provider"] == "openrouter" and payload.get("package_partition") == 0
                    and len(payload["selected_groups"]) == 1 and payload["selected_groups"][0].get("subject") == "Mathematik"
                    and payload["selected_groups"][0].get("round_question_count") == 5
                    and (payload.get("visual_context") or {}).get("required") is True
                    and payload.get("learning_entry") and mixed_entry is None and circuit_entry is None):
                from .package_mixed_fraction_authority import source_probe_current
                from .package_mixed_fraction_receipt import ERROR as MIXED_ERROR
                from .school_preparation import _state

                plan = _state(db.get(SchoolDay, job.payload["school_day_id"])).get("package_plan") or {}
                try:
                    mixed_source_probe = source_probe_current(db, job, plan, expected_entry=payload["learning_entry"])
                except ValueError as error:
                    if error.args != (MIXED_ERROR,):
                        raise
            if private_package is not None and (mixed_source_probe is None
                    or not private_package.supports(mixed_source_probe["wire"])):
                from .private_pilot_package_worker import unavailable as private_package_unavailable

                raise private_package_unavailable()
            if function == "package" and payload.get("package_partition") == 0:
                from .package_mixed_fraction_retry import KEY as MIXED_REPAIR
                from .school_preparation import _state

                active_plan = _state(db.get(SchoolDay, job.payload["school_day_id"])).get("package_plan") or {}
                if MIXED_REPAIR in active_plan and mixed_source_probe is None:
                    # Repair reservations never fall back to the same rejected
                    # general graphics route or to the optional local entry.
                    from .package_mixed_fraction_wire import INVALID

                    raise ProviderError(INVALID, code="invalid_output")
            if not synthetic or fixture:
                if job.kind == "package":
                    from .private_pilot_package_worker import enforce_package_job_access

                    enforce_package_job_access(db, family, job)
                else:
                    from .private_pilot_first_photo_admission import enforce_photo_job_access

                    enforce_photo_job_access(db, family, job)
            if job.kind == "extract":
                from .private_pilot_worker import prepare_transport

                private_photo = prepare_transport(db, job.id, countercheck=False)
                from .notebook_photo_pair_reservation import stop_if_disabled

                stop_if_disabled(enabled=settings.notebook_photo_pair_budget_enabled, job=job)
                if (settings.notebook_photo_pair_budget_enabled and private_photo is None
                        and "auto_review_origin" in job.payload):
                    from .notebook_photo_pair_reservation import TariffAdmission, enforce_pair_reservation

                    admitted = enforce_pair_reservation(db, family.id, child.id, job.id,
                                                        db.get(ProviderConfig, 1, populate_existing=True), dispatch=True)
                    if isinstance(admitted, TariffAdmission):
                        if admitted.dispatch is None:
                            raise ProviderError("Die Foto-Tarifprüfung ist nicht verfügbar.")
                        photo_tariff = admitted.dispatch
                        config_values["reserve_micros"] = admitted.usd_micros
            # Release the DB transaction before the bounded external request.
            db.rollback()
        groups = payload.get("selected_groups") or []
        if (mixed_entry is None and mixed_source_probe is None and function == "package" and payload.get("package_partition") is not None
                and config_values["provider"] == "openrouter" and not synthetic
                and len(groups) == 1 and groups[0].get("subject") == "Mathematik"
                and (payload.get("visual_context") or {}).get("required") is True
                and payload.get("learning_entry")):
            from .package_fraction_plan import EXHAUSTED as FRACTION_EXHAUSTED
            from .package_fraction_plan import INVALID as FRACTION_INVALID
            from .package_fraction_plan import UNCLEAR as FRACTION_UNCLEAR
            from .package_fraction_reservation import INVALID as FRACTION_RESERVATION_INVALID
            from .package_fraction_reservation import prepare as prepare_fraction_package

            # The reservation is committed before dispatch. It rechecks the
            # session and source snapshot under the existing Child lock.
            try:
                with DB.begin() as reservation_db:
                    payload = prepare_fraction_package(reservation_db, job_id, payload)
            except ValueError as error:
                if error.args not in ((FRACTION_EXHAUSTED,), (FRACTION_INVALID,), (FRACTION_UNCLEAR,),
                                      (FRACTION_RESERVATION_INVALID,)):
                    raise
                raise ProviderError(error.args[0], code="invalid_output") from None
            fraction_plan = payload.get("package_fraction_plan")
            if fraction_plan is not None:
                payload = {**payload, "visual_context": {**payload["visual_context"],
                           "package_fraction_plan": copy.deepcopy(fraction_plan)}}
        if circuit_entry is not None or mixed_entry is not None:
            # The deterministic output is built after taking the child lock.
            data = None
        elif synthetic and not fixture:
            data = sample_unit(variant, feedback[0] if feedback else "normal")
            if payload["review"]:
                from .coaching import synthetic_report

                with DB() as db:
                    data = synthetic_report(db, db.get(LearningUnit, job.payload["review_of"]), "check")["next_unit"]
            elif function == "unit":
                from .synthetic import with_demo_visuals

                data = with_demo_visuals(data, payload)
        else:
            provider_requested = True
            request_config = ProviderConfig(**config_values)
            request_config._selected_route = route_snapshot
            result = request_provider(
                request_config, function, payload, image_bytes, synthetic_fixture=fixture_value,
                **({"mixed_source_probe": mixed_source_probe["wire"]} if mixed_source_probe else {}),
                **({"_private_photo": private_photo} if private_photo is not None else {}),
                **({"_photo_tariff": photo_tariff} if photo_tariff is not None else {}),
                **({"_private_package": private_package} if private_package is not None else {}),
            )
            data = result.data
        with DB.begin() as db:
            if private_photo is not None:
                from .private_pilot_worker import publication_job

                job = publication_job(db, job_id, request_config, private_photo, countercheck=False)
            elif private_package is not None:
                from .private_pilot_package_worker import publication_job as private_package_job

                job = private_package_job(db, job_id, request_config, private_package, result)
            else:
                job = db.get(Job, job_id)
            if not job or job.status != "running":
                return
            job_config(db, job)
            locked_extract_units = None
            if job.kind == "extract" and isinstance(job.payload.get("material_id"), str):
                from .materials import lock_material_units

                locked_extract_units = lock_material_units(db, job.child_id, job.payload["material_id"])
            if not db.execute(update(Child).where(Child.id == job.child_id).values(grade=Child.grade)).rowcount:
                return
            db.refresh(job)
            if job.status != "running":
                return
            lock_extraction_authority(db, job)
            if private_package is not None:
                from .private_pilot_package_worker import lock_result_authority

                lock_result_authority(db, job, request_config, private_package, result)
            validate_job(db, job)
            if job.kind == "unit":
                from .notebook_auto import lock_publication_session

                lock_publication_session(db, job)
            validate_submission_authority(db, job)
            validate_first(db, job)
            private_first_without_tariff = False
            bounded_publication_usd = None
            if photo_tariff is not None:
                from .schulbuddy import lock_installation_for_commit, lock_provider_for_commit

                # Revalidate the committed pair while the job is running and
                # still has the original photo revision. These locks are held
                # for the rest of the publication transaction.
                lock_provider_for_commit(db)
                lock_installation_for_commit(db)
                validate_job(db, job)
                validate_first(db, job)
                bounded_publication_usd = check_extract_publication(db, job, fixture)
                if bounded_publication_usd != photo_tariff.usd_micros:
                    raise ProviderError("Die Foto-Kostenreservierung wurde während der Erkennung geändert.")
            if private_photo is not None:
                from .private_pilot_first_photo_admission import checked_staged_first_photo
                from .schulbuddy import lock_installation_for_commit, lock_provider_for_commit

                # The exact private proof requires running/reserved. Hold the
                # original publication locks and validate before mutating it.
                lock_provider_for_commit(db)
                lock_installation_for_commit(db)
                validate_job(db, job)
                validate_first(db, job)
                check_extract_publication(db, job, fixture)
                private_first_without_tariff = checked_staged_first_photo(
                    db, job, db.get(Child, job.child_id).family_id,
                ) is not None
            from .material_actions import validate_reprocess_job

            validate_reprocess_job(db, job)
            if job.payload.get("exam_scan_id"):
                from .exam_review import validate_scan_job

                validate_scan_job(db, job)
            from .homework import validate_practice_job

            validate_practice_job(db, job)

            if job.payload.get("exam_round_id"):
                from .exams import guard_preparation

                guard_preparation(db, job)
            if job.payload.get("exam_review_practice"):
                from .exam_review import validate_practice_job as validate_exam_practice

                validate_exam_practice(db, job)
            material = db.get(Material, job.payload["material_id"]) if job.payload.get("material_id") else None
            assignment = db.get(Assignment, job.payload["assignment_id"]) if job.payload.get("assignment_id") else None
            if job.payload.get("material_id") and (
                not material or material.revision != job.payload.get("material_revision")
            ):
                raise ProviderError(
                    "Das Material wurde während der Verarbeitung geändert. Ausgabe wurde nicht übernommen."
                )
            if job.payload.get("assignment_id") and (
                not assignment or assignment.source_status != "confirmed" or assignment.revision != job.payload.get("assignment_revision")
            ):
                raise ProviderError(
                    "Das Elternziel wurde während der Verarbeitung geändert. Ausgabe wurde nicht übernommen."
                )
            if assignment:
                from .material_tasks import homework_note_supported

                if not homework_note_supported(db, assignment):
                    raise ProviderError("Die Hausaufgabenquelle wurde während der Verarbeitung geändert. Ausgabe wurde nicht übernommen.")
            if job.kind == "unit" and job.payload.get("notebook_practice"):
                from .notebook_practice import guard

                source_pages = guard(db, db.get(Child, job.child_id), job.payload)
            if job.kind in ("unit", "package"):
                from .learning_entry import guard_entry_context

                guard_entry_context(db, db.get(Child, job.child_id), payload, source_pages)
            if job.kind == "package":
                # Sources/parent goals remain strict; midnight/time exhaustion
                # retains a learning path instead of creating extra obligations.
                from .school_day import save_package, validate_package_sources

                day, _ = validate_package_sources(db, job)
                circuit_context = None
                if circuit_entry is not None:
                    from .package_part_output import validate as validate_part_output
                    from .package_partitions import check_plan
                    from .physics_circuit_entry_receipt import prepare as prepare_circuit
                    from .providers import Result as LocalResult
                    from .school_preparation import _state

                    plan = _state(day).get("package_plan") or {}
                    current_child = db.get(Child, job.child_id, populate_existing=True)
                    try:
                        if not check_plan(db, day, current_child, plan):
                            raise ValueError("Die belegte Teilrunde wurde geändert.")
                        data, circuit_context = prepare_circuit(db, current_child, circuit_entry, payload, novelty_prompts, plan)
                        validate_part_output(data)
                    except (ValueError, KeyError, TypeError) as error:
                        raise ProviderError("Der belegte Stromkreis-Einstieg wurde geändert. Bitte neu vorbereiten.",
                                            code="invalid_output") from error
                    result = LocalResult(data, 0, 0, 0, cost_source="local")
                mixed_context = None
                if mixed_entry is not None:
                    from .package_mixed_fraction_authority import recheck_current
                    from .package_mixed_fraction_evidence import REVISION as MIXED_REVISION
                    from .package_mixed_fraction_receipt import ERROR as MIXED_ERROR
                    from .providers import Result as LocalResult
                    from .school_preparation import _state

                    plan = _state(day).get("package_plan") or {}
                    try:
                        data, marker = recheck_current(db, job, plan,
                            {"output": mixed_entry[0], "marker": mixed_entry[1]})
                    except ValueError as error:
                        if error.args != (MIXED_ERROR,):
                            raise
                        raise ProviderError(MIXED_ERROR, code="invalid_output") from None
                    mixed_context = {"learning_entry": {"mixed_fraction_entry_local": marker}}
                    result = LocalResult(data, 0, 0, 0, cost_source="local")
                mixed_probe_context = None
                if mixed_source_probe is not None:
                    from .package_mixed_fraction_receipt import ERROR as MIXED_ERROR
                    from .package_mixed_fraction_snapshot import SOURCE_PROBE, checked_source_probe
                    from .package_mixed_fraction_wire import INVALID as MIXED_PROBE_ERROR
                    from .school_preparation import _state

                    plan = _state(day).get("package_plan") or {}
                    marker = mixed_source_probe["marker"]
                    try:
                        checked_source_probe(db, job, plan, marker, data)
                    except ValueError as error:
                        if error.args not in ((MIXED_ERROR,), (MIXED_PROBE_ERROR,)):
                            raise
                        raise ProviderError(MIXED_PROBE_ERROR, code="invalid_output") from None
                    mixed_probe_context = {"learning_entry": {SOURCE_PROBE: marker}}
                if payload.get("package_fraction_plan") is not None:
                    from .package_fraction_reservation import validate_result as validate_fraction_result

                    try:
                        validate_fraction_result(db, job_id, payload, data)
                    except ValueError as error:
                        from .package_fraction_plan import INVALID as FRACTION_INVALID
                        from .package_fraction_plan import UNCLEAR as FRACTION_UNCLEAR
                        from .package_fraction_reservation import INVALID as FRACTION_RESERVATION_INVALID

                        if error.args not in ((FRACTION_INVALID,), (FRACTION_UNCLEAR,), (FRACTION_RESERVATION_INVALID,)):
                            raise
                        raise ProviderError(error.args[0], code="invalid_output") from None
                from .package_decimal_addition import validate_history as validate_decimal_history

                validate_decimal_history(db, job.child_id, data)
                from .package_multiples_sequence import validate_history as validate_sequence_history

                validate_sequence_history(db, job.child_id, data, ignore_job_ids=(job.id,))
                if job.payload.get("package_partition") is not None:
                    from .package_partitions import InvalidPartOutput, store_validated_part
                    from .school_preparation import _state, _write
                    from .visual_references import validate_output as validate_visual_output

                    day = db.get(SchoolDay, job.payload["school_day_id"])
                    state = _state(day)
                    plan = state["package_plan"]
                    try:
                        state = store_validated_part(state, plan, job.payload["package_partition"], data,
                            job_id=job.id, provider="local" if circuit_context or mixed_context else config_values["provider"],
                            model=MIXED_REVISION if mixed_context else circuit_entry["revision"] if circuit_context else config_values["model"],
                            config_revision=config_values["revision"], context=mixed_probe_context or mixed_context or circuit_context or {
                                **{key: payload[key] for key in ("visual_context", "learning_entry") if key in payload},
                                **({"catalog_assignment": result.catalog_assignment} if result and result.catalog_assignment else {})})
                    except InvalidPartOutput as error:
                        raise ProviderError("Die erzeugte Teilrunde konnte nicht sicher geprüft werden.",
                                            code="invalid_output") from error
                    try:
                        if not circuit_context and not mixed_context and not mixed_probe_context:
                            validate_visual_output(db, data, payload)
                    except ValueError as error:
                        raise ProviderError("Die Grafik der Teilrunde konnte nicht sicher geprüft werden.",
                                            code="invalid_output") from error
                    _write(day, state)
                    job.result = {"school_day_id": day.id, "package_partition": job.payload["package_partition"],
                                  "completed_parts": len(state["package_outputs"]), "total_parts": len(plan["parts"])}
                elif not defer_package(db, job):
                    save_package(
                        db,
                        job,
                        data,
                        synthetic=synthetic,
                        provider=config_values["provider"],
                        model=config_values["model"],
                    )
                    from .visual_references import remember as remember_visuals

                    for unit_id, unit_data in zip(job.result["unit_ids"], data["units"], strict=True):
                        remember_visuals(db, db.get(LearningUnit, unit_id), unit_data, payload)
                        from .learning_entry import remember_generated

                        remember_generated(db, db.get(LearningUnit, unit_id), payload, group_id=unit_data["group_id"])
            elif job.kind == "extract":
                if not material or material.confirmed:
                    raise ProviderError("Material wurde zwischenzeitlich entfernt oder bereits bestätigt.")
                from .materials import material_unit_query
                from .private_images import read

                if (material.child_id != job.child_id or locked_extract_units is None
                        or locked_extract_units
                        or db.scalar(material_unit_query(job.child_id, material.id).limit(1)) is not None):
                    raise ProviderError("Die Heftseite ist bereits mit einer Lernrunde verknüpft und wird nicht überschrieben.")
                if not image_bytes or read(material.path) != image_bytes:
                    raise ProviderError("Das gespeicherte Foto wurde während der Erkennung geändert.")
                from .extraction import IncompleteTranscription, validate_material

                try:
                    data = validate_material(data, image_bytes)
                except IncompleteTranscription as error:
                    raise ProviderError(str(error)) from None
                from .source_lineage import extraction_receipt, save_snapshot

                save_snapshot(db, material, "before_extraction")
                for key in ("subject", "topic", "content", "uncertainties", "homework", "legibility", "source_blocks", "visual_observations"):
                    setattr(material, key, data.get(key, []) if key == "visual_observations" else data[key])
                from .material_review import VISUAL_OVERFLOW_WARNING

                material.quality_warnings = [warning for warning in (material.quality_warnings or [])
                                             if warning != VISUAL_OVERFLOW_WARNING]
                material.status = "unreadable" if data["legibility"] == "unreadable" else "review"
                material.extraction_provider = config_values["provider"]
                material.extraction_model = config_values["model"]
                source_version = save_snapshot(db, material, "extraction", extraction_receipt(db, job, config_values, image_bytes, result), allow_empty=True)
                job.result = {"material_id": material.id, "source_snapshot_id": source_version.id if source_version else None}
                record(db, job.child_id, "material_extracted", {"uncertainty_count": len(data["uncertainties"])})
            else:
                source_pages = unit_sources(db, job)
                from .package_decimal_addition import validate_history as validate_decimal_history

                validate_decimal_history(db, job.child_id, {"units": [data]})
                if not source_pages and material:
                    source_pages = [material]
                if job.payload.get("notebook_practice"):
                    from .notebook_practice import validate_output

                    validate_output(db, db.get(Child, job.child_id), job.payload, data)
                if unit_novelty.applies(job, material):
                    unit_novelty.validate_output(db, job.child_id, source_pages, data)
                    from .material_fraction_expansions import KEY as MATERIAL_EXPANSION_PLAN
                    from .material_fraction_expansions import validate_history as validate_material_expansion_history

                    if MATERIAL_EXPANSION_PLAN in payload:
                        validate_material_expansion_history(payload, data,
                            unit_novelty.previous_prompts(db, job.child_id, source_pages))
                    from .notebook_fraction_expansions import CURRENT_ERROR as EXPANSION_HISTORY_CHANGED
                    from .notebook_fraction_expansions import KEY as EXPANSION_PLAN
                    from .notebook_fraction_expansions import validate_history as validate_expansion_history

                    if EXPANSION_PLAN in payload:
                        try:
                            validate_expansion_history(payload, data,
                                unit_novelty.previous_prompts(db, job.child_id, source_pages))
                        except ValueError as error:
                            if error.args != (EXPANSION_HISTORY_CHANGED,):
                                raise
                            raise ProviderError(error.args[0], code="source_changed") from None
                    from .notebook_fraction_comparison import CURRENT_ERROR as COMPARISON_HISTORY_CHANGED
                    from .notebook_fraction_comparison import KEY as COMPARISON_PLAN
                    from .notebook_fraction_comparison import validate_history as validate_comparison_history

                    if COMPARISON_PLAN in payload:
                        try:
                            validate_comparison_history(payload, data,
                                unit_novelty.previous_questions(db, job.child_id, source_pages))
                        except ValueError as error:
                            if error.args != (COMPARISON_HISTORY_CHANGED,):
                                raise
                            raise ProviderError(error.args[0], code="source_changed") from None
                    from .notebook_fraction_compositions import CURRENT_ERROR as COMPOSITION_HISTORY_CHANGED
                    from .notebook_fraction_compositions import KEY as COMPOSITION_PLAN
                    from .notebook_fraction_compositions import validate_history as validate_composition_history
                    from .unit_multiples_common import KEY as MULTIPLES_PLAN
                    from .unit_multiples_common import validate_history as validate_multiples_history

                    if COMPOSITION_PLAN in payload:
                        try:
                            validate_composition_history(payload, data,
                                unit_novelty.previous_prompts(db, job.child_id, source_pages))
                        except ValueError as error:
                            if error.args != (COMPOSITION_HISTORY_CHANGED,):
                                raise
                            raise ProviderError(error.args[0], code="source_changed") from None
                    if MULTIPLES_PLAN in payload:
                        validate_multiples_history(payload, data,
                            unit_novelty.previous_prompts(db, job.child_id, source_pages))
                if review_composition is not None:
                    from .fraction_practice_plan import CURRENT_ERROR as REVIEW_HISTORY_CHANGED
                    from .review_fraction_compositions import validate as validate_review_composition

                    try:
                        validate_review_composition(db, job, db.get(Child, job.child_id), material, source_pages,
                            request_config, route_snapshot, payload, data, review_composition)
                    except ValueError as error:
                        if error.args != (REVIEW_HISTORY_CHANGED,):
                            raise
                        raise ProviderError(error.args[0], code="source_changed") from None
                if job.payload.get("review_of"):
                    from .coaching import validate_new_round

                    validate_new_round(db, db.get(LearningUnit, job.payload["review_of"]), data)
                if job.payload.get("homework_practice"):
                    from .homework import practice_exclusions, validate_practice_output

                    if data["subject"].casefold() != material.subject.casefold() or data["topic"].casefold() != material.topic.casefold():
                        raise ProviderError("Die neue Lernrunde weicht vom bestätigten Hausaufgabenstoff ab.")
                    validate_practice_output(data, practice_exclusions(db, material))
                if job.payload.get("exam_round_id"):
                    from .exams import validate_prepared_output

                    validate_prepared_output(db, job, data)
                if job.payload.get("exam_review_practice"):
                    from .exam_review import validate_practice_output as validate_exam_practice_output

                    validate_exam_practice_output(db, job, data)
                goal = (
                    db.get(Assignment, job.payload.get("assignment_id")) if job.payload.get("assignment_id") else None
                )
                if goal and data["subject"].casefold() != goal.subject.casefold():
                    raise ProviderError(
                        "Die erzeugte Einheit weicht vom verbindlichen Fach ab. Bitte den Auftrag präzisieren."
                    )
                unit = LearningUnit(
                    child_id=job.child_id,
                    material_id=material.id if material else None,
                    assignment_id=job.payload.get("assignment_id"),
                    goal_revision=job.payload.get("assignment_revision"),
                    review_of=job.payload.get("review_of"),
                    learning_root_id=job.payload.get("learning_root_id"),
                    round_kind="spaced_review" if job.payload.get("review_of") else "learning",
                    not_before=job.payload.get("not_before"),
                    introduction_seen=bool(job.payload.get("review_of")),
                    subject=data["subject"],
                    subject_id=(job.payload.get("notebook_practice") or {}).get("subject_id"),
                    topic=data["topic"],
                    explanation=data["explanation"],
                    questions=data["questions"],
                    synthetic=synthetic,
                    provider="synthetic" if synthetic and not fixture else config_values["provider"],
                    model="fixed-fractions-v1" if synthetic and not fixture else config_values["model"],
                )
                db.add(unit)
                db.flush()
                from .visual_references import remember as remember_visuals

                remember_visuals(db, unit, data, payload)
                for source in source_pages:
                    db.add(UnitSource(unit_id=unit.id, material_id=source.id, revision=source.revision))
                db.flush()
                from .learning_entry import remember_generated

                remember_generated(db, unit, payload)
                if job.payload.get("exam_round_id"):
                    from .exams import attach_prepared_unit

                    attach_prepared_unit(db, job, unit)
                if job.payload.get("exam_review_practice"):
                    from .exam_review import attach_practice_unit

                    attach_practice_unit(db, job, unit)
                job.result = {"unit_id": unit.id}
                record(
                    db,
                    job.child_id,
                    "unit_created",
                    {"subject": unit.subject, "topic": unit.topic, "synthetic": synthetic},
                    unit.id,
                )
            usage = db.scalar(select(Usage).where(Usage.job_id == job.id))
            if result and result.catalog_assignment:
                from .catalog_ai import remember

                if job.kind == "extract" and material:
                    remember(db, "material", material, result.catalog_assignment)
                else:
                    unit_ids = (job.result or {}).get("unit_ids") or [(job.result or {}).get("unit_id")]
                    for unit_id in unit_ids:
                        if unit_id and (saved_unit := db.get(LearningUnit, unit_id)):
                            remember(db, "unit", saved_unit, result.catalog_assignment)
            # Flush the optimistic job transition before locking Usage. The
            # interrupted-job reaper takes Job -> Usage in the same order.
            job.status = "completed"
            job.finished = int(now())
            if job.kind == "extract":
                from .schulbuddy import lock_installation_for_commit, lock_provider_for_commit

                with db.no_autoflush:
                    lock_provider_for_commit(db)
                    if usage:
                        settle(db, usage, result)
                    lock_installation_for_commit(db)
                db.flush()
                if not private_first_without_tariff:
                    validate_first(db, job)
                    validate_job(db, job)
                check_extract_publication(db, job, fixture, validated_usd=bounded_publication_usd)
            elif usage:
                settle(db, usage, result)
            if private_package is not None:
                from .private_pilot_package_worker import finish as finish_private_package

                finish_private_package(db, job, private_package)
    except Exception as exc:
        # Do not log provider bodies, prompts, photos, answers or credentials.
        message = (
            str(exc)
            if isinstance(exc, (ProviderError, HTTPException))
            else "Verarbeitung fehlgeschlagen. Der Betreiber kann den technischen Fehlercode prüfen."
        )
        if isinstance(exc, HTTPException):
            message = str(exc.detail)
        with DB.begin() as db:
            job = db.get(Job, job_id)
            if job and job.status == "running":
                job.status = "failed"
                from .job_failures import failure_code

                job.error = message[:500]
                job.error_code = failure_code(exc)
                job.finished = int(now())
                usage = db.scalar(select(Usage).where(Usage.job_id == job.id))
                if usage:
                    billed = result or getattr(exc, "billing_result", None)
                    if billed is None and not provider_requested:
                        from .providers import Result

                        billed = Result({}, 0, 0, 0, cost_source="cancelled")
                    settle(db, usage, billed, failed=True)
        log.warning("job_failed id=%s type=%s", job_id, type(exc).__name__)
    else:
        # A public illustration is a separate, bounded job. Its failure must
        # never change or retry the completed learning round.
        if kind == "unit":
            prepare_public_visuals(job_id)


def prepare_public_visuals(job_id):
    """Choose one applicable public build without retrying after an error."""
    try:
        from .public_image_jobs import prepare_missing_unit_image
        image_status = prepare_missing_unit_image(job_id)
    except Exception as exc:
        log.warning("public_image_not_prepared job=%s type=%s", job_id, type(exc).__name__)
        return
    if image_status is None:
        try:
            from .learning_assets import prepare_missing_unit_visual
            prepare_missing_unit_visual(job_id)
        except Exception as exc:
            log.warning("public_visual_not_prepared job=%s type=%s", job_id, type(exc).__name__)


def reap_interrupted(cutoff=None):
    """Interrupt still-stale jobs exactly once, without holding child locks.

    The candidate scan is only a hint. The status and timestamp are checked
    again by the atomic update, so a worker completing in between wins. Each
    job has a short independent transaction and unknown costs stay reserved.
    Asset builds have their own Child -> Build -> Job reaper.
    """
    cutoff = int(now()) - 240 if cutoff is None else cutoff
    with DB() as db:
        candidates = list(db.scalars(select(Job.id).where(
            Job.status == "running", Job.started < cutoff,
            or_(Job.kind.is_(None), Job.kind != "learning_asset"),
        ).order_by(Job.started, Job.id).limit(100)))
    count = 0
    for job_id in candidates:
        with DB.begin() as db:
            changed = db.execute(update(Job).where(
                Job.id == job_id, Job.status == "running", Job.started < cutoff,
                or_(Job.kind.is_(None), Job.kind != "learning_asset"),
            ).values(status="failed", error_code="interrupted", finished=int(now()),
                error="Worker wurde unterbrochen. Kein automatischer Wiederholungsversuch; mögliche Kosten bleiben reserviert."))
            if not changed.rowcount:
                continue
            usage = db.scalar(select(Usage).where(Usage.job_id == job_id))
            if usage:
                settle(db, usage, failed=True)
            count += 1
    return count


class _MaintenanceDeferred(Exception):
    """A concurrent action prevented a safe retention pass; retry later."""


@contextmanager
def _retention_transaction():
    from .erasure import journal_write_lock

    # All outbox commits must hold the same outer lock as a snapshot.
    with journal_write_lock():
        try:
            with DB.begin() as db:
                if db.bind.dialect.name == "postgresql":
                    # Defensive bound for unanticipated FK/cascade conflicts.
                    # This limits each lock wait, not total transaction time.
                    db.execute(text("SET LOCAL lock_timeout = '500ms'"))
                yield db
        except OperationalError as error:
            if getattr(error.orig, "sqlstate", None) not in {"55P03", "40P01"}:
                raise
            raise _MaintenanceDeferred from error


def _lock_expiring_family(db, family_id):
    """Lock the affected rows without waiting and recheck snapshot membership."""
    if db.bind.dialect.name != "postgresql":
        return db.get(Family, family_id)
    from .db import Membership, User

    child_rows = list(db.execute(select(Child.id, Child.user_id).where(Child.family_id == family_id).order_by(Child.id)))
    parent_ids = list(db.scalars(select(Membership.user_id).where(Membership.family_id == family_id).order_by(Membership.user_id)))
    user_ids = sorted({*parent_ids, *(row.user_id for row in child_rows)})
    token_condition = or_(Token.family_id == family_id, Token.user_id.in_(user_ids))
    token_ids = list(db.scalars(select(Token.id).where(token_condition).order_by(Token.id).with_for_update(nowait=True)))
    family = db.scalar(select(Family).where(Family.id == family_id).with_for_update(nowait=True).execution_options(populate_existing=True))
    if family is None or family.expires is None or family.expires >= int(now()):
        return None
    current_children = list(db.execute(select(Child.id, Child.user_id).where(Child.family_id == family_id).order_by(Child.id)))
    current_parents = list(db.scalars(select(Membership.user_id).where(Membership.family_id == family_id).order_by(Membership.user_id)))
    if current_children != child_rows or current_parents != parent_ids:
        raise _MaintenanceDeferred
    child_ids = [row.id for row in child_rows]
    unit_ids = list(db.scalars(select(LearningUnit.id).where(LearningUnit.child_id.in_(child_ids)).order_by(LearningUnit.id).with_for_update(nowait=True)))
    list(db.scalars(select(Child.id).where(Child.id.in_(child_ids)).order_by(Child.id).with_for_update(nowait=True)))
    if list(db.scalars(select(LearningUnit.id).where(LearningUnit.child_id.in_(child_ids)).order_by(LearningUnit.id))) != unit_ids:
        raise _MaintenanceDeferred
    list(db.scalars(select(User.id).where(User.id.in_(user_ids)).order_by(User.id).with_for_update(nowait=True)))
    list(db.scalars(select(Session.id).where(Session.user_id.in_(user_ids)).order_by(Session.id).with_for_update(nowait=True)))
    if list(db.scalars(select(Token.id).where(token_condition).order_by(Token.id))) != token_ids:
        raise _MaintenanceDeferred
    return family


def _claim_expiring_family_batch():
    """Advance a persistent cursor atomically, without holding the journal.

    An interrupted claimant only delays its unprocessed IDs until rotation.
    Family mutations later recheck all rows under the journal/DB locks.
    """
    with DB.begin() as db:
        if db.bind.dialect.name == "postgresql":
            from sqlalchemy.dialects.postgresql import insert
        elif db.bind.dialect.name == "sqlite":
            from sqlalchemy.dialects.sqlite import insert
        else:
            raise RuntimeError("Family retention requires PostgreSQL or SQLite")
        db.execute(insert(ServiceState).values(name=_FAMILY_CURSOR_LOCK, updated=0)
                   .on_conflict_do_nothing(index_elements=[ServiceState.name]))
        db.scalar(select(ServiceState).where(ServiceState.name == _FAMILY_CURSOR_LOCK).with_for_update())
        markers = list(db.scalars(select(ServiceState).where(ServiceState.name.like(_FAMILY_CURSOR_PREFIX + "%"))))
        if len(markers) > 1:
            raise RuntimeError("Ambiguous family retention cursor")
        cursor = markers[0].name.removeprefix(_FAMILY_CURSOR_PREFIX) if markers else ""
        # Existing installations can contain legacy IDs which predate the
        # current UUID-hex generator. PostgreSQL's Family.id is String(32);
        # retain the exact ID and accept every nonempty value fitting that
        # schema rather than stalling all retention on an older family.
        if markers and (not cursor or len(cursor) > 32):
            raise RuntimeError("Invalid family retention cursor")
        # Empty IDs cannot be represented as a cursor and cannot be journaled.
        # Surface the broken row separately; never let it prevent other work.
        expired = (Family.expires.is_not(None), Family.expires < int(now()))
        if db.scalar(select(Family.id).where(*expired, Family.id == "").limit(1)) is not None:
            log.error("Expired family has an unsupported ID; retention deferred for operator review")
        base = select(Family.id).where(*expired, Family.id != "")
        ids = list(db.scalars(base.where(Family.id > cursor).order_by(Family.id).limit(_FAMILY_RETENTION_BATCH)))
        remaining = _FAMILY_RETENTION_BATCH - len(ids)
        if remaining and cursor:
            ids.extend(db.scalars(base.where(Family.id <= cursor).order_by(Family.id).limit(remaining)))
        if ids:
            if any(not identifier or len(identifier) > 32 for identifier in ids):
                raise RuntimeError("Invalid expired family ID")
            if markers:
                db.delete(markers[0])
                db.flush()
            db.add(ServiceState(name=_FAMILY_CURSOR_PREFIX + ids[-1], updated=int(now())))
        return ids


def _expire_families():
    """Bound selection and release the journal after every family."""
    from .db import Membership, User
    from .erasure import flush_journal, request
    from .profile_images import deletion_paths

    ids = _claim_expiring_family_batch()
    for family_id in ids:
        # Reconciliation and journal authentication accept only canonical
        # IDs. Never delete a legacy-ID family without a replayable tombstone;
        # move past it so unrelated families and maintenance can proceed.
        if not re.fullmatch(r"[a-f0-9]{32}", family_id):
            log.error("Expired family has an unsupported ID; retention deferred for operator review")
            continue
        paths = []
        try:
            with _retention_transaction() as db:
                family = _lock_expiring_family(db, family_id)
                if family is None or family.expires is None or family.expires >= int(now()):
                    continue
                owners = list(db.scalars(select(Membership.user_id).where(Membership.family_id == family.id)))
                child_rows = list(db.execute(select(Child.id, Child.user_id).where(Child.family_id == family.id)))
                # remove_family journals every child/user and may journal the
                # remaining family members. Validate the complete locked set
                # before any cascade or billing mutation; do not disguise or
                # silently drop an unsupported identifier.
                identifiers = [family.id, *owners, *(value for row in child_rows for value in row)]
                if any(not isinstance(value, str) or not re.fullmatch(r"[a-f0-9]{32}", value)
                       for value in identifiers):
                    log.error("Expired family has an unsupported ID; retention deferred for operator review")
                    continue
                paths.extend(remove_family(db, family))
                db.flush()
                for user_id in owners:
                    if not db.scalar(select(Membership.id).where(Membership.user_id == user_id)):
                        paths.extend(deletion_paths(db, user_id))
                        request(db, "user", user_id)
                        db.execute(delete(User).where(User.id == user_id))
        except _MaintenanceDeferred:
            log.warning("Expired family retention deferred due to concurrent database activity")
            continue
        flush_journal()
        unlink_uploads(paths)


def _expire_learning_evidence(cutoff):
    """Serialize expiry against publication without holding other children's locks."""
    from .erasure import request

    candidates = select(LearningUnit.child_id).where(LearningUnit.created < cutoff).union(
        select(Activity.child_id).where(Activity.created < cutoff)
    ).subquery()
    with DB() as db:
        child_ids = list(db.scalars(select(candidates.c.child_id).order_by(candidates.c.child_id)))
    for child_id in child_ids:
        try:
            with _retention_transaction() as db:
                # A cascade may also clear a link from an unexpired round.
                # Use the same Unit -> Child order as the regular answer path.
                units = select(LearningUnit.id).where(LearningUnit.child_id == child_id).order_by(LearningUnit.id)
                before = list(db.scalars(units.with_for_update(nowait=True)))
                child = db.scalar(select(Child.id).where(Child.id == child_id).with_for_update(nowait=True))
                if child is None:
                    continue
                if list(db.scalars(units)) != before:
                    raise _MaintenanceDeferred
                expired = db.scalars(delete(LearningUnit).where(
                    LearningUnit.child_id == child_id, LearningUnit.created < cutoff,
                ).returning(LearningUnit.id))
                for unit_id in expired:
                    request(db, "unit", unit_id)
                db.execute(delete(Activity).where(Activity.child_id == child_id, Activity.created < cutoff))
        except _MaintenanceDeferred:
            log.warning("Learning evidence retention deferred due to concurrent database activity")


def _reminder_day_start(preferences):
    prefs = s.Preferences(**preferences)
    if not prefs.reminders:
        return None
    current = datetime.now(ZoneInfo(prefs.timezone))
    quiet = (prefs.quiet_start <= current.hour or current.hour < prefs.quiet_end
             if prefs.quiet_start > prefs.quiet_end
             else prefs.quiet_start <= current.hour < prefs.quiet_end)
    if quiet or current.weekday() not in prefs.weekdays or (prefs.pause_until and current.date() <= prefs.pause_until):
        return None
    return current.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()


def _prepare_learning_reminders():
    """Do not couple a busy child's in-app reminder to unrelated retention."""
    with DB() as db:
        candidates = [child_id for child_id, prefs in db.execute(select(Child.id, Child.preferences))
                      if _reminder_day_start(prefs) is not None]
    for child_id in candidates:
        try:
            with _retention_transaction() as db:
                row = db.scalar(select(Child).where(Child.id == child_id).with_for_update(nowait=True))
                start = _reminder_day_start(row.preferences) if row is not None else None
                if start is None or db.scalar(select(Message.id).where(
                        Message.child_id == child_id, Message.kind == "reminder", Message.created >= start)):
                    continue
                # Bundled, in-app reminders only; no sensitive lock-screen messages.
                db.add(Message(child_id=child_id, sender_id=None, kind="reminder",
                               body="Dein Lernplan ist bereit. Öffne ihn, wenn es für dich passt."))
        except _MaintenanceDeferred:
            log.debug("In-app learning reminder deferred due to concurrent database activity")


def maintenance():
    try:
        return _maintenance()
    except _MaintenanceDeferred:
        # Grades may already have committed in their own transactions before
        # the large pass. Publish their outbox even when that pass rolls back.
        from .erasure import flush_journal

        flush_journal()
        log.warning("Retention pass deferred due to concurrent database activity")
    except Exception:
        # Earlier independently committed retention work still needs its
        # outbox published; preserve the original failure if that also fails.
        from .erasure import flush_journal

        try:
            flush_journal()
        except Exception as error:
            log.error("Retention journal flush failed type=%s", type(error).__name__)
        raise


def _maintenance():
    from .learning_assets import reap_interrupted as reap_asset_jobs

    # Asset publication and expiry share Child -> Build locks. Do not inherit
    # unrelated commerce/family locks from the large maintenance transaction.
    reap_asset_jobs()
    reap_interrupted()
    from .grade_erasure import expire_grade_sources, expire_grades

    unresolved_grade_children = expire_grades(int(now()) - 365 * 86400)
    if unresolved_grade_children:
        log.warning("Grade retention requires source review for %d child accounts", len(unresolved_grade_children))
    expire_grade_sources(int(now()) - 7 * 86400, int(now()) - 365 * 86400, unresolved_grade_children)
    # Earlier per-grade transactions committed independently; publish before
    # potentially deferring or processing individual expired families.
    from .erasure import flush_journal

    flush_journal()
    _expire_families()
    paths = []
    repair_paths = []
    # This pass journals deletions and releases the journal before flushing.
    with _retention_transaction() as db:
        from .commerce import maintenance as commerce_maintenance
        from .operator_incidents import maintenance as incident_maintenance
        from .order_withdrawals import maintenance as withdrawal_maintenance

        withdrawal_maintenance(db)
        commerce_maintenance(db)
        repair_paths = incident_maintenance(db)
        for operation in db.scalars(
            select(OperatorJob).where(OperatorJob.status == "running", OperatorJob.started < int(now()) - 600)
        ):
            operation.status, operation.finished, operation.error = (
                "failed",
                int(now()),
                "Prüfung wurde unterbrochen. Keine automatische Wiederholung.",
            )
        db.execute(delete(OperatorJob).where(OperatorJob.created < int(now()) - 90 * 86400))
        db.execute(delete(Session).where(Session.expires < int(now()) - 7 * 86400))
        db.execute(delete(Token).where(Token.expires < int(now()) - 7 * 86400))
        db.execute(delete(GoogleFlow).where(GoogleFlow.expires < int(now())))
        db.execute(delete(RateBucket).where(RateBucket.expires < int(now())))
        # Operational metadata, not invoices or private learning content.
        from .db import ChildCostBucket

        period_cutoff = datetime.fromtimestamp(now() - 90 * 86400, timezone.utc).strftime("%Y-%m")
        db.execute(delete(ChildCostBucket).where(ChildCostBucket.period < period_cutoff))
        db.execute(delete(Audit).where(Audit.created < int(now()) - 180 * 86400))
        from .admin_users import purge_expired as purge_admin_user_operations

        purge_admin_user_operations(db)
        current_month = datetime.now(timezone.utc)
        oldest_period = f"{current_month.year - 1:04d}-{current_month.month:02d}"
        for bucket in db.scalars(select(UsageBucket)):
            period = bucket.id.rsplit(":", 1)[-1]
            if len(period) == 7 and period[4] == "-" and period.replace("-", "").isdigit() and period < oldest_period:
                db.delete(bucket)
        from .notebook_auto import purge_expired as purge_notebook_auto

        purge_notebook_auto(db, int(now()) - 365 * 86400)
        expired_pages = list(db.scalars(select(Material).where(Material.created < int(now()) - 365 * 86400)
                                       .order_by(Material.child_id, Material.id)))
        for child_id in sorted({m.child_id for m in expired_pages}):
            from .erasure import request
            from .material_actions import lock_units
            from .tutor import purge_source_turns
            from .unit_erasure import linked_ids, remove

            ids = [m.id for m in expired_pages if m.child_id == child_id]
            day_ids = {m.school_day_id for m in expired_pages if m.child_id == child_id and m.school_day_id}
            linked_before_child = lock_units(db, child_id, ids)
            child = db.scalar(select(Child).where(Child.id == child_id).with_for_update())
            if child is None or db.scalar(select(Job.id).where(Job.child_id == child_id,
                    Job.status.in_(("queued", "running")))):
                # Recheck during the next local maintenance pass, never retry AI.
                continue
            linked_after_child = linked_ids(db, child_id, ids)
            if set(linked_after_child).difference(linked_before_child):
                # Publication can add a linked Unit before we obtain Child.
                # Never acquire its Unit lock out of order or erase it while
                # an answer could own that Unit and be waiting for Child.
                log.warning("Page retention deferred after a concurrent learning-round change")
                continue
            remove(db, child, linked_after_child)
            from .source_lineage import purge_diagnostic_outputs

            purge_diagnostic_outputs(db, ids)
            purge_source_turns(db, ids, child_id=child_id)
            for material in db.scalars(select(Material).where(Material.child_id == child_id, Material.id.in_(ids))):
                if material.path:
                    paths.append(material.path)
                request(db, "material", material.id)
                db.delete(material)
            db.flush()
            from .school_preparation import sources_removed

            for day in db.scalars(select(SchoolDay).where(SchoolDay.child_id == child_id, SchoolDay.id.in_(day_ids))):
                day.revision += 1
                sources_removed(db, day)
        from .exam_models import Exam
        from .exam_review import purge_expired as purge_expired_exams

        exam_cutoff = int(now()) - 365 * 86400
        purge_expired_exams(db, exam_cutoff)
        db.execute(delete(Exam).where(Exam.updated < exam_cutoff))
        from .child_cost_controls import purge_expired as purge_old_cost_changes
        from .learning_assets import purge_expired as purge_old_asset_instances
        from .source_lineage import expire_diagnostic_outputs
        from .visual_reference_models import UnitVisualPosition

        purge_old_asset_instances(db)
        purge_old_cost_changes(db)
        expire_diagnostic_outputs(db, int(now()) - 86400)
        db.execute(delete(UnitVisualPosition).where(UnitVisualPosition.updated < int(now()) - 30 * 86400))
        from .db import (
            LanguageProject,
            VocabularyCollection,
            VocabularyImport,
            VocabularyItem,
        )
        from .erasure import request as request_erasure

        db.execute(delete(LanguageProject).where(LanguageProject.created < int(now()) - 365 * 86400))
        for model, scope in ((VocabularyImport, "vocab_import"), (VocabularyItem, "vocab_item"),
                             (VocabularyCollection, "vocab_set")):
            expired_ids = db.scalars(delete(model).where(model.created < int(now()) - 365 * 86400).returning(model.id))
            for identifier in expired_ids:
                request_erasure(db, scope, identifier)
        from .message_retention import purge_expired as purge_expired_messages

        purge_expired_messages(db, int(now()))
        from .conversation_retention import purge_expired as purge_expired_conversations

        purge_expired_conversations(db, int(now()))
        from .homework import clear_drafts

        clear_drafts(db)
        from .catalog_models import CatalogRefresh, LearningTipContext, LearningTipInteraction

        db.execute(delete(LearningTipInteraction).where(LearningTipInteraction.created < int(now()) - 365 * 86400))
        db.execute(delete(LearningTipContext).where(LearningTipContext.created < int(now()) - 365 * 86400))
        db.execute(delete(CatalogRefresh).where(CatalogRefresh.child_id.is_not(None),
            CatalogRefresh.updated < int(now()) - 30 * 86400, CatalogRefresh.status != "queued"))
        db.execute(delete(SchoolDay).where(SchoolDay.created < int(now()) - 365 * 86400))
        from .preparation_retention import purge as purge_preparation_receipts

        purge_preparation_receipts(db, int(now()))
    from .erasure import flush_journal, prune_journal, prune_orphan_images

    flush_journal()
    # Also remove interrupted export files. Uploads have independent DB
    # ownership; unfinished writes are never served from the webroot.
    exports = settings.data_dir / "exports"
    if exports.is_dir():
        for pattern in ("family-*.zip", "child-*.zip"):
            for file in exports.glob(pattern):
                try:
                    if file.stat().st_mtime < now() - 3600:
                        file.unlink(missing_ok=True)
                except FileNotFoundError:
                    # A completed response may remove it concurrently.
                    pass
    unlink_uploads(paths)
    # Expire after page cascades and their file cleanup, in independent
    # transactions so a busy child does not block unrelated families.
    _expire_learning_evidence(int(now()) - 365 * 86400)
    flush_journal()
    _prepare_learning_reminders()
    # Only our fixed flat patch namespace, never an arbitrary stored path.
    repair_root = (settings.data_dir / "operator-repairs").resolve()
    for value in repair_paths:
        path = Path(value)
        if not path.is_symlink() and path.resolve().parent == repair_root and re.fullmatch(r"[a-f0-9]{32}\.patch", path.name):
            path.unlink(missing_ok=True)
    with DB() as db:
        prune_orphan_images(db)
        state = db.get(ServiceState, "erasure_compaction")
        compact = not state or now() - state.updated > 86400
    if compact:
        prune_journal()
        with DB.begin() as db:
            state = db.get(ServiceState, "erasure_compaction")
            if state:
                state.updated = int(now())
            else:
                db.add(ServiceState(name="erasure_compaction", updated=int(now())))
    with DB.begin() as db:
        from .family_calls import maintenance as expire_family_calls

        expire_family_calls(db)
    from .ready_notifications import advance_one as recover_ready_notices

    recover_ready_notices()
    with DB.begin() as db:
        prepare_notifications(db)


def stop(*_):
    global running
    running = False


def main():
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    init_db()
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    last_maintenance = 0
    last_heartbeat = 0
    last_market_check = 0
    while running:
        try:
            if now() - last_heartbeat > 10:
                with DB.begin() as db:
                    state = db.get(ServiceState, "worker")
                    if state:
                        state.updated = int(now())
                    else:
                        db.add(ServiceState(name="worker", updated=int(now())))
                last_heartbeat = now()
            # Refresh before schedulers: a stale quote can make a scheduler
            # fail, so refreshing only after it would never heal the loop.
            if now() - last_market_check > 60:
                from .market_data import refresh_if_due as refresh_market_data

                refresh_market_data()
                last_market_check = now()
            from .operator_probe import work_one

            if work_one(lambda: running):
                continue
            deliver_one(DB)
            from .school_preparation import advance_one

            if advance_one():
                with DB.begin() as db:
                    prepare_notifications(db)
            from .material_review import advance_one as advance_material_review

            advance_material_review()
            from .notebook_auto import advance_one as advance_notebook_rounds

            advance_notebook_rounds()
            from .exam_review import advance_scan_one

            advance_scan_one()
            if now() - last_maintenance > 60:
                maintenance()
                from .ai_accounting import reconcile_one

                reconcile_one()
                from .parent_insights import schedule_one

                schedule_one()
                from .public_image_review import backfill_one as backfill_image_review

                backfill_image_review()
                last_maintenance = now()
            with DB() as db:
                job_id = claim(db)
            if job_id:
                process(job_id)
                # Persisted completion is visible immediately, even when the
                # next provider job takes longer than the maintenance interval.
                with DB.begin() as db:
                    prepare_notifications(db)
            else:
                from .catalog_jobs import work_one as refresh_tips

                if not refresh_tips():
                    time.sleep(1)
        except Exception as exc:
            log.error("worker_error type=%s", type(exc).__name__)
            from .operator_incidents import record_api_failure

            record_api_failure(exc)
            time.sleep(3)


if __name__ == "__main__":
    main()
