"""One new contract for previously rejected, now supported mixed-number parts.

No retry starts here. The old jobs, charges and limit remain unchanged. The
ordinary explicit prepare action, access checks and new provider reservation
are still required. Other failures and already published parts are unchanged.
"""

from sqlalchemy import select

from .db import Job, ProviderConfig, Usage
from .package_mixed_fraction_evidence import compile_evidence
from .package_mixed_fraction_plan import REVISION as STRATEGY
from .package_prepared_graphics import _digest

KEY = "mixed_number_graphic_repair"


def distinguish(db, day, child, plan, sources, pages):
    """Mark only the exact old two-attempt format failure this release repairs."""
    if plan["status"] != "ready" or len(plan["parts"]) != 1 or len(sources) != 1 or len(pages) != 1:
        return plan
    [part], [source], [page] = plan["parts"], sources, pages
    group = part["group"]
    if (group["subject"] != "Mathematik" or part["question_count"] != 5
            or source["subject"] != "Mathematik" or not page.confirmed or page.synthetic
            or group["material_ids"] != [source["id"]] or not part["learning_entry_enabled"]):
        return plan
    visual = {"material_id": source["id"], "revision": source["revision"], "content": source["content"],
              "topic": source["topic"], "subject": source["subject"], "ref": "p1",
              "group_id": group["id"], "source_refs": source["source_refs"]}
    payload = {"selected_groups": [group], "visual_context": {"required": True, "sources": [visual]},
               "package_partition": 0, "package_plan_digest": plan["digest"]}
    proofs = compile_evidence(payload, day_id=day.id, day_revision=day.revision,
                              source_revisions={source["id"]: source["revision"]})
    if len(proofs) != 2 or proofs[0].denominator != proofs[1].denominator:
        return plan

    # Match the exact previously reserved digest, source and normal route.
    # A same-value fraction from another day/snapshot cannot reopen a plan.
    refs = part["sources"]
    prior = list(db.execute(select(Job, Usage).join(Usage, Usage.job_id == Job.id).where(
        Job.child_id == child.id, Job.kind == "package",
        Job.payload["package_plan_digest"].as_string() == plan["digest"],
    ).limit(3)))
    if len(prior) != 2 or len({job.id for job, _ in prior}) != 2 or any(
        job.status != "failed" or job.error_code != "invalid_output"
        or job.payload.get("school_day_id") != day.id
        or type(job.payload.get("package_partition")) is not int or job.payload["package_partition"] != 0
        or job.payload.get("sources") != refs or not job.payload.get("learning_entry_enabled")
        or usage.child_id != child.id or usage.provider != "openrouter" or usage.function != "package"
        or usage.config_revision != plan["config_revision"] or usage.status != "failed_billed"
        or usage.settlement_version != 1 or usage.cost_source not in ("reported", "generation")
        for job, usage in prior
    ):
        return plan
    config = db.get(ProviderConfig, 1)
    if config is None or config.provider != "openrouter" or config.revision != plan["config_revision"]:
        return plan
    from .learning_entry import with_learning_entry

    entry = with_learning_entry(db, child, payload, [page], groups=[group], enabled=True).get("learning_entry")
    units = (entry or {}).get("units", [])
    if len(units) != 1 or units[0].get("entry_mode") != "source_probe" or units[0].get("probes"):
        return plan
    marker = {"revision": STRATEGY, "legacy_plan": plan["digest"]}
    repaired = {**{k: v for k, v in plan.items() if k != "digest"}, KEY: marker}
    return {**repaired, "digest": _digest(repaired)}
