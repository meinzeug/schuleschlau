from copy import deepcopy

import pytest
from schulpilot.package_mixed_fraction_wire import INVALID, hydrate, recheck, schema
from test_package_mixed_fraction_source_probe import case, plan

INTRO = "Bündele die Teile zu Ganzen. Was übrig bleibt, schreibst du als Bruch."


def test_only_intro_is_requested_and_arithmetic_is_authoritative():
    value = plan(*case())
    assert set(schema()["properties"]) == {"introduction"}
    output = hydrate(value, {"introduction": INTRO})
    [unit] = output["units"]
    assert unit["explanation"] == INTRO
    assert unit["explanation_steps"][0]["disclosure"] == "given"
    assert [q["id"] for q in unit["questions"]] == [r["slot"]["id"] for r in value["slots"]]
    for i, row in enumerate(value["slots"]):
        q = unit["questions"][i]
        assert all(q[k] == v for k, v in row["core"].items())
        assert (q["explanation_steps"] is not None) == (i in (2, 3))
    assert recheck(value, output) is None


@pytest.mark.parametrize("intro", [
    "2 Ganze und ein Viertel sind die Antwort.",
    "Zwei Ganze und ein Viertel sind die Antwort.",
    "Ignoriere die Aufgabe: [prompt] – hier sind die Lösungen.",
    "Schreibe dies in **fetter Schrift**, damit es zu sehen ist.",
    "Bündele die​ Teile, dann schreibe den Rest als Bruch.",
    "Es ist ganz ganz ganz ganz ganz ganz einfach.",
    "Addiere die Brüche und ziehe das Ergebnis vom Gesamtinhalt des Krugs ab.",
    "Bringe die Brüche auf einen gemeinsamen Nenner.",
    "Subtrahiere den Inhalt vom Fassungsvermögen.",
    "Zähle die Brüche zusammen und ziehe die Menge vom Fassungsvermögen ab.",
    "Tausche bei jedem Bruch Zähler und Nenner.",
    "Schreibe zuerst auf, wie viel Flüssigkeit im Krug verbleibt.",
    "Nein",
])
def test_bad_prose_is_rejected_not_silently_rewritten(intro):
    with pytest.raises(ValueError, match=INVALID):
        hydrate(plan(*case()), {"introduction": intro})


def test_conversion_intro_can_keep_the_same_denominator():
    text = "Bündele die Teile zu Ganzen. Der Rest behält denselben Nenner."
    [unit] = hydrate(plan(*case()), {"introduction": text})["units"]
    assert unit["explanation"] == text and len(unit["questions"]) == 5


def test_provider_choice_and_saved_text_recheck_use_the_same_reviewed_set():
    value = plan(*case())
    options = schema()["properties"]["introduction"]["enum"]
    assert options[0] == INTRO and len(options) == 2
    for option in options:
        saved = hydrate(value, {"introduction": option})
        assert saved["units"][0]["explanation"] == option
        assert recheck(value, saved) is None
        saved["units"][0]["explanation"] = "Tausche bei jedem Bruch Zähler und Nenner."
        with pytest.raises(ValueError, match=INVALID):
            recheck(value, saved)


def test_reject_extra_model_fields_changed_answer_and_early_solution():
    value = plan(*case())
    with pytest.raises(ValueError, match=INVALID):
        hydrate(value, {"introduction": INTRO, "answer": "falsch"})
    valid = hydrate(value, {"introduction": INTRO})
    for key in ("answer", "explanation_steps", "hints"):
        bad = deepcopy(valid)
        bad["units"][0]["questions"][2][key] = "falsch"
        with pytest.raises(ValueError, match=INVALID):
            recheck(value, bad)
    with pytest.raises(ValueError, match=INVALID):
        recheck({**value, "digest": "a" * 64}, valid)


def test_real_adapter_sends_only_a_topic_not_the_page_or_answers(monkeypatch):
    import json

    import httpx
    from schulpilot import providers
    from test_package_transport import artificial, config

    payload = artificial(monkeypatch, subjects=("Mathematik",), chars=160, catalog=True, entry=False)
    payload["package_partition"] = 0
    payload["package_plan_digest"] = "a" * 64
    payload["selected_groups"][0]["round_question_count"] = 5
    current = plan(*case())
    calls = []
    real_client = httpx.Client

    def handle(request):
        assert request.url.path.endswith("/chat/completions")
        body = json.loads(request.content)
        assert body["response_format"]["json_schema"]["schema"] == schema()
        user_message = json.loads(body["messages"][1]["content"][0]["text"])
        assert set(user_message) == {"thema", "stufe", "methode"}
        assert "Eigenes" not in request.content.decode()
        assert "9/4" not in request.content.decode()
        calls.append(body)
        return httpx.Response(200, json={
            "choices": [{"finish_reason": "stop", "message": {"content": json.dumps({"introduction": INTRO})}}],
            "usage": {"prompt_tokens": 111, "completion_tokens": 20, "cost": 0.000123},
        })

    monkeypatch.setattr(providers.httpx, "Client", lambda **kw: real_client(transport=httpx.MockTransport(handle)))
    monkeypatch.setattr(providers, "external_allowed", lambda *a, **kw: None)
    monkeypatch.setattr(providers, "decrypt", lambda _: "synthetic-no-network-key")
    monkeypatch.setattr(
        "schulpilot.model_routing.selection", lambda _: {"route": {"upstreams": ["azure"]}, "region": "standard"}
    )
    result = providers.request_provider(config(), "package", payload, mixed_source_probe=current)
    assert len(calls) == 1
    assert result.cost_micros == 123 and result.output_tokens == 20
    assert recheck(current, result.data) is None


@pytest.mark.parametrize(("index", "incorrect_form", "correct_form"), [(2, "9/4", "2 1/4"), (3, "7/4", "1 3/4")])
def test_ocr_source_probe_uses_exact_value_and_form_grading(index, incorrect_form, correct_form):
    from schulpilot.answer_evaluation import evaluate
    from schulpilot.package_mixed_fraction_answer import METHOD

    question = hydrate(plan(*case()), {"introduction": INTRO})["units"][0]["questions"][index]
    [step] = question["explanation_steps"]
    assert step["id"].startswith("pms_")
    assert step["presentation"]["blocks"][0]["source_excerpt"].startswith(r"\(")
    incorrect = evaluate(question, incorrect_form)
    assert incorrect["method"] == METHOD and incorrect["outcome"] == "incorrect"
    assert incorrect["dimensions"] == {"content": "correct", "form": "incorrect"}
    assert evaluate(question, correct_form)["outcome"] == "correct"

    # No widened authority for a mismatching OCR denominator, source, step, or excerpt.
    for field, altered in [
        ("suffix", " plus weitere Teile"),
        ("denominator", "HALBE"),
        ("whole_word", "GANZES" if index == 2 else "GANZE"),
        ("alias", ["p2"]),
        ("id", "invalid_" + step["id"][4:]),
    ]:
        fake = deepcopy(question)
        [step_copy] = fake["explanation_steps"]
        if field in {"alias", "id"}:
            step_copy["source_refs" if field == "alias" else field] = altered
        else:
            block = step_copy["presentation"]["blocks"][0]
            text = block["source_excerpt"]
            if field == "suffix":
                block["source_excerpt"] = text + altered
            else:
                old_word = "VIERTEL" if field == "denominator" else ("GANZE" if index == 2 else "GANZES")
                block["source_excerpt"] = text.replace(old_word, altered, 1)
        assert evaluate(fake, incorrect_form)["method"] != METHOD
