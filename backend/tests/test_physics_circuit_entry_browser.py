"""Opt-in mobile browser check of the actual local circuit package."""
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
from schulpilot import main
from schulpilot.config import settings
from schulpilot.db import DB, Attempt, LearningUnit
from sqlalchemy import select
from sqlalchemy.engine import make_url
from test_package_parts_worker import snapshot
from test_physics_circuit_entry_worker import prepare_circuit_package

ROOT = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.skipif(os.environ.get("PHYSICS_CIRCUIT_ENTRY_BROWSER") != "1",
                                reason="Enable only for the isolated mobile browser check")


def test_local_circuit_pack_reveals_lamp_only_after_correct_answer(api, household, monkeypatch, tmp_path):
    if (os.environ.get("TEST_DATABASE_URL") or settings.environment != "test"
            or make_url(settings.database_url).get_backend_name() != "sqlite"):
        pytest.fail("Requires the automatically isolated SQLite test database")
    if not settings.web_dir or not (Path(settings.web_dir) / "main.dart.js").is_file():
        pytest.fail("WEB_DIR must point to a local Flutter web build")

    day_id, _, calls = prepare_circuit_package(api, household, monkeypatch, enabled=True)
    state = snapshot(day_id)
    assert calls == [] and state["status"] == "ready", state
    uid = state["package_publications"]["0"]["unit_id"]
    with DB() as db:
        questions = db.get(LearningUnit, uid).questions
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        sock.listen(128)
        base = f"http://127.0.0.1:{sock.getsockname()[1]}"
        monkeypatch.setattr(main, "settings", replace(settings, public_url=base))
        server = uvicorn.Server(uvicorn.Config(main.app, log_level="error", lifespan="off"))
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
                    "base": base, "unit": uid, "screens": str(tmp_path), "circuitEntry": True,
                    "questions": [{key: question[key] for key in ("id", "prompt", "answer", "options")}
                                  for question in questions],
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
        attempts = list(db.scalars(select(Attempt).where(Attempt.unit_id == uid).order_by(Attempt.created, Attempt.id)))
        assert sorted((attempt.question_id, attempt.outcome) for attempt in attempts) == sorted([
            (questions[0]["id"], "correct"), (questions[1]["id"], "incorrect"), (questions[1]["id"], "correct")])
