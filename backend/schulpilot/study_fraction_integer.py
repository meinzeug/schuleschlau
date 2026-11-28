"""Plan an explicitly taught fraction-times-integer understanding stage.

The source must state both operations. Examples are new, finite, and never
replace invalid provider output: the provider still generates teaching text.
"""
import hashlib
import re

from .providers import ProviderError


def plan(payload):
    block = payload.get("study_block") or {}
    topic = payload.get("required_topic") or ""
    material = payload.get("material") or {}
    if (payload.get("required_subject") != "Mathematik" or block.get("mode") != "understand"
            or not re.search(r"br[üu]ch", topic, re.I)
            or not re.search(r"multipliz|malnehmen", topic, re.I)):
        return []
    content = material.get("content", "")
    if not isinstance(content, str) or material.get("confirmed") is False:
        return []
    # Same short passage must positively teach multiplication of the numerator
    # by a whole number AND retaining the denominator. Examples do not qualify.
    pattern = re.compile(
        r"(?is)\bmultipliziere\s+(?:beim\s+rechnen\s+)?(?:nur\s+)?den\s+zähler\s+mit\s+(?:der\s+)?ganzen\s+zahl\s*[.!]"
        r"\s*der\s+nenner\s+bleibt\s+(?:zunächst\s+)?unverändert\s*[.!]"
    )
    match = pattern.search(content)
    if not match:
        return []
    # Do not generalize a restricted or explicitly disputed rule.
    previous_paragraph = content.rfind("\n\n", 0, match.start())
    start = previous_paragraph + 2 if previous_paragraph >= 0 else 0
    end = content.find("\n\n", match.end())
    passage = content[max(0, start):end if end >= 0 else len(content)]
    if re.search(r"\b(?:falsch|fehlerhaft|niemals|nicht|ausschließlich|lediglich|nur\s+(?:mit|für)\s+\d+)\b", passage, re.I):
        return []
    count = block.get("question_count")
    if type(count) is not int or not 2 <= count <= 5:
        raise ProviderError("Der Umfang der geplanten Bruchrunde ist ungültig.")
    previous = payload.get("previous_prompts") or []
    # Exclude original worked examples and all previously asked products.
    seen = set()
    times = r"(?:\*|×|·|mal|\\cdot|\\times)"
    fraction = r"(\d{1,2})\s*/\s*([1-9]\d?)"
    product = re.compile(r"(?<![\d/])" + fraction + r"\s*" + times + r"\s*(\d{1,2})(?![\d/])", re.I)
    reverse = re.compile(r"(?<![\d/])(\d{1,2})\s*" + times + r"\s*" + fraction + r"(?![\d/])", re.I)
    for text in [content, *previous]:
        if isinstance(text, str):
            seen.update(tuple(map(int, item)) for item in product.findall(text))
            seen.update((int(n), int(d), int(k)) for k, n, d in reverse.findall(text))
    candidates = [(n, d, k) for d in range(3, 11) for n in range(1, d)
                  for k in range(2, 7) if (n, d, k) not in seen]
    seed = "\n".join([topic, *[p for p in previous if isinstance(p, str)]])
    candidates.sort(key=lambda item: hashlib.sha256(f"{seed}|{item}".encode()).digest())
    if len(candidates) < count:
        raise ProviderError("Für diese Bruchrunde fehlen neue kleine Zahlenaufgaben.")
    tasks = []
    for index, (numerator, denominator, factor) in enumerate(candidates[:count]):
        expression = f"{numerator}/{denominator} · {factor}"
        if index % 2:
            prompt = f"Berechne {expression}. Wie lautet der Zähler, bevor du kürzt?"
            answer = str(numerator * factor)
        else:
            prompt = f"Berechne {expression}. Gib den Bruch vor dem Kürzen mit Nenner {denominator} an."
            answer = f"{numerator * factor}/{denominator}"
        tasks.append({"id": f"q{index + 1}", "type": "short", "prompt": prompt, "answer": answer,
                      "options": [], "accepted": [], "source_excerpt": match.group().strip()})
    return tasks


def evaluate(question, answer):
    """Independently verify the two exact planned question forms and answer key."""
    from .answer_evaluation import fraction_parts, result

    if question.get("type") != "short" or question.get("language"):
        return None
    prompt = question.get("prompt", "")
    pattern = (r"Berechne (\d{1,2})/(\d{1,2}) · (\d{1,2})\. "
               r"(?:Gib den Bruch vor dem Kürzen mit Nenner (\d{1,2}) an\.|"
               r"Wie lautet der Zähler, bevor du kürzt\?)")
    match = re.fullmatch(pattern, prompt)
    if not match:
        return None
    n, d, k = map(int, match.group(1, 2, 3))
    if not (1 <= n < d <= 10 and 2 <= k <= 6):
        return None
    if match[4]:
        if int(match[4]) != d or fraction_parts(question.get("answer", "")) != (n * k, d):
            return result("uncertain", "Die Musterlösung passt nicht zur Aufgabe.")
        supplied = fraction_parts(answer)
        if supplied is None:
            return None
        return result("correct" if supplied == (n * k, d) else "incorrect",
                      "Das stimmt!" if supplied == (n * k, d) else
                      "Multipliziere den Zähler und lasse den Nenner gleich.")
    if question.get("answer") != str(n * k):
        return result("uncertain", "Die Musterlösung passt nicht zur Aufgabe.")
    if not isinstance(answer, str) or not re.fullmatch(r"\s*\d{1,9}\s*", answer):
        return None
    correct = int(answer) == n * k
    return result("correct" if correct else "incorrect",
                  "Das stimmt!" if correct else "Multipliziere den Zähler mit der ganzen Zahl.")
