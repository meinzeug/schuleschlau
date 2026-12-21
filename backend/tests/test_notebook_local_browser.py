"""Opt-in end-to-end notebook exercise: isolated SQLite, browser, no worker."""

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
from conftest import HEADERS, create_child, register
from fastapi.testclient import TestClient
from schulpilot import main, providers
from schulpilot.config import settings
from schulpilot.db import DB, Activity, Attempt, Job, LearningUnit, Material, UnitSource, Usage, now
from schulpilot.main import app
from schulpilot.subject_registry import identity
from schulpilot.synthetic import sample_unit
from sqlalchemy import select
from sqlalchemy.engine import make_url
from test_notebook_practice import notebook as notebook
from test_providers import configured
from test_study_path import stage_transport as stage_transport
from test_study_path import study as study

ROOT = Path(__file__).resolve().parents[2]
NAMES = ("arbeitsblatt", "hefter", "arbeitsheft", "buchseite", "klassenarbeit")


def test_notebook_local_browser(api, household, mailbox, monkeypatch, tmp_path):
    if os.environ.get("NOTEBOOK_LOCAL_BROWSER") != "1":
        pytest.skip("Set NOTEBOOK_LOCAL_BROWSER=1 for the isolated browser test")
    if settings.environment != "test" or make_url(settings.database_url).get_backend_name() != "sqlite":
        pytest.fail("This test requires the dedicated pytest SQLite database")
    if not settings.web_dir or not (Path(settings.web_dir) / "main.dart.js").is_file():
        pytest.fail("WEB_DIR must point to a locally built Flutter web app")
    # Uploads and recordings are kept under pytest's own disposable directory.
    object.__setattr__(settings, "data_dir", tmp_path / "data")
    parent, first = household
    second = create_child(api, parent, "notebook-browser-second")
    third = create_child(api, parent, "notebook-browser-third")
    many = create_child(api, parent, "notebook-browser-many")
    configured(parent["families"][0]["id"])
    calls = []
    monkeypatch.setattr(providers, "request_provider", lambda *args, **kwargs: calls.append(True))
    pages = []
    for child in (first, second, many):
        own = []
        for name in NAMES:
            response = api.post(
                f"/api/children/{child['id']}/materials",
                files={
                    "file": (
                        name + ".jpg",
                        (ROOT / "testdata/notebook_synthetic" / (name + ".jpg")).read_bytes(),
                        "image/jpeg",
                    )
                },
            )
            assert response.status_code == 201, response.text
            material_id = response.json()["id"]
            # No OCR is invoked: the artificial transcript is explicitly set up
            # as a review candidate, then confirmed through the actual API.
            with DB.begin() as db:
                material = db.get(Material, material_id)
                material.status = "review"
                material.title = "Künstliche " + name
            confirmed = api.put(
                f"/api/materials/{material_id}/confirm",
                json={
                    "subject": "Mathematik",
                    "topic": "Künstliche " + name,
                    "content": "Künstlicher Teststoff: Ein Ganzes besteht aus vier Vierteln.",
                    "homework": [],
                    "uncertainties_resolved": True,
                },
            )
            assert confirmed.status_code == 200, confirmed.text
            own.append(
                {
                    "id": material_id,
                    "revision": confirmed.json()["revision"],
                    "subject_id": confirmed.json()["subject_id"],
                }
            )
        pages.append(own)
    # A separate child exercises a genuinely paginated collection in the UI.
    # These additional rows are synthetic text pages, not invented photos.
    with DB.begin() as db:
        for number in range(42):
            db.add(Material(
                child_id=many["id"], title=f"Künstliche Zusatzseite {number:02}",
                subject="Mathematik", subject_id=identity("mathematik"),
                topic=f"Künstliche Zusatzseite {number:02}",
                content="Künstlicher Text für die Seitennavigation.",
                status="confirmed", confirmed=True, synthetic=True, created=1000 + number,
            ))
    # One artificial unconfirmed page, belonging only to the third child.
    response = api.post(
        f"/api/children/{third['id']}/materials",
        files={
            "file": ("test.jpg", (ROOT / "testdata/notebook_synthetic/arbeitsblatt.jpg").read_bytes(), "image/jpeg")
        },
    )
    assert response.status_code == 201, response.text
    unconfirmed_id = response.json()["id"]
    with DB.begin() as db:
        material = db.get(Material, unconfirmed_id)
        material.status = "review"
        material.title = "Künstliche ungeprüfte Seite"
        material.subject = "Mathematik"
        material.subject_id = identity("mathematik")
        unit = LearningUnit(
            child_id=first["id"],
            material_id=pages[0][0]["id"],
            status="completed",
            completed=int(now()),
            provider="synthetic",
            synthetic=True,
            **sample_unit(),
        )
        db.add(unit)
        db.flush()
        for source in pages[0]:
            db.add(UnitSource(unit_id=unit.id, material_id=source["id"], revision=source["revision"]))
        db.add(Attempt(unit_id=unit.id, question_id="sum", answer="künstlich", outcome="correct", assisted=False))
    with TestClient(app, headers=HEADERS) as outsider:
        foreign_parent = register(outsider, mailbox, "foreign-notebook-browser@example.org")
        create_child(outsider, foreign_parent, "foreign-notebook-browser")
        login = outsider.post(
            "/api/auth/login", json={"username": "foreign-notebook-browser", "password": "secure-child-pass-123"}
        )
        assert login.status_code == 200
        outsider.headers["Authorization"] = "Bearer " + login.json()["token"]
        assert outsider.get(f"/api/materials/{pages[0][0]['id']}/image").status_code in (403, 404)
    with DB() as db:
        assert not list(db.scalars(select(Job))) and not list(db.scalars(select(Usage)))
        assert len(list(db.scalars(select(Attempt)))) == 1
        activities_before = len(list(db.scalars(select(Activity).where(Activity.child_id == many["id"]))))
    # Exercise the same parent reads before the browser; never print data or
    # SQL parameters if this artificial fixture exposes an application error.
    import traceback

    from schulpilot import families, learning
    from schulpilot.db import Session, User
    from schulpilot.security import Principal

    with DB() as db:
        user = db.get(User, parent["id"])
        session = db.scalar(select(Session).where(Session.user_id == user.id))
        principal = Principal(user=user, session=session)
        for name, call in (
            ("family_detail", lambda: families.family_detail(parent["families"][0]["id"], principal, db)),
            ("child_overview", lambda: learning.overview(first["id"], principal, db, capabilities=None)),
        ):
            try:
                call()
            except Exception as exc:
                frames = [(Path(f.filename).name, f.lineno, f.name) for f in traceback.extract_tb(exc.__traceback__)]
                pytest.fail(f"Synthetic {name} raised {type(exc).__name__}; frames={frames}")
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    sock.listen(128)
    port = sock.getsockname()[1]
    monkeypatch.setattr(main, "settings", replace(settings, public_url=f"http://127.0.0.1:{port}"))
    server = uvicorn.Server(uvicorn.Config(app, log_level="error", lifespan="off"))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()
    try:
        for _ in range(100):
            if server.started:
                break
            time.sleep(0.05)
        assert server.started
        config = {
            "base": f"http://127.0.0.1:{port}",
            "parent": "parent@example.org",
            "parent_password": "secure-parent-pass-123",
            "child_password": "secure-child-pass-123",
            "children": [first["id"], second["id"], third["id"]],
            "many_child": many["id"],
            "pages": pages,
            "unconfirmed_id": unconfirmed_id,
            "subject_id": identity("mathematik"),
            "screens": str(tmp_path),
        }
        node = shutil.which("node")
        assert node is not None
        result = subprocess.run(
            [node, "qa/notebook_local_browser.mjs"],
            input=json.dumps(config),
            text=True,
            capture_output=True,
            timeout=240,
            env={"PATH": str(Path(node).parent) + ":/usr/bin:/bin", "LANG": "C.UTF-8",
                 "TMPDIR": os.environ.get("TMPDIR", "/tmp")},
        )
        assert result.returncode == 0, result.stderr[-4000:]
        assert calls == []
        with DB() as db:
            jobs = list(db.scalars(select(Job)))
            assert len(jobs) == 2 and all(j.status == "queued" and j.attempts == 0 and j.result is None for j in jobs)
            assert len(list(db.scalars(select(Usage)))) == 2
            assert len(list(db.scalars(select(Attempt)))) == 1
            assert len(list(db.scalars(select(Activity).where(Activity.child_id == many["id"])))) == activities_before
            assert db.get(Material, unconfirmed_id) is None
            for job in jobs:
                index = [first["id"], second["id"]].index(job.child_id)
                expected = {p["id"]: p["revision"] for p in pages[index]}
                sources = job.payload["sources"]
                assert len(sources) == index + 1
                assert all(expected.get(row["id"]) == row["revision"] for row in sources)
            assert all(db.get(Material, p["id"]) is not None for group in pages for p in group)
    finally:
        server.should_exit = True
        thread.join(timeout=10)
        sock.close()
        assert not thread.is_alive()


