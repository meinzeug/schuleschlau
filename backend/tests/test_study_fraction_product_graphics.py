"""Source-bound product proof, using only synthetic tasks and mock transport."""

import copy
import json

import httpx
import pytest
from schulpilot import providers, schemas, subject_content, visual_references
from schulpilot import study_fraction_product_graphics as product
from schulpilot.db import DB, Child, Family, LearningUnit, Material, User
from schulpilot.graphic_schema import bind_coherent_graphics
from schulpilot.study_fraction_integer import plan, source_rule
from schulpilot.visual_reference_models import UnitVisualSnapshot
from test_presentation_capability_paths import _config

CONTENT = (
    "Multipliziere beim Rechnen nur den Zähler mit der ganzen Zahl. "
    "Der Nenner bleibt zunächst unverändert.\n\nOriginalbeispiele: 1/5 und 2/7."
)


@pytest.mark.parametrize("suffix,accepted", [
    ("Der Wert des Bruchs ändert sich beim Kürzen nicht.", True),
    ("Der Wert des Bruchs ändert sich beim Kürzen nicht. Das gilt nicht.", False),
    ("Der Wert des Bruchs ändert sich beim Kürzen nicht und die Regel gilt nicht.", False),
    ("Das gilt nicht.", False),
    ("Die Rechnung ist falsch.", False),
    ("Der Wert des Bruchs ändert sich beim Kürzen. Nicht immer.", False),
])
def test_independent_negated_cancellation_sentence_is_narrowly_recognized(suffix, accepted):
    rule = CONTENT.split("\n\n")[0]
    payload = {"required_subject": "Mathematik", "required_topic": "Brüche multiplizieren",
        "material": {"content": rule + " " + suffix}, "study_block": {"mode": "understand"}}
    assert bool(source_rule(payload)) is accepted


def test_the_known_artificial_page_rule_is_not_lost_to_its_later_cancellation_sentence():
    from test_auto_followup_real_ai_optin import LINES

    payload = {"required_subject": "Mathematik", "required_topic": "Brüche multiplizieren",
        "material": {"content": "\n".join(LINES)}, "study_block": {"mode": "understand"}}
    assert source_rule(payload)
    payload["material"]["content"] = "Diese Regel gilt nicht. " + payload["material"]["content"]
    assert source_rule(payload) is None


@pytest.fixture
def household():
    # The proof tests require no HTTP login; keep the family entirely synthetic.
    with DB.begin() as db:
        family = Family(name="Artificial", synthetic=True)
        user = User(username="artificial-child", display_name="Artificial", password_hash="unused", role="child")
        db.add_all([family, user])
        db.flush()
        child = Child(user_id=user.id, family_id=family.id, grade=6)
        db.add(child)
        db.flush()
        child_id = child.id
    return {}, {"id": child_id}


def prepared(household, fixed=None):
    with DB.begin() as db:
        child = db.get(Child, household[1]["id"])
        page = Material(
            child_id=child.id,
            title="Künstliche Bruchregel",
            subject="Mathematik",
            topic="Brüche multiplizieren",
            content=CONTENT,
            confirmed=True,
            status="confirmed",
        )
        db.add(page)
        db.flush()
        payload = {
            "grade": 6,
            "required_subject": "Mathematik",
            "required_topic": page.topic,
            "material": {"subject": page.subject, "topic": page.topic, "content": CONTENT},
            "study_block": {"mode": "understand", "question_count": 2, "tasks": []},
            "previous_prompts": [],
        }
        payload = visual_references.with_visual_context(db, child, payload, [page])
    tasks = plan(payload) if fixed is None else fixed
    planned = {**payload, "math_tasks": tasks}
    schema = providers.strict_schema(schemas.UnitOutput, preserve_limits=True)
    subject_content.bind_graphic_schema(schema, ["Mathematik"])
    bind_coherent_graphics(schema)
    providers.indexed_choice_schema(schema, bounded_matches=True)
    providers.bind_math_tasks(schema, tasks)
    visual_references.bind_schema(schema, planned)
    binding = product.bind_schema(schema, planned)
    assert binding is not None

    def step(candidate):
        return {
            "id": candidate["id"],
            "text": candidate["text"],
            "competence_id": None,
            "disclosure": candidate["disclosure"],
            "reference": copy.deepcopy(candidate["reference"]),
            "source_refs": copy.deepcopy(candidate["source_refs"]),
            "presentation": {"version": 1, "evidence_kind": "knowledge", "blocks": [candidate["id"]]},
        }

    intro = next(c for c in binding.candidates if c["disclosure"] == "given")
    questions = []
    for task in tasks:
        candidate = next(c for c in binding.candidates if c.get("proof", {}).get("task", {}).get("id") == task["id"])
        question = {key: copy.deepcopy(task[key]) for key in product.CORE}
        question.update(
            hints=["Multipliziere den Zähler mit der ganzen Zahl."],
            explanation="Der Nenner bleibt gleich.",
            explanation_steps=[step(candidate)],
            presentation=None,
            field_group=None,
        )
        questions.append(question)
    wire = {
        "subject": "Mathematik",
        "topic": page.topic,
        "explanation": "Multipliziere den Zähler. Der Nenner bleibt gleich.",
        "explanation_steps": [step(intro)],
        "questions": questions,
    }
    return page.id, payload, planned, schema, binding, wire


