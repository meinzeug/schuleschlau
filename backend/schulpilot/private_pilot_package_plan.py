"""Compile exactly one verified Math part before any coordinator mutation."""
from dataclasses import dataclass

from .db import Child, SchoolDay
from .material_review import VERSION, pipeline_ready, policy
from .package_partitions import build_plan
from .private_pilot_package_source import PackageSource, pending_package_source
from .school_day import pages


@dataclass(frozen=True)
class PackageSeed:
    source: PackageSource
    plan: dict

    def state_patch(self):
        return {"package_plan": self.plan, "package_config_revision": self.plan["config_revision"], "package_outputs": {}}

    def payload(self):
        part = self.plan["parts"][0]
        ref = {"id": self.source.material_id, "revision": self.source.revision}
        return {"material_id": self.source.material_id, "day_revision": self.plan["day_revision"],
                "sources": [ref], "groups": [part["group"]], "planning_fingerprint": self.plan["planning_fingerprint"],
                "package_partition": 0, "package_plan_digest": self.plan["digest"], "package_partition_sources": [ref]}


def pending_package_plan(db, expected):
    """Use only the current server plan. Does not authorize or stage a job."""
    if not isinstance(expected, PackageSource):
        return None
    with db.no_autoflush:
        if pending_package_source(db, expected.day_id) != expected:
            return None
        day = db.get(SchoolDay, expected.day_id, populate_existing=True)
        child = db.get(Child, expected.child_id, populate_existing=True)
        state = day.preparation
        origin = state["review_origin"]
        if (state.get("single_part_contract") is not True or type(origin.get("version")) is not int
                or origin["version"] != VERSION or type(origin.get("policy_revision")) is not int
                or policy(db) != {"mode": "automatic", "revision": origin["policy_revision"]}
                or not pipeline_ready(db, day, pages(db, day))):
            return None
        try:
            plan = build_plan(db, day, child)
        except (ValueError, KeyError, TypeError, IndexError):
            return None
        if plan["status"] != "ready" or len(plan["parts"]) != 1:
            return None
        part = plan["parts"][0]
        if (part["index"] != 0 or part["group"]["subject"] != "Mathematik"
                or part["group"]["material_ids"] != [expected.material_id]
                or part["sources"] != [{"id": expected.material_id, "revision": expected.revision}]):
            return None
        return PackageSeed(expected, plan)