@pytest.fixture
def automatic_browser(notebook, monkeypatch):
    """Observe a persisted preparation from a fresh synthetic child session."""
    if settings.environment != "test" or make_url(settings.database_url).get_backend_name() != "sqlite":
        pytest.fail("This test requires the dedicated pytest SQLite database")
    if not settings.web_dir or not (Path(settings.web_dir) / "main.dart.js").is_file():
        pytest.fail("WEB_DIR must point to a locally built Flutter web app")

    def unexpected_provider(*args, **kwargs):
        pytest.fail("A browser read must not call a provider")

    monkeypatch.setattr(providers, "request_provider", unexpected_provider)
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    sock.listen(128)
    base = f"http://127.0.0.1:{sock.getsockname()[1]}"
    monkeypatch.setattr(main, "settings", replace(settings, public_url=base))
    server = uvicorn.Server(uvicorn.Config(app, log_level="error", lifespan="off"))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()
    try:
        for _ in range(100):
            if server.started:
                break
            time.sleep(0.05)
        assert server.started
        node = shutil.which("node")
        assert node is not None

        def visit(state, job_id=None):
            child_id = notebook.child["id"]
            source_id = notebook.refs[0]["id"]
            result = subprocess.run(
                [node, "qa/notebook_local_browser.mjs"],
                input=json.dumps({
                    "base": base,
                    "parent": "parent@example.org",
                    "parent_password": "secure-parent-pass-123",
                    "child_password": "secure-child-pass-123",
                    "subject_id": identity("mathematik"),
                    "automatic": {"state": state, "child": child_id, "source": source_id, "job": job_id},
                }),
                text=True, capture_output=True, timeout=100,
                env={"PATH": str(Path(node).parent) + ":/usr/bin:/bin", "LANG": "C.UTF-8",
                     "TMPDIR": os.environ.get("TMPDIR", "/tmp")},
            )
            if result.returncode:
                pytest.fail(f"Synthetic browser check failed for {state}")

        yield visit
    finally:
        server.should_exit = True
        thread.join(timeout=10)
        sock.close()
        assert not thread.is_alive()


