"""Only artificial pages; this planner does not dispatch or save rounds."""

import copy

import pytest
from schulpilot.biology_followup_plan import (
    ENTRY_PROMPTS,
    LONGER_REVISION,
    fixed_tasks,
    longer_plan,
    prepare,
    validate_longer_plan,
)
from schulpilot.package_prepared_photosynthesis import REFERENCE
from test_biology_first_entry_plan import CONTENT

PREVIOUS = list(ENTRY_PROMPTS)
PRIOR_SOURCES = {("page", 3)}
CARBON = "Die Blätter nehmen Kohlenstoffdioxid aus der Luft auf."
INPUTS = "Wasser und Kohlenstoffdioxid sind Ausgangsstoffe."


def _request(count):
    return {"required_subject": "Biologie", "required_topic": "Fotosynthese",
            "study_block": {"mode": "understand", "question_count": count, "tasks": []},
            "visual_context": {"required": True, "references": [
                {"id": REFERENCE, "version": 1, "digest": "synthetic", "subject": "Biologie"}],
                "sources": [{"ref": "p1", "material_id": "page", "revision": 3,
                             "subject": "Biologie", "content": CONTENT}]}}


@pytest.mark.parametrize("count", (3, 4, 5))
def test_exact_count_uses_distinct_literal_facts_on_same_prior_page(count):
    payload = _request(count)
    original = copy.deepcopy(payload)
    plan = longer_plan(payload, PREVIOUS, prior_sources=PRIOR_SOURCES)
    assert (plan["revision"], plan["source_ref"], plan["source_revision"]) == (LONGER_REVISION, "p1", 3)
    tasks = plan["tasks"]
    assert [task["fact_id"] for task in tasks] == [
        "light_pigment", "water_stem", "carbon_leaves", "light_needed", "inputs"][:count]
    assert [task["id"] for task in tasks] == [f"q{i + 1}" for i in range(count)]
    assert len({task["prompt"] for task in tasks} | set(PREVIOUS)) == count + 2
    assert all(task["source_excerpt"] in CONTENT and task["options"].count(task["answer"]) == 1 for task in tasks)
    assert [{k: task[k] for k in baseline} for task, baseline in zip(tasks[:2], fixed_tasks(), strict=True)
            ] == fixed_tasks()
    assert payload == original
    assert prepare(payload, PREVIOUS, prior_sources=PRIOR_SOURCES) is payload


def test_facts_on_other_pages_do_not_complete_the_plan():
    payload = _request(5)
    sources = payload["visual_context"]["sources"]
    sources.append({**sources[0], "ref": "p2", "material_id": "other"})
    sources[0]["content"] = CONTENT.replace(CARBON, "")
    assert longer_plan(payload, PREVIOUS, prior_sources=PRIOR_SOURCES) is None


def test_duplicate_quotations_do_not_create_new_distinct_facts():
    payload = _request(5)
    payload["visual_context"]["sources"][0]["content"] = CONTENT.replace(INPUTS, f"{CARBON}\n„{INPUTS}“")
    assert longer_plan(payload, PREVIOUS, prior_sources=PRIOR_SOURCES) is None
    payload["study_block"]["question_count"] = 4
    assert len(longer_plan(payload, PREVIOUS, prior_sources=PRIOR_SOURCES)["tasks"]) == 4


@pytest.mark.parametrize("count", (True, 1, 2, 6, 3.0, "4"))
def test_invalid_or_baseline_counts_do_not_change_two_task_path(count):
    payload = _request(count)
    assert longer_plan(payload, PREVIOUS, prior_sources=PRIOR_SOURCES) is None
    if count == 2:
        assert prepare(payload, PREVIOUS, prior_sources=PRIOR_SOURCES)["biology_followup_plan"]["tasks"] == fixed_tasks()


def test_history_source_identity_and_phase_have_to_match():
    payload = _request(3)
    for previous, sources in (([], PRIOR_SOURCES), ([*PREVIOUS, "Schon gesehen"], PRIOR_SOURCES),
                              (PREVIOUS, {("page", 2)}), (PREVIOUS, set())):
        assert longer_plan(payload, previous, prior_sources=sources) is None
    context = payload["visual_context"]
    context["sources"].append({**context["sources"][0], "material_id": "other"})
    assert longer_plan(payload, PREVIOUS, prior_sources=PRIOR_SOURCES) is None
    context["sources"].pop()
    payload["study_block"]["mode"] = "recall"
    assert longer_plan(payload, PREVIOUS, prior_sources=PRIOR_SOURCES) is None


@pytest.mark.parametrize("change", ("answers", "reordered", "source_page", "content", "count", "reference",
                                   "reference_digest", "wrong_revision_type", "history"))
def test_longer_plan_rechecks_exact_scope_evidence_and_tasks(change):
    payload = _request(5)
    prior = list(PREVIOUS)
    sources = set(PRIOR_SOURCES)
    saved = longer_plan(payload, prior, prior_sources=sources)
    validate_longer_plan(saved, payload, prior, prior_sources=sources)
    if change == "answers":
        saved["tasks"][2]["answer"] = "Die Wurzeln"
    elif change == "reordered":
        saved["tasks"].reverse()
    elif change == "source_page":
        payload["visual_context"]["sources"][0]["material_id"] = "replacement"
        sources = {("replacement", 3)}
    elif change == "content":
        payload["visual_context"]["sources"][0]["content"] = CONTENT + "\nZusätzliche Zeile."
    elif change == "count":
        payload["study_block"]["question_count"] = 4
    elif change == "reference":
        payload["visual_context"]["references"] = []
    elif change == "reference_digest":
        payload["visual_context"]["references"][0]["digest"] = "different"
    elif change == "wrong_revision_type":
        saved["source_revision"] = 3.0
    elif change == "history":
        prior.append("Eine inzwischen gespeicherte Aufgabe")
    with pytest.raises(ValueError, match="nicht mehr gültig"):
        validate_longer_plan(saved, payload, prior, prior_sources=sources)
