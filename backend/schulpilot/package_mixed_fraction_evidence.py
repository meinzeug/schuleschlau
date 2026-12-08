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
            or not isinstance(text, str) or not isinstance(topic, str) or not eligible(source)):
        return ()
    rows, seen = [], set()
    for match in EQUATION.finditer(text):
        n, d, q, r, rest_d = map(int, match.groups())
        if re.search(r"[+=−–-]\s*$", text[:match.start()]) or re.match(r"\s*[+=−–*/-]", text[match.end():]):
            continue
        if not (1 < d <= 24 and rest_d == d and 0 < r < d and divmod(n, d) == (q, r)):
            return ()  # A conflicting explicit equation requires review, not a partial proof.
        value = Fraction(n, d)
        if value not in seen:
            excerpt = match.group()
            proof_id = "pmf_" + _digest([REVISION, plan, partition, day_id, day_revision, group,
                                         _digest(source), match.start(), match.end()])[:24]
            rows.append(Evidence(proof_id, mid, rev, ref, excerpt, n, d, q, r))
            seen.add(value)
    return tuple(rows[:2]) if len(rows) >= 2 else ()  # Do not duplicate or invent the second task.
