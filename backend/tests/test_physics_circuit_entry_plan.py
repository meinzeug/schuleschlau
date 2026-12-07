"""Artificial two-question entry and exact continuity with later practice."""
import copy

import pytest
from schulpilot.physics_circuit_entry_plan import entry_plan, render_entry
from schulpilot.physics_circuit_followup_plan import ENTRY_PROMPTS, longer_plan
from test_physics_circuit_followup_plan import BASE, CONTENT, PRIOR, _payload


def _entry(content=CONTENT):
    payload = _payload(content=content)
    payload["package_partition"] = 1
    payload["selected_groups"] = [{"id": "g1", "subject": "Physik", "round_question_count": 2}]
    source_binding = [{"material_id": "artificial-page", "revision": 2, "source_digest": "a" * 64}]
    payload["learning_entry"] = {"source_refs": copy.deepcopy(source_binding),
        "units": [{"group_id": "g1", "subject": "Physik", "prefix": "test",
                   "entry_mode": "source_probe", "allocation_version": 2, "probes": [], "source_refs": source_binding}]}
    payload["visual_context"]["sources"][0]["group_id"] = "g1"
    return payload


def test_exact_entry_prompts_are_the_source_bound_input_to_followup():
    payload = _entry()
    before = copy.deepcopy(payload)
    plan = entry_plan(payload, [])
    assert [task["role"] for task in plan["tasks"]] == ["prior_check", "practice"]
    data = render_entry(plan, payload, [])
    actual = [question["prompt"] for question in data["questions"]]
    assert actual == list(ENTRY_PROMPTS)
    assert payload == before
    for task, question in zip(plan["tasks"], data["questions"], strict=True):
        assert question["explanation"] == task["source_excerpt"]
        assert question["answer"] not in data["explanation"]
        assert task["source_excerpt"] not in data["explanation"]
        assert question["options"].count(question["answer"]) == 1
    saved_binding = {(plan["source_material_id"], plan["source_revision"])}
    assert saved_binding == PRIOR
    followup = longer_plan(_payload(), actual, prior_sources=saved_binding)
    assert len(followup["tasks"]) == 5
    assert {q["prompt"] for q in followup["tasks"]}.isdisjoint(actual)


@pytest.mark.parametrize("change", ("revision", "digest", "content", "answer", "count", "role", "entry_binding"))
def test_entry_preview_refuses_changed_source_or_task_contract(change):
    payload = _entry()
    plan = entry_plan(payload, [])
    if change == "revision":
        payload["visual_context"]["sources"][0]["revision"] += 1
    elif change == "digest":
        payload["visual_context"]["references"][0]["digest"] = "b" * 64
    elif change == "content":
        payload["visual_context"]["sources"][0]["content"] += "\nKünstliche Ergänzung."
    elif change == "answer":
        plan["tasks"][0]["answer"] = plan["tasks"][0]["options"][1]
    elif change == "count":
        payload["selected_groups"][0]["round_question_count"] = 3
    elif change == "role":
        payload["learning_entry"]["units"][0]["entry_mode"] = "reuse_evidence"
    else:
        payload["learning_entry"]["source_refs"][0]["source_digest"] = "b" * 64
    with pytest.raises(ValueError, match="nicht mehr"):
        render_entry(plan, payload, [])


def test_entry_does_not_replace_other_requests_or_borrow_multiple_pages():
    assert entry_plan(_entry(), ["Vorherige Aufgabe"]) is None
    assert entry_plan(_entry(CONTENT.replace(BASE, "„" + BASE + "“")), []) is None
    payload = _entry()
    payload["visual_context"]["sources"].append({**payload["visual_context"]["sources"][0], "ref": "p2"})
    assert entry_plan(payload, []) is None
    payload = _entry()
    payload["learning_entry"]["units"][0]["probes"] = [{"id": "already_chosen"}]
    assert entry_plan(payload, []) is None


def test_entry_lamp_proof_rejects_relabelled_open_state_and_early_disclosure():
    from schulpilot.physics_circuit_entry_plan import check_closed_lamp_solution, closed_lamp_solution

    payload = _entry()
    saved = entry_plan(payload, [])
    data = render_entry(saved, payload, [])
    first, second = data["questions"]
    proof = closed_lamp_solution(saved, payload, [], second)
    assert proof["source_ref"] == saved["source_ref"]
    assert proof["block"]["variant"] == "closed"
    assert proof["block"]["disclosure"] == "solution"
    assert not data["explanation_steps"]
    assert not first["explanation_steps"] and not second["explanation_steps"]
    check_closed_lamp_solution(saved, payload, [], second, proof)
    for block in ({**proof["block"], "variant": "open"},
                  {**proof["block"], "disclosure": "given"}):
        with pytest.raises(ValueError, match="nicht mehr"):
            check_closed_lamp_solution(saved, payload, [], second, {**proof, "block": block})
    for question in (first, {**second, "options": list(reversed(second["options"]))}):
        with pytest.raises(ValueError, match="nicht mehr"):
            check_closed_lamp_solution(saved, payload, [], question, proof)
    changed = copy.deepcopy(payload)
    changed["visual_context"]["sources"][0]["revision"] += 1
    with pytest.raises(ValueError, match="nicht mehr"):
        check_closed_lamp_solution(saved, changed, [], second, proof)

