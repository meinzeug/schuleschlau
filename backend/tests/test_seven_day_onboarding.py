"""Seven synthetic learning days after a single real parent setup.

This deliberately uses preloaded practice rounds and no provider. It does not
replace the notebook photo, worker, browser, or real-device acceptance tests.
"""
from datetime import datetime, timedelta, timezone
from time import monotonic
from types import SimpleNamespace

from schulpilot import auth, learning, school_day, security, study_authority
from schulpilot import db as database
from schulpilot.db import DB, Activity, Attempt, Child, Job, LearningUnit, Material, SchoolDay, UnitSource, Usage
from schulpilot.synthetic import CONTENT, sample_unit
from sqlalchemy import event, select
from test_daily_planner import login_child


def install_week_clock(monkeypatch, request):
    base = datetime.now(timezone.utc).replace(hour=12, minute=0, second=0, microsecond=0)
    stamp = [int(base.timestamp())]
    for module in (database, auth, security, study_authority, learning):
        monkeypatch.setattr(module, "now", lambda: stamp[0])
    # Move the rate-limit clock too, without modifying limits or globally replacing time.time.
    monkeypatch.setattr(security, "time", SimpleNamespace(time=lambda: stamp[0]))

    def day(_):
        return datetime.fromtimestamp(stamp[0], timezone.utc).date()
    monkeypatch.setattr(learning, "local_day", day)
    monkeypatch.setattr(school_day, "local_day", day)

    # Freeze the calendar, not the ordering of two real guided submissions.
    started = monotonic()

    def stamp_answer(_mapper, _connection, attempt):
        if attempt.created is None:
            attempt.created = stamp[0] + (monotonic() - started)
    event.listen(Attempt, "before_insert", stamp_answer)
    request.addfinalizer(lambda: event.remove(Attempt, "before_insert", stamp_answer))

    def advance(offset):
        stamp[0] = int((base + timedelta(days=offset)).timestamp())
        return day(None).isoformat()

    return advance


def seed_week(child_id):
    """The same seven confirmed pages and two-question units for API and UI."""
    units = {}
    with DB.begin() as db:
        for i in range(7):
            material = Material(child_id=child_id, title=f"Testseite {i+1}", subject="Mathematik", topic=f"Brüche {i+1}",
                                status="confirmed", confirmed=True, content=CONTENT, synthetic=True)
            db.add(material)
            db.flush()
            data = sample_unit(i)
            unit = LearningUnit(child_id=child_id, material_id=material.id, subject=data["subject"],
                                topic=material.topic, explanation=data["explanation"], questions=data["questions"][:2],
                                provider="synthetic", model="seven-day-fixture", estimated_minutes=5, synthetic=True,
                                created=database.now() + i)
            db.add(unit)
            db.flush()
            db.add(UnitSource(unit_id=unit.id, material_id=material.id, revision=material.revision))
            units[unit.id] = unit.questions
    return units


def test_seven_distinct_local_learning_days_without_a_daily_parent_login(api, household, monkeypatch, request):
    _, child = household
    child_id = child["id"]
    root = f"/api/children/{child_id}"
    with DB() as db:
        initial_revision = db.get(Child, child_id).preferences_revision
    preferences = {"weekdays": list(range(7)), "daily_minutes": 5, "weekly_minutes": 35,
                   "session_minutes": 5, "timezone": "UTC", "reminders": False, "push_consent": False}
    setup = api.put(f"{root}/preferences", json=preferences, headers={"If-Match": str(initial_revision)})
    assert setup.status_code == 200, setup.text
    api.headers.pop("Authorization", None)
    advance = install_week_clock(monkeypatch, request)
    seed_week(child_id)
    expected_answers = 0
    completed = set()
    distinct_days = set()
    for i in range(7):
        today = advance(i)
        with login_child() as learner:
            capture = learner.post(f"{root}/day-check-in")
            assert capture.status_code == 200 and capture.json() == {"date": today, "status": "skipped"}
            assert learner.post(f"{root}/day-check-in").json() == capture.json()
            first = learner.post(f"{root}/school-day/today")
            second = learner.post(f"{root}/school-day/today")
            assert first.status_code == second.status_code == 201
            assert first.json()["id"] == second.json()["id"]
            distinct_days.add(first.json()["id"])
        # Fresh sign-in after the simulated app restart, with no parent action.
        with login_child() as learner:
            readback = learner.get(f"{root}/school-day/today").json()
            assert readback["date"] == today and readback["day"]["id"] == first.json()["id"]
            response = learner.get(f"{root}/overview?compact=true")
            assert response.status_code == 200, response.text
            plan = response.json()["plan"]
            assert plan["planned_minutes"] <= 5
            available = [x for x in plan["today"] if x["kind"] == "unit"]
            assert len(available) == 1, plan["today"]
            chosen = available[0]["id"]
            assert chosen not in completed
            with DB() as db:
                unit = db.get(LearningUnit, chosen)
                assert unit is not None and unit.child_id == child_id and unit.synthetic
                assert db.get(Material, unit.material_id).confirmed
            assert learner.post(f"/api/units/{chosen}/start").status_code == 200
            with DB() as db:
                questions = db.get(LearningUnit, chosen).questions
            assert questions
            expected_answers += len(questions)
            for q in questions:
                url = f"/api/units/{chosen}/questions/{q['id']}/answer"
                payload = {"answer": q["answer"], "request_id": f"seven-day-journey-{i}-{q['id']}"}
                answer = learner.post(url, json=payload)
                assert answer.status_code == 200, answer.text
                assert answer.json()["outcome"] == "correct"
                replay = learner.post(url, json=payload)
                assert replay.status_code == 200, replay.text
                assert replay.json()["outcome"] == answer.json()["outcome"]
            assert learner.get(f"/api/units/{chosen}").json()["status"] == "completed"
            completed.add(chosen)
    assert len(completed) == len(distinct_days) == 7
    with DB() as db:
        assert db.get(Child, child_id).preferences_revision == initial_revision + 1
        checkins = db.scalars(select(Activity).where(Activity.child_id == child_id, Activity.kind == "daily_checkin")).all()
        assert len(checkins) == len({row.detail["date"] for row in checkins}) == 7
        assert set(db.scalars(select(SchoolDay.id).where(SchoolDay.child_id == child_id))) == distinct_days
        answers = db.scalars(select(Attempt).where(Attempt.unit_id.in_(completed))).all()
        assert len(answers) == len({row.request_key for row in answers}) == expected_answers
        assert not db.scalars(select(Job).where(Job.child_id == child_id)).all()
        assert not db.scalars(select(Usage)).all()
