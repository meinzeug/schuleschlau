"""Canonical local mixed-number partition with its reserved entry contract."""

import re
from hashlib import sha256

from .package_mixed_fraction_evidence import REVISION, compile_evidence
from .package_prepared_graphics import _digest
from .schemas import PackageOutput
from .unit_fraction_compositions import RECIPE

ERROR = "Der belegte Einstieg für gemischte Zahlen ist nicht verfügbar."
RECIPE_VERSION = 2


def prepare(payload, *, day_id, day_revision, source_revisions, reference_digest, question_count, has_history,
            learning_entry=None):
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
    if learning_entry is not None:
        questions = _respect_entry(learning_entry, group, questions, proofs)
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
    if learning_entry is not None:
        from .learning_entry import validate_entry_output

        validate_entry_output({"learning_entry": learning_entry}, output)
    return output, marker


def _respect_entry(entry, group, questions, proofs):
    from .learning_entry import CORE, _specs

    units = entry.get("units", [])
    if len(units) != 1:
        raise ValueError(ERROR)
    plan = units[0]
    if (plan.get("group_id") != group or plan.get("subject") != "Mathematik"
            or plan.get("allocation_version") != 2
            or plan.get("entry_mode") not in ("prerequisite_probe", "source_probe")):
        raise ValueError(ERROR)
    if plan["entry_mode"] == "source_probe" and plan.get("probes") != []:
        raise ValueError(ERROR)
    prior, practice = _specs(plan, 2)
    if plan["entry_mode"] == "source_probe":
        # The mobile contract needs a short source-based prerequisite. Use
        # only the denominator of the first proven equation and keep the
        # second verified equation as the application task.
        n, d = proofs[0].numerator, proofs[0].denominator
        check = {"id": prior["id"], "type": "short",
                 "prompt": f"Im Beispiel {n}/{d}: Schreibe ein Ganzes als Bruch mit demselben Nenner.",
                 "options": [], "answer": f"{d}/{d}", "accepted": [],
                 "hints": ["Bei einem ganzen Stück sind alle gleich großen Teile dabei."],
                 "explanation": f"Ein Ganzes enthält alle {d} Teile. Deshalb lautet der Bruch {d}/{d}."}
        return [check, {**questions[1], "id": practice["id"]}]
    if (prior.get("role") != "prior_check" or prior.get("reference_id") != "math.fractions.meaning"
            or prior.get("type") != "short" or practice.get("type") is not None
            or practice.get("role") != "practice" or prior.get("options") or prior.get("accepted")
            or not re.fullmatch(r"[1-9][0-9]*/[1-9][0-9]*", prior.get("answer", ""))):
        raise ValueError(ERROR)
    numerator, denominator = prior["answer"].split("/")
    check = {**{key: prior[key] for key in CORE},
             "hints": ["Schreibe die ausgewählten Teile über die Anzahl aller gleich großen Teile."],
             "explanation": (f"{numerator} Teile sind ausgewählt. Ein Ganzes hat {denominator} gleich große Teile. "
                             f"Der Bruch lautet {prior['answer']}.")}
    return [check, {**questions[0], "id": practice["id"]}]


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
