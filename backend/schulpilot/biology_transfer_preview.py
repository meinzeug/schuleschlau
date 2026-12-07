"""Read-only evidence for transfer after a tipped longer photosynthesis round."""
import math

from sqlalchemy import select

from .attempt_order import question_order
from .biology_followup_plan import CORE, ENTRY_PROMPTS, LONGER_REVISION, longer_plan, plan_light_transfer
from .db import Activity, Attempt, AttemptAssessment, Child, LearningUnit, Material, UnitSource
from .visual_reference_models import UnitVisualSnapshot
from .visual_references import digest, with_visual_context


def _current_assisted_attempt(db, unit_id, question):
    attempts = list(db.scalars(select(Attempt).where(
        Attempt.unit_id == unit_id, Attempt.question_id == question["id"]).limit(101)))
    if not attempts or len(attempts) > 100 or any(
        not isinstance(row.created, (int, float)) or not math.isfinite(row.created) for row in attempts
    ):
        return None
    stamps = [question_order(row)[:2] for row in attempts]
    if len(set(stamps)) != len(stamps):
        return None
    row = max(attempts, key=question_order)
    support = row.evaluation.get("support_reasons") if isinstance(row.evaluation, dict) else None
    if (row.outcome != "correct" or row.assisted is not True or row.answer != question["answer"]
            or not isinstance(support, list) or "hint" not in support):
        return None
    # An edited judgment needs its own proven replay path. The historical
    # assistant-supported answer must not stand in for the revised assessment.
    if db.scalar(select(AttemptAssessment.id).where(AttemptAssessment.attempt_id == row.id).limit(1)):
        return None
    return {"id": row.id, "question_id": row.question_id, "outcome": row.outcome, "assisted": row.assisted}


def _candidate(db, child_id, unit_id):
    """Return a display-only proposal for an already authorized child scope.

    This does not authorize the caller, save a new unit, score a response, or
    make an AI call. A future creator must repeat the checks under write locks.
    """
    child = db.get(Child, child_id, populate_existing=True)
    unit = db.get(LearningUnit, unit_id, populate_existing=True)
    if (not child or not unit or unit.child_id != child.id or unit.synthetic
            or unit.provider != "local" or unit.model != LONGER_REVISION
            or unit.round_kind != "study_block" or unit.status != "completed"
            or unit.subject != "Biologie" or not unit.school_day_id or not isinstance(unit.questions, list)
            or len(unit.questions) not in (4, 5) or any(not isinstance(q, dict) for q in unit.questions)):
        return None
    previous_units = list(db.scalars(select(LearningUnit).where(
        LearningUnit.child_id == child.id, LearningUnit.school_day_id == unit.school_day_id,
        LearningUnit.id != unit.id).limit(2)))
    if len(previous_units) != 1:
        return None
    entry = previous_units[0]
    if (entry.status != "completed" or entry.subject != unit.subject or not isinstance(entry.questions, list)
            or any(not isinstance(q, dict) for q in entry.questions)
            or [q.get("prompt") for q in entry.questions] != list(ENTRY_PROMPTS)):
        return None

    def bindings(identifier):
        return list(db.execute(select(UnitSource.material_id, UnitSource.revision).where(
            UnitSource.unit_id == identifier).limit(2)))

    pinned = bindings(unit.id)
    if len(pinned) != 1 or pinned != bindings(entry.id):
        return None
    material_id, revision = pinned[0]
    material = db.get(Material, material_id, populate_existing=True)
    if (not material or material_id != unit.material_id or material.child_id != child.id
            or material.school_day_id != unit.school_day_id or material.revision != revision
            or material.subject != "Biologie" or material.purpose != "notebook" or not material.confirmed):
        return None
    try:
        payload = with_visual_context(db, child, {
            "required_subject": unit.subject, "required_topic": unit.topic,
            "study_block": {"mode": "understand", "question_count": len(unit.questions)},
        }, [material])
    except ValueError:
        return None
    source_rows = payload["visual_context"]["sources"]
    prior_sources = {(material_id, revision)}
    saved = longer_plan(payload, list(ENTRY_PROMPTS), prior_sources=prior_sources)
    snapshot = db.get(UnitVisualSnapshot, unit.id, populate_existing=True)
    if (not saved or len(source_rows) != 1 or not snapshot or snapshot.status != "ready"
            or snapshot.source_signature != digest([[material_id, revision, source_rows[0]["content"]]])):
        return None
    for question, canonical in zip(unit.questions, saved["tasks"], strict=True):
        if (any(question.get(key) != canonical[key] for key in CORE)
                or question.get("hints") != canonical["hints"]
                or question.get("explanation") != canonical["source_excerpt"]):
            return None
    question = next((task for task in saved["tasks"] if task["fact_id"] == "light_needed"), None)
    if not question:
        return None
    attempt = _current_assisted_attempt(db, unit.id, question)
    if not attempt:
        return None
    candidate = plan_light_transfer(saved, payload, list(ENTRY_PROMPTS), prior_sources=prior_sources,
                                    previous_attempt=attempt,
                                    seen_prompts=[q["prompt"] for q in unit.questions])
    if not candidate:
        return None
    return {**candidate, "token": digest([unit.id, candidate, attempt["id"]])}


_EVENT = "biology_transfer_answer"


def _saved_response(db, child_id, unit_id, candidate):
    rows = list(db.scalars(select(Activity).where(
        Activity.child_id == child_id, Activity.unit_id == unit_id, Activity.kind == _EVENT).limit(2)))
    if not rows:
        return None
    detail = rows[0].detail
    if (len(rows) != 1 or not isinstance(detail, dict) or detail.get("token") != candidate["token"]
            or type(detail.get("option")) is not int or not 0 <= detail["option"] < len(candidate["question"]["options"])):
        raise ValueError("Die gespeicherte Folgeantwort passt nicht mehr.")
    return detail["option"]


def _result(candidate, option):
    question = candidate["question"]
    return {"option": option, "correct": question["options"][option] == question["answer"],
            "explanation": candidate["source_excerpt"]}


def preview(db, child_id, unit_id):
    candidate = _candidate(db, child_id, unit_id)
    if not candidate:
        return None
    try:
        stored_option = _saved_response(db, child_id, unit_id, candidate)
    except ValueError:
        return None
    result = {key: candidate["question"][key] for key in ("prompt", "options")}
    result["preview_token"] = candidate["token"]
    if stored_option is not None:
        result["response"] = _result(candidate, stored_option)
    return result


def answer(db, child_id, unit_id, token, option):
    """Call only after locking and re-authorizing the current Unit and Child."""
    candidate = _candidate(db, child_id, unit_id)
    if (not candidate or candidate["token"] != token or type(option) is not int
            or not 0 <= option < len(candidate["question"]["options"])):
        raise ValueError("Öffne die Folgeaufgabe bitte erneut.")
    stored_option = _saved_response(db, child_id, unit_id, candidate)
    if stored_option is not None and stored_option != option:
        raise ValueError("Diese Folgeaufgabe ist schon beantwortet.")
    if stored_option is None:
        # Keep transfer evidence separate from attempts on the source round,
        # ordinary mastery, review scheduling and the learning timer.
        db.add(Activity(child_id=child_id, unit_id=unit_id, kind=_EVENT,
                        detail={"token": token, "option": option}))
    return _result(candidate, option)
