"""Paid opt-in, fixed artificial school day through a real automatic stage.

This creates a fresh local pytest database and makes ordinary reserved calls.
It must never run in the normal suite or accept a real or user-provided image.
No provider retry or fallback is performed after any failed request.
"""

import hashlib
import io
import json
import os
import stat
from pathlib import Path

import pytest
from PIL import Image, ImageDraw, ImageFont
from schulpilot import school_preparation, worker
from schulpilot.config import settings
from schulpilot.db import (
    DB,
    Attempt,
    Family,
    Job,
    LearningUnit,
    Material,
    ProviderConfig,
    SchoolDay,
    UnitSource,
    Usage,
    engine,
)
from sqlalchemy import func, select
from test_material_auto_review import mode

pytestmark = pytest.mark.skipif(
    os.getenv("SCHOOLSCHLAU_ISOLATED_FOLLOWUP_REAL_AI") != "1",
    reason="Explicit opt-in required for isolated paid-provider integration",
)

LINES = (
    "KÜNSTLICHER TEST – KEINE KINDERDATEN",
    "Mathematik: Brüche mit ganzen Zahlen multiplizieren",
    "Ein Bruch besteht aus einem Zähler und einem Nenner.",
    "Der Nenner zeigt, in wie viele gleich große Teile",
    "ein Ganzes aufgeteilt wird. Der Zähler zählt die Teile.",
    "Multipliziere beim Rechnen nur den Zähler mit der",
    "ganzen Zahl. Der Nenner bleibt zunächst unverändert.",
    "Kürze anschließend den Ergebnisbruch vollständig,",
    "wenn Zähler und Nenner einen gemeinsamen Teiler haben.",
    "Beispiele: 3/8 mal 12 = 36/8 = 9/2",
    "2/3 mal 4 = 8/3     und     1/5 mal 10 = 10/5 = 2",
    "Bei 3/4 mal 4 erhältst du 12/4, also 3 Ganze.",
    "Bei 5/6 mal 2 erhältst du 10/6, gekürzt 5/3.",
    "Kontrolliere jeden Schritt. Zähler und Nenner müssen",
    "zur Anzahl der gleich großen Teile passen. Der Wert",
    "des Bruchs ändert sich beim Kürzen nicht.",
)


def artificial_page():
    image = Image.new("RGB", (1650, 1800), "white")
    draw = ImageDraw.Draw(image)
    font = ImageFont.truetype("DejaVuSans.ttf", 38)
    for index, line in enumerate(LINES):
        draw.text((65, 65 + 102 * index), line, font=font, fill="black")
    output = io.BytesIO()
    image.save(output, "JPEG", quality=94)
    return output.getvalue()


def checked_route(path, expected):
    repo = Path(__file__).resolve().parents[2]
    assert path.is_file() and not path.is_symlink()
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert not path.resolve().is_relative_to(repo)
    route = json.loads(path.read_text())
    allowed = {column.name for column in ProviderConfig.__table__.columns} - {"id", "revision", "encrypted_key"}
    assert isinstance(route, dict) and set(route) <= allowed
    assert route.get("provider") == "openrouter" and route.get("privacy_approved") is True
    assert route.get("emergency_stop") is False and not route.get("production_block_reason")
    policy = route.get("routing_policy") or {}
    assert policy.get("enabled") is True
    actual = {tier: {"model": value["model"], "upstreams": value["upstreams"]}
              for tier, value in policy.get("routes", {}).items()}
    assert expected and actual == expected
    assert all(value["model"] and len(value["upstreams"]) == 1 and value["upstreams"][0]
               for value in expected.values())
    return route


def checked_inherited_key(environ, actual_key):
    assert environ.get("SCHOOLSCHLAU_ISOLATED_USE_INHERITED_KEY") == "1"
    assert not environ.get("SCHOOLSCHLAU_ISOLATED_KEY") and actual_key


def checked_reserved_route(usage, expected):
    snapshot = usage.route_snapshot or {}
    tier = snapshot.get("tier")
    selected = snapshot.get("route") or {}
    assert usage.status == "reserved" and tier in expected
    assert usage.model == selected.get("model") == expected[tier]["model"]
    assert selected.get("upstreams") == expected[tier]["upstreams"]
    assert 0 < usage.reserved_micros <= 5_000_000


