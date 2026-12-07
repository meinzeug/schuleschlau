"""Normal package API and worker with artificial pages and zero provider calls."""
from dataclasses import replace

import pytest
from schulpilot import worker
from schulpilot.db import DB, Child, Job, LearningUnit, Material, SchoolDay, Usage
from schulpilot.physics_circuit_entry_plan import ENTRY_PROMPTS
from schulpilot.providers import ProviderError
from schulpilot.visual_reference_models import UnitVisualSnapshot
from sqlalchemy import select
from test_package_parts_worker import preparation, run_one, snapshot
from test_physics_circuit_followup_plan import CONTENT
from test_school_day import allow_synthetic_test_transport


def prepare_circuit_package(api, household, monkeypatch, *, enabled):
    child = household[1]
    allow_synthetic_test_transport()
    response = api.post(f"/api/children/{child['id']}/school-day/today")
    assert response.status_code == 201, response.text
    day_id = response.json()["id"]
    with DB.begin() as db:
        db.get(Child, child["id"]).preferences = {"weekdays": list(range(7)), "daily_minutes": 40,
            "weekly_minutes": 240, "session_minutes": 8, "quiet_start": 0, "quiet_end": 0}
        db.get(SchoolDay, day_id).stage = "review"
        db.add(Material(child_id=child["id"], school_day_id=day_id, page_number=1,
            title="Künstliche Stromkreisseite", subject="Physik", topic="Stromkreis", content=CONTENT,
            confirmed=True, status="confirmed", uncertainties=[], homework=[], purpose="notebook", synthetic=False))
    monkeypatch.setattr(worker, "settings", replace(worker.settings, physics_circuit_entry_enabled=enabled))
    calls = []

    def external(*args, **kwargs):
        calls.append(True)
        raise ProviderError("Keine Netzaufrufe im künstlichen Test.")

    monkeypatch.setattr(worker, "request_provider", external)
    assert preparation(api, day_id, "circuit-local-fixture")["status"] == "processing"
    job_id = run_one()
    assert job_id
    return day_id, job_id, calls


@pytest.mark.parametrize("enabled", (True, False))
def test_first_confirmed_circuit_package_uses_only_the_opt_in_local_path(api, household, monkeypatch, enabled):
    day_id, job_id, calls = prepare_circuit_package(api, household, monkeypatch, enabled=enabled)
    state = snapshot(day_id)
    with DB() as db:
        job = db.get(Job, job_id)
        if not enabled:
            assert calls == [True] and job.status == "failed"
            assert state["status"] == "failed"
            assert not state.get("package_publications")
            return
        assert calls == [] and job.status == "completed", (job.error, state)
        usage = db.scalar(select(Usage).where(Usage.job_id == job_id))
        assert usage.cost_micros == 0 and usage.cost_source == "local"
        assert state["status"] == "ready", state
        unit = db.get(LearningUnit, state["package_publications"]["0"]["unit_id"])
        assert (unit.provider, unit.model) == ("local", "circuit-entry-local-1")
        assert [question["prompt"] for question in unit.questions] == list(ENTRY_PROMPTS)
        visual = db.get(UnitVisualSnapshot, unit.id)
        assert visual.status == "ready" and visual.steps == []
        assert list(visual.question_steps) == [unit.questions[1]["id"]]
    public = api.get(f"/api/school-days/{day_id}").json()
    assert public["stage"] == "ready"
    assert "package_outputs" not in public["preparation"] and "circuit_entry_local" not in str(public)
