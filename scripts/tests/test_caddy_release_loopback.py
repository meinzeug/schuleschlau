"""Opt-in real Caddy route/symlink rehearsal; no live service or data."""
import hashlib
import http.client
import json
import os
import socket
import ssl
import subprocess
import sys
import threading
import time
import uuid
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

CONFIG = Path(__file__).resolve().parents[2] / "deploy/Caddyfile.schulpilot"
NEW_HOST = "school-new.test"
OLD_HOST = "school-old.test"


def loopback_config(source, *, port, upstream, data):
    sites = "schulpilot.dorfspy.de, schuleschlau.dorfspy.de {"
    acme = """  tls {
    issuer acme {
      dir https://acme-v02.api.letsencrypt.org/directory
    }
  }"""
    assert source.count(sites) == source.count(acme) == 1
    return (
        "{\n  admin off\n  auto_https off\n}\n"
        + source.replace(sites, f"https://{OLD_HOST}:{port}, https://{NEW_HOST}:{port} {{")
        .replace(acme, f"  bind 127.0.0.1\n  tls {data / 'cert.pem'} {data / 'key.pem'}")
        .replace("schulpilot.dorfspy.de", OLD_HOST)
        .replace("schuleschlau.dorfspy.de", NEW_HOST)
        .replace(f"https://{NEW_HOST}{{uri}}", f"https://{NEW_HOST}:{port}{{uri}}")
        .replace("127.0.0.1:3240", f"127.0.0.1:{upstream}")
        .replace("/opt/schulpilot/current", str(data / "current"))
    )


@contextmanager
def run_disposable_service(command, *, root, env, logfile, service,
                           systemd=False, runtime_seconds=45):
    assert service in ("caddy", "api", "worker")
    command_env = env
    unit = None
    if systemd:
        runtime = f"/run/user/{os.getuid()}"
        socket_path = Path(runtime) / "bus"
        assert socket_path.is_socket(), "The explicit systemd probe requires a local user manager"
        command_env = {
            "PATH": "/usr/bin:/bin", "XDG_RUNTIME_DIR": runtime,
            "DBUS_SESSION_BUS_ADDRESS": f"unix:path={socket_path}",
        }
        unit = f"schuleschlau-{service}-fixture-{uuid.uuid4().hex}.service"
        # Type=simple can report an active PID before systemd has entered
        # WorkingDirectory. Require exec before inspecting /proc/<pid>/cwd.
        command = [
            "/usr/bin/systemd-run", "--user", "--service-type=exec", "--quiet", "--wait", "--collect", f"--unit={unit}",
            f"--property=RuntimeMaxSec={runtime_seconds}s", "--property=TimeoutStopSec=5s", f"--property=WorkingDirectory={root}",
            f"--property=StandardOutput=append:{logfile}", "--property=StandardError=inherit",
            "--", "/usr/bin/env", "-i", *(f"{key}={value}" for key, value in env.items()), *command,
        ]
    with logfile.open("wb") as stream:
        process = subprocess.Popen(
            command, cwd=root, env=command_env, stdin=subprocess.DEVNULL, stdout=stream, stderr=stream,
        )
        try:
            if unit is not None:
                deadline = time.monotonic() + 10
                while time.monotonic() < deadline and process.poll() is None:
                    shown = subprocess.run(
                        ["/usr/bin/systemctl", "--user", "show", "-p", "MainPID", "-p", "ActiveState", "-p", "Type", unit],
                        check=True, capture_output=True, text=True, env=command_env, timeout=5,
                    ).stdout
                    state = dict(line.split("=", 1) for line in shown.splitlines())
                    pid = int(state.get("MainPID", "0"))
                    if state.get("ActiveState") == "active" and pid:
                        assert state.get("Type") == "exec"
                        try:
                            actual_root = Path(f"/proc/{pid}/cwd").resolve(strict=True)
                        except FileNotFoundError:
                            pass
                        else:
                            assert actual_root == root.resolve(strict=True)
                            break
                    time.sleep(0.05)
                else:
                    pytest.fail(f"The disposable {service} unit did not start in its fixture directory")
            yield process
        finally:
            if unit is not None:
                subprocess.run(
                    ["/usr/bin/systemctl", "--user", "stop", unit], capture_output=True,
                    env=command_env, timeout=10,
                )
            elif process.poll() is None:
                process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
                raise
            if unit is not None:
                status = subprocess.run(
                    ["/usr/bin/systemctl", "--user", "show", "-p", "LoadState", "-p", "ActiveState",
                     "-p", "MainPID", unit],
                    check=True, capture_output=True, text=True, env=command_env, timeout=5,
                ).stdout
                assert dict(line.split("=", 1) for line in status.splitlines()) == {
                    "LoadState": "not-found", "ActiveState": "inactive", "MainPID": "0",
                }, f"The disposable {service} unit was not fully collected"


