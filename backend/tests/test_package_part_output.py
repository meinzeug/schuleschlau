"""Complete small part responses through the real adapter and old validators."""

import copy
import json

import httpx
import pytest
from package_output_helpers import PackageOutputCapture
from schulpilot import package_part_output, providers
from test_package_output_transport import fixture
from test_package_transport import config


@pytest.fixture
def raw_graphic_binding(monkeypatch):
    """Exercise the raw-graphic schema separately from prepared-ID binding.

    Real source-bound prepared requests are covered by the provider tests in
    test_package_prepared_graphics and test_prepared_graphics_provider.
    """
    monkeypatch.setattr("schulpilot.package_prepared_graphics.bind_schema", lambda schema, payload: None)
    monkeypatch.setattr("schulpilot.package_prepared_scenes.bind_schema", lambda schema, payload: None)


def part():
    data, context, _ = fixture()
    data["units"] = data["units"][:1]
    data["units"][0]["questions"] = data["units"][0]["questions"][:2]
    unit = data["units"][0]
    for item in [unit, *unit["questions"]]:
        for step in item["explanation_steps"]:
            for block in step["presentation"]["blocks"]:
                block["scene"]["steps"] = block["scene"]["steps"][:2]
    context["visual_context"]["sources"] = context["visual_context"]["sources"][:1]
    context["visual_context"]["references"] = context["visual_context"]["references"][:1]
    context["visual_context"]["references"][0]["kind"] = "scene"
    payload = {**context, "materials": [{"subject": unit["subject"], "group_id": unit["group_id"],
        "topic": f"Künstliches Thema {index}", "content": context["visual_context"]["sources"][0]["content"]}
        for index in range(3)], "selected_groups": [{"id": unit["group_id"], "subject": unit["subject"],
        "estimated_minutes": 8}], "package_partition": 0, "package_plan_digest": "a" * 64}
    return data, payload


@pytest.mark.parametrize("model,upstream,effort", [
    ("openai/gpt-6-luna", "azure", "low"),
    ("openai/gpt-6.1-sol", "azure", "medium"),
    ("openai/gpt-6-luna", "other", "medium"),
])
@pytest.mark.parametrize("fault", [None, "reasoning_length", "three_questions", "two_steps", "long_prompt", "three_phases", "mixed_scene_numbers", "solution_visual_prompt"])
def test_actual_part_adapter_uses_two_questions_one_graphic_step_and_rejects_oversize(monkeypatch, raw_graphic_binding, fault, model, upstream, effort):
    data, payload = part()
    if fault == "three_questions":
        data["units"][0]["questions"].append({**copy.deepcopy(data["units"][0]["questions"][0]), "id": "extra"})
    elif fault == "two_steps":
        data["units"][0]["questions"][0]["explanation_steps"].append(
            {**copy.deepcopy(data["units"][0]["questions"][0]["explanation_steps"][0]), "id": "extra"})
    elif fault == "long_prompt":
        data["units"][0]["questions"][0]["prompt"] = "x" * 301
    elif fault == "solution_visual_prompt":
        data["units"][0]["questions"][0]["prompt"] = (
            "Welche Vergangenheitsform gehört in den Satz? Die Lösungsgrafik vergleicht play und played."
        )
    elif fault == "three_phases":
        scene = data["units"][0]["explanation_steps"][0]["presentation"]["blocks"][0]["scene"]
        scene["steps"].append(copy.deepcopy(scene["steps"][0]))
    elif fault == "mixed_scene_numbers":
        for item in [data["units"][0], *data["units"][0]["questions"]]:
            item["explanation_steps"][0]["presentation"]["blocks"][0]["numbers"] = [1]
    output, real_client, calls = PackageOutputCapture(monkeypatch), httpx.Client, []

    def handler(request):
        body = json.loads(request.content)
        calls.append(body)
        assert body["max_tokens"] == 8000 and body["reasoning"] == {"effort": effort, "exclude": True}
        assert body["model"] == model
        assert body["provider"]["only"] == [upstream] and body["provider"]["allow_fallbacks"] is False
        assert body["provider"]["zdr"] is True and body["provider"]["data_collection"] == "deny"
        assert body["response_format"]["json_schema"]["strict"] is True
        slots_owned_by_server = model == "openai/gpt-6-luna"
        assert output.binding.transient_question_slots is slots_owned_by_server
        assert ("Question slots do not accept IDs" in body["messages"][0]["content"]) is slots_owned_by_server
        if fault == "reasoning_length":
            return httpx.Response(200, json={"choices": [{"finish_reason": "length", "message": {"content": ""}}],
                "usage": {"prompt_tokens": 12644, "completion_tokens": 8000,
                    "completion_tokens_details": {"reasoning_tokens": 8000}, "cost": 0.005265}})
        wire = output.wire(data)
        if not fault and slots_owned_by_server:
            b = output.binding
            units = wire[b.aliases["units"]]
            unit = units["v0"] if isinstance(units, dict) else units[0]
            rows = unit[b.aliases["questions"]]
            assert list(rows) == ["v0", "v1"]
            assert all(b.aliases["id"] not in q for q in rows.values())
            assert [q["id"] for q in b.decode(wire)["units"][0]["questions"]] == ["q1", "q2"]
        return httpx.Response(200, json={"choices": [{"finish_reason": "stop", "message": {
            "content": json.dumps(wire, ensure_ascii=False)}}],
            "usage": {"prompt_tokens": 100, "completion_tokens": 2000, "cost": 0.0202}})

    monkeypatch.setattr(providers.httpx, "Client", lambda **kw: real_client(transport=httpx.MockTransport(handler)))
    monkeypatch.setattr(providers, "external_allowed", lambda *a, **kw: None)
    monkeypatch.setattr(providers, "decrypt", lambda _: "synthetic-no-network-key")
    monkeypatch.setattr("schulpilot.model_routing.selection", lambda _: {"route": {"upstreams": [upstream]}, "region": "standard"})
    value = config()
    value.model = model
    value.max_output_tokens, value.reserve_micros = 8000, 250000
    if fault:
        with pytest.raises(providers.ProviderError) as caught:
            providers.request_provider(value, "package", payload)
        if fault == "reasoning_length":
            assert caught.value.code == "invalid_output"
            billed = caught.value.billing_result
            assert billed.cost_micros == 5265 and billed.telemetry["reasoning_tokens"] == 8000
        elif fault == "mixed_scene_numbers":
            billed = caught.value.billing_result
            assert billed.cost_micros == 20200 and billed.cost_source == "reported"
            errors = billed.telemetry["validation"]["errors"]
            assert len(errors) == 3 and {item["reason"] for item in errors} == {"scene_parameters"}
            assert all(item["location"].endswith("presentation.blocks.0") for item in errors)
            assert "synthetic-no-network-key" not in json.dumps(billed.telemetry)
        elif fault == "solution_visual_prompt":
            assert caught.value.billing_result.telemetry['validation']['errors'][0]['reason'] == 'part_solution_in_prompt'
    else:
        result = providers.request_provider(value, "package", payload)
        assert len(result.data["units"]) == 1 and len(result.data["units"][0]["questions"]) == 2
        assert [q["id"] for q in result.data["units"][0]["questions"]] == ["q1", "q2"]
        assert result.cost_micros == 20200
        assert package_part_output.enabled(payload)  # index zero is a real part.
    assert len(calls) == 1


