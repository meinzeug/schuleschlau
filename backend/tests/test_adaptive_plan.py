"""Full source-bound fraction branches, using artificial ordinary accounts."""

import copy

import pytest
from schulpilot.db import DB, Attempt, Job, LearningMemory, LearningUnit, Material
from sqlalchemy import func, select
from test_coaching import normal_unit as original_fixture


@pytest.fixture
def fraction_profile(api, household):
    fixture = original_fixture.__wrapped__(api, household)
    client, uid, mid, parent, child = next(fixture)
    with DB.begin() as db:
        material = db.get(Material, mid)
        material.content = ("Zähler und Nenner benennen. Der Nenner steht unten. "
            "Beim Addieren ungleichnamiger Brüche zuerst auf einen gemeinsamen Nenner erweitern. "
            "Gleichwertige Brüche beschreiben dieselbe Menge. Danach die Zähler addieren. "
            "Kürzen verändert den Wert nicht.")
        unit = db.get(LearningUnit, uid)
        first = dict(unit.questions[0], type="short", options=[], prompt="Berechne 1/3 + 1/6.",
            answer="1/2", accepted=[], hints=["Suche eine gemeinsame Einteilung."],
            explanation="1/3 + 1/6 = 2/6 + 1/6 = 3/6 = 1/2.")
        unit.questions = [first, unit.questions[1]]
        original = copy.deepcopy(unit.questions)
    client.headers["X-Schulpilot-Capabilities"] = "adaptive_controller_v2"
    response = client.post(f"/api/units/{uid}/start")
    assert response.status_code == 200
    yield client, uid, mid, original, parent, child
    fixture.close()


def session(client, uid):
    return client.get(f"/api/units/{uid}/learning-session").raise_for_status().json()


def action(client, uid, kind, key):
    return client.post(f"/api/units/{uid}/learning-session/action", json={"kind": kind,
        "revision": session(client, uid)["revision"], "request_key": key})


def submit(client, uid, qid, answer, *, key="adaptive-answer-0001", guided=False):
    response = client.post(f"/api/units/{uid}/questions/{qid}/answer", json={"answer": answer,
        "request_id": key, "guided_feedback": guided})
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.parametrize("prerequisite_correct", [False, True])
def test_complete_fraction_hypothesis_branches_are_executed_and_persisted(fraction_profile, prerequisite_correct):
    client, uid, _, original, _, _ = fraction_profile
    wrong = submit(client, uid, "sum", "2/9")
    assert wrong["outcome"] == "incorrect"
    state = session(client, uid)
    assert state["short_plan"]["phase"] == "offer_probe"
    assert state["short_plan"]["hypothesis"]["status"] == "unconfirmed"
    assert "adaptive_flow" not in state["working_memory"]
    assert "explanation" not in state["short_plan"]
    assert action(client, uid, "review_prerequisite", "adaptive-probe-0001").status_code == 200
    state = session(client, uid)
    assert state["short_plan"]["phase"] == "probe"
    probe_id = state["action"]["question_id"]
    with DB() as db:
        unit = db.get(LearningUnit, uid)
        assert unit.questions[:2] == original
        probe = next(q for q in unit.questions if q["id"] == probe_id)
        assert probe["answer"] == "2/6"
        assert probe.get("learning_goal_id") is None  # recognition is not addition
        assert probe["controller_goal"]["key"] == "equivalent_fractions"
    submit(client, uid, probe_id, "2/6" if prerequisite_correct else "2/9", key="adaptive-probe-answer-0001")
    state = session(client, uid)
    assert state["short_plan"]["phase"] == "explanation"
    assert "explanation" not in state["short_plan"]
    assert action(client, uid, "visual_example", "adaptive-view-example-0001").status_code == 200
    state = session(client, uid)
    assert ("im Zwischenschritt erkannt" in state["short_plan"]["explanation"]["text"]) == prerequisite_correct
    assert client.get(f"/api/units/{uid}").json()["status"] == "active"
    result = action(client, uid, "check_understanding", "adaptive-application-0001")
    assert result.status_code == 200, result.text
    state = session(client, uid)
    application_id = state["action"]["question_id"]
    with DB() as db:
        question = next(q for q in db.get(LearningUnit, uid).questions if q["id"] == application_id)
        assert "1/4 + 1/8" in question["prompt"] and question["answer"] == "3/8"
    answer = submit(client, uid, application_id, "6/16", key="adaptive-fresh-answer-0001")
    assert answer["outcome"] == "correct" and not answer["assisted"]
    assert session(client, uid)["short_plan"]["hypothesis"]["status"] == "new_independent_success"
    with DB() as db:
        assert db.scalar(select(Attempt).where(Attempt.id == wrong["attempt_id"])).outcome == "incorrect"
        assert db.get(LearningMemory, uid).working["adaptive_flow"]["hypothesis"]["application_attempt_refs"]
        assert db.scalar(select(func.count()).select_from(Job)) == 0  # no inference for the entire local branch
        assert len(db.get(LearningUnit, uid).questions) == 4
    # The original additional task remains; the plan does not discard it.
    assert session(client, uid)["action"]["question_id"] == "reduce"


