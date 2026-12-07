"""A staged, literal-source plan for short follow-ups on simple circuits.

This module neither dispatches nor saves a round. Exact matching is an
eligibility check for these tasks, not general physics understanding.
"""
import re

from .package_prepared_circuit import REFERENCE, bases
from .package_prepared_graphics import _digest

REVISION = "circuit-followup-longer-1"
ENTRY_PROMPTS = (
    "Welche Bauteile gehören laut Heft zu diesem einfachen Stromkreis?",
    "Bei welchem Zustand des Stromkreises leuchtet die Lampe laut Heft?",
)
_FACTS = (
    ("open_switch", "Ein geöffneter Schalter unterbricht den Stromkreis.",
     "Was bewirkt ein geöffneter Schalter im einfachen Stromkreis?",
     ("Er unterbricht den Stromkreis.", "Er schließt den Stromkreis.", "Er liefert Energie."), 0,
     "Suche im Heft den Satz über den geöffneten Schalter."),
    ("battery", "Die Batterie liefert elektrische Energie.",
     "Welches Bauteil liefert im beschriebenen Stromkreis elektrische Energie?",
     ("Die Lampe", "Die Batterie", "Die Leitungen"), 1,
     "Finde im Heft die Stelle zur Herkunft der elektrischen Energie."),
    ("wires", "Die Leitungen verbinden die Bauteile.",
     "Welche Aufgabe haben die Leitungen im beschriebenen Stromkreis?",
     ("Sie liefern Energie.", "Sie schalten selbstständig.", "Sie verbinden die Bauteile."), 2,
     "Lies den Heftsatz über die Leitungen und vergleiche die Aufgaben der Bauteile."),
    ("lamp", "Die Lampe wandelt elektrische Energie in Licht und Wärme um.",
     "Was entsteht an der Lampe laut Heft aus elektrischer Energie?",
     ("Licht und Wärme", "Schall und Bewegung", "Nur Schall"), 0,
     "Suche im Heft nach dem Satz über die Umwandlung von Energie."),
    ("path", "Der Strom fließt vom einen Pol der Batterie durch den Stromkreis zum anderen Pol.",
     "Wo beginnt und endet der im Heft beschriebene Weg durch den Stromkreis?",
     ("An zwei Enden der Lampe", "An den beiden Polen der Batterie", "An nur einem Batteriepol"), 1,
     "Verfolge im Heftsatz den Weg von einem Ende des Stromkreises zum anderen."),
)


def _literal(content, sentence):
    """Recognize standalone affirmed lines, not quoted or assigned claims."""
    pattern = r"\s+".join(map(re.escape, sentence.split()))
    for match in re.finditer(r"(?<!\w)" + pattern, content, re.I):
        start = match.start()
        boundary = max(content.rfind(mark, 0, start) for mark in ("\n", ".", "!", "?"))
        preceding = content[max(0, start - 120):start].rstrip()
        suffix = content[match.end():match.end() + 120]
        if (content[boundary + 1:start].strip() or preceding.endswith(":")
                or re.match(r"[ \t]*[?„“”«»‹›\"')\]]", suffix)
                or re.match(r"\s*(?:dies(?:e|er|es)?|das)\s+(?:aussage\s+)?ist\s+"
                            r"(?:falsch|nicht\s+richtig|nicht\s+wahr|unbewiesen)\b", suffix, re.I)
                or re.search(r"\b(?:falsch|gegenbeispiel|irrtum|widerlegt)\s*[.!:]\s*$", preceding, re.I)):
            continue
        return match.group(0)
    return None


def study_context(db, payload):
    """Offer the existing circuit anchor only to the local parser.

    Do not use this private copy as a provider payload.
    """
    from .visual_references import candidates

    group = payload.get("visual_context") or {}
    sources = group.get("sources") or []
    if payload.get("required_subject") != "Physik" or len(sources) != 1:
        return payload
    source = sources[0]
    if source.get("subject") != "Physik" or not isinstance(source.get("content"), str):
        return payload
    references = [row for row in candidates(db, "Physik", source["content"], package_prepared=True)
                  if row["id"] == REFERENCE]
    if len(references) != 1:
        return payload
    return {**payload, "visual_context": {**group, "required": True, "reason": None, "references": references}}


def longer_plan(payload, previous_prompts, *, prior_sources):
    block, context = payload.get("study_block") or {}, payload.get("visual_context") or {}
    count = block.get("question_count")
    topic = payload.get("required_topic")
    if (type(count) is not int or count not in (3, 4, 5) or block.get("mode") != "understand"
            or payload.get("required_subject") != "Physik" or not isinstance(topic, str)
            or not re.fullmatch(r"\s*(?:(?:der\s+)?einfache\s+)?Stromkreis\s*", topic, re.I)
            or not context.get("required")
            or any(payload.get(key) for key in ("review", "selected_groups", "notebook_practice",
                                                "homework_practice", "exam_preparation", "exam_review_practice"))
            or not isinstance(previous_prompts, list) or len(previous_prompts) != len(ENTRY_PROMPTS)
            or not all(isinstance(prompt, str) for prompt in previous_prompts)
            or set(previous_prompts) != set(ENTRY_PROMPTS)):
        return None
    references = [row for row in context.get("references", []) if row.get("id") == REFERENCE]
    sources = context.get("sources", [])
    if len(references) != 1 or len(sources) != 1:
        return None
    ref, source = references[0], sources[0]
    content, material, revision = source.get("content"), source.get("material_id"), source.get("revision")
    if (ref.get("subject") != "Physik" or type(ref.get("version")) is not int or ref["version"] < 1
            or not isinstance(ref.get("digest"), str) or not re.fullmatch(r"[a-f0-9]{64}", ref["digest"])
            or source.get("subject") != "Physik" or source.get("group_id") is not None or source.get("source_type")
            or not isinstance(content, str) or not isinstance(material, str) or not material
            or type(revision) is not int or revision < 1 or prior_sources != {(material, revision)}
            or not isinstance(source.get("ref"), str) or not source["ref"]):
        return None
    base_quote = next((base["source_excerpt"] for base in bases(content) if _literal(content, base["source_excerpt"])), None)
    if base_quote is None:
        return None
    tasks = []
    for fact, sentence, prompt, options, correct, hint in _FACTS:
        quote = _literal(base_quote if fact == "open_switch" else content, sentence)
        if quote is not None:
            tasks.append({"id": f"q{len(tasks) + 1}", "type": "choice", "prompt": prompt,
                          "options": list(options), "answer": options[correct], "accepted": [],
                          "hints": [hint], "fact_id": fact, "source_excerpt": quote})
    if len(tasks) < count:
        return None
    return {"revision": REVISION, "source_ref": source["ref"], "source_material_id": material,
            "source_revision": revision, "source_digest": _digest(content), "base_excerpt": base_quote,
            "reference": {key: ref[key] for key in ("id", "version", "digest")}, "tasks": tasks[:count]}


def validate_plan(saved, payload, previous_prompts, *, prior_sources):
    expected = longer_plan(payload, previous_prompts, prior_sources=prior_sources)
    try:
        valid = isinstance(saved, dict) and expected is not None and _digest(saved) == _digest(expected)
    except (TypeError, ValueError):
        valid = False
    if not valid:
        raise ValueError("Die längere Stromkreis-Runde ist nicht mehr durch die aktuelle Quelle belegt.")