@pytest.mark.skipif(os.environ.get("NOTEBOOK_LOCAL_BROWSER") != "1", reason="Requires isolated browser opt-in")
def test_automatic_notebook_round_becomes_openable_in_child_browser(notebook, automatic_browser):
    """Same saved receipt before and after the date gate; no worker or AI."""
    from schulpilot import notebook_auto
    from schulpilot.notebook_auto_models import NotebookAutoIntent
    from test_notebook_auto_learning_status import counts, prepare

    intent_id, _ = prepare(notebook)
    notebook_auto.advance_one()
    child_id = notebook.child["id"]
    source_id = notebook.refs[0]["id"]
    with DB.begin() as db:
        intent = db.get(NotebookAutoIntent, intent_id)
        job = db.get(Job, intent.job_id)
        unit = db.get(LearningUnit, notebook.old_id)
        unit.status, unit.completed, unit.not_before = "not_started", None, "9999-12-31"
        job.status, job.result = "completed", {"unit_id": unit.id}
        db.add(UnitSource(unit_id=unit.id, material_id=source_id, revision=intent.revision))
        job_id = job.id
    baseline = counts(child_id)

    for state in ("blocked", "ready"):
        if state == "ready":
            with DB.begin() as db:
                db.get(LearningUnit, notebook.old_id).not_before = None
        automatic_browser(state, job_id)
        assert counts(child_id) == baseline
        with DB() as db:
            job = db.get(Job, job_id)
            assert job.status == "completed" and job.result == {"unit_id": notebook.old_id}
            assert list(db.scalars(select(Attempt.answer))) == ["Eigene künstliche Altantwort"]


