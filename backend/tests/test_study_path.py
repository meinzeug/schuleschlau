"""Source extent, durable stages, read-only views and bounded provider jobs."""

import copy
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import timedelta

import pytest
from conftest import HEADERS, create_child, register
from fastapi.testclient import TestClient
from schulpilot import study_path
from schulpilot.db import (
    DB,
    Activity,
    Assignment,
    Attempt,
    Child,
    Family,
    Job,
    LearningMemory,
    LearningUnit,
    Material,
    ProviderConfig,
    SchoolDay,
    UnitSource,
    Usage,
    now,
)
from schulpilot.learning import local_day
from schulpilot.main import app
from schulpilot.providers import ProviderError, Result
from schulpilot.worker import claim, process
from sqlalchemy import func, select
from test_providers import configured


def test_automatic_scheduler_does_not_starve_later_days(study, monkeypatch):
    from schulpilot import school_preparation

    with DB.begin() as db:
        child_id = db.get(SchoolDay, study["day_id"]).child_id
        for index in range(101):
            db.add(SchoolDay(id=f"{index:032x}", child_id=child_id,
                             school_date=f"test-{index}", created=10,
                             preparation={"auto_rounds": {"status": "pending"}}))
    visited = []
    monkeypatch.setattr(school_preparation, "_auto_rounds_cursor", None)
    monkeypatch.setattr(school_preparation, "advance_auto_rounds", lambda day_id: visited.append(day_id) and False)
    assert not school_preparation.advance_auto_rounds_one()
    assert len(visited) == 100
    assert not school_preparation.advance_auto_rounds_one()
    assert len(visited) == 101
    assert len(set(visited)) == 101
    # A subsequent scan wraps around and revisits temporarily busy days.
    assert not school_preparation.advance_auto_rounds_one()
    assert len(visited) == 201


def test_school_preparation_scheduler_does_not_starve_later_days(study, monkeypatch):
    from schulpilot import school_preparation

    with DB.begin() as db:
        child_id = db.get(SchoolDay, study["day_id"]).child_id
        for index in range(101):
            db.add(SchoolDay(id=f"{index:032x}", child_id=child_id,
                             school_date=f"test-{index}", created=10,
                             preparation={"status": "processing"}))
    visited = []
    monkeypatch.setattr(school_preparation, "_preparation_cursor", None)
    monkeypatch.setattr(school_preparation, "advance", lambda day_id: visited.append(day_id) and False)
    monkeypatch.setattr(school_preparation, "advance_auto_rounds_one", lambda: False)
    assert not school_preparation.advance_one()
    assert len(visited) == 100
    assert not school_preparation.advance_one()
    assert len(visited) == 101
    assert len(set(visited)) == 101
    assert not school_preparation.advance_one()
    assert len(visited) == 201


def test_provider_history_window_uses_newest_prompts_in_stable_order(study):
    with DB.begin() as db:
        day = db.get(SchoolDay, study["day_id"])
        child = db.get(Child, day.child_id)
        for i in reversed(range(25)):
            db.add(LearningUnit(
                id=f"{i + 1:032x}", child_id=child.id, school_day_id=day.id,
                subject="Mathematik", topic="Test", explanation="Test",
                provider="synthetic", synthetic=True, created=100 + i // 2,
                questions=[{"prompt": f"Aufgabe {i}:{j}"} for j in range(5)],
            ))
        db.flush()
        history, sources = study_path._study_history(db, day, child)

    expected = [f"Aufgabe {i}:{j}" for i in range(25) for j in range(5)]
    assert history == expected
    assert history[-120:] == expected[5:]
    assert sources == set()


def test_large_dense_batches_keep_every_page_inside_the_total_cap():
    from types import SimpleNamespace

    pages = [SimpleNamespace(id=str(index), content="Wissen " * 900) for index in range(24)]
    extents = study_path.bounded_extents(pages)
    assert len(extents) == 24
    assert sum(e["target_questions"] for e in extents) == 120
    assert all(e["target_questions"] == 5 for e in extents)


@pytest.mark.parametrize("role", ["prior_check", "practice", "unknown"])
def test_short_source_prior_check_does_not_replace_application(study, role):
    from schulpilot.synthetic import sample_unit

    with DB.begin() as db:
        day = db.get(SchoolDay, study["day_id"])
        for material_id in study["materials"][1:]:
            db.delete(db.get(Material, material_id))
        page = db.get(Material, study["materials"][0])
        page.content = "Die Sonne ist ein Stern."
        data = sample_unit()
        unit = LearningUnit(child_id=day.child_id, school_day_id=day.id,
            subject=page.subject, topic=page.topic, explanation=data["explanation"],
            questions=data["questions"][:2], synthetic=False, provider="fixture")
        db.add(unit)
        db.flush()
        db.add(UnitSource(unit_id=unit.id, material_id=page.id, revision=page.revision))
        db.add(LearningMemory(unit_id=unit.id, child_id=day.child_id, source_signature="x" * 64,
            working={"entry_plan": {"questions": [
                {"id": question["id"], "role": role} for question in unit.questions
            ]}}, decision={}))
        db.flush()
        result = study_path.ensure_plan(db, day)
        assert [b["question_count"] for b in result["blocks"]] == ([2, 2] if role == "prior_check" else [2])
        if role == "prior_check":
            extra = result["blocks"][1]
            assert extra["phase"] == "apply" and extra["material_ids"] == [page.id]
            original = copy.deepcopy(result)
            assert study_path.ensure_plan(db, day) == original


def test_existing_check_only_path_is_read_only_until_child_extends_it(study):
    from schulpilot.synthetic import sample_unit

    with DB.begin() as db:
        day = db.get(SchoolDay, study["day_id"])
        for material_id in study["materials"][1:]:
            db.delete(db.get(Material, material_id))
        page = db.get(Material, study["materials"][0])
        page.content = "Die Sonne ist ein Stern."
        data = sample_unit()
        unit = LearningUnit(child_id=day.child_id, school_day_id=day.id,
            subject=page.subject, topic=page.topic, explanation=data["explanation"],
            questions=data["questions"][:2], synthetic=False, provider="fixture")
        db.add(unit)
        db.flush()
        db.add(UnitSource(unit_id=unit.id, material_id=page.id, revision=page.revision))
        db.flush()
        original = copy.deepcopy(study_path.ensure_plan(db, day))
        db.add(LearningMemory(unit_id=unit.id, child_id=day.child_id, source_signature="x" * 64,
            working={"entry_plan": {"questions": [
                {"id": question["id"], "role": "prior_check"} for question in unit.questions
            ]}}, decision={}))
    with DB() as db:
        day = db.get(SchoolDay, study["day_id"])
        projection = study_path.path_data(db, day, db.get(Child, day.child_id))
        assert projection["application_missing"] is True
        assert day.learning_plan == original
        assert not db.dirty and not db.new
    result = create(study)
    assert [b["question_count"] for b in result["blocks"]] == [2, 2]
    assert result["application_missing"] is False
    assert create(study)["blocks"] == result["blocks"]


def test_prior_check_in_one_subject_does_not_get_hidden_by_other_subject(study):
    from schulpilot.synthetic import sample_unit

    with DB.begin() as db:
        day = db.get(SchoolDay, study["day_id"])
        for material_id in study["materials"][2:]:
            db.delete(db.get(Material, material_id))
        first, second = (db.get(Material, ident) for ident in study["materials"][:2])
        first.content, first.subject, first.topic = "Brüche vergleichen: 1/3 < 2/3.", "Mathematik", "Brüche vergleichen"
        second.content, second.subject, second.topic = "Ein Werkzeug ist eine Sachquelle.", "Geschichte", "Quellen"
        data = sample_unit()
        for page, role in ((first, "prior_check"), (second, "practice")):
            unit = LearningUnit(child_id=day.child_id, school_day_id=day.id, subject=page.subject,
                topic=page.topic, explanation=data["explanation"], questions=data["questions"][:2],
                synthetic=False, provider="fixture")
            db.add(unit)
            db.flush()
            db.add(UnitSource(unit_id=unit.id, material_id=page.id, revision=page.revision))
            db.add(LearningMemory(unit_id=unit.id, child_id=day.child_id, source_signature="x" * 64,
                working={"entry_plan": {"questions": [{"id": q["id"], "role": role} for q in unit.questions]}},
                decision={}))
        db.flush()
        plan = study_path.ensure_plan(db, day)
        new = [block for block in plan["blocks"] if block["unit_id"] is None]
        assert len(new) == 1 and new[0]["subject"] == "Mathematik"
        assert new[0]["material_ids"] == [first.id]


