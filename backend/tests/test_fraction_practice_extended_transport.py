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


@pytest.mark.parametrize("change", ["none", "duplicate", "stale", "graphic"])
def test_actual_native_request_for_five_has_exact_contract_or_never_sends(household, monkeypatch, change):
    from test_fraction_practice_prompt_binding import mock_http
    from test_presentation_capability_paths import _config
    from test_unit_fraction_practice import setup_practice

    _, payload, _, _ = setup_practice(household, two_focus=True, content=RULE)
    schema = providers.strict_schema(schemas.ExtendedFractionPracticeUnitOutput, preserve_limits=True)
    providers.indexed_choice_schema(schema, bounded_matches=True)
    binding = composition.bind_extended_schema(schema, payload, count=5)
    assert binding
    output = wire(binding)
    output["topic"] = payload["required_topic"]
    if change == "duplicate":
        output["questions"][-1] = copy.deepcopy(output["questions"][0])
    elif change == "stale":
        payload["visual_context"]["sources"][0]["revision"] += 1
    elif change == "graphic":
        output["questions"][0]["explanation_steps"] = copy.deepcopy(output["questions"][1]["explanation_steps"])
    calls = []
    mock_http(monkeypatch, output, calls)
    config = _config("openrouter")
    if change == "none":
        result = providers.request_provider(config, "unit", payload, extended_fraction_count=5)
        assert len(result.data["questions"]) == 5
        assert [q["id"] for q in result.data["questions"]] == ["q1", "q2", "q3", "q4", "q5"]
        assert [q["learning_goal_id"] for q in result.data["questions"]] == ["g1", "g2", "g1", "g2", "g1"]
        assert result.cost_micros == 1000
        assert len(calls) == 1
        outbound = calls[0]["response_format"]["json_schema"]["schema"]
        subset_record(outbound)
        assert outbound["properties"]["questions"]["minItems"] == outbound["properties"]["questions"]["maxItems"] == 5
        assert composition.REVISION in calls[0]["messages"][0]["content"]
    else:
        with pytest.raises(providers.ProviderError) as error:
            providers.request_provider(config, "unit", payload, extended_fraction_count=5)
        assert len(calls) == int(change != "stale")
        assert error.value.billing_result.cost_micros == (0 if change == "stale" else 1000)