class FixtureMigration:
    """An actual application migration, but only on the guarded disposable cluster."""

    def __init__(self, path):
        from sqlalchemy import create_engine
        from sqlalchemy.engine import make_url

        url = make_url(os.environ["TEST_DATABASE_URL"])
        sock = Path(url.query.get("host", ""))
        assert (
            url.drivername == "postgresql+psycopg" and url.host is None and url.password is None
            and url.database == "schulpilot_isolated_test" and url.port is None
            and set(url.query) == {"host", "port"} and url.query["port"] == "55440"
            and sock.is_absolute() and sock.name == "socket" and sock.parent.name.startswith("schulpilot-isolated-pg-")
            and str(sock) == os.environ.get("PGHOST") and (sock / ".s.PGSQL.55440").is_socket()
        ), "The migration requires scripts/test_postgres.py, not a shared database"
        self.engine = create_engine(url)
        self.path = path
        self.url = url.render_as_string(hide_password=False)
        with self.engine.connect() as db:
            assert db.exec_driver_sql(
                "SELECT current_database(), inet_server_addr(), current_setting('data_directory')"
            ).one() == ("schulpilot_isolated_test", None, str(sock.parent / "database"))
            assert db.exec_driver_sql("SELECT to_regclass('alembic_version')").scalar_one() is None

    def upgrade(self, revision):
        from cryptography.fernet import Fernet

        root = CONFIG.parents[1]
        subprocess.run(
            [sys.executable, "-m", "alembic", "-c", str(root / "backend/alembic.ini"), "upgrade", revision],
            cwd=root, env={
                "PATH": "/usr/bin:/bin", "HOME": str(self.path), "DATA_DIR": str(self.path),
                "ENVIRONMENT": "test", "MASTER_KEY": Fernet.generate_key().decode(),
                "DATABASE_URL": self.url, "PYTHONPATH": str(root / "backend"),
            },
            check=True, capture_output=True, timeout=60,
        )

    def seed(self):
        self.upgrade("0071")
        with self.engine.begin() as db:
            db.exec_driver_sql("CREATE TABLE caddy_release_fixture (item text PRIMARY KEY)")
            db.exec_driver_sql("INSERT INTO caddy_release_fixture VALUES ('committed-before')")

    def after_migration(self):
        self.upgrade("0072")
        with self.engine.begin() as db:
            db.exec_driver_sql("INSERT INTO caddy_release_fixture VALUES ('committed-after')")

    def status(self):
        with self.engine.connect() as db:
            revision = db.exec_driver_sql("SELECT version_num FROM alembic_version").scalar_one()
            index = db.exec_driver_sql("SELECT to_regclass('ix_notebook_auto_job_id')").scalar_one()
            rows = db.exec_driver_sql("SELECT item FROM caddy_release_fixture ORDER BY item").scalars().all()
        return {"revision": revision, "has_new_index": index is not None, "rows": rows}


@pytest.fixture
def fixture_migration(tmp_path):
    if os.environ.get("SCHULPILOT_TEST_CADDY_DB") != "1":
        yield None
        return
    probe = FixtureMigration(tmp_path)
    try:
        probe.seed()
        yield probe
    finally:
        probe.engine.dispose()


