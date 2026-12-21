"""Automatic study stages use a private changing-evidence guard; no real AI."""

import json
from types import SimpleNamespace

import pytest
from conftest import create_child
from schulpilot import schulbuddy, study_path
from schulpilot.db import DB, Activity, Attempt, Job, LearningUnit, Usage
from schulpilot.school_preparation import advance_auto_rounds
from sqlalchemy import func, select
from test_study_path import arm_automatic_rounds, finish, generate, path

pytest_plugins = ["test_study_path"]


def make_practice(db, child_id, subject="Sachunterricht"):
    unit = LearningUnit(child_id=child_id, subject=subject, topic="Künstlich", explanation="Künstlich",
                        questions=[{"id": "evidence", "type": "short", "prompt": "Test?", "answer": "ja",
                                    "options": [], "accepted": [], "hints": [], "explanation": "Test."}],
                        status="paused", provider="fixture", synthetic=False)
    db.add(unit)
    db.flush()
    return unit.id


def add_attempt(db, unit_id):
    db.add(Attempt(unit_id=unit_id, question_id="evidence", answer="KÜNSTLICHE PRIVATANTWORT",
                   outcome="incorrect", assisted=False, evaluation={"attempt_number": 1}))
    db.flush()


def test_auto_change_during_call_preserves_paid_usage_and_existing_evidence(study, stage_transport, monkeypatch):
    with DB.begin() as db:
        previous = make_practice(db, study["child"]["id"])
    arm_automatic_rounds(study)
    def changed():
        with DB.begin() as db:
            add_attempt(db, previous)
    stage_transport["effect"] = changed
    provider = study_path.request_provider
    def paid(*args, **kwargs):
        value = provider(*args, **kwargs)
        value.cost_micros, value.cost_source = 1234, "reported"
        return value
    monkeypatch.setattr(study_path, "request_provider", paid)
    assert advance_auto_rounds(study["day_id"])
    job_id = finish()
    with DB() as db:
        job = db.get(Job, job_id)
        usage = db.scalar(select(Usage).where(Usage.job_id == job_id))
        assert job.status == "failed" and "Lernstand" in job.error
        assert usage.status == "failed_billed" and usage.cost_micros == 1234
        assert db.scalar(select(func.count()).select_from(LearningUnit)) == 1
        assert db.scalar(select(func.count()).select_from(Attempt)) == 1
        assert "automatic_evidence_observation" not in job.payload
    assert len(stage_transport["calls"]) == 1
    advance_auto_rounds(study["day_id"])
    assert not advance_auto_rounds(study["day_id"])
    assert len(stage_transport["calls"]) == 1


def test_tutor_help_during_call_invalidates_new_auto_stage_without_retry(study, stage_transport, monkeypatch):
    with DB.begin() as db:
        previous = make_practice(db, study["child"]["id"])
        add_attempt(db, previous)
    arm_automatic_rounds(study)
    def helped():
        with DB.begin() as db:
            turn = SimpleNamespace(child_id=study["child"]["id"], id="synthetic-turn",
                                   scope={"unit_id": previous, "question_id": "evidence"})
            schulbuddy.record_help(db, turn, [db.get(LearningUnit, previous)], [], {"sources": []})
    stage_transport["effect"] = helped
    provider = study_path.request_provider
    def paid(*args, **kwargs):
        value = provider(*args, **kwargs)
        value.cost_micros, value.cost_source = 1234, "reported"
        return value
    monkeypatch.setattr(study_path, "request_provider", paid)
    assert advance_auto_rounds(study["day_id"])
    job_id = finish()
    with DB() as db:
        job = db.get(Job, job_id)
        usage = db.scalar(select(Usage).where(Usage.job_id == job_id))
        assert job.status == "failed" and "Lernstand" in job.error
        assert usage.status == "failed_billed" and usage.cost_micros == 1234
        assert db.scalar(select(func.count()).select_from(Attempt)) == 1
        assert db.scalar(select(func.count()).select_from(Activity).where(Activity.kind == "explanation")) == 1
        assert db.scalar(select(func.count()).select_from(LearningUnit)) == 1
    assert len(stage_transport["calls"]) == 1
    advance_auto_rounds(study["day_id"])
    assert not advance_auto_rounds(study["day_id"])
    assert len(stage_transport["calls"]) == 1


def test_auto_sibling_evidence_does_not_invalidate_or_expose_marker(api, study, stage_transport):
    sibling = create_child(api, study["parent"], username="evidence-sibling")
    with DB.begin() as db:
        other = make_practice(db, sibling["id"])
    arm_automatic_rounds(study)
    def changed():
        with DB.begin() as db:
            add_attempt(db, other)
    stage_transport["effect"] = changed
    assert advance_auto_rounds(study["day_id"])
    job_id = finish()
    with DB() as db:
        job = db.get(Job, job_id)
        assert job.status == "completed", job.error
        marker, unit_id = job.payload["automatic_evidence_observation"]["marker"], job.result["unit_id"]
        assert marker.keys() == {"version", "digest"}
    for endpoint in (f"/api/jobs/{job_id}", f"/api/units/{unit_id}", path(study)):
        response = study["client"].get(endpoint)
        assert response.status_code == 200
        assert marker["digest"] not in response.text and "automatic_evidence_observation" not in response.text
    assert "automatic_evidence_observation" not in json.dumps(stage_transport["calls"])


