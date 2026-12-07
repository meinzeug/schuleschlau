"""Normal child API and worker with artificial materials, no live provider calls."""

import copy

import pytest
from conftest import HEADERS
from fastapi.testclient import TestClient
from schulpilot import coaching, providers
from schulpilot import unit_fraction_compositions as composition
from schulpilot.config import settings
from schulpilot.db import DB, Attempt, Child, Job, LearningUnit, Material, SchoolDay, UnitCoaching, UnitSource, Usage
from schulpilot.main import app
from sqlalchemy import select
from test_coaching import process_next
from test_coaching_stages import ask_practice
from test_fraction_practice_extended_plan import LITERAL, RULE
from test_fraction_practice_extended_transport import compact_wire, wire
from test_fraction_practice_prompt_binding import mock_http
from test_presentation_capability_paths import _config
from test_unit_fraction_practice import setup_practice


def seed_review(unit_id, *, separate_day=False, requested_count=5):
    with DB.begin() as db:
        unit = db.get(LearningUnit, unit_id)
        child = db.get(Child, unit.child_id)
        child.preferences = {**child.preferences, "weekdays": list(range(7)),
                             "subject_question_counts": {unit.subject_id: requested_count}}
        child.preferences_revision += 1
        if separate_day:
            day = SchoolDay(child_id=child.id, school_date="2026-10-15", stage="ready")
            db.add(day)
            db.flush()
            unit.school_day_id = day.id
        item = db.get(UnitCoaching, unit.id)
        report = coaching.synthetic_report(db, unit, item.decision)
        report["next_unit"] = None
        _, _, sources = coaching.context(db, unit)
        coaching.save_report(db, unit, item, report, sources, defer_practice=True)
        old_questions = copy.deepcopy(unit.questions)
        old_review = copy.deepcopy(item.report)
        original_source = unit.material_id
        return old_questions, old_review, original_source


@pytest.mark.parametrize("scenario", ["three", "four", "five", "flag_off", "insufficient", "source_before", "source_during", "history_during"])
def test_child_request_uses_exact_approved_plan_or_retains_two_task_path(household, monkeypatch, scenario):
    content = LITERAL if scenario == "insufficient" else RULE
    unit_id, payload, old_binding, _ = setup_practice(household, two_focus=True, content=content)
    _config("openrouter")
    object.__setattr__(settings, "extended_fraction_practice_enabled", scenario != "flag_off")
    requested = {"three": 3, "four": 4}.get(scenario, 5)
    old_questions, old_review, original_source = seed_review(
        unit_id, separate_day=scenario == "history_during", requested_count=requested
    )
    attempts = select(Attempt.id, Attempt.question_id, Attempt.answer, Attempt.outcome, Attempt.assisted).where(
        Attempt.unit_id == unit_id
    ).order_by(Attempt.id)
    with DB() as db:
        old_attempts = db.execute(attempts).all()
        assert len(old_attempts) == 2

    selected = 2 if scenario in ("flag_off", "insufficient") else requested
    binding = composition.extended_binding(payload, count=selected) if selected > 2 else old_binding
    if selected > 2:
        output = compact_wire(binding)
    else:
        output = wire(binding)
        output["topic"] = payload["required_topic"]
    calls = []
    mock_http(monkeypatch, output, calls)
    verified_count = []

    def request(config, function, payload, **kw):
        verified_count.append(kw.get("extended_fraction_count", 2))
        result = providers.request_provider(config, function, payload, **kw)
        if scenario == "source_during":
            with DB.begin() as db:
                db.get(Material, original_source).revision += 1
        if scenario == "history_during":
            with DB.begin() as db:
                original = db.get(LearningUnit, unit_id)
                db.add(LearningUnit(child_id=original.child_id, school_day_id=original.school_day_id,
                    subject=original.subject, topic=original.topic, explanation="Künstliche andere Runde.",
                    questions=[copy.deepcopy(result.data["questions"][0])], provider="synthetic", status="not_started"))
        return result

    monkeypatch.setattr(coaching, "request_provider", request)
    with TestClient(app, headers=HEADERS) as client:
        logged = client.post("/api/auth/login", json={"username": household[1]["username"],
                                                       "password": "secure-child-pass-123"})
        assert logged.status_code == 200
        client.headers["Authorization"] = "Bearer " + logged.json()["token"]
        job_id = ask_practice(client, unit_id, "extended-fraction-worker")
        assert ask_practice(client, unit_id, "extended-fraction-worker") == job_id
        projection = client.get(f"/api/units/{unit_id}").json()["coaching"]
        if scenario == "flag_off":
            assert "practice_question_count" not in projection
        else:
            assert projection["practice_requested_count"] == requested
            assert projection["practice_question_count"] == selected
        assert "practice_plan" not in projection and "fingerprint" not in projection
        with DB.begin() as db:
            job = db.get(Job, job_id)
            plan = job.payload["practice_plan"]
            assert plan["requested_count"] == requested
            assert plan["effective_count"] == selected
            assert plan["version"] == (2 if selected > 2 else 1)
            assert ("fingerprint" in plan) == (selected > 2)
            if scenario == "source_before":
                db.get(Material, original_source).revision += 1
        assert process_next() == job_id
        current = client.get(f"/api/units/{unit_id}").json()
        with DB() as db:
            job = db.get(Job, job_id)
            usage = db.scalar(select(Usage).where(Usage.job_id == job_id))
            item = db.get(UnitCoaching, unit_id)
            assert db.get(LearningUnit, unit_id).questions == old_questions
            assert db.execute(attempts).all() == old_attempts
            if scenario.startswith("source_") or scenario == "history_during":
                assert job.status == "failed"
                if scenario == "history_during":
                    assert "inzwischen bereits verwendet" in job.error
                assert item.report == old_review and item.next_unit_id is None
                assert usage.cost_micros == (0 if scenario == "source_before" else 1000)
            else:
                assert job.status == "completed", job.error
                persisted = db.get(LearningUnit, item.next_unit_id)
                assert len(persisted.questions) == selected and persisted.followup_of == unit_id
                assert db.get(UnitSource, (persisted.id, original_source)).revision == 1
                reopened = client.get(f"/api/units/{persisted.id}")
                assert reopened.status_code == 200
                questions = reopened.json()["questions"]
                assert len(questions) == selected and all("answer" not in q for q in questions)
                if selected > 2:
                    expected = [entry["question_core"] for entry in binding.candidates if entry.get("planned_practice")]
                    assert [(q["id"], q["learning_goal_id"], q["answer"]) for q in persisted.questions] == [
                        (q["id"], q["learning_goal_id"], q["answer"]) for q in expected
                    ]
                    assert [q["id"] for q in questions] == [q["id"] for q in expected]
                assert usage.cost_micros == 1000
                if scenario != "flag_off":
                    assert current["coaching"]["practice_question_count"] == selected
                    assert current["coaching"]["practice_ready_question_count"] == selected
                    assert current["coaching"]["practice_requested_count"] == requested
        assert len(current["questions"]) == len(old_questions)
    assert len(calls) == int(scenario != "source_before")
    assert verified_count == ([selected] if calls else [])


