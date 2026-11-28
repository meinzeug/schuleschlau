import copy
import re

import pytest
from schulpilot.study_fraction_integer import plan

pytest_plugins = ["test_math_provider"]

RULE = ("Multipliziere beim Rechnen nur den Zähler mit der\n"
        "ganzen Zahl. Der Nenner bleibt zunächst unverändert.")


def payload():
    return {"required_subject": "Mathematik", "required_topic": "Brüche mit ganzen Zahlen multiplizieren und kürzen",
            "study_block": {"mode": "understand", "question_count": 2},
            "material": {"content": RULE + "\n\nBeispiel 3/8 mal 12 = 36/8. Der Wert ändert sich nicht."},
            "previous_prompts": ["Berechne 2/3 · 4."]}


def test_taught_product_uses_two_different_actions_with_new_correct_numbers():
    result = plan(payload())
    assert len(result) == 2
    assert "Bruch vor dem Kürzen" in result[0]["prompt"]
    assert "Zähler, bevor du kürzt" in result[1]["prompt"]
    for question in result:
        n, d, k = map(int, re.search(r"(\d+)/(\d+) · (\d+)", question["prompt"]).groups())
        assert (n, d, k) not in {(3, 8, 12), (2, 3, 4)}
        assert question["answer"] == (f"{n*k}/{d}" if "Bruch vor" in question["prompt"] else str(n*k))
        assert question["source_excerpt"] == RULE
    assert plan(payload()) == result


@pytest.mark.parametrize("mutation", [
    lambda p: p.update(required_subject="Biologie"),
    lambda p: p.update(required_topic="Brüche vergleichen"),
    lambda p: p["study_block"].update(mode="apply"),
    lambda p: p["material"].update(confirmed=False),
    lambda p: p["material"].update(content="Brüche multiplizieren. 3/8 mal 12 = 36/8."),
    lambda p: p["material"].update(content=RULE.replace("bleibt zunächst unverändert", "wird ebenfalls multipliziert")),
    lambda p: p["material"].update(content="Das ist falsch: " + RULE),
    lambda p: p["material"].update(content="Nur mit 2: " + RULE),
])
def test_no_generalized_plan_without_positive_matching_rule(mutation):
    candidate = copy.deepcopy(payload())
    mutation(candidate)
    assert plan(candidate) == []


def test_math_schema_locks_each_question_and_its_answer():
    from schulpilot import providers, schemas
    planned = plan(payload())
    schema = schemas.UnitOutput.model_json_schema()
    providers.bind_math_tasks(schema, planned)
    branches = schema["$defs"]["Question"]["anyOf"]
    for branch, task in zip(branches, planned, strict=True):
        for key in ("id", "type", "prompt", "answer"):
            assert branch["properties"][key]["enum"] == [task[key]]


def test_planned_questions_check_the_actual_product_and_requested_form():
    from schulpilot.answer_evaluation import evaluate

    first, second = plan(payload())
    assert evaluate(first, first["answer"])["outcome"] == "correct"
    assert evaluate(first, "999/1")["outcome"] == "incorrect"
    assert evaluate(second, second["answer"])["outcome"] == "correct"
    assert evaluate(second, "999")["outcome"] == "incorrect"
    forged = {**first, "answer": "999/1"}
    assert evaluate(forged, "999/1")["outcome"] == "uncertain"


def test_equivalent_but_wrong_denominator_is_not_marked_correct():
    from schulpilot.answer_evaluation import evaluate

    question = {"type": "short", "prompt": "Berechne 3/8 · 4. Gib den Bruch vor dem Kürzen mit Nenner 8 an.",
                "answer": "12/8", "accepted": []}
    assert evaluate(question, "12/8")["outcome"] == "correct"
    assert evaluate(question, "3/2")["outcome"] == "incorrect"


def test_provider_schema_binds_both_new_actions_before_dispatch(arithmetic_transport):
    from schulpilot.providers import request_provider
    from test_math_provider import submitted_request

    config, _, calls, _, _ = arithmetic_transport
    data = payload()
    data["study_block"]["tasks"] = []
    output = request_provider(config, "unit", data)
    assert len(calls) == 1
    sent, schema, _ = submitted_request(config, calls[0])
    planned = sent["math_tasks"]
    assert len(planned) == 2
    assert "Bruch vor dem Kürzen" in planned[0]["prompt"]
    assert "Zähler, bevor du kürzt" in planned[1]["prompt"]
    for branch, task in zip(schema["$defs"]["Question"]["anyOf"], planned, strict=True):
        assert branch["properties"]["answer"]["enum"] == [task["answer"]]
    assert [q["answer"] for q in output.data["questions"]] == [q["answer"] for q in planned]


