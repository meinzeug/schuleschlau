"""A deterministic partition does not extend the generic multi-image contract."""

from copy import deepcopy

import pytest
from schulpilot.package_mixed_fraction_receipt import ERROR, prepare, recheck
from schulpilot.package_part_output import validate as validate_generic
from test_package_mixed_fraction_evidence import DAY, MID, payload

AUTH = {"day_id": DAY, "day_revision": 3, "source_revisions": {MID: 2},
        "reference_digest": "9" * 64, "question_count": 2, "has_history": False}


def sample():
    output, marker = prepare(payload(), **AUTH)
    return {"output": output, "marker": marker}


def test_parts_and_receipt_rebuild_without_extending_generic_provider_contract():
    receipt = sample()
    [unit] = receipt["output"]["units"]
    first, second = unit["questions"]
    assert (first["prompt"], first["answer"], second["answer"]) == (
        "Schreibe 9/4 als gemischte Zahl.", "2 1/4", "1 3/4",
    )
    assert receipt["marker"]["proof_ids"] == [first["id"], second["id"]]
    with pytest.raises(ValueError, match="begrenzten Umfang"):
        validate_generic(receipt["output"])
    assert recheck(receipt, payload(), **AUTH) == (receipt["output"], receipt["marker"])


@pytest.mark.parametrize("kind", ["answer", "graphic", "disclosure", "source", "marker", "numeric-type", "swap"])
def test_changed_output_and_changed_marker_cannot_be_restored(kind):
    receipt = deepcopy(sample())
    [unit] = receipt["output"]["units"]
    first, second = unit["questions"]
    [step] = first["explanation_steps"]
    if kind == "answer":
        first["answer"] = "2 2/4"
    elif kind == "graphic":
        step["presentation"]["blocks"].pop()
    elif kind == "disclosure":
        step["disclosure"] = "hint1"
    elif kind == "source":
        step["source_refs"] = ["p2"]
    elif kind == "marker":
        receipt["marker"]["group_id"] = "g2"
    elif kind == "numeric-type":
        receipt["marker"]["day_revision"] = float(AUTH["day_revision"])
    else:
        unit["questions"] = [second, first]
    with pytest.raises(ValueError, match=ERROR):
        recheck(receipt, payload(), **AUTH)


@pytest.mark.parametrize("change", [
    {"day_revision": 4}, {"source_revisions": {MID: 3}}, {"reference_digest": "8" * 64},
    {"has_history": True}, {"question_count": 3}, {"day_id": "1" * 32},
])
def test_changed_current_authority_rejects_old_receipt(change):
    with pytest.raises(ValueError, match=ERROR):
        recheck(sample(), payload(), **{**AUTH, **change})
