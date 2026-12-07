"""Artificial page anchors only; this does not enable generating rounds."""
import copy

import pytest
from schulpilot.package_prepared_circuit import REFERENCE
from schulpilot.physics_circuit_followup_plan import ENTRY_PROMPTS, REVISION, longer_plan, validate_plan

PREVIOUS = list(ENTRY_PROMPTS)
PRIOR = {("artificial-page", 2)}
BASE = ("Ein Stromkreis enthält eine Batterie, eine Lampe und Leitungen. "
        "Die Lampe leuchtet, wenn der Stromkreis geschlossen ist. "
        "Ein geöffneter Schalter unterbricht den Stromkreis.")
ENERGY = "Die Batterie liefert elektrische Energie."
WIRES = "Die Leitungen verbinden die Bauteile."
LAMP = "Die Lampe wandelt elektrische Energie in Licht und Wärme um."
PATH = "Der Strom fließt vom einen Pol der Batterie durch den Stromkreis zum anderen Pol."
CONTENT = "\n".join((BASE, ENERGY, WIRES, LAMP, PATH))


def _payload(count=5, content=CONTENT):
    return {"required_subject": "Physik", "required_topic": "Der einfache Stromkreis",
            "study_block": {"mode": "understand", "question_count": count},
            "visual_context": {"required": True, "references": [
                {"id": REFERENCE, "version": 1, "digest": "a" * 64, "subject": "Physik"}],
                "sources": [{"ref": "p1", "material_id": "artificial-page", "revision": 2,
                             "subject": "Physik", "content": content}]}}


@pytest.mark.parametrize("count", (3, 4, 5))
def test_exact_count_matches_separate_literal_facts_on_same_prior_page(count):
    payload = _payload(count)
    plan = longer_plan(payload, PREVIOUS, prior_sources=PRIOR)
    assert plan["revision"] == REVISION and len(plan["tasks"]) == count
    assert [task["fact_id"] for task in plan["tasks"]] == ["open_switch", "battery", "wires", "lamp", "path"][:count]
    assert len({task["prompt"] for task in plan["tasks"]} | set(ENTRY_PROMPTS)) == count + 2
    assert all(task["source_excerpt"] in CONTENT and task["options"].count(task["answer"]) == 1
               for task in plan["tasks"])
    assert payload == _payload(count)
    validate_plan(plan, payload, PREVIOUS, prior_sources=PRIOR)


@pytest.mark.parametrize("change", ("revision", "other_page", "reference", "source_text", "prompt", "answer", "phase"))
def test_plan_refuses_changed_evidence_binding_or_output(change):
    payload = _payload()
    plan = longer_plan(payload, PREVIOUS, prior_sources=PRIOR)
    context = payload["visual_context"]
    if change == "revision":
        context["sources"][0]["revision"] += 1
    elif change == "other_page":
        context["sources"][0]["material_id"] = "elsewhere"
    elif change == "reference":
        context["references"][0]["digest"] = "b" * 64
    elif change == "source_text":
        context["sources"][0]["content"] += "\nDas ist eine zusätzliche Zeile."
    elif change == "prompt":
        plan["tasks"][1]["prompt"] = "Eine andere Aufgabe"
    elif change == "phase":
        payload["study_block"]["mode"] = "apply"
    else:
        plan["tasks"][1]["answer"] = plan["tasks"][1]["options"][0]
    with pytest.raises(ValueError, match="nicht mehr"):
        validate_plan(plan, payload, PREVIOUS, prior_sources=PRIOR)


@pytest.mark.parametrize("replacement", (
    "„" + PATH + "“",
    PATH + " Diese Aussage ist falsch.",
    "Aufgabe: Schreibe ab.\n„" + PATH + "“",
    "Gegenbeispiel:\n" + PATH,
    PATH.rstrip(".") + "?",
    PATH.replace("fließt", "fließt nicht"),
))
def test_unsupported_fifth_fact_does_not_shrink_or_borrow_from_another_page(replacement):
    payload = _payload(content=CONTENT.replace(PATH, replacement))
    assert longer_plan(payload, PREVIOUS, prior_sources=PRIOR) is None
    separate = copy.deepcopy(payload["visual_context"]["sources"][0])
    separate.update(ref="p2", material_id="another-page", content=PATH)
    payload["visual_context"]["sources"].append(separate)
    assert longer_plan(payload, PREVIOUS, prior_sources=PRIOR) is None


