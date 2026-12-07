"""Synthetic start-time observation; no provider calls or real child data."""

from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest
from fastapi.testclient import TestClient
from schulpilot import prepared_round_observation
from schulpilot.db import DB, Activity, Attempt, Job, LearningUnit, Material, UnitSource, Usage, engine
from schulpilot.learning_evidence_marker import LEGACY_VERSION, snapshot
from schulpilot.main import app
from sqlalchemy import func, select
from test_automatic_evidence_guard import add_attempt, make_practice

pytest_plugins = ["test_study_path"]


def prepared(study):
    with DB.begin() as db:
        earlier = make_practice(db, study["child"]["id"])
        unit_id = make_practice(db, study["child"]["id"])
        unit = db.get(LearningUnit, unit_id)
        unit.status, unit.school_day_id, unit.round_kind = "not_started", study["day_id"], "study_block"
        page = db.get(Material, study["materials"][0])
        db.add(UnitSource(unit_id=unit_id, material_id=page.id, revision=page.revision))
        db.flush()
        marker = snapshot(db, unit.child_id, unit.subject)
        job = Job(child_id=unit.child_id, kind="study_block", status="completed",
                  payload={"automatic_study_stage": True,
                           "automatic_evidence_observation": {"consistency": "best_effort", "marker": marker}},
                  result={"unit_id": unit_id}, idempotency="artificial-prepared-start")
        db.add(job)
        db.flush()
        return earlier, unit_id, marker["digest"]


def test_start_rechecks_after_earlier_read_without_starting_new_job(study):
    earlier, unit_id, digest = prepared(study)
    client = study["client"]
    assert "practice_evidence_may_have_changed" not in client.get(f"/api/units/{unit_id}").json()
    with DB.begin() as db:
        add_attempt(db, earlier)
        before = tuple(db.scalar(select(func.count()).select_from(model)) for model in (Job, Usage, Attempt))
    response = client.post(f"/api/units/{unit_id}/start")
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "active"
    assert response.json()["practice_evidence_may_have_changed"] is True
    assert digest not in response.text and "automatic_evidence_observation" not in response.text
    with DB() as db:
        assert tuple(db.scalar(select(func.count()).select_from(model)) for model in (Job, Usage, Attempt)) == before
    # An already-started unit does not produce a renewed warning or new evidence.
    assert "practice_evidence_may_have_changed" not in client.post(f"/api/units/{unit_id}/start").json()


def test_legacy_marker_keeps_original_comparison_without_false_warning(study):
    earlier, unit_id, _ = prepared(study)
    with DB.begin() as db:
        add_attempt(db, earlier)
        unit = db.get(LearningUnit, unit_id)
        old = snapshot(db, unit.child_id, unit.subject, version=LEGACY_VERSION)
        job = db.scalar(select(Job).where(Job.idempotency == "artificial-prepared-start"))
        job.payload = {**job.payload, "automatic_evidence_observation": {"consistency": "best_effort", "marker": old}}
        db.add(Activity(child_id=unit.child_id, unit_id=earlier, kind="explanation", detail={"via": "schulbuddy"}))
    response = study["client"].get(f"/api/units/{unit_id}")
    assert response.status_code == 200 and "practice_evidence_may_have_changed" not in response.json()
    with DB.begin() as db:
        add_attempt(db, earlier)
    response = study["client"].get(f"/api/units/{unit_id}")
    assert response.status_code == 200 and response.json()["practice_evidence_may_have_changed"] is True
    assert old["digest"] not in response.text


@pytest.mark.skipif(engine.dialect.name != "postgresql", reason="Real PostgreSQL concurrent transactions")
def test_other_unit_answer_commits_while_start_waits_before_observation(study, monkeypatch):
    earlier, unit_id, _digest = prepared(study)
    client = study["client"]
    assert "practice_evidence_may_have_changed" not in client.get(f"/api/units/{unit_id}").json()
    entered, proceed = Event(), Event()
    real = prepared_round_observation.may_have_changed
    def held(db, unit):
        entered.set()
        assert proceed.wait(10)
        return real(db, unit)
    monkeypatch.setattr(prepared_round_observation, "may_have_changed", held)
    headers = dict(client.headers)
    def begin():
        with TestClient(app, headers=headers) as second:
            return second.post(f"/api/units/{unit_id}/start")
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(begin)
        assert entered.wait(10)
        with DB.begin() as db:
            add_attempt(db, earlier)
        proceed.set()
        result = pending.result(timeout=10)
    assert result.status_code == 200, result.text
    assert result.json()["practice_evidence_may_have_changed"] is True
    with DB() as db:
        assert db.get(LearningUnit, unit_id).status == "active"
        assert db.scalar(select(func.count()).select_from(Attempt).where(Attempt.unit_id == earlier)) == 1


