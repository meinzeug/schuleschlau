"""A solution-only sidecar for the exact staged circuit entry."""
from .physics_circuit_entry_plan import (
    _STATE,
    ENTRY_PROMPTS,
    ERROR,
    REFERENCE,
    REVISION,
    check_closed_lamp_solution,
    guard_recipe,
    render_entry,
)
from .visual_reference_models import UnitVisualSnapshot
from .visual_reference_schemas import ExplanationStep

REASON = "circuit_entry_solution_only"


def remember(db, unit, saved, payload, previous_prompts, proof):
    from .db import Child, Material
    from .learning_entry import guard_entry_context
    from .visual_references import _hydrate, digest, guard_context, source_binding

    expected = render_entry(saved, payload, previous_prompts)
    if (not unit.id or unit.material_id != saved["source_material_id"]
            or any(getattr(unit, key) != expected[key] for key in ("subject", "topic", "explanation", "questions"))
            or db.get(UnitVisualSnapshot, unit.id) is not None):
        raise ValueError(ERROR)
    context = payload["visual_context"]
    child = db.get(Child, unit.child_id, populate_existing=True)
    page = db.get(Material, unit.material_id, populate_existing=True)
    if child is None:
        raise ValueError(ERROR)
    guard_context(db, child.id, context)
    guard_entry_context(db, child, payload, [page])
    question = unit.questions[1]
    check_closed_lamp_solution(saved, payload, previous_prompts, question, proof)
    ref = proof["reference"]
    guard_recipe(db, ref)
    step = ExplanationStep.model_validate({
        "id": "pce_" + digest([saved["source_digest"], proof, question["id"]])[:24],
        "text": question["explanation"], "disclosure": "solution",
        "reference": {key: ref[key] for key in ("id", "version")}, "source_refs": [proof["source_ref"]],
        "presentation": {"version": 1, "evidence_kind": "knowledge", "blocks": [proof["block"]]},
    }).model_dump(mode="json")
    visuals = _hydrate([step], context)
    source = context["sources"][0]
    db.add(UnitVisualSnapshot(unit_id=unit.id, source_signature=digest([[source["material_id"],
        source["revision"], source["content"]]]), status="ready", reason=REASON, steps=[],
        question_steps={question["id"]: visuals}, source_bindings=[source_binding(source, question_source_bound=True)],
        receipts=[{"reference": visuals[0]["reference"], "source_refs": visuals[0]["source_refs"]}]))


def solution_only_shape(unit, row):
    """An empty introduction is valid only for this exact solution-only shape."""
    if (row.reason != REASON or row.steps != [] or unit.subject != "Physik"
            or not isinstance(unit.questions, list) or len(unit.questions) != 2
            or not all(isinstance(question, dict) for question in unit.questions)
            or [question.get("prompt") for question in unit.questions] != list(ENTRY_PROMPTS)):
        return False
    question = unit.questions[1]
    if (question.get("answer") != _STATE[1] or question.get("options") != list(_STATE)
            or set(row.question_steps) != {question.get("id")}):
        return False
    steps = row.question_steps[question["id"]]
    if len(steps) != 1 or not isinstance(steps[0], dict):
        return False
    step = steps[0]
    reference, presentation = step.get("reference"), step.get("presentation")
    if (step.get("disclosure") != "solution" or step.get("text") != question.get("explanation")
            or not isinstance(reference, dict) or reference.get("id") != REFERENCE or not isinstance(presentation, dict)):
        return False
    blocks = presentation.get("blocks")
    return (isinstance(blocks, list) and len(blocks) == 1 and isinstance(blocks[0], dict)
            and blocks[0].get("kind") == "circuit" and blocks[0].get("disclosure") == "solution"
            and blocks[0].get("variant") == "closed")


def confirmed_followup_entry(db, day, material_id):
    """Read the exact published entry and latest correct work, without queuing.

    A matching title or a historical correct attempt is not enough. The
    publication binds the full question body, and its private snapshot must
    still match this one confirmed page and the current graphic recipe.
    """
    from .db import LearningUnit, Material
    from .learning_progress import read_task_ledger
    from .package_publication import publication_data
    from .visual_references import projection, source_bindings_current

    ids = publication_data(db, day)["published_unit_ids"]
    if len(ids) != 1:
        return None
    entry = db.get(LearningUnit, ids[0])
    page = db.get(Material, material_id)
    if (entry is None or entry.child_id != day.child_id or entry.school_day_id != day.id
            or entry.material_id != material_id or entry.provider != "local" or entry.model != REVISION
            or entry.status != "completed" or entry.synthetic
            or page is None or page.child_id != day.child_id or page.school_day_id != day.id
            or page.subject != "Physik" or page.synthetic or not page.confirmed):
        return None
    row = db.get(UnitVisualSnapshot, entry.id)
    if row is None or row.reason != REASON or row.status != "ready":
        return None
    bindings = row.source_bindings
    if (not isinstance(bindings, list) or len(bindings) != 1 or not isinstance(bindings[0], dict)
            or bindings[0].get("material_id") != page.id or bindings[0].get("revision") != page.revision
            or not bindings[0].get("_content_digest")
            or not source_bindings_current(db, entry, require_question_binding=True)):
        return None
    if projection(db, entry, show_introduction=False)["explanation_visual_status"] != "ready":
        return None
    expected = {q["id"] for q in entry.questions}
    verdicts = read_task_ledger(db, day.child_id, [entry.id])
    if (len(expected) != 2 or {row["question_id"] for row in verdicts} != expected
            or any(row["outcome"] != "correct" or row["independence_uncertain"]
                   or row["evaluation_method"] == "open_learning_v1" for row in verdicts)):
        return None
    return entry.id