def test_base_is_not_a_premise_if_quoted_or_introduced_as_a_task():
    for opening in ("„" + BASE + "“", "Aufgabe zum Überprüfen:\n" + BASE, BASE + " Das ist falsch."):
        assert longer_plan(_payload(content=CONTENT.replace(BASE, opening)), PREVIOUS, prior_sources=PRIOR) is None


@pytest.mark.parametrize("count", [True, 1, 2, 6, 3.0, "4"])
def test_baseline_and_unrecognized_counts_are_left_alone(count):
    assert longer_plan(_payload(count), PREVIOUS, prior_sources=PRIOR) is None


def test_nonmatching_entry_and_other_practice_routes_are_left_alone():
    assert longer_plan(_payload(), PREVIOUS + ["Eine weitere Aufgabe"], prior_sources=PRIOR) is None
    assert longer_plan(_payload(), PREVIOUS, prior_sources={("another-page", 2)}) is None
    for permit in ("review", "selected_groups", "notebook_practice", "homework_practice", "exam_preparation"):
        assert longer_plan({**_payload(), permit: True}, PREVIOUS, prior_sources=PRIOR) is None


def test_confirmed_artificial_page_and_registered_circuit_reference_are_accepted(household):
    from schulpilot.db import DB, Material
    from schulpilot.physics_circuit_followup_output import render
    from schulpilot.physics_circuit_followup_visuals import open_switch_solution
    from schulpilot.source_lineage import learning_source
    from schulpilot.visual_references import candidates

    with DB.begin() as db:
        page = Material(child_id=household[1]["id"], subject="Physik", topic="Stromkreis",
                        title="Künstliche Stromkreisseite", content=CONTENT,
                        confirmed=True, status="confirmed", revision=2)
        db.add(page)
        db.flush()
        safe = learning_source(db, page, revision=2)
        registered = candidates(db, "Physik", safe["content"], package_prepared=True)
        reference = next(row for row in registered if row["id"] == REFERENCE)
        payload = _payload(content=safe["content"])
        payload["visual_context"]["sources"][0]["material_id"] = page.id
        payload["visual_context"]["references"] = [reference]
        bound = {(page.id, 2)}
        plan = longer_plan(payload, PREVIOUS, prior_sources=bound)
        assert plan["source_material_id"] == page.id and len(plan["tasks"]) == 5
        validate_plan(plan, payload, PREVIOUS, prior_sources=bound)
        data = render(plan, payload, PREVIOUS, prior_sources=bound)
        proof = open_switch_solution(plan, payload, PREVIOUS, data["questions"][0], prior_sources=bound)
        assert proof["reference"]["digest"] == reference["digest"]
        assert proof["block"]["source_excerpt"] in safe["content"]


@pytest.mark.parametrize("count", (3, 4, 5))
def test_private_output_is_exact_and_keeps_source_explanations_out_of_intro(count):
    from schulpilot.physics_circuit_followup_output import render

    payload = _payload(count)
    plan = longer_plan(payload, PREVIOUS, prior_sources=PRIOR)
    data = render(plan, payload, PREVIOUS, prior_sources=PRIOR)
    assert (data["subject"], data["topic"]) == ("Physik", "Der einfache Stromkreis")
    assert len(data["questions"]) == count
    for task, question in zip(plan["tasks"], data["questions"], strict=True):
        assert question["explanation"] == task["source_excerpt"]
        assert question["answer"] == task["answer"]
        assert question["answer"] not in data["explanation"] and task["source_excerpt"] not in data["explanation"]
        assert not {"source_excerpt", "source_digest", "fact_id"} & question.keys()
    plan["tasks"][0]["source_excerpt"] = "Die Batterie ist immer entladen."
    with pytest.raises(ValueError, match="nicht mehr"):
        render(plan, payload, PREVIOUS, prior_sources=PRIOR)


