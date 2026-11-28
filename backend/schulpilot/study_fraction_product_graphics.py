"""Versioned, source-bound visual proofs for planned fraction products.

The provider chooses immutable IDs. It cannot invent the displayed numbers or
change a task. No input, answer or proof is repaired after provider output.
"""
import copy
import re
from dataclasses import dataclass
from fractions import Fraction

from .package_prepared_graphics import Binding as PackageBinding
from .package_prepared_graphics import _digest, _fraction_bases, bind_candidates
from .study_fraction_expansions import CORE, _sources
from .study_fraction_integer import evaluate, source_rule
from .subject_content import Graphic

RECIPE = "math.fraction.integer_product"
VERSION = 1
REVISION = "study-fraction-integer-product-1"
ERROR = "Ungültiger vorabgeprüfter Bruchproduktbeweis."
UNREPRESENTABLE = "Für diese Bruchrunde fehlt eine passende geprüfte Darstellung. Es wurde keine KI-Anfrage gesendet."
PROMPT = re.compile(r"Berechne (\d{1,2})/(\d{1,2}) · (\d{1,2})\. "
    r"(?:Gib den Bruch vor dem Kürzen mit Nenner (\d{1,2}) an\.|"
    r"Wie lautet der Zähler, bevor du kürzt\?)")


def add_reference(db, payload):
    from .visual_reference_models import VisualReference

    context = payload.get("visual_context") or {}
    quote = source_rule(payload)
    if not quote or not any(quote in row["content"] for row in _sources(context)):
        return payload
    row = db.get(VisualReference, (RECIPE, VERSION))
    if row is None or row.digest != _digest(row.recipe):
        return payload
    reference = {"id": RECIPE, "version": VERSION, "digest": row.digest,
        "kind": "fraction", "subject": "Mathematik"}
    return {**payload, "visual_context": {**context, "references": [*context.get("references", []), reference]}}


def _task_numbers(question):
    if not isinstance(question, dict) or not isinstance(question.get("prompt"), str):
        return None
    match = PROMPT.fullmatch(question["prompt"])
    if not match or question.get("learning_goal_id") is not None:
        return None
    n, d, k = map(int, match.group(1, 2, 3))
    if not (1 <= n < d <= 10 and 2 <= k <= 6):
        return None
    if question.get("type") != "short" or question.get("options") != [] or question.get("accepted") != []:
        return None
    expected = f"{n * k}/{d}" if match[4] else str(n * k)
    if (match[4] and int(match[4]) != d) or question.get("answer") != expected:
        return None
    if not isinstance(question.get("id"), str) or not question["id"]:
        return None
    # Reuse the independent answer evaluator, not only the prompt parser.
    checked = evaluate(question, expected)
    if checked is None or checked.get("outcome") != "correct":
        return None
    return n, d, k


def _blocks(candidate):
    proof = candidate["proof"]
    d, whole, remainder = proof["denominator"], proof["whole"], proof["remainder"]
    pairs = [[d, d]] * whole + ([[remainder, d]] if remainder else [])
    if not 1 <= len(pairs) <= 4:
        raise ValueError(UNREPRESENTABLE)
    return [Graphic.model_validate({"kind": "fraction", "title": "Ein Ganzes" if n == d else "Verbleibender Bruchteil",
        "source_excerpt": proof["source_excerpt"], "labels": [], "numbers": [n, d], "connections": [],
        "marks": [], "unit": "", "variant": "", "disclosure": "solution"}).model_dump(mode="json")
        for n, d in pairs]


def _candidate(context, question):
    values = _task_numbers(question)
    if values is None:
        return None
    n, d, k = values
    whole, remainder = divmod(n * k, d)
    if whole + bool(remainder) > 4:
        raise ValueError(UNREPRESENTABLE)
    ref = next((row for row in context.get("references", []) if row.get("id") == RECIPE
        and row.get("version") == VERSION and row.get("subject") == "Mathematik" and row.get("digest")), None)
    # The stored question deliberately has no source_excerpt field. Rebuild
    # the exact rule from each individual confirmed source, never model prose.
    source, quote = None, None
    for row in _sources(context):
        proof_payload = {"required_subject": "Mathematik", "required_topic": "Brüche multiplizieren",
            "study_block": {"mode": "understand"}, "material": {"content": row["content"]}}
        selected = source_rule(proof_payload)
        if selected and ("source_excerpt" not in question or question["source_excerpt"] == selected):
            source, quote = row, selected
            break
    if not ref or not source:
        return None
    proof = {"version": 1, "input": [n, d], "factor": k, "numerator": n * k, "denominator": d,
        "whole": whole, "remainder": remainder, "source_excerpt": quote, "source_digest": _digest(source),
        "reference_digest": ref["digest"], "task": {key: copy.deepcopy(question[key]) for key in CORE}}
    parts = (f"{whole} Ganze" if whole != 1 else "ein Ganzes") if whole else ""
    if remainder:
        parts += (" und " if parts else "") + f"{remainder}/{d}"
    text = (f"Multipliziere den Zähler: {n} · {k} = {n * k}. Der Nenner bleibt {d}. "
        f"Das Ergebnis ist {n * k}/{d}; die Abbildung zeigt {parts}.")
    row = {"subject": "Mathematik", "group_id": None, "kind": "fraction", "disclosure": "solution",
        "reference": {"id": RECIPE, "version": VERSION}, "source_refs": [source["ref"]], "text": text, "proof": proof}
    row["block"] = _blocks(row)[0]
    row["id"] = "fi_" + _digest({"revision": REVISION, "candidate": row})[:24]
    return row


