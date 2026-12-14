"""No application integration, production database or real provider I/O."""
from dataclasses import replace

import pytest
from schulpilot.notebook_photo_pair_ledger import claim_second, hold_pair, holds, metadata
from sqlalchemy import create_engine, select
from test_notebook_photo_pair_guard import QUOTE, SOURCE

FIRST, SECOND, OTHER = "1" * 32, "2" * 32, "3" * 32


@pytest.fixture
def pair_engine(tmp_path):
    e = create_engine("sqlite:///" + str(tmp_path / "synthetic-pair.sqlite"))
    metadata.create_all(e)
    yield e
    e.dispose()


def test_hold_retry_cannot_change_scope_and_second_claim_is_once(pair_engine):
    with pair_engine.begin() as conn:
        assert hold_pair(conn, FIRST, QUOTE, SOURCE)
        assert hold_pair(conn, FIRST, QUOTE, SOURCE)
        assert not hold_pair(conn, FIRST, QUOTE, replace(SOURCE, material_revision=2))
    with pair_engine.begin() as conn:
        assert not claim_second(conn, FIRST, SECOND, QUOTE, SOURCE, settled_first_eur_micros=None)
        assert claim_second(conn, FIRST, SECOND, QUOTE, SOURCE, settled_first_eur_micros=500)
        assert not claim_second(conn, FIRST, OTHER, QUOTE, SOURCE, settled_first_eur_micros=500)
        assert conn.scalar(select(holds.c.second_job_id)) == SECOND


def test_over_budget_creates_no_hold_and_source_mismatch_cannot_claim(pair_engine):
    with pair_engine.begin() as conn:
        assert not hold_pair(conn, FIRST, replace(QUOTE, first_eur_micros=1_800_001), SOURCE)
        assert conn.scalar(select(holds.c.first_job_id)) is None
        assert hold_pair(conn, FIRST, QUOTE, SOURCE)
        assert not claim_second(conn, FIRST, SECOND, QUOTE, replace(SOURCE, material_revision=2),
                                settled_first_eur_micros=500)
        assert conn.scalar(select(holds.c.second_job_id)) is None


def test_rolled_back_claim_can_be_taken_again(pair_engine):
    with pair_engine.begin() as conn:
        assert hold_pair(conn, FIRST, QUOTE, SOURCE)
    with pair_engine.connect() as conn:
        assert claim_second(conn, FIRST, SECOND, QUOTE, SOURCE, settled_first_eur_micros=500)
        conn.rollback()
    with pair_engine.begin() as conn:
        assert claim_second(conn, FIRST, OTHER, QUOTE, SOURCE, settled_first_eur_micros=500)


def test_postgres_concurrent_reservations_cannot_claim_second_twice():
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from schulpilot.db import engine

    if engine.dialect.name != "postgresql":
        pytest.skip("PostgreSQL test cluster required")
    metadata.create_all(engine)
    try:
        with engine.begin() as conn:
            assert hold_pair(conn, FIRST, QUOTE, SOURCE)
        barrier = Barrier(2, timeout=10)

        def claim(job_id):
            with engine.begin() as conn:
                barrier.wait()
                return claim_second(conn, FIRST, job_id, QUOTE, SOURCE, settled_first_eur_micros=500)
        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(claim, (SECOND, OTHER)))
        assert sorted(outcomes) == [False, True]
        with engine.connect() as conn:
            assert conn.scalar(select(holds.c.second_job_id)) == (SECOND if outcomes[0] else OTHER)
    finally:
        metadata.drop_all(engine)