def task(qid, n, d, k, numerator=False):
    prompt = f"Berechne {n}/{d} · {k}. " + (
        "Wie lautet der Zähler, bevor du kürzt?" if numerator else f"Gib den Bruch vor dem Kürzen mit Nenner {d} an."
    )
    return {
        "id": qid,
        "type": "short",
        "prompt": prompt,
        "answer": str(n * k) if numerator else f"{n * k}/{d}",
        "options": [],
        "accepted": [],
        "source_excerpt": CONTENT.split("\n\n")[0],
    }


@pytest.mark.parametrize(
    "numbers,expected",
    [((1, 4, 2), [[2, 4]]), ((3, 8, 6), [[8, 8], [8, 8], [2, 8]]), ((2, 3, 6), [[3, 3], [3, 3], [3, 3], [3, 3]])],
)
def test_proper_and_improper_exact_models_are_bound_and_closed(household, numbers, expected):
    fixed = [task("q1", *numbers), task("q2", 2, 7, 2, numerator=True)]
    page_id, payload, planned, _, binding, wire = prepared(household, fixed)
    data = binding.hydrate(wire)
    candidate = next(c for c in binding.candidates if c.get("proof", {}).get("task", {}).get("id") == "q1")
    assert [b["numbers"] for b in product._blocks(candidate)] == expected
    with DB.begin() as db:
        visual_references.validate_output(db, data, planned)
        unit = LearningUnit(
            child_id=household[1]["id"],
            material_id=page_id,
            subject="Mathematik",
            topic=payload["required_topic"],
            explanation=data["explanation"],
            questions=data["questions"],
            provider="synthetic",
            model="fixture",
        )
        db.add(unit)
        db.flush()
        visual_references.remember(db, unit, data, planned)
        snapshot = db.get(UnitVisualSnapshot, unit.id)
        assert snapshot.status == "ready"
        assert all(not visual_references.public_steps(steps) for steps in snapshot.question_steps.values())
        assert all(
            len(visual_references.public_steps(steps, closed=True)) == 1 for steps in snapshot.question_steps.values()
        )


@pytest.mark.parametrize(
    "fault", ["answer", "task", "number", "source", "revision", "digest", "disclosure", "question", "reference", "text"]
)
def test_changed_proof_rejected_without_general_numeric_exemption(household, fault):
    _, _, planned, _, binding, wire = prepared(household)
    data = binding.hydrate(wire)
    context = copy.deepcopy(planned["visual_context"])
    question = data["questions"][0]
    step = question["explanation_steps"][0]
    if fault == "answer":
        question["answer"] = "99"
    elif fault == "task":
        question["prompt"] += " andere Aufgabe"
    elif fault == "number":
        step["presentation"]["blocks"][0]["numbers"] = [1, 1]
    elif fault == "source":
        context["sources"][0]["content"] = "Anderer Stoff."
    elif fault == "revision":
        context["sources"][0]["revision"] += 1
    elif fault == "digest":
        next(r for r in context["references"] if r["id"] == product.RECIPE)["digest"] = "0" * 64
    elif fault == "disclosure":
        step["disclosure"] = "hint1"
    elif fault == "question":
        question["id"] = "q9"
    elif fault == "reference":
        step["reference"]["id"] = "math.fraction.part_whole"
    elif fault == "text":
        step["text"] += " falsch"
    with DB() as db, pytest.raises(ValueError):
        visual_references.validate_steps(db, [step], "Mathematik", context, question=question)