def _introductions(context, tasks):
    reference = next((r for r in context.get("references", []) if r.get("id") == "math.fraction.part_whole"
        and r.get("version") == 1 and r.get("subject") == "Mathematik" and r.get("digest")), None)
    if not reference:
        return []
    answers = {Fraction(c["proof"]["numerator"], c["proof"]["denominator"]) for c in tasks}
    answer_numerators = {c["proof"]["numerator"] for c in tasks}
    result = []
    for source in _sources(context):
        for base, text in _fraction_bases(source["content"]):
            n, d = base["numbers"]
            # Do not show an exact/equivalent task result or the requested answer
            # to a numerator question before any answer has been submitted.
            if Fraction(n, d) in answers or n in answer_numerators:
                continue
            row = {"subject": "Mathematik", "group_id": None, "kind": "fraction", "disclosure": "given",
                "reference": {"id": reference["id"], "version": reference["version"]},
                "source_refs": [source["ref"]], "text": ("Beim Multiplizieren mit einer ganzen Zahl "
                    "wird der Zähler vervielfacht; der Nenner bleibt gleich. " + text),
                "block": {**base, "disclosure": "given"}}
            row["id"] = "fi_" + _digest({"revision": REVISION, "candidate": row,
                "source_digest": _digest(source), "reference_digest": reference["digest"]})[:24]
            result.append(row)
            if len(result) >= 2:
                return result
    return result


@dataclass(frozen=True)
class Binding(PackageBinding):
    @property
    def rules(self):
        return ("\n" + REVISION + ": math_tasks ist unverändert verbindlich. "
            "Wähle für jede Frage genau die vorbereitete solution-ID ihrer TaskID; "
            "presentation.blocks=[ID]. ID, Text, Quelle, Referenz und Aufdeckstufe exakt übernehmen. "
            "Die Ergebnisgrafik zeigt Ganze und Rest; sie ist ausschließlich solution. "
            "Die Einführung verwendet nur den getrennten Originalbruch. Keine Aufgaben oder Zahlen ändern.")

    def question_bound(self, candidate, question):
        return bool(candidate.get("proof")) and all(question.get(key) == value
            for key, value in candidate["proof"]["task"].items()) and question.get("learning_goal_id") is None

    @property
    def context(self):
        return {"version": 1, "revision": REVISION, "candidates": [{key: copy.deepcopy(value)
            for key, value in row.items() if key != "block"} for row in self.candidates]}

    def hydrate(self, data):
        result = super().hydrate({"units": [data]})["units"][0]
        choices = {row["id"]: row for row in self.candidates}
        for item in [data, *data["questions"]]:
            selected = choices[item["explanation_steps"][0]["presentation"]["blocks"][0]]
            if item["explanation_steps"][0].get("id") != selected["id"]:
                raise ValueError(ERROR)
        for original, restored in zip(data["questions"], result["questions"], strict=True):
            selected = choices[original["explanation_steps"][0]["presentation"]["blocks"][0]]
            restored["explanation_steps"][0]["presentation"]["blocks"] = _blocks(selected)
            validate_step(restored["explanation_steps"][0], selected)
        return result


def validate_step(raw, candidate):
    step = raw.model_dump(mode="json") if hasattr(raw, "model_dump") else raw
    expected = {"id": candidate["id"], "text": candidate["text"], "competence_id": None,
        "disclosure": "solution", "reference": candidate["reference"], "source_refs": candidate["source_refs"],
        "presentation": {"version": 1, "evidence_kind": "knowledge", "blocks": _blocks(candidate)}}
    if _digest(step) != _digest(expected):
        raise ValueError(ERROR)


def validate_question_step(raw, context, question):
    candidate = _candidate(context, question)
    if candidate is None:
        raise ValueError(ERROR)
    validate_step(raw, candidate)


def bind_schema(schema, payload):
    if not source_rule(payload) or not (payload.get("visual_context") or {}).get("required"):
        return None
    if any(payload.get(key) for key in ("review", "selected_groups", "notebook_practice", "homework_practice",
            "exam_preparation", "exam_review_practice")):
        return None
    tasks = payload.get("math_tasks")
    if not isinstance(tasks, list) or len(tasks) != payload["study_block"].get("question_count"):
        raise ValueError(ERROR)
    context = payload["visual_context"]
    candidates = [_candidate(context, task) for task in tasks]
    if any(candidate is None for candidate in candidates) or len({task["id"] for task in tasks}) != len(tasks):
        raise ValueError(ERROR)
    introductions = _introductions(context, candidates)
    if not introductions:
        raise ValueError(ERROR)
    binding = Binding(tuple([*introductions, *candidates]))
    wrapper = {"$defs": schema["$defs"], "properties": {"units": {"items": copy.deepcopy(
        {key: value for key, value in schema.items() if key != "$defs"})}}}

    def question_binding(node, candidate):
        core, props = candidate["proof"]["task"], node["properties"]
        if any(props[key].get("enum") != [core[key]] for key in ("id", "type", "prompt", "answer")):
            return None
        props["presentation"] = {"type": "null"}
        return node

    bind_candidates(wrapper, binding, question_binding=question_binding)
    for definition in wrapper["$defs"].values():
        props = definition.get("properties", {})
        block = props.get("presentation", {}).get("properties", {}).get("blocks", {})
        ids = block.get("items", {}).get("enum", [])
        if len(ids) == 1 and ids[0] in {c["id"] for c in binding.candidates}:
            props["id"] = {"type": "string", "enum": ids}
            props["competence_id"] = {"type": "null"}
    body = wrapper["properties"]["units"]["items"]
    schema.clear()
    schema.update(body, **{"$defs": wrapper["$defs"]})
    return binding
