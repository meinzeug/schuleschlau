"""Synthetic session-bound explicit practice; no real users or provider calls."""

import copy

import pytest
import test_coach_output_routing_138 as routing
import test_coaching_stages as stages
from conftest import create_child
from schulpilot import coaching
from schulpilot.db import DB, Attempt, Child, Family, Job, LearningUnit, Session, UnitCoaching, Usage, now
from schulpilot.providers import ProviderError, Result
from sqlalchemy import func, select

normal_unit = stages.normal_unit
deferred_review = stages.deferred_review
no_network = routing.no_network


def preserved(db, unit_id):
    unit = db.get(LearningUnit, unit_id)
    return (
        copy.deepcopy(unit.questions),
        copy.deepcopy(db.get(UnitCoaching, unit_id).report),
        [
            (a.id, a.question_id, a.answer, a.outcome)
            for a in db.scalars(select(Attempt).where(Attempt.unit_id == unit_id).order_by(Attempt.id))
        ],
    )


def test_only_the_owned_failed_visual_attempt_exposes_a_controlled_reason(deferred_review):
    client, unit_id, _, _, _, original, _ = deferred_review
    job_id = stages.ask_practice(client, unit_id, "visual-reason-artificial")
    with DB.begin() as db:
        job = db.get(Job, job_id)
        job.status = "failed"
        job.error = "Interne künstliche Einzelheit"
        job.error_code = "visual_unavailable"
    response = client.get(f"/api/units/{unit_id}")
    assert response.status_code == 200
    value = response.json()
    assert value["coaching"]["practice_error_code"] == "visual_unavailable"
    assert value["questions"] == original["questions"]
    with DB.begin() as db:
        db.get(Job, job_id).error_code = "invalid_output"
    assert client.get(f"/api/units/{unit_id}").json()["coaching"]["practice_error_code"] is None


def test_missing_graphic_keeps_the_report_and_cancelled_reservation(deferred_review, monkeypatch):
    client, unit_id, _, _, _, original, _ = deferred_review
    calls = []

    def missing_visual(*args, **kwargs):
        calls.append(True)
        raise ProviderError(
            "Für diese Heftseiten fehlt noch eine passende geprüfte Erklärgrafik.",
            code="visual_unavailable",
            billing_result=Result({}, 0, 0, 0, telemetry={"pre_dispatch": True}, cost_source="cancelled"),
        )

    monkeypatch.setattr(coaching, "request_provider", missing_visual)
    job_id = stages.ask_practice(client, unit_id, "visual-failure-artificial")
    stages.process_next()
    value = client.get(f"/api/units/{unit_id}").json()
    assert value["coaching"]["practice_error_code"] == "visual_unavailable"
    assert value["questions"] == original["questions"]
    assert value["coaching"]["report"] == original["coaching"]["report"]
    with DB() as db:
        job = db.get(Job, job_id)
        usage = db.scalar(select(Usage).where(Usage.job_id == job_id))
        assert job.status == "failed"
        assert usage.cost_source == "cancelled" and usage.cost_micros == 0
        assert db.scalar(select(func.count()).select_from(LearningUnit)) == 1
    assert calls == [True]


@pytest.mark.parametrize("invalid", ["logout", "expired", "revoked", "inactive", "kind_switch", "family_switch"])
def test_invalid_saved_authority_before_call_cancels_without_provider_or_publish(
    deferred_review, monkeypatch, api, invalid
):
    client, unit_id, _, parent, kid, _, _ = deferred_review
    job_id = stages.ask_practice(client, unit_id, "authority-before-138")
    with DB() as db:
        job = db.get(Job, job_id)
        before = preserved(db, unit_id)
        session_id = job.payload["session_id"]
        assert job.payload["family_id"] == db.get(Child, kid["id"]).family_id
    if invalid == "logout":
        assert client.post("/api/auth/logout").status_code == 200
    elif invalid == "kind_switch":
        sibling = create_child(api, parent, "practice-authority-sibling")
        logged = client.post(
            "/api/auth/login", json={"username": sibling["username"], "password": "secure-child-pass-123"}
        )
        assert logged.status_code == 200
    else:
        with DB.begin() as db:
            session = db.get(Session, session_id)
            if invalid == "expired":
                session.expires = int(now()) - 1
            elif invalid == "revoked":
                session.revoked = True
            elif invalid == "inactive":
                session.seen = int(now()) - 8 * 86400
            else:
                family = Family(name="Künstliche andere Familie")
                db.add(family)
                db.flush()
                db.get(Child, kid["id"]).family_id = family.id
    calls = []

    def forbidden(*args, **kwargs):
        calls.append(True)
        raise AssertionError("No provider call for invalid authority")

    monkeypatch.setattr(coaching, "request_provider", forbidden)
    stages.process_next()
    with DB() as db:
        assert db.get(Job, job_id).status == "failed"
        usage = db.scalar(select(Usage).where(Usage.job_id == job_id))
        assert usage.cost_micros == 0 and usage.cost_source == "cancelled"
        assert preserved(db, unit_id) == before
        assert db.scalar(select(func.count()).select_from(LearningUnit)) == 1
    assert calls == []


