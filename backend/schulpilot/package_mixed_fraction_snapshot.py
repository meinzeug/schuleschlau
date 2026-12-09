"""Private source-bound visualizations for the mixed-number package paths."""

from .package_mixed_fraction_authority import _current, source_probe_current
from .package_mixed_fraction_receipt import RECIPE_VERSION, recheck
from .unit_fraction_compositions import RECIPE
from .visual_references import _hydrate, digest, guard_context, source_binding


def checked_snapshot(db, job, plan, receipt):
    """Expose the exact sidecar for callers that do not publish the unit."""
    return checked_publication(db, job, plan, receipt)[0]


def checked_publication(db, job, plan, receipt):
    """Call before saving a unit, in the same locked publication transaction."""
    payload, authority = _current(db, job, plan)
    output, _ = recheck(receipt, payload, **authority)
    return _snapshot(db, job, output, payload, authority)


SOURCE_PROBE = "mixed_fraction_source_probe"


def checked_source_probe(db, job, plan, marker, output):
    """Rebuild exact tasks and graphics under the current publication lock."""
    from .package_mixed_fraction_wire import INVALID
    from .package_mixed_fraction_wire import recheck as check_wire
    from .package_prepared_graphics import _digest

    current = source_probe_current(db, job, plan)
    if current is None or not isinstance(marker, dict) or _digest(marker) != _digest(current["marker"]):
        raise ValueError(INVALID)
    check_wire(current["wire"], output)
    return _snapshot(db, job, output, current["payload"], current["authority"])


def _snapshot(db, job, output, payload, authority):
    [unit] = output["units"]
    context = payload["visual_context"]
    [source] = context["sources"]
    guard_context(db, job.child_id, context)
    context = {**context, "references": [*context["references"], {
        "id": RECIPE, "version": RECIPE_VERSION, "subject": "Mathematik", "kind": "fraction",
        "digest": authority["reference_digest"],
    }]}
    intro = _hydrate(unit["explanation_steps"], context)
    by_question = {q["id"]: _hydrate(q["explanation_steps"] or [], context) for q in unit["questions"]}
    steps = [*intro, *(step for values in by_question.values() for step in values)]
    snapshot = {"source_signature": digest([[source["material_id"], source["revision"], source["content"]]]),
            "status": "ready", "reason": None, "steps": intro, "question_steps": by_question,
            "source_bindings": [source_binding(source, question_source_bound=True)],
            "receipts": [{"reference": step["reference"], "source_refs": step["source_refs"]} for step in steps]}
    entry = authority.get("learning_entry")
    return snapshot, {"learning_entry": entry} if entry else {}