def test_manual_round_does_not_gain_automatic_evidence_guard(study, stage_transport):
    with DB.begin() as db:
        other = make_practice(db, study["child"]["id"])
    response = study["client"].post(path(study))
    assert response.status_code == 200
    block = response.json()["next_block_id"]
    def changed():
        with DB.begin() as db:
            add_attempt(db, other)
    stage_transport["effect"] = changed
    assert generate(study, block).status_code == 202
    job_id = finish()
    with DB() as db:
        job = db.get(Job, job_id)
        assert job.status == "completed", job.error
        assert "automatic_evidence_observation" not in job.payload


def test_legacy_auto_job_without_flag_keeps_original_behavior(study, stage_transport):
    with DB.begin() as db:
        prior = make_practice(db, study["child"]["id"])
    arm_automatic_rounds(study)
    assert advance_auto_rounds(study["day_id"])
    with DB.begin() as db:
        job = db.scalar(select(Job).where(Job.kind == "study_block", Job.status == "queued"))
        assert job is not None
        job.payload = {key: value for key, value in job.payload.items() if key != "automatic_study_stage"}

    def changed():
        with DB.begin() as db:
            add_attempt(db, prior)

    stage_transport["effect"] = changed
    job_id = finish()
    with DB() as db:
        job = db.get(Job, job_id)
        assert job.status == "completed", job.error
        assert "automatic_evidence_observation" not in job.payload
        assert db.scalar(select(func.count()).select_from(Attempt)) == 1


def test_auto_change_while_payload_is_built_does_not_call_provider(study, stage_transport, monkeypatch):
    from schulpilot import learning_evidence_marker

    with DB.begin() as db:
        previous = make_practice(db, study["child"]["id"])
    real_snapshot = learning_evidence_marker.snapshot
    count = 0

    def snapshot_then_answer(db, child_id, subject, **kwargs):
        nonlocal count
        marker = real_snapshot(db, child_id, subject, **kwargs)
        count += 1
        if count == 1:
            with DB.begin() as other:
                add_attempt(other, previous)
        return marker

    monkeypatch.setattr(learning_evidence_marker, "snapshot", snapshot_then_answer)
    arm_automatic_rounds(study)
    assert advance_auto_rounds(study["day_id"])
    job_id = finish()
    with DB() as db:
        job = db.get(Job, job_id)
        usage = db.scalar(select(Usage).where(Usage.job_id == job_id))
        assert job.status == "failed" and "Lernstand" in job.error
        assert usage.status == "failed_not_sent" and usage.cost_micros == 0
        assert db.scalar(select(func.count()).select_from(Attempt)) == 1
    assert stage_transport["calls"] == []


@pytest.mark.parametrize("event", ["answer", "hint", "explanation"])
def test_new_evidence_before_dispatch_never_sends_an_obsolete_stage(
    study, stage_transport, monkeypatch, event,
):
    with DB.begin() as db:
        previous = make_practice(db, study["child"]["id"])
        unit = db.get(LearningUnit, previous)
        unit.status = "active"
        unit.questions = [{**unit.questions[0], "hints": ["Lies den ersten Satz."]}]
        if event != "answer":
            add_attempt(db, previous)
    arm_automatic_rounds(study)
    assert advance_auto_rounds(study["day_id"])

    dispatch = study_path._check_stage_dispatch
    saved = []

    def save_then_check(*args, **kwargs):
        # A second transaction commits between prompt assembly and the final
        # access check. Use the normal endpoints and keep provider traffic fake.
        path = f"/api/units/{previous}"
        client = study["client"]
        if event == "answer":
            response = client.post(path + "/questions/evidence/answer", json={"answer": "nein"})
        elif event == "hint":
            response = client.post(path + "/questions/evidence/hint")
        else:
            response = client.post(path + "/explanation", json={"question_id": "evidence"})
        saved.append(response.status_code)
        return dispatch(*args, **kwargs)

    monkeypatch.setattr(study_path, "_check_stage_dispatch", save_then_check)
    job_id = finish()
    assert saved == [200]
    assert len(stage_transport["calls"]) == 0
    advance_auto_rounds(study["day_id"])
    assert not advance_auto_rounds(study["day_id"])
    with DB() as db:
        job = db.get(Job, job_id)
        assert job.status == "failed" and "Lernstand" in job.error
        assert list(db.scalars(select(Job.id).where(Job.kind == "study_block"))) == [job_id]
        usage = db.scalars(select(Usage).where(Usage.job_id == job_id)).one()
        assert (usage.status, usage.cost_micros) == ("failed_not_sent", 0)
        assert list(db.scalars(select(LearningUnit.id))) == [previous]
        assert db.scalars(select(Attempt.unit_id)).one() == previous
        if event != "answer":
            assert db.scalars(select(Activity.unit_id).where(Activity.kind == event)).one() == previous


