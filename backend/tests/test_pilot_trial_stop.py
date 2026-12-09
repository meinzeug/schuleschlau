"""Private pilot stop primitive: isolated fixtures, no real grant or AI."""
import pytest
from fastapi import HTTPException
from schulpilot import commerce, pilot_trial_access
from schulpilot.db import (
    DB,
    Audit,
    Family,
    FamilyTrial,
    Material,
    PilotTrialStop,
    now,
)
from sqlalchemy import select
from test_vocabulary import child_login


def seed(family_id, owner, start, *, version=pilot_trial_access.VERSION):
    with DB.begin() as db:
        db.get(Family, family_id).commerce_required = True
        db.add(FamilyTrial(family_id=family_id, owner_user_id=owner, starts=start,
                           ends=start + 30 * commerce.DAY, child_limit=1,
                           call_limit=8, budget_micros=1_000_000, version=version))


def test_early_stop_is_audited_once_and_preserves_owned_material(api, household, monkeypatch):
    parent, child = household
    family_id = parent["families"][0]["id"]
    stamp = int(now())
    start = stamp - 60
    seed(family_id, parent["id"], start)
    monkeypatch.setattr(pilot_trial_access, "now", lambda: stamp)
    monkeypatch.setattr(commerce, "now", lambda: stamp)
    with DB.begin() as db:
        other = Family(name="Zweiter künstlicher Testhaushalt")
        db.add(other)
        db.flush()
        other_id = other.id
        row = Material(child_id=child["id"], title="Künstliche Heftseite",
                       subject="Mathematik", purpose="notebook", synthetic=False)
        db.add(row)
        db.flush()
        saved_id = row.id
    seed(other_id, parent["id"], start)
    with DB() as independent:
        family = independent.get(Family, family_id)
        assert commerce.usage_terms(independent, family, enforce=True) == (
            f"{family_id}:trial", 8, 1_000_000)
        independent.rollback()
        with DB.begin() as db:
            assert pilot_trial_access.stop(db, family_id, expected_start=start) == {
                "stopped_at": stamp, "already_stopped": False}
        with DB.begin() as db:
            assert pilot_trial_access.stop(db, family_id, expected_start=start) == {
                "stopped_at": stamp, "already_stopped": True}
        family = independent.get(Family, family_id)
        with pytest.raises(HTTPException) as error:
            commerce.usage_terms(independent, family, enforce=True)
        assert error.value.status_code == 403
        access = commerce.access(independent, family)
        assert access["state"] == "trial_expired" and access["trial"]["stopped_early"]
        assert access["trial"]["ends"] == stamp
        assert access["trial"]["scheduled_end"] == start + 30 * commerce.DAY
        assert commerce.usage_terms(independent, independent.get(Family, other_id), enforce=True) == (
            f"{other_id}:trial", 8, 1_000_000)
        assert not independent.get(PilotTrialStop, other_id)
        original = independent.get(FamilyTrial, family_id)
        assert (original.starts, original.ends, original.call_limit, original.budget_micros) == (
            start, start + 30 * commerce.DAY, 8, 1_000_000)
        markers = list(independent.scalars(select(Audit).where(Audit.action == "trial.private_pilot_stopped")))
        assert len(markers) == 1 and markers[0].target == family_id
    child_login(api)
    response = api.get(f"/api/materials/{saved_id}")
    assert response.status_code == 200 and response.json()["id"] == saved_id


@pytest.mark.parametrize("kind", ["wrong_start", "standard_trial", "artificial_qa"])
def test_stop_refuses_unmatched_and_unrelated_trials(household, kind):
    from schulpilot.private_qa_access import VERSION as QA_VERSION

    parent, _ = household
    family_id = parent["families"][0]["id"]
    start = int(now()) - 60
    version = {"wrong_start": pilot_trial_access.VERSION, "standard_trial": "verified-family-trial-1",
               "artificial_qa": QA_VERSION}[kind]
    seed(family_id, parent["id"], start, version=version)
    with pytest.raises(ValueError), DB.begin() as db:
        pilot_trial_access.stop(db, family_id, expected_start=start + (kind == "wrong_start"))
    with DB() as db:
        assert db.get(PilotTrialStop, family_id) is None
        assert commerce.usage_terms(db, db.get(Family, family_id), enforce=True)[1:] == (8, 1_000_000)