def test_closed_lamp_pair_roundtrips_in_exact_private_part_receipt():
    from schulpilot import package_partitions
    from schulpilot.physics_circuit_entry_plan import bind_partition
    from test_package_partitions import plan, source

    payload = _entry()
    payload["package_partition"] = 0
    page = {**source(0, subject="Physik"), "content": CONTENT, "id": "artificial-page", "revision": 2}
    compiled = plan([page])
    payload["package_plan_digest"] = compiled["digest"]
    saved = entry_plan(payload, [])
    data = bind_partition(saved, payload, [], compiled)
    context = {key: payload[key] for key in ("learning_entry", "visual_context")}
    state = package_partitions.store_validated_part({}, compiled, 0, data, job_id="artificial-job",
        provider="local", model="artificial-circuit", config_revision=32, context=context)
    receipt, = package_partitions.validated_parts(state, compiled)
    unit, = receipt["output"]["units"]
    assert unit["group_id"] == "g1"
    assert [question["prompt"] for question in unit["questions"]] == list(ENTRY_PROMPTS)
    assert receipt["context"] == context
    assert receipt["output"] == data
    stale = plan([{**page, "revision": 3}])
    for changed in (
        payload | {"package_plan_digest": "0" * 64},
        payload | {"package_partition": 1},
    ):
        with pytest.raises(ValueError, match="nicht mehr"):
            bind_partition(entry_plan(changed, []), changed, [], compiled)
    with pytest.raises(ValueError, match="nicht mehr"):
        bind_partition(saved, payload | {"package_plan_digest": stale["digest"]}, [], stale)
    state["package_outputs"]["0"]["output"]["units"][0]["questions"].reverse()
    with pytest.raises(ValueError, match="nicht mehr"):
        package_partitions.validated_parts(state, compiled)


def _actual_entry(db, child):
    from schulpilot import learning_entry, visual_references
    from schulpilot.db import Material
    from schulpilot.source_lineage import learning_source
    from test_package_partitions import group, plan

    child_id = child.id
    page = Material(child_id=child_id, subject="Physik", topic="Stromkreis",
                    title="Künstliche Stromkreisseite", content=CONTENT,
                    confirmed=True, status="confirmed", revision=2)
    db.add(page)
    db.flush()
    safe = {**learning_source(db, page, revision=2), "id": page.id, "subject": page.subject, "topic": page.topic}
    selected = group([safe])
    reserved = plan([safe], [selected], child_id=child_id)
    payload = {"function": "package", "package_partition": 0, "package_plan_digest": reserved["digest"],
               "selected_groups": [selected]}
    payload = visual_references.with_visual_context(db, child, payload, [page], groups=[selected])
    payload = learning_entry.with_learning_entry(db, child, payload, [page], groups=[selected], enabled=True)
    payload = learning_entry.limit_partition_probes(payload)
    saved = entry_plan(payload, [])
    assert saved is not None, payload["learning_entry"]
    return page, safe, selected, reserved, payload, saved


@pytest.mark.parametrize("change", ("none", "revision", "recipe", "history", "ownership"))
def test_checked_private_entry_rederives_current_child_source_and_recipe(household, change):
    from schulpilot.db import DB, Child, LearningUnit
    from schulpilot.physics_circuit_entry_plan import checked_partition
    from schulpilot.visual_reference_models import VisualReference
    from test_package_partitions import plan

    child_id = household[1]["id"]
    with DB.begin() as db:
        child = db.get(Child, child_id)
        page, safe, selected, reserved, payload, saved = _actual_entry(db, child)
        data, proof = checked_partition(db, child, saved, payload, [], reserved)
        assert proof["question_id"] == data["units"][0]["questions"][1]["id"]
        assert proof["block"]["variant"] == "closed"
        if change == "none":
            return
        if change == "ownership":
            reserved = plan([safe], [selected], child_id="foreign-child")
        elif change == "recipe":
            ref = saved["reference"]
            db.get(VisualReference, (ref["id"], ref["version"])).recipe = {"unexpected": True}
        elif change == "history":
            db.add(LearningUnit(child_id=child_id, material_id=page.id, subject="Physik", topic="Künstlich",
                                explanation="Alte künstliche Runde.", questions=[data["units"][0]["questions"][0]],
                                provider="local", synthetic=True))
        else:
            page.revision += 1
        db.flush()
        with pytest.raises(ValueError):
            checked_partition(db, child, saved, payload, [], reserved)


