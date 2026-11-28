"""Automatic stage reservation/publication with real PostgreSQL locks."""
import json
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from schulpilot import providers, school_preparation, study_path, worker
from schulpilot.db import (
    DB,
    Attempt,
    Child,
    CreditPurchase,
    Family,
    Installation,
    Job,
    ProviderConfig,
    SchoolDay,
    Session,
    Usage,
    User,
    engine,
)
from schulpilot.security import encrypt
from sqlalchemy import event, func, select, update
from test_stage_evidence_writer_lock import wait_for_db_lock
from test_study_path import arm_automatic_rounds

pytest_plugins = ["test_study_path"]
pytestmark = pytest.mark.skipif(engine.dialect.name != "postgresql", reason="PostgreSQL real row locks")


def origin(study):
    with DB() as db:
        state = db.get(SchoolDay, study["day_id"]).preparation
        return state["user_id"], state["session_id"]


@pytest.mark.parametrize("row", ["user", "session"])
def test_busy_sender_defers_auto_reservation_without_cost(study, row):
    arm_automatic_rounds(study)
    user_id, session_id = origin(study)
    with DB() as holder:
        if row == "user":
            holder.execute(update(User).where(User.id == user_id).values(disabled=User.disabled))
        else:
            holder.execute(update(Session).where(Session.id == session_id).values(revoked=Session.revoked))
        try:
            with ThreadPoolExecutor(max_workers=1) as pool:
                assert pool.submit(school_preparation.advance_auto_rounds, study["day_id"]).result(timeout=15) is False
            with DB() as db:
                assert db.get(SchoolDay, study["day_id"]).preparation["auto_rounds"]["status"] == "pending"
                assert db.scalar(select(func.count()).select_from(Job)) == 0
                assert db.scalar(select(func.count()).select_from(Usage)) == 0
        finally:
            holder.rollback()
    assert school_preparation.advance_auto_rounds(study["day_id"])


@pytest.mark.parametrize("row", ["user", "session", "provider", "installation"])
def test_busy_operator_or_sender_wins_publication_without_losing_cost(study, stage_transport, monkeypatch, row):
    arm_automatic_rounds(study)
    user_id, session_id = origin(study)
    assert school_preparation.advance_auto_rounds(study["day_id"])
    with DB() as db:
        job_id = worker.claim(db)
        before = db.scalar(select(func.count()).select_from(Attempt))
    entered, release = threading.Event(), threading.Event()
    original = study_path.request_provider

    def delayed(*args, **kwargs):
        result = original(*args, **kwargs)
        result.cost_micros, result.cost_source = 123, "reported"
        entered.set()
        assert release.wait(15)
        return result

    monkeypatch.setattr(study_path, "request_provider", delayed)
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(worker.process, job_id)
        assert entered.wait(15)
        with DB() as holder:
            if row == "user":
                holder.execute(update(User).where(User.id == user_id).values(disabled=User.disabled))
            elif row == "session":
                holder.execute(update(Session).where(Session.id == session_id).values(revoked=Session.revoked))
            elif row == "provider":
                holder.execute(update(ProviderConfig).where(ProviderConfig.id == 1).values(revision=ProviderConfig.revision))
            else:
                holder.execute(update(Installation).where(Installation.id == 1).values(revision=Installation.revision))
            try:
                release.set()
                pending.result(timeout=15)
            finally:
                holder.rollback()
    with DB() as db:
        assert db.get(Job, job_id).status == "failed"
        usage = db.scalar(select(Usage).where(Usage.job_id == job_id))
        assert usage.status == "failed_billed" and usage.cost_micros == 123
        assert db.scalar(select(func.count()).select_from(Attempt)) == before
    assert len(stage_transport["calls"]) == 1


def test_privacy_withdrawal_during_reservation_rolls_back_automatic_job(study, stage_transport, monkeypatch):
    arm_automatic_rounds(study)
    original, changed = providers.external_allowed, []

    def revoke(*args, **kwargs):
        result = original(*args, **kwargs)
        if not changed:
            changed.append(True)
            with DB.begin() as db:
                item = db.get(Installation, 1)
                item.encrypted_settings = encrypt(json.dumps({"real_data_approved": False}))
                item.revision += 1
        return result

    monkeypatch.setattr(providers, "external_allowed", revoke)
    assert school_preparation.advance_auto_rounds(study["day_id"])
    with DB() as db:
        assert db.get(SchoolDay, study["day_id"]).preparation["auto_rounds"]["status"] == "blocked"
        assert db.scalar(select(func.count()).select_from(Job)) == 0
        assert db.scalar(select(func.count()).select_from(Usage)) == 0
    assert stage_transport["calls"] == []


@pytest.mark.parametrize("row", ["user", "session"])
def test_sender_revocation_waits_after_final_stage_authority_check(study, stage_transport, monkeypatch, row):
    arm_automatic_rounds(study)
    user_id, session_id = origin(study)
    assert school_preparation.advance_auto_rounds(study["day_id"])
    with DB() as db:
        job_id = worker.claim(db)
    entered, release, waiting, pids = threading.Event(), threading.Event(), threading.Event(), []
    original = study_path.job_context

    def checked(*args, **kwargs):
        result = original(*args, **kwargs)
        if stage_transport["calls"]:
            entered.set()
            assert release.wait(15)
        return result

    def gate(_conn, cursor, statement, _params, _context, _executemany):
        if statement.lstrip().lower().startswith("update " + ("users" if row == "user" else "sessions")):
            pids.append(cursor.connection.info.backend_pid)
            waiting.set()

    def revoke():
        with DB.begin() as db:
            if row == "user":
                db.execute(update(User).where(User.id == user_id).values(disabled=True))
            else:
                db.execute(update(Session).where(Session.id == session_id).values(revoked=True))

    monkeypatch.setattr(study_path, "job_context", checked)
    event.listen(engine, "before_cursor_execute", gate)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            pending = pool.submit(worker.process, job_id)
            try:
                assert entered.wait(15)
                changed = pool.submit(revoke)
                assert waiting.wait(15)
                wait_for_db_lock(pids[0])
            finally:
                release.set()
            pending.result(timeout=15)
            changed.result(timeout=15)
    finally:
        release.set()
        event.remove(engine, "before_cursor_execute", gate)
    with DB() as db:
        assert db.get(Job, job_id).status == "completed"
    assert len(stage_transport["calls"]) == 1