@pytest.mark.parametrize("case", ["other_subject", "legacy", "sibling"])
def test_start_never_invents_a_warning_for_unrelated_or_unknown_evidence(api, study, case):
    from conftest import create_child

    earlier, unit_id, _digest = prepared(study)
    sibling = create_child(api, study["parent"], username="start-evidence-sibling") if case == "sibling" else None
    with DB.begin() as db:
        if case == "legacy":
            job = db.scalar(select(Job).where(Job.idempotency == "artificial-prepared-start"))
            job.payload = {"automatic_study_stage": True}
            add_attempt(db, earlier)
        else:
            unrelated = make_practice(db, sibling["id"] if sibling else study["child"]["id"],
                                      "Sachunterricht" if sibling else "Englisch")
            add_attempt(db, unrelated)
    result = study["client"].post(f"/api/units/{unit_id}/start")
    assert result.status_code == 200, result.text
    assert "practice_evidence_may_have_changed" not in result.json()


@pytest.mark.parametrize("broken", [[], {"automatic_study_stage": True, "automatic_evidence_observation": []},
                                    {"automatic_study_stage": True, "automatic_evidence_observation": {
                                        "consistency": "best_effort", "marker": {"version": 1, "digest": []}}}])
def test_invalid_historical_job_metadata_does_not_prevent_start(study, broken):
    _, unit_id, _ = prepared(study)
    with DB.begin() as db:
        job = db.scalar(select(Job).where(Job.idempotency == "artificial-prepared-start"))
        job.payload = broken
    result = study["client"].post(f"/api/units/{unit_id}/start")
    assert result.status_code == 200, result.text
    assert result.json()["status"] == "active"
    assert "practice_evidence_may_have_changed" not in result.json()


@pytest.mark.parametrize("field,value", [("attempt_number", "not-a-number"),
                                          ("independence_uncertain", "not-a-bool")])
def test_invalid_historical_attempt_metadata_is_unknown_to_observation(study, field, value):
    earlier, unit_id, _ = prepared(study)
    with DB.begin() as db:
        add_attempt(db, earlier)
        attempt = db.scalar(select(Attempt).where(Attempt.unit_id == earlier))
        attempt.evaluation = {**attempt.evaluation, field: value}
    with DB() as db:
        assert prepared_round_observation.may_have_changed(db, db.get(LearningUnit, unit_id)) is False


def test_snapshot_validation_failure_does_not_prevent_start(study, monkeypatch):
    from schulpilot.learning_evidence_marker import EvidenceMetadataError

    _, unit_id, _ = prepared(study)
    def invalid(*_args, **_kwargs):
        raise EvidenceMetadataError("synthetic invalid metadata")
    monkeypatch.setattr(prepared_round_observation, "snapshot", invalid)
    result = study["client"].post(f"/api/units/{unit_id}/start")
    assert result.status_code == 200, result.text
    assert result.json()["status"] == "active"
    assert "practice_evidence_may_have_changed" not in result.json()


def test_database_failure_during_observation_is_not_suppressed(study, monkeypatch):
    from sqlalchemy.exc import OperationalError

    _, unit_id, _ = prepared(study)
    def unavailable(*_args, **_kwargs):
        raise OperationalError("synthetic statement", {}, RuntimeError("database unavailable"))
    monkeypatch.setattr(prepared_round_observation, "snapshot", unavailable)
    result = study["client"].post(f"/api/units/{unit_id}/start")
    assert result.status_code == 500
    with DB() as db:
        assert db.get(LearningUnit, unit_id).status == "not_started"


