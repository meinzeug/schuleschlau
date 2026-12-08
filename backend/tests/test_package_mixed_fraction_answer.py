"""Grade only the verified deterministic mixed-number question."""

from copy import deepcopy

import pytest
from schulpilot.answer_evaluation import evaluate
from schulpilot.learning_entry import verified_math_identity
from schulpilot.package_mixed_fraction_answer import METHOD
from test_package_mixed_fraction_receipt import sample


@pytest.fixture
def question():
    return sample()["output"]["units"][0]["questions"][0]


@pytest.mark.parametrize("answer", ["2 1/4", "2 + 1/4", "2+1/4", "2¼", "2 ¼", "2 2/8"])
def test_accepts_equivalent_mixed_number_form(question, answer):
    result = evaluate(question, answer)
    assert result["method"] == METHOD
    assert result["outcome"] == "correct"
    assert result["dimensions"] == {"content": "correct", "form": "correct"}


@pytest.mark.parametrize("answer", ["9/4", "2,25", "0 9/4", "1 + 5/4"])
def test_equivalent_nonmixed_form_gets_specific_feedback(question, answer):
    result = evaluate(question, answer)
    assert result["outcome"] == "incorrect"
    assert result["dimensions"] == {"content": "correct", "form": "incorrect"}


def test_wrong_mixed_value_does_not_count_as_correct(question):
    result = evaluate(question, "2 2/4")
    assert result["outcome"] == "incorrect"
    assert result["dimensions"] == {"content": "incorrect", "form": "correct"}
    assert evaluate(question, "vielleicht zwei Ganze")["outcome"] == "uncertain"


@pytest.mark.parametrize("corrupted", ["prompt", "number", "source", "recipe", "key"])
def test_does_not_extend_unverified_question_grading(question, corrupted):
    value = deepcopy(question)
    [step] = value["explanation_steps"]
    if corrupted == "prompt":
        value["prompt"] = "Schreibe 7/4 als gemischte Zahl."
    elif corrupted == "number":
        step["presentation"]["blocks"][0]["numbers"] = [3, 4]
    elif corrupted == "source":
        step["presentation"]["blocks"][0]["source_excerpt"] = "9/4 = 3 + 1/4"
    elif corrupted == "recipe":
        step["reference"]["version"] = 1
    else:
        value["answer"] = "3 1/4"
    assert evaluate(value, "2¼")["method"] != METHOD



def test_only_verified_exercises_get_the_mixed_number_learning_goal(question):
    assert verified_math_identity(question, []) == "math.fractions.improper_to_mixed"
    fake = {**question, "explanation_steps": None}
    assert verified_math_identity(fake, []) is None
