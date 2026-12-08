"""The regular pilot round must not collapse to the optional two-slot entry."""

from copy import deepcopy

import pytest
from schulpilot.package_mixed_fraction_plan import prepare
from schulpilot.subject_content import public_presentation
from test_package_mixed_fraction_evidence import DAY, MID, OCR_EXAMPLES, payload


def case():
    projected = payload()
    projected["visual_context"]["sources"][0]["content"] = OCR_EXAMPLES.replace(
        "Unechte Brüche als gemischte Zahlen", "GEMISCHTE ZAHLEN")
    slots = [{"id": f"prior_{i}", "role": "prior_check"} for i in range(2)]
    slots += [{"id": f"main_{i}", "role": "practice"} for i in range(3)]
    return projected, slots


def plan(value, slots, **changes):
    return prepare(value, slots, **{"day_id": DAY, "day_revision": 3,
                                   "source_revisions": {MID: 2}, **changes})


def test_live_shape_keeps_two_prior_checks_and_three_distinct_practice_slots():
    value, slots = case()
    original = deepcopy((value, slots))
    result = plan(value, slots)
    rows = result["slots"]
    assert [row["slot"] for row in rows] == slots
    assert [row["core"]["answer"] for row in rows] == ["4", "unten", "2 1/4", "1 3/4", "9"]
    assert len({row["core"]["prompt"] for row in rows}) == 5
    assert [row["solution"] is not None for row in rows] == [False, False, True, True, False]
    assert (value, slots) == original
    assert result == plan(value, slots)


def test_examples_are_hidden_until_the_conversion_tasks_close():
    value, slots = case()
    result = plan(value, slots)
    assert [block["numbers"] for block in public_presentation(result["given"])["blocks"]] == [[4, 4]]
    for row, expected in zip(result["slots"][2:4], ([[4, 4], [4, 4], [1, 4]], [[4, 4], [3, 4]]), strict=True):
        assert public_presentation(row["solution"], hints=3)["blocks"] == []
        assert [block["numbers"] for block in public_presentation(row["solution"], closed=True)["blocks"]] == expected


@pytest.mark.parametrize("change", ["different_unit", "wrong_sum", "foreign_source", "fixed_probe", "duplicate_slot", "short"])
def test_not_applicable_preserves_the_original_route(change):
    value, slots = case()
    source = value["visual_context"]["sources"][0]
    if change == "different_unit":
        source["content"] = source["content"].replace("7}{4}", "5}{3}").replace("3 VIERTEL", "2 DRITTEL")
    elif change == "wrong_sum":
        source["content"] = source["content"].replace("3 VIERTEL", "2 VIERTEL")
    elif change == "foreign_source":
        source["revision"] += 1
    elif change == "fixed_probe":
        slots[0]["type"] = "short"
    elif change == "duplicate_slot":
        slots[1]["id"] = slots[0]["id"]
    else:
        slots.pop()
    assert plan(value, slots) is None


def test_receipt_changes_on_new_day_revision_and_new_source_revision():
    value, slots = case()
    result = plan(value, slots)
    assert result["digest"] != plan(value, slots, day_revision=4)["digest"]
    value["visual_context"]["sources"][0]["revision"] = 3
    assert result["digest"] != plan(value, slots, source_revisions={MID: 3})["digest"]
