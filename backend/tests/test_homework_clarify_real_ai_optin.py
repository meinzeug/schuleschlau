"""One optional real clarification for a fixed artificial homework fixture.

The earlier clarification is a deliberately seeded fixture, not a model result.
The real test is disabled by default, uses an isolated SQLite test database and
one ordinary reservation, and neither retries nor falls back after a failure.
Its temporary route is not evidence of the live installation's route or limits.
"""
import json
import os
import stat
from pathlib import Path

import pytest
from schulpilot import tutor, worker
from schulpilot.config import settings
from schulpilot.db import (
    DB,
    Activity,
    Attempt,
    Child,
    Family,
    Job,
    LearningUnit,
    Material,
    ProviderConfig,
    TutorTurn,
    Usage,
    engine,
)
from schulpilot.providers import ProviderError, Result
from sqlalchemy import func, select
from test_homework import TEXT, detail, output, prepare
from test_tutor import notebook as _notebook

FIXED_TEXT = "Ein Rechteck ist 7 cm lang und 4 cm breit. Wie groß ist seine Fläche in cm²?"


@pytest.fixture
def artificial_book(api, household):
    yield from _notebook.__wrapped__(api, household)


def seed_previous_clarification(book):
    """Seed only fixed artificial evidence; never treat it as an AI response."""
    assert TEXT == FIXED_TEXT
    prepare(book)
    with DB.begin() as db:
        page = db.get(Material, book["material_id"])
        child = db.get(Child, page.child_id)
        assert page.content == TEXT and page.confirmed and page.purpose == "homework"
        previous = TutorTurn(
            child_id=child.id, user_id=child.user_id, material_id=page.id, status="ready",
            homework_context={"action": "analyze", "sequence": 1},
            question="Künstliche Testfrage: Welche Aufgabe ist gemeint?",
            reply={"kind": "homework_analysis", "phase": "clarify", "tasks": [],
                   "answer": "Welche Aufgabe möchtest du ansehen?", "next_step": "Nenne die Zeile.",
                   "next_question": "Welche Zeile meinst du?"},
            source_revisions=tutor.snapshots([page]),
        )
        db.add(previous)
        db.flush()
        return previous.id


def run_clarification(book, previous_id, *, real_provider, expect_success=True, verify_route=False,
                      expect_reservation_denied=False):
    from conftest import _EXPECTED_TEST_DATABASE_URL, require_test_database

    require_test_database(engine, settings, _EXPECTED_TEST_DATABASE_URL)
    assert engine.dialect.name == "sqlite"
    with DB() as db:
        assert db.scalar(select(func.count()).select_from(Usage)) == 0
        units_before = db.scalar(select(func.count()).select_from(LearningUnit))
        assert db.scalar(select(func.count()).select_from(Attempt)) == 0
    response = book["client"].post(f"/api/children/{book['child']['id']}/tutor/questions", json={
        "material_id": book["material_id"], "question": "Ich meine die erste Aufgabe.",
        "homework": {"action": "clarify", "analysis_id": previous_id, "draft": ""},
    }, headers={"Idempotency-Key": "isolated-clarify-fixed-artificial-001"})
    if expect_reservation_denied:
        assert response.status_code == 429
        with DB() as db:
            assert db.scalar(select(func.count()).select_from(Usage)) == 0
            assert db.scalar(select(func.count()).select_from(Job).where(Job.child_id == book["child"]["id"])) == 0
        return {"reservation_denied": True}
    assert response.status_code == 202
    turn_id = response.json()["id"]
    with DB() as db:
        turn = db.get(TutorTurn, turn_id)
        job_id = turn.job_id
        usage = list(db.scalars(select(Usage).where(Usage.job_id == job_id)))
        assert len(usage) == 1 and usage[0].status == "reserved"
        if verify_route:
            assert usage[0].reserved_micros <= 5_000_000
            assert usage[0].model == os.environ["SCHOOLSCHLAU_ISOLATED_EXPECTED_MODEL"]
            assert usage[0].route_snapshot["route"]["upstreams"] == [os.environ["SCHOOLSCHLAU_ISOLATED_EXPECTED_UPSTREAM"]]
        assert db.scalar(select(func.count()).select_from(Job).where(Job.child_id == book["child"]["id"])) == 1
        assert db.scalar(select(func.count()).select_from(Attempt)) == 0
        assert not db.get(Job, job_id).payload.get("local_check")
        assert worker.claim(db) == job_id
    worker.process(job_id)  # Exactly one dispatch, no scheduler loop or retry.
    with DB() as db:
        job = db.get(Job, job_id)
        turn = db.get(TutorTurn, turn_id)
        usage = list(db.scalars(select(Usage).where(Usage.job_id == job_id)))
        assert len(usage) == 1
        row = usage[0]
        summary = {"real_provider": real_provider, "fixture_previous_turn": True,
                   "job_status": job.status, "usage_status": row.status, "provider": row.provider,
                   "model": row.model, "cost_micros_usd": row.cost_micros,
                   "reserved_micros_usd": row.reserved_micros, "cost_source": row.cost_source,
                   "response_phase": (turn.reply or {}).get("phase")}
        # Artificial fixture only; never print model text, credentials or request bodies.
        if real_provider:
            print(json.dumps(summary, ensure_ascii=False))
        if expect_success:
            assert job.status == "completed" and turn.status == "ready", "Clarification failed; no retry was sent"
            assert turn.reply["phase"] in ("analyzed", "clarify")
            assert row.status == "completed"
            if turn.reply["phase"] == "clarify":
                assert isinstance(turn.reply["next_question"], str) and turn.reply["next_question"].strip()
            else:
                assert turn.reply["tasks"]
            for task in turn.reply["tasks"]:
                assert task["source_quote"] in TEXT
        else:
            assert job.status == "failed" and turn.status == "failed"
        assert db.scalar(select(func.count()).select_from(Job).where(Job.child_id == book["child"]["id"])) == 1
        assert db.scalar(select(func.count()).select_from(Attempt)) == 0
        assert db.scalar(select(func.count()).select_from(LearningUnit)) == units_before
        assert not list(db.scalars(select(Activity).where(Activity.child_id == book["child"]["id"],
            Activity.kind.in_(["answer", "heartbeat", "unit_completed"]))))
    assert detail(book)["turns"][-1]["id"] == turn_id
    return summary