@pytest.mark.parametrize('field', ['prompt', 'explanation', 'hint'])
def test_repeated_generated_words_rejected_without_modifying_tasks(field):
    data, _ = part()
    q = data['units'][0]['questions'][0]
    if field == 'hint':
        q['hints'][0] = 'So bleibt das bleiben bleiben bleiben bleiben bleiben bleiben.'
    else:
        q[field] = 'So soll es bleiben bleiben bleiben bleiben bleiben bleiben.'
    before = copy.deepcopy(data)
    with pytest.raises(ValueError, match='stark wiederholte Formulierung'):
        package_part_output.validate(data)
    assert data == before


def test_short_repetitions_in_a_language_exercise_are_not_suppressed():
    data, _ = part()
    data['units'][0]['questions'][0]['prompt'] = 'Vergleiche: sehr sehr groß und sehr groß.'
    package_part_output.validate(data)


@pytest.mark.parametrize('text', [
    'Die Lösungsgrafik vergleicht „play“ und „played“. Welche Verbform gehört in den Satz?',
    'Welche Vergangenheitsform von eat passt? Die Lösungsgrafik vergleicht „eat“ und „ate“.',
    'Finde das Ergebnis. Die Antwortdarstellung zeigt 3/4.',
])
def test_solution_visual_cannot_be_described_in_question_prompt(text):
    data, _ = part()
    data['units'][0]['questions'][0]['prompt'] = text
    before = copy.deepcopy(data)
    with pytest.raises(ValueError, match='Lösungsgrafik'):
        package_part_output.validate(data)
    assert data == before


def test_visible_problem_data_can_still_be_named_in_prompt():
    data, _ = part()
    data['units'][0]['questions'][0]['prompt'] = 'Beim Bruch 2/3: Welche Zahl ist der Nenner?'
    package_part_output.validate(data)


@pytest.mark.parametrize('field', ['prompt', 'explanation', 'hint'])
def test_model_self_instructions_are_rejected_without_changing_the_generated_content(field):
    data, _ = part()
    question = data['units'][0]['questions'][0]
    leaked = "Welche Form passt? [The prompt's form selection should be grounded; options] Actually options. Keep:Today I play."
    if field == 'hint':
        question['hints'][0] = leaked
    else:
        question[field] = leaked
    before = copy.deepcopy(data)
    with pytest.raises(ValueError, match='interne Anweisungen'):
        package_part_output.validate(data)
    assert data == before


def test_normal_english_examples_and_parenthetical_pupils_text_are_not_model_instructions():
    data, _ = part()
    data['units'][0]['questions'][0]['prompt'] = 'Vergleiche „I play“ und „I played“. Welche Form steht für gestern?'
    package_part_output.validate(data)


