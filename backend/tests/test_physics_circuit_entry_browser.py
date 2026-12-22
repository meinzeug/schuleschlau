"""Opt-in mobile browser check of the actual local circuit package."""
import json
import os
import shutil
import socket
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path

import pytest
import uvicorn
from schulpilot import coaching, main, school_preparation, study_path
from schulpilot.config import settings
from schulpilot.db import DB, Attempt, Job, LearningUnit, Usage
from schulpilot.providers import ProviderError
from sqlalchemy import select
from sqlalchemy.engine import make_url
from test_package_parts_worker import snapshot
from test_physics_circuit_entry_worker import prepare_circuit_package
from test_study_path import finish

ROOT = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.skipif(os.environ.get("PHYSICS_CIRCUIT_ENTRY_BROWSER") != "1",
                                reason="Enable only for the isolated mobile browser check")


def test_local_circuit_pack_reveals_lamp_only_after_correct_answer(api, household, monkeypatch, tmp_path):
    _exercise(api, household, monkeypatch, tmp_path, automatic=False)


def test_automatic_circuit_round_opens_without_starting_at_390px(api, household, monkeypatch, tmp_path):
    _exercise(api, household, monkeypatch, tmp_path, automatic=True)


def _prepare_automatic_round(day_id, stop):
    """Wait for the child's saved answers, then run only the expected local jobs."""
    while not stop.wait(.15):
        marker = snapshot(day_id)["auto_rounds"].get("circuit_followup")
        if not marker:
            continue
        with DB() as db:
            coach_id = db.scalar(select(Job.id).where(Job.kind == "coach", Job.status == "queued"))
        if not coach_id:
            # The existing review hook runs just after the answer commits.
            continue
        assert finish() == coach_id
        assert school_preparation.advance_auto_rounds(day_id)
        identifier = finish()
        with DB() as db:
            job = db.get(Job, identifier)
            usage = db.scalar(select(Usage).where(Usage.job_id == identifier))
            assert job.kind == "study_block" and job.status == "completed", job.error
            assert job.payload["circuit_followup_entry_id"] == marker["entry_id"]
            # A local result closes the provider reservation without a charge.
            assert usage.status == "completed" and usage.cost_source == "cancelled"
            assert (usage.cost_micros, usage.input_tokens, usage.output_tokens) == (0, 0, 0)
            unit = db.get(LearningUnit, job.result["unit_id"])
            assert unit.provider == "local" and len(unit.questions) == 5
            assert unit.status == "not_started"
            return unit.id
    return None


def _exercise(api, household, monkeypatch, tmp_path, *, automatic):
    if (os.environ.get("TEST_DATABASE_URL") or settings.environment != "test"
            or make_url(settings.database_url).get_backend_name() != "sqlite"):
        pytest.fail("Requires the automatically isolated SQLite test database")
    if not settings.web_dir or not (Path(settings.web_dir) / "main.dart.js").is_file():
        pytest.fail("WEB_DIR must point to a local Flutter web build")

    if automatic:
        monkeypatch.setattr(study_path, "settings", replace(settings, extended_physics_auto_study_enabled=True))

        def unexpected_provider(*args, **kwargs):
            pytest.fail("The automatic circuit follow-up must not dispatch an external request")

        def unavailable_coach(*args, **kwargs):
            raise ProviderError("Keine externe Lernbegleitung im Test.")

        monkeypatch.setattr(study_path, "request_provider", unexpected_provider)
        monkeypatch.setattr(coaching, "request_provider", unavailable_coach)
    day_id, _, calls = prepare_circuit_package(api, household, monkeypatch, enabled=True, for_followup=automatic)
    state = snapshot(day_id)
    assert calls == [] and state["status"] == "ready", state
    uid = state["package_publications"]["0"]["unit_id"]
    with DB() as db:
        questions = db.get(LearningUnit, uid).questions
        assert not db.scalar(select(Job.id).where(Job.kind == "study_block"))
    stop = threading.Event()
    with ThreadPoolExecutor(max_workers=1) as pool, socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        sock.listen(128)
        base = f"http://127.0.0.1:{sock.getsockname()[1]}"
        monkeypatch.setattr(main, "settings", replace(settings, public_url=base))
        # Playwright reuses idle loopback connections while Flutter shows feedback.
        # Match the learning-week fixture without retrying application requests.
        server = uvicorn.Server(
            uvicorn.Config(main.app, log_level="error", access_log=False, lifespan="off", timeout_keep_alive=150)
        )
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        preparation = pool.submit(_prepare_automatic_round, day_id, stop) if automatic else None
        try:
            for _ in range(100):
                if server.started:
                    break
                time.sleep(.05)
            assert server.started
            node = shutil.which("node")
            assert node is not None
            result = subprocess.run(
                [node, "qa/biology_study_browser.mjs"], input=json.dumps({
                    "base": base, "unit": uid, "screens": str(tmp_path), "circuitEntry": True,
                    "circuitAutomaticPath": f"/after-school/{household[1]['id']}?day={day_id}" if automatic else None,
                    "questions": [{key: question[key] for key in ("id", "prompt", "answer", "options")}
                                  for question in questions],
                }), text=True, capture_output=True, timeout=220, cwd=ROOT, env={
                    "PATH": str(Path(node).parent) + ":/usr/bin:/bin",
                    "LANG": "C.UTF-8", "TMPDIR": os.environ.get("TMPDIR", "/tmp"),
                },
            )
            assert result.returncode == 0, result.stderr[-7500:]
        finally:
            stop.set()
            server.should_exit = True
            thread.join(timeout=10)
            assert not thread.is_alive()
    with DB() as db:
        attempts = list(db.scalars(select(Attempt).where(Attempt.unit_id == uid).order_by(Attempt.created, Attempt.id)))
        assert sorted((attempt.question_id, attempt.outcome) for attempt in attempts) == sorted([
            (questions[0]["id"], "correct"), (questions[1]["id"], "incorrect"), (questions[1]["id"], "correct")])

        if preparation is not None:
            followup_id = preparation.result()
            followup = db.get(LearningUnit, followup_id) if followup_id else None
            assert followup is not None and followup.status == "active"
            assert not db.scalar(select(Attempt.id).where(Attempt.unit_id == followup.id))