@pytest.mark.parametrize("invalid", ["logout", "family_switch", "kind_switch"])
def test_authority_changed_during_call_discards_output_but_keeps_real_billing(
    deferred_review, monkeypatch, api, invalid
):
    client, unit_id, _, parent, kid, _, _ = deferred_review
    sibling = create_child(api, parent, "during-authority-sibling") if invalid == "kind_switch" else None
    job_id = stages.ask_practice(client, unit_id, "authority-during-138")
    output = stages.practice_output(unit_id)
    with DB() as db:
        before = preserved(db, unit_id)
        session_id = db.get(Job, job_id).payload["session_id"]
    calls = []

    def model(*args, **kwargs):
        calls.append(True)
        if invalid == "logout":
            assert client.post("/api/auth/logout").status_code == 200
        elif invalid == "kind_switch":
            assert (
                client.post(
                    "/api/auth/login", json={"username": sibling["username"], "password": "secure-child-pass-123"}
                ).status_code
                == 200
            )
        else:
            with DB.begin() as db:
                family = Family(name="Künstlicher Familienwechsel")
                db.add(family)
                db.flush()
                db.get(Child, kid["id"]).family_id = family.id
        return Result(output, 16000, 4000, 3000, cost_source="reported")

    monkeypatch.setattr(coaching, "request_provider", model)
    stages.process_next()
    with DB() as db:
        assert db.get(Job, job_id).status == "failed"
        usage = db.scalar(select(Usage).where(Usage.job_id == job_id))
        assert usage.status == "failed_billed" and usage.cost_micros == 3000 and usage.cost_source == "reported"
        assert db.get(Session, session_id) is not None
        assert preserved(db, unit_id) == before
        assert db.scalar(select(func.count()).select_from(LearningUnit)) == 1
    assert len(calls) == 1


def test_replay_from_new_session_keeps_original_binding_and_only_explicit_new_key_binds_current_session(
    deferred_review, monkeypatch
):
    client, unit_id, _, _, _, _, _ = deferred_review
    first = stages.ask_practice(client, unit_id, "session-stable-key-138")
    with DB() as db:
        original_payload = copy.deepcopy(db.get(Job, first).payload)
        usages = db.scalar(select(func.count()).select_from(Usage))
    logged = client.post("/api/auth/login", json={"username": "test-child", "password": "secure-child-pass-123"})
    assert logged.status_code == 200
    client.headers["Authorization"] = "Bearer " + logged.json()["token"]
    assert stages.ask_practice(client, unit_id, "session-stable-key-138") == first
    with DB() as db:
        assert db.get(Job, first).payload == original_payload
        assert db.scalar(select(func.count()).select_from(Usage)) == usages
        assert db.get(Session, original_payload["session_id"]).revoked
    calls = []

    def model(*args, **kwargs):
        calls.append(True)
        return Result(stages.practice_output(unit_id), 100, 200, 1000, cost_source="reported")

    monkeypatch.setattr(coaching, "request_provider", model)
    stages.process_next()
    assert calls == []
    second = stages.ask_practice(client, unit_id, "session-fresh-conscious-key-138")
    with DB() as db:
        fresh = db.get(Job, second).payload
        assert fresh["session_id"] != original_payload["session_id"] and fresh["practice_number"] == 2
        assert not db.get(Session, fresh["session_id"]).revoked
    stages.process_next()
    with DB() as db:
        assert db.get(Job, second).status == "completed"
    assert len(calls) == 1


def test_legacy_unbound_job_replay_is_not_reauthorized_and_worker_refuses_before_call(deferred_review, monkeypatch):
    client, unit_id, _, _, _, _, _ = deferred_review
    first = stages.ask_practice(client, unit_id, "legacy-key-138")
    with DB.begin() as db:
        job = db.get(Job, first)
        job.payload = {k: v for k, v in job.payload.items() if k not in ("session_id", "family_id")}
        legacy = copy.deepcopy(job.payload)
        usages = db.scalar(select(func.count()).select_from(Usage))
        before = preserved(db, unit_id)
    assert stages.ask_practice(client, unit_id, "legacy-key-138") == first
    with DB() as db:
        assert db.get(Job, first).payload == legacy
        assert db.scalar(select(func.count()).select_from(Usage)) == usages
    calls = []

    def forbidden(*args, **kwargs):
        calls.append(True)
        raise AssertionError("Legacy has no session authority")

    monkeypatch.setattr(coaching, "request_provider", forbidden)
    stages.process_next()
    with DB() as db:
        assert db.get(Job, first).status == "failed" and db.get(Job, first).payload == legacy
        usage = db.scalar(select(Usage).where(Usage.job_id == first))
        assert usage.cost_micros == 0 and usage.cost_source == "cancelled"
        assert preserved(db, unit_id) == before
    assert calls == []
    second = stages.ask_practice(client, unit_id, "new-key-after-legacy-138")
    with DB() as db:
        assert db.get(Job, second).payload.get("session_id")