def test_product_beyond_four_blocks_fails_instead_of_truncation(household):
    fixed = [task("q1", 9, 10, 6), task("q2", 2, 7, 2, numerator=True)]
    with pytest.raises(ValueError, match="keine KI-Anfrage"):
        prepared(household, fixed)


def test_visual_planner_refuses_exhaustion_without_reusing_unsupported_products():
    payload = {
        "required_subject": "Mathematik",
        "required_topic": "Brüche multiplizieren",
        "material": {"content": CONTENT},
        "study_block": {"mode": "understand", "question_count": 2},
        "visual_context": {"required": True},
        "_fraction_integer_history": [
            [n, d, k]
            for d in range(3, 11)
            for n in range(1, d)
            for k in range(2, 7)
            if n * k <= 4 * d
        ],
    }
    with pytest.raises(providers.ProviderError, match="fehlen neue"):
        plan(payload)


def test_openrouter_transport_contains_closed_prepared_contract(household, monkeypatch):
    _, payload, planned, _, binding, wire = prepared(household)
    calls = []
    real = httpx.Client

    def handler(request):
        calls.append(json.loads(request.content))
        return httpx.Response(
            200,
            json={
                "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(wire)}}],
                "usage": {"prompt_tokens": 100, "completion_tokens": 500, "cost": 0.001},
            },
        )

    monkeypatch.setattr(providers.httpx, "Client", lambda **kw: real(transport=httpx.MockTransport(handler)))
    config = _config("openrouter")
    config.max_output_tokens, config.reserve_micros = 8000, 250000
    config.input_per_million_micros, config.output_per_million_micros = 2000000, 10000000
    result = providers.request_provider(config, "unit", payload)
    assert len(calls) == 1 and result.cost_micros == 1000
    assert product.REVISION in calls[0]["messages"][0]["content"]
    sent = json.loads(calls[0]["messages"][1]["content"][0]["text"])
    sent_schema = json.dumps(calls[0]["response_format"]["json_schema"]["schema"])
    assert sent["prepared_graphics"]["revision"] == product.REVISION
    for candidate in binding.candidates:
        assert candidate["id"] in sent_schema
    assert [q["prompt"] for q in result.data["questions"]] == [q["prompt"] for q in planned["math_tasks"]]
    assert all(q["explanation_steps"][0]["disclosure"] == "solution" for q in result.data["questions"])


def test_missing_recipe_stops_before_provider_without_spending(household, monkeypatch):
    _, payload, _, _, _, _ = prepared(household)
    context = payload["visual_context"]
    payload["visual_context"] = {
        **context,
        "references": [r for r in context["references"] if r["id"] != product.RECIPE],
    }
    monkeypatch.setattr(providers.httpx, "Client", lambda **kw: pytest.fail("no provider call"))
    with pytest.raises(providers.ProviderError, match="keine KI-Anfrage") as error:
        providers.request_provider(_config("openrouter"), "unit", payload)
    assert error.value.billing_result.cost_source == "cancelled"
    assert error.value.billing_result.cost_micros == 0


def test_introduction_does_not_show_an_answer_numerator_or_equivalent_result(household):
    fixed = [task("q1", 1, 3, 2, numerator=True), task("q2", 1, 10, 3)]
    _, _, _, _, binding, _ = prepared(household, fixed)
    introductions = [c for c in binding.candidates if c["disclosure"] == "given"]
    assert introductions
    # The original 2/7 is excluded because the first question asks for 2.
    assert all(c["block"]["numbers"][0] != 2 for c in introductions)


def test_generic_graphics_still_reject_unsupported_numbers():
    block = {
        "kind": "fraction",
        "title": "Ergebnis",
        "source_excerpt": "1/4",
        "labels": [],
        "numbers": [3, 4],
        "connections": [],
        "marks": [],
        "unit": "",
        "variant": "",
        "disclosure": "solution",
    }
    with pytest.raises(ValueError, match="Grafikzahl fehlt"):
        subject_content.validate_question(
            {"version": 1, "evidence_kind": "knowledge", "blocks": [block]},
            {"prompt": "1/4 · 2", "type": "short", "answer": "2/4", "accepted": []},
            ["1/4"],
            subject_content.PROFILES["Mathematik"],
            structured=True,
            subject="Mathematik",
        )
