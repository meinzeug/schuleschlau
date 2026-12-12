"""Reproject a mixed-number package from the current database, not its receipt.

The owning worker/publication caller must hold the existing preparation locks.
The entry plan is rederived from the current child, source and reserved capability.
"""

from sqlalchemy import select

from .db import Child, LearningUnit
from .learning_entry import _specs, limit_partition_probes, with_learning_entry
from .package_mixed_fraction_receipt import ERROR, RECIPE_VERSION, prepare, recheck
from .package_partitions import check_plan
from .school_day import validate_package_sources
from .unit_fraction_compositions import RECIPE
from .visual_reference_models import VisualReference
from .visual_references import digest, with_visual_context


def _current(db, job, plan, *, queued=False):
    if (job.kind != "package" or job.status not in ({"queued"} if queued else {"running", "completed"})
            or type(job.payload.get("package_partition")) is not int or job.payload["package_partition"] != 0
            or job.payload.get("package_plan_digest") != plan.get("digest") or len(plan.get("parts", [])) != 1):
        raise ValueError(ERROR)
    day, source_pages = validate_package_sources(db, job)
    child = db.get(Child, job.child_id, populate_existing=True)
    [part] = plan["parts"]
    group = part["group"]
    groups = job.payload.get("groups")
    if (not child or child.id != day.child_id or not check_plan(db, day, child, plan)
            or len(source_pages) != 1 or group.get("subject") != "Mathematik"
            or not groups or len(groups) != 1 or groups[0].get("id") != group.get("id")
            or groups[0].get("material_ids") != group.get("material_ids")
            or group.get("material_ids") != [source_pages[0].id]):
        raise ValueError(ERROR)
    recipe = db.get(VisualReference, (RECIPE, RECIPE_VERSION), populate_existing=True)
    if (recipe is None or not isinstance(recipe.recipe, dict)
            or recipe.recipe.get("subjects") != ["Mathematik"] or recipe.recipe.get("kind") != "fraction"
            or recipe.recipe.get("scope") != "unit_composition_only" or digest(recipe.recipe) != recipe.digest):
        raise ValueError(ERROR)
    payload = with_visual_context(db, child, {"function": "package", "package_partition": 0,
        "package_plan_digest": plan["digest"], "selected_groups": [group]}, source_pages, groups=[group])
    authority = {"day_id": day.id, "day_revision": day.revision,
                 "source_revisions": {source_pages[0].id: source_pages[0].revision},
                 "reference_digest": recipe.digest, "question_count": part["question_count"],
                 "has_history": db.scalar(select(LearningUnit.id).where(LearningUnit.child_id == child.id).limit(1)) is not None}
    if job.payload.get("learning_entry_enabled"):
        projected = limit_partition_probes(with_learning_entry(db, child, payload, source_pages, groups=[group], enabled=True))
        authority["learning_entry"] = projected["learning_entry"]
    return payload, authority


def prepare_current(db, job, plan, *, expected_entry=None):
    payload, authority = _current(db, job, plan)
    if expected_entry is not None and expected_entry != authority.get("learning_entry"):
        raise ValueError(ERROR)
    return prepare(payload, **authority)


def recheck_current(db, job, plan, receipt):
    payload, authority = _current(db, job, plan)
    return recheck(receipt, payload, **authority)


def source_probe_current(db, job, plan, *, expected_entry=None, queued=False):
    """Project the only supported source-probe allocation from current DB state."""
    from .package_mixed_fraction_plan import prepare as prepare_probe
    from .package_prepared_graphics import _digest

    payload, authority = _current(db, job, plan, queued=queued)
    entry = authority.get("learning_entry")
    if expected_entry is not None and expected_entry != entry:
        raise ValueError(ERROR)
    units = (entry or {}).get("units", [])
    if len(units) != 1 or authority["question_count"] != 5:
        return None
    [unit] = units
    if (unit.get("group_id") != payload["selected_groups"][0]["id"]
            or unit.get("subject") != "Mathematik" or unit.get("entry_mode") != "source_probe"
            or unit.get("allocation_version") != 2 or unit.get("probes")):
        return None
    wire = prepare_probe(payload, _specs(unit, authority["question_count"]),
                         **{key: authority[key] for key in ("day_id", "day_revision", "source_revisions")})
    if wire is None:
        return None
    return {"wire": wire, "payload": payload, "authority": authority,
            "marker": {"wire_digest": wire["digest"], "recipe_digest": authority["reference_digest"],
                       "entry_digest": _digest(entry)}}
