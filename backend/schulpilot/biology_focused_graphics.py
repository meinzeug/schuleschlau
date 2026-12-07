"""Closed-form solution scenes for four literal photosynthesis facts.

Dedicated selection and publication checks bind every scene to a permitted
task and confirmed source revision. The general scene validator is unchanged.
The diagrams are schematic, not an anatomical representation of a plant.
"""
import hashlib

from .biology_photosynthesis_facts import source_facts
from .package_prepared_graphics import _digest
from .package_prepared_photosynthesis import bases
from .subject_content import Graphic

REVISION = "photosynthesis-focused-scenes-1"
_SPECS = {
    "light_pigment": ("Lichtenergie", "Blattfarbstoff", ""),
    # The explicitly recognized sentence says "zu den Blättern". Its fixed
    # nominative is used only as the label of this diagram's destination.
    "water_stem": ("Stängel", "Blätter", "Wasser"),
    "water_roots": ("Wasser", "Wurzeln", ""),
    "sugar_use": ("Zucker", "Wachstum und Energie", ""),
    # Extra facts are used only by the staged longer plan. The active
    # references and two-task selectors below deliberately stay unchanged.
    "carbon_leaves": ("Luft", "Blätter", "Kohlenstoffdioxid"),
    "light_needed": ("Ohne Licht", "Keine Fotosynthese", ""),
    "inputs": ("Wasser und Kohlenstoffdioxid", "Ausgangsstoffe", ""),
}


def candidate(source, fact_id):
    """Create only a solution-stage candidate from a single confirmed source.

    This narrow helper doesn't select a source, determine topic relevance,
    bind a task, or authorize publication; callers must do all of those.
    """
    if (fact_id not in _SPECS or not isinstance(source, dict)
            or source.get("subject") != "Biologie" or source.get("source_type")
            or not isinstance(source.get("ref"), str) or not source["ref"]
            or not isinstance(source.get("material_id"), str) or not source["material_id"]
            or type(source.get("revision")) is not int or source["revision"] < 1
            or not isinstance(source.get("content"), str)):
        return None
    content = source["content"]
    for process in bases(content):
        facts = [fact for fact in source_facts(content, process["source_excerpt"])
                 if fact["id"] == fact_id]
        if not facts:
            continue
        quote = facts[0]["quote"]
        start, end, edge_label = _SPECS[fact_id]
        objects = [{"id": "from", "label": start, "shape": "box", "tone": "neutral"},
                   {"id": "to", "label": end, "shape": "box", "tone": "accent"}]
        placements = [{"object_id": "from", "slot": 0}, {"object_id": "to", "slot": 1}]
        scene = {"version": 1, "layout": "row", "objects": objects,
                 "steps": [{"caption": start, "source_excerpt": quote, "placements": placements,
                            "highlight": ["from"], "edges": []},
                           {"caption": end, "source_excerpt": quote, "placements": placements,
                            "highlight": ["from", "to"],
                            "edges": [{"start": "from", "end": "to", "label": edge_label}]}],
                 "transition_ms": 0}
        block = Graphic.model_validate({"kind": "scene", "title": start, "disclosure": "solution",
            "source_excerpt": quote, "labels": [start, end], "numbers": [], "connections": [],
            "marks": [], "unit": "", "variant": "", "scene": scene}).model_dump(mode="json")
        result = {"revision": REVISION, "fact_id": fact_id, "source_ref": source["ref"],
                  "source_digest": _digest(source), "process_quote": process["source_excerpt"],
                  "block": block}
        result["id"] = "bf_" + _digest(result)[:24]
        return result
    return None


def validate(value, source, fact_id):
    """Reconstruct the whole candidate; reject any altered data or revision."""
    expected = candidate(source, fact_id)
    if expected is None or value != expected:
        raise ValueError("Ungültiger quellgebundener Biologie-Szenenbeweis.")


REFERENCES = {
    "light_pigment": "biology.photosynthesis.light_capture",
    "water_stem": "biology.photosynthesis.stem_water",
    "water_roots": "biology.photosynthesis.root_water",
    "sugar_use": "biology.photosynthesis.sugar_use",
}