def test_existing_five_question_intro_leaves_one_three_question_stage_for_two_pages(study):
    from schulpilot.synthetic import sample_unit

    with DB.begin() as db:
        for material_id in study["materials"][2:]:
            db.delete(db.get(Material, material_id))
        data = sample_unit()
        extra = {
            **data["questions"][-1],
            "id": "intro-extra",
            "prompt": "Welche Zahl steht bei 1/4 im Nenner?",
            "answer": "4",
            "accepted": [],
            "explanation": "Beim Bruch 1/4 steht die Vier unter dem Bruchstrich.",
        }
        unit = LearningUnit(
            child_id=study["child"]["id"],
            school_day_id=study["day_id"],
            subject="Sachunterricht",
            topic="Erste Runde",
            explanation=data["explanation"],
            questions=[*data["questions"], extra],
            synthetic=False,
            provider="fixture",
        )
        db.add(unit)
        db.flush()
        assert len(unit.questions) == 5
        for material_id in study["materials"][:2]:
            material = db.get(Material, material_id)
            db.add(UnitSource(unit_id=unit.id, material_id=material.id, revision=material.revision))
    result = create(study)
    assert result["total_questions"] == 8
    assert [b["question_count"] for b in result["blocks"]] == [5, 3]
    assert result["completed_questions"] == 0 and result["ready_questions"] == 5


@pytest.fixture
def study(api, household):
    parent, kid = household
    configured(parent["families"][0]["id"])
    with DB.begin() as db:
        family = db.get(Family, parent["families"][0]["id"])
        family.call_limit, family.budget_micros = 40, 40_000
        child = db.get(Child, kid["id"])
        child.preferences = {
            "weekdays": list(range(7)),
            "daily_minutes": 60,
            "weekly_minutes": 300,
            "session_minutes": 10,
        }
        day = SchoolDay(child_id=child.id, school_date=local_day(child).isoformat(), stage="ready")
        db.add(day)
        db.flush()
        material_ids = []
        for index in range(5):
            material = Material(
                child_id=child.id,
                school_day_id=day.id,
                page_number=index + 1,
                title=f"Künstliche Unterrichtsseite {index + 1}",
                subject="Sachunterricht",
                topic=f"Weltraum {index + 1}",
                content="Die Sonne ist ein Stern. " * 44,
                confirmed=True,
                status="confirmed",
                synthetic=False,
            )
            db.add(material)
            db.flush()
            material_ids.append(material.id)
        day_id = day.id
    with TestClient(app, headers=HEADERS) as client:
        login = client.post("/api/auth/login", json={"username": "test-child", "password": "secure-child-pass-123"})
        assert login.status_code == 200
        client.headers["Authorization"] = "Bearer " + login.json()["token"]
        yield {"client": client, "parent": parent, "child": kid, "day_id": day_id, "materials": material_ids}


@pytest.fixture
def stage_transport(monkeypatch):
    state = {"calls": [], "effect": None}

    def request(config, function, payload):
        assert function == "unit"
        state["calls"].append(copy.deepcopy(payload))
        if state["effect"]:
            state["effect"]()
        return Result(
            {
                "subject": payload["required_subject"],
                "topic": payload["required_topic"],
                "explanation": "Die Sonne ist ein Stern. Dies ist eine künstliche Testetappe.",
                "questions": [
                    {
                        "id": f"q{index + 1}",
                        "type": "choice",
                        "prompt": f"{payload['required_topic']}, {payload['study_block']['mode']}, Frage {index + 1}: Was ist die Sonne?",
                        "options": ["Ein Stern", "Ein Planet", "Ein Mond"],
                        "answer": "Ein Stern",
                        "accepted": [],
                        "hints": ["Lies den ersten Satz auf der Heftseite."],
                        "explanation": "Die Sonne ist ein Stern.",
                    }
                    for index in range(payload["study_block"]["question_count"])
                ],
            },
            100,
            150,
            0,
        )

    monkeypatch.setattr(study_path, "request_provider", request)
    return state


def path(study):
    return f"/api/school-days/{study['day_id']}/study-path"


def create(study):
    response = study["client"].post(path(study))
    assert response.status_code == 200, response.text
    return response.json()


def generate(study, block_id, key=None):
    return study["client"].post(
        f"/api/school-days/{study['day_id']}/blocks/{block_id}",
        headers={"Idempotency-Key": key or uuid.uuid4().hex},
    )


def finish():
    with DB() as db:
        job_id = claim(db)
    assert job_id
    process(job_id)
    return job_id


def arm_automatic_rounds(study):
    from schulpilot.db import Session, User
    from schulpilot.school_preparation import _arm_rounds, _sources, _write

    create(study)
    with DB.begin() as db:
        day = db.get(SchoolDay, study["day_id"])
        child = db.get(Child, day.child_id)
        user = db.scalar(select(User).where(User.username == "test-child"))
        session = db.scalar(select(Session).where(Session.user_id == user.id, Session.revoked.is_(False)))
        state = {"run_id": uuid.uuid4().hex, "user_id": user.id, "session_id": session.id,
                 "family_id": child.family_id, "sources": _sources(db, day), "day_revision": day.revision}
        _arm_rounds(db, day, child, state)
        _write(day, state, status="ready")


def test_automatic_rounds_prepare_each_source_once_without_starting_learning(study, stage_transport):
    from schulpilot.school_preparation import advance_auto_rounds

    arm_automatic_rounds(study)
    for _ in range(5):
        assert advance_auto_rounds(study["day_id"])
        assert not advance_auto_rounds(study["day_id"])
        finish()
        assert advance_auto_rounds(study["day_id"])
    assert advance_auto_rounds(study["day_id"])
    assert not advance_auto_rounds(study["day_id"])
    with DB() as db:
        day = db.get(SchoolDay, study["day_id"])
        assert day.preparation["auto_rounds"]["status"] == "complete"
        assert len(stage_transport["calls"]) == 5
        assert db.scalar(select(func.count()).select_from(LearningUnit)) == 5
        assert db.scalar(select(func.count()).select_from(Attempt)) == 0
        assert db.scalar(select(func.count()).select_from(Usage)) == 5


def test_automatic_round_failure_stops_without_retry(study, stage_transport):
    from schulpilot.school_preparation import advance_auto_rounds

    arm_automatic_rounds(study)
    stage_transport["effect"] = lambda: (_ for _ in ()).throw(ProviderError("artificial failure"))
    assert advance_auto_rounds(study["day_id"])
    finish()
    assert advance_auto_rounds(study["day_id"])
    assert not advance_auto_rounds(study["day_id"])
    with DB() as db:
        assert db.get(SchoolDay, study["day_id"]).preparation["auto_rounds"]["status"] == "blocked"
        assert db.scalar(select(func.count()).select_from(Job)) == 1


def test_successful_explicit_retry_resumes_later_automatic_rounds(study, stage_transport):
    from schulpilot.school_preparation import advance_auto_rounds

    arm_automatic_rounds(study)
    stage_transport["effect"] = lambda: (_ for _ in ()).throw(ProviderError("artificial failure"))
    assert advance_auto_rounds(study["day_id"])
    finish()
    assert advance_auto_rounds(study["day_id"])
    assert not advance_auto_rounds(study["day_id"])
    with DB() as db:
        auto = db.get(SchoolDay, study["day_id"]).preparation["auto_rounds"]
        block_id = auto["blocks"][auto["position"]]
    stage_transport["effect"] = None
    assert generate(study, block_id).status_code == 202
    finish()
    with DB() as db:
        automatic = db.get(SchoolDay, study["day_id"]).preparation["auto_rounds"]
        assert automatic["status"] == "pending" and automatic["position"] == 1
    assert advance_auto_rounds(study["day_id"])
    with DB() as db:
        assert db.get(SchoolDay, study["day_id"]).preparation["auto_rounds"]["status"] == "pending"
        assert db.scalar(select(func.count()).select_from(Job)) == 3


@pytest.mark.parametrize("difference", ["none", "content", "homework"])
def test_automatic_rounds_collapse_only_exact_duplicate_sources(study, difference):
    with DB.begin() as db:
        first, second = (db.get(Material, item) for item in study["materials"][:2])
        first.image_digest = second.image_digest = "a" * 64
        second.topic = first.topic
        if difference == "content":
            second.content += " Eine später ergänzte Aussage."
        elif difference == "homework":
            second.homework = ["Eine zusätzlich bestätigte Aufgabe."]
    arm_automatic_rounds(study)
    with DB() as db:
        auto = db.get(SchoolDay, study["day_id"]).preparation["auto_rounds"]
        assert len(auto["blocks"]) == (4 if difference == "none" else 5)


