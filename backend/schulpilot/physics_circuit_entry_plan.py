"""Staged two-question entry from one confirmed simple-circuit page."""
import re

from .package_prepared_circuit import REFERENCE, bases, validate
from .package_prepared_graphics import _digest
from .physics_circuit_followup_plan import ENTRY_PROMPTS, _literal
from .schemas import PackageOutput, UnitOutput
from .subject_content import Graphic

REVISION = "circuit-entry-local-1"
ERROR = "Der Stromkreis-Einstieg ist nicht mehr durch die aktuelle Seite belegt."
_COMPONENTS = ("Batterie, Lampe und Leitungen", "Batterie und Lampe ohne Leitungen", "Lampe und Leitungen ohne Batterie")
_STATE = ("Bei offenem Stromkreis", "Bei geschlossenem Stromkreis", "In jedem Zustand")


def entry_plan(payload, previous_prompts):
    """Offer exactly two entry tasks only for a new, single-source package."""
    groups = payload.get("selected_groups") or []
    context = payload.get("visual_context") or {}
    contract = payload.get("learning_entry") or {}
    plans = contract.get("units") or []
    if (type(payload.get("package_partition")) is not int or payload["package_partition"] < 0
            or previous_prompts != [] or len(groups) != 1 or len(plans) != 1 or not context.get("required")
            or any(payload.get(key) for key in ("review", "homework_practice", "exam_preparation", "exam_review_practice"))):
        return None
    group, entry = groups[0], plans[0]
    group_id = group.get("id")
    count = group.get("round_question_count", 2)
    prefix = entry.get("prefix")
    if (not isinstance(group_id, str) or not re.fullmatch(r"g[1-9][0-9]?", group_id)
            or group.get("subject") != "Physik"
            or type(count) is not int or count != 2 or entry.get("group_id") != group_id
            or entry.get("subject") != "Physik" or entry.get("allocation_version") != 2
            or entry.get("entry_mode") != "source_probe" or entry.get("probes")
            or not isinstance(prefix, str) or not re.fullmatch(r"[a-z0-9_]{1,24}", prefix)):
        return None
    references = [row for row in context.get("references", []) if row.get("id") == REFERENCE]
    sources = context.get("sources") or []
    if len(references) != 1 or len(sources) != 1:
        return None
    ref, source = references[0], sources[0]
    content, material, revision = source.get("content"), source.get("material_id"), source.get("revision")
    if (ref.get("subject") != "Physik" or type(ref.get("version")) is not int or ref["version"] < 1
            or not isinstance(ref.get("digest"), str) or not re.fullmatch(r"[a-f0-9]{64}", ref["digest"])
            or source.get("subject") != "Physik" or source.get("group_id") != group_id or source.get("source_type")
            or not isinstance(content, str) or not isinstance(material, str) or not material
            or type(revision) is not int or revision < 1
            or not isinstance(source.get("ref"), str) or not source["ref"]):
        return None
    bindings = entry.get("source_refs")
    if (not isinstance(bindings, list) or len(bindings) != 1 or bindings != contract.get("source_refs")
            or not isinstance(bindings[0], dict) or bindings[0].get("material_id") != material
            or bindings[0].get("revision") != revision or not isinstance(bindings[0].get("source_digest"), str)
            or not re.fullmatch(r"[a-f0-9]{64}", bindings[0]["source_digest"])):
        return None
    anchor = next((base["source_excerpt"] for base in bases(content) if _literal(content, base["source_excerpt"])), None)
    if anchor is None:
        return None
    components, state, _ = [s.strip() + "." for s in anchor.rstrip(".").split(".")]
    tasks = [
        {"id": f"prior_{prefix}_1", "role": "prior_check", "type": "choice",
         "prompt": ENTRY_PROMPTS[0], "options": list(_COMPONENTS), "answer": _COMPONENTS[0],
         "accepted": [], "hints": ["Lies im Heft den Satz, der die Bauteile aufzählt."], "source_excerpt": components},
        {"id": f"main_{prefix}_1", "role": "practice", "type": "choice",
         "prompt": ENTRY_PROMPTS[1], "options": list(_STATE), "answer": _STATE[1],
         "accepted": [], "hints": ["Vergleiche die beiden Zustände mit dem Heftsatz über die Lampe."],
         "source_excerpt": state},
    ]
    return {"revision": REVISION, "source_ref": source["ref"], "source_material_id": material,
            "source_revision": revision, "source_digest": _digest(content), "group_id": group_id,
            "entry_source_digest": bindings[0]["source_digest"], "base_excerpt": anchor,
            "reference": {key: ref[key] for key in ("id", "version", "digest")}, "tasks": tasks}


