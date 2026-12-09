"""Private, literal-only evidence for mixed numbers in a single package group.

Not wired to generation or publication. Callers must supply the pinned day
and source revisions from the server-validated reservation, not the model.
"""

import re
from dataclasses import dataclass
from fractions import Fraction

from .package_prepared_graphics import _digest
from .subject_content import Graphic, Presentation
from .unit_fraction_compositions import eligible

REVISION = "package-mixed-fraction-evidence-1"
HEX32 = re.compile(r"[a-f0-9]{32}")
HEX64 = re.compile(r"[a-f0-9]{64}")
# Require an explicit, complete equation, not an isolated improper fraction.
# A sentence or separate whitespace-delimited equation may follow.
EQUATION = re.compile(
    r"(?<![\w/.,+−-])([1-9][0-9]?)/([1-9][0-9]?)[ \t]*=[ \t]*([1-3])"
    r"[ \t]*\+[ \t]*([1-9][0-9]?)/([1-9][0-9]?)(?=\s+|$|[.;](?![0-9]))"
)


# The two notebook transcribers can preserve a fraction as inline LaTeX
# with the remainder written as German words outside the math delimiter.
# Match whole literal lines, never complete a partially read equation.
_DENOMINATOR_WORDS = {
    "halb": 2, "halbe": 2, "drittel": 3, "viertel": 4,
    "fünftel": 5, "sechstel": 6, "siebtel": 7, "achtel": 8,
    "neuntel": 9, "zehntel": 10, "elftel": 11, "zwölftel": 12,
}
# An exact source heading plus two verified worked examples demonstrates
# this one topic even if the notebook never says "unechte Brüche". A
# classifier-generated topic by itself remains insufficient.
_MIXED_HEADING = re.compile(r"^[^\S\n]*gemischte[ \t]+zahlen[ \t]*[:.]?[ \t]*$", re.I | re.M)
_OCR_MIXED_LINE = re.compile(
    r"^[^\S\n]*"
    r"(?P<quote>\\\([ \t]*\\(?:d?frac)\{(?P<n>[1-9][0-9]?)\}\{(?P<d>[1-9][0-9]?)\}"
    r"[ \t]*=[ \t]*(?P<whole>[1-3])[ \t]*\\\)[ \t]+(?P<whole_word>Ganzes?)"
    r"[ \t]+und[ \t]+(?P<rest>[1-9][0-9]?)[ \t]+(?P<rest_word>"
    + "|".join(_DENOMINATOR_WORDS)
    + r"))[.!]?[ \t]*$",
    re.MULTILINE | re.IGNORECASE,
)


def _literal_candidates(text):
    legacy = [
        (*map(int, match.groups()), match.start(), match.end(), match.group())
        for match in EQUATION.finditer(text)
        if not (re.search(r"[+=−–-]\s*$", text[:match.start()])
                or re.match(r"\s*[+=−–*/-]", text[match.end():]))
    ]
    # A legacy proof can be replayed byte-for-byte, even if a page also
    # contains newer recognized notation. Never modify a saved proof.
    if len(legacy) >= 2:
        return legacy
    candidates = list(legacy)
    for match in _OCR_MIXED_LINE.finditer(text):
        n, d, q, r = (int(match[name]) for name in ("n", "d", "whole", "rest"))
        if (match["whole_word"].casefold() == "ganzes") != (q == 1):
            continue
        candidates.append((n, d, q, r, _DENOMINATOR_WORDS[match["rest_word"].casefold()],
                           *match.span("quote"), match["quote"]))
    return sorted(candidates, key=lambda row: row[5])


def exact_equation(text):
    """Match only the same complete, literal source forms used in compilation."""
    rows = _literal_candidates(text)
    if len(rows) == 1 and rows[0][5:7] == (0, len(text)):
        return rows[0][:5]
    return None


@dataclass(frozen=True)
class Evidence:
    proof_id: str
    material_id: str
    material_revision: int
    source_ref: str
    excerpt: str
    numerator: int
    denominator: int
    whole: int
    remainder: int

    def solution_bars(self):
        return ((self.denominator, self.denominator),) * self.whole + ((self.remainder, self.denominator),)

    def presentation(self, *, solution):
        """One neutral whole as introduction; only the closed answer shows the result."""
        stage = "solution" if solution else "given"
        pairs = self.solution_bars() if solution else ((self.denominator, self.denominator),)
        blocks = [Graphic(kind="fraction", title="Ein Ganzes" if n == d else "Verbleibender Bruchteil",
                          disclosure=stage, source_excerpt=self.excerpt, numbers=[n, d],
                          labels=[], connections=[], unit="", variant="")
                  for n, d in pairs]
        return Presentation(version=1, evidence_kind="knowledge", blocks=blocks).model_dump(mode="json")


def compile_evidence(payload, *, day_id, day_revision, source_revisions):
    """Return at most two literal examples, privately bound to this reservation."""
    context = payload.get("visual_context") or {}
    groups = payload.get("selected_groups") or []
    partition, plan = payload.get("package_partition"), payload.get("package_plan_digest")
    if (context.get("required") is not True or type(partition) is not int or partition != 0
            or not isinstance(plan, str) or not HEX64.fullmatch(plan)
            or not isinstance(day_id, str) or not HEX32.fullmatch(day_id)
            or type(day_revision) is not int or day_revision < 1
            or len(groups) != 1 or groups[0].get("subject") != "Mathematik"):
        return ()
    group = groups[0].get("id")
    if not isinstance(group, str) or not group:
        return ()
    sources = context.get("sources") or []
    if len(sources) != 1:
        return ()  # Deliberately only one confirmed page in the initial slice.
    [source] = sources
    mid, rev, ref = (source.get(k) for k in ("material_id", "revision", "ref"))
    text, topic = source.get("content"), source.get("topic")
    if (not isinstance(mid, str) or not HEX32.fullmatch(mid)
            or type(rev) is not int or rev < 1 or source_revisions != {mid: rev}
            or ref != "p1" or source.get("group_id") != group
            or not isinstance(text, str) or not isinstance(topic, str)
            or source.get("subject") != "Mathematik" or source.get("source_type")):
        return ()
    if not eligible(source) and not _MIXED_HEADING.search(text):
        return ()
    rows, seen = [], set()
    for n, d, q, r, rest_d, start, end, excerpt in _literal_candidates(text):
        if not (1 < d <= 24 and rest_d == d and 0 < r < d and divmod(n, d) == (q, r)):
            return ()  # A conflicting explicit equation requires review, not a partial proof.
        value = Fraction(n, d)
        if value not in seen:
            proof_id = "pmf_" + _digest([REVISION, plan, partition, day_id, day_revision, group,
                                         _digest(source), start, end])[:24]
            rows.append(Evidence(proof_id, mid, rev, ref, excerpt, n, d, q, r))
            seen.add(value)
    return tuple(rows[:2]) if len(rows) >= 2 else ()  # Do not duplicate or invent the second task.