@pytest.mark.parametrize("invalidate", ("page", "swapped_scene"))
def test_entry_lamp_snapshot_shows_only_after_correct_answer(household, invalidate):
    from conftest import HEADERS
    from fastapi.testclient import TestClient
    from schulpilot.db import DB, Attempt, Child, LearningUnit, Material, UnitSource
    from schulpilot.main import app
    from schulpilot.physics_circuit_entry_plan import checked_partition
    from schulpilot.physics_circuit_entry_snapshot import remember
    from schulpilot.visual_reference_models import UnitVisualSnapshot
    from sqlalchemy import select

    child_id = household[1]["id"]
    with DB.begin() as db:
        child = db.get(Child, child_id)
        page, _, _, reserved, payload, saved = _actual_entry(db, child)
        data, proof = checked_partition(db, child, saved, payload, [], reserved)
        value = data["units"][0]
        unit = LearningUnit(**{key: value[key] for key in ("subject", "topic", "explanation", "questions")},
            child_id=child_id, material_id=page.id, provider="local", synthetic=True, status="active",
            introduction_seen=True)
        db.add(unit)
        db.flush()
        uid, page_id = unit.id, page.id
        db.add(UnitSource(unit_id=uid, material_id=page_id, revision=page.revision))
        with pytest.raises(ValueError):
            remember(db, unit, saved, payload, [], {**proof, "block": {**proof["block"], "variant": "open"}})
        remember(db, unit, saved, payload, [], proof)
        first, second = unit.questions

    with TestClient(app, headers=HEADERS) as client:
        login = client.post("/api/auth/login", json={"username": "test-child", "password": "secure-child-pass-123"})
        assert login.status_code == 200
        client.headers["Authorization"] = "Bearer " + login.json()["token"]
        url = f"/api/units/{uid}"

        def read():
            result = client.get(url)
            assert result.status_code == 200, result.text
            return result.json()

        initial = read()
        assert initial["explanation_visual_status"] == "ready" and not initial["explanation_steps"]
        assert all(not question["explanation_steps"] for question in initial["questions"])
        for task, answer in ((first, first["answer"]), (second, second["options"][0])):
            response = client.post(f"{url}/questions/{task['id']}/answer", json={"answer": answer})
            assert response.status_code == 200, response.text
        assert all(not question["explanation_steps"] for question in read()["questions"])
        response = client.post(f"{url}/questions/{second['id']}/answer", json={"answer": second["answer"]})
        assert response.status_code == 200, response.text
        shown = read()["questions"]
        assert not shown[0]["explanation_steps"]
        block, = shown[1]["explanation_steps"][0]["presentation"]["blocks"]
        assert block["variant"] == "closed" and block["disclosure"] == "solution"
        with DB.begin() as db:
            if invalidate == "page":
                db.get(Material, page_id).revision += 1
            else:
                row = db.get(UnitVisualSnapshot, uid)
                stored = copy.deepcopy(row.question_steps)
                stored[second["id"]][0]["presentation"]["blocks"][0]["variant"] = "open"
                row.question_steps = stored
        assert all(not question["explanation_steps"] for question in read()["questions"])
    with DB() as db:
        attempts = list(db.scalars(select(Attempt).where(Attempt.unit_id == uid)))
        assert sorted((attempt.question_id, attempt.outcome) for attempt in attempts) == sorted([
            (first["id"], "correct"), (second["id"], "incorrect"), (second["id"], "correct")])


@pytest.mark.parametrize("change", ("none", "proof", "output", "bound_context"))
def test_checked_solution_receipt_can_be_independently_rederived(household, change):
    from schulpilot import package_partitions
    from schulpilot.db import DB, Child
    from schulpilot.physics_circuit_entry_receipt import KEY, prepare, recheck

    with DB.begin() as db:
        child = db.get(Child, household[1]["id"])
        _, _, _, reserved, payload, saved = _actual_entry(db, child)
        data, context = prepare(db, child, saved, payload, [], reserved)
        kwargs = dict(job_id="artificial-job", provider="local", model="artificial-circuit", config_revision=32)
        state = package_partitions.store_validated_part({}, reserved, 0, data, context=context, **kwargs)
        receipt, = package_partitions.validated_parts(state, reserved)
        recovered, marker = recheck(db, child, receipt, reserved)
        assert recovered == {key: value for key, value in payload.items() if key != "materials"}
        assert marker["plan"] == saved and marker["proof"]["block"]["variant"] == "closed"
        if change == "none":
            return
        if change == "proof":
            context["learning_entry"][KEY]["proof"]["block"]["variant"] = "open"
        elif change == "output":
            data["units"][0]["questions"].reverse()
        else:
            context["visual_context"]["sources"][0]["revision"] += 1
        # A self-consistent stored checksum is not enough to prove the content.
        rewritten = package_partitions.store_validated_part({}, reserved, 0, data, context=context, **kwargs)
        invalid, = package_partitions.validated_parts(rewritten, reserved)
        with pytest.raises(ValueError):
            recheck(db, child, invalid, reserved)
