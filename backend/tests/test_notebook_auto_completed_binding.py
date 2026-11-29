"""Synthetic scheduler checks: completed means a saved, matching round."""

import pytest
from conftest import create_child
from schulpilot import notebook_auto
from schulpilot.db import DB, Attempt, Job, LearningUnit, Material, UnitSource, Usage
from schulpilot.notebook_auto_models import NotebookAutoIntent
from sqlalchemy import func, select
from test_notebook_auto_learning_status import item, prepare

pytest_plugins = ["test_notebook_practice", "test_material_auto_review"]


def snapshot(child_id, unit_id):
    with DB() as db:
        return (db.scalar(select(func.count()).select_from(Job).where(Job.child_id == child_id)),
                db.scalar(select(func.count()).select_from(Usage).where(Usage.child_id == child_id)),
                db.scalar(select(func.count()).select_from(LearningUnit).where(LearningUnit.child_id == child_id)),
                tuple(db.execute(select(Attempt.id, Attempt.answer, Attempt.outcome, Attempt.assisted)
                                 .where(Attempt.unit_id == unit_id).order_by(Attempt.id))))


@pytest.mark.parametrize("case", ["missing_result", "invalid_result_id", "wrong_unit", "missing_source", "wrong_revision",
                                  "wrong_material", "changed_page", "unconfirmed_page", "wrong_payload",
                                  "wrong_kind", "wrong_active_kind", "unknown_status", "wrong_origin",
                                  "wrong_idempotency"])
def test_inconsistent_finished_job_is_blocked_without_new_work(notebook, case):
    intent_id, _ = prepare(notebook)
    notebook_auto.advance_one()
    with DB.begin() as db:
        intent = db.get(NotebookAutoIntent, intent_id)
        job = db.get(Job, intent.job_id)
        job.status, job.result = "completed", {"unit_id": notebook.old_id}
        if case not in ("missing_source", "wrong_unit"):
            db.add(UnitSource(unit_id=notebook.old_id,
                material_id=notebook.refs[1]["id"] if case == "wrong_material" else intent.material_id,
                revision=intent.revision + 1 if case == "wrong_revision" else intent.revision))
        if case == "missing_result":
            job.result = {}
        elif case == "invalid_result_id":
            job.result = {"unit_id": True}
        elif case == "wrong_unit":
            job.result = {"unit_id": "d" * 32}
        elif case == "changed_page":
            db.get(Material, intent.material_id).revision += 1
        elif case == "unconfirmed_page":
            db.get(Material, intent.material_id).confirmed = False
        elif case == "wrong_payload":
            job.payload = {**job.payload, "material_id": notebook.refs[1]["id"], "sources": []}
        elif case in ("wrong_kind", "wrong_active_kind"):
            job.kind = "recognize"
            if case == "wrong_active_kind":
                job.status = "running"
        elif case == "unknown_status":
            job.status = "unknown"
        elif case == "wrong_origin":
            job.payload = {**job.payload, "completion_origin": {"user_id": "d" * 32,
                           "session_id": "f" * 32, "family_id": intent.family_id}}
        elif case == "wrong_idempotency":
            job.idempotency = "synthetic-inconsistent-job-key"
    before = snapshot(notebook.child["id"], notebook.old_id)
    for _ in range(2):
        notebook_auto.advance_one()
    with DB() as db:
        assert db.get(NotebookAutoIntent, intent_id).status == "blocked"
    if case not in ("changed_page", "unconfirmed_page"):
        assert item(notebook)["automatic_preparation"] == {"status": "blocked"}
    assert snapshot(notebook.child["id"], notebook.old_id) == before


def test_finished_job_cannot_bind_another_childs_round(api, notebook):
    sibling = create_child(api, notebook.parent, username="synthetic-auto-other-child")
    intent_id, _ = prepare(notebook)
    notebook_auto.advance_one()
    with DB.begin() as db:
        intent = db.get(NotebookAutoIntent, intent_id)
        unit = db.get(LearningUnit, notebook.old_id)
        unit.child_id = sibling["id"]
        db.add(UnitSource(unit_id=unit.id, material_id=intent.material_id, revision=intent.revision))
        job = db.get(Job, intent.job_id)
        job.status, job.result = "completed", {"unit_id": unit.id}
    before = snapshot(notebook.child["id"], notebook.old_id)
    notebook_auto.advance_one()
    with DB() as db:
        assert db.get(NotebookAutoIntent, intent_id).status == "blocked"
    assert item(notebook)["automatic_preparation"] == {"status": "blocked"}
    assert snapshot(notebook.child["id"], notebook.old_id) == before


@pytest.mark.parametrize("legacy", [False, True])
def test_finished_job_with_saved_matching_round_completes_without_new_work(notebook, legacy):
    intent_id, _ = prepare(notebook)
    notebook_auto.advance_one()
    with DB.begin() as db:
        intent = db.get(NotebookAutoIntent, intent_id)
        db.add(UnitSource(unit_id=notebook.old_id, material_id=intent.material_id, revision=intent.revision))
        job = db.get(Job, intent.job_id)
        job.status, job.result = "completed", {"unit_id": notebook.old_id}
        if legacy:
            job.payload = {key: value for key, value in job.payload.items() if key != "automatic_notebook_intent"}
    before = snapshot(notebook.child["id"], notebook.old_id)
    notebook_auto.advance_one()
    with DB() as db:
        assert db.get(NotebookAutoIntent, intent_id).status == "completed"
    assert snapshot(notebook.child["id"], notebook.old_id) == before