def test_child_sees_only_exact_source_feedback_after_correct_answer(household):
    from conftest import HEADERS
    from fastapi.testclient import TestClient
    from schulpilot.db import DB, Attempt, LearningUnit, Material, UnitSource, Usage
    from schulpilot.main import app
    from schulpilot.physics_circuit_followup_output import render
    from schulpilot.source_lineage import learning_source
    from schulpilot.visual_references import candidates
    from sqlalchemy import func, select

    child_id = household[1]["id"]
    with DB.begin() as db:
        page = Material(child_id=child_id, subject="Physik", topic="Stromkreis",
                        title="Künstliche Stromkreisseite", content=CONTENT,
                        confirmed=True, status="confirmed", revision=2)
        db.add(page)
        db.flush()
        safe = learning_source(db, page, revision=2)
        registered = candidates(db, "Physik", safe["content"], package_prepared=True)
        reference = next(row for row in registered if row["id"] == REFERENCE)
        payload = _payload(content=safe["content"])
        payload["visual_context"]["sources"][0]["material_id"] = page.id
        payload["visual_context"]["references"] = [reference]
        bound = {(page.id, 2)}
        plan = longer_plan(payload, PREVIOUS, prior_sources=bound)
        data = render(plan, payload, PREVIOUS, prior_sources=bound)
        unit = LearningUnit(**{key: data[key] for key in ("subject", "topic", "explanation", "questions")},
                            child_id=child_id, material_id=page.id, provider="local", synthetic=True,
                            status="active", introduction_seen=True)
        db.add(unit)
        db.flush()
        uid = unit.id
        db.add(UnitSource(unit_id=uid, material_id=page.id, revision=2))

    task = plan["tasks"][0]
    with TestClient(app, headers=HEADERS) as client:
        login = client.post("/api/auth/login", json={"username": "test-child", "password": "secure-child-pass-123"})
        assert login.status_code == 200
        client.headers["Authorization"] = "Bearer " + login.json()["token"]
        url = f"/api/units/{uid}"
        initial = client.get(url)
        assert initial.status_code == 200
        assert all(not {"answer", "explanation", "hints", "feedback_explanation"} & question.keys()
                   for question in initial.json()["questions"])
        assert task["source_excerpt"] not in initial.text
        wrong = next(option for option in task["options"] if option != task["answer"])
        failed = client.post(f"{url}/questions/{task['id']}/answer",
                             json={"answer": wrong, "guided_feedback": True})
        assert failed.status_code == 200, failed.text
        pending = failed.json()["unit"]["pending_feedback"]
        assert pending["outcome"] == "incorrect" and pending["explanation"] is None
        assert client.get(url).json()["pending_feedback"] == pending
        acknowledged = client.post(f"{url}/feedback/acknowledge", json={"attempt_id": pending["attempt_id"]})
        assert acknowledged.status_code == 200, acknowledged.text
        answered = client.post(f"{url}/questions/{task['id']}/answer", json={"answer": task["answer"]})
        assert answered.status_code == 200, answered.text
        assert answered.json()["outcome"] == "correct"
        resumed = client.get(url)
        assert resumed.status_code == 200
        saved = resumed.json()["questions"]
        assert saved[0]["feedback_explanation"] == task["source_excerpt"]
        assert all(not question.get("feedback_explanation") for question in saved[1:])
    with DB() as db:
        assert db.scalar(select(func.count()).select_from(Usage)) == 0
        saved = list(db.scalars(select(Attempt).where(Attempt.unit_id == uid).order_by(Attempt.created)))
        assert [(a.answer, a.outcome, a.assisted) for a in saved] == [
            (wrong, "incorrect", False), (task["answer"], "correct", True),
        ]


