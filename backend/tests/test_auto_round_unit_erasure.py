"""A consciously erased round is not regenerated and must not strand others."""
import copy

import pytest
from schulpilot import school_preparation
from schulpilot.db import DB, Job, LearningUnit, SchoolDay, Usage
from sqlalchemy import func, select
from test_study_path import arm_automatic_rounds, finish

pytest_plugins = ["test_study_path"]


@pytest.mark.parametrize("advance_cursor", [False, True])
def test_deleting_completed_round_preserves_remaining_queue(study, stage_transport, advance_cursor):
    arm_automatic_rounds(study)
    assert school_preparation.advance_auto_rounds(study["day_id"])
    finish()
    if advance_cursor:
        assert school_preparation.advance_auto_rounds(study["day_id"])
    with DB() as db:
        day = db.get(SchoolDay, study["day_id"])
        auto = copy.deepcopy(day.preparation["auto_rounds"])
        assert auto["position"] == int(advance_cursor) and len(auto["blocks"]) > 1
        block = next(b for b in day.learning_plan["blocks"] if b["id"] == auto["blocks"][0])
        erased_id, erased_block = block["unit_id"], block["id"]
        assert db.get(LearningUnit, erased_id)
        before = tuple(db.scalar(select(func.count()).select_from(model)) for model in (Job, Usage))
    client = study["client"]
    preview = client.post(f"/api/units/{erased_id}/delete-preview", json={})
    assert preview.status_code == 200, preview.text
    deleted = client.post(f"/api/units/{erased_id}/delete", json={"selection_token": preview.json()["selection_token"]})
    assert deleted.status_code == 200, deleted.text
    with DB() as db:
        day = db.get(SchoolDay, study["day_id"])
        auto = day.preparation["auto_rounds"]
        assert erased_block not in auto["blocks"]
        assert auto["position"] == 0 and auto["status"] == "pending"
        assert day.preparation["day_revision"] == day.revision
        assert db.get(LearningUnit, erased_id) is None
        assert tuple(db.scalar(select(func.count()).select_from(model)) for model in (Job, Usage)) == before
    assert school_preparation.advance_auto_rounds(study["day_id"])
    with DB() as db:
        day = db.get(SchoolDay, study["day_id"])
        assert day.preparation["auto_rounds"]["status"] == "pending"
        assert erased_block not in day.preparation["auto_rounds"]["blocks"]
        assert db.get(LearningUnit, erased_id) is None
        assert tuple(db.scalar(select(func.count()).select_from(model)) for model in (Job, Usage)) == (before[0] + 1, before[1] + 1)


@pytest.mark.parametrize("changed", ["source", "blocked", "planning"])
def test_deletion_never_revives_a_stale_or_blocked_preparation(study, stage_transport, changed):
    from schulpilot.db import Child, Material

    arm_automatic_rounds(study)
    assert school_preparation.advance_auto_rounds(study["day_id"])
    finish()
    with DB.begin() as db:
        day = db.get(SchoolDay, study["day_id"])
        auto = day.preparation["auto_rounds"]
        block = next(b for b in day.learning_plan["blocks"] if b["id"] == auto["blocks"][0])
        erased_id, erased_block = block["unit_id"], block["id"]
        if changed == "source":
            db.get(Material, study["materials"][0]).revision += 1
        elif changed == "planning":
            db.get(Child, study["child"]["id"]).grade += 1
        else:
            preparation = copy.deepcopy(day.preparation)
            preparation["auto_rounds"]["status"] = "blocked"
            day.preparation = preparation
        before = tuple(db.scalar(select(func.count()).select_from(model)) for model in (Job, Usage))
    client = study["client"]
    preview = client.post(f"/api/units/{erased_id}/delete-preview", json={})
    assert preview.status_code == 200
    assert client.post(f"/api/units/{erased_id}/delete", json={"selection_token": preview.json()["selection_token"]}).status_code == 200
    with DB() as db:
        day = db.get(SchoolDay, study["day_id"])
        assert erased_block in day.preparation["auto_rounds"]["blocks"]
        assert day.preparation["day_revision"] != day.revision
        assert db.get(LearningUnit, erased_id) is None
    school_preparation.advance_auto_rounds(study["day_id"])
    with DB() as db:
        assert db.get(SchoolDay, study["day_id"]).preparation["auto_rounds"]["status"] == "blocked"
        assert tuple(db.scalar(select(func.count()).select_from(model)) for model in (Job, Usage)) == before


