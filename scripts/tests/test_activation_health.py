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
    monkeypatch.setattr(activation_health, "running_release_pid", lambda _, service: 10 if service == "schulpilot-api.service" else 20)
    monkeypatch.setattr(activation_health.time, "sleep", sleeps.append)
    with pytest.raises(RuntimeError, match="did not confirm the selected release"):
        activation_health.wait_for_release(tmp_path, RELEASE, COMMIT)
    assert attempted == [(RELEASE, COMMIT)] * 30
    assert sleeps == [1] * 29


def test_old_worker_remains_on_old_release_after_candidate_api_starts(tmp_path, monkeypatch):
    old, candidate = [tmp_path / name for name in ("before", "after")]
    for root in (old, candidate):
        (root / "backend").mkdir(parents=True)
    pointer = tmp_path / "current"
    pointer.symlink_to(old)
    command = [sys.executable, "-c", "import time; time.sleep(20)"]
    worker_service = "schulpilot-worker.service"
    api_service = "schulpilot-api.service"
    with subprocess.Popen(command, cwd=pointer / "backend") as worker:
        try:
            pointer.unlink()
            pointer.symlink_to(candidate)
            with subprocess.Popen(command, cwd=pointer / "backend") as api:
                try:
                    pids = {worker_service: worker.pid, api_service: api.pid}
                    monkeypatch.setattr(activation_health.subprocess, "run",
                                        lambda argv, **_: SimpleNamespace(stdout=str(pids[argv[2]])))
                    assert activation_health.running_release_pid(old, worker_service) == worker.pid
                    assert activation_health.running_release_pid(candidate, worker_service) is None
                    assert activation_health.running_release_pid(candidate, api_service) == api.pid
                    monkeypatch.setattr(activation_health, "healthy_release", lambda *_: True)
                    monkeypatch.setattr(activation_health.time, "sleep", lambda _: None)
                    with pytest.raises(RuntimeError, match="API and worker"):
                        activation_health.wait_for_release(candidate, RELEASE, COMMIT)
                finally:
                    api.terminate()
                    api.wait(timeout=5)
        finally:
            worker.terminate()
            worker.wait(timeout=5)


def test_same_worker_pid_is_required_before_and_after_matching_health(tmp_path, monkeypatch):
    pids = iter((1, 2, 1, 3, 1, 3, 1, 3))
    observed = []
    monkeypatch.setattr(activation_health, "running_release_pid", lambda _, service: next(pids))
    monkeypatch.setattr(activation_health, "healthy_release", lambda *identity: observed.append(identity) or True)
    monkeypatch.setattr(activation_health.time, "sleep", lambda _: None)
    activation_health.wait_for_release(tmp_path, RELEASE, COMMIT)
    assert observed == [(RELEASE, COMMIT), (RELEASE, COMMIT)]



@pytest.mark.parametrize("worker_pid", [None, 10])
def test_healthy_api_cannot_confirm_missing_or_wrong_worker(tmp_path, monkeypatch, worker_pid):
    def pid(release, service):
        assert release == tmp_path
        return 10 if service == "schulpilot-api.service" else worker_pid

    def unexpected_health(*_):
        pytest.fail("HTTP success cannot substitute for a distinct worker in the selected release")

    monkeypatch.setattr(activation_health, "running_release_pid", pid)
    monkeypatch.setattr(activation_health, "healthy_release", unexpected_health)
    monkeypatch.setattr(activation_health.time, "sleep", lambda _: None)
    with pytest.raises(RuntimeError, match="API and worker"):
        activation_health.wait_for_release(tmp_path, RELEASE, COMMIT)


def stopped_units(*identities):
    return "\n\n".join(
        "\n".join(f"{key}={value}" for key, value in {
            "MainPID": 0, "ControlPID": 0, "ControlGroup": "", "Id": identity,
            "LoadState": "loaded", "ActiveState": "inactive", "SubState": "dead", "Job": "",
        }.items()) for identity in identities
    ) + "\n"


_WRITERS = ("schulpilot-api.service", "schulpilot-worker.service")


def test_stopped_writers_require_both_in_same_systemd_read(monkeypatch):
    queries = []
    def run(argv, **kwargs):
        queries.append((argv, kwargs))
        return SimpleNamespace(stdout=stopped_units(*reversed(_WRITERS)))
    monkeypatch.setattr(activation_health.subprocess, "run", run)
    activation_health.require_stopped_writers()
    assert len(queries) == 1
    argv, options = queries[0]
    assert argv[:2] == ["/usr/bin/systemctl", "show"] and tuple(argv[-2:]) == _WRITERS
    assert options == {"check": True, "capture_output": True, "text": True, "timeout": 5}


@pytest.mark.parametrize(("target", "replacement"), [
    ("ActiveState=inactive", "ActiveState=activating"),
    ("SubState=dead", "SubState=dead-before-auto-restart"),
    ("MainPID=0", "MainPID=88"), ("ControlPID=0", "ControlPID=99"),
    ("ControlGroup=", "ControlGroup=/system.slice/active.scope"),
    ("Job=", "Job=341"), ("Job=", "Job=\nJob="),
    ("LoadState=loaded", "LoadState=not-found"),
    ("Id=schulpilot-worker.service", "Id=schulpilot-api.service"),
    ("Id=schulpilot-worker.service", "Id=unrelated.service"),
    ("ControlPID=0\n", ""),
])
def test_ambiguous_stopped_writer_snapshot_is_rejected(monkeypatch, target, replacement):
    malformed = stopped_units(*_WRITERS).replace(target, replacement, 1)
    monkeypatch.setattr(activation_health.subprocess, "run", lambda *_, **__: SimpleNamespace(stdout=malformed))
    with pytest.raises(RuntimeError, match="not confirmed inactive"):
        activation_health.require_stopped_writers()


def test_stopped_writers_refuses_missing_output_and_command_error(monkeypatch):
    monkeypatch.setattr(activation_health.subprocess, "run",
                        lambda *_, **__: SimpleNamespace(stdout=stopped_units(_WRITERS[0])))
    with pytest.raises(RuntimeError, match="not confirmed inactive"):
        activation_health.require_stopped_writers()
    def timeout(*_args, **_kwargs):
        raise subprocess.TimeoutExpired(cmd=["systemctl", "show"], timeout=5)
    monkeypatch.setattr(activation_health.subprocess, "run", timeout)
    with pytest.raises(RuntimeError, match="not confirmed inactive") as error:
        activation_health.require_stopped_writers()
    assert error.value.__suppress_context__