MIGRATED_WORKER_PROGRAM = """
import importlib.util
import runpy
import socket
import sys
from pathlib import Path

def unix_only(event, args):
    if event == "socket.connect" and args[0].family != socket.AF_UNIX:
        raise RuntimeError("Only Unix sockets allowed in this fixture")

sys.addaudithook(unix_only)
backend = Path(sys.argv[1]) / "backend"
sys.path.insert(0, str(backend))
spec = importlib.util.find_spec("schulpilot.worker")
assert Path(spec.origin).resolve().is_relative_to(backend)
runpy.run_module("schulpilot.worker", run_name="__main__")
"""


@pytest.mark.skipif(os.environ.get("SCHULPILOT_TEST_OLDER_API") != "1", reason="explicit local API rehearsal required")
def test_real_older_api_reopens_after_forward_migration(tmp_path, fixture_migration):
    """Boot the actual old API, then new, then old against the migrated schema."""
    _rehearse_older_api(tmp_path, fixture_migration, run_worker=False)


@pytest.mark.skipif(os.environ.get("SCHULPILOT_TEST_MIGRATED_WORKER") != "1", reason="explicit local worker rehearsal required")
def test_real_older_worker_processes_jobs_after_forward_migration(tmp_path, fixture_migration):
    """Require work in all three phases, rather than passing on API health alone."""
    _rehearse_older_api(tmp_path, fixture_migration, run_worker=True)