def add_references(db, payload):
    from .package_prepared_photosynthesis import study_scope
    from .visual_reference_models import VisualReference

    context = payload.get("visual_context") or {}
    groups = payload.get("selected_groups") or []
    package = (type(payload.get("package_partition")) is int and len(groups) == 1
               and groups[0].get("subject") == "Biologie")
    if not (study_scope(payload) or package) or not context.get("required"):
        return payload
    references = list(context.get("references", []))
    allowed = ("water_roots", "sugar_use") if package else ("light_pigment", "water_stem")
    for fact_id in allowed:
        recipe = REFERENCES[fact_id]
        if not any(candidate(row, fact_id) for row in context.get("sources", [])):
            continue
        row = db.get(VisualReference, (recipe, 1))
        if row is not None and row.digest == _digest(row.recipe):
            references.append({"id": recipe, "version": 1, "digest": row.digest,
                               "kind": "scene", "subject": "Biologie"})
    return {**payload, "visual_context": {**context, "references": references}}


def task_candidate(context, question, *, source_ref=None, group_id=None):
    from .biology_followup_plan import CORE, fixed_tasks

    if group_id is not None:
        from .biology_entry_plan import fixed_tasks as entry_tasks

        if not isinstance(group_id, str) or not group_id:
            return None
        prefix = hashlib.sha256(group_id.encode()).hexdigest()[:8]
        tasks = entry_tasks(prefix)
        fact_ids = ("water_roots", "sugar_use")
    else:
        tasks = fixed_tasks()
        fact_ids = ("light_pigment", "water_stem")
    match = next(((task, fact_id) for task, fact_id in zip(tasks, fact_ids, strict=True)
                  if isinstance(question, dict)
                  and all(question.get(key) == task[key] for key in CORE)
                  and question.get("learning_goal_id") is None), None)
    if not match:
        return None
    task, fact_id = match
    ref = next((r for r in context.get("references", []) if r.get("id") == REFERENCES[fact_id]
                and r.get("version") == 1 and r.get("subject") == "Biologie" and r.get("digest")), None)
    for source in context.get("sources", []):
        if source.get("group_id") != group_id or (source_ref is not None and source.get("ref") != source_ref):
            continue
        proof = candidate(source, fact_id)
        if not ref or not proof:
            continue
        row = {"subject": "Biologie", "group_id": group_id, "kind": "scene", "disclosure": "solution",
               "reference": {"id": ref["id"], "version": 1}, "source_refs": [source["ref"]],
               "text": proof["block"]["source_excerpt"], "block": proof["block"],
               "question_core": {key: task[key] for key in CORE}, "proof": proof,
               "reference_digest": ref["digest"]}
        row["id"] = "bf_" + _digest({"revision": REVISION, "candidate": row})[:24]
        return row
    return None


def validate_question_step(step, context, question, *, group_id=None):
    raw = step.model_dump(mode="json") if hasattr(step, "model_dump") else step
    refs = raw.get("source_refs") if isinstance(raw, dict) else None
    if not isinstance(refs, list) or len(refs) != 1:
        raise ValueError("Ungültiger quellgebundener Biologie-Szenenbeweis.")
    selected = task_candidate(context, question, source_ref=refs[0], group_id=group_id)
    if not selected:
        raise ValueError("Ungültiger quellgebundener Biologie-Szenenbeweis.")
    expected = {"id": selected["id"], "text": selected["text"], "competence_id": None,
                "disclosure": "solution", "reference": selected["reference"],
                "source_refs": selected["source_refs"], "presentation": {"version": 1,
                "evidence_kind": "knowledge", "blocks": [selected["block"]]}}
    if _digest(raw) != _digest(expected):
        raise ValueError("Ungültiger quellgebundener Biologie-Szenenbeweis.")


def longer_solution_proofs(saved, payload, previous, *, prior_sources):
    """Build solution-only graphics in the exact verified task order.

    These are internal proofs, not published visual reference records.
    No extra fact is offered by the existing two-question runtime.
    """
    from .biology_followup_plan import validate_longer_plan

    validate_longer_plan(saved, payload, previous, prior_sources=prior_sources)
    source = next(row for row in payload["visual_context"]["sources"] if row["ref"] == saved["source_ref"])
    result = {}
    for task in saved["tasks"]:
        proof = candidate(source, task["fact_id"])
        if proof is None or proof["block"]["source_excerpt"] != task["source_excerpt"]:
            raise ValueError("Für diese Aufgabe fehlt der passende geprüfte Fotosynthese-Beleg.")
        result[task["id"]] = proof
    return result
