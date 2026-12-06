"""Private long-round schema/hydration contract using artificial confirmed text."""

import copy

import pytest
from pydantic import ValidationError
from schulpilot import providers, schemas
from schulpilot import unit_fraction_compositions as composition
from test_fraction_practice_extended_plan import LITERAL, METHOD, PREVIOUS, RULE
from test_graphic_native_transport import subset_record


def prepared(*, content=RULE, count=5):
    payload = {
        "review": True, "practice_kind": "repair", "required_subject": "Mathematik", "required_topic": METHOD,
        "focus_goal_ids": ["g2", "g1"],
        "learning_goals": [
            {"id": "g2", "label": METHOD, "source_excerpt": METHOD},
            {"id": "g1", "label": "Unechte Brüche in gemischte Zahlen umwandeln", "source_excerpt": METHOD},
        ],
        "visual_context": {
            "required": True,
            "references": [{"id": composition.RECIPE, "version": 2, "digest": "synthetic-reference-2",
                            "subject": "Mathematik"}],
            "sources": [{"subject": "Mathematik", "topic": METHOD, "content": content,
                         "ref": "p1", "material_id": "a" * 32, "revision": 1}],
        },
    }
    payload = composition.with_practice_history(payload, PREVIOUS)
    schema = providers.strict_schema(schemas.ExtendedFractionPracticeUnitOutput, preserve_limits=True)
    providers.indexed_choice_schema(schema, bounded_matches=True)
    unbound = copy.deepcopy(schema)
    binding = composition.bind_extended_schema(schema, payload, count=count)
    return payload, schema, binding, unbound


def step(row):
    return {"id": row["id"], "text": row["text"], "competence_id": None, "disclosure": row["disclosure"],
            "reference": copy.deepcopy(row["reference"]), "source_refs": copy.deepcopy(row["source_refs"]),
            "presentation": {"version": 1, "evidence_kind": "knowledge", "blocks": [row["id"]]}}


def wire(binding):
    return {
        "subject": "Mathematik", "topic": METHOD, "explanation": "Bündele vollständige Ganze.",
        "explanation_steps": [step(next(row for row in binding.candidates if row["disclosure"] == "given"))],
        "questions": [{**copy.deepcopy(row["question_core"]), "hints": ["Bündele ganze Teile."],
                       "explanation": "Bestimme Ganze und Rest.", "explanation_steps": [step(row)]}
                      for row in binding.candidates if row.get("planned_practice")],
    }


@pytest.mark.parametrize("count", [3, 4, 5])
def test_specialized_wire_contract_is_exact_ordered_and_keeps_canonical_graphics(count):
    _, schema, binding, _ = prepared(count=count)
    assert binding
    providers.prune_schema(schema)
    subset_record(schema)
    assert schema["properties"]["questions"]["minItems"] == schema["properties"]["questions"]["maxItems"] == count
    output = wire(binding)
    hydrated = binding.hydrate(output)
    stored = schemas.ExtendedFractionPracticeUnitOutput.model_validate(hydrated)
    with pytest.raises(ValidationError):
        schemas.PracticeUnitOutput.model_validate(hydrated)

    assert [q.id for q in stored.questions] == [f"q{i + 1}" for i in range(count)]
    assert [q.learning_goal_id for q in stored.questions] == ["g2", "g1", "g2", "g1", "g2"][:count]
    assert len(stored.explanation_steps[0].presentation.blocks) == 1
    assert output["questions"][0]["explanation_steps"][0]["presentation"]["blocks"] == [
        output["questions"][0]["explanation_steps"][0]["id"]
    ]
    for row, question in zip([c for c in binding.candidates if c.get("planned_practice")], hydrated["questions"], strict=True):
        assert question["explanation_steps"][0]["presentation"]["blocks"] == composition._blocks(row)


def test_literal_round_never_mutates_or_expands_the_optional_schema():
    _, schema, binding, unbound = prepared(content=LITERAL)
    assert binding is None and schema == unbound


def test_generic_coaching_and_controller_keep_their_two_question_schema():
    old = schemas.PracticeUnitOutput.model_json_schema()
    nested = schemas.CoachingOutput.model_json_schema()["$defs"]["PracticeUnitOutput"]
    assert old["properties"]["questions"]["minItems"] == old["properties"]["questions"]["maxItems"] == 2
    assert nested["properties"]["questions"]["minItems"] == nested["properties"]["questions"]["maxItems"] == 2


