"""Artificial probe/accounting race, never contacts the Codex worker."""
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from schulpilot import schulbuddy_provider, schulbuddy_setup
from schulpilot.db import DB, OperatorJob, ProviderConfig, UsageBucket, engine
from schulpilot.providers import Result
from schulpilot.schulbuddy_schemas import synthetic_payload
from sqlalchemy import event, select, update
from test_schulbuddy import book as book_fixture
from test_stage_evidence_writer_lock import wait_for_db_lock

pytestmark = pytest.mark.skipif(engine.dialect.name != "postgresql", reason="PostgreSQL real row locks")


@pytest.fixture
def book(api, household, monkeypatch):
    yield from book_fixture.__wrapped__(api, household, monkeypatch)


def test_probe_receipt_and_other_provider_publication_do_not_deadlock(api, book, monkeypatch):
    with DB.begin() as db:
        schulbuddy_provider.select_local(db, "synthetic-luna", "Synthetic explicit account privacy approval")

    def fixed(_config, _function, _payload, **_kwargs):
        text = synthetic_payload()["sources"][0]["content"]
        return Result({"answer": "Künstlich", "next_question": None,
            "sources": [{"ref": "p1", "quote": text}], "starters": []}, 40, 30, 1, cost_source="reported")

    monkeypatch.setattr(schulbuddy_setup, "request_provider", fixed)
    at_provider, release, at_bucket, pids = threading.Event(), threading.Event(), threading.Event(), []

    def gate(_conn, cursor, statement, _params, _context, _executemany):
        sql, name = statement.lower(), threading.current_thread().name
        if name.startswith("probe-final") and sql.lstrip().startswith("update provider_config"):
            at_provider.set()
            assert release.wait(15)
        elif name.startswith("buddy-final") and "from provider_config" in sql and "for update" in sql:
            pids.append(cursor.connection.info.backend_pid)
            at_bucket.set()

    def other_commit():
        with DB.begin() as db:
            list(db.scalars(select(ProviderConfig.id).where(ProviderConfig.id.in_((1, 2)))
                            .order_by(ProviderConfig.id).with_for_update()))
            bucket = db.scalar(select(UsageBucket.id).where(UsageBucket.id.like("global:%")))
            db.execute(update(UsageBucket).where(UsageBucket.id == bucket).values(calls=UsageBucket.calls))

    event.listen(engine, "before_cursor_execute", gate)
    try:
        with ThreadPoolExecutor(max_workers=1, thread_name_prefix="probe-final") as probes, \
             ThreadPoolExecutor(max_workers=1, thread_name_prefix="buddy-final") as buddies:
            pending_probe = probes.submit(schulbuddy_setup.probe_once)
            try:
                assert at_provider.wait(15)
                pending_other = buddies.submit(other_commit)
                assert at_bucket.wait(15)
                wait_for_db_lock(pids[0])
            finally:
                release.set()
            result = pending_probe.result(timeout=20)
            pending_other.result(timeout=20)
    finally:
        release.set()
        event.remove(engine, "before_cursor_execute", gate)
    assert result["available"] and result["cost_micros_usd"] == 1
    with DB() as db:
        bucket = db.scalar(select(UsageBucket).where(UsageBucket.id.like("global:%")))
        assert bucket.known_cost_micros == 1 and bucket.unknown_calls == 0


@pytest.mark.parametrize("provider_id", [1, 2])
def test_probe_records_cost_when_provider_changes_during_final_commit(api, book, monkeypatch, provider_id):
    with DB.begin() as db:
        schulbuddy_provider.select_local(db, "synthetic-luna", "Synthetic explicit account privacy approval")
    entered, release, waiting, pids = threading.Event(), threading.Event(), threading.Event(), []

    def fixed(_config, _function, _payload, **_kwargs):
        text = synthetic_payload()["sources"][0]["content"]
        result = Result({"answer": "Künstlich", "next_question": None,
            "sources": [{"ref": "p1", "quote": text}], "starters": []}, 40, 30, 1, cost_source="reported")
        entered.set()
        assert release.wait(15)
        return result

    def gate(_conn, cursor, statement, _params, _context, _executemany):
        sql = statement.lower()
        if entered.is_set() and "from provider_config" in sql and "for update" in sql:
            pids.append(cursor.connection.info.backend_pid)
            waiting.set()

    monkeypatch.setattr(schulbuddy_setup, "request_provider", fixed)
    event.listen(engine, "before_cursor_execute", gate)
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            pending = pool.submit(schulbuddy_setup.probe_once)
            assert entered.wait(15)
            with DB() as holder:
                values = {"revision": ProviderConfig.revision + 1}
                if provider_id == 1:
                    values["emergency_stop"] = True
                holder.execute(update(ProviderConfig).where(ProviderConfig.id == provider_id).values(**values))
                try:
                    release.set()
                    assert waiting.wait(15)
                    wait_for_db_lock(pids[0])
                finally:
                    holder.commit()
            result = pending.result(timeout=15)
    finally:
        release.set()
        event.remove(engine, "before_cursor_execute", gate)
    assert not result["available"] and result["cost_micros_usd"] == 1
    with DB() as db:
        job = db.get(OperatorJob, result["id"])
        assert job.status == "failed" and job.report[0]["cost_micros_usd"] == 1
        bucket = db.scalar(select(UsageBucket).where(UsageBucket.id.like("global:%")))
        assert bucket.known_cost_micros == 1 and bucket.unknown_calls == 0
        if provider_id == 1:
            assert db.get(ProviderConfig, 1).emergency_stop
