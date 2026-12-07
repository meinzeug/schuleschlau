"""Dedicated visual output for a locally verified longer photosynthesis plan."""

import copy

from .biology_focused_graphics import REFERENCES, candidate, longer_solution_proofs
from .biology_followup_output import render_longer_unit
from .package_prepared_graphics import _digest
from .schemas import UnitOutput
from .visual_reference_models import VisualReference

LONGER_REFERENCES = {
    "carbon_leaves": "biology.photosynthesis.carbon_to_leaves",
    "light_needed": "biology.photosynthesis.requires_light",
    "inputs": "biology.photosynthesis.starting_materials",
    "sugar_use": "biology.photosynthesis.prior_sugar",
}
ERROR = "Die Grafik gehört nicht zum bestätigten längeren Fotosynthese-Plan."


def _step(db, proof, recipe, disclosure):
    row = db.get(VisualReference, (recipe, 1), populate_existing=True)
    dedicated = recipe in LONGER_REFERENCES.values()
    scope = "longer_biology_only" if dedicated else "unit_composition_only"
    if (row is None or not isinstance(row.recipe, dict) or row.recipe.get("scope") != scope
            or row.recipe.get("kind") != "scene" or row.recipe.get("subjects") != ["Biologie"]
            or row.digest != _digest(row.recipe)):
        raise ValueError(ERROR)
    reference = {"id": recipe, "version": 1}
    block = {**copy.deepcopy(proof["block"]), "disclosure": disclosure}
    identifier = "bl_" + _digest([proof["id"], proof["source_digest"], recipe, row.digest, disclosure])[:24]
    return ({"id": identifier, "text": block["source_excerpt"], "competence_id": None,
             "disclosure": disclosure, "reference": reference, "source_refs": [proof["source_ref"]],
             "presentation": {"version": 1, "evidence_kind": "knowledge", "blocks": [block]}},
            {**reference, "digest": row.digest, "kind": "scene", "subject": "Biologie"})


def render(db, saved, payload, previous, *, prior_sources):
    """Return canonical visual output, not persisted until the route admits it."""
    data = render_longer_unit(saved, payload, previous, prior_sources=prior_sources)
    proofs = longer_solution_proofs(saved, payload, previous, prior_sources=prior_sources)
    context = payload["visual_context"]
    source = next(row for row in context["sources"] if row["ref"] == saved["source_ref"])
    prior = candidate(source, "sugar_use")
    if prior is None:
        raise ValueError(ERROR)
    introduction, reference = _step(db, prior, LONGER_REFERENCES["sugar_use"], "given")
    # Use only a recalled entry fact for the introduction, never a new answer.
    visible = " ".join((introduction["text"], *prior["block"]["labels"])).casefold()
    if any(question["answer"].casefold().strip(" .!?") in visible for question in data["questions"]):
        raise ValueError(ERROR)
    data["explanation_steps"] = [introduction]
    references = [reference]
    for question in data["questions"]:
        proof = proofs[question["id"]]
        recipe = LONGER_REFERENCES.get(proof["fact_id"]) or REFERENCES.get(proof["fact_id"])
        step, reference = _step(db, proof, recipe, "solution")
        question["explanation_steps"] = [step]
        references.append(reference)
    checked = UnitOutput.model_validate(data).model_dump(mode="json")
    return checked, {**context, "sources": [source], "references": references}


def validate(db, data, context, saved, payload, previous, *, prior_sources):
    """Reconstruct against fresh evidence and reject arbitrary output or context."""
    expected, expected_context = render(db, saved, payload, previous, prior_sources=prior_sources)
    if _digest(data) != _digest(expected) or _digest(context) != _digest(expected_context):
        raise ValueError(ERROR)