@pytest.mark.parametrize("change_when", ["building_payload", "provider_call"])
def test_grade_revision_during_automatic_preparation(
    api, study, stage_transport, monkeypatch, change_when,
):
    from schulpilot import visual_references
    from test_grades import mark

    child_id = study["child"]["id"]
    endpoint = f"/api/children/{child_id}/grades"
    fixture = mark(child_id, subject="Sachunterricht", topic="Weltraum", note="synthetic-private-grade")
    response = api.post(endpoint, json=fixture)
    assert response.status_code == 201
    original = response.json()
    with DB.begin() as db:
        previous = make_practice(db, child_id)
        add_attempt(db, previous)

    arm_automatic_rounds(study)
    assert advance_auto_rounds(study["day_id"])

    def update_grade():
        response = api.put(f"{endpoint}/{original['id']}", json={
            **fixture, "value": 2, "revision": original["revision"],
        })
        assert response.status_code == 200
        assert response.json()["value"] == 2

    if change_when == "building_payload":
        with_visual_context = visual_references.with_visual_context

        def add_visual_context_then_update(*args, **kwargs):
            projected = with_visual_context(*args, **kwargs)
            update_grade()
            return projected

        monkeypatch.setattr(visual_references, "with_visual_context", add_visual_context_then_update)
    else:
        stage_transport["effect"] = update_grade
        request = study_path.request_provider

        def billed(*args, **kwargs):
            result = request(*args, **kwargs)
            result.cost_micros, result.cost_source = 1234, "reported"
            return result

        monkeypatch.setattr(study_path, "request_provider", billed)

    job_id = finish()
    with DB() as db:
        job = db.get(Job, job_id)
        usage = db.scalar(select(Usage).where(Usage.job_id == job_id))
        assert job.status == "failed" and "Planung geändert" in job.error
        expected = ("failed_not_sent", 0) if change_when == "building_payload" else ("failed_billed", 1234)
        assert (usage.status, usage.cost_micros) == expected
        assert db.scalar(select(func.count()).select_from(LearningUnit)) == 1
        assert db.scalar(select(Attempt.answer).where(Attempt.unit_id == previous)) == "KÜNSTLICHE PRIVATANTWORT"

    calls = stage_transport["calls"]
    assert len(calls) == (0 if change_when == "building_payload" else 1)
    assert "synthetic-private-grade" not in json.dumps(calls)
    assert original["id"] not in json.dumps(calls)
    advance_auto_rounds(study["day_id"])
    assert not advance_auto_rounds(study["day_id"])
    assert len(calls) == (0 if change_when == "building_payload" else 1)


def test_actual_answer_recheck_during_preparation_keeps_only_corrected_old_round(study, stage_transport, monkeypatch):
    from schulpilot.db import AttemptAssessment

    with DB.begin() as db:
        previous = make_practice(db, study["child"]["id"])
        add_attempt(db, previous)
        original = db.scalar(select(Attempt).where(Attempt.unit_id == previous))
        original_id, original_answer = original.id, original.answer
    arm_automatic_rounds(study)

    def verify_answer():
        response = study["client"].post(f"/api/units/{previous}/questions/evidence/recheck",
                                        json={"attempt_id": original_id})
        assert response.status_code == 200, response.text

    stage_transport["effect"] = verify_answer
    provider = study_path.request_provider

    def paid(*args, **kwargs):
        value = provider(*args, **kwargs)
        value.cost_micros, value.cost_source = 1234, "reported"
        return value

    monkeypatch.setattr(study_path, "request_provider", paid)
    assert advance_auto_rounds(study["day_id"])
    job_id = finish()
    with DB() as db:
        job = db.get(Job, job_id)
        usage = db.scalar(select(Usage).where(Usage.job_id == job_id))
        assert job.status == "failed" and "Lernstand" in job.error
        assert usage.status == "failed_billed" and usage.cost_micros == 1234
        assert list(db.scalars(select(LearningUnit.id))) == [previous]
        assert db.get(Attempt, original_id).answer == original_answer
        assert db.scalar(select(func.count()).select_from(AttemptAssessment)
                         .where(AttemptAssessment.attempt_id == original_id)) == 1
    advance_auto_rounds(study["day_id"])
    assert not advance_auto_rounds(study["day_id"])
    assert len(stage_transport["calls"]) == 1
