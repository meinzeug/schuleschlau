"""Capacity and exact task pairing for the staged mixed-number planner."""

import copy
from fractions import Fraction

import pytest
from schulpilot import fraction_practice_plan as plan
from schulpilot import unit_fraction_compositions as compositions

METHOD = "Unechte Brüche als gemischte Zahlen darstellen."
RULE = METHOD + " Zähler : Nenner Beispiel: 9 : 4 = 2 Rest 1. 9/4 = 2 + 1/4."
LITERAL = METHOD + " Beispiele: 9/4 = 2 + 1/4; 7/3 = 2 + 1/3."
PREVIOUS = ["Schreibe 18/8 als gemischte Zahl.", "Schreibe 7/3 um.", r"Schreibe \frac{3}{2} um."]
EXPECTED = [((5, 2), "2 1/2"), ((7, 2), "3 1/2"), ((4, 3), "1 1/3"), ((5, 3), "1 2/3"), ((8, 3), "2 2/3")]


def compiled(content=RULE, *, revision=1):
    return compositions.compile_candidates({
        "required": True,
        "references": [{"id": compositions.RECIPE, "version": 2, "digest": "synthetic-reference-2",
                        "subject": "Mathematik"}],
        "sources": [{"subject": "Mathematik", "topic": METHOD, "content": content,
                     "ref": "m1", "material_id": "a" * 32, "revision": revision}],
    })


@pytest.mark.parametrize("count", [3, 4, 5])
@pytest.mark.parametrize("focus", [["g2"], ["g2", "g1"]])
def test_extended_count_uses_distinct_proven_cores_and_exact_ordered_goals(count, focus):
    rows = compiled()
    old = copy.deepcopy(rows)
    exclusion = plan.history(rows, PREVIOUS)
    assert set(exclusion["used_values"]) == {"9/4", "7/3", "3/2"}
    result = plan.plan_extended(rows, count=count, focus_goal_ids=focus, exclusion=exclusion)

    assert len(result) == count
    assert len({Fraction(*row["proof"]["input"]) for row in result}) == count
    for index, (row, ((n, d), answer)) in enumerate(zip(result, EXPECTED[:count], strict=True)):
        assert row["planned_practice"] == plan.EXTENDED_REVISION
        assert row["source_refs"] == ["m1"]
        assert row["proof"]["input"] == [n, d]
        assert row["proof"]["rule"]["worked_input"] == [9, 4]
        assert (row["proof"]["whole"], row["proof"]["remainder"]) == divmod(n, d)
        assert row["question_core"] == {
            "id": f"q{index + 1}", "learning_goal_id": focus[index % len(focus)], "type": "short",
            "prompt": f"Schreibe {n}/{d} als gemischte Zahl.", "answer": answer, "options": [], "accepted": [],
        }
    assert rows == old


@pytest.mark.parametrize("source", [LITERAL, RULE.replace("Rest 1", "Rest 2")])
def test_source_without_correct_rule_never_offers_longer_round(source):
    rows = compiled(source)
    assert rows and not any("rule" in row["proof"] for row in rows)
    assert plan.plan_extended(rows, count=3, focus_goal_ids=["g1"], exclusion=plan.history(rows, [])) is None


def test_literal_only_keeps_existing_two_task_option_with_same_exact_pairs():
    rows = compiled(LITERAL)
    exclusion = plan.history(rows, [])
    tasks = [{"id": "q1", "learning_goal_id": "g2"}, {"id": "q2", "learning_goal_id": "g1"}]
    result = plan.plan(rows, tasks, exclusion)
    assert [row["proof"]["input"] for row in result] == [[9, 4], [7, 3]]
    assert [row["question_core"]["learning_goal_id"] for row in result] == ["g2", "g1"]
    assert all(row["planned_practice"] == plan.REVISION for row in result)
    with pytest.raises(ValueError, match="keine zwei neuen"):
        plan.plan(rows, tasks, plan.history(rows, PREVIOUS))


def test_history_never_replaces_exhausted_or_ambiguous_evidence():
    rows = compiled()
    tried = [f"Schreibe {n}/{d} um." for row in rows if row["disclosure"] == "solution"
             for n, d in [row["proof"]["input"]]]
    for prompts in (tried, ["Schreibe neun Viertel als gemischte Zahl."]):
        assert plan.plan_extended(rows, count=3, focus_goal_ids=["g1"], exclusion=plan.history(rows, prompts)) is None


def test_source_revision_change_invalidates_the_exclusion_snapshot():
    exclusion = plan.history(compiled(), PREVIOUS)
    with pytest.raises(ValueError, match="nicht vollständig"):
        plan.plan_extended(compiled(revision=2), count=5, focus_goal_ids=["g1"], exclusion=exclusion)


@pytest.mark.parametrize("count,focus", [(True, ["g1"]), (2, ["g1"]), (6, ["g1"]), ("5", ["g1"]),
                                       (3, []), (3, ["g1", "g1"]), (3, ["g1", "g5"]), (3, [["g1"]])])
def test_invalid_count_or_targets_are_not_silently_normalized(count, focus):
    with pytest.raises(ValueError, match="nicht vollständig"):
        plan.plan_extended([], count=count, focus_goal_ids=focus, exclusion=plan.history([], []))


def test_insufficient_rule_pool_never_returns_a_partial_long_round():
    rows = compiled()
    given_and_original = [row for row in rows if "rule" not in row["proof"]]
    bounded_pool = given_and_original + [row for row in rows if "rule" in row["proof"]][:2]
    exclusion = plan.history(bounded_pool, [])
    assert plan.plan_extended(bounded_pool, count=3, focus_goal_ids=["g1"], exclusion=exclusion) is None
    tasks = [{"id": "q1", "learning_goal_id": "g1"}, {"id": "q2", "learning_goal_id": "g1"}]
    assert len(plan.plan(bounded_pool, tasks, exclusion)) == 2