def test_automatic_rounds_stop_when_source_changes(study):
    from schulpilot.school_preparation import advance_auto_rounds

    arm_automatic_rounds(study)
    with DB.begin() as db:
        page = db.get(Material, study["materials"][0])
        page.revision += 1
    assert advance_auto_rounds(study["day_id"])
    with DB() as db:
        assert db.get(SchoolDay, study["day_id"]).preparation["auto_rounds"]["status"] == "blocked"
        assert db.scalar(select(func.count()).select_from(Job)) == 0


def test_automatic_rounds_stop_when_submitting_session_is_revoked(study):
    from schulpilot.db import Session
    from schulpilot.school_preparation import advance_auto_rounds

    arm_automatic_rounds(study)
    with DB.begin() as db:
        day = db.get(SchoolDay, study["day_id"])
        db.get(Session, day.preparation["session_id"]).revoked = True
    assert advance_auto_rounds(study["day_id"])
    with DB() as db:
        assert db.get(SchoolDay, study["day_id"]).preparation["auto_rounds"]["status"] == "blocked"
        assert db.scalar(select(func.count()).select_from(Job)) == 0


def test_automatic_rounds_are_dispatched_by_the_normal_worker_tick(study, stage_transport):
    from schulpilot.school_preparation import advance_one

    arm_automatic_rounds(study)
    response = study["client"].get(f"/api/school-days/{study['day_id']}")
    auto = response.json()["preparation"]["automatic_rounds"]
    assert auto == {"status": "pending", "prepared": 0, "total": 5}
    assert "session_id" not in str(auto) and "user_id" not in str(auto)
    with DB() as db:
        assert db.scalar(select(func.count()).select_from(Job)) == 0
        assert db.scalar(select(func.count()).select_from(Usage)) == 0
    assert advance_one()
    assert not advance_one()
    finish()
    with DB() as db:
        assert db.scalar(select(func.count()).select_from(LearningUnit)) == 1
        assert db.scalar(select(func.count()).select_from(Attempt)) == 0


@pytest.mark.parametrize("changed", [False, True], ids=["stable-five", "changed-two-to-three"])
def test_worker_prepares_second_sized_stage_only_for_unchanged_parent_plan(api, study, stage_transport, changed):
    from schulpilot.db import Subject
    from schulpilot.school_preparation import advance_one

    count = 2 if changed else 5
    with DB.begin() as db:
        subject_id = db.scalar(select(Subject.id).where(Subject.title == "Geschichte", Subject.owner_family_id.is_(None)))
        assert subject_id
        for material_id in study["materials"]:
            material = db.get(Material, material_id)
            material.subject, material.subject_id = "Geschichte", subject_id
        child = db.get(Child, study["child"]["id"])
        prefs, revision = dict(child.preferences), child.preferences_revision

    def save_count(value, version):
        response = api.put(f"/api/children/{study['child']['id']}/preferences",
                           json={**prefs, "subject_question_counts": {subject_id: value}},
                           headers={"If-Match": str(version)})
        assert response.status_code == 200 and response.json()["subject_question_counts"] == {subject_id: value}

    def snapshot():
        return study["client"].get(f"/api/school-days/{study['day_id']}").json()["preparation"]["automatic_rounds"]

    def jobs_and_usage():
        with DB() as db:
            return tuple(db.scalar(select(func.count()).select_from(model)) for model in (Job, Usage))

    save_count(count, revision)
    arm_automatic_rounds(study)
    with DB() as db:
        day = db.get(SchoolDay, study["day_id"])
        first, second = day.preparation["auto_rounds"]["blocks"][:2]
        planned = {b["id"]: b for b in day.learning_plan["blocks"]}
        assert planned[first]["phase"] != planned[second]["phase"]
        assert planned[first]["question_count"] == planned[second]["question_count"] == count

    def process_block(block_id):
        assert advance_one()
        assert not advance_one()  # No duplicate reservation while this job is waiting.
        job_id = finish()
        with DB() as db:
            job = db.get(Job, job_id)
            assert job.kind == "study_block" and job.status == "completed"
            assert job.payload["automatic_study_stage"] is True and job.payload["block_id"] == block_id
            unit = db.get(LearningUnit, job.result["unit_id"])
            assert (unit.round_kind, len(unit.questions), unit.status, unit.active_seconds) == (
                "study_block", count, "not_started", 0
            )
            unit_id = unit.id
        assert advance_one()  # Records the completed position; does not reserve a job yet.
        response = study["client"].get(f"/api/units/{unit_id}")
        assert response.status_code == 200 and len(response.json()["questions"]) == count
        return unit_id

    prior = process_block(first)
    assert snapshot()["prepared"] == 1 and jobs_and_usage() == (1, 1)
    if changed:
        save_count(3, revision + 1)
        assert jobs_and_usage() == (1, 1) and len(stage_transport["calls"]) == 1
        assert advance_one()  # Parent change invalidates this submission's bound plan.
        assert not advance_one()
        assert snapshot()["status"] == "blocked" and snapshot()["prepared"] == 1
        assert jobs_and_usage() == (1, 1)
        assert [c["study_block"]["question_count"] for c in stage_transport["calls"]] == [2]
        with DB() as db:
            day = db.get(SchoolDay, study["day_id"])
            remaining = next(b for b in day.learning_plan["blocks"] if b["id"] == second)
            assert not remaining.get("job_id") and not remaining.get("unit_id")
            assert db.get(LearningUnit, prior).active_seconds == 0
    else:
        following = process_block(second)
        assert following != prior and snapshot()["prepared"] == 2 and jobs_and_usage() == (2, 2)
        assert [c["study_block"]["question_count"] for c in stage_transport["calls"]] == [5, 5]
    with DB() as db:
        assert db.scalar(select(func.count()).select_from(Attempt)) == 0


def test_automatic_round_concurrent_workers_reserve_only_once(study):
    from schulpilot.school_preparation import advance_auto_rounds

    arm_automatic_rounds(study)
    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(advance_auto_rounds, [study["day_id"]] * 2))
    assert sorted(results) == [False, True]
    with DB() as db:
        assert db.scalar(select(func.count()).select_from(Job)) == 1
        assert db.scalar(select(func.count()).select_from(Usage)) == 1


def test_automatic_round_respects_existing_rate_limit_without_paid_retry(study):
    from schulpilot.db import RateBucket
    from schulpilot.school_preparation import advance_auto_rounds

    arm_automatic_rounds(study)
    with DB.begin() as db:
        state = db.get(SchoolDay, study["day_id"]).preparation
        tick = int(now()) // 600
        db.add(RateBucket(id=f"study:{state['user_id']}:{tick}", count=12, expires=(tick + 1) * 600))
    assert advance_auto_rounds(study["day_id"])
    assert not advance_auto_rounds(study["day_id"])
    with DB() as db:
        automatic = db.get(SchoolDay, study["day_id"]).preparation["auto_rounds"]
        assert automatic["status"] == "pending"
        assert automatic["retry_after"] > now()
        assert db.scalar(select(func.count()).select_from(Job)) == 0
        assert db.scalar(select(func.count()).select_from(Usage)) == 0


def test_automatic_round_changed_source_blocks_start(study, stage_transport):
    from schulpilot.school_preparation import advance_auto_rounds

    arm_automatic_rounds(study)
    assert advance_auto_rounds(study["day_id"])
    job_id = finish()
    with DB.begin() as db:
        unit_id = db.get(Job, job_id).result["unit_id"]
        db.get(Material, study["materials"][0]).revision += 1
    response = study["client"].post(f"/api/units/{unit_id}/start")
    assert response.status_code == 409
    with DB() as db:
        assert db.scalar(select(func.count()).select_from(Attempt)) == 0


def test_automatic_round_changed_source_preserves_prior_answer(study, stage_transport):
    from schulpilot.school_preparation import advance_auto_rounds

    arm_automatic_rounds(study)
    assert advance_auto_rounds(study["day_id"])
    job_id = finish()
    with DB() as db:
        unit_id = db.get(Job, job_id).result["unit_id"]
    assert study["client"].post(f"/api/units/{unit_id}/start").status_code == 200
    assert study["client"].post(f"/api/units/{unit_id}/questions/q1/answer", json={"answer": "Ein Stern"}).status_code == 200
    with DB.begin() as db:
        db.get(Material, study["materials"][0]).revision += 1
    assert study["client"].post(f"/api/units/{unit_id}/questions/q2/answer", json={"answer": "Ein Stern"}).status_code == 409
    with DB() as db:
        assert db.scalar(select(func.count()).select_from(Attempt)) == 1


