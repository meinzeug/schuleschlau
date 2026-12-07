"""The existing validated open-switch visual, bound to one exact task."""
import re

from .package_prepared_circuit import bases, prompt_pattern, validate
from .package_prepared_graphics import _digest
from .physics_circuit_followup_output import CORE, render
from .physics_circuit_followup_plan import REVISION
from .subject_content import Graphic

ERROR = "Das Schaubild passt nicht zur belegten Aufgabe."
_SCENES = {
    "battery": (("Batterie", "elektrische Energie"), ("liefert",)),
    "wires": (("Leitungen", "Bauteile"), ("verbinden",)),
    "lamp": (("elektrische Energie", "Lampe", "Licht und Wärme"), ("", "wandelt um")),
    "path": (("ein Pol der Batterie", "Stromkreis", "anderer Pol"), ("durch", "zum")),
}


def _checked_task(saved, payload, previous_prompts, question, *, prior_sources):
    output = render(saved, payload, previous_prompts, prior_sources=prior_sources)
    if not isinstance(question, dict):
        raise ValueError(ERROR)
    uid = question.get("id")
    task = next((row for row in saved["tasks"] if row["id"] == uid), None)
    expected = next((row for row in output["questions"] if row["id"] == uid), None)
    if not task or not expected or any(question.get(key) != expected[key] for key in (*CORE, "explanation")):
        raise ValueError(ERROR)
    return task


def open_switch_solution(saved, payload, previous_prompts, question, *, prior_sources):
    """Offer one solution-only scene using a freshly checked input context."""
    task = _checked_task(saved, payload, previous_prompts, question, prior_sources=prior_sources)
    if task["fact_id"] != "open_switch":
        raise ValueError(ERROR)
    anchor = saved["base_excerpt"]
    open_state = next((base for base in bases(anchor)
                       if base["variant"] == "open" and base["source_excerpt"] == anchor), None)
    if open_state is None:
        raise ValueError(ERROR)
    # The existing circuit rule additionally requires the state in the
    # actual question, not just in a drawing that happens to match the page.
    if not re.search(prompt_pattern({"block": open_state}), task["prompt"]):
        raise ValueError(ERROR)
    graphic = Graphic.model_validate({**open_state, "disclosure": "solution"})
    source = payload["visual_context"]["sources"][0]
    validate(graphic, [source["content"]])
    return {"question_id": task["id"], "source_ref": saved["source_ref"],
            "reference": dict(saved["reference"]), "block": graphic.model_dump(mode="json")}


def fact_scene(saved, payload, previous_prompts, question, *, prior_sources):
    """Return one exact solution-stage shape, not a catalog registration."""
    task = _checked_task(saved, payload, previous_prompts, question, prior_sources=prior_sources)
    fact = task["fact_id"]
    if fact not in _SCENES:
        raise ValueError(ERROR)
    labels, relations = _SCENES[fact]
    block = _scene_block(labels, relations, task["source_excerpt"], "solution")
    return {"fact_id": fact, "question_id": task["id"], "source_ref": saved["source_ref"],
            "source_digest": saved["source_digest"], "block": block}


def _scene_block(labels, relations, quote, disclosure):
    ids = [f"node{index}" for index in range(len(labels))]
    objects = [{"id": uid, "label": label, "shape": "box", "tone": "neutral" if index == 0 else "accent"}
               for index, (uid, label) in enumerate(zip(ids, labels, strict=True))]
    placements = [{"object_id": uid, "slot": index} for index, uid in enumerate(ids)]
    scene = {"version": 1, "layout": "row", "objects": objects, "transition_ms": 0,
             "steps": [
                 {"caption": labels[0], "source_excerpt": quote, "placements": placements,
                  "highlight": [ids[0]], "edges": []},
                 {"caption": labels[-1], "source_excerpt": quote, "placements": placements,
                  "highlight": ids, "edges": [{"start": ids[i], "end": ids[i + 1], "label": label}
                                               for i, label in enumerate(relations)]},
             ]}
    return Graphic.model_validate({"kind": "scene", "title": labels[0], "disclosure": disclosure,
        "source_excerpt": quote, "labels": list(labels), "numbers": [], "connections": [], "marks": [],
        "unit": "", "variant": "", "scene": scene}).model_dump(mode="json")


