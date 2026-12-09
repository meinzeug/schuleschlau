"""Contract tests for a locally seeded entitlement, not an operator grant."""

import pytest
from conftest import HEADERS
from fastapi.testclient import TestClient
from schulpilot import commerce, material_review, pilot_trial_access, worker
from schulpilot.db import (
    DB,
    Attempt,
    Child,
    Family,
    FamilyTrial,
    Job,
    LearningUnit,
    Material,
    Usage,
    now,
)
from schulpilot.main import app
from schulpilot.source_lineage import learning_source
from sqlalchemy import select
from test_material_auto_review import pipeline as pipeline
from test_material_auto_review import upload


@pytest.mark.parametrize("after_dispatch", [False, True], ids=["before-dispatch", "after-dispatch"])
@pytest.mark.parametrize("end_kind", ["expiry", "operator_stop"])
def test_expiring_scoped_trial_never_unlocks_an_unfinished_photo(pipeline, monkeypatch, after_dispatch, end_kind):
    child_id = pipeline["child"]["id"]
    clock = [int(now())]
    expiry = clock[0] + 60
    starts = expiry - 30 * commerce.DAY
    monkeypatch.setattr(commerce, "now", lambda: clock[0])
    monkeypatch.setattr(pilot_trial_access, "now", lambda: clock[0])
    with DB.begin() as db:
        family_id = db.get(Child, child_id).family_id
        family = db.get(Family, family_id)
        family.commerce_required = True
        assert db.get(FamilyTrial, family_id) is None
        db.add(FamilyTrial(family_id=family_id, owner_user_id=pipeline["parent"]["id"],
                           starts=starts, ends=expiry,
                           child_limit=1, call_limit=2, budget_micros=1_000_000,
                           version=pilot_trial_access.VERSION if end_kind == "operator_stop" else "verified-family-trial-1"))

    def end_access():
        if end_kind == "expiry":
            clock[0] = expiry
        else:
            with DB.begin() as db:
                pilot_trial_access.stop(db, family_id, expected_start=starts)

    with TestClient(app, headers=HEADERS) as kid:
        login = kid.post("/api/auth/login", json={"username": "test-child", "password": "secure-child-pass-123"})
        assert login.status_code == 200
        kid.headers["Authorization"] = "Bearer " + login.json()["token"]
        page = upload({**pipeline, "api": kid})
        response = kid.post(f"/api/materials/{page['id']}/extract", headers={"Idempotency-Key": "local-pilot-expiry"})
        assert response.status_code == 202, response.text
        first = response.json()["id"]
        with DB() as db:
            assert worker.claim(db) == first
        worker.process(first)
        material_review.advance_one()
        with DB() as db:
            second = worker.claim(db)
            assert second and second != first
            assert db.get(Job, second).payload[material_review.KEY]["first_job_id"] == first
        if after_dispatch:
            transport = material_review.request_provider

            def expires_during_countercheck(*args, **kwargs):
                result = transport(*args, **kwargs)
                end_access()
                return result

            monkeypatch.setattr(material_review, "request_provider", expires_during_countercheck)
        else:
            end_access()
        worker.process(second)
        material_review.advance_one()
        with DB() as db:
            kept = db.get(Material, page["id"])
            assert not kept.confirmed and not learning_source(db, kept)["content"]
            assert db.get(Job, first).status == "completed"
            assert db.get(Job, second).status == "failed"
            assert set(db.scalars(select(Job.id))) == {first, second}
            used = db.scalar(select(Usage).where(Usage.job_id == second))
            assert used.cost_micros == (17 if after_dispatch else 0)
            assert used.cost_source == ("reported" if after_dispatch else "cancelled")
            assert not list(db.scalars(select(LearningUnit)))
            assert not list(db.scalars(select(Attempt)))
        assert len(pipeline["calls"]) == (2 if after_dispatch else 1)
        # Entitlement is not data ownership or session revocation.
        saved = kid.get(f"/api/materials/{page['id']}")
        assert saved.status_code == 200 and saved.json()["id"] == page["id"]