def test_five_confirmed_pages_plan_twenty_questions_without_generating_or_writing_on_get(api, study):
    with DB() as db:
        initial = copy.deepcopy(db.get(SchoolDay, study["day_id"]).learning_plan)
        assert not initial
    for actor in (api, study["client"]):
        response = actor.get(path(study))
        assert response.status_code == 200 and response.json()["available"] is False
    with DB() as db:
        assert db.get(SchoolDay, study["day_id"]).learning_plan == initial
        assert db.scalar(select(func.count()).select_from(Job)) == 0
    planned = create(study)
    assert planned["total_questions"] == 20
    assert planned["completed_questions"] == planned["ready_questions"] == 0
    assert len(planned["blocks"]) == 5
    assert all(2 <= block["question_count"] <= 5 and block["status"] == "planned" for block in planned["blocks"])
    assert {block["phase"] for block in planned["blocks"]} == {"understand", "detective", "apply", "recall"}
    with DB() as db:
        snapshot = copy.deepcopy(db.get(SchoolDay, study["day_id"]).learning_plan)
        assert len(snapshot["extents"]) == 5 and all(e["word_count"] == 220 for e in snapshot["extents"])
    for _ in range(3):
        assert api.get(path(study)).json()["total_questions"] == 20
    with DB() as db:
        assert db.get(SchoolDay, study["day_id"]).learning_plan == snapshot
        assert db.scalar(select(func.count()).select_from(LearningUnit)) == 0
        assert db.scalar(select(func.count()).select_from(Usage)) == 0


@pytest.mark.parametrize("existing_plan", [False, True])
@pytest.mark.parametrize("problem", ["unconfirmed", "empty"])
def test_pending_source_review_is_actionable_without_replanning_or_generation(study, existing_plan, problem):
    if existing_plan:
        create(study)
    with DB.begin() as db:
        material = db.get(Material, study["materials"][1])
        material.revision += 1
        if problem == "unconfirmed":
            material.confirmed = False
        else:
            material.content = " "
        before = copy.deepcopy(db.get(SchoolDay, study["day_id"]).learning_plan)
    for _ in range(2):
        response = study["client"].get(path(study))
        assert response.status_code == 200
        data = response.json()
        assert data["pending_review_count"] == 1
        assert data["next_review_material_id"] == study["materials"][1]
        assert data["available"] is existing_plan and data["can_continue"] is False
        if existing_plan:
            assert data["stale"] is True and "offenen Heftseiten prüfen" in data["block_reason"]
    assert study["client"].post(path(study)).status_code == 409
    with DB() as db:
        assert db.get(SchoolDay, study["day_id"]).learning_plan == before
        for model in (Job, Usage, Attempt, Activity):
            assert db.scalar(select(func.count()).select_from(model)) == 0
    # Explicit source confirmation permits planning again, never a GET or retry.
    with DB.begin() as db:
        material = db.get(Material, study["materials"][1])
        material.confirmed = True
        material.content = "Die Sonne ist ein Stern. " * 44
    data = create(study)
    assert data["pending_review_count"] == 0 and data["next_review_material_id"] is None
    assert data["can_continue"] is True and data["stale"] is False


def test_parents_only_read_and_other_children_or_families_cannot_open_path(api, mailbox, study):
    planned = create(study)
    assert api.get(path(study)).status_code == 200
    assert api.post(path(study)).status_code == 403
    assert (
        api.post(
            f"/api/school-days/{study['day_id']}/blocks/{planned['next_block_id']}",
            headers={"Idempotency-Key": uuid.uuid4().hex},
        ).status_code
        == 403
    )
    create_child(api, study["parent"], "study-sibling")
    with TestClient(app, headers=HEADERS) as outsider:
        login = outsider.post(
            "/api/auth/login", json={"username": "study-sibling", "password": "secure-child-pass-123"}
        )
        outsider.headers["Authorization"] = "Bearer " + login.json()["token"]
        assert outsider.get(path(study)).status_code == 404
        assert outsider.post(path(study)).status_code == 404
        register(outsider, mailbox, "foreign-study-parent@example.org")
        assert outsider.get(path(study)).status_code == 404


def test_one_small_stage_is_persisted_and_progress_comes_from_saved_answers(api, study, stage_transport):
    planned = create(study)
    block = planned["next_block_id"]
    key = uuid.uuid4().hex
    queued = generate(study, block, key)
    assert queued.status_code == 202, queued.text
    assert generate(study, block, key).json()["id"] == queued.json()["id"]
    assert generate(study, planned["blocks"][1]["id"]).status_code == 409
    assert api.get(path(study)).json()["blocks"][0]["status"] == "generating"
    finish()
    current = api.get(path(study)).json()
    assert current["total_questions"] == 20 and current["ready_questions"] == 4 and current["completed_questions"] == 0
    unit_id = current["blocks"][0]["unit_id"]
    assert unit_id
    with DB() as db:
        unit = db.get(LearningUnit, unit_id)
        assert len(unit.questions) == 4 and unit.round_kind == "study_block"
        assert db.scalar(select(UnitSource).where(UnitSource.unit_id == unit_id)).material_id == study["materials"][0]
        assert db.scalar(select(func.count()).select_from(Usage)) == 1
    assert generate(study, block, key).json()["id"] == queued.json()["id"]
    assert len(stage_transport["calls"]) == 1
    assert study["client"].post(f"/api/units/{unit_id}/start").status_code == 200
    for index in range(4):
        response = study["client"].post(
            f"/api/units/{unit_id}/questions/q{index + 1}/answer", json={"answer": "Ein Stern"}
        )
        assert response.status_code == 200, response.text
        if index == 0:
            partial = api.get(path(study)).json()
            assert partial["completed_questions"] == 1
            assert partial["ready_questions"] == 3
            assert partial["blocks"][0]["status"] == "ready"
    complete = api.get(path(study)).json()
    assert complete["completed_questions"] == 4 and complete["ready_questions"] == 0
    assert complete["blocks"][0]["status"] == "completed" and complete["next_block_id"] == planned["blocks"][1]["id"]
    with DB() as db:
        assert db.scalar(select(func.count()).select_from(Attempt)) == 4


def test_parent_subject_counts_reach_saved_stages_without_rewriting_progress(api, study, stage_transport, monkeypatch):
    from schulpilot import coaching, learning
    from schulpilot.db import Subject

    # The unrelated after-answer coaching job would block the next explicit
    # stage while queued; neither its scheduler nor its provider is under test.
    monkeypatch.setattr(coaching, "schedule", lambda *_args, **_kwargs: None)
    kid = study["client"]
    child_id = study["child"]["id"]
    with DB.begin() as db:
        subjects = {
            label: db.scalar(select(Subject.id).where(Subject.title == label, Subject.owner_family_id.is_(None)))
            for label in ("Geschichte", "Mathematik", "Biologie")
        }
        assert None not in subjects.values() and len(set(subjects.values())) == 3
        for material_id, label in zip(
            study["materials"], ["Geschichte", "Geschichte", "Mathematik", "Mathematik", "Biologie"], strict=True
        ):
            material = db.get(Material, material_id)
            material.subject, material.subject_id = label, subjects[label]
        child = db.get(Child, child_id)
        revision = child.preferences_revision
        original = dict(child.preferences)

    def save_counts(counts, revision):
        response = api.put(f"/api/children/{child_id}/preferences",
                           json={**original, "subject_question_counts": counts},
                           headers={"If-Match": str(revision)})
        assert response.status_code == 200, response.text
        assert response.json()["subject_question_counts"] == counts

    def work_counts():
        with DB() as db:
            return tuple(db.scalar(select(func.count()).select_from(model)) for model in (Job, Usage, LearningUnit))

    def publish(block, count):
        queued = generate(study, block)
        assert queued.status_code == 202, queued.text
        assert finish() == queued.json()["id"]
        block_now = next(b for b in kid.get(path(study)).json()["blocks"] if b["id"] == block)
        assert block_now["status"] == "ready" and block_now["question_count"] == count, block_now
        unit_id = block_now["unit_id"]
        response = kid.get(f"/api/units/{unit_id}")
        assert response.status_code == 200, response.text
        assert len(response.json()["questions"]) == count
        with DB() as db:
            unit = db.get(LearningUnit, unit_id)
            assert (unit.round_kind, unit.status, unit.active_seconds, len(unit.questions)) == (
                "study_block", "not_started", 0, count
            )
        return unit_id

    # Read the unset baseline from the ordinary planner before an explicit
    # preference exists. Neither planning nor saving alone requests an AI job.
    unset = create(study)
    assert work_counts() == (0, 0, 0) and stage_transport["calls"] == []
    baseline = next(b["question_count"] for b in unset["blocks"] if b["title"] == "Weltraum 5")
    assert baseline == 4
    counts = {subjects["Geschichte"]: 2, subjects["Mathematik"]: 5}
    save_counts(counts, revision)
    assert work_counts() == (0, 0, 0) and stage_transport["calls"] == []
    plan = create(study)
    history = [b for b in plan["blocks"] if b["title"] in ("Weltraum 1", "Weltraum 2")]
    math = next(b for b in plan["blocks"] if b["title"] == "Weltraum 3")
    biology = next(b for b in plan["blocks"] if b["title"] == "Weltraum 5")
    first, second = history[:2]
    assert first["id"] != second["id"] and first["phase"] != second["phase"]
    assert (first["question_count"], second["question_count"], math["question_count"], biology["question_count"]) == (
        2, 2, 5, baseline
    )
    prior_unit = publish(first["id"], 2)
    assert kid.post(f"/api/units/{prior_unit}/start").status_code == 200
    timestamp = learning.now()
    with monkeypatch.context() as clock:
        clock.setattr(learning, "now", lambda: timestamp + 18)
        heartbeat = kid.post(f"/api/units/{prior_unit}/heartbeat", json={})
    assert heartbeat.status_code == 200 and heartbeat.json()["active_seconds_approx"] >= 18
    for question in ("q1", "q2"):
        answered = kid.post(f"/api/units/{prior_unit}/questions/{question}/answer", json={"answer": "Ein Stern"})
        assert answered.status_code == 200, answered.text

    def progress():
        with DB() as db:
            unit = db.get(LearningUnit, prior_unit)
            answers = tuple((a.id, a.question_id, a.answer, a.outcome) for a in db.scalars(
                select(Attempt).where(Attempt.unit_id == prior_unit).order_by(Attempt.question_id)
            ))
            return unit.status, unit.active_seconds, tuple(q["id"] for q in unit.questions), answers

    preserved = progress()
    assert preserved[0] == "completed" and preserved[1] >= 18
    assert [(a[1], a[2], a[3]) for a in preserved[3]] == [
        ("q1", "Ein Stern", "correct"), ("q2", "Ein Stern", "correct"),
    ]
    still_planned = next(b for b in kid.get(path(study)).json()["blocks"] if b["id"] == second["id"])
    assert still_planned["status"] == "planned" and not still_planned["unit_id"] and not still_planned["job_id"]

    save_counts({**counts, subjects["Geschichte"]: 3}, revision + 1)
    assert work_counts() == (1, 1, 1) and len(stage_transport["calls"]) == 1
    assert progress() == preserved
    publish(second["id"], 3)
    publish(math["id"], 5)
    publish(biology["id"], baseline)
    assert [call["study_block"]["question_count"] for call in stage_transport["calls"]] == [2, 3, 5, baseline]
    assert work_counts() == (4, 4, 4)
    assert progress() == preserved