@pytest.mark.parametrize("scenario", ["valid", "stale_result", "wrong_size", "unrelated_unit", "queued_with_next"])
def test_completed_count_is_bound_to_the_actual_saved_continuation(household, scenario):
    unit_id, _, _, _ = setup_practice(household, two_focus=True, content=RULE)
    seed_review(unit_id, requested_count=4)
    with DB.begin() as db:
        source = db.get(LearningUnit, unit_id)
        saved = LearningUnit(child_id=source.child_id, subject=source.subject, topic=source.topic,
            explanation="Künstliche Anschlussrunde",
            questions=[{"id": f"q{index + 1}"} for index in range(3 if scenario == "wrong_size" else 4)],
            followup_of=None if scenario == "unrelated_unit" else source.id, provider="fixture")
        db.add(saved)
        db.flush()
        db.get(UnitCoaching, source.id).next_unit_id = saved.id
        db.add(Job(child_id=source.child_id, kind="coach_practice", idempotency="synthetic-bound-practice",
            status="queued" if scenario == "queued_with_next" else "completed",
            result={"unit_id": "unrelated-fixture-round" if scenario == "stale_result" else saved.id},
            payload={"unit_id": source.id, "practice_number": 1,
                     "practice_plan": {"version": 2, "requested_count": 4, "effective_count": 4}}))
    with TestClient(app, headers=HEADERS) as client:
        logged = client.post("/api/auth/login", json={"username": household[1]["username"],
                                                       "password": "secure-child-pass-123"})
        assert logged.status_code == 200
        client.headers["Authorization"] = "Bearer " + logged.json()["token"]
        response = client.get(f"/api/units/{unit_id}")
        assert response.status_code == 200, response.text
        coach = response.json()["coaching"]
        if scenario == "valid":
            assert coach["practice_question_count"] == coach["practice_requested_count"] == 4
            assert coach["practice_ready_question_count"] == 4
        else:
            assert not {"practice_question_count", "practice_requested_count", "practice_ready_question_count"} & coach.keys()