@pytest.mark.skipif(os.environ.get("NOTEBOOK_LOCAL_BROWSER") != "1", reason="Requires isolated browser opt-in")
def test_auto_notebook_failure_opens_source_without_retry_in_child_browser(notebook, automatic_browser, monkeypatch):
    from schulpilot import notebook_auto, worker
    from schulpilot.notebook_auto_models import NotebookAutoIntent
    from test_notebook_auto_learning_status import counts, prepare

    calls = []

    def interrupted(config, function, *args, **kwargs):
        calls.append(function)
        raise providers.ProviderError("Die KI hat zu lange gebraucht und abgebrochen. Bitte später erneut versuchen.")

    monkeypatch.setattr(worker, "request_provider", interrupted)
    child = notebook.child["id"]
    intent_id, _ = prepare(notebook)
    with DB.begin() as db:
        old_answer = db.scalars(select(Attempt)).one()
        previous = old_answer.id, old_answer.answer
        db.get(LearningUnit, notebook.old_id).active_seconds = 87
    automatic_browser("pending")
    assert counts(child) == (0, 0, 1)
    notebook_auto.advance_one()
    with DB() as db:
        job_id = db.get(NotebookAutoIntent, intent_id).job_id
        usage = db.scalars(select(Usage).where(Usage.job_id == job_id)).one()
        assert usage.status == "reserved"
        reservation = usage.id, usage.reserved_micros
    automatic_browser("queued", job_id)
    with DB() as db:
        assert worker.claim(db) == job_id
    automatic_browser("running", job_id)
    assert calls == []
    worker.process(job_id)
    notebook_auto.advance_one()
    automatic_browser("failed", job_id)
    notebook_auto.advance_one()
    assert calls == ["unit"]
    assert counts(child) == (1, 1, 1)
    with DB() as db:
        intent = db.get(NotebookAutoIntent, intent_id)
        assert intent.status == "blocked" and intent.job_id == job_id
        job = db.get(Job, job_id)
        assert job.status == "failed" and job.attempts == 1
        usage = db.scalars(select(Usage).where(Usage.job_id == job_id)).one()
        assert (usage.id, usage.reserved_micros) == reservation
        assert usage.status == "failed_unknown" and usage.cost_micros is None
        saved = db.scalars(select(Attempt)).one()
        assert saved.unit_id == notebook.old_id and (saved.id, saved.answer) == previous
        old = db.get(LearningUnit, notebook.old_id)
        assert old.status == "completed" and old.active_seconds == 87


@pytest.mark.skipif(os.environ.get("NOTEBOOK_LOCAL_BROWSER") != "1", reason="Requires isolated browser opt-in")
def test_two_automatically_prepared_school_stages_in_child_browser(api, study, stage_transport, monkeypatch):
    _check_automatically_prepared_school_stages(api, study, stage_transport, monkeypatch, solve=False)


@pytest.mark.skipif(os.environ.get("NOTEBOOK_LOCAL_BROWSER") != "1", reason="Requires isolated browser opt-in")
def test_automatically_prepared_school_stage_answer_survives_reload(api, study, stage_transport, monkeypatch):
    _check_automatically_prepared_school_stages(api, study, stage_transport, monkeypatch, solve=True)


