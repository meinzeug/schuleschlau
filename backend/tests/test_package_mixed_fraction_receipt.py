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


def browser_entry():
    return {"units": [{"group_id": "g1", "subject": "Mathematik", "prefix": "math",
        "allocation_version": 2, "entry_mode": "prerequisite_probe", "probes": [{
            "id": "prior_math_1", "type": "short",
            "prompt": "Von sechs gleichen Teilen sind vier markiert. Schreib den Bruch.",
            "answer": "4/6", "options": [], "accepted": [], "role": "prior_check",
            "reference_id": "math.fractions.meaning",
        }]}]}


def test_browser_contract_preserves_prior_and_adds_one_proven_application():
    entry = browser_entry()
    output, marker = prepare(payload(), **AUTH, learning_entry=entry)
    [unit] = output["units"]
    prior, practice = unit["questions"]
    reserved = entry["units"][0]["probes"][0]
    assert all(prior[key] == reserved[key] for key in ("id", "type", "prompt", "answer", "options", "accepted"))
    assert prior["explanation_steps"] is None
    assert (practice["id"], practice["prompt"], practice["answer"]) == (
        "main_math_1", "Schreibe 9/4 als gemischte Zahl.", "2 1/4")
    assert practice["explanation_steps"][0]["disclosure"] == "solution"
    receipt = {"output": output, "marker": marker}
    assert recheck(receipt, payload(), **AUTH, learning_entry=entry) == (output, marker)
    different = deepcopy(entry)
    different["units"][0]["probes"][0]["answer"] = "3/6"
    with pytest.raises(ValueError, match=ERROR):
        recheck(receipt, payload(), **AUTH, learning_entry=different)


@pytest.mark.parametrize("unsupported", ["unrelated-probe", "unallocated-probe", "wrong-group"])
def test_other_entry_allocations_do_not_enter_deterministic_fraction_path(unsupported):
    entry = browser_entry()
    [plan] = entry["units"]
    if unsupported == "unrelated-probe":
        plan["probes"][0]["reference_id"] = "math.fractions.components"
    elif unsupported == "unallocated-probe":
        plan["entry_mode"] = "source_probe"
    else:
        plan["group_id"] = "g2"
    with pytest.raises(ValueError, match=ERROR):
        prepare(payload(), **AUTH, learning_entry=entry)

def test_browser_source_probe_uses_only_the_two_proven_examples():
    entry = browser_entry()
    [plan] = entry["units"]
    plan.update(entry_mode="source_probe", probes=[])
    output, marker = prepare(payload(), **AUTH, learning_entry=entry)
    [unit] = output["units"]
    prior, practice = unit["questions"]
    assert (prior["id"], prior["answer"], practice["id"], practice["answer"]) == (
        "prior_math_1", "4/4", "main_math_1", "1 3/4")
    assert "9/4" in prior["prompt"] and "7/4" in practice["prompt"]
    assert prior["explanation_steps"] is None
    assert practice["explanation_steps"][0]["source_refs"] == ["p1"]
    assert recheck({"output": output, "marker": marker}, payload(), **AUTH,
                   learning_entry=entry) == (output, marker)
