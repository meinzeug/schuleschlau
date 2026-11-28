"""Paid opt-in, fixed artificial school day through a real automatic stage.

This creates a fresh local pytest database and makes ordinary reserved calls.
It must never run in the normal suite or accept a real or user-provided image.
No provider retry or fallback is performed after any failed request.
"""

import hashlib
import io
import json
import os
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


def test_fixed_photo_to_real_automatic_followup(api, household):
    from conftest import _EXPECTED_TEST_DATABASE_URL, require_test_database

    require_test_database(engine, settings, _EXPECTED_TEST_DATABASE_URL)
    assert engine.dialect.name == "sqlite"
    route_path = Path(os.environ["SCHOOLSCHLAU_ISOLATED_ROUTE"])
    key_path = Path(os.environ["SCHOOLSCHLAU_ISOLATED_KEY"])
    assert route_path.is_file() and key_path.is_file()
    route = json.loads(route_path.read_text())
    assert route["provider"] == "openrouter" and route["privacy_approved"]
    assert route["routing_policy"]["enabled"] and not route["production_block_reason"]
    key = key_path.read_text().strip()
    assert key
    # The autouse isolated-database fixture restores these test-only settings.
    object.__setattr__(settings, "openrouter_api_key", key)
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

    data = artificial_page()
    # Fail closed if the fixed image renderer or its contents unexpectedly change.
    assert hashlib.sha256(data).hexdigest() == "8e1a2fd20996e8c9b3ba41f10bf7e6f1067c1659a3be8b045ad3795d74541f43"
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
            worker.process(job_id)
        with DB() as db:
            day_row = db.get(SchoolDay, day_id)
            status = day_row.preparation or {}
            auto = status.get("auto_rounds") or {}
            failures = list(db.scalars(select(Job).where(Job.child_id == child["id"], Job.status == "failed")))
            assert not failures, "A provider request failed; no retries were sent"
            assert status.get("status") != "blocked", "Preparation blocked; no retry was sent"
            assert auto.get("status") != "blocked", "Automatic stage blocked; no retry was sent"
            if auto.get("status") == "complete" and auto.get("position", 0) > 0:
                break
    else:
        pytest.fail("No completed additional automatic stage within the bounded worker ticks")

    with DB() as db:
        day_row = db.get(SchoolDay, day_id)
        page = db.get(Material, material_id)
        assert page.confirmed
        blocks = (day_row.learning_plan or {}).get("blocks", [])
        assert len(blocks) >= 2 and all(block.get("unit_id") for block in blocks)
        stage_jobs = list(db.scalars(select(Job).where(Job.child_id == child["id"], Job.kind == "study_block")))
        assert stage_jobs and all(job.status == "completed" and job.payload.get("automatic_study_stage") is True
                                  for job in stage_jobs)
        all_units = list(db.scalars(select(LearningUnit).where(LearningUnit.child_id == child["id"])))
        assert len(all_units) >= 2
        followup = db.get(LearningUnit, blocks[1]["unit_id"])
        assert followup and len(followup.questions) >= 2
        assert "Bruch vor dem Kürzen" in followup.questions[0]["prompt"]
        assert "Zähler, bevor du kürzt" in followup.questions[1]["prompt"]
        for unit in all_units:
            assert unit.status == "not_started" and unit.active_seconds == 0
            assert db.scalar(select(UnitSource).where(UnitSource.unit_id == unit.id,
                UnitSource.material_id == material_id, UnitSource.revision == page.revision))
        assert db.scalar(select(func.count()).select_from(Attempt)) == 0
        usage = list(db.scalars(select(Usage).where(Usage.child_id == child["id"])))
        evidence_target = os.getenv("SCHOOLSCHLAU_ISOLATED_EVIDENCE_OUT")
        if evidence_target:
            # Fixed artificial input and generated content only; no keys, IDs,
            # account names or production records are included in this trace.
            evidence = {"source": page.content, "stages": [{"subject": unit.subject, "topic": unit.topic,
                "explanation": unit.explanation, "questions": unit.questions} for unit in all_units],
                "usage": [{"function": row.function, "model": row.model, "cost_micros": row.cost_micros,
                           "cost_source": row.cost_source} for row in usage]}
            descriptor = os.open(evidence_target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
                json.dump(evidence, stream, ensure_ascii=False, indent=2)
        print(json.dumps({"real_provider": True, "browser_checked": False,
            "automatic_followup_jobs": len(stage_jobs), "saved_rounds": len(all_units),
            "provider_models": sorted({row.model for row in usage}),
            "known_cost_micros_usd": sum(row.cost_micros or 0 for row in usage),
            "unknown_costs": sum(row.cost_micros is None for row in usage)}))