def _rehearse_older_api(tmp_path, fixture_migration, *, run_worker, probe=None):
    import io
    import tarfile

    from cryptography.fernet import Fernet

    assert fixture_migration is not None, "Use the guarded PostgreSQL migration fixture"
    repo = CONFIG.parents[1]
    old = tmp_path / "older-source"
    old.mkdir()
    history = "b63098f223f24965db32115a0a43ce33e71bbaa7"  # last schema before migration 0072
    export = subprocess.run(
        ["/usr/bin/git", "archive", history, "backend"], cwd=repo,
        env={"PATH": "/usr/bin:/bin", "HOME": str(tmp_path)},
        capture_output=True, check=True, timeout=30,
    )
    with tarfile.open(fileobj=io.BytesIO(export.stdout)) as archive:
        archive.extractall(old, filter="data")

    program = """
import os
import runpy
import sys
import time
from pathlib import Path

root, phase = Path(sys.argv[1]), int(sys.argv[2])
sys.path.insert(0, str(root / "backend"))
from fastapi.testclient import TestClient
from schulpilot import main
from schulpilot.db import DB, Child, Family, Installation, Job, LearningUnit, Material, Usage, User
from sqlalchemy import func, select
from schulpilot.security import password_hash

assert Path(main.__file__).resolve().is_relative_to(root / "backend")
unit_id = "1" * 32
with TestClient(main.app, base_url="https://school-old.test",
                headers={"X-Schulpilot-Request": "1", "X-Client-Platform": "native"}) as client:
    health = client.get("/api/health")
    assert health.status_code == 200 and health.json()["status"] == "ok"
    status = client.get("/api/status")
    assert status.status_code == 200 and status.json()["real_data_enabled"] is False
    assert status.json()["ai_available"] is False
    setup = client.get("/api/setup/status")
    assert setup.status_code == 200 and setup.json() == {"required": phase == 0}
    password = "local-disposable-fixture-password"
    with DB.begin() as db:
        if phase == 0:
            db.get(Installation, 1).completed = True
            family = Family(name="Künstliche Prüffamilie", synthetic=True)
            user = User(username="isolated-child", display_name="Künstliches Testkind", role="child",
                        password_hash=password_hash(password), verified=True)
            db.add_all([family, user])
            db.flush()
            child = Child(user_id=user.id, family_id=family.id, grade=6, subjects=["Mathematik"])
            db.add(child)
            db.flush()
            db.add(LearningUnit(id=unit_id, child_id=child.id, subject="Mathematik", topic="Künstlicher Altstand",
                                explanation="Nur lokale Testdaten", questions=[], provider="synthetic", synthetic=True))
        elif phase == 1:
            db.get(LearningUnit, unit_id).topic = "Künstlicher neuer Stand"
    if sys.argv[3]:
        with DB.begin() as db:
            child_id = db.get(LearningUnit, unit_id).child_id
            material = Material(child_id=child_id, title="Künstliche Heftseite",
                                subject="Mathematik", topic="Brüche", content="Ein Halb und ein Viertel",
                                status="confirmed", confirmed=True, synthetic=True)
            db.add(material)
            db.flush()
            job_id = str(phase + 2) * 32
            db.add(Job(id=job_id, child_id=child_id, kind="unit", idempotency="worker-fixture-" + job_id,
                       payload={"material_id": material.id, "material_revision": material.revision}))
        launch = runpy.run_path(sys.argv[4])["run_disposable_service"]
        worker_log = Path(os.environ["HOME"]) / f"worker-{phase}.log"
        worker_env = {key: os.environ[key] for key in
                      ("PATH", "HOME", "DATA_DIR", "ENVIRONMENT", "MASTER_KEY", "PUBLIC_URL", "DATABASE_URL")}
        with launch([sys.executable, "-IB", "-c", sys.argv[3], str(root)], root=root / "backend",
                    env=worker_env, logfile=worker_log, service="worker", systemd=sys.argv[5] == "1",
                    runtime_seconds=25) as proc:
            deadline = time.monotonic() + 15
            while time.monotonic() < deadline:
                with DB() as db:
                    job = db.get(Job, job_id)
                    if job.status in ("completed", "failed"):
                        assert proc.poll() is None, worker_log.read_text(errors="replace")[-8192:]
                        assert job.status == "completed", (job.error_code, job.error)
                        assert job.attempts == 1
                        result_id = job.result["unit_id"]
                        assert db.get(LearningUnit, result_id).synthetic
                        for number in range(2, phase + 3):
                            previous_job = db.get(Job, str(number) * 32)
                            assert previous_job.status == "completed" and previous_job.attempts == 1
                            saved = db.get(LearningUnit, previous_job.result["unit_id"])
                            assert saved.synthetic and saved.child_id == child_id and saved.questions
                        assert db.scalar(select(func.count()).select_from(Usage)) == 0
                        break
                assert proc.poll() is None, worker_log.read_text(errors="replace")[-8192:]
                time.sleep(0.1)
            else:
                raise AssertionError("Synthetic job did not finish")
    path = "/api/units/" + unit_id
    assert client.get(path).status_code == 401
    login = client.post("/api/auth/login", json={"username": "isolated-child", "password": password})
    assert login.status_code == 200
    own = client.get(path, headers={"Authorization": "Bearer " + login.json()["token"]})
    assert own.status_code == 200, own.text
    data = own.json()
    assert data["id"] == unit_id
    assert data["topic"] == ("Künstlicher Altstand" if phase == 0 else "Künstlicher neuer Stand")
    if sys.argv[3]:
        headers = {"Authorization": "Bearer " + login.json()["token"]}
        with DB() as db:
            saved_ids = [db.get(Job, str(number) * 32).result["unit_id"] for number in range(2, phase + 3)]
        assert len(set(saved_ids)) == phase + 1 and result_id in saved_ids
        for saved_id in saved_ids:
            assert client.get("/api/units/" + saved_id, headers=headers).status_code == 200
            # The login set a session cookie even though the authorized check
            # uses a bearer token. Remove cookies from this anonymous request.
            request = client.build_request("GET", "/api/units/" + saved_id)
            request.headers.pop("cookie", None)
            assert "authorization" not in request.headers
            anonymous = client.send(request)
            assert anonymous.status_code == 401, (phase, anonymous.status_code)
"""
    master = Fernet.generate_key().decode()
    for phase, root in enumerate((old, repo, old)):
        if phase == 1:
            fixture_migration.after_migration()
        environment = {
            "PATH": "/usr/bin:/bin", "HOME": str(tmp_path), "DATA_DIR": str(tmp_path),
            "ENVIRONMENT": "production", "MASTER_KEY": master,
            "PUBLIC_URL": "https://school-old.test", "DATABASE_URL": fixture_migration.url,
        }
        run = subprocess.run(
            [sys.executable, "-IB", "-c", program, str(root), str(phase),
             MIGRATED_WORKER_PROGRAM if run_worker else "", str(Path(__file__).resolve()),
             os.environ.get("SCHULPILOT_TEST_CADDY_SYSTEMD", "0")],
            cwd=tmp_path, env=environment, capture_output=True, text=True, timeout=45,
        )
        assert run.returncode == 0, run.stderr
        saved_ids = []
        if run_worker:
            with fixture_migration.engine.connect() as db:
                jobs = db.exec_driver_sql(
                    "SELECT id, status, attempts, result FROM jobs WHERE kind = 'unit' ORDER BY id"
                ).all()
            assert [tuple(row)[:3] for row in jobs] == [
                (str(number) * 32, "completed", 1) for number in range(2, phase + 3)
            ]
            saved_ids = [row.result["unit_id"] for row in jobs]
        if probe:
            probe(root, phase, environment, saved_ids)
        assert fixture_migration.status() == {
            "revision": "0071" if phase == 0 else "0072", "has_new_index": phase > 0,
            "rows": ["committed-before"] if phase == 0 else ["committed-after", "committed-before"],
        }