def test_subject_preference_is_bound_without_broadening_two_task_path(api, deferred_review, monkeypatch):
    client, unit_id, material_id, _, kid, original, _ = deferred_review
    output = stages.practice_output(unit_id)
    with DB() as db:
        subject_id = db.get(LearningUnit, unit_id).subject_id
        assert subject_id
        previous = db.get(Child, kid["id"]).preferences_revision
    response = api.put(f"/api/children/{kid['id']}/preferences",
                       json={"subject_question_counts": {subject_id: 5}}, headers={"If-Match": str(previous)})
    assert response.status_code == 200, response.text
    revision = previous + 1

    job_id = stages.ask_practice(client, unit_id, "subject-count-v1")
    assert stages.ask_practice(client, unit_id, "subject-count-v1") == job_id
    with DB() as db:
        job = db.get(Job, job_id)
        asserted_plan = {
            "version": 1,
            "subject_id": subject_id,
            "preferences_revision": revision,
            "requested_count": 5,
            "effective_count": 2,
            "focus_goal_ids": coaching.focus_ids(db, db.get(LearningUnit, unit_id), job.payload["next_action"]),
        }
        assert job.payload["practice_plan"] == asserted_plan
        assert job.payload["sources"] == [{"id": material_id, "revision": 1}]
        assert db.scalar(select(func.count()).select_from(Usage)) == 2

    def model(_, function, payload):
        assert function == "unit"
        assert payload["focus_goal_ids"] == asserted_plan["focus_goal_ids"]
        assert "practice_plan" not in payload
        return Result(output, 100, 150, 0)

    monkeypatch.setattr(coaching, "request_provider", model)
    stages.process_next()
    review = client.get(f"/api/units/{unit_id}").json()["coaching"]
    assert review["practice_status"] == "completed", review["practice_error"]
    assert review["report"]["question_reviews"] == original["coaching"]["report"]["question_reviews"]
    assert len(client.get(f"/api/units/{review['next_unit_id']}").json()["questions"]) == 2
    trace = api.get(f"/api/jobs/{job_id}/trace")
    assert trace.status_code == 200 and "practice_plan" not in trace.text


@pytest.mark.parametrize("when", ["before", "during"])
@pytest.mark.parametrize("change", ["preference_revision", "focus", "source_binding", "decision"])
def test_changed_practice_plan_never_publishes(deferred_review, monkeypatch, when, change):
    client, unit_id, _, _, kid, _, _ = deferred_review
    output = stages.practice_output(unit_id)
    job_id = stages.ask_practice(client, unit_id, "changed-practice-plan")
    with DB() as db:
        before = preserved(db, unit_id)
        original_focus = db.get(Job, job_id).payload["practice_plan"]["focus_goal_ids"]

    def move_binding():
        if change == "focus":
            def changed_focus(db, unit, action):
                return [*original_focus, "different-goal"]

            monkeypatch.setattr(coaching, "focus_ids", changed_focus)
            return
        with DB.begin() as db:
            if change == "preference_revision":
                # Changed and restored parent values keep the same context
                # hash, but the revision still identifies the intervening edit.
                db.get(Child, kid["id"]).preferences_revision += 2
            elif change == "source_binding":
                job = db.get(Job, job_id)
                job.payload = {**job.payload, "sources": []}
            else:
                item = db.get(UnitCoaching, unit_id)
                item.decision = "repair" if item.decision == "check" else "check"

    calls = []

    def model(*args):
        calls.append(True)
        move_binding()
        return Result(output, 100, 150, 13)

    monkeypatch.setattr(coaching, "request_provider", model)
    if when == "before":
        move_binding()
        if change == "preference_revision":
            assert stages.ask_practice(client, unit_id, "changed-practice-plan") == job_id
    stages.process_next()
    with DB() as db:
        job = db.get(Job, job_id)
        usage = db.scalar(select(Usage).where(Usage.job_id == job_id))
        assert job.status == "failed"
        assert "seit der Anforderung geändert" in job.error
        assert preserved(db, unit_id) == before
        assert db.scalar(select(func.count()).select_from(LearningUnit)) == 1
        assert db.scalar(select(func.count()).select_from(Job)) == 2
        if when == "before":
            assert usage.cost_source == "cancelled" and usage.cost_micros == 0
        else:
            assert usage.cost_micros == 13
    assert calls == ([True] if when == "during" else [])


def test_unversioned_practice_job_can_still_publish(deferred_review, monkeypatch):
    client, unit_id, _, _, _, _, _ = deferred_review
    output = stages.practice_output(unit_id)
    job_id = stages.ask_practice(client, unit_id, "legacy-plan-v0")
    with DB.begin() as db:
        job = db.get(Job, job_id)
        job.payload = {key: value for key, value in job.payload.items() if key != "practice_plan"}

    def model(*args):
        return Result(output, 100, 150, 0)

    monkeypatch.setattr(coaching, "request_provider", model)
    stages.process_next()
    with DB() as db:
        assert db.get(Job, job_id).status == "completed"
        assert len(db.get(LearningUnit, db.get(UnitCoaching, unit_id).next_unit_id).questions) == 2