def test_selecting_another_subject_does_not_bypass_its_own_previous_stage(study, stage_transport, monkeypatch):
    with DB.begin() as db:
        for material_id in study["materials"][3:]:
            material = db.get(Material, material_id)
            material.subject = "Geschichte"
    planned = create(study)
    with DB() as db:
        blocks = copy.deepcopy(db.get(SchoolDay, study["day_id"]).learning_plan["blocks"])
    first_subject = [b for b in blocks if b["subject"] == "Sachunterricht"]
    other_subject = [b for b in blocks if b["subject"] == "Geschichte"]
    assert len(first_subject) >= 2 and len(other_subject) >= 2
    assert planned["next_block_id"] == first_subject[0]["id"]
    assert generate(study, first_subject[1]["id"]).status_code == 409
    assert generate(study, other_subject[1]["id"]).status_code == 409
    def fail(*_args):
        raise ProviderError("Künstlicher Testfehler.")

    monkeypatch.setattr(study_path, "request_provider", fail)
    for _ in range(3):
        assert generate(study, first_subject[0]["id"]).status_code == 202
        finish()
    blocked = study["client"].get(path(study)).json()
    assert blocked["technical_review_required"] is True
    assert generate(study, first_subject[0]["id"]).status_code == 409
    response = generate(study, other_subject[0]["id"])
    assert response.status_code == 202, response.text
    with DB() as db:
        job = db.get(Job, response.json()["id"])
        assert job.payload["block_id"] == other_subject[0]["id"]
        assert db.scalar(select(func.count()).select_from(Usage)) == 4


@pytest.mark.parametrize("when", ["before", "during"])
@pytest.mark.parametrize("change", ["source", "planning"])
def test_sources_and_parent_planning_are_checked_before_and_after_generation(api, study, stage_transport, when, change):
    block = create(study)["next_block_id"]
    assert generate(study, block).status_code == 202

    def changed():
        with DB.begin() as db:
            if change == "source":
                db.get(Material, study["materials"][0]).revision += 1
            else:
                child = db.get(Child, study["child"]["id"])
                child.preferences = {
                    **child.preferences,
                    "pause_until": (local_day(child) + timedelta(days=2)).isoformat(),
                }

    if when == "before":
        changed()
    else:
        stage_transport["effect"] = changed
    finish()
    with DB() as db:
        job = db.scalar(select(Job).where(Job.kind == "study_block"))
        assert job.status == "failed"
        assert db.scalar(select(func.count()).select_from(LearningUnit)) == 0
        usage = db.scalar(select(Usage))
        assert usage.cost_micros == 0
        assert usage.status == ("failed_billed" if when == "during" else "failed_not_sent")
    assert len(stage_transport["calls"]) == (1 if when == "during" else 0)
    current = api.get(path(study)).json()
    assert current["can_continue"] is (change == "planning")
    assert current["stale"] is (change == "source")


def test_parent_assignments_keep_priority_without_blocking_voluntary_stage(study):
    with DB.begin() as db:
        child = db.get(Child, study["child"]["id"])
        child.preferences = {**child.preferences, "daily_minutes": 20}
        for index in range(2):
            db.add(
                Assignment(
                    child_id=child.id,
                    kind="parent",
                    subject="Deutsch",
                    topic=f"Pflichtauftrag {index + 1}",
                    note="Künstlicher Elternauftrag",
                    mandatory=True,
                )
            )
    planned = create(study)
    assert planned["can_continue"] is True
    assert generate(study, planned["next_block_id"]).status_code == 202
    with DB() as db:
        assert db.scalar(select(func.count()).select_from(Usage)) == 1
        assert db.scalar(select(func.count()).select_from(Assignment).where(Assignment.done.is_(False))) == 2
        assert db.scalar(select(func.count()).select_from(Attempt)) == 0


@pytest.mark.parametrize("quota_exhausted", [False, True])
def test_voluntary_stage_ignores_time_schedule_but_preserves_provider_quota(study, stage_transport, quota_exhausted):
    with DB.begin() as db:
        child = db.get(Child, study["child"]["id"])
        child.preferences = {
            "weekdays": [],
            "subject_days": {"Sachunterricht": [(local_day(child).weekday() + 1) % 7]},
            "pause_until": (local_day(child) + timedelta(days=3)).isoformat(),
            "daily_minutes": 5,
            "weekly_minutes": 5,
            "session_minutes": 5,
        }
        db.add(Activity(child_id=child.id, kind="active_time", detail={"seconds": 7200}, created=int(now())))
        if quota_exhausted:
            db.get(Family, child.family_id).call_limit = 0
    current = create(study)
    assert current["can_continue"] is True and current["block_reason"] is None
    result = generate(study, current["next_block_id"])
    assert result.status_code == (429 if quota_exhausted else 202), result.text
    if not quota_exhausted:
        finish()
    with DB() as db:
        assert db.scalar(select(func.count()).select_from(Attempt)) == 0
        assert db.scalar(select(func.count()).select_from(Usage)) == int(not quota_exhausted)
        assert db.scalar(select(func.count()).select_from(LearningUnit)) == int(not quota_exhausted)
    assert len(stage_transport["calls"]) == int(not quota_exhausted)


@pytest.mark.parametrize("change", ["provider", "privacy", "entitlement"])
def test_configuration_privacy_and_family_access_are_checked_after_response(study, stage_transport, change):
    block = create(study)["next_block_id"]
    assert generate(study, block).status_code == 202

    def changed():
        with DB.begin() as db:
            if change == "provider":
                db.get(ProviderConfig, 1).revision += 1
            elif change == "privacy":
                db.get(ProviderConfig, 1).privacy_approved = False
            else:
                family = db.get(Family, study["parent"]["families"][0]["id"])
                family.commerce_required = True

    stage_transport["effect"] = changed
    finish()
    with DB() as db:
        assert db.scalar(select(Job).where(Job.kind == "study_block")).status == "failed"
        assert db.scalar(select(func.count()).select_from(LearningUnit)) == 0
        assert db.scalar(select(Usage)).cost_micros == 0