def test_restore_erasure_does_not_resume_automatic_queue(study, stage_transport):
    from schulpilot import unit_erasure
    from schulpilot.db import Child

    arm_automatic_rounds(study)
    assert school_preparation.advance_auto_rounds(study["day_id"])
    finish()
    with DB.begin() as db:
        day = db.get(SchoolDay, study["day_id"])
        auto = day.preparation["auto_rounds"]
        block = next(b for b in day.learning_plan["blocks"] if b["id"] == auto["blocks"][0])
        erased_id, erased_block = block["unit_id"], block["id"]
        assert unit_erasure.remove(db, db.get(Child, study["child"]["id"]), [erased_id], journal=False) == 1
    with DB() as db:
        day = db.get(SchoolDay, study["day_id"])
        assert erased_block in day.preparation["auto_rounds"]["blocks"]
        assert day.preparation["day_revision"] != day.revision


def test_active_next_stage_prevents_erasure_and_keeps_current_plan(study, stage_transport):
    arm_automatic_rounds(study)
    assert school_preparation.advance_auto_rounds(study["day_id"])
    finish()
    assert school_preparation.advance_auto_rounds(study["day_id"])
    assert school_preparation.advance_auto_rounds(study["day_id"])
    with DB() as db:
        day = db.get(SchoolDay, study["day_id"])
        plan = copy.deepcopy(day.learning_plan)
        saved = next(block["unit_id"] for block in plan["blocks"] if block.get("unit_id"))
        before = tuple(db.scalar(select(func.count()).select_from(model)) for model in (Job, Usage))
    response = study["client"].post(f"/api/units/{saved}/delete-preview", json={})
    assert response.status_code == 409
    with DB() as db:
        assert db.get(LearningUnit, saved) is not None
        assert db.get(SchoolDay, study["day_id"]).learning_plan == plan
        assert tuple(db.scalar(select(func.count()).select_from(model)) for model in (Job, Usage)) == before


def test_removing_last_pending_saved_round_finishes_queue_without_new_job(study, stage_transport):
    arm_automatic_rounds(study)
    assert school_preparation.advance_auto_rounds(study["day_id"])
    finish()
    with DB.begin() as db:
        day = db.get(SchoolDay, study["day_id"])
        preparation = copy.deepcopy(day.preparation)
        auto = preparation["auto_rounds"]
        auto["blocks"] = auto["blocks"][:1]
        day.preparation = preparation
        block = next(b for b in day.learning_plan["blocks"] if b["id"] == auto["blocks"][0])
        erased_id = block["unit_id"]
        before = tuple(db.scalar(select(func.count()).select_from(model)) for model in (Job, Usage))
    client = study["client"]
    preview = client.post(f"/api/units/{erased_id}/delete-preview", json={})
    assert preview.status_code == 200
    assert client.post(f"/api/units/{erased_id}/delete", json={"selection_token": preview.json()["selection_token"]}).status_code == 200
    assert not school_preparation.advance_auto_rounds(study["day_id"])
    with DB() as db:
        auto = db.get(SchoolDay, study["day_id"]).preparation["auto_rounds"]
        assert auto["status"] == "complete" and auto["blocks"] == [] and auto["position"] == 0
        assert db.get(LearningUnit, erased_id) is None
        assert tuple(db.scalar(select(func.count()).select_from(model)) for model in (Job, Usage)) == before


def test_parent_deletion_does_not_restore_revoked_original_authority(api, study, stage_transport):
    from schulpilot.db import Session

    arm_automatic_rounds(study)
    assert school_preparation.advance_auto_rounds(study["day_id"])
    finish()
    with DB.begin() as db:
        day = db.get(SchoolDay, study["day_id"])
        auto = day.preparation["auto_rounds"]
        block = next(b for b in day.learning_plan["blocks"] if b["id"] == auto["blocks"][0])
        erased_id = block["unit_id"]
        db.get(Session, day.preparation["session_id"]).revoked = True
        before = tuple(db.scalar(select(func.count()).select_from(model)) for model in (Job, Usage))
    preview = api.post(f"/api/units/{erased_id}/delete-preview", json={})
    assert preview.status_code == 200
    assert api.post(f"/api/units/{erased_id}/delete", json={"selection_token": preview.json()["selection_token"]}).status_code == 200
    school_preparation.advance_auto_rounds(study["day_id"])
    with DB() as db:
        assert db.get(SchoolDay, study["day_id"]).preparation["auto_rounds"]["status"] == "blocked"
        assert tuple(db.scalar(select(func.count()).select_from(model)) for model in (Job, Usage)) == before
