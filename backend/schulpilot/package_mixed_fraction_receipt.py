"""Canonical local mixed-number partition. No worker/publication wiring yet."""

import re
from hashlib import sha256

from .package_mixed_fraction_evidence import REVISION, compile_evidence
from .package_prepared_graphics import _digest
from .schemas import PackageOutput
from .unit_fraction_compositions import RECIPE

ERROR = "Der belegte Einstieg für gemischte Zahlen ist nicht verfügbar."
RECIPE_VERSION = 2


def prepare(payload, *, day_id, day_revision, source_revisions, reference_digest, question_count, has_history):
    """Build only a fresh two-question partition from the trusted source projection."""
    if (has_history is not False or type(question_count) is not int or question_count != 2
            or not isinstance(reference_digest, str) or not re.fullmatch(r"[a-f0-9]{64}", reference_digest)):
        raise ValueError(ERROR)
    proofs = compile_evidence(payload, day_id=day_id, day_revision=day_revision, source_revisions=source_revisions)
    if len(proofs) != 2:
        raise ValueError(ERROR)
    group = payload["selected_groups"][0]["id"]
    introduction = "Bündele jeweils so viele Teile zu einem Ganzen, wie der Nenner angibt."
    questions = []
    for proof in proofs:
        n, d, q, r = proof.numerator, proof.denominator, proof.whole, proof.remainder
        explanation = f"{n} geteilt durch {d} ergibt {q} Rest {r}. Schreibe den Rest über den Nenner {d}."
        questions.append({
            "id": proof.proof_id, "type": "short", "prompt": f"Schreibe {n}/{d} als gemischte Zahl.",
            "options": [], "answer": f"{q} {r}/{d}", "accepted": [f"{q} + {r}/{d}"],
            "hints": ["Wie viele vollständige Gruppen kannst du bilden?"], "explanation": explanation,
            "explanation_steps": [_step(proof, explanation, solution=True)],
        })
    output = PackageOutput.model_validate({"units": [{
        "group_id": group, "subject": "Mathematik", "topic": "Unechte Brüche als gemischte Zahlen",
        "explanation": introduction, "explanation_steps": [_step(proofs[0], introduction, solution=False)],
        "questions": questions,
    }]}).model_dump(mode="json")
    marker = {"revision": REVISION, "recipe_digest": reference_digest,
              "proof_ids": [proof.proof_id for proof in proofs],
              "plan_digest": payload["package_plan_digest"],
              "source": [proofs[0].material_id, proofs[0].material_revision],
              "group_id": group, "day_revision": day_revision,
              "day_digest": sha256(day_id.encode()).hexdigest()}
    return output, marker


def _step(proof, text, *, solution):
    return {"id": proof.proof_id, "text": text, "competence_id": None,
            "disclosure": "solution" if solution else "given",
            "reference": {"id": RECIPE, "version": RECIPE_VERSION},
            "source_refs": [proof.source_ref], "presentation": proof.presentation(solution=solution)}


def recheck(receipt, payload, **authority):
    """Rebuild from current trusted authority; never accept receipt-provided authority."""
    output, marker = prepare(payload, **authority)
    try:
        if _digest(receipt) != _digest({"output": output, "marker": marker}):
            raise ValueError(ERROR)
    except (TypeError, ValueError):
        raise ValueError(ERROR) from None
    return output, marker