def run_real_followup(api, household, *, photo, expected_sha, subject, assert_followup, assert_all=None, require_followup=True):
    from conftest import _EXPECTED_TEST_DATABASE_URL, require_test_database

    require_test_database(engine, settings, _EXPECTED_TEST_DATABASE_URL)
    assert engine.dialect.name == "sqlite"
    expected = json.loads(os.environ["SCHOOLSCHLAU_ISOLATED_EXPECTED_ROUTES"])
    route = checked_route(Path(os.environ["SCHOOLSCHLAU_ISOLATED_ROUTE"]), expected)
    # The already running server supplies the key in the process environment;
    # it is never written to a fixture, file, argument, log, or repository.
    checked_inherited_key(os.environ, settings.openrouter_api_key)
    # The autouse isolated-database fixture restores these test-only settings.
    object.__setattr__(settings, "real_data_approved", True)
    object.__setattr__(settings, "privacy_evidence", "Explicit fixed artificial followup test")
    mode("automatic")
    parent, child = household
    with DB.begin() as db:
        config = db.get(ProviderConfig, 1)
        for name, value in route.items():
            setattr(config, name, value)
        config.emergency_stop = False
        config.encrypted_key = None
        family = db.get(Family, parent["families"][0]["id"])
        family.call_limit = 6
        family.budget_micros = 25_000_000

    data = photo
    # Fail closed if the fixed image renderer or its contents unexpectedly change.
    assert hashlib.sha256(data).hexdigest() == expected_sha
    day = api.post(f"/api/children/{child['id']}/school-day/today")
    assert day.status_code == 201
    day_id = day.json()["id"]
    upload = api.post(f"/api/children/{child['id']}/materials?school_day_id={day_id}",
        files={"file": ("artificial-followup.jpg", data, "image/jpeg")},
        headers={"Idempotency-Key": "isolated-real-followup-photo-v1"})
    assert upload.status_code == 201
    material_id = upload.json()["id"]
    submitted = api.post(f"/api/school-days/{day_id}/prepare", headers={
        "Idempotency-Key": "isolated-real-followup-submit-v1",
        "X-Schulpilot-Capabilities": "learning-entry-v1,labs-v1",
    })
    assert submitted.status_code == 202

    # These are worker scheduler ticks, not additional HTTP generation requests.
    # Each real transport call receives its own ordinary persisted reservation.
    for _ in range(40):
        school_preparation.advance_one()
        with DB() as db:
            job_id = worker.claim(db)
        if job_id:
            with DB() as db:
                reserved = list(db.scalars(select(Usage).where(Usage.job_id == job_id)))
                assert len(reserved) == 1
                checked_reserved_route(reserved[0], expected)
            worker.process(job_id)
        with DB() as db:
            day_row = db.get(SchoolDay, day_id)
            status = day_row.preparation or {}
            auto = status.get("auto_rounds") or {}
            failures = list(db.scalars(select(Job).where(Job.child_id == child["id"], Job.status == "failed")))
            assert not failures, "A provider request failed; no retries were sent"
            assert status.get("status") != "blocked", "Preparation blocked; no retry was sent"
            assert auto.get("status") != "blocked", "Automatic stage blocked; no retry was sent"
            if auto.get("status") == "complete" and (not require_followup or auto.get("position", 0) > 0):
                break
    else:
        pytest.fail("No completed additional automatic stage within the bounded worker ticks")

    with DB() as db:
        day_row = db.get(SchoolDay, day_id)
        page = db.get(Material, material_id)
        assert page.confirmed
        blocks = (day_row.learning_plan or {}).get("blocks", [])
        assert len(blocks) >= (2 if require_followup else 1) and all(block.get("unit_id") for block in blocks)
        stage_jobs = list(db.scalars(select(Job).where(Job.child_id == child["id"], Job.kind == "study_block")))
        assert (stage_jobs or not require_followup) and all(
            job.status == "completed" and job.payload.get("automatic_study_stage") is True for job in stage_jobs)
        all_units = list(db.scalars(select(LearningUnit).where(LearningUnit.child_id == child["id"])))
        assert len(all_units) >= (2 if require_followup else 1)
        followup = db.get(LearningUnit, blocks[1]["unit_id"]) if len(blocks) > 1 else None
        if require_followup:
            assert followup and len(followup.questions) >= 2
        assert page.subject == subject and all(unit.subject == subject for unit in all_units)
        if followup is not None:
            assert_followup(followup)
        for unit in all_units:
            if assert_all is not None:
                assert_all(unit)
            assert unit.status == "not_started" and unit.active_seconds == 0
            assert db.scalar(select(UnitSource).where(UnitSource.unit_id == unit.id,
                UnitSource.material_id == material_id, UnitSource.revision == page.revision))
        assert db.scalar(select(func.count()).select_from(Attempt)) == 0
        usage = list(db.scalars(select(Usage).where(Usage.child_id == child["id"])))
        print(json.dumps({"real_provider": True, "browser_checked": False,
            "automatic_followup_jobs": len(stage_jobs), "saved_rounds": len(all_units),
            "provider_models": sorted({row.model for row in usage}),
            "known_cost_micros_usd": sum(row.cost_micros or 0 for row in usage),
            "unknown_costs": sum(row.cost_micros is None for row in usage)}))


def test_fixed_photo_to_real_automatic_followup(api, household):
    def check(followup):
        assert "Bruch vor dem Kürzen" in followup.questions[0]["prompt"]
        assert "Zähler, bevor du kürzt" in followup.questions[1]["prompt"]

    run_real_followup(api, household, photo=artificial_page(),
        expected_sha="8e1a2fd20996e8c9b3ba41f10bf7e6f1067c1659a3be8b045ad3795d74541f43",
        subject="Mathematik", assert_followup=check)
