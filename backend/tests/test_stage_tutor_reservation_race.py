"""Automatic stage and tutor reserve at most one job per child, synthetic only."""
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from schulpilot import codex_setup, school_preparation, schulbuddy_provider
from schulpilot.config import settings
from schulpilot.db import DB, Attempt, Job, LearningUnit, Material, ProviderConfig, UnitSource, Usage, engine, now
from schulpilot.main import app
from schulpilot.schulbuddy_provider import binding_key
from schulpilot.security import audit
from sqlalchemy import event, func, select
from test_automatic_evidence_guard import add_attempt, make_practice
from test_schulbuddy import catalog
from test_stage_evidence_writer_lock import wait_for_db_lock
from test_study_path import arm_automatic_rounds

pytest_plugins = ["test_study_path"]
pytestmark = pytest.mark.skipif(engine.dialect.name != "postgresql", reason="PostgreSQL real row locks")


@pytest.fixture
def synthetic_codex():
    values = {"codex_approved": True, "codex_socket": "/synthetic/no-network.sock",
              "codex_auth_mode": "account", "synthetic_ai_enabled": True}
    original = {name: getattr(settings, name) for name in values}
    try:
        for name, value in values.items():
            object.__setattr__(settings, name, value)
        yield
    finally:
        for name, value in original.items():
            object.__setattr__(settings, name, value)


@pytest.mark.parametrize("first", ["stage", "tutor"])
def test_concurrent_tutor_and_auto_stage_reserve_only_one_job(study, monkeypatch, first, synthetic_codex):
    monkeypatch.setattr(codex_setup, "worker_models", catalog)
    monkeypatch.setattr(codex_setup, "worker_health", lambda: {"ready": True})
    with DB.begin() as db:
        config = db.get(ProviderConfig, 1)
        config.routing_policy = {"budget": {"target_eur_micros": 7000000, "warning_eur_micros": 9000000,
            "hard_eur_micros": 12000000, "eur_per_usd": "1", "fx_evidence": "Synthetic conservative test conversion",
            "fx_checked_at": int(now()), "fee_reserve_bps": 800}}
        binding = schulbuddy_provider.select_local(db, "synthetic-luna", "Synthetic privacy approval")
        binding.production_block_reason = ""
        binding.capability_evidence = "Synthetic"
        audit(db, "synthetic-operator", "schulbuddy.binding_accepted", binding_key(binding))
        unit_id = make_practice(db, study["child"]["id"])
        db.get(LearningUnit, unit_id).status = "active"
        add_attempt(db, unit_id)
        page = db.get(Material, study["materials"][0])
        db.add(UnitSource(unit_id=unit_id, material_id=page.id, revision=page.revision))
    arm_automatic_rounds(study)
    locked, release, waiting = threading.Event(), threading.Event(), threading.Event()
    pids = []
    def is_stage():
        return threading.current_thread().name.startswith("stage-claim")
    def before(_conn, cursor, statement, _params, _context, _executemany):
        if (locked.is_set() and (is_stage() != (first == "stage"))
                and statement.lstrip().lower().startswith("update children")):
            pids.append(cursor.connection.info.backend_pid)
            waiting.set()
    def after(_conn, _cursor, statement, _params, _context, _executemany):
        if (not locked.is_set() and (is_stage() == (first == "stage"))
                and statement.lstrip().lower().startswith("update children")):
            locked.set()
            assert release.wait(15)
    def automatic():
        return school_preparation.advance_auto_rounds(study["day_id"])
    def tutor():
        with TestClient(app, headers=dict(study["client"].headers)) as client:
            return client.post("/api/schulbuddy/questions", json={"page_kind": "learn", "unit_id": unit_id,
                "question": "Gib mir bitte einen Tipp."}, headers={"Idempotency-Key": "synthetic-stage-buddy-race"})
    event.listen(engine, "before_cursor_execute", before)
    event.listen(engine, "after_cursor_execute", after)
    try:
        with ThreadPoolExecutor(max_workers=1, thread_name_prefix="stage-claim") as stages, \
             ThreadPoolExecutor(max_workers=1, thread_name_prefix="tutor-request") as tutors:
            if first == "stage":
                stage_result = stages.submit(automatic)
                assert locked.wait(15)
                tutor_result = tutors.submit(tutor)
            else:
                tutor_result = tutors.submit(tutor)
                assert locked.wait(15)
                stage_result = stages.submit(automatic)
            try:
                assert waiting.wait(15)
                wait_for_db_lock(pids[0])
            finally:
                release.set()
            advanced, response = stage_result.result(timeout=15), tutor_result.result(timeout=15)
    finally:
        release.set()
        event.remove(engine, "before_cursor_execute", before)
        event.remove(engine, "after_cursor_execute", after)
    assert response.status_code == (409 if first == "stage" else 202), response.text
    with DB() as db:
        jobs = list(db.scalars(select(Job).where(Job.child_id == study["child"]["id"], Job.status.in_(("queued", "running")))))
        assert len(jobs) == 1
        assert db.scalar(select(func.count()).select_from(Usage).where(Usage.child_id == study["child"]["id"])) == 1
        assert db.scalar(select(func.count()).select_from(Attempt).where(Attempt.unit_id == unit_id)) == 1
        if response.status_code == 202:
            assert jobs[0].kind == "schulbuddy" and not advanced
        else:
            assert jobs[0].kind == "study_block" and advanced
