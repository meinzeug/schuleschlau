"""Unverified OpenRouter prices stay unknown without blocking on provider."""
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest
from schulpilot import school_preparation
from schulpilot.child_cost_models import UsageCostBalance
from schulpilot.db import DB, Job, ProviderConfig, Usage, UsageBucket, engine
from schulpilot.providers import Result, settle
from sqlalchemy import select
from test_study_path import arm_automatic_rounds

pytest_plugins = ["test_study_path"]
pytestmark = pytest.mark.skipif(engine.dialect.name != "postgresql", reason="PostgreSQL real row locks")


@pytest.mark.parametrize("operator", [False, True])
@pytest.mark.parametrize("failed", [False, True])
@pytest.mark.parametrize("existing_balance", [False, True])
def test_estimated_overrun_stays_unknown_while_provider_is_locked(study, operator, failed, existing_balance):
    arm_automatic_rounds(study)
    assert school_preparation.advance_auto_rounds(study["day_id"])
    with DB.begin() as db:
        job = db.scalar(select(Job).where(Job.kind == "study_block"))
        usage = db.scalar(select(Usage).where(Usage.job_id == job.id))
        usage.provider = "openrouter"
        # A quote exercises the branch which could otherwise allocate fees.
        usage.route_snapshot = {**(usage.route_snapshot or {}), "budget": {
            "eur_per_usd": "1", "fee_reserve_bps": 1000, "fx_checked_at": 1, "fx_evidence": "synthetic"}}
        if existing_balance:
            from schulpilot.child_cost_controls import sync_balance

            assert sync_balance(db, usage) is not None
            db.flush()
        balance = db.get(UsageCostBalance, usage.id)
        prior_balance = ((balance.held_eur_micros, balance.fee_reserved_eur_micros,
                          balance.accounted_eur_micros, balance.fx_snapshot) if balance else None)
        usage_id, bucket_ids, reserved = usage.id, list(usage.bucket_ids), usage.reserved_micros
        before = [(row.id, row.encumbered_micros, row.known_cost_micros, row.unknown_calls)
                  for row in db.scalars(select(UsageBucket).where(UsageBucket.id.in_(bucket_ids)).order_by(UsageBucket.id))]

    synthetic = Result({}, 3, 4, reserved + 999, cost_source="estimated")
    result_holder = []
    def run_settlement():
        with DB.begin() as db:
            usage = (SimpleNamespace(bucket_ids=bucket_ids, reserved_micros=reserved, provider="openrouter")
                     if operator else db.get(Usage, usage_id))
            settle(db, usage, synthetic, failed=failed)
            result_holder.append((usage.status, usage.cost_micros, usage.estimated_micros))

    with DB.begin() as editor:
        editor.execute(select(ProviderConfig.id).where(ProviderConfig.id == 1).with_for_update())
        with ThreadPoolExecutor(max_workers=1) as pool:
            pool.submit(run_settlement).result(timeout=10)
    assert result_holder == [("failed_unknown" if failed else "completed", None, reserved + 999)]
    with DB() as db:
        after = [(row.id, row.encumbered_micros, row.known_cost_micros, row.unknown_calls)
                 for row in db.scalars(select(UsageBucket).where(UsageBucket.id.in_(bucket_ids)).order_by(UsageBucket.id))]
        assert after == before
        assert not db.get(ProviderConfig, 1).emergency_stop
        if existing_balance:
            balance = db.get(UsageCostBalance, usage_id)
            assert (balance.held_eur_micros, balance.fee_reserved_eur_micros,
                    balance.accounted_eur_micros, balance.fx_snapshot) == prior_balance
        if not operator:
            usage = db.get(Usage, usage_id)
            assert (usage.cost_source, usage.reserved_micros, usage.settlement_version) == ("unknown", reserved, 1)
