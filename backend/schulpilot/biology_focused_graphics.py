"""Experimental, closed-form scene proofs for two literal biology facts.

These candidates are not registered in the catalogue or offered to providers.
They must be bound to a permitted task, source revision and disclosure before
use. In particular they must not relax the general scene validator.
"""
from .biology_photosynthesis_facts import source_facts
from .package_prepared_graphics import _digest
from .package_prepared_photosynthesis import bases
from .subject_content import Graphic

REVISION = "photosynthesis-focused-scenes-1"
_SPECS = {
    "light_pigment": ("Lichtenergie", "Blattfarbstoff", ""),
    "water_stem": ("Stängel", "Blättern", "Wasser"),
}


def candidate(source, fact_id):
    """Create only a solution-stage candidate from a single confirmed source.

    This narrow prototype doesn't select a source, determine topic relevance,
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
