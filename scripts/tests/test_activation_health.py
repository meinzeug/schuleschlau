"""Release health must identify the expected service, not just return HTTP 200."""

import json
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import pytest

from deploy import activation_health

RELEASE = "20261207T001500Z-abcdef0"
COMMIT = "abcdef0" + "0" * 33


def test_preflight_validates_public_release_metadata(tmp_path):
    path = tmp_path / "release.json"
    payload = {"release_id": RELEASE, "source_commit": COMMIT}
    path.write_text(json.dumps(payload))
    path.chmod(0o644)
    assert activation_health.expected_commit(tmp_path, RELEASE) == COMMIT
    path.write_text(json.dumps({**payload, "source_commit": "0" * 40}))
    with pytest.raises(ValueError):
        activation_health.expected_commit(tmp_path, RELEASE)
    path.rename(tmp_path / "other.json")
    path.symlink_to("other.json")
    with pytest.raises(OSError):
        activation_health.expected_commit(tmp_path, RELEASE)


def test_loopback_requires_exact_release_and_source_without_redirects():
    valid = {"status": "ok", "release_id": RELEASE, "source_commit": COMMIT}
    replies = iter([
        (200, json.dumps({**valid, "release_id": "20261206T001500Z-abcdef0"}).encode()),
        (200, json.dumps({**valid, "source_commit": COMMIT[:-1] + "1"}).encode()),
        (200, b"not-json"),
        (200, b"x" * 17_000),
        (302, b""),
        (200, json.dumps(valid).encode()),
    ])

    class Fixture(BaseHTTPRequestHandler):
        def do_GET(self):
            assert self.path == "/api/health"
            status, body = next(replies)
            self.send_response(status)
            if status == 302:
                self.send_header("Location", "/api/health")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Fixture) as server:
        listener = threading.Thread(target=server.serve_forever)
        listener.start()
        try:
            expected = (RELEASE, COMMIT)
            assert [activation_health.healthy_release(*expected, port=server.server_port) for _ in range(6)] == [
                False, False, False, False, False, True,
            ]
        finally:
            server.shutdown()
            listener.join(5)


def test_wait_raises_if_only_the_previous_release_responds(monkeypatch, tmp_path):
    attempted, sleeps = [], []
    def stale(*args):
        attempted.append(args)
        return False
    monkeypatch.setattr(activation_health, "healthy_release", stale)
    monkeypatch.setattr(activation_health, "running_release_pid", lambda _: 10)
    monkeypatch.setattr(activation_health.time, "sleep", sleeps.append)
    with pytest.raises(RuntimeError, match="did not confirm the selected release"):
        activation_health.wait_for_release(tmp_path, RELEASE, COMMIT)
    assert attempted == [(RELEASE, COMMIT)] * 30
    assert sleeps == [1] * 29



def test_process_working_directory_must_be_the_actual_release(tmp_path, monkeypatch):
    old, candidate = [tmp_path / name for name in ("before", "after")]
    for root in (old, candidate):
        (root / "backend").mkdir(parents=True)
    pointer = tmp_path / "current"
    pointer.symlink_to(old)
    with subprocess.Popen([sys.executable, "-c", "import time; time.sleep(20)"], cwd=pointer / "backend") as api:
        try:
            pointer.unlink()
            pointer.symlink_to(candidate)
            monkeypatch.setattr(activation_health.subprocess, "run",
                                lambda *args, **kwargs: SimpleNamespace(stdout=str(api.pid)))
            assert activation_health.running_release_pid(old) == api.pid
            assert activation_health.running_release_pid(candidate) is None
        finally:
            api.terminate()
            api.wait(timeout=5)


def test_same_worker_pid_is_required_before_and_after_matching_health(tmp_path, monkeypatch):
    pids = iter((1, 2, 3, 3))
    observed = []
    monkeypatch.setattr(activation_health, "running_release_pid", lambda _: next(pids))
    monkeypatch.setattr(activation_health, "healthy_release", lambda *identity: observed.append(identity) or True)
    monkeypatch.setattr(activation_health.time, "sleep", lambda _: None)
    activation_health.wait_for_release(tmp_path, RELEASE, COMMIT)
    assert observed == [(RELEASE, COMMIT), (RELEASE, COMMIT)]
