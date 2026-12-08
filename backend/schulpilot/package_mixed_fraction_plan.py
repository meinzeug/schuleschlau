"""Private five-slot source-probe blueprint for verified mixed-number pages.

This pure projection does not authorize dispatch or publish a learning unit.
The caller must supply the pinned reservation and the actual learning-entry
slots, then bind and recheck this blueprint at the provider/worker boundaries.
"""

from copy import deepcopy

from .package_mixed_fraction_evidence import compile_evidence
from .package_prepared_graphics import _digest

REVISION = "package-mixed-fraction-source-probe-1"


def prepare(payload, slots, *, day_id, day_revision, source_revisions):
    """Keep the live allocation intact and reserve only unambiguous tasks."""
    if (not isinstance(slots, list) or len(slots) != 5
            or any(not isinstance(slot, dict) or set(slot) != {"id", "role"}
                   or not isinstance(slot["id"], str) or not slot["id"] for slot in slots)
            or [slot["role"] for slot in slots] != ["prior_check"] * 2 + ["practice"] * 3
            or len({slot["id"] for slot in slots}) != 5):
        return None
    proofs = compile_evidence(payload, day_id=day_id, day_revision=day_revision, source_revisions=source_revisions)
    if len(proofs) != 2:
        return None
    first, second = proofs
    d = first.denominator
    # Keep one denominator for this deliberately narrow pilot slice.
    if d != second.denominator:
        return None
    whole_text = "ein Ganzes" if first.whole == 1 else f"{first.whole} Ganze"
    spec = [
        (first, f"Ein Ganzes ist in {d} gleich große Teile geteilt. Wie viele dieser Teile ergeben ein Ganzes?",
         str(d), [], False),
        (first, f"Ein Bruch hat den Nenner {d}. Ist der Nenner oben oder unten im Bruch?",
         "unten", ["unter dem Bruchstrich"], False),
        *[(proof, f"Schreibe {proof.numerator}/{d} als gemischte Zahl.",
           f"{proof.whole} {proof.remainder}/{d}", [f"{proof.whole} + {proof.remainder}/{d}"], True) for proof in proofs],
        (first, f"Jetzt andersherum: Du hast {whole_text} und {first.remainder}/{d}. "
         f"Wie viele Teile der Größe 1/{d} sind das insgesamt?", str(first.numerator), [], False),
    ]
    rows = []
    for slot, (proof, prompt, answer, accepted, show_solution) in zip(slots, spec, strict=True):
        rows.append({"slot": deepcopy(slot), "proof_id": proof.proof_id,
                     "core": {"id": slot["id"], "type": "short", "prompt": prompt,
                              "options": [], "answer": answer, "accepted": accepted},
                     "solution": proof.presentation(solution=True) if show_solution else None})
    plan = {"revision": REVISION, "group_id": payload["selected_groups"][0]["id"],
            "package_plan_digest": payload["package_plan_digest"],
            "source": [first.material_id, first.material_revision, first.source_ref],
            "given": first.presentation(solution=False), "slots": rows}
    return {**plan, "digest": _digest(plan)}
