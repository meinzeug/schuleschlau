"""Private handoff from a dedicated circuit generator to package publication."""
from copy import deepcopy

from .physics_circuit_entry_plan import ERROR, checked_partition

KEY = "circuit_entry_local"


def prepare(db, child, saved, payload, previous_prompts, plan):
    # The proof currently covers only a single first-part package. Never
    # interfere with earlier saved parts or change anyone's configured count.
    if len(plan.get("parts", [])) != 1 or payload.get("package_partition") != 0:
        raise ValueError(ERROR)
    data, proof = checked_partition(db, child, saved, payload, previous_prompts, plan)
    entry = deepcopy(payload["learning_entry"])
    if KEY in entry:
        raise ValueError(ERROR)
    entry[KEY] = {"plan": deepcopy(saved), "proof": proof}
    return data, {"learning_entry": entry, "visual_context": deepcopy(payload["visual_context"])}


def recheck(db, child, receipt, plan):
    """Independently rederive the private and output halves of a staged receipt."""
    entry = receipt.get("context", {}).get("learning_entry", {})
    marker = entry.get(KEY)
    if not isinstance(marker, dict) or set(marker) != {"plan", "proof"}:
        raise ValueError(ERROR)
    context = receipt["context"]
    payload = {"function": "package", "package_partition": receipt.get("index"), "package_plan_digest": plan.get("digest"),
        "selected_groups": [receipt.get("group")], "visual_context": context.get("visual_context"),
        "learning_entry": {key: value for key, value in entry.items() if key != KEY}}
    expected, expected_context = prepare(db, child, marker["plan"], payload, [], plan)
    if receipt.get("output") != expected or context != expected_context:
        raise ValueError(ERROR)
    return payload, deepcopy(marker)