def test_parallel_stage_requests_reserve_only_once(study, stage_transport):
    block = create(study)["next_block_id"]
    key = uuid.uuid4().hex
    with ThreadPoolExecutor(max_workers=4) as pool:
        responses = list(pool.map(lambda _: generate(study, block, key), range(6)))
    assert all(response.status_code == 202 for response in responses)
    assert len({response.json()["id"] for response in responses}) == 1
    with DB() as db:
        assert db.scalar(select(func.count()).select_from(Usage)) == 1
    finish()
    assert len(stage_transport["calls"]) == 1


def test_three_explicit_failures_stop_without_automatic_retries(study, stage_transport, monkeypatch):
    calls = []

    def unavailable(*args):
        calls.append(True)
        raise ProviderError("Künstlicher Testfehler, kein echter Anbieteraufruf.")

    monkeypatch.setattr(study_path, "request_provider", unavailable)
    block = create(study)["next_block_id"]
    for _ in range(3):
        response = generate(study, block)
        assert response.status_code == 202
        finish()
    assert len(calls) == 3
    assert generate(study, block).status_code == 409
    with DB() as db:
        assert db.scalar(select(func.count()).select_from(Usage)) == 3
        assert db.scalar(select(func.count()).select_from(LearningUnit)) == 0
        assert db.scalar(select(func.count()).select_from(Activity).where(Activity.kind == "unit_created")) == 0


@pytest.mark.parametrize("phase", ["understand", "detective", "apply", "recall"])
def test_task_briefs_prioritize_unasked_literal_passages_and_different_thinking(phase):
    from types import SimpleNamespace

    old = "Die Sonne ist ein Stern."
    new = "Das Mondlicht ist zurückgeworfenes Sonnenlicht."
    material = SimpleNamespace(content=old + "\n" + new)
    briefs = study_path.task_briefs([material], ["Die Sonne ist ein Stern: Was ist die Sonne?"], phase, 3)
    assert len(briefs) == 3
    assert [b["number"] for b in briefs] == [1, 2, 3]
    assert briefs[0]["source_excerpt"] == new
    assert {b["source_excerpt"] for b in briefs} == {old, new}
    assert len({b["action"] for b in briefs}) == 3
    assert all(b["source_excerpt"] in material.content for b in briefs)
    assert [b["action"] for b in briefs] == list(study_path.STAGE_ACTIONS[phase])


@pytest.mark.parametrize("existing", [False, True])
def test_duplicate_questions_are_rejected_without_replacement_or_losing_old_answers(
    study, stage_transport, monkeypatch, existing
):
    block = create(study)["next_block_id"]
    previous = "Was ist die Sonne?"
    old_id = None
    if existing:
        question = {
            "id": "old",
            "type": "choice",
            "prompt": previous,
            "options": ["Ein Stern", "Ein Planet"],
            "answer": "Ein Stern",
            "accepted": [],
            "hints": ["Lies den Satz zur Sonne."],
            "explanation": "Die Sonne ist ein Stern.",
        }
        with DB.begin() as db:
            unit = LearningUnit(
                child_id=study["child"]["id"],
                school_day_id=study["day_id"],
                subject="Sachunterricht",
                topic="Gespeicherte Runde",
                explanation="Die Sonne ist ein Stern.",
                questions=[question],
                status="completed",
                completed=int(now()),
                synthetic=False,
                provider="fixture",
            )
            db.add(unit)
            db.flush()
            old_id = unit.id
            db.add(Attempt(unit_id=unit.id, question_id="old", answer="Ein Stern", outcome="correct", assisted=False))
    original = study_path.request_provider

    def repeat(config, function, payload):
        assert len(payload["study_block"]["tasks"]) == payload["study_block"]["question_count"]
        result = original(config, function, payload)
        if existing:
            assert payload["previous_prompts"] == [previous]
            result.data["questions"][0]["prompt"] = "  WAS ist die Sonne! "
        else:
            result.data["questions"][1]["prompt"] = result.data["questions"][0]["prompt"]
        return result

    monkeypatch.setattr(study_path, "request_provider", repeat)
    assert generate(study, block).status_code == 202
    finish()
    assert len(stage_transport["calls"]) == 1
    with DB() as db:
        job = db.scalar(select(Job).where(Job.kind == "study_block"))
        assert job.status == "failed" and "wiederholt" in job.error
        assert db.scalar(select(func.count()).select_from(LearningUnit)) == int(existing)
        assert db.scalar(select(Usage)).cost_micros == 0
        if existing:
            assert db.get(LearningUnit, old_id).questions == [question]
            attempt = db.scalar(select(Attempt).where(Attempt.unit_id == old_id))
            assert attempt.answer == "Ein Stern" and attempt.outcome == "correct" and not attempt.assisted


def test_repeated_long_choice_bank_is_not_published_as_a_study_stage(study, stage_transport, monkeypatch):
    block = create(study)["next_block_id"]
    original = study_path.request_provider

    def repetitive(config, function, payload):
        result = original(config, function, payload)
        assert len(result.data["questions"]) >= 3
        options = ["Der Stern strahlt selbst Licht aus", "Der Planet leuchtet nur durch fremdes Licht"]
        for index, question in enumerate(result.data["questions"]):
            question["options"] = options if index % 2 else list(reversed(options))
            question["answer"] = options[index % 2]
        return result

    monkeypatch.setattr(study_path, "request_provider", repetitive)
    assert generate(study, block).status_code == 202
    finish()
    assert len(stage_transport["calls"]) == 1
    with DB() as db:
        job = db.scalar(select(Job).where(Job.kind == "study_block"))
        assert job.status == "failed" and "denselben langen Antwortmöglichkeiten" in job.error
        assert db.scalar(select(func.count()).select_from(LearningUnit)) == 0
        assert db.scalar(select(Usage)).cost_micros == 0


def ready_recall(study):
    block = create(study)["next_block_id"]
    with DB.begin() as db:
        day = db.get(SchoolDay, study["day_id"])
        value = copy.deepcopy(day.learning_plan)
        value["blocks"][0].update(phase="recall", label="Erinnern")
        day.learning_plan = value
    assert generate(study, block).status_code == 202
    finish()
    return study["client"].get(path(study)).json()["blocks"][0]["unit_id"]


def test_recall_starts_without_preexposed_solution_and_requested_explanation_counts_as_help(
    api, study, stage_transport
):
    unit_id = ready_recall(study)
    client = study["client"]
    before = client.get(f"/api/units/{unit_id}").json()
    assert before["round_kind"] == "study_recall" and before["introduction_seen"] is True
    assert before["explanation"] == ""
    assert api.get(f"/api/units/{unit_id}").json()["explanation"]
    active = client.post(f"/api/units/{unit_id}/start")
    assert active.status_code == 200 and active.json()["explanation"] == ""
    with DB() as db:
        assert not db.scalar(select(Activity.id).where(Activity.unit_id == unit_id, Activity.kind == "explanation"))
    help_response = client.post(f"/api/units/{unit_id}/explanation")
    assert help_response.status_code == 200 and help_response.json()["explanation"]
    for index in range(4):
        response = client.post(f"/api/units/{unit_id}/questions/q{index + 1}/answer", json={"answer": "Ein Stern"})
        assert response.status_code == 200, response.text
        assert response.json()["assisted"] is True
    completed = client.get(f"/api/units/{unit_id}").json()
    assert completed["status"] == "completed" and completed["explanation"]


def test_recall_still_rejects_changed_sources_during_learning(study, stage_transport):
    unit_id = ready_recall(study)
    assert study["client"].post(f"/api/units/{unit_id}/start").status_code == 200
    with DB.begin() as db:
        db.get(Material, study["materials"][0]).revision += 1
    response = study["client"].post(f"/api/units/{unit_id}/questions/q1/answer", json={"answer": "Ein Stern"})
    assert response.status_code == 409
    with DB() as db:
        assert not db.scalar(select(Attempt.id).where(Attempt.unit_id == unit_id))


def _photosynthesis_stage(study, count):
    from schulpilot.biology_followup_plan import ENTRY_PROMPTS
    from test_biology_first_entry_plan import CONTENT

    return _subject_stage(study, count, "Biologie", "Fotosynthese", CONTENT, ENTRY_PROMPTS,
                          ("Wurzeln", "Wachstum und Energie"))


def _physics_stage(study, count):
    from schulpilot.physics_circuit_followup_plan import ENTRY_PROMPTS
    from test_physics_circuit_followup_plan import CONTENT

    return _subject_stage(study, count, "Physik", "Stromkreis", CONTENT, ENTRY_PROMPTS,
                          ("Batterie, Lampe und Leitungen", "Geschlossen"))