@contextmanager
def local_https_proxy(tmp_path, upstream, *, runtime_seconds=45):
    """Start the actual Caddy configuration confined to a local TLS listener."""
    caddy = Path(os.environ["SCHULPILOT_TEST_CADDY_BIN"]).resolve(strict=True)
    assert caddy.is_file() and os.access(caddy, os.X_OK)
    with socket.socket() as available:
        available.bind(("127.0.0.1", 0))
        port = available.getsockname()[1]

    subprocess.run(
        ["/usr/bin/openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
         "-subj", f"/CN={NEW_HOST}", "-addext", f"subjectAltName=DNS:{NEW_HOST},DNS:{OLD_HOST}",
         "-keyout", str(tmp_path / "key.pem"), "-out", str(tmp_path / "cert.pem")],
        check=True, capture_output=True, timeout=10,
        env={"PATH": "/usr/bin:/bin", "HOME": str(tmp_path)},
    )
    tls = ssl.create_default_context(cafile=str(tmp_path / "cert.pem"))

    class FixtureHTTPS(http.client.HTTPSConnection):
        def connect(self):
            raw = socket.create_connection(("127.0.0.1", self.port), timeout=self.timeout)
            try:
                self.sock = tls.wrap_socket(raw, server_hostname=self.host)
            except BaseException:
                raw.close()
                raise

    def request(path, host=NEW_HOST, *, method="GET", data=None, headers=None):
        session = FixtureHTTPS(host, port, timeout=1)
        try:
            session.request(method, path, body=data, headers={"Host": host, **(headers or {})})
            response = session.getresponse()
            return response.status, {key.lower(): val for key, val in response.getheaders()}, response.read()
        finally:
            session.close()

    cfg = tmp_path / "Caddyfile"
    cfg.write_text(loopback_config(CONFIG.read_text(), port=port, upstream=upstream, data=tmp_path))
    env = {
        "PATH": "/usr/bin:/bin", "HOME": str(tmp_path),
        "XDG_DATA_HOME": str(tmp_path / "data"), "XDG_CONFIG_HOME": str(tmp_path / "config"),
    }
    decoded = subprocess.run(
        [str(caddy), "adapt", "--adapter", "caddyfile", "--config", str(cfg)],
        cwd=tmp_path, env=env, check=True, capture_output=True, timeout=10,
    ).stdout
    configuration = json.loads(decoded)
    assert configuration["admin"]["disabled"] is True
    servers = configuration["apps"]["http"]["servers"]
    assert [addr for server in servers.values() for addr in server["listen"]] == [f"127.0.0.1:{port}"]
    assert all(server["automatic_https"]["disable"] for server in servers.values())
    assert not configuration["apps"]["tls"].get("automation")

    def collect_upstreams(node):
        if isinstance(node, dict):
            if node.get("handler") == "reverse_proxy":
                for entry in node["upstreams"]:
                    yield entry["dial"]
            for value in node.values():
                yield from collect_upstreams(value)
        elif isinstance(node, list):
            for value in node:
                yield from collect_upstreams(value)

    assert set(collect_upstreams(servers)) == {f"127.0.0.1:{upstream}"}
    runtime_cfg = tmp_path / "caddy.json"
    runtime_cfg.write_bytes(decoded)

    logfile = tmp_path / "caddy.log"
    with run_disposable_service([str(caddy), "run", "--config", str(runtime_cfg)], root=tmp_path, env=env,
                                service="caddy", systemd=os.environ.get("SCHULPILOT_TEST_CADDY_SYSTEMD") == "1",
                   logfile=logfile, runtime_seconds=runtime_seconds) as process:
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            assert process.poll() is None, logfile.read_text()
            try:
                request("/api/health")
            except OSError:
                time.sleep(0.05)
            else:
                break
        else:
            pytest.fail("Local Caddy did not start")
        yield request, port


