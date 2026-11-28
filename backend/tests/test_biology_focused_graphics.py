"""Synthetic-only proof tests; candidates are deliberately not user-facing."""
import copy

import pytest
from schulpilot.biology_focused_graphics import candidate, validate
from test_auto_followup_biology_real_ai_optin import LINES


def source():
    return {"ref": "p1", "subject": "Biologie", "material_id": "a" * 32,
            "revision": 2, "group_id": None, "content": "\n".join(LINES)}


@pytest.mark.parametrize("fact_id,labels,edge_label", [
    ("light_pigment", ["Lichtenergie", "Blattfarbstoff"], ""),
    ("water_stem", ["Stängel", "Blättern"], "Wasser"),
])
def test_specific_solution_scene_reconstructs_literal_source(fact_id, labels, edge_label):
    original = source()
    proof = candidate(original, fact_id)
    assert proof is not None
    validate(proof, original, fact_id)
    block = proof["block"]
    assert block["disclosure"] == "solution"
    assert block["labels"] == labels
    assert block["source_excerpt"] in original["content"]
    assert block["scene"]["steps"][1]["edges"] == [
        {"start": "from", "end": "to", "label": edge_label}]
    changed = copy.deepcopy(proof)
    changed["block"]["scene"]["steps"][1]["edges"][0].update(start="to", end="from")
    with pytest.raises(ValueError):
        validate(changed, original, fact_id)
    with pytest.raises(ValueError):
        validate(proof, {**original, "revision": 3}, fact_id)
    with pytest.raises(ValueError):
        validate(proof, {**original, "ref": "p2"}, fact_id)
    changed = copy.deepcopy(proof)
    changed["block"]["disclosure"] = "given"
    with pytest.raises(ValueError):
        validate(changed, original, fact_id)


@pytest.mark.parametrize("fact_id,old,new", [
    ("light_pigment", "Der grüne Blattfarbstoff nimmt Lichtenergie auf.",
     "Der grüne Blattfarbstoff nimmt keine Lichtenergie auf."),
    ("water_stem", "Das Wasser gelangt durch den Stängel zu den Blättern.",
     "Das Wasser gelangt nicht durch den Stängel zu den Blättern."),
])
def test_negated_or_foreign_facts_never_create_scene(fact_id, old, new):
    original = source()
    assert candidate({**original, "content": original["content"].replace(old, new)}, fact_id) is None
    assert candidate({**original, "subject": "Physik"}, fact_id) is None
    assert candidate({**original, "source_type": "curated_foundation"}, fact_id) is None
    assert candidate({**original, "content": old}, fact_id) is None
    assert candidate({**original, "content": original["content"].replace(old, old + " Das ist falsch.")}, fact_id) is None
