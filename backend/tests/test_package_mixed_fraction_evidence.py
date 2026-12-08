"""The first package may only use literal, correctly assessed source examples."""

from copy import deepcopy

import pytest
from photo_browser_processing_fixture import MIXED_FRACTION_TEXT
from schulpilot.package_mixed_fraction_evidence import compile_evidence
from schulpilot.subject_content import public_presentation

MID, DAY = "2" * 32, "3" * 32


def payload():
    return {"package_partition": 0, "package_plan_digest": "a" * 64,
            "selected_groups": [{"id": "g1", "subject": "Mathematik"}],
            "visual_context": {"required": True, "sources": [
                {"subject": "Mathematik", "topic": "Unechte Brüche als gemischte Zahlen",
                 "ref": "p1", "group_id": "g1", "material_id": MID, "revision": 2,
                 "content": MIXED_FRACTION_TEXT, "source_refs": [{"block_id": "4" * 32}]}]}}


def compile(value, *, day_id=DAY, day_revision=3, source_revisions=None):
    if source_revisions is None:
        source_revisions = {MID: 2}
    return compile_evidence(value, day_id=day_id, day_revision=day_revision, source_revisions=source_revisions)


def test_same_confirmed_page_can_prove_two_literal_decompositions_without_mutation():
    value = payload()
    original = deepcopy(value)
    first, second = compile(value)
    assert first.excerpt == "9/4 = 2 + 1/4"
    assert first.solution_bars() == ((4, 4), (4, 4), (1, 4))
    assert second.excerpt == "7/4 = 1 + 3/4"
    assert second.solution_bars() == ((4, 4), (3, 4))
    assert all((row.material_id, row.material_revision, row.source_ref) == (MID, 2, "p1") for row in (first, second))
    assert first.proof_id != second.proof_id and compile(value) == (first, second)
    assert value == original


@pytest.mark.parametrize("old,new", [
    ("2 + 1/4", "2 + 2/4"), ("2 + 1/4", "2 + 1/5"),
    ("7/4 = 1 + 3/4", "9/4 = 2 + 1/4"), ("7/4 = 1 + 3/4", "18/8 = 2 + 2/8"), ("9/4 = 2", "−9/4 = 2"),
    ("7/4 = 1 + 3/4.", "Am Ende steht 7/4."), ("1/4.", "1/4 + 0."),
    ("9/4 = 2", "9/4\n= 2"),
])
def test_one_missing_duplicate_or_conflicting_equation_is_not_enough(old, new):
    value = payload()
    source = value["visual_context"]["sources"][0]
    source["content"] = source["content"].replace(old, new)
    assert compile(value) == ()


@pytest.mark.parametrize("field,new", [
    ("group_id", "g2"), ("revision", 3), ("revision", True), ("ref", "p2"),
    ("subject", "Physik"), ("source_type", "curated_foundation"), ("material_id", "5" * 32),
])
def test_no_foreign_unpinned_or_curated_source(field, new):
    value = payload()
    value["visual_context"]["sources"][0][field] = new
    assert compile(value) == ()


def test_receipt_identity_changes_with_day_plan_and_source_even_if_arithmetic_is_identical():
    value = payload()
    first = compile(value)[0]
    assert compile(value, day_id="7" * 32)[0].proof_id != first.proof_id
    assert compile(value, day_revision=4)[0].proof_id != first.proof_id
    value["package_plan_digest"] = "b" * 64
    new_plan = compile(value)[0]
    assert new_plan.proof_id != first.proof_id
    value["visual_context"]["sources"][0]["source_refs"][0]["block_id"] = "5" * 32
    assert compile(value)[0].proof_id != new_plan.proof_id


def test_only_first_partition_in_one_selected_math_group():
    value = payload()
    assert compile(value, source_revisions={}) == ()
    assert compile(value, day_revision=True) == ()
    assert compile({**value, "package_partition": 1}) == ()
    assert compile({**value, "package_partition": False}) == ()
    assert compile({**value, "selected_groups": [*value["selected_groups"], {"id": "g2", "subject": "Physik"}]}) == ()



def test_source_excerpt_and_result_bars_do_not_appear_before_answer_closes():
    first = compile(payload())[0]
    intro = public_presentation(first.presentation(solution=False))
    [bar] = intro["blocks"]
    assert bar["numbers"] == [4, 4]
    assert bar["disclosure"] == "given" and "source_excerpt" not in bar
    result = first.presentation(solution=True)
    for hints in (0, 1, 2, 3):
        assert public_presentation(result, hints=hints)["blocks"] == []
    bars = public_presentation(result, closed=True)["blocks"]
    assert [bar["numbers"] for bar in bars] == [[4, 4], [4, 4], [1, 4]]
    assert all(bar["disclosure"] == "solution" and "source_excerpt" not in bar for bar in bars)