@pytest.mark.skipif(not os.environ.get("SCHULPILOT_TEST_CADDY_BIN"), reason="explicit local Caddy binary required")
def test_real_caddy_follows_checked_local_release_switch_and_back(tmp_path, fixture_migration):
    for release in ("before", "after"):
        root = tmp_path / release
        (root / "web").mkdir(parents=True)
        (root / "downloads").mkdir()
        (root / "web/index.html").write_text(f"<h1>synthetic-{release}</h1>")
        (root / "downloads/schulpilot-android.apk").write_bytes(f"fake-download-{release}".encode())

    def switch(release):
        transient = tmp_path / "next"
        transient.symlink_to(tmp_path / release, target_is_directory=True)
        transient.replace(tmp_path / "current")

    class FixtureAPI(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path != "/api/health":
                self.send_error(404)
                return
            release = (tmp_path / "current").resolve().name
            payload = {"fixture_release": release}
            if fixture_migration is not None:
                payload["database"] = fixture_migration.status()
            content = json.dumps(payload).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)

        def log_message(self, _format, *args):
            pass

    switch("before")
    with ThreadingHTTPServer(("127.0.0.1", 0), FixtureAPI) as backend:
        backend_thread = threading.Thread(target=backend.serve_forever, daemon=True)
        backend_thread.start()
        try:
            with local_https_proxy(tmp_path, backend.server_port) as (get, port):
                for phase, release in enumerate(("before", "after", "before")):
                    if phase == 1 and fixture_migration is not None:
                        fixture_migration.after_migration()
                    switch(release)
                    status, headers, body = get("/work/parent/direct")
                    assert status == 200 and body == f"<h1>synthetic-{release}</h1>".encode()
                    assert "connect-src 'self' blob:" in headers["content-security-policy"]
                    assert headers["x-frame-options"] == "DENY"

                    status, _, body = get("/api/health", OLD_HOST)
                    expected_health = {"fixture_release": release}
                    if fixture_migration is not None:
                        expected_health["database"] = {
                            "revision": "0071" if phase == 0 else "0072", "has_new_index": phase > 0,
                            "rows": ["committed-before"] if phase == 0 else ["committed-after", "committed-before"],
                        }
                    assert status == 200 and json.loads(body) == expected_health
                    status, _, _ = get("/api/private-fixture")
                    assert status == 404  # No SPA fallback for API errors.

                    status, headers, body = get("/downloads/schuleschlau-android.apk")
                    assert status == 200 and headers["content-disposition"] == "attachment"
                    assert hashlib.sha256(body).digest() == hashlib.sha256(f"fake-download-{release}".encode()).digest()

                    status, headers, _ = get("/work/parent/direct", OLD_HOST)
                    assert status == 308 and headers["location"] == f"https://{NEW_HOST}:{port}/work/parent/direct"
        finally:
            backend.shutdown()
            backend_thread.join(timeout=5)