@pytest.mark.skipif(engine.dialect.name != "postgresql", reason="PostgreSQL non-finite float fixture")
def test_nonfinite_historical_timestamp_is_unknown_to_observation(study):
    earlier, unit_id, _ = prepared(study)
    with DB.begin() as db:
        add_attempt(db, earlier)
        attempt = db.scalar(select(Attempt).where(Attempt.unit_id == earlier))
        attempt.created = float("nan")
    with DB() as db:
        assert prepared_round_observation.may_have_changed(db, db.get(LearningUnit, unit_id)) is False


def test_other_child_cannot_start_or_trigger_observation(api, study, monkeypatch):
    from conftest import HEADERS, create_child

    _, unit_id, _ = prepared(study)
    create_child(api, study["parent"], username="start-observer-sibling")
    observed = []
    monkeypatch.setattr(prepared_round_observation, "snapshot", lambda *_args, **_kwargs: observed.append(True))
    with TestClient(app, headers=HEADERS) as sibling:
        login = sibling.post("/api/auth/login", json={"username": "start-observer-sibling", "password": "secure-child-pass-123"})
        assert login.status_code == 200
        sibling.headers["Authorization"] = "Bearer " + login.json()["token"]
        result = sibling.post(f"/api/units/{unit_id}/start")
    assert result.status_code in (403, 404)
    assert not observed
    with DB() as db:
        assert db.get(LearningUnit, unit_id).status == "not_started"


def test_excessively_long_historical_number_does_not_block_start(study):
    earlier, unit_id, _ = prepared(study)
    with DB.begin() as db:
        add_attempt(db, earlier)
        attempt = db.scalar(select(Attempt).where(Attempt.unit_id == earlier))
        attempt.evaluation = {**attempt.evaluation, "attempt_number": "9" * 5000}
    result = study["client"].post(f"/api/units/{unit_id}/start")
    assert result.status_code == 200, result.text
    assert result.json()["status"] == "active"
    assert "practice_evidence_may_have_changed" not in result.json()


def _wait_for_unit_then_change_access(study, unit_id, action, access, *, body=None):
    """Perform a real Unit-lock wait before changing the artificial session."""
    from schulpilot.db import Child, Family, Session, User, now
    from sqlalchemy import event, update
    from test_stage_evidence_writer_lock import wait_for_db_lock

    waiting, backend_pids = Event(), []

    def sql_gate(_conn, cursor, statement, _parameters, _context, _executemany):
        if statement.lstrip().lower().startswith("update learning_units"):
            backend_pids.append(cursor.connection.info.backend_pid)
            waiting.set()

    def perform():
        with TestClient(app, headers=dict(study["client"].headers)) as client:
            return client.post(f"/api/units/{unit_id}/{action}", json=body)

    with DB() as holder:
        holder.execute(update(LearningUnit).where(LearningUnit.id == unit_id).values(status=LearningUnit.status))
        event.listen(engine, "before_cursor_execute", sql_gate)
        try:
            with ThreadPoolExecutor(max_workers=1) as pool:
                waiting_operation = pool.submit(perform)
                try:
                    assert waiting.wait(15)
                    wait_for_db_lock(backend_pids[0])
                    with DB.begin() as revoke:
                        child = revoke.get(Child, study["child"]["id"])
                        if access == "revoked":
                            revoke.execute(update(Session).where(Session.user_id == child.user_id).values(revoked=True))
                        elif access == "role_changed":
                            revoke.get(User, child.user_id).role = "parent"
                        else:
                            assert access == "expired"
                            revoke.get(Family, child.family_id).expires = int(now()) - 1
                finally:
                    holder.rollback()
                result = waiting_operation.result(timeout=15)
        finally:
            holder.rollback()
            event.remove(engine, "before_cursor_execute", sql_gate)

    return result


@pytest.mark.skipif(engine.dialect.name != "postgresql", reason="Requires real PostgreSQL Unit and Session rows")
@pytest.mark.parametrize("initial,access", [
    ("not_started", "revoked"), ("paused", "expired"), ("active", "revoked"), ("completed", "revoked"),
])
def test_waiting_start_rechecks_session_and_access_before_round_changes(study, initial, access):
    from schulpilot.db import now

    _, unit_id, _ = prepared(study)
    with DB.begin() as db:
        unit = db.get(LearningUnit, unit_id)
        unit.status = initial
        if initial == "completed":
            unit.completed = int(now())
            db.add(Attempt(unit_id=unit_id, question_id="evidence", answer="ja", outcome="correct", assisted=False))
        db.flush()
        before = tuple(db.scalar(select(func.count()).select_from(model)) for model in (Activity, Job, Usage, Attempt))
    assert study["client"].get(f"/api/units/{unit_id}").status_code == 200
    result = _wait_for_unit_then_change_access(study, unit_id, "start", access)

    assert result.status_code == (401 if access == "revoked" else 410)
    assert "questions" not in result.json()
    with DB() as db:
        unit = db.get(LearningUnit, unit_id)
        assert unit.status == initial and unit.heartbeat is None
        assert tuple(db.scalar(select(func.count()).select_from(model)) for model in (Activity, Job, Usage, Attempt)) == before