def test_only_the_open_switch_task_can_receive_its_exact_solution_visual():
    from schulpilot.physics_circuit_followup_output import render
    from schulpilot.physics_circuit_followup_visuals import open_switch_solution

    payload = _payload()
    plan = longer_plan(payload, PREVIOUS, prior_sources=PRIOR)
    data = render(plan, payload, PREVIOUS, prior_sources=PRIOR)
    question = data["questions"][0]
    proof = open_switch_solution(plan, payload, PREVIOUS, question, prior_sources=PRIOR)
    assert proof["source_ref"] == "p1" and proof["block"]["source_excerpt"] == BASE
    assert proof["block"]["variant"] == "open" and proof["block"]["disclosure"] == "solution"
    assert proof["reference"] == plan["reference"]
    assert proof["question_id"] == question["id"]
    for changed in [*data["questions"][1:], {**question, "prompt": "Was passiert beim geschlossenen Schalter?"},
                    {**question, "explanation": "Der Schalter liefert Energie."}]:
        with pytest.raises(ValueError, match="passt nicht"):
            open_switch_solution(plan, payload, PREVIOUS, changed, prior_sources=PRIOR)
    payload["visual_context"]["sources"][0]["revision"] += 1
    with pytest.raises(ValueError, match="nicht mehr"):
        open_switch_solution(plan, payload, PREVIOUS, question, prior_sources=PRIOR)


def test_each_additional_circuit_fact_has_one_source_bound_solution_scene():
    from schulpilot.physics_circuit_followup_output import render
    from schulpilot.physics_circuit_followup_visuals import fact_scene

    payload = _payload()
    plan = longer_plan(payload, PREVIOUS, prior_sources=PRIOR)
    data = render(plan, payload, PREVIOUS, prior_sources=PRIOR)
    facts = list(zip(plan["tasks"][1:], data["questions"][1:], strict=True))
    for task, question in facts:
        scene = fact_scene(plan, payload, PREVIOUS, question, prior_sources=PRIOR)
        assert scene["fact_id"] == task["fact_id"] and scene["question_id"] == task["id"]
        assert scene["source_digest"] == plan["source_digest"]
        assert scene["block"]["source_excerpt"] == task["source_excerpt"]
        assert scene["block"]["disclosure"] == "solution"
        assert not scene["block"]["scene"]["steps"][0]["edges"]
        assert len(scene["block"]["scene"]["steps"][-1]["edges"]) == len(scene["block"]["labels"]) - 1
        assert all(row["source_excerpt"] == task["source_excerpt"] for row in scene["block"]["scene"]["steps"])
    swapped = {**facts[1][1], "id": facts[0][1]["id"]}
    with pytest.raises(ValueError, match="passt nicht"):
        fact_scene(plan, payload, PREVIOUS, swapped, prior_sources=PRIOR)
    with pytest.raises(ValueError, match="passt nicht"):
        fact_scene(plan, payload, PREVIOUS, data["questions"][0], prior_sources=PRIOR)


def test_registered_circuit_scenes_are_bound_and_never_generically_offered(household):
    from fastapi import HTTPException
    from schulpilot.db import DB
    from schulpilot.learning_assets import public_spec
    from schulpilot.physics_circuit_followup_output import render
    from schulpilot.physics_circuit_followup_visuals import bind_fact_scene, private_scene_recipes
    from schulpilot.visual_reference_models import VisualReference
    from schulpilot.visual_references import candidates

    payload = _payload()
    plan = longer_plan(payload, PREVIOUS, prior_sources=PRIOR)
    data = render(plan, payload, PREVIOUS, prior_sources=PRIOR)
    with DB.begin() as db:
        expected = {recipe["id"] for recipe in private_scene_recipes()}
        generic = {row["id"] for row in candidates(db, "Physik", CONTENT, package_prepared=True)}
        assert REFERENCE in generic and not expected & generic

        actual = set()
        for question in data["questions"][1:]:
            proof = bind_fact_scene(db, plan, payload, PREVIOUS, question, prior_sources=PRIOR)
            reference = proof["reference"]
            actual.add(reference["id"])
            assert db.get(VisualReference, (reference["id"], reference["version"])).digest == reference["digest"]
            with pytest.raises(HTTPException) as error:
                public_spec(db, {"subject": "Physik", "recipe_id": reference["id"],
                                 "recipe_version": reference["version"], "level_band": "lower_secondary",
                                 "catalog_topic_id": "artificial-physik"})
            assert error.value.status_code == 422 and "Darstellungsrezept" in error.value.detail
        assert actual == expected - {"physics.circuit.practice.recall_closed"}
        bad = db.get(VisualReference, ("physics.circuit.practice.battery", 1))
        bad.digest = "0" * 64
        db.flush()
        with pytest.raises(ValueError, match="passt nicht"):
            bind_fact_scene(db, plan, payload, PREVIOUS, data["questions"][1], prior_sources=PRIOR)