REAL_API_PROGRAM = """
import socket
import sys
from pathlib import Path

import uvicorn

backend, port = Path(sys.argv[1]) / "backend", int(sys.argv[2])
sys.path.insert(0, str(backend))

def unix_only(event, args):
    if event == "socket.connect" and args[0].family != socket.AF_UNIX:
        raise RuntimeError("Only Unix sockets allowed for API connections in this fixture")
    if event == "socket.bind" and args[0].family != socket.AF_UNIX and args[1] != ("127.0.0.1", port):
        raise RuntimeError("Only the reserved loopback port may be bound in this fixture")

sys.addaudithook(unix_only)
from schulpilot import main

assert Path(main.__file__).resolve().is_relative_to(backend)
with socket.socket() as listener:
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    listener.bind(("127.0.0.1", port))
    config = uvicorn.Config(main.app, access_log=False, proxy_headers=True, forwarded_allow_ips="127.0.0.1")
    uvicorn.Server(config).run(sockets=[listener])
"""


@pytest.mark.skipif(os.environ.get("SCHULPILOT_TEST_CADDY_REAL_API") != "1", reason="explicit combined local release rehearsal required")
def test_real_caddy_reaches_actual_api_and_worker_rounds_through_release_reversal(tmp_path, fixture_migration):
    """Keep TLS up while real old/new/old APIs read persisted synthetic rounds."""
    with socket.socket() as reservation:
        reservation.bind(("127.0.0.1", 0))
        port = reservation.getsockname()[1]
    systemd = os.environ.get("SCHULPILOT_TEST_CADDY_SYSTEMD") == "1"
    with local_https_proxy(tmp_path, port, runtime_seconds=180) as (request, _):
        def through_caddy(root, phase, environment, saved_ids):
            release = tmp_path / ("web-before" if phase in (0, 2) else "web-after")
            (release / "web").mkdir(parents=True, exist_ok=True)
            release.joinpath("web", "index.html").write_text(f"<h1>{release.name}</h1>")
            candidate = tmp_path / "next"
            candidate.symlink_to(release, target_is_directory=True)
            candidate.replace(tmp_path / "current")

            logfile = tmp_path / f"uvicorn-{phase}.log"
            with run_disposable_service(
                [sys.executable, "-IB", "-c", REAL_API_PROGRAM, str(root), str(port)],
                root=root / "backend", env=environment, logfile=logfile, service="api", systemd=systemd,
                runtime_seconds=30,
            ) as process:
                deadline = time.monotonic() + 15
                while time.monotonic() < deadline:
                    try:
                        status, _, health = request("/api/health", OLD_HOST)
                    except OSError:
                        pass
                    else:
                        if status == 200 and json.loads(health)["status"] == "ok":
                            break
                    assert process.poll() is None, logfile.read_text(errors="replace")[-16_384:]
                    time.sleep(0.1)
                else:
                    pytest.fail("The selected API version did not start behind local Caddy")
                status, _, web = request("/work/parent/direct")
                assert status == 200 and web == f"<h1>{release.name}</h1>".encode()
                status, _, login = request(
                    "/api/auth/login", OLD_HOST, method="POST",
                    data=json.dumps({"username": "isolated-child", "password": "local-disposable-fixture-password"}),
                    headers={"Content-Type": "application/json", "X-Schulpilot-Request": "1",
                             "X-Client-Platform": "native"},
                )
                assert status == 200
                auth = {"Authorization": "Bearer " + json.loads(login)["token"]}
                assert len(saved_ids) == phase + 1
                for identifier in ["1" * 32, *saved_ids]:
                    path = f"/api/units/{identifier}"
                    assert request(path, OLD_HOST)[0] == 401
                    status, _, body = request(path, OLD_HOST, headers=auth)
                    assert status == 200
                    assert json.loads(body)["id"] == identifier
                    if identifier == "1" * 32:
                        assert json.loads(body)["topic"] == (
                            "Künstlicher Altstand" if phase == 0 else "Künstlicher neuer Stand"
                        )
            # A checked shutdown must not leave the previous version listening.
            with socket.socket() as released:
                released.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                released.bind(("127.0.0.1", port))

        _rehearse_older_api(tmp_path, fixture_migration, run_worker=True, probe=through_caddy)
