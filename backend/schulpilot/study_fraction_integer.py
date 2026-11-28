"""Plan an explicitly taught fraction-times-integer understanding stage.

The source must state both operations. Examples are new, finite, and never
replace invalid provider output: the provider still generates teaching text.
"""
import hashlib
import re

from .providers import ProviderError


def source_rule(payload):
    """Return a literal supported rule, or None when a special plan is unsafe."""
    block = payload.get("study_block") or {}
    topic = payload.get("required_topic") or ""
    material = payload.get("material") or {}
    if (payload.get("required_subject") != "Mathematik" or block.get("mode") != "understand"
            or not re.search(r"br[üu]ch", topic, re.I)
            or not re.search(r"multipliz|malnehmen", topic, re.I)):
        return None
    content = material.get("content", "")
    if not isinstance(content, str) or material.get("confirmed") is False:
        return None
    pattern = re.compile(
        r"(?is)\bmultipliziere\s+(?:beim\s+rechnen\s+)?(?:nur\s+)?den\s+zähler\s+mit\s+(?:der\s+)?ganzen\s+zahl\s*[.!]"
        r"\s*der\s+nenner\s+bleibt\s+(?:zunächst\s+)?unverändert\s*[.!]"
    )
    match = pattern.search(content)
    if not match:
        return None
    previous_paragraph = content.rfind("\n\n", 0, match.start())
    start = previous_paragraph + 2 if previous_paragraph >= 0 else 0
    end = content.find("\n\n", match.end())
    passage = content[start:end if end >= 0 else len(content)]
    # This exact separate sentence is a correct statement about cancellation,
    # not a negation of the preceding multiplication rule. Do not discard
    # other negations or infer sentence boundaries from an OCR line break.
    sentences = re.split(r"(?<=[.!?])\s+", passage)
    passage_to_check = " ".join(sentence for sentence in sentences if not re.fullmatch(
        r"Der\s+Wert\s+des\s+Bruchs\s+ändert\s+sich\s+beim\s+Kürzen\s+nicht\.", sentence.strip(), re.I))
    if re.search(r"\b(?:falsch|fehlerhaft|niemals|nicht|ausschließlich|lediglich|nur\s+(?:mit|für)\s+\d+)\b", passage_to_check, re.I):
        return None
    return match.group().strip()


def used_products(texts):
    """Extract numbers locally; refuse ambiguous fraction products, never guess."""
    times = r"(?:\*|×|·|\bmal\b|\bx\b|\\cdot|\\times)"
    fraction = (r"(?:\(\s*)?(?:(?P<{p}n>\d{{1,2}})\s*/\s*(?P<{p}d>[1-9]\d?)"
                r"|\\(?:d|t)?frac\s*\{{\s*(?P<{p}tn>\d{{1,2}})\s*\}}\s*"
                r"\{{\s*(?P<{p}td>[1-9]\d?)\s*\}})(?:\s*\))?")
    first = re.compile(r"(?<![\d/])" + fraction.format(p="a") + r"\s*" + times
                       + r"\s*(?P<k>\d{1,2})(?![\d/]|[.,]\s*\d)", re.I)
    second = re.compile(r"(?<![\d/])(?P<k>\d{1,2})\s*" + times + r"\s*"
                        + fraction.format(p="a") + r"(?![\d/])", re.I)
    maybe_fraction = r"(?:\\[a-z]*frac|\d\s*[/⁄:]\s*\d|[¼½¾⅐-⅞])"
    leftover = re.compile(r"(?:" + maybe_fraction + r"[^.!?]{0,80}" + times
                          + r"|" + times + r"[^.!?]{0,80}" + maybe_fraction
                          + r"|" + maybe_fraction + r"\s*\(\s*\d"
                          + r"|\d\s*\(\s*" + maybe_fraction + r")", re.I)
    decimal_denominator = (r"(?:\d+\s*[/⁄:]\s*\d+\s*[.,]\s*\d+"
                           r"|\\(?:d|t)?frac\s*\{\s*\d+\s*\}\s*"
                           r"\{\s*\d+\s*[.,]\s*\d+\s*\})")
    decimal_product = re.compile(r"(?:" + decimal_denominator + r"\s*\)?\s*" + times
                                 + r"|" + times + r"\s*\(?\s*" + decimal_denominator + r")", re.I)
    found = set()
    for raw in texts:
        if not isinstance(raw, str):
            continue
        text = raw.replace(r"\left", "").replace(r"\right", "").replace(r"\(", "").replace(r"\)", "").replace("$", "")
        if decimal_product.search(text):
            raise ProviderError("Frühere Bruchaufgaben konnten nicht eindeutig verglichen werden.")
        mask = list(text)
        for pattern in (first, second):
            for match in pattern.finditer(text):
                # A mixed/negative number or a decimal factor may otherwise
                # match only its unsigned integer/fraction suffix. Refuse the
                # ambiguous history instead of pretending it was a simple
                # fraction-times-integer example.
                if re.search(r"(?:\d\s+|[-−]\s*|\d[.,]\s*)$", text[:match.start()]):
                    raise ProviderError("Frühere Bruchaufgaben konnten nicht eindeutig verglichen werden.")
                n = match["an"] or match["atn"]
                d = match["ad"] or match["atd"]
                found.add((int(n), int(d), int(match["k"])))
                mask[match.start():match.end()] = " " * (match.end() - match.start())
        if leftover.search("".join(mask)):
            raise ProviderError("Frühere Bruchaufgaben konnten nicht eindeutig verglichen werden.")
    return found


def plan(payload):
    quote = source_rule(payload)
    if quote is None:
        return []
    block = payload["study_block"]
    topic = payload["required_topic"]
    content = payload["material"]["content"]
    count = block.get("question_count")
    if type(count) is not int or not 2 <= count <= 5:
        raise ProviderError("Der Umfang der geplanten Bruchrunde ist ungültig.")
    previous = payload.get("previous_prompts") or []
    # The complete day is compacted locally; only the latest prompts are sent.
    seen = used_products([content, *previous])
    seen.update(tuple(item) for item in payload.get("_fraction_integer_history", []))
    visual_required = (payload.get("visual_context") or {}).get("required") is True
    # Four fraction blocks are available: at most four whole models or three
    # whole models plus a remainder. Exclude unsupported products before task
    # selection; never truncate, round or reuse an older example.
    candidates = [(n, d, k) for d in range(3, 11) for n in range(1, d)
                  for k in range(2, 7) if (n, d, k) not in seen
                  and (not visual_required or n * k <= 4 * d)]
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
                      "options": [], "accepted": [], "source_excerpt": quote})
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