@pytest.mark.parametrize("count", (3, 4, 5))
def test_dedicated_circuit_visual_snapshot_discloses_only_answered_solution(household, count):
    from conftest import HEADERS
    from fastapi.testclient import TestClient
    from schulpilot import visual_references
    from schulpilot.db import DB, Attempt, LearningUnit, Material, UnitSource
    from schulpilot.main import app
    from schulpilot.physics_circuit_followup_visuals import prepare_visuals
    from schulpilot.source_lineage import learning_source
    from schulpilot.visual_reference_models import UnitVisualSnapshot
    from sqlalchemy import select

    child_id = household[1]["id"]
    with DB.begin() as db:
        page = Material(child_id=child_id, subject="Physik", topic="Stromkreis",
                        title="Künstliche Stromkreisseite", content=CONTENT,
                        confirmed=True, status="confirmed", revision=2)
        db.add(page)
        db.flush()
        safe = learning_source(db, page, revision=2)
        refs = visual_references.candidates(db, "Physik", safe["content"], package_prepared=True)
        reference = next(row for row in refs if row["id"] == REFERENCE)
        payload = _payload(count, content=safe["content"])
        payload["visual_context"]["sources"][0]["material_id"] = page.id
        payload["visual_context"]["references"] = [reference]
        bound = {(page.id, 2)}
        plan = longer_plan(payload, PREVIOUS, prior_sources=bound)
        data, context = prepare_visuals(db, plan, payload, PREVIOUS, prior_sources=bound)
        assert data["explanation_steps"][0]["reference"]["id"] == "physics.circuit.practice.recall_closed"
        assert plan["tasks"][0]["source_excerpt"] not in data["explanation_steps"][0]["text"]
        project = {**payload, "visual_context": context}
        with pytest.raises(ValueError, match="gewählten Lernweg"):
            visual_references.validate_output(db, data, project)
        unit = LearningUnit(**{key: data[key] for key in ("subject", "topic", "explanation", "questions")},
                            child_id=child_id, material_id=page.id, provider="local", synthetic=True,
                            status="active", introduction_seen=True)
        db.add(unit)
        db.flush()
        uid, page_id = unit.id, page.id
        db.add(UnitSource(unit_id=uid, material_id=page_id, revision=2))
        binding = {"saved": plan, "payload": payload, "previous_prompts": PREVIOUS, "prior_sources": bound}
        wrong = copy.deepcopy(data)
        wrong["questions"][1]["explanation_steps"] = wrong["questions"][0]["explanation_steps"]
        with pytest.raises(ValueError, match="passt nicht"):
            visual_references.remember(db, unit, wrong, project, longer_physics=binding)
        visual_references.remember(db, unit, data, project, longer_physics=binding)
        assert db.get(UnitVisualSnapshot, uid).status == "ready"

    with TestClient(app, headers=HEADERS) as client:
        login = client.post("/api/auth/login", json={"username": "test-child", "password": "secure-child-pass-123"})
        assert login.status_code == 200
        client.headers["Authorization"] = "Bearer " + login.json()["token"]
        url = f"/api/units/{uid}"
        initial = client.get(url)
        assert initial.status_code == 200, initial.text
        assert initial.json()["explanation_visual_status"] == "ready"
        assert all(not question["explanation_steps"] for question in initial.json()["questions"])
        first = plan["tasks"][0]
        answer = client.post(f"{url}/questions/{first['id']}/answer", json={"answer": first["answer"]})
        assert answer.status_code == 200, answer.text
        opened = client.get(url).json()["questions"]
        assert opened[0]["explanation_steps"][0]["reference"]["id"] == REFERENCE
        assert all(not question["explanation_steps"] for question in opened[1:])
        with DB.begin() as db:
            db.get(Material, page_id).revision += 1
        changed = client.get(url)
        assert changed.status_code == 200, changed.text
        assert all(not question["explanation_steps"] for question in changed.json()["questions"])
    with DB() as db:
        saved = db.scalar(select(Attempt).where(Attempt.unit_id == uid))
        assert saved.answer == plan["tasks"][0]["answer"]