@pytest.mark.parametrize("change", ["duplicate", "order", "count", "goal", "answer", "graphic", "source", "spoiler"])
def test_hydration_rejects_mismatched_tasks_or_graphic_bindings(change):
    _, _, binding, _ = prepared()
    output = wire(binding)
    questions = output["questions"]
    if change == "duplicate":
        questions[-1] = copy.deepcopy(questions[0])
    elif change == "order":
        questions.reverse()
    elif change == "count":
        questions.pop()
    elif change == "goal":
        questions[-1]["learning_goal_id"] = "g1"
    elif change == "answer":
        questions[0]["answer"] = "7 1/2"
    elif change == "graphic":
        questions[0]["explanation_steps"] = copy.deepcopy(questions[1]["explanation_steps"])
    elif change == "source":
        questions[0]["explanation_steps"][0]["source_refs"] = ["p2"]
    else:
        output["explanation_steps"] = copy.deepcopy(questions[0]["explanation_steps"])
    with pytest.raises(ValueError):
        binding.hydrate(output)


def compact_wire(binding):
    complete = wire(binding)
    return {"explanation": complete["explanation"], "questions": {
        q["id"]: {key: q[key] for key in ("hints", "explanation")} for q in complete["questions"]
    }}


@pytest.mark.parametrize("change", ["none", "extra", "stale", "graphic"])
def test_actual_native_request_for_five_has_exact_contract_or_never_sends(household, monkeypatch, change):
    from test_fraction_practice_prompt_binding import mock_http
    from test_presentation_capability_paths import _config
    from test_unit_fraction_practice import setup_practice

    _, payload, _, _ = setup_practice(household, two_focus=True, content=RULE)
    payload["unneeded_private_input"] = "Darf nicht übertragen werden."
    schema = providers.strict_schema(schemas.ExtendedFractionPracticeUnitOutput, preserve_limits=True)
    providers.indexed_choice_schema(schema, bounded_matches=True)
    binding = composition.bind_extended_schema(schema, payload, count=5)
    assert binding
    output = compact_wire(binding)
    if change == "extra":
        output["questions"]["q6"] = output["questions"].pop("q5")
    elif change == "stale":
        payload["visual_context"]["sources"][0]["revision"] += 1
    elif change == "graphic":
        output["questions"]["q1"]["graphic"] = "another graphic"
    calls = []
    mock_http(monkeypatch, output, calls)
    config = _config("openrouter")
    if change == "none":
        # Conservative recorded text-rate fixture; still no outside request.
        config.reserve_micros = 100_000
        config.max_output_tokens = 3_000
        config.input_per_million_micros = 4_000_000
        config.output_per_million_micros = 15_000_000
        result = providers.request_provider(config, "unit", payload, extended_fraction_count=5)
        projection = result.request_receipt["cost_preflight"]
        assert projection["projected_micros"] < 100_000
        assert projection["guaranteed_invoice_ceiling"] is False
        assert len(result.data["questions"]) == 5
        assert [q["id"] for q in result.data["questions"]] == ["q1", "q2", "q3", "q4", "q5"]
        assert [q["learning_goal_id"] for q in result.data["questions"]] == ["g1", "g2", "g1", "g2", "g1"]
        assert result.cost_micros == 1000
        assert len(calls) == 1
        outbound = calls[0]["response_format"]["json_schema"]["schema"]
        subset_record(outbound)
        assert set(outbound["properties"]["questions"]["properties"]) == {"q1", "q2", "q3", "q4", "q5"}
        assert "unneeded_private_input" not in calls[0]["messages"][-1]["content"]
        assert "presentation" not in str(outbound)
        assert len(str(outbound)) < len(str(schema)) // 3
    else:
        with pytest.raises(providers.ProviderError) as error:
            providers.request_provider(config, "unit", payload, extended_fraction_count=5)
        assert len(calls) == int(change != "stale")
        assert error.value.billing_result.cost_micros == (0 if change == "stale" else 1000)


def test_persistence_reconstructs_same_plan_and_keeps_confirmed_fields():
    payload, _, binding, _ = prepared()
    data = binding.hydrate(wire(binding))
    original = copy.deepcopy(data)
    verified = composition.verify_extended_result(payload, data, count=5,
        fingerprint=composition.extended_fingerprint(binding), current_prompts=PREVIOUS)
    assert len(verified.questions) == 5
    assert data == original


@pytest.mark.parametrize("change", ["new_history", "unknown_history", "source_revision", "focus_order",
                                    "fingerprint", "stored_answer", "stored_graphic", "graphic_text", "topic", "extra_step"])