@pytest.mark.skipif(engine.dialect.name != "postgresql", reason="Requires real PostgreSQL Unit and Session rows")
@pytest.mark.parametrize("action", ["heartbeat", "pause", "introduction"])
@pytest.mark.parametrize("access", ["revoked", "expired"])
def test_waiting_active_round_write_rechecks_session_and_access(study, action, access):
    from schulpilot.db import now

    _, unit_id, _ = prepared(study)
    heartbeat = int(now()) - 10
    with DB.begin() as db:
        unit = db.get(LearningUnit, unit_id)
        unit.status, unit.heartbeat = "active", heartbeat
        unit.active_seconds, unit.segment_seconds = 42, 17
        unit.introduction_seen = False
        db.flush()
        before = tuple(db.scalar(select(func.count()).select_from(model)) for model in (Activity, Job, Usage, Attempt))
    assert study["client"].get(f"/api/units/{unit_id}").status_code == 200
    result = _wait_for_unit_then_change_access(study, unit_id, action, access)
    assert result.status_code == (401 if access == "revoked" else 410)
    assert not {"questions", "learning_time", "active_seconds_approx"} & result.json().keys()
    with DB() as db:
        unit = db.get(LearningUnit, unit_id)
        assert (unit.status, unit.heartbeat, unit.active_seconds, unit.segment_seconds, unit.introduction_seen) == (
            "active", heartbeat, 42, 17, False,
        )
        assert tuple(db.scalar(select(func.count()).select_from(model)) for model in (Activity, Job, Usage, Attempt)) == before


@pytest.mark.skipif(engine.dialect.name != "postgresql", reason="Requires real PostgreSQL Unit and access rows")
@pytest.mark.parametrize("action", ["defer", "restore"])
@pytest.mark.parametrize("access", ["expired", "role_changed"])
def test_waiting_round_deferral_rechecks_current_child_access(study, action, access):
    from schulpilot.db import LearningEvent, LearningMemory

    _, unit_id, _ = prepared(study)
    path = f"/api/units/{unit_id}/learning-session"
    client = study["client"]
    assert client.post(f"/api/units/{unit_id}/start").status_code == 200
    state = client.get(path).json()
    draft = client.put(path + "/draft", json={"request_key": "test-existing-deferral-draft",
        "revision": state["draft_revision"], "question_id": "evidence", "answer": "ja"})
    assert draft.status_code == 200, draft.text
    if action == "restore":
        seeded = client.post(path + "/defer", json={"request_key": "test-initial-deferral",
            "revision": client.get(path).json()["revision"], "reason": "already_done"})
        assert seeded.status_code == 200 and seeded.json()["round_deferred"] is True
    body = {"request_key": "test-waiting-deferral", "revision": client.get(path).json()["revision"]}
    if action == "defer":
        body["reason"] = "already_done"
    with DB() as db:
        initial = db.get(LearningUnit, unit_id).status
        working = db.get(LearningMemory, unit_id).working
        assert working["draft"]["answer"] == "ja"
        before = tuple(db.scalar(select(func.count()).select_from(model))
                       for model in (Activity, Job, Usage, Attempt, LearningEvent))
    result = _wait_for_unit_then_change_access(study, unit_id, f"learning-session/{action}", access, body=body)
    assert result.status_code == (403 if access == "role_changed" else 410)
    assert "questions" not in result.json()
    with DB() as db:
        assert db.get(LearningUnit, unit_id).status == initial
        assert db.get(LearningMemory, unit_id).working == working
        assert tuple(db.scalar(select(func.count()).select_from(model))
                     for model in (Activity, Job, Usage, Attempt, LearningEvent)) == before
