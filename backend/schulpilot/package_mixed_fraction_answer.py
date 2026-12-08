"""Exact value and form feedback for a verified local whole/remainder task."""

import re
import unicodedata
from fractions import Fraction

from .package_mixed_fraction_evidence import EQUATION
from .unit_fraction_compositions import RECIPE

METHOD = "confirmed_mixed_fraction_v1"
_PROMPT = re.compile(r"Schreibe ([1-9][0-9]?)/([1-9][0-9]?) als gemischte Zahl\.")
_PART = r"([0-9]{1,6})\s*[/⁄]\s*([1-9][0-9]{0,5})"
_WHOLE = r"(0|[1-9][0-9]{0,5})"
_VULGAR = frozenset("¼½¾⅐⅑⅒⅓⅔⅕⅖⅗⅘⅙⅚⅛⅜⅝⅞")


def _verified_parts(question):
    prompt = question.get("prompt")
    if question.get("type") != "short" or question.get("language") or not isinstance(prompt, str):
        return None
    match = _PROMPT.fullmatch(prompt)
    steps = question.get("explanation_steps")
    if not match or not isinstance(steps, list) or len(steps) != 1 or not isinstance(steps[0], dict):
        return None
    n, d = map(int, match.groups())
    q, r = divmod(n, d)
    [step] = steps
    if (not 1 < d <= 24 or not 1 <= q <= 3 or not r or question.get("answer") != f"{q} {r}/{d}"
            or step.get("reference") != {"id": RECIPE, "version": 2}
            or step.get("disclosure") != "solution" or step.get("source_refs") != ["p1"]
            or not isinstance(step.get("id"), str) or not re.fullmatch(r"pmf_[0-9a-f]{24}", step["id"])):
        return None
    presentation = step.get("presentation")
    if not isinstance(presentation, dict) or not isinstance(presentation.get("blocks"), list):
        return None
    blocks = presentation["blocks"]
    if len(blocks) != q + 1:
        return None
    for block, pair in zip(blocks, [[d, d]] * q + [[r, d]], strict=True):
        if (not isinstance(block, dict) or block.get("numbers") != pair or block.get("kind") != "fraction"
                or block.get("disclosure") != "solution" or not isinstance(block.get("source_excerpt"), str)):
            return None
        equation = EQUATION.fullmatch(block["source_excerpt"])
        if not equation or tuple(map(int, equation.groups())) != (n, d, q, r, d):
            return None
    return n, d


def verified_question(question):
    """Recognize only a mixed-number exercise with the exact source proof."""
    return _verified_parts(question) is not None


def _read(answer):
    if not isinstance(answer, str) or len(answer) > 80:
        return None
    text = answer.strip()
    if text and text[-1] in _VULGAR:
        text = text[:-1].rstrip() + " " + unicodedata.normalize("NFKC", text[-1])
    if match := re.fullmatch(rf"{_WHOLE}(?:\s*\+\s*|\s+){_PART}", text):
        whole, num, den = map(int, match.groups())
        return whole + Fraction(num, den), whole > 0 and 0 < num < den
    if match := re.fullmatch(_PART, text):
        return Fraction(*map(int, match.groups())), False
    if re.fullmatch(r"[0-9]{1,6}(?:[.,][0-9]{1,6})?", text):
        return Fraction(text.replace(",", ".")), False
    return None


def evaluate(question, answer):
    from .answer_evaluation import result

    parts = _verified_parts(question)
    if parts is None:
        return None
    supplied = _read(answer)
    if supplied is None:
        return result("uncertain", "Schreibe zuerst die ganze Zahl und danach den Bruchteil.", method=METHOD)
    value, form = supplied
    right_value = value == Fraction(*parts)
    if right_value and form:
        outcome, reason = "correct", "Ganze Zahl und Bruchteil stimmen."
    elif right_value:
        outcome, reason = "incorrect", "Der Wert stimmt. Schreibe ihn als ganze Zahl und einen Bruchteil kleiner als eins."
    else:
        outcome, reason = "incorrect", "Prüfe, wie viele ganze Gruppen du bilden kannst und wie viele Teile übrig bleiben."
    return result(outcome, reason, content="correct" if right_value else "incorrect",
                  form="correct" if form else "incorrect", method=METHOD)
