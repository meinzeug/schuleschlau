"""Opt-in operator fixture for a separate Android QA build, never a release test."""

import asyncio
import json
import os
import re
import threading
import time
from collections import Counter
from dataclasses import replace
from pathlib import Path

import pytest
import uvicorn
from schulpilot import main, worker
from schulpilot.config import settings
from schulpilot.db import DB, Job, LearningUnit, Material
from sqlalchemy import select
from sqlalchemy.engine import make_url
from test_photo_local_browser import _process_browser_mixed_package, _process_browser_photo
from test_school_day import allow_synthetic_test_transport


class _FixtureTransportCounts:
    """Summarize only fixed labels, never request or response content."""

    def __init__(self, app):
        self.app = app
        self.counts = Counter()

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        method = scope.get("method")
        path = scope.get("path", "")
        if method == "GET" and re.fullmatch(r"/api/units/[^/]+", path):
            route = "unit-read"
        elif method == "GET" and re.fullmatch(r"/api/units/[^/]+/learning-session", path):
            route = "session-read"
        elif method == "GET" and re.fullmatch(r"/api/children/[^/]+/subjects", path):
            route = "subject-read"
        elif method == "GET" and re.fullmatch(r"/api/children/[^/]+/school-day/today|/api/school-days/[^/]+", path):
            route = "school-day-read"
        elif method == "POST" and re.fullmatch(r"/api/units/[^/]+/questions/[^/]+/answer", path):
            route = "answer-write"
        else:
            route = "other"
        self.counts[f"{route}:received"] += 1
        status = "unknown"
        ended = False

        async def counted_send(message):
            nonlocal status, ended
            await send(message)
            if message["type"] == "http.response.start":
                code = message.get("status", 0)
                if isinstance(code, int) and 100 <= code <= 599:
                    status = f"{code // 100}xx"
            elif message["type"] == "http.response.body" and not message.get("more_body", False):
                ended = True

        try:
            await self.app(scope, receive, counted_send)
        finally:
            outcome = status if ended else "incomplete"
            self.counts[f"{route}:{outcome}"] += 1


def test_transport_counts_never_include_request_content():
    async def app(scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": []})
        if scope["method"] != "POST":
            await send({"type": "http.response.body", "body": b"private-test-response"})

    async def unused():
        raise AssertionError("there should be no reads")

    async def discard(_message):
        pass

    async def exercise():
        tracker = _FixtureTransportCounts(app)
        for method, path in (
            ("GET", "/api/units/private-unit/learning-session"),
            ("POST", "/api/units/private-unit/questions/private-question/answer"),
            ("GET", "/api/children/private-child/subjects"),
            ("GET", "/api/children/private-child/school-day/today"),
            ("GET", "/api/school-days/private-day"),
            ("GET", "/private-account"),
        ):
            await tracker(
                {"type": "http", "method": method, "path": path,
                 "query_string": b"private-query", "headers": [(b"authorization", b"private-token")]},
                unused,
                discard,
            )
        return tracker.counts

    assert asyncio.run(exercise()) == {
        "session-read:received": 1, "session-read:2xx": 1,
        "answer-write:received": 1, "answer-write:incomplete": 1,
        "subject-read:received": 1, "subject-read:2xx": 1,
        "school-day-read:received": 2, "school-day-read:2xx": 2,
        "other:received": 1, "other:2xx": 1,
    }


@pytest.mark.skipif(not os.getenv("SCHOOL_NATIVE_FRACTION_FIXTURE"), reason="Operator-only loopback fixture")
def test_serve_fraction_device_fixture(household, monkeypatch, tmp_path):
    base = Path(os.environ["SCHOOL_NATIVE_FRACTION_FIXTURE"]).resolve(strict=True)
    assert base.parent == Path("/tmp") and base.name.startswith("school-native.")
    assert base.stat().st_uid == os.getuid() and base.stat().st_mode & 0o077 == 0
    assert settings.environment == "test" and not os.getenv("TEST_DATABASE_URL")
    url = make_url(settings.database_url)
    assert url.get_backend_name() == "sqlite" and Path(url.database).resolve().is_relative_to(base)
    assert not (base / "fixture-ready.json").exists(), "Do not reuse fixture sessions"
    for name in ("fixture-tls.pem", "fixture-tls.key"):
        candidate = base / name
        assert candidate.is_file() and not candidate.is_symlink() and candidate.stat().st_mode & 0o077 == 0
    object.__setattr__(settings, "data_dir", tmp_path / "device-data")
    object.__setattr__(settings, "real_data_approved", True)
    object.__setattr__(settings, "privacy_evidence", "Isolated synthetic Android QA")
    monkeypatch.setattr(main, "settings", replace(settings, public_url="https://127.0.0.1:18443"))
    monkeypatch.setattr(worker, "settings", replace(settings, mixed_fraction_entry_enabled=True))
    allow_synthetic_test_transport()

    def reject_provider(*_args, **_kwargs):
        pytest.fail("No real provider dispatch is allowed in the device fixture")

    monkeypatch.setattr(worker, "request_provider", reject_provider)
    monkeypatch.setattr("schulpilot.providers.request_provider", reject_provider)
    child_id = household[1]["id"]
    transport = _FixtureTransportCounts(main.app)
    server = uvicorn.Server(uvicorn.Config(transport, host="127.0.0.1", port=18443, access_log=False,
        ssl_certfile=str(base / "fixture-tls.pem"), ssl_keyfile=str(base / "fixture-tls.key"), lifespan="off"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        until = time.monotonic() + 10
        while not server.started and thread.is_alive() and time.monotonic() < until:
            time.sleep(.1)
        assert server.started
        (base / "fixture-ready.json").write_text(json.dumps({"child_id": child_id}))
        photo = None
        deadline = time.monotonic() + 30 * 60
        while time.monotonic() < deadline and not (base / "fixture-stop").exists():
            with DB() as db:
                queued = list(db.scalars(select(Job).where(Job.child_id == child_id, Job.status == "queued",
                    Job.kind.in_(("extract", "package")))))
                if not queued:
                    job = None
                else:
                    [job] = queued
                    if job.kind == "extract":
                        page = db.get(Material, job.payload["material_id"])
                        assert photo is None and page.child_id == child_id
                        photo = {"id": page.id, "revision": page.revision, "day": page.school_day_id}
                    payload = {"job": job.id, "day": photo["day"]}
            if job is None:
                time.sleep(.3)
            elif job.kind == "extract":
                _process_browser_photo({"upload": photo, "preparation": payload}, child_id, monkeypatch)
            else:
                ready = _process_browser_mixed_package(payload, photo)
                with DB() as db:
                    unit = db.get(LearningUnit, ready)
                    assert unit.child_id == child_id and unit.status == "not_started"
                (base / "fixture-package.json").write_text(json.dumps({"unit_id": ready}))
        # A healthy fixture is not itself a native UI acceptance.
    finally:
        server.should_exit = True
        thread.join(timeout=10)
        assert not thread.is_alive()
        (base / "fixture-transport.json").write_text(json.dumps(transport.counts, sort_keys=True))
