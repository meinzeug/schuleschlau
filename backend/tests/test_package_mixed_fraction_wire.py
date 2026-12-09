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
    "Nein",
])
def test_bad_prose_is_rejected_not_silently_rewritten(intro):
    with pytest.raises(ValueError, match=INVALID):
        hydrate(plan(*case()), {"introduction": intro})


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