def test_actions_are_cas_idempotent_and_feedback_is_not_silently_discarded(fraction_profile):
    client, uid, _, _, _, _ = fraction_profile
    result = submit(client, uid, "sum", "2/9", guided=True)
    assert action(client, uid, "review_prerequisite", "adaptive-probe-0001").status_code == 409
    attempt = result["attempt_id"]
    response = client.post(f"/api/units/{uid}/feedback/acknowledge", json={"attempt_id": attempt})
    assert response.status_code == 200, response.text
    body = {"kind": "review_prerequisite", "request_key": "adaptive-probe-0001", "revision": session(client, uid)["revision"]}
    assert client.post(f"/api/units/{uid}/learning-session/action", json=body).status_code == 200
    assert client.post(f"/api/units/{uid}/learning-session/action", json=body).status_code == 200
    with DB() as db:
        assert len(db.get(LearningUnit, uid).questions) == 3


def test_corrected_source_and_parent_cannot_execute_a_stale_child_plan(fraction_profile, api):
    client, uid, mid, _, _, _ = fraction_profile
    submit(client, uid, "sum", "2/9")
    assert action(api, uid, "review_prerequisite", "parent-plan-0001").status_code == 403
    with DB.begin() as db:
        db.get(Material, mid).revision += 1
    assert action(client, uid, "review_prerequisite", "changed-source-0001").status_code == 409
    with DB() as db:
        assert len(db.get(LearningUnit, uid).questions) == 2
        assert db.scalar(select(func.count()).select_from(Job)) == 0


@pytest.mark.parametrize("replay", [False, True])
def test_waiting_adaptive_retry_rechecks_current_session(fraction_profile, replay):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    from fastapi.testclient import TestClient
    from schulpilot.db import Activity, Child, LearningEvent, Session, engine
    from schulpilot.main import app
    from sqlalchemy import event, update
    from test_stage_evidence_writer_lock import wait_for_db_lock

    if engine.dialect.name != "postgresql":
        pytest.skip("requires PostgreSQL row-level locks")
    client, uid, _, _, _, child = fraction_profile
    submit(client, uid, "sum", "2/9")
    assert action(client, uid, "review_prerequisite", "wait-retry-probe-1").status_code == 200
    probe = session(client, uid)["action"]["question_id"]
    submit(client, uid, probe, "2/6", key="wait-retry-probe-answer")
    assert action(client, uid, "visual_example", "wait-retry-view-1").status_code == 200
    assert action(client, uid, "check_understanding", "wait-retry-application").status_code == 200
    applied = session(client, uid)["action"]["question_id"]
    submit(client, uid, applied, "2/12", key="wait-retry-app-answer")
    assert session(client, uid)["short_plan"]["phase"] == "change_support"
    assert action(client, uid, "visual_example", "wait-retry-view-2").status_code == 200

    path = f"/api/units/{uid}/learning-session/action"
    body = {"kind": "practice", "request_key": "wait-retry-exact-request", "revision": session(client, uid)["revision"]}
    if replay:
        assert client.post(path, json=body).status_code == 200

    def snapshot(db):
        unit = db.get(LearningUnit, uid)
        memory = db.get(LearningMemory, uid)
        queries = (select(Attempt.id).where(Attempt.unit_id == uid),
                   select(Activity.id).where(Activity.unit_id == uid, Activity.kind == "explanation"),
                   select(LearningEvent.id).where(LearningEvent.unit_id == uid))
        return unit.questions, memory.revision, memory.working, [set(db.scalars(stmt)) for stmt in queries]

    with DB() as db:
        initial = snapshot(db)

    def send():
        with TestClient(app, headers=dict(client.headers)) as other:
            return other.post(path, json=body)

    waiting, writer_pid = Event(), []

    def sql_gate(_conn, cursor, statement, _parameters, _context, _executemany):
        if statement.lstrip().lower().startswith("update children"):
            writer_pid.append(cursor.connection.info.backend_pid)
            waiting.set()

    with DB() as holder:
        holder.execute(update(Child).where(Child.id == child["id"]).values(grade=Child.grade))
        actor_id = holder.get(Child, child["id"]).user_id
        event.listen(engine, "before_cursor_execute", sql_gate)
        try:
            with ThreadPoolExecutor(max_workers=1) as pool:
                future = pool.submit(send)
                try:
                    assert waiting.wait(8), "An adaptive retry bypassed the child evidence lock"
                    wait_for_db_lock(writer_pid[0])
                    with DB.begin() as revoker:
                        revoker.execute(update(Session).where(Session.user_id == actor_id).values(revoked=True))
                finally:
                    holder.rollback()
                response = future.result(timeout=15)
        finally:
            event.remove(engine, "before_cursor_execute", sql_gate)
            holder.rollback()
    assert response.status_code == 401, response.text
    with DB() as db:
        assert snapshot(db) == initial
