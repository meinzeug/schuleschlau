"""Saved child preparation links must not bypass persisted auto intent checks."""

from schulpilot import notebook_auto
from schulpilot.db import DB, Job, LearningUnit, UnitSource
from schulpilot.notebook_auto_models import NotebookAutoIntent
from test_notebook_auto_learning_status import counts, item, prepare

pytest_plugins = ["test_notebook_practice", "test_material_auto_review"]


def test_linked_intent_with_both_origin_markers_missing_holds_only_automatic_job(notebook):
    intent_id, _ = prepare(notebook)
    notebook_auto.advance_one()
    with DB.begin() as db:
        intent = db.get(NotebookAutoIntent, intent_id)
        automatic = db.get(Job, intent.job_id)
        automatic.status, automatic.result = "completed", {"unit_id": notebook.old_id}
        automatic.payload = {key: value for key, value in automatic.payload.items()
                             if key != "automatic_notebook_intent"}
        automatic.idempotency = "ordinary-looking-fixture-key"
        unit = db.get(LearningUnit, notebook.old_id)
        unit.status, unit.completed = "not_started", None
        db.add(UnitSource(unit_id=unit.id, material_id=intent.material_id, revision=intent.revision))
        manual = Job(child_id=intent.child_id, kind="unit", status="completed", payload={},
                     result={"unit_id": unit.id}, idempotency="explicit-ordinary-fixture-key")
        db.add(manual)
        db.flush()
        automatic_id, manual_id, unit_id = automatic.id, manual.id, unit.id
    before = counts(notebook.child["id"])
    assert item(notebook)["automatic_preparation"] == {"status": "blocked"}
    for _ in range(2):
        response = notebook.client.get(f"/api/jobs/{automatic_id}")
        assert response.status_code == 200
        assert response.json()["result"] is None
        assert response.json()["notebook_hold"] == {"material_id": None}
    response = notebook.client.get(f"/api/jobs/{manual_id}")
    assert response.status_code == 200
    assert response.json()["result"] == {"unit_id": unit_id}
    assert "notebook_hold" not in response.json()
    parent = notebook.parent_api.get(f"/api/jobs/{automatic_id}")
    assert parent.status_code == 200 and parent.json()["result"] == {"unit_id": unit_id}
    assert counts(notebook.child["id"]) == before