@pytest.mark.parametrize("expression", [
    r"\frac{3}{8}\cdot12", r"12\times\frac{3}{8}",
    r"\dfrac { 3 } { 8 } \times 12", r"12 \cdot \dfrac{3}{8}",
    r"\tfrac{3}{8} · 12", r"12 * \tfrac {3} {8}",
    r"\(\frac{3}{8}\) \cdot 12", r"$12\times\frac{3}{8}$",
    "3 / 8 mal 12", "12 × 3/8",
])
def test_product_history_reads_supported_notation_in_both_orders(expression):
    from schulpilot.study_fraction_integer import used_products

    assert used_products([expression]) == {(3, 8, 12)}


@pytest.mark.parametrize("expression", [r"\frac{1+2}{8}\cdot 4", "3⁄8 × 4", r"4\times\frac{3}{a}", "½ × 4", "3/8 (4)"])
def test_unreadable_product_notation_is_not_silently_skipped(expression):
    from schulpilot.providers import ProviderError
    from schulpilot.study_fraction_integer import used_products

    with pytest.raises(ProviderError, match="nicht eindeutig"):
        used_products([expression])


@pytest.mark.parametrize("expression", [
    "1 3/8 · 2", r"1 \frac{3}{8} \cdot 2", "−3/8 · 2", "-3/8 · 2",
    "0,5 · 3/8", "0.5 · 3/8", "3/8 · 2,5", "3/8 · 2.5",
])
def test_mixed_negative_or_decimal_products_are_not_misread_as_simple_products(expression):
    from schulpilot.providers import ProviderError
    from schulpilot.study_fraction_integer import used_products

    with pytest.raises(ProviderError, match="nicht eindeutig"):
        used_products([expression])


@pytest.mark.parametrize("previous", ["Berechne 1 3/8 · 2.", "Berechne 3/8.5 × 2."])
def test_ambiguous_history_stops_before_provider_dispatch(arithmetic_transport, previous):
    from schulpilot.providers import ProviderError, request_provider

    config, _, calls, _, _ = arithmetic_transport
    data = payload()
    data["study_block"]["tasks"] = []
    data["previous_prompts"] = [previous]
    with pytest.raises(ProviderError, match="nicht eindeutig"):
        request_provider(config, "unit", data)
    assert calls == []


def test_sentence_punctuation_without_following_decimal_is_supported():
    from schulpilot.study_fraction_integer import used_products

    assert used_products(["Berechne 3/8 · 2. Danach kürzen."]) == {(3, 8, 2)}


@pytest.mark.parametrize("expression", [
    "2 × 3/8,5", "2 × 3/8.5", "3/8,5 × 2", "3/8.5 × 2",
    r"2 \times \frac{3}{8.5}", r"\frac{3}{8,5} \cdot 2",
])
def test_decimal_denominator_products_cannot_be_truncated_or_skipped(expression):
    from schulpilot.providers import ProviderError
    from schulpilot.study_fraction_integer import used_products

    with pytest.raises(ProviderError, match="nicht eindeutig"):
        used_products([expression])


@pytest.mark.parametrize("text", [
    "Berechne 2 × 3/8. Danach kürzen.",
    "Berechne 2 × 3/8, danach kürzen.",
    "Berechne 3/8 × 2. Danach kürzen.",
    "Berechne 3/8 × 2, danach kürzen.",
])
def test_product_followed_by_sentence_punctuation_still_parses(text):
    from schulpilot.study_fraction_integer import used_products

    assert used_products([text]) == {(3, 8, 2)}


def test_compact_history_is_excluded_before_provider_transport(arithmetic_transport):
    from schulpilot.providers import request_provider
    from test_math_provider import submitted_request

    config, _, calls, _, _ = arithmetic_transport
    data = payload()
    data["study_block"]["tasks"] = []
    data["_fraction_integer_history"] = [[n, d, k] for d in range(3, 11)
        for n in range(1, d) for k in range(2, 7) if (n, d, k) not in {(1, 3, 2), (1, 3, 3)}]
    result = request_provider(config, "unit", data)
    sent, _, _ = submitted_request(config, calls[0])
    assert "_fraction_integer_history" not in sent
    assert {q["prompt"].split("Berechne ")[1].split(".")[0] for q in result.data["questions"]} == {"1/3 · 2", "1/3 · 3"}


def test_exhausted_full_history_never_recycles_an_old_product():
    from schulpilot.providers import ProviderError

    data = payload()
    data["_fraction_integer_history"] = [[n, d, k] for d in range(3, 11)
        for n in range(1, d) for k in range(2, 7)]
    with pytest.raises(ProviderError, match="fehlen neue"):
        plan(data)