def test_persistence_rejects_late_source_history_or_output_drift(change):
    payload, _, binding, _ = prepared()
    data = binding.hydrate(wire(binding))
    fingerprint = composition.extended_fingerprint(binding)
    history = PREVIOUS
    if change == "new_history":
        history = [*history, "Schreibe 10/4 als gemischte Zahl."]
    elif change == "unknown_history":
        history = [*history, "Schreibe fünf Halbe als gemischte Zahl."]
    elif change == "source_revision":
        payload["visual_context"]["sources"][0]["revision"] += 1
    elif change == "focus_order":
        payload["focus_goal_ids"].reverse()
    elif change == "fingerprint":
        fingerprint = "0" * 64
    elif change == "stored_answer":
        data["questions"][0]["answer"] = "3 1/2"
    elif change == "stored_graphic":
        data["questions"][0]["explanation_steps"][0]["presentation"]["blocks"][0]["numbers"] = [1, 2]
    elif change == "graphic_text":
        data["explanation_steps"][0]["text"] = "Der gesuchte Wert ist zweieinhalb."
    elif change == "topic":
        data["topic"] = "Anderes Thema"
    else:
        data["questions"][0]["explanation_steps"].append(copy.deepcopy(data["questions"][0]["explanation_steps"][0]))
    with pytest.raises(ValueError, match="wurde inzwischen|bestätigten Aufgabenplan"):
        composition.verify_extended_result(payload, data, count=5, fingerprint=fingerprint, current_prompts=history)


def test_privately_verified_round_saves_five_without_rewriting_old_answers_or_sources(household):
    from schulpilot import coaching, visual_references
    from schulpilot.db import DB, Attempt, Child, LearningUnit, Material, UnitCoaching, UnitSource
    from sqlalchemy import select, update
    from test_unit_fraction_practice import setup_practice

    unit_id, _, _, _ = setup_practice(household, two_focus=True, content=RULE)
    with DB.begin() as db:
        unit = db.get(LearningUnit, unit_id)
        db.execute(update(Child).where(Child.id == unit.child_id).values(grade=Child.grade))
        item = db.get(UnitCoaching, unit_id)
        _, payload, sources = coaching.context(db, unit)
        child = db.get(Child, unit.child_id)
        payload.update(review=True, practice_kind=item.decision, focus_goal_ids=coaching.focus_ids(db, unit, item.decision))
        payload = visual_references.with_visual_context(db, child, payload,
            [db.get(Material, source["id"]) for source in sources])
        prompts = coaching._practice_history_prompts(db, unit)
        binding = composition.extended_binding(payload, count=5, current_prompts=prompts)
        assert binding
        fresh = wire(binding)
        fresh["topic"] = unit.topic
        hydrated = binding.hydrate(fresh)
        verified = composition.verify_extended_result(payload, hydrated, count=5,
            fingerprint=composition.extended_fingerprint(binding), current_prompts=prompts)
        report = coaching.synthetic_report(db, unit, item.decision)
        report["next_unit"] = None
        before = copy.deepcopy(unit.questions)
        before_attempts = [(r.id, r.answer) for r in db.scalars(select(Attempt).where(Attempt.unit_id == unit_id))]
        with pytest.raises(providers.ProviderError, match="nicht für diesen"):
            coaching.save_report(db, unit, item, report, sources, practice_identity=("openrouter", "fixture"),
                                 extended_practice=verified)
        with pytest.raises(ValidationError):
            coaching.save_report(db, unit, item, {**report, "next_unit": hydrated}, sources,
                                 practice_identity=("openrouter", "fixture"), record_review=False)
        coaching.save_report(db, unit, item, report, sources, practice_identity=("openrouter", "fixture"),
                             record_review=False, extended_practice=verified)
        next_id = item.next_unit_id
        assert next_id
    with DB() as db:
        saved = db.get(LearningUnit, next_id)
        assert [q["id"] for q in saved.questions] == ["q1", "q2", "q3", "q4", "q5"]
        assert saved.followup_of == unit_id and saved.status == "not_started"
        assert not db.scalars(select(Attempt).where(Attempt.unit_id == next_id)).all()
        assert db.get(LearningUnit, unit_id).questions == before
        assert [(r.id, r.answer) for r in db.scalars(select(Attempt).where(Attempt.unit_id == unit_id))] == before_attempts
        assert [(s.material_id, s.revision) for s in db.scalars(select(UnitSource).where(UnitSource.unit_id == next_id))] == [
            (sources[0]["id"], sources[0]["revision"])
        ]


def test_compact_text_response_rejects_duplicate_json_keys():
    from schulpilot.fraction_practice_transport import Transport

    with pytest.raises(ValueError, match="nicht vollständig"):
        Transport.load('{"questions":{"q1":{},"q1":{}}}')


@pytest.mark.parametrize("target", ["intro", "hint"])
def test_compact_text_cannot_show_a_numeric_solution_before_answer(target):
    from schulpilot.fraction_practice_transport import Transport

    payload, _, binding, _ = prepared()
    output = compact_wire(binding)
    if target == "intro":
        output["explanation"] = "Die Lösung lautet 2 1/2."
    else:
        output["questions"]["q1"]["hints"][0] = "Die Lösung lautet 2½."
    with pytest.raises(ValueError, match="nicht vollständig"):
        Transport(binding, payload).decode(output)