def _subject_stage(study, count, subject_name, topic, content, entry_prompts, entry_answers):
    from schulpilot.db import Subject

    with DB.begin() as db:
        source = db.get(Material, study["materials"][0])
        child = db.get(Child, source.child_id)
        subject = db.scalar(select(Subject).where(Subject.title == subject_name, Subject.owner_family_id.is_(None)))
        assert subject is not None
        child.preferences = {**child.preferences, "subject_question_counts": {subject.id: count}}
        # Fill the artificial page enough for the ordinary planner to offer
        # a next stage after crediting both earlier questions. These repeated
        # headings are never considered new subject evidence.
        source.subject, source.topic, source.subject_id = subject_name, topic, subject.id
        source.content = content + "\n" + ("Künstliches Glossar für die lokale Übung ohne weitere Sachbelege.\n" * 36)
        # The remaining pages belong to no school day in this isolated test.
        for material_id in study["materials"][1:]:
            db.get(Material, material_id).school_day_id = None
        entry = LearningUnit(child_id=source.child_id, school_day_id=source.school_day_id,
                             material_id=source.id, status="completed", completed=int(now()), subject=source.subject,
                             topic=source.topic, explanation="Künstliche Vorrunde.", provider="local",
                             questions=[{"id": f"entry-{index}", "prompt": prompt, "type": "short",
                                         "answer": answer, "options": [], "accepted": [], "hints": [],
                                         "explanation": "Auf der künstlichen Heftseite belegt."}
                                        for index, (prompt, answer) in enumerate(zip(
                                            entry_prompts, entry_answers, strict=True))])
        db.add(entry)
        db.flush()
        db.add(UnitSource(unit_id=entry.id, material_id=source.id, revision=source.revision))
        old = Attempt(unit_id=entry.id, question_id="entry-0", answer="Testantwort", outcome="correct")
        db.add(old)
        db.add(Attempt(unit_id=entry.id, question_id="entry-1", answer=entry_answers[1], outcome="correct"))
        db.flush()
        old_id = old.id
    plan = create(study)
    block = next(b for b in plan["blocks"] if b["id"] == plan["next_block_id"])
    assert block["phase"] == "understand" and block["question_count"] == count
    return block["id"], old_id


@pytest.mark.parametrize("count", (3, 4, 5))
def test_verified_longer_photosynthesis_uses_normal_manual_stage(study, stage_transport, monkeypatch, count):
    from schulpilot.config import settings
    from schulpilot.db import UsageBucket
    from schulpilot.visual_reference_models import UnitVisualSnapshot

    monkeypatch.setattr(study_path, "settings", replace(settings, extended_biology_study_enabled=True))
    block, old_id = _photosynthesis_stage(study, count)
    key = uuid.uuid4().hex
    queued = generate(study, block, key)
    assert queued.status_code == 202, queued.text
    identifier = finish()
    assert identifier == queued.json()["id"]
    replay = generate(study, block, key)
    assert replay.status_code == 202 and replay.json()["id"] == identifier
    assert stage_transport["calls"] == []
    with DB() as db:
        job = db.get(Job, identifier)
        assert job.status == "completed", job.error
        uid = job.result["unit_id"]
        unit = db.get(LearningUnit, uid)
        assert unit.provider == "local" and len(unit.questions) == count
        first = unit.questions[0]
        visual = db.get(UnitVisualSnapshot, uid)
        assert visual.status == "ready" and len(visual.question_steps) == count
        usage = db.scalar(select(Usage).where(Usage.job_id == identifier))
        assert (usage.status, usage.cost_source, usage.input_tokens, usage.output_tokens, usage.cost_micros) == (
            "completed", "cancelled", 0, 0, 0)
        assert usage.bucket_ids
        for name in usage.bucket_ids:
            bucket = db.get(UsageBucket, name)
            assert (bucket.known_cost_micros, bucket.unknown_calls, bucket.encumbered_micros) == (0, 0, 0)
        assert db.get(Attempt, old_id).answer == "Testantwort"
    url = f"/api/units/{uid}"
    page = study["client"].get(url)
    assert page.status_code == 200 and len(page.json()["questions"]) == count
    assert all(not {"answer", "hints"} & q.keys() and not q["explanation_steps"] for q in page.json()["questions"])
    assert study["client"].post(f"{url}/start").status_code == 200
    answered = study["client"].post(f"{url}/questions/{first['id']}/answer", json={"answer": first["answer"]})
    assert answered.status_code == 200, answered.text
    reopened = study["client"].get(url).json()["questions"]
    assert reopened[0]["explanation_steps"] and len(reopened[0]["attempts"]) == 1
    assert all(not q["explanation_steps"] for q in reopened[1:])


@pytest.mark.parametrize("automatic,count,enabled", [(False, 4, False), (False, 2, True), (True, 4, True)])
def test_longer_photosynthesis_gate_leaves_other_stage_dispatch_unchanged(study, stage_transport, monkeypatch,
                                                                          automatic, count, enabled):
    from schulpilot.config import settings

    monkeypatch.setattr(study_path, "settings", replace(settings, extended_biology_study_enabled=enabled))
    block, _ = _photosynthesis_stage(study, count)
    queued = generate(study, block)
    assert queued.status_code == 202, queued.text
    if automatic:
        with DB.begin() as db:
            job = db.get(Job, queued.json()["id"])
            job.payload = {**job.payload, "automatic_study_stage": True}
    finish()
    assert len(stage_transport["calls"]) == 1
    assert stage_transport["calls"][0]["study_block"]["question_count"] == count


@pytest.mark.parametrize("change", ("source", "history", "session"))
def test_longer_photosynthesis_refuses_changed_publication_context(study, stage_transport, monkeypatch, change):
    from schulpilot import providers
    from schulpilot.config import settings
    from schulpilot.db import Session

    monkeypatch.setattr(study_path, "settings", replace(settings, extended_biology_study_enabled=True))
    block, old_id = _photosynthesis_stage(study, 4)
    queued = generate(study, block)
    assert queued.status_code == 202, queued.text
    identifier = queued.json()["id"]
    validate = providers.validate_choice_variety

    def change_after_render(questions):
        validate(questions)
        with DB.begin() as db:
            if change == "source":
                page = db.get(Material, study["materials"][0])
                page.revision += 1
            elif change == "session":
                job = db.get(Job, identifier)
                db.get(Session, job.payload["study_authority"]["session_id"]).revoked = True
            else:
                entry = db.get(LearningUnit, db.get(Attempt, old_id).unit_id)
                db.add(LearningUnit(child_id=entry.child_id, school_day_id=entry.school_day_id,
                                    subject="Biologie", topic="Weitere Runde", explanation="Künstlicher Verlauf.",
                                    provider="local", questions=[{"id": "late", "prompt": questions[0]["prompt"]}]))

    monkeypatch.setattr(providers, "validate_choice_variety", change_after_render)
    finish()
    assert stage_transport["calls"] == []
    with DB() as db:
        job = db.get(Job, identifier)
        assert job.status == "failed" and not job.result
        usage = db.scalar(select(Usage).where(Usage.job_id == identifier))
        assert (usage.status, usage.cost_micros) == ("failed_not_sent", 0)
        plan = db.get(SchoolDay, study["day_id"]).learning_plan
        assert not next(b for b in plan["blocks"] if b["id"] == block)["unit_id"]
        assert db.get(Attempt, old_id).answer == "Testantwort"


@pytest.mark.parametrize("count", (3, 4, 5))
def test_automatic_scheduler_saves_verified_longer_photosynthesis(study, stage_transport, monkeypatch, count):
    from schulpilot.config import settings
    from schulpilot.school_preparation import advance_auto_rounds
    from schulpilot.visual_reference_models import UnitVisualSnapshot

    monkeypatch.setattr(study_path, "settings", replace(settings, extended_biology_auto_study_enabled=True))
    block, old_id = _photosynthesis_stage(study, count)
    arm_automatic_rounds(study)
    assert advance_auto_rounds(study["day_id"])
    assert not advance_auto_rounds(study["day_id"])
    identifier = finish()
    assert advance_auto_rounds(study["day_id"])
    assert stage_transport["calls"] == []
    with DB() as db:
        job = db.get(Job, identifier)
        assert job.status == "completed", job.error
        assert job.payload["automatic_study_stage"] is True and job.payload["block_id"] == block
        assert job.payload["automatic_evidence_observation"]["consistency"] == "best_effort"
        unit = db.get(LearningUnit, job.result["unit_id"])
        assert (unit.provider, unit.status, unit.introduction_seen, len(unit.questions)) == (
            "local", "not_started", False, count)
        assert db.get(UnitVisualSnapshot, unit.id).status == "ready"
        assert not db.scalar(select(Attempt.id).where(Attempt.unit_id == unit.id))
        assert db.get(Attempt, old_id).answer == "Testantwort"
        usage = db.scalar(select(Usage).where(Usage.job_id == identifier))
        assert (usage.status, usage.cost_source, usage.cost_micros) == ("completed", "cancelled", 0)
        auto = db.get(SchoolDay, study["day_id"]).preparation["auto_rounds"]
        assert auto["status"] == "pending" and auto["position"] == 1 and auto["blocks"][0] == block
        assert db.scalar(select(func.count()).select_from(Job)) == 1


