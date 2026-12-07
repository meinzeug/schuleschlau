"""The existing validated open-switch visual, bound to one exact task."""
import re

from .package_prepared_circuit import bases, prompt_pattern, validate
from .physics_circuit_followup_output import CORE, render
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
    quote = task["source_excerpt"]
    labels, relations = _SCENES[fact]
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
    block = Graphic.model_validate({"kind": "scene", "title": labels[0], "disclosure": "solution",
        "source_excerpt": quote, "labels": list(labels), "numbers": [], "connections": [], "marks": [],
        "unit": "", "variant": "", "scene": scene}).model_dump(mode="json")
    return {"fact_id": fact, "question_id": task["id"], "source_ref": saved["source_ref"],
            "source_digest": saved["source_digest"], "block": block}
