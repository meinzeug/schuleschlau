"""A queued reservation or scoped record is not a family entitlement."""
import pytest
from schulpilot import material_review as review
from schulpilot import worker
from schulpilot.db import DB, Child, Family, Job, Material, Membership, PrivatePilotGrant, Usage, now
from schulpilot.private_pilot_policy import current_scope
from sqlalchemy import select
from test_material_auto_review import first, pipeline, upload  # noqa: F401


@pytest.mark.parametrize("phase", ["first", "countercheck"])
@pytest.mark.parametrize("scoped", [False, True])
def test_queued_photo_cannot_send_when_ordinary_access_ends(pipeline, phase, scoped):  # noqa: F811
    page = upload(pipeline)
    if phase == "first":
        response = pipeline["api"].post(f"/api/materials/{page['id']}/extract",
                                         headers={"Idempotency-Key": "old-worker-access-ends"})
        assert response.status_code == 202
        job_id = response.json()["id"]
    else:
        first(pipeline, page)
        review.advance_one()
        with DB() as db:
            job_id = db.scalar(select(Job.id).where(Job.status == "queued"))
            assert job_id and db.get(Job, job_id).payload[review.KEY]
    before = len(pipeline["calls"])
    with DB.begin() as db:
        child = db.get(Child, pipeline["child"]["id"])
        db.get(Family, child.family_id).commerce_required = True
        if scoped:
            child.grade = 6
            owner = db.scalar(select(Membership).where(Membership.family_id == child.family_id,
                                                      Membership.permission == "owner"))
            stamp = int(now())
            db.add(PrivatePilotGrant(family_id=child.family_id, child_id=child.id, owner_user_id=owner.user_id,
                                     starts=stamp-10, ends=stamp+600, call_limit=2, budget_micros=100_000,
                                     decision_digest="a"*64))
        child_id, family_id = child.id, child.family_id
        material = db.get(Material, page["id"])
        revision = material.revision
        assert db.scalar(select(Usage).where(Usage.job_id == job_id))
    with DB() as db:
        purpose = {"first": "notebook_first_read", "countercheck": "notebook_countercheck"}[phase]
        assert (current_scope(db, family_id, child_id, purpose) is not None) is scoped
        assert worker.claim(db) == job_id
    worker.process(job_id)
    assert len(pipeline["calls"]) == before
    with DB() as db:
        assert db.get(Job, job_id).status == "failed"
        assert not db.get(Material, page["id"]).confirmed
        assert db.get(Material, page["id"]).revision == revision
        usage = db.scalar(select(Usage).where(Usage.job_id == job_id))
        assert usage.status == "failed_not_sent" and usage.cost_micros == 0
