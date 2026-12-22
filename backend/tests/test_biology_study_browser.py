"""Opt-in narrow-screen exercise with artificial source and no provider."""
import json
import os
import shutil
import socket
import subprocess
import threading
import time
from dataclasses import replace
from pathlib import Path

import pytest
import uvicorn
from schulpilot import main, study_path
from schulpilot.config import settings
from schulpilot.db import DB, Activity, Attempt, Job, LearningUnit, Usage
from sqlalchemy import select
from sqlalchemy.engine import make_url
from test_study_path import _photosynthesis_stage, arm_automatic_rounds, finish, generate
from test_study_path import study as study

ROOT = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.skipif(os.environ.get("BIOLOGY_STUDY_BROWSER") != "1",
                                reason="Set BIOLOGY_STUDY_BROWSER=1 for the isolated browser test")


def test_longer_photosynthesis_retry_and_reopen_at_390px(study, monkeypatch, tmp_path):
    _exercise(study, monkeypatch, tmp_path, automatic=False)


def test_automatic_photosynthesis_retry_and_reopen_at_390px(study, monkeypatch, tmp_path):
    _exercise(study, monkeypatch, tmp_path, automatic=True)


def test_photosynthesis_transfer_answer_reopens_at_390px(study, monkeypatch, tmp_path):
    _exercise(study, monkeypatch, tmp_path, automatic=False, transfer=True)


def _exercise(study, monkeypatch, tmp_path, *, automatic, transfer=False):
    if os.environ.get("TEST_DATABASE_URL") or settings.environment != "test" or make_url(settings.database_url).get_backend_name() != "sqlite":
        pytest.fail("Requires the automatically isolated SQLite test database")
    if not settings.web_dir or not (Path(settings.web_dir) / "main.dart.js").is_file():
        pytest.fail("WEB_DIR must point to a local Flutter web build")

    def unexpected_provider(*args, **kwargs):
        pytest.fail("This synthetic browser exercise must not dispatch a provider")

    monkeypatch.setattr(study_path, "request_provider", unexpected_provider)
    monkeypatch.setattr(study_path, "settings", replace(settings,
        extended_biology_study_enabled=not automatic, extended_biology_auto_study_enabled=automatic))
    if transfer:
        from schulpilot import config

        monkeypatch.setattr(config, "settings", replace(settings, biology_transfer_preview_enabled=True))
    block, old_id = _photosynthesis_stage(study, 5)
    if automatic:
        from schulpilot.school_preparation import advance_auto_rounds

        arm_automatic_rounds(study)
        assert advance_auto_rounds(study["day_id"])
    else:
        queued = generate(study, block)
        assert queued.status_code == 202, queued.text
    identifier = finish()
    if not automatic:
        assert identifier == queued.json()["id"]
    with DB() as db:
        job = db.get(Job, identifier)
        assert job.status == "completed", job.error
        assert job.payload["block_id"] == block
        assert (job.payload.get("automatic_study_stage") is True) == automatic
        uid = job.result["unit_id"]
        questions = db.get(LearningUnit, uid).questions
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        sock.listen(128)
        base = f"http://127.0.0.1:{sock.getsockname()[1]}"
        monkeypatch.setattr(main, "settings", replace(settings, public_url=base))
        # The same Playwright journey as in the circuit test can pause on feedback.
        server = uvicorn.Server(
            uvicorn.Config(main.app, log_level="error", access_log=False, lifespan="off", timeout_keep_alive=150)
        )
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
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
                    "base": base, "unit": uid, "screens": str(tmp_path), "transfer": transfer,
                    "questions": [{key: question[key] for key in ("id", "prompt", "answer", "options")}
                                  for question in (questions if transfer else questions[:2])],
                }), text=True, capture_output=True, timeout=220, cwd=ROOT, env={
                    "PATH": str(Path(node).parent) + ":/usr/bin:/bin",
                    "LANG": "C.UTF-8", "TMPDIR": os.environ.get("TMPDIR", "/tmp"),
                },
            )
            assert result.returncode == 0, result.stderr[-7500:]
        finally:
            server.should_exit = True
            thread.join(timeout=10)
            assert not thread.is_alive()
    with DB() as db:
        saved = list(db.scalars(select(Attempt).where(Attempt.unit_id == uid).order_by(Attempt.created)))
        initial = saved[:3] if transfer else saved
        assert [(a.question_id, a.outcome, a.assisted) for a in initial] == [
            (questions[0]["id"], "incorrect", False), (questions[0]["id"], "correct", True),
            (questions[1]["id"], "correct", False),
        ]
        if transfer:
            assert len(saved) == 7
            assert [(a.outcome, a.assisted) for a in saved if a.question_id == "q4"] == [
                ("incorrect", False), ("correct", True),
            ]
            rows = list(db.scalars(select(Activity).where(
                Activity.unit_id == uid, Activity.kind == "biology_transfer_answer")))
            assert len(rows) == 1 and rows[0].detail["option"] == 1
            assert db.get(LearningUnit, uid).status == "completed"
        assert db.get(Attempt, old_id).answer == "Testantwort"
        hints = [row.detail for row in db.scalars(select(Activity).where(
            Activity.unit_id == uid, Activity.kind == "hint"))]
        if transfer:
            assert len([hint for hint in hints if hint["question_id"] == "q4"]) == 1
            hints = [hint for hint in hints if hint["question_id"] == questions[0]["id"]]
        assert {hint["number"] for hint in hints} == {1, 2}
        assert len({hint["text"] for hint in hints}) == len(hints) == 2
        assert all(hint["question_id"] == questions[0]["id"] and questions[0]["answer"] not in hint["text"]
                   for hint in hints)
        usage = db.scalar(select(Usage).where(Usage.job_id == identifier))
        assert usage.cost_micros == 0
