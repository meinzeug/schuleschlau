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


def prepare_circuit_package(api, household, monkeypatch, *, enabled, for_followup=False):
    child = household[1]
    allow_synthetic_test_transport()
    response = api.post(f"/api/children/{child['id']}/school-day/today")
    assert response.status_code == 201, response.text
    day_id = response.json()["id"]
    with DB.begin() as db:
        db.get(Child, child["id"]).preferences = {"weekdays": list(range(7)), "daily_minutes": 40,
            "weekly_minutes": 240, "session_minutes": 8, "quiet_start": 0, "quiet_end": 0}
        db.get(SchoolDay, day_id).stage = "review"
        content, subject_id = CONTENT, None
        if for_followup:
            from schulpilot.db import Subject

            subject = db.scalar(select(Subject).where(Subject.title == "Physik", Subject.owner_family_id.is_(None)))
            assert subject is not None
            subject_id = subject.id
            content += "\n" + ("Künstliches Glossar für die lokale Übung ohne weitere Sachbelege.\n" * 36)
        db.add(Material(child_id=child["id"], school_day_id=day_id, page_number=1,
            title="Künstliche Stromkreisseite", subject="Physik", subject_id=subject_id, topic="Stromkreis", content=content,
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


@pytest.mark.parametrize("mode", ("manual", "auto", "manual_priority", "missing_marker", "switched_off", "stale", "late"))
def test_real_circuit_package_answers_unlock_exact_local_followup(api, household, monkeypatch, mode):
    from conftest import HEADERS
    from fastapi.testclient import TestClient
    from schulpilot import coaching, providers, school_preparation, study_path
    from schulpilot.db import Attempt
    from schulpilot.main import app
    from schulpilot.physics_circuit_entry_snapshot import confirmed_followup_entry
    from test_study_path import create, finish, generate

    day_id, _, package_calls = prepare_circuit_package(api, household, monkeypatch, enabled=True, for_followup=True)
    state = snapshot(day_id)
    assert package_calls == [] and state["status"] == "ready", state
    uid = state["package_publications"]["0"]["unit_id"]
    monkeypatch.setattr(study_path, "settings", replace(study_path.settings,
        extended_physics_study_enabled=mode in ("manual", "manual_priority"), extended_physics_auto_study_enabled=mode != "manual"))

    def unexpected_provider(*args, **kwargs):
        pytest.fail("The verified follow-up must not send a provider request")

    monkeypatch.setattr(study_path, "request_provider", unexpected_provider)
    with DB() as db:
        entry = db.get(LearningUnit, uid)
        questions, material_id = entry.questions, entry.material_id
        assert confirmed_followup_entry(db, db.get(SchoolDay, day_id), material_id) is None
    with TestClient(app, headers=HEADERS) as client:
        login = client.post("/api/auth/login", json={"username": "test-child", "password": "secure-child-pass-123"})
        assert login.status_code == 200
        client.headers["Authorization"] = "Bearer " + login.json()["token"]
        client.headers["X-Schulpilot-Capabilities"] = "visual-v1,learning-entry-v1,adaptive_controller_v2"
        url = f"/api/units/{uid}"
        assert client.post(url + "/start").status_code == 200
        assert client.post(url + "/introduction").status_code == 200
        for question in questions:
            answer = client.post(f"{url}/questions/{question['id']}/answer", json={"answer": question["answer"]})
            assert answer.status_code == 200, answer.text
            if question == questions[0]:
                assert "circuit_followup" not in snapshot(day_id)["auto_rounds"]
                assert not school_preparation.advance_auto_rounds(day_id)
        assert client.get(url).json()["status"] == "completed"
        with DB() as db:
            day = db.get(SchoolDay, day_id)
            assert confirmed_followup_entry(db, day, material_id) == uid
            assert confirmed_followup_entry(db, day, "unknown-material") is None
        # Probe each corrupted or stale case in its own rolled-back transaction.
        for change in ("question", "latest_answer", "content", "graphic"):
            with DB() as db:
                day = db.get(SchoolDay, day_id)
                if change == "question":
                    entry = db.get(LearningUnit, uid)
                    entry.questions = [{**entry.questions[0], "answer": "Falsche Lösung"}, *entry.questions[1:]]
                elif change == "latest_answer":
                    previous = db.scalar(select(Attempt).where(
                        Attempt.unit_id == uid, Attempt.question_id == questions[0]["id"]))
                    db.add(Attempt(unit_id=uid, question_id=previous.question_id,
                                   answer="Falscher neuerer Versuch", outcome="incorrect", created=previous.created + 1))
                elif change == "content":
                    page = db.get(Material, material_id)
                    page.content += "Abweichender Text bei unveränderter Revision."
                else:
                    visual = db.get(UnitVisualSnapshot, uid)
                    key = questions[1]["id"]
                    step = visual.question_steps[key][0]
                    visual.question_steps = {key: [{**step, "reference": {**step["reference"], "digest": "0"*64}}]}
                db.flush()
                assert confirmed_followup_entry(db, day, material_id) is None, change
                db.rollback()

        def unavailable_coach(*args, **kwargs):
            raise ProviderError("Keine externe Lernbegleitung im Test.")

        monkeypatch.setattr(coaching, "request_provider", unavailable_coach)
        with DB() as db:
            coach = db.scalar(select(Job).where(Job.kind == "coach", Job.status == "queued"))
            assert coach is not None
            coach_id = coach.id
        assert finish() == coach_id
        study = {"client": client, "day_id": day_id}
        plan = create(study)
        block = next(value for value in plan["blocks"] if value["id"] == plan["next_block_id"])
        assert block["phase"] == "understand" and block["question_count"] == 5
        if mode in ("manual", "manual_priority"):
            assert ("circuit_followup" in snapshot(day_id)["auto_rounds"]) == (mode == "manual_priority")
            queued = generate(study, block["id"], "actual-circuit-continuity")
            assert queued.status_code == 202, queued.text
            identifier = queued.json()["id"]
            assert not school_preparation.advance_auto_rounds(day_id)
        else:
            auto = snapshot(day_id)["auto_rounds"]
            assert auto["circuit_followup"] == {"block_id": block["id"], "entry_id": uid}, auto
            assert auto["blocks"].count(block["id"]) == 1
            if mode == "missing_marker":
                with DB.begin() as db:
                    day = db.get(SchoolDay, day_id)
                    auto.pop("circuit_followup")
                    day.preparation = {**day.preparation, "auto_rounds": auto}
                assert school_preparation.advance_auto_rounds(day_id)
                with DB() as db:
                    assert not db.scalar(select(Job.id).where(Job.kind == "study_block"))
                return
            assert school_preparation.advance_auto_rounds(day_id)
            with DB() as db:
                day = db.get(SchoolDay, day_id)
                identifier = next(b["job_id"] for b in day.learning_plan["blocks"] if b["id"] == block["id"])
                assert identifier
            assert not school_preparation.advance_auto_rounds(day_id)
        if mode == "switched_off":
            monkeypatch.setattr(study_path, "settings", replace(study_path.settings, extended_physics_auto_study_enabled=False))
        elif mode == "stale":
            with DB.begin() as db:
                db.get(Material, material_id).content += "Geänderter Text vor der Vorbereitung."
        elif mode == "late":
            validate = providers.validate_choice_variety

            def change_after_render(questions):
                validate(questions)
                with DB.begin() as db:
                    question = db.scalar(select(Attempt).where(Attempt.unit_id == uid,
                        Attempt.question_id == db.get(LearningUnit, uid).questions[0]["id"]))
                    db.add(Attempt(unit_id=uid, question_id=question.question_id, answer="Neu und falsch",
                                   outcome="incorrect", created=question.created + 1))

            monkeypatch.setattr(providers, "validate_choice_variety", change_after_render)
        assert finish() == identifier
        if mode in ("auto", "manual_priority"):
            assert school_preparation.advance_auto_rounds(day_id)
            assert school_preparation.advance_auto_rounds(day_id)
            assert not school_preparation.advance_auto_rounds(day_id)

    with DB() as db:
        job = db.get(Job, identifier)
        usage = db.scalar(select(Usage).where(Usage.job_id == identifier))
        assert usage.cost_micros == 0
        if mode not in ("manual", "manual_priority", "auto"):
            assert job.status == "failed" and not job.result
            assert usage.status == "failed_not_sent"
            day = db.get(SchoolDay, day_id)
            planned = next(value for value in day.learning_plan["blocks"] if value["id"] == block["id"])
            assert planned.get("unit_id") is None
            return
        assert job.status == "completed", job.error
        followup = db.get(LearningUnit, job.result["unit_id"])
        assert followup.provider == "local" and len(followup.questions) == 5
        assert {value["prompt"] for value in followup.questions}.isdisjoint(ENTRY_PROMPTS)
        assert [row.outcome for row in db.scalars(select(Attempt).where(Attempt.unit_id == uid))] == ["correct"] * 2
        if mode == "auto":
            assert job.payload["circuit_followup_entry_id"] == uid
            assert job.payload["automatic_evidence_observation"]["consistency"] == "best_effort"
            assert followup.status == "not_started" and not followup.introduction_seen
            assert not db.scalar(select(Attempt.id).where(Attempt.unit_id == followup.id))
