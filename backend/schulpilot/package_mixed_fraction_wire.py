"""Small provider contract for prose around five server-checked questions.

No requested type, answer, source quote or graphic comes from model output.
A caller still has to rederive the plan from its current source reservation.
"""

import re
from copy import deepcopy

from .package_mixed_fraction_plan import REVISION
from .package_part_output import _HIDDEN_DIRECTION, _MODEL_INSTRUCTIONS, _REPEATED_WORD
from .package_prepared_graphics import _digest
from .schemas import PackageOutput
from .unit_fraction_compositions import RECIPE

INVALID = "Die Erklärung für gemischte Zahlen passt nicht zur vorbereiteten Runde."
GIVEN_STEP = ("Der Nenner sagt, wie viele Teile ein Ganzes ergeben. "
              "Bündele die ganzen Gruppen und schreibe die übrigen Teile über denselben Nenner.")
# Letters and common prose punctuation only. No math, JSON, markup, examples
# with digits or directions to consult another resource before starting.
_PLAIN = re.compile(r"[A-Za-zÄÖÜäöüßẞ ,.?!;:–-]{25,220}")
_SPELLED_EXAMPLE = re.compile(
    r"\b(?:halb(?:e[snr]?)?|drittel|viertel|fünftel|sechstel|siebtel|achtel|neuntel|"
    r"zehntel|elftel|zwölftel)\b"
    r"|\b(?:zwei|drei|vier|fünf|sechs|sieben|acht|neun|zehn|elf|zwölf)\b",
    re.IGNORECASE,
)
# The photographed rule is conversion, not multi-step fractions arithmetic.
# These words signal a different method even when no digits leak through.
_OTHER_FRACTION_METHOD = re.compile(
    r"\b(?:addier(?:e|en|t|st)|subtrahier(?:e|en|t|st)|Addition|Subtraktion|"
    r"ungleichnamig(?:e[snrm]?)?)\b"
    r"|\bauf\s+(?:einen|den)\s+gemeinsamen\s+Nenner\b",
    re.IGNORECASE,
)
RULES = (
    "Schreibe eine kurze Einführung für ein Kind zum Umwandeln unechter Brüche in gemischte Zahlen. "
    "Erkläre das Bündeln mit dem Nenner und warum der Rest im Bruch bleibt. Ein oder zwei einfache Sätze. "
    "Keine Zahlen, kein Zahlenbeispiel, keine konkrete Lösung, keine Regieanweisung und keine Formatierung. "
    "Bleibe beim Umwandeln. Kein Addieren, Subtrahieren und kein neuer Aufgabentyp. "
    'Gib ausschließlich das JSON-Objekt mit dem Schlüssel "introduction" aus. '
    "Die fünf Fragen und ihre Lösungen stellt der Server bereit."
)


def schema():
    return {"type": "object", "properties": {"introduction": {
        "type": "string", "minLength": 25, "maxLength": 220}},
        "required": ["introduction"], "additionalProperties": False}


def _step(plan, proof_id, text, presentation, *, stage):
    return {"id": "pms_" + _digest([plan["digest"], stage, proof_id])[:24],
            "text": text, "competence_id": None, "disclosure": stage,
            "reference": {"id": RECIPE, "version": 2}, "source_refs": [plan["source"][2]],
            "presentation": deepcopy(presentation)}


def hydrate(plan, response):
    """Build full canonical output from the current plan plus model prose."""
    if (not isinstance(plan, dict) or plan.get("revision") != REVISION
            or plan.get("digest") != _digest({key: value for key, value in plan.items() if key != "digest"})
            or not isinstance(response, dict) or set(response) != {"introduction"}):
        raise ValueError(INVALID)
    intro = response["introduction"]
    if (not isinstance(intro, str) or intro != intro.strip() or not _PLAIN.fullmatch(intro)
            or not intro.endswith((".", "!", "?")) or not re.search(r"[A-Za-zÄÖÜäöüß]", intro)
            or any(pattern.search(intro) for pattern in (_SPELLED_EXAMPLE, _MODEL_INSTRUCTIONS, _HIDDEN_DIRECTION, _REPEATED_WORD,
                                                      _OTHER_FRACTION_METHOD))):
        raise ValueError(INVALID)
    hints = (
        "Denk an ein vollständiges Ganzes.",
        "Stell dir den Strich zwischen den beiden Zahlen vor.",
        "Wie viele vollständige Gruppen kannst du bilden?",
        "Bündele zuerst. Zähle danach, wie viele Teile übrig bleiben.",
        "Zähle die Teile der ganzen Gruppen und danach die übrigen Teile.",
    )
    try:
        questions = []
        for i, row in enumerate(plan["slots"]):
            core = deepcopy(row["core"])
            answer = core["answer"]
            # Exact rule-driven statements from validated answers. The
            # model cannot write arithmetic into any explanation or hint.
            if i == 0:
                explanation = f"Ein Ganzes besteht hier aus {answer} gleich großen Teilen."
            elif i == 1:
                explanation = "Der Nenner steht unter dem Bruchstrich und gibt an, in wie viele Teile das Ganze geteilt wurde."
            elif i in (2, 3):
                whole, rest = answer.split(" ")
                description = "ein vollständiges Ganzes" if whole == "1" else f"{whole} vollständige Ganze"
                explanation = f"Du erhältst {description}. Dazu kommt der Bruchteil {rest}."
            else:
                explanation = f"Zähle die Teile der ganzen Gruppen und den Rest zusammen. Das ergibt {answer} Teile."
            question = {**core, "hints": [hints[i]], "explanation": explanation}
            if row["solution"] is not None:
                question["explanation_steps"] = [_step(plan, row["proof_id"], explanation, row["solution"], stage="solution")]
            questions.append(question)
        output = {"units": [{"group_id": plan["group_id"], "subject": "Mathematik", "topic": "Gemischte Zahlen",
                             "explanation": intro, "questions": questions, "explanation_steps": [
                                 _step(plan, "introduction", GIVEN_STEP, plan["given"], stage="given")]}]}
        return PackageOutput.model_validate(output).model_dump(mode="json")
    except (IndexError, KeyError, TypeError, ValueError):
        raise ValueError(INVALID) from None


def recheck(plan, output):
    """Verify every question and graphic, not a provider-supplied receipt."""
    try:
        if _digest(hydrate(plan, {"introduction": output["units"][0]["explanation"]})) == _digest(output):
            return
    except (IndexError, KeyError, TypeError, ValueError):
        pass
    raise ValueError(INVALID)
