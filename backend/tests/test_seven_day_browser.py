"""One real parent preference save, then only child interactions in Flutter Web."""

import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import threading
import time
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path

import pytest
import uvicorn
from schulpilot import main, providers, security, worker
from schulpilot.config import settings
from schulpilot.db import (
    DB,
    Activity,
    Attempt,
    Child,
    Job,
    LearningUnit,
    PushDelivery,
    SchoolDay,
    Session,
    UnitCoaching,
    Usage,
    User,
)
from sqlalchemy import select
from sqlalchemy.engine import make_url
from test_seven_day_onboarding import install_week_clock, seed_week


@contextmanager
def local_web(monkeypatch):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        sock.listen(128)
        base = f"http://127.0.0.1:{sock.getsockname()[1]}"
        monkeypatch.setattr(main, "settings", replace(settings, public_url=base))
        # Playwright pools loopback connections across page loads. Avoid an idle
        # socket expiring mid-journey without retrying any application request.
        server = uvicorn.Server(
            uvicorn.Config(main.app, log_level="critical", lifespan="off", access_log=False, timeout_keep_alive=150)
        )
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            for _ in range(100):
                if server.started:
                    break
                time.sleep(0.05)
            assert server.started
            yield base
        finally:
            server.should_exit = True
            thread.join(timeout=10)
            assert not thread.is_alive()


def browser_step(base, tmp_path, **payload):
    node = shutil.which("node")
    assert node
    result = subprocess.run(
        [node, "qa/seven_day_browser.mjs"],
        input=json.dumps({"base": base, "screens": str(tmp_path), **payload}),
        text=True,
        capture_output=True,
        timeout=150,
        env={
            "PATH": str(Path(node).parent) + os.pathsep + os.defpath,
            "LANG": "C.UTF-8",
            "TMPDIR": os.environ.get("TMPDIR", "/tmp"),
        },
    )
    if result.returncode:
        # Raw transport diagnostics can contain headers. Only report the fixed
        # stage and a source line number, even when Chromium fails to launch.
        stage = re.fullmatch(r"week: ([A-Za-zäöüÄÖÜß0-9 -]{1,40}) at ([0-9]{1,4})", result.stderr.strip())
        reason = stage[0] if stage else "Chrome or network guard failed"
        pytest.fail(f"Step {payload.get('offset', 'setup')}, {reason}", pytrace=False)
    return json.loads(result.stdout)


@pytest.mark.skipif(os.getenv("NOTEBOOK_LOCAL_BROWSER") != "1", reason="Requires the isolated web runner")
def test_seven_days_with_one_parent_setup_in_flutter_web(household, monkeypatch, tmp_path, request):
    assert settings.environment == "test" and not os.getenv("TEST_DATABASE_URL")
    assert make_url(settings.database_url).get_backend_name() == "sqlite"
    assert settings.web_dir and (Path(settings.web_dir) / "main.dart.js").is_file()
    parent, child = household
    child_id = child["id"]
    advance = install_week_clock(monkeypatch, request)
    calls = []

    def reject_provider(*args, **kwargs):
        calls.append(True)
        raise AssertionError("Unexpected provider dispatch")

    for module in (providers, worker):
        monkeypatch.setattr(module, "request_provider", reject_provider)
    parent_secret, child_secret = secrets.token_hex(12), secrets.token_hex(12)
    with DB.begin() as db:
        kid = db.get(Child, child_id)
        child_user = kid.user_id
        revision = kid.preferences_revision
        db.get(User, parent["id"]).password_hash = security.password_hash(parent_secret)
        db.get(User, child_user).password_hash = security.password_hash(child_secret)

    with local_web(monkeypatch) as base:
        assert browser_step(base, tmp_path, child=child_id, password=parent_secret, setup=True) == {"saved": True}
        with DB() as db:
            kid = db.get(Child, child_id)
            assert kid.preferences_revision == revision + 1
            prefs = kid.preferences
            assert sorted(prefs["weekdays"]) == list(range(7))
            assert (prefs["daily_minutes"], prefs["weekly_minutes"], prefs["session_minutes"]) == (5, 35, 5)
            assert not prefs["reminders"] and not prefs["push_consent"]
            parent_sessions = set(db.scalars(select(Session.id).where(Session.user_id == parent["id"])))

        units = seed_week(child_id)
        original = set(units)
        days, attempts, finished, followup_ids = {}, {}, set(), {}
        for offset in range(7):
            today = advance(offset)
            result = browser_step(
                base, tmp_path, child=child_id, password=child_secret, date=today, offset=offset, units=units
            )
            unit = result["unit"]
            assert unit in units and unit not in finished
            finished.add(unit)
            days[today] = result["day"]
            assert len(set(days.values())) == len(days) == offset + 1
            for question, attempt in zip(units[unit], result["attempts"], strict=True):
                attempts[unit, question["id"]] = attempt
            with DB() as db:
                assert db.get(Child, child_id).preferences_revision == revision + 1
                assert set(db.scalars(select(Session.id).where(Session.user_id == parent["id"]))) == parent_sessions
                assert len(list(db.scalars(select(Session.id).where(Session.user_id == child_user)))) == 2 * len(days)
                checkins = db.scalars(select(Activity).where(Activity.kind == "daily_checkin")).all()
                assert sorted(row.detail["date"] for row in checkins) == sorted(days)
                assert sorted(db.execute(select(SchoolDay.school_date, SchoolDay.id))) == sorted(days.items())
                # Fixed demo coaching can add one distinct practice round on completion.
                # A reload or a login must never produce a second one.
                followups = db.scalars(select(LearningUnit).where(LearningUnit.followup_of.is_not(None))).all()
                assert len(followups) == len({row.followup_of for row in followups})
                for row in followups:
                    assert row.followup_of in finished and row.synthetic and row.model == "fixed-coaching-v1"
                    assert db.get(UnitCoaching, row.followup_of).next_unit_id == row.id
                    assert followup_ids.setdefault(row.followup_of, row.id) == row.id
                    units[row.id] = row.questions
                assert set(db.scalars(select(LearningUnit.id))) == original | set(followup_ids.values())
                assert set(db.scalars(select(LearningUnit.id).where(LearningUnit.status == "completed"))) == finished
                answers = db.scalars(select(Attempt)).all()
                assert len(answers) == len({row.request_key for row in answers if row.request_key}) == len(attempts)
                assert {(row.unit_id, row.question_id): row.id for row in answers} == attempts
                assert all(row.outcome == "correct" for row in answers)
                for kind in ("feedback_pending", "feedback_seen"):
                    marks = db.scalars(select(Activity).where(Activity.kind == kind)).all()
                    assert sorted(mark.detail["attempt_id"] for mark in marks) == sorted(attempts.values())
                assert not any(db.scalar(select(model.id)) for model in (Job, Usage, PushDelivery))
            assert not calls
        assert len(finished) == 7 and len(attempts) == 14