@pytest.mark.parametrize('prefix', ['؟؟', '؟؟و', ' '])
def test_observed_model_correction_note_is_not_shown_to_the_child(prefix):
    data, _ = part()
    data['units'][0]['questions'][0]['prompt'] = (
        'Wie viel ist 4,5 + 2,3 insgesamt, wenn du die Stellen addierst' + prefix +
        'oops bad character Need fix.4,5 + 2,3?'
    )
    with pytest.raises(ValueError, match='interne Anweisungen'):
        package_part_output.validate(data)


def test_ordinary_english_oops_is_still_allowed():
    data, _ = part()
    data['units'][0]['questions'][0]['prompt'] = 'Lies: „Oops! I made a mistake.“ Was bedeutet das?'
    package_part_output.validate(data)


def test_model_source_and_prompt_planning_does_not_reach_pupil():
    data, _ = part()
    data['units'][0]['questions'][0]['prompt'] = (
        'Welche Verbform steht für gestern? [Full source sentence yes]. '
        'Which answer is cleaned. But problem prompt requires the original sentence.'
    )
    with pytest.raises(ValueError, match='interne Anweisungen'):
        package_part_output.validate(data)


def test_invisible_direction_controls_in_generated_question_are_rejected():
    data, _ = part()
    data['units'][0]['questions'][0]['prompt'] = 'Welche Form passt؟\u200f؟ Today I play.'
    with pytest.raises(ValueError, match='interne Anweisungen'):
        package_part_output.validate(data)


@pytest.mark.parametrize("prompt", [
    "Ein Ganzes hat vier Viertel. Welche Bruchschreibweise bezeichnet drei dieser vier Teile? "
    "Nenne den Bruch als n/d mit ASCII-Ziffern und ohne Leerzeichen am Bruchstrich; "
    "mögliche Schreibweisen stehen zur Auswahl. Der Bruch 3/4 ist der Bezug der Frage.",
    "Welche Bruchschreibweise bezeichnet drei von vier Teilen? Schreibe den Bruch in ASCII-Schreibweise.",
    "Wie viele Teile sind markiert? Der Bruch 3/4 ist der Bezug der Frage.",
])
def test_internal_math_graphic_anchor_language_does_not_reach_a_child(prompt):
    data, _ = part()
    unit = data["units"][0]
    unit["subject"] = "Mathematik"
    unit["questions"][0]["prompt"] = prompt
    before = copy.deepcopy(data)
    with pytest.raises(ValueError, match="interne Anweisungen"):
        package_part_output.validate(data)
    assert data == before


def test_normal_fraction_given_in_prompt_is_not_private_graphic_binding_language():
    data, _ = part()
    unit = data["units"][0]
    unit["subject"] = "Mathematik"
    unit["questions"][0]["prompt"] = "Beim Bruch 3/4: Welche Zahl ist der Nenner?"
    package_part_output.validate(data)


def test_ascii_remains_a_legitimate_term_in_an_informatics_question():
    data, _ = part()
    unit = data["units"][0]
    unit["subject"] = "Informatik"
    unit["questions"][0]["prompt"] = "Welche der Zeichenfolgen besteht aus ASCII-Ziffern?"
    package_part_output.validate(data)


@pytest.mark.parametrize(("prompts", "reject"), [
    (("Beim Bruch 3/4: Welche Zahl ist der Zähler?", "Welche Zahl steht im Zähler bei 3 / 4?"), True),
    (("Bei 3/4: Wie viele Teile sind markiert?", "Welche Zahl steht im Zähler beim Bruch 3/4?"), True),
    (("Bei 3/4: Welche Zahl ist der Nenner?", "Aus wie vielen gleich großen Teilen besteht das Ganze bei 3/4?"), True),
    (("Bei 3/4: Welche Zahl ist der Zähler?", "Bei 3/4: Welche Zahl ist der Nenner?"), False),
    (("Bei 3/4: Welche Zahl ist der Nenner?", "Bei 3/8: Welche Zahl ist der Nenner?"), False),
    (("Bei 2/4: Welche Zahl ist der Nenner?", "Bei 1/2: Welche Zahl ist der Nenner?"), False),
    (("Bei 3/4: Wie viele Teile sind markiert?", "Bei 3/4: Wie viele Teile sind nicht markiert?"), False),
    (("Bei 3/4: Welche Zahl ist der Nenner?", "Erkläre die Rolle des Nenners bei 3/4."), False),
])
def test_new_fraction_output_rejects_repeated_simple_component_only(prompts, reject):
    data, _ = part()
    unit = data["units"][0]
    unit["subject"] = "Mathematik"
    for question, prompt in zip(unit["questions"], prompts, strict=True):
        question["prompt"] = prompt
    before = copy.deepcopy(data)
    if reject:
        with pytest.raises(ValueError, match="zweimal dasselbe"):
            package_part_output.validate(data, new_provider_output=True)
    else:
        package_part_output.validate(data, new_provider_output=True)
    # Loading a previously stored part never imposes the new rule.
    package_part_output.validate(data)
    assert data == before