def test_fixed_clarification_fixture_dispatches_once_with_mock(artificial_book, monkeypatch):
    previous_id = seed_previous_clarification(artificial_book)
    calls = []

    def request(_config, function, payload):
        calls.append(function)
        assert function == "tutor" and payload["sources"][0]["content"] == TEXT
        assert payload["homework"]["action"] == "clarify"
        assert payload["homework"]["previous_clarification"]["next_question"] == "Welche Zeile meinst du?"
        return Result(output(analyze=True), 50, 80, 12)

    monkeypatch.setattr(tutor, "request_provider", request)
    summary = run_clarification(artificial_book, previous_id, real_provider=False)
    assert calls == ["tutor"] and summary["response_phase"] == "analyzed"


def test_failed_mock_clarification_is_not_retried(artificial_book, monkeypatch):
    previous_id = seed_previous_clarification(artificial_book)
    calls = []

    def request(_config, function, _payload):
        calls.append(function)
        raise ProviderError("Künstlicher Anbieterfehler")

    monkeypatch.setattr(tutor, "request_provider", request)
    summary = run_clarification(artificial_book, previous_id, real_provider=False, expect_success=False)
    assert calls == ["tutor"] and summary["job_status"] == "failed"
    assert summary["cost_micros_usd"] is None and summary["reserved_micros_usd"] > 0


def run_with_isolated_route(artificial_book, *, real_provider, verify_route=False, expect_reservation_denied=False):
    from conftest import _EXPECTED_TEST_DATABASE_URL, require_test_database

    require_test_database(engine, settings, _EXPECTED_TEST_DATABASE_URL)
    assert engine.dialect.name == "sqlite"
    route_path = Path(os.environ["SCHOOLSCHLAU_ISOLATED_ROUTE"])
    repo_root = Path(__file__).resolve().parents[2]
    for path in (route_path,):
        assert path.is_file() and not path.is_symlink() and stat.S_IMODE(path.stat().st_mode) == 0o600
        assert not path.resolve().is_relative_to(repo_root)
    route = json.loads(route_path.read_text())
    allowed = {column.name for column in ProviderConfig.__table__.columns} - {"id", "revision", "encrypted_key"}
    assert isinstance(route, dict) and set(route) <= allowed
    assert route.get("provider") == "openrouter" and route.get("privacy_approved") is True
    assert route.get("emergency_stop") is False and not route.get("production_block_reason")
    assert route.get("routing_policy", {}).get("enabled") is True
    inherited_key = os.getenv("SCHOOLSCHLAU_ISOLATED_USE_INHERITED_KEY") == "1"
    if inherited_key:
        assert not os.getenv("SCHOOLSCHLAU_ISOLATED_KEY") and settings.openrouter_api_key
    else:
        key_path = Path(os.environ["SCHOOLSCHLAU_ISOLATED_KEY"])
        assert key_path.is_file() and not key_path.is_symlink() and stat.S_IMODE(key_path.stat().st_mode) == 0o600
        assert not key_path.resolve().is_relative_to(repo_root)
        key = key_path.read_text().strip()
        assert key
        object.__setattr__(settings, "openrouter_api_key", key)
    previous_id = seed_previous_clarification(artificial_book)
    # Isolated test configuration and limits, never a copy of the production
    # ledger. Unknown costs retain the normal reservation in this test DB.
    object.__setattr__(settings, "real_data_approved", True)
    object.__setattr__(settings, "privacy_evidence", "Explicit fixed artificial clarification test")
    with DB.begin() as db:
        config = db.get(ProviderConfig, 1)
        for name, value in route.items():
            setattr(config, name, value)
        config.encrypted_key = None
        family = db.get(Family, artificial_book["family_id"])
        family.call_limit = 1
        family.budget_micros = 5_000_000
    return run_clarification(artificial_book, previous_id, real_provider=real_provider, verify_route=verify_route,
                             expect_reservation_denied=expect_reservation_denied)


