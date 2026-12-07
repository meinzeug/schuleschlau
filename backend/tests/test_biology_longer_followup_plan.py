"""Only artificial pages; this planner does not dispatch or save rounds."""

import copy
import json

import pytest
from schulpilot.biology_followup_plan import (
    ENTRY_PROMPTS,
    LONGER_REVISION,
    fixed_tasks,
    longer_plan,
    plan_light_transfer,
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
    for task, baseline in zip(tasks[:2], fixed_tasks(), strict=True):
        assert {k: task[k] for k in baseline if k != "hints"} == {k: v for k, v in baseline.items() if k != "hints"}
        assert task["hints"][:1] == baseline["hints"]
    assert all(len(set(task["hints"])) == 2 for task in tasks)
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


@pytest.mark.parametrize("count", (3, 4, 5))
def test_local_round_has_exact_choices_and_only_literal_feedback(count):
    from schulpilot.biology_followup_output import render_longer_unit

    payload = _request(count)
    plan = longer_plan(payload, PREVIOUS, prior_sources=PRIOR_SOURCES)
    output = render_longer_unit(plan, payload, PREVIOUS, prior_sources=PRIOR_SOURCES)
    assert len(output["questions"]) == count
    for task, question in zip(plan["tasks"], output["questions"], strict=True):
        assert question["id"] == task["id"]
        assert question["answer"] == task["answer"]
        assert question["options"] == task["options"]
        assert question["hints"] == task["hints"]
        assert question["explanation"] == task["source_excerpt"]
        assert task["source_excerpt"] not in output["explanation"]
        assert not question["explanation_steps"]
        assert not {"fact_id", "source_excerpt", "source_digest", "source_material_id"} & question.keys()
    plan["tasks"][0]["source_excerpt"] = "Die Wurzeln leuchten."
    with pytest.raises(ValueError, match="nicht mehr gültig"):
        render_longer_unit(plan, payload, PREVIOUS, prior_sources=PRIOR_SOURCES)


@pytest.mark.parametrize("count", (3, 4, 5))
def test_saved_synthetic_round_hides_literal_solutions_from_child_until_answer(household, count):
    from conftest import HEADERS
    from fastapi.testclient import TestClient
    from schulpilot.biology_followup_output import render_longer_unit
    from schulpilot.db import DB, Activity, Attempt, LearningUnit, Material, UnitSource, Usage
    from schulpilot.main import app

    child_id = household[1]["id"]
    payload = _request(count)
    with DB.begin() as db:
        material = Material(child_id=child_id, title="Künstliche Fotosyntheseseite", subject="Biologie",
                            topic="Fotosynthese", content=CONTENT, confirmed=True, status="confirmed", revision=3)
        db.add(material)
        db.flush()
        payload["visual_context"]["sources"][0]["material_id"] = material.id
        prior_sources = {(material.id, 3)}
        plan = longer_plan(payload, PREVIOUS, prior_sources=prior_sources)
        output = render_longer_unit(plan, payload, PREVIOUS, prior_sources=prior_sources)
        assert not db.new and not db.dirty
        unit = LearningUnit(**{k: output[k] for k in ("subject", "topic", "explanation", "questions")},
                            child_id=child_id, status="active", introduction_seen=True, provider="local", synthetic=True)
        db.add(unit)
        db.flush()
        uid = unit.id
        db.add(UnitSource(unit_id=uid, material_id=material.id, revision=3))
    with TestClient(app, headers=HEADERS) as client:
        response = client.post("/api/auth/login", json={"username": "test-child", "password": "secure-child-pass-123"})
        assert response.status_code == 200
        client.headers["Authorization"] = "Bearer " + response.json()["token"]
        url = f"/api/units/{uid}"
        response = client.get(url)
        assert response.status_code == 200, response.text
        question_ids = [q["id"] for q in response.json()["questions"]]
        assert question_ids == [task["id"] for task in plan["tasks"]]
        assert all(not {"answer", "explanation", "hints", "feedback_explanation"} & question.keys()
                   for question in response.json()["questions"])
        # A literal source sentence can be one of several visible options;
        # that is not disclosure of which option is correct.
        projected = response.json()
        for question in projected["questions"]:
            question.pop("options")
        assert all(task["source_excerpt"] not in json.dumps(projected, ensure_ascii=False)
                   for task in plan["tasks"])
        with DB() as db:
            assert db.query(Attempt).count() == db.query(Activity).count() == db.query(Usage).count() == 0
        first = plan["tasks"][0]
        if count == 5:
            wrong = next(choice for choice in first["options"] if choice != first["answer"])
            wrong_response = client.post(f"{url}/questions/{first['id']}/answer",
                                         json={"answer": wrong, "guided_feedback": True})
            assert wrong_response.status_code == 200, wrong_response.text
            body = wrong_response.json()
            pending = body["unit"]["pending_feedback"]
            assert pending["outcome"] == "incorrect" and pending["explanation"] is None
            assert "Hinweis" in body["feedback"] and "noch einmal" in body["feedback"]
            assert client.get(url).json()["pending_feedback"] == pending
            assert client.post(f"{url}/feedback/acknowledge", json={"attempt_id": pending["attempt_id"]}).status_code == 200
            for index, expected in enumerate(first["hints"], 1):
                hint = client.post(f"{url}/questions/{first['id']}/hint")
                assert hint.status_code == 200, hint.text
                assert hint.json()["hint"] == expected
                assert hint.json()["hints_used"] == index
                assert first["answer"] not in hint.json()["hint"]
            assert len(client.get(url).json()["questions"][0]["attempts"]) == 1
        answer = client.post(f"{url}/questions/{first['id']}/answer", json={"answer": first["answer"]})
        assert answer.status_code == 200, answer.text
        assert answer.json()["assisted"] is (count == 5)

        response = client.get(url)
        assert response.status_code == 200
        saved = response.json()["questions"]
        assert saved[0]["feedback_explanation"] == first["source_excerpt"]
        assert all("feedback_explanation" not in q for q in saved[1:])
        assert all(task["source_excerpt"] not in json.dumps({key: value for key, value in question.items()
                   if key != "options"}, ensure_ascii=False)
                   for task, question in zip(plan["tasks"][1:], saved[1:], strict=True))
        if count == 5:
            second = plan["tasks"][1]
            independent = client.post(f"{url}/questions/{second['id']}/answer", json={"answer": second["answer"]})
            assert independent.status_code == 200, independent.text
            assert independent.json()["assisted"] is False
        with DB() as db:
            assert db.query(Attempt).count() == (3 if count == 5 else 1)
            assert db.query(Usage).count() == 0


@pytest.mark.parametrize("count", (3, 4, 5))
def test_larger_local_round_has_one_distinct_solution_graphic_per_verified_fact(count):
    from schulpilot.biology_focused_graphics import REFERENCES, longer_solution_proofs, validate

    payload = _request(count)
    plan = longer_plan(payload, PREVIOUS, prior_sources=PRIOR_SOURCES)
    proofs = longer_solution_proofs(plan, payload, PREVIOUS, prior_sources=PRIOR_SOURCES)
    assert list(proofs) == [task["id"] for task in plan["tasks"]]
    assert len({proof["id"] for proof in proofs.values()}) == count
    expected = {
        "carbon_leaves": (["Luft", "Blätter"], "Kohlenstoffdioxid"),
        "light_needed": (["Ohne Licht", "Keine Fotosynthese"], ""),
        "inputs": (["Wasser und Kohlenstoffdioxid", "Ausgangsstoffe"], ""),
    }
    assert not set(expected) & REFERENCES.keys()
    for task in plan["tasks"]:
        proof = proofs[task["id"]]
        validate(proof, payload["visual_context"]["sources"][0], task["fact_id"])
        assert proof["source_ref"] == plan["source_ref"]
        assert proof["block"]["disclosure"] == "solution"
        assert proof["block"]["source_excerpt"] == task["source_excerpt"]
        if task["fact_id"] in expected:
            labels, link = expected[task["fact_id"]]
            assert proof["block"]["labels"] == labels
            assert proof["block"]["scene"]["steps"][1]["edges"] == [{"start": "from", "end": "to", "label": link}]
    plan["tasks"][2]["fact_id"] = "water_roots"
    with pytest.raises(ValueError, match="nicht mehr gültig"):
        longer_solution_proofs(plan, payload, PREVIOUS, prior_sources=PRIOR_SOURCES)


@pytest.mark.parametrize("count", (3, 4, 5))
def test_longer_scenes_persist_only_with_dedicated_checked_context(household, count):
    from conftest import HEADERS
    from fastapi.testclient import TestClient
    from schulpilot import visual_references
    from schulpilot.biology_longer_visuals import LONGER_REFERENCES, render
    from schulpilot.db import DB, Child, LearningUnit, Material, UnitSource
    from schulpilot.learning import unit_data
    from schulpilot.main import app

    pupil = household[1]["id"]
    payload = _request(count)
    with DB.begin() as db:
        child = db.get(Child, pupil)
        source = Material(child_id=pupil, title="Künstliche Grafikseite", subject="Biologie",
                          topic="Fotosynthese", content=CONTENT, confirmed=True, status="confirmed")
        db.add(source)
        db.flush()
        incoming = {k: v for k, v in payload.items() if k != "visual_context"}
        original = visual_references.with_visual_context(db, child, incoming, [source])
        previous_sources = {(source.id, source.revision)}
        offered = {ref["id"] for ref in original["visual_context"]["references"]}
        assert REFERENCE in offered
        assert not offered & set(LONGER_REFERENCES.values())
        plan = longer_plan(original, PREVIOUS, prior_sources=previous_sources)
        data, visual = render(db, plan, original, PREVIOUS, prior_sources=previous_sources)
        assert not set(LONGER_REFERENCES.values()) & {ref["id"] for ref in
               visual_references.candidates(db, "Biologie", CONTENT, package_prepared=True)}
        request = {**original, "visual_context": visual}
        with pytest.raises(ValueError, match="eigenen geprüften Plan"):
            visual_references.validate_output(db, data, request)
        assert visual["sources"][0]["material_id"] == source.id
        assert len(visual["sources"]) == 1
        unit = LearningUnit(**{k: data[k] for k in ("subject", "topic", "explanation", "questions")},
                            child_id=pupil, status="active", introduction_seen=True, provider="local", synthetic=True)
        db.add(unit)
        db.flush()
        uid, source_id = unit.id, source.id
        db.add(UnitSource(unit_id=uid, material_id=source.id, revision=source.revision))
        validation = {"saved": plan, "payload": original, "previous": PREVIOUS, "prior_sources": previous_sources}
        wrong = copy.deepcopy(data)
        wrong["questions"][2]["explanation_steps"] = wrong["questions"][0]["explanation_steps"]
        with pytest.raises(ValueError, match="bestätigten längeren Fotosynthese-Plan"):
            visual_references.remember(db, unit, wrong, request, longer_biology=validation)
        visual_references.remember(db, unit, data, request, longer_biology=validation)
    with DB() as db:
        unit = db.get(LearningUnit, uid)
        view = unit_data(db, unit)
        assert view["explanation_visual_status"] == "ready"
        assert view["explanation_steps"][0]["reference"]["id"] == LONGER_REFERENCES["sugar_use"]
        assert all(not q["explanation_steps"] for q in view["questions"])
        parent_view = unit_data(db, unit, include_answers=True)
        assert parent_view["questions"][2]["explanation_steps"][0]["reference"]["id"] == LONGER_REFERENCES["carbon_leaves"]

    with TestClient(app, headers=HEADERS) as client:
        login = client.post("/api/auth/login", json={"username": "test-child", "password": "secure-child-pass-123"})
        assert login.status_code == 200
        client.headers["Authorization"] = "Bearer " + login.json()["token"]
        url = f"/api/units/{uid}"
        for task in plan["tasks"][:3]:
            answered = client.post(f"{url}/questions/{task['id']}/answer", json={"answer": task["answer"]})
            assert answered.status_code == 200, answered.text
        reopened = client.get(url)
        assert reopened.status_code == 200
        questions = reopened.json()["questions"]
        assert questions[2]["explanation_steps"][0]["reference"]["id"] == LONGER_REFERENCES["carbon_leaves"]
        assert all(not q["explanation_steps"] for q in questions[3:])
        with DB.begin() as db:
            db.get(Material, source_id).revision += 1
        changed = client.get(url)
        assert changed.status_code == 200
        assert all(not q["explanation_steps"] for q in changed.json()["questions"])
        assert len(changed.json()["questions"][2]["attempts"]) == 1


@pytest.mark.parametrize("count", (4, 5))
def test_light_transfer_uses_same_fact_in_a_new_situation_without_mutating_previous_plan(count):
    payload = _request(count)
    plan = longer_plan(payload, PREVIOUS, prior_sources=PRIOR_SOURCES)
    unchanged = copy.deepcopy(plan)
    attempt = {"question_id": "q4", "outcome": "correct", "assisted": True}
    seen = [task["prompt"] for task in plan["tasks"]]
    result = plan_light_transfer(plan, payload, PREVIOUS, prior_sources=PRIOR_SOURCES,
                                 previous_attempt=attempt, seen_prompts=seen)
    assert result["source_excerpt"] == "Ohne Licht läuft die Fotosynthese nicht ab."
    assert result["source_digest"] == plan["source_digest"]
    assert result["previous_question_id"] == "q4"
    assert result["question"]["prompt"] not in seen
    assert result["question"]["answer"] == "Nur bei der Pflanze im Licht."
    assert result["question"]["answer"] not in plan["tasks"][3]["options"]
    assert "assisted" not in result and "mastered" not in result
    assert plan == unchanged


@pytest.mark.parametrize("case", ("no_light_fact", "wrong_question", "wrong_answer", "unassisted",
                                  "wrong_assisted_type", "changed_source", "tampered_plan", "already_seen"))
def test_light_transfer_fails_closed_with_incomplete_or_stale_evidence(case):
    payload = _request(3 if case == "no_light_fact" else 5)
    plan = longer_plan(payload, PREVIOUS, prior_sources=PRIOR_SOURCES)
    attempt = {"question_id": "q4", "outcome": "correct", "assisted": True}
    seen = [task["prompt"] for task in plan["tasks"]]
    if case == "wrong_question":
        attempt["question_id"] = "q3"
    elif case == "wrong_answer":
        attempt["outcome"] = "incorrect"
    elif case == "unassisted":
        attempt["assisted"] = False
    elif case == "wrong_assisted_type":
        attempt["assisted"] = 1
    elif case == "changed_source":
        payload["visual_context"]["sources"][0]["content"] += "\nNachtrag."
    elif case == "tampered_plan":
        plan["tasks"][3]["source_excerpt"] = "Ohne Licht passiert etwas anderes."
    elif case == "already_seen":
        candidate = plan_light_transfer(plan, payload, PREVIOUS, prior_sources=PRIOR_SOURCES,
                                        previous_attempt=attempt, seen_prompts=seen)
        seen.append(candidate["question"]["prompt"].upper().replace(" ", "  "))
    assert plan_light_transfer(plan, payload, PREVIOUS, prior_sources=PRIOR_SOURCES,
                               previous_attempt=attempt, seen_prompts=seen) is None