@pytest.mark.parametrize("overrun", ["model", "fees"])
def test_overrun_settlement_and_other_reservation_preserve_stop_and_receipts(study, api, overrun):
    from conftest import create_child
    from schulpilot.providers import Result, reserve, settle

    arm_automatic_rounds(study)
    assert school_preparation.advance_auto_rounds(study["day_id"])
    second_child = create_child(api, study["parent"], username="test-child-second")
    with DB.begin() as db:
        first_job = db.scalar(select(Job).where(Job.kind == "study_block"))
        first_id = first_job.id
        if overrun == "fees":
            usage = db.scalar(select(Usage).where(Usage.job_id == first_id))
            usage.route_snapshot = {**(usage.route_snapshot or {}), "budget": {
                "eur_per_usd": "1", "fee_reserve_bps": 0, "fx_checked_at": 1, "fx_evidence": "synthetic"}}
            db.add(CreditPurchase(id="synthetic-high-fee", credits_micros=123, fee_micros=1000))
        second = Job(child_id=second_child["id"], kind="unit", status="queued", payload={}, idempotency="race-reserve")
        db.add(second)
        db.flush()
        second_id = second.id

    reserve_at_bucket, settle_at_provider, release_reserve = threading.Event(), threading.Event(), threading.Event()
    def gate(_conn, _cursor, statement, _params, _context, _executemany):
        sql = statement.lstrip().lower()
        name = threading.current_thread().name
        if name.startswith("other-reserve") and sql.startswith("update usage_buckets"):
            reserve_at_bucket.set()
            assert release_reserve.wait(15)
        if name.startswith("overrun-settle") and "from provider_config" in sql and "for update" in sql:
            settle_at_provider.set()

    def other_reservation():
        with DB.begin() as db:
            child = db.get(Child, second_child["id"])
            reserve(db, db.get(Family, child.family_id), child.id, second_id, "unit")

    def overrun_settlement():
        with DB.begin() as db:
            usage = db.scalar(select(Usage).where(Usage.job_id == first_id))
            settle(db, usage, Result({}, 1, 1, 1234 if overrun == "model" else 123, cost_source="reported"), failed=True)

    event.listen(engine, "before_cursor_execute", gate)
    try:
        with ThreadPoolExecutor(max_workers=1, thread_name_prefix="other-reserve") as reserve_pool, \
             ThreadPoolExecutor(max_workers=1, thread_name_prefix="overrun-settle") as settle_pool:
            pending_reserve = reserve_pool.submit(other_reservation)
            try:
                assert reserve_at_bucket.wait(15)
                pending_settle = settle_pool.submit(overrun_settlement)
                assert settle_at_provider.wait(15)
            finally:
                release_reserve.set()
            pending_reserve.result(timeout=20)
            pending_settle.result(timeout=20)
    finally:
        release_reserve.set()
        event.remove(engine, "before_cursor_execute", gate)
    with DB() as db:
        config = db.get(ProviderConfig, 1)
        usage = db.scalar(select(Usage).where(Usage.job_id == first_id))
        assert config.emergency_stop
        assert usage.status == "failed_billed" and usage.cost_micros == (1234 if overrun == "model" else 123)
        assert db.scalar(select(func.count()).select_from(Usage).where(Usage.job_id == second_id)) == 1


def test_overrun_waits_for_operator_then_preserves_stop_and_actual_price(study, stage_transport, monkeypatch):
    arm_automatic_rounds(study)
    assert school_preparation.advance_auto_rounds(study["day_id"])
    with DB() as db:
        job_id = worker.claim(db)
    entered, release, waiting, pids = threading.Event(), threading.Event(), threading.Event(), []
    original = study_path.request_provider

    def delayed(*args, **kwargs):
        result = original(*args, **kwargs)
        result.cost_micros, result.cost_source = 1234, "reported"
        entered.set()
        assert release.wait(15)
        return result

    def gate(_conn, cursor, statement, _params, _context, _executemany):
        sql = statement.lower()
        if "from provider_config" in sql and "for update" in sql and "nowait" not in sql:
            pids.append(cursor.connection.info.backend_pid)
            waiting.set()

    monkeypatch.setattr(study_path, "request_provider", delayed)
    event.listen(engine, "before_cursor_execute", gate)
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            pending = pool.submit(worker.process, job_id)
            assert entered.wait(15)
            with DB() as holder:
                holder.execute(update(ProviderConfig).where(ProviderConfig.id == 1).values(revision=ProviderConfig.revision))
                try:
                    release.set()
                    assert waiting.wait(15)
                    wait_for_db_lock(pids[0])
                finally:
                    holder.rollback()
            pending.result(timeout=15)
    finally:
        release.set()
        event.remove(engine, "before_cursor_execute", gate)
    with DB() as db:
        assert db.get(Job, job_id).status == "failed"
        assert db.get(ProviderConfig, 1).emergency_stop
        usage = db.scalar(select(Usage).where(Usage.job_id == job_id))
        assert usage.status == "failed_billed" and usage.cost_micros == 1234
    assert len(stage_transport["calls"]) == 1