@pytest.mark.parametrize("inherited", [False, True])
def test_isolated_route_configuration_with_mock(artificial_book, monkeypatch, tmp_path, inherited):
    from test_model_routing import policy

    route = {"provider": "openrouter", "model": "openai/gpt-6.1-sol", "emergency_stop": False,
             "privacy_approved": True, "production_block_reason": "", "openrouter_free_only": False,
             "routing_policy": policy()}
    route_file = tmp_path / "route.json"
    route_file.write_text(json.dumps(route))
    route_file.chmod(0o600)
    monkeypatch.setenv("SCHOOLSCHLAU_ISOLATED_ROUTE", str(route_file))
    if inherited:
        monkeypatch.setenv("SCHOOLSCHLAU_ISOLATED_USE_INHERITED_KEY", "1")
        monkeypatch.delenv("SCHOOLSCHLAU_ISOLATED_KEY", raising=False)
        object.__setattr__(settings, "openrouter_api_key", "SYNTHETIC-NOT-A-REAL-KEY")
    else:
        key_file = tmp_path / "artificial-key"
        key_file.write_text("SYNTHETIC-NOT-A-REAL-KEY")
        key_file.chmod(0o600)
        monkeypatch.setenv("SCHOOLSCHLAU_ISOLATED_KEY", str(key_file))
    calls = []

    def request(_config, function, payload):
        calls.append(function)
        assert payload["homework"]["action"] == "clarify" and payload["sources"][0]["content"] == TEXT
        return Result(output(analyze=True), 50, 80, 12)

    monkeypatch.setattr(tutor, "request_provider", request)
    monkeypatch.setenv("SCHOOLSCHLAU_ISOLATED_EXPECTED_MODEL", "openai/gpt-6.1-sol")
    monkeypatch.setenv("SCHOOLSCHLAU_ISOLATED_EXPECTED_UPSTREAM", "azure")
    summary = run_with_isolated_route(artificial_book, real_provider=False, verify_route=True)
    assert calls == ["tutor"] and summary["response_phase"] == "analyzed"


@pytest.mark.parametrize("reserved,denied", [(5_000_000, False), (5_000_001, True)])
def test_isolated_budget_boundary_with_mock(artificial_book, monkeypatch, tmp_path, reserved, denied):
    from test_model_routing import policy

    synthetic_policy = policy()
    for route in synthetic_policy["routes"].values():
        route["reserve_micros"] = reserved
    route = {"provider": "openrouter", "model": "openai/gpt-6.1-sol", "emergency_stop": False,
             "privacy_approved": True, "production_block_reason": "", "openrouter_free_only": False,
             "reserve_micros": reserved, "global_limit_micros": 6_000_000, "routing_policy": synthetic_policy}
    route_file = tmp_path / "route.json"
    key_file = tmp_path / "artificial-key"
    route_file.write_text(json.dumps(route))
    key_file.write_text("SYNTHETIC-NOT-A-REAL-KEY")
    route_file.chmod(0o600)
    key_file.chmod(0o600)
    monkeypatch.setenv("SCHOOLSCHLAU_ISOLATED_ROUTE", str(route_file))
    monkeypatch.setenv("SCHOOLSCHLAU_ISOLATED_KEY", str(key_file))
    monkeypatch.setenv("SCHOOLSCHLAU_ISOLATED_EXPECTED_MODEL", "openai/gpt-6.1-sol")
    monkeypatch.setenv("SCHOOLSCHLAU_ISOLATED_EXPECTED_UPSTREAM", "azure")
    calls = []

    def request(_config, function, _payload):
        calls.append(function)
        return Result(output(analyze=True), 50, 80, 12)

    monkeypatch.setattr(tutor, "request_provider", request)
    summary = run_with_isolated_route(artificial_book, real_provider=False, verify_route=True,
                                      expect_reservation_denied=denied)
    assert calls == ([] if denied else ["tutor"])
    assert summary == {"reservation_denied": True} if denied else summary["reserved_micros_usd"] == reserved


@pytest.mark.skipif(os.getenv("SCHOOLSCHLAU_ISOLATED_CLARIFY_REAL_AI") != "1",
                    reason="Explicit opt-in required for a single isolated real-provider call")
def test_fixed_clarification_with_real_provider(artificial_book):
    run_with_isolated_route(artificial_book, real_provider=True, verify_route=True)
