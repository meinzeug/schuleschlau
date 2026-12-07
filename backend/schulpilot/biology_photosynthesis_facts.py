"""Narrow literal fact anchors for a source-confirmed photosynthesis process.

These are eligibility evidence, not claims of learning or generated answers.
No other page or unrecognized sentence is inferred into this process.
"""
import re

REVISION = "photosynthesis-facts-1"

_PATTERNS = (
    ("water_roots", r"Pflanzen nehmen Wasser mit ihren Wurzeln auf\."),
    ("water_stem", r"Das Wasser gelangt durch den Stängel zu den Blättern\."),
    ("carbon_leaves", r"Die Blätter nehmen Kohlenstoffdioxid aus der Luft auf\."),
    ("light_pigment", r"Der grüne Blattfarbstoff nimmt Lichtenergie auf\."),
    ("sugar_use", r"Den Zucker nutzt die Pflanze für Wachstum und Energie\."),
    ("light_needed", r"Ohne Licht läuft die Fotosynthese nicht ab\."),
    ("inputs", r"Wasser und Kohlenstoffdioxid sind Ausgangsstoffe\."),
)


def _normalize(value):
    return " ".join(value.casefold().split())


def source_facts(content, process_quote):
    """Extract only whole positive sentences from the same verified source."""
    if not isinstance(content, str) or not isinstance(process_quote, str) or process_quote not in content:
        return []
    facts = []
    for identifier, pattern in _PATTERNS:
        for match in re.finditer(r"(?<!\w)" + pattern, content, re.I):
            boundary = max(content.rfind(mark, 0, match.start()) for mark in ("\n", ".", "!", "?"))
            prefix = content[boundary + 1:match.start()]
            suffix = content[match.end():match.end() + 90]
            preceding = content[max(0, match.start() - 120):match.start()].rstrip()
            # A matching fragment in a quotation or exercise is not a premise.
            # Accept a standalone sentence or a new line beneath an ordinary heading.
            if (prefix.strip()
                    or preceding.endswith(":")
                    or re.match(r"[ \t]*[?„“”«»‹›\"')\]]", suffix)
                    or re.match(r"\s*(?:dies(?:e|er|es)?|das)\s+(?:aussage\s+)?ist\s+"
                                r"(?:falsch|nicht\s+richtig|nicht\s+wahr|unbewiesen)\b", suffix, re.I)
                    or re.search(r"\b(?:falsch|gegenbeispiel|irrtum|widerlegt)\s*[.!:]\s*$",
                                 preceding, re.I)):
                continue
            facts.append({"id": identifier, "quote": match.group(0), "revision": REVISION})
    return facts


def supports_anchor(content, process_quote, anchor):
    if not isinstance(anchor, str) or len(anchor.strip()) < 8 or process_quote not in content:
        return False
    normalized = _normalize(anchor)
    if normalized in _normalize(process_quote):
        return True
    return any(_normalize(fact["quote"]) == normalized for fact in source_facts(content, process_quote))
