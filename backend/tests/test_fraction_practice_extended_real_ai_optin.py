"""One explicitly opted-in, isolated real request with a fixed fictional source."""

import json
import os
from pathlib import Path

import pytest
from conftest import _EXPECTED_TEST_DATABASE_URL, HEADERS, require_test_database
from fastapi.testclient import TestClient
from schulpilot.config import settings
from schulpilot.db import DB, Family, Job, ProviderConfig, Usage, engine
from schulpilot.main import app
from sqlalchemy import select
from test_auto_followup_real_ai_optin import checked_inherited_key, checked_reserved_route, checked_route
from test_coaching import process_next
from test_coaching_stages import ask_practice
from test_fraction_practice_extended_plan import RULE
from test_fraction_practice_extended_worker import seed_review
from test_unit_fraction_practice import setup_practice

pytestmark = pytest.mark.skipif(
    os.environ.get("SCHOOLSCHLAU_ISOLATED_EXTENDED_FRACTION_REAL_AI") != "1",
    reason="Explicit opt-in required for the single artificial OpenRouter call",
)
MAX_TEST_RESERVE = 100_000


def test_one_confirmed_artificial_five_task_round(household):
    require_test_database(engine, settings, _EXPECTED_TEST_DATABASE_URL)
    assert engine.dialect.name == "sqlite"
    checked_inherited_key(os.environ, settings.openrouter_api_key)
    expected = json.loads(os.environ["SCHOOLSCHLAU_ISOLATED_EXPECTED_ROUTES"])
    route = checked_route(Path(os.environ["SCHOOLSCHLAU_ISOLATED_ROUTE"]), expected)
    object.__setattr__(settings, "extended_fraction_practice_enabled", True)
    object.__setattr__(settings, "real_data_approved", True)
    object.__setattr__(settings, "privacy_evidence", "Explicit isolated synthetic mixed-number follow-up verification")

    with DB.begin() as db:
        cfg = db.get(ProviderConfig, 1)
        for key, value in route.items():
            setattr(cfg, key, value)
        cfg.encrypted_key = None
        family = db.get(Family, household[0]["families"][0]["id"])
        family.call_limit = 1
        family.budget_micros = MAX_TEST_RESERVE

    unit_id, _, _, _ = setup_practice(household, two_focus=True, content=RULE)
    original_questions, _, _ = seed_review(unit_id)
    with TestClient(app, headers=HEADERS) as client:
        logged = client.post("/api/auth/login", json={"username": household[1]["username"],
                                                       "password": "secure-child-pass-123"})
        assert logged.status_code == 200
        client.headers["Authorization"] = "Bearer " + logged.json()["token"]
        job_id = ask_practice(client, unit_id, "one-isolated-real-fraction-followup")
        with DB() as db:
            job = db.get(Job, job_id)
            assert job.kind == "coach_practice" and job.payload["practice_plan"]["effective_count"] == 5
            usages = list(db.scalars(select(Usage)))
            assert len(usages) == 1 and usages[0].job_id == job_id
            checked_reserved_route(usages[0], expected)
            assert 0 < usages[0].reserved_micros <= MAX_TEST_RESERVE
        assert process_next() == job_id
        with DB() as db:
            job = db.get(Job, job_id)
            usages = list(db.scalars(select(Usage)))
            assert len(usages) == 1
            usage = usages[0]
            print(json.dumps({"job_status": job.status, "model": usage.model, "cost_micros_usd": usage.cost_micros,
                              "reserved_micros_usd": usage.reserved_micros}))
            assert job.status == "completed", job.error
            assert usage.cost_micros is not None and 0 <= usage.cost_micros <= MAX_TEST_RESERVE
            round_id = job.result["unit_id"]
        old = client.get(f"/api/units/{unit_id}")
        assert old.status_code == 200
        assert [q["id"] for q in old.json()["questions"]] == [q["id"] for q in original_questions]
        reopened = client.get(f"/api/units/{round_id}")
        assert reopened.status_code == 200
        questions = reopened.json()["questions"]
        assert [q["id"] for q in questions] == ["q1", "q2", "q3", "q4", "q5"]
        assert all("answer" not in q for q in questions)