def _check_automatically_prepared_school_stages(api, study, stage_transport, monkeypatch, *, solve):
    from schulpilot.school_preparation import advance_one
    from test_study_path import arm_automatic_rounds, finish, path

    assert settings.environment == "test" and make_url(settings.database_url).get_backend_name() == "sqlite"
    assert settings.web_dir and (Path(settings.web_dir) / "main.dart.js").is_file()
    from schulpilot.db import Child, ChildCostBucket, Subject, UsageBucket

    with DB.begin() as db:
        subject_id = db.scalar(select(Subject.id).where(Subject.title == "Geschichte", Subject.owner_family_id.is_(None)))
        assert subject_id
        for material_id in study["materials"]:
            material = db.get(Material, material_id)
            material.subject, material.subject_id = "Geschichte", subject_id
        child = db.get(Child, study["child"]["id"])
        prefs, revision = dict(child.preferences), child.preferences_revision
    saved = api.put(f"/api/children/{study['child']['id']}/preferences",
                    json={**prefs, "subject_question_counts": {subject_id: 5}},
                    headers={"If-Match": str(revision)})
    assert saved.status_code == 200 and saved.json()["subject_question_counts"] == {subject_id: 5}
    arm_automatic_rounds(study)
    ids = []
    for _ in range(2):
        assert advance_one()
        job_id = finish()
        with DB() as db:
            job = db.get(Job, job_id)
            assert job.kind == "study_block" and job.payload["automatic_study_stage"] is True
            ids.append((job.payload["block_id"], job.result["unit_id"]))
        assert advance_one()
    plan = study["client"].get(path(study))
    assert plan.status_code == 200 and len(stage_transport["calls"]) == 2
    blocks = {b["id"]: b for b in plan.json()["blocks"]}
    stages = [{"block": b, "unit": unit, "title": blocks[b]["title"]} for b, unit in ids]
    assert len({stage["title"] for stage in stages}) == 2

    def snapshot():
        with DB() as db:
            return (
                sorted((j.id, j.status) for j in db.scalars(select(Job))),
                sorted(u.id for u in db.scalars(select(Usage))),
                sorted((u.id, u.status, u.active_seconds) for u in db.scalars(select(LearningUnit))),
                sorted((a.unit_id, a.question_id, a.answer) for a in db.scalars(select(Attempt))),
            )

    with DB.begin() as db:
        old = LearningUnit(child_id=study["child"]["id"], material_id=study["materials"][0],
                           status="completed", completed=int(now()), provider="synthetic", synthetic=True,
                           active_seconds=87, **sample_unit())
        db.add(old)
        db.flush()
        db.add(Attempt(unit_id=old.id, question_id="sum", answer="Altantwort", outcome="correct", assisted=False))
    def write_state():
        # Check existing reservations too: a row count alone misses updates to
        # an already-created reservation or its budget counters.
        with DB() as db:
            return tuple({
                row.id: tuple(getattr(row, column.name) for column in model.__table__.columns)
                for row in db.scalars(select(model))
            } for model in (Job, Usage, UsageBucket, ChildCostBucket))

    baseline = snapshot()
    frozen_write_state = write_state() if solve else None
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    sock.listen(128)
    base = f"http://127.0.0.1:{sock.getsockname()[1]}"
    monkeypatch.setattr(main, "settings", replace(settings, public_url=base))
    server = uvicorn.Server(uvicorn.Config(app, log_level="error", lifespan="off"))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()
    try:
        for _ in range(100):
            if server.started:
                break
            time.sleep(0.05)
        assert server.started
        node = shutil.which("node")
        assert node is not None
        result = subprocess.run(
            [node, "qa/notebook_local_browser.mjs"],
            input=json.dumps({
                "base": base,
                "parent": "parent@example.org",
                "parent_password": "secure-parent-pass-123",
                "child_password": "secure-child-pass-123",
                "schoolStages": {"child": study["child"]["id"], "day": study["day_id"], "stages": stages, "solve": solve},
            }),
            text=True, capture_output=True, timeout=160,
            env={"PATH": str(Path(node).parent) + ":/usr/bin:/bin", "LANG": "C.UTF-8",
                 "TMPDIR": os.environ.get("TMPDIR", "/tmp")},
        )
        assert result.returncode == 0, result.stderr[-4000:]
        assert len(stage_transport["calls"]) == 2
        if not solve:
            assert snapshot() == baseline
        else:
            assert write_state() == frozen_write_state
            jobs, usage, units, attempts = snapshot()
            assert (jobs, usage) == baseline[:2]
            first, second = [stage["unit"] for stage in stages]
            assert [(unit_id, status) for unit_id, status, _ in units if unit_id in (first, second)] == sorted([
                (first, "active"), (second, "not_started"),
            ])
            assert [row for row in units if row[0] != first] == [row for row in baseline[2] if row[0] != first]
            assert attempts == sorted([*baseline[3], (first, "q1", "Ein Stern")])
            with DB() as db:
                saved_attempt = db.scalars(select(Attempt).where(Attempt.unit_id == first)).one()
                assert saved_attempt.outcome == "correct" and not saved_attempt.assisted
    finally:
        server.should_exit = True
        thread.join(timeout=10)
        sock.close()
        assert not thread.is_alive()


def test_notebook_browser_rejects_external_database_before_import():
    import sys

    environment = {
        **os.environ,
        "PYTHONPATH": "backend/tests:backend",
        "NOTEBOOK_LOCAL_BROWSER": "1",
        "TEST_DATABASE_URL": "postgresql+psycopg://fixture@127.0.0.1/schulpilot_test",
    }
    result = subprocess.run(
        [sys.executable, "-c", "import conftest"], env=environment, text=True, capture_output=True, timeout=10
    )
    assert result.returncode != 0
    assert "require an automatically isolated SQLite database" in result.stderr