def private_scene_recipes():
    """Only the circuit binder admits these versioned recipes.

    Empty subjects and the existing composition scope also keep them out
    of generic/public selection in older compatible readers.
    """
    return [{"id": f"physics.circuit.practice.{fact}", "version": 1, "kind": "scene",
             "subjects": [], "terms": [], "interaction": "Die Stationen nacheinander betrachten.",
             "scope": "unit_composition_only",
             "planner": REVISION, "purpose": "Quellgebundene Stromkreis-Lösung"}
            for fact in (*_SCENES, "recall_closed")]


def _private_reference(db, fact):
    from .visual_reference_models import VisualReference

    recipe_id = "physics.circuit.practice." + fact
    recipe = next(recipe for recipe in private_scene_recipes() if recipe["id"] == recipe_id)
    row = db.get(VisualReference, (recipe_id, 1), populate_existing=True)
    if row is None or row.recipe != recipe or row.digest != _digest(recipe):
        raise ValueError(ERROR)
    return {"id": row.id, "version": row.version, "digest": row.digest}


def bind_fact_scene(db, saved, payload, previous_prompts, question, *, prior_sources):
    proof = fact_scene(saved, payload, previous_prompts, question, prior_sources=prior_sources)
    return {**proof, "reference": _private_reference(db, proof["fact_id"])}


def prepare_visuals(db, saved, payload, previous_prompts, *, prior_sources):
    from .schemas import UnitOutput

    data = render(saved, payload, previous_prompts, prior_sources=prior_sources)
    # Recall only the earlier question about when a lamp lights. The base
    # paragraph as a whole would disclose the new answer about the open switch.
    found = re.search(r"Die\s+Lampe\s+leuchtet,\s+wenn\s+der\s+Stromkreis\s+geschlossen\s+ist\.",
                      saved["base_excerpt"], re.I)
    if found is None:
        raise ValueError(ERROR)
    open_text = found.group(0)
    block = _scene_block(("Geschlossener Stromkreis", "Die Lampe leuchtet"), ("dann",), open_text, "given")
    intro_text = " ".join((open_text, *block["labels"])).casefold()
    if any(question["answer"].casefold().strip(" .!?") in intro_text for question in data["questions"]):
        raise ValueError(ERROR)
    references = []

    def step(proof):
        reference, graphic = proof["reference"], proof["block"]
        references.append({**reference, "kind": graphic["kind"], "subject": "Physik"})
        return {"id": "px_" + _digest([saved["source_digest"], proof.get("question_id"), reference, graphic])[:24],
                "text": graphic["source_excerpt"], "competence_id": None, "disclosure": graphic["disclosure"],
                "reference": {key: reference[key] for key in ("id", "version")}, "source_refs": [saved["source_ref"]],
                "presentation": {"version": 1, "evidence_kind": "knowledge", "blocks": [graphic]}}

    data["explanation_steps"] = [step({"reference": _private_reference(db, "recall_closed"), "block": block})]
    for question, task in zip(data["questions"], saved["tasks"], strict=True):
        if task["fact_id"] == "open_switch":
            proof = open_switch_solution(saved, payload, previous_prompts, question, prior_sources=prior_sources)
        else:
            proof = bind_fact_scene(db, saved, payload, previous_prompts, question, prior_sources=prior_sources)
        question["explanation_steps"] = [step(proof)]
    return UnitOutput.model_validate(data).model_dump(mode="json"), {**payload["visual_context"], "references": references}


def validate_visuals(db, data, context, saved, payload, previous_prompts, *, prior_sources):
    expected, expected_context = prepare_visuals(db, saved, payload, previous_prompts, prior_sources=prior_sources)
    if _digest(data) != _digest(expected) or _digest(context) != _digest(expected_context):
        raise ValueError(ERROR)