@pytest.mark.parametrize("condition", ("not_answered", "newer_wrong", "disabled", "changed_answer", "revoked"))
def test_automatic_longer_photosynthesis_requires_current_prior_answers(study, stage_transport, monkeypatch, condition):
    from schulpilot import providers
    from schulpilot.config import settings
    from schulpilot.db import Session
    from schulpilot.school_preparation import advance_auto_rounds

    monkeypatch.setattr(study_path, "settings", replace(settings,
        extended_biology_study_enabled=True, extended_biology_auto_study_enabled=condition != "disabled"))
    block, old_id = _photosynthesis_stage(study, 4)
    if condition in ("not_answered", "newer_wrong"):
        with DB.begin() as db:
            previous = db.get(Attempt, old_id)
            if condition == "not_answered":
                db.delete(previous)
            else:
                db.add(Attempt(unit_id=previous.unit_id, question_id=previous.question_id,
                               answer="Spätere Testantwort", outcome="incorrect", created=previous.created + 1))
    arm_automatic_rounds(study)
    assert advance_auto_rounds(study["day_id"])

    if condition in ("changed_answer", "revoked"):
        validate = providers.validate_choice_variety

        def corrected_after_local_render(questions):
            validate(questions)
            with DB.begin() as db:
                if condition == "changed_answer":
                    db.get(Attempt, old_id).outcome = "incorrect"
                else:
                    day = db.get(SchoolDay, study["day_id"])
                    target = next(b for b in day.learning_plan["blocks"] if b["id"] == block)
                    queued = db.get(Job, target["job_id"])
                    db.get(Session, queued.payload["study_authority"]["session_id"]).revoked = True

        monkeypatch.setattr(providers, "validate_choice_variety", corrected_after_local_render)
    identifier = finish()
    if condition not in ("changed_answer", "revoked"):
        assert len(stage_transport["calls"]) == 1
        assert stage_transport["calls"][0]["study_block"]["question_count"] == 4
        return
    assert stage_transport["calls"] == []
    with DB() as db:
        job = db.get(Job, identifier)
        assert job.status == "failed" and not job.result
        usage = db.scalar(select(Usage).where(Usage.job_id == identifier))
        assert (usage.status, usage.cost_micros) == ("failed_not_sent", 0)
        plan = db.get(SchoolDay, study["day_id"]).learning_plan
        assert not next(b for b in plan["blocks"] if b["id"] == block)["unit_id"]
        assert db.get(Attempt, old_id).outcome == ("incorrect" if condition == "changed_answer" else "correct")


@pytest.mark.parametrize("route", ("plan", "generate", "replay"))
@pytest.mark.parametrize("access", ("revoked", "expired"))
def test_waiting_study_path_writer_rechecks_access(study, route, access):
    from threading import Event

    from schulpilot.db import Session, engine
    from sqlalchemy import event, update
    from test_stage_evidence_writer_lock import wait_for_db_lock

    if engine.dialect.name != "postgresql":
        pytest.skip("requires PostgreSQL row-level locks")
    start_plan = create(study)
    block = start_plan["next_block_id"]
    key = uuid.uuid4().hex
    if route == "replay":
        first = generate(study, block, key)
        assert first.status_code == 202, first.text

    def snapshot(db):
        day = db.get(SchoolDay, study["day_id"])
        return (copy.deepcopy(day.learning_plan), set(db.scalars(select(Job.id))), set(db.scalars(select(Usage.id))))

    with DB() as db:
        initial = snapshot(db)

    def send():
        with TestClient(app, headers=dict(study["client"].headers)) as other:
            if route == "plan":
                return other.post(path(study))
            return generate({**study, "client": other}, block, key)

    waiting, writer_pid = Event(), []

    def sql_gate(_conn, cursor, statement, _parameters, _context, _executemany):
        if statement.lstrip().lower().startswith("update children"):
            writer_pid.append(cursor.connection.info.backend_pid)
            waiting.set()

    with DB() as holder:
        holder.execute(update(Child).where(Child.id == study["child"]["id"]).values(grade=Child.grade))
        actor_id = holder.get(Child, study["child"]["id"]).user_id
        event.listen(engine, "before_cursor_execute", sql_gate)
        try:
            with ThreadPoolExecutor(max_workers=1) as pool:
                future = pool.submit(send)
                try:
                    assert waiting.wait(8)
                    wait_for_db_lock(writer_pid[0])
                    with DB.begin() as revoker:
                        if access == "revoked":
                            revoker.execute(update(Session).where(Session.user_id == actor_id).values(revoked=True))
                        else:
                            family_id = study["parent"]["families"][0]["id"]
                            revoker.get(Family, family_id).expires = int(now()) - 1
                finally:
                    holder.rollback()
                response = future.result(timeout=15)
        finally:
            event.remove(engine, "before_cursor_execute", sql_gate)
            holder.rollback()
    assert response.status_code == (401 if access == "revoked" else 410), response.text
    with DB() as db:
        assert snapshot(db) == initial


@pytest.mark.parametrize("count", (3, 4, 5))
def test_verified_longer_physics_dispatches_locally_and_saves_visuals(study, stage_transport, monkeypatch, count):
    from schulpilot.config import settings
    from schulpilot.visual_reference_models import UnitVisualSnapshot

    monkeypatch.setattr(study_path, "settings", replace(settings, extended_physics_study_enabled=True))
    block, old_id = _physics_stage(study, count)
    key = uuid.uuid4().hex
    queued = generate(study, block, key)
    assert queued.status_code == 202, queued.text
    identifier = finish()
    assert identifier == queued.json()["id"]
    replay = generate(study, block, key)
    assert replay.status_code == 202 and replay.json()["id"] == identifier
    assert stage_transport["calls"] == []
    with DB() as db:
        job = db.get(Job, identifier)
        assert job.status == "completed", job.error
        uid = job.result["unit_id"]
        unit = db.get(LearningUnit, uid)
        assert unit.provider == "local" and len(unit.questions) == count
        visual = db.get(UnitVisualSnapshot, uid)
        assert visual.status == "ready" and len(visual.question_steps) == count
        usage = db.scalar(select(Usage).where(Usage.job_id == identifier))
        assert (usage.status, usage.cost_source, usage.cost_micros) == ("completed", "cancelled", 0)
        assert db.get(Attempt, old_id).answer == "Testantwort"
    page = study["client"].get(f"/api/units/{uid}")
    assert page.status_code == 200 and len(page.json()["questions"]) == count
    assert all(not {"answer", "hints"} & q.keys() and not q["explanation_steps"] for q in page.json()["questions"])


@pytest.mark.parametrize("case", ("off", "auto", "changed", "wrong", "wrong_late"))
def test_longer_physics_applies_only_to_explicit_fresh_local_plan(study, stage_transport, monkeypatch, case):
    from schulpilot import providers
    from schulpilot.config import settings
    from schulpilot.package_prepared_circuit import REFERENCE
    from schulpilot.school_preparation import advance_auto_rounds

    monkeypatch.setattr(study_path, "settings", replace(settings, extended_physics_study_enabled=case != "off"))
    block, old_id = _physics_stage(study, 4)
    if case == "auto":
        arm_automatic_rounds(study)
        assert advance_auto_rounds(study["day_id"])
    else:
        queued = generate(study, block)
        assert queued.status_code == 202, queued.text
    if case == "wrong":
        with DB.begin() as db:
            db.get(Attempt, old_id).outcome = "incorrect"
    if case in {"changed", "wrong_late"}:
        validate = providers.validate_choice_variety

        def changed_after_render(questions):
            validate(questions)
            with DB.begin() as db:
                if case == "changed":
                    db.get(Material, study["materials"][0]).revision += 1
                else:
                    db.get(Attempt, old_id).outcome = "incorrect"

        monkeypatch.setattr(providers, "validate_choice_variety", changed_after_render)
    identifier = finish()
    if case not in {"changed", "wrong_late"}:
        assert len(stage_transport["calls"]) == 1
        assert all(ref["id"] != REFERENCE for ref in stage_transport["calls"][0]["visual_context"]["references"])
        return
    assert stage_transport["calls"] == []
    with DB() as db:
        job = db.get(Job, identifier)
        assert job.status == "failed" and not job.result
        usage = db.scalar(select(Usage).where(Usage.job_id == identifier))
        assert (usage.status, usage.cost_micros) == ("failed_not_sent", 0)
        assert db.get(Attempt, old_id).answer == "Testantwort"