def render_entry(saved, payload, previous_prompts):
    expected = entry_plan(payload, previous_prompts)
    if expected is None or saved != expected:
        raise ValueError(ERROR)
    fields = ("id", "type", "prompt", "options", "answer", "accepted", "hints")
    return UnitOutput.model_validate({
        "subject": "Physik", "topic": "Stromkreis",
        "explanation": "Vergleiche beide Fragen mit dem Beispiel für einen einfachen Stromkreis in deinem Heft.",
        "questions": [{**{key: task[key] for key in fields}, "explanation": task["source_excerpt"]}
                      for task in expected["tasks"]],
    }).model_dump(mode="json")

def closed_lamp_solution(saved, payload, previous_prompts, question):
    """Build the exact second question's private closed-state evidence."""
    data = render_entry(saved, payload, previous_prompts)
    expected = data["questions"][1]
    core = ("id", "type", "prompt", "answer", "options", "accepted", "hints", "explanation")
    if not isinstance(question, dict) or any(question.get(key) != expected[key] for key in core):
        raise ValueError(ERROR)
    anchor = saved["base_excerpt"]
    base = next((base for base in bases(anchor)
                 if base["variant"] == "closed" and base["source_excerpt"] == anchor), None)
    if base is None:
        raise ValueError(ERROR)
    graphic = Graphic.model_validate({**base, "disclosure": "solution"})
    validate(graphic, [payload["visual_context"]["sources"][0]["content"]])
    return {"question_id": expected["id"], "source_ref": saved["source_ref"],
            "reference": dict(saved["reference"]), "block": graphic.model_dump(mode="json")}


def check_closed_lamp_solution(saved, payload, previous_prompts, question, proof):
    """Validate persisted evidence by rederiving its complete expected shape."""
    expected = closed_lamp_solution(saved, payload, previous_prompts, question)
    if proof != expected:
        raise ValueError(ERROR)

def bind_partition(saved, payload, previous_prompts, partition_plan):
    """Render a schema-checked candidate for the exact reserved first part.

    The caller must still check live source state and graphic disclosures
    before storing it. This function neither activates nor publishes a part.
    """
    from .package_partitions import _checked_plan

    try:
        _checked_plan(partition_plan)
    except (ValueError, KeyError, TypeError):
        raise ValueError(ERROR) from None
    unit = render_entry(saved, payload, previous_prompts)
    index = payload["package_partition"]
    if payload.get("package_plan_digest") != partition_plan["digest"] or index >= len(partition_plan["parts"]):
        raise ValueError(ERROR)
    part = partition_plan["parts"][index]
    group = part["group"]
    source = payload["visual_context"]["sources"][0]
    if (part["index"] != index or part["learning_entry_enabled"] is not True
            or group["id"] != saved["group_id"] or group["subject"] != "Physik"
            or part["sources"] != [{"id": saved["source_material_id"], "revision": saved["source_revision"]}]
            or part["source_chars"] != len(source["content"])
            or part["question_count"] != len(unit["questions"])):
        raise ValueError(ERROR)
    return PackageOutput.model_validate({"units": [{**unit, "group_id": group["id"]}]}).model_dump(mode="json")


def checked_partition(db, child, saved, payload, previous_prompts, partition_plan):
    """Recheck server-owned inputs before storing/rendering any private proof.

    The caller owns the child lock and still has to recheck the school-day
    reservation. Return plain package data and a separate private proof.
    """
    from sqlalchemy import select

    from .db import LearningUnit, Material
    from .learning_entry import guard_entry_context
    from .visual_references import guard_context

    if (child is None or child.id != partition_plan.get("child_id")
            or any(unit.questions for unit in db.scalars(select(LearningUnit).where(LearningUnit.child_id == child.id)))):
        raise ValueError(ERROR)
    data = bind_partition(saved, payload, previous_prompts, partition_plan)
    page = db.get(Material, saved["source_material_id"], populate_existing=True)
    guard_context(db, child.id, payload["visual_context"])
    guard_entry_context(db, child, payload, [page])
    guard_recipe(db, saved["reference"])
    return data, closed_lamp_solution(saved, payload, previous_prompts, data["units"][0]["questions"][1])


def guard_recipe(db, ref):
    from .visual_reference_models import VisualReference
    from .visual_references import digest

    stored = db.get(VisualReference, (ref["id"], ref["version"]), populate_existing=True)
    if stored is None or ref["digest"] != stored.digest or digest(stored.recipe) != stored.digest:
        raise ValueError(ERROR)
