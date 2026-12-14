"""Synthetic billing-row tests; no provider credentials or network."""
import pytest
import sqlalchemy as sa
from schulpilot.db import Usage
from schulpilot.notebook_photo_pair_guard import PhotoScope
from schulpilot.notebook_photo_pair_quote import Quote
from schulpilot.notebook_photo_pair_settlement import first_photo_charge

PHOTO = PhotoScope("a"*32, "b"*32, "c"*32, 1, "d"*64)
FIRST = "e"*32
QUOTE = Quote("luna", "sol", 1_800_000, 1_800_000, 3, "f"*64)
RECEIPT = dict(job_id=FIRST, family_id=PHOTO.family_id, child_id=PHOTO.child_id,
               function="extract", provider="openrouter", config_revision=3,
               status="completed", settlement_version=1, cost_source="reported",
               charged_eur_micros=600, reserved_eur_micros=1_800_000)


@pytest.fixture
def ledger():
    engine = sa.create_engine("sqlite://")
    columns = tuple(RECEIPT)
    t = sa.Table("usage", sa.MetaData(),
                 *(sa.Column(name, Usage.__table__.c[name].type) for name in columns))
    t.create(engine)
    with engine.begin() as conn:
        yield conn, t
    engine.dispose()


@pytest.mark.parametrize("source", ["reported", "generation"])
def test_accepts_exact_authoritative_receipt(ledger, source):
    conn, table = ledger
    conn.execute(table.insert().values(dict(RECEIPT, cost_source=source)))
    assert first_photo_charge(conn, FIRST, QUOTE, PHOTO) == 600


@pytest.mark.parametrize("change", [
    {"child_id": "1"*32}, {"family_id": "2"*32}, {"config_revision": 4},
    {"function": "ask"}, {"provider": "simulation"}, {"cost_source": "estimate"},
    {"cost_source": "cancelled"}, {"cost_source": "unknown"}, {"settlement_version": 0},
    {"status": "reserved"}, {"status": "failed_billed"}, {"charged_eur_micros": None},
    {"charged_eur_micros": 1_800_001}, {"charged_eur_micros": -1},
    {"reserved_eur_micros": 1_800_001}, {"reserved_eur_micros": None},
])
def test_refuses_unconfirmed_or_misbound_receipt(ledger, change):
    conn, table = ledger
    conn.execute(table.insert().values(dict(RECEIPT, **change)))
    assert first_photo_charge(conn, FIRST, QUOTE, PHOTO) is None


def test_absent_or_duplicate_receipt_fails_closed(ledger):
    conn, table = ledger
    assert first_photo_charge(conn, FIRST, QUOTE, PHOTO) is None
    conn.execute(table.insert(), [RECEIPT, dict(RECEIPT, family_id="2"*32)])
    assert first_photo_charge(conn, FIRST, QUOTE, PHOTO) is None


@pytest.fixture
def transaction_ledger():
    from schulpilot.notebook_photo_pair_ledger import metadata
    from sqlalchemy.orm import Session
    engine = sa.create_engine("sqlite://")
    t = sa.Table("usage", sa.MetaData(),
                 *(sa.Column(name, Usage.__table__.c[name].type) for name in RECEIPT))
    t.create(engine)
    metadata.create_all(engine)
    with Session(engine) as db:
        yield db, t
    engine.dispose()


def test_checked_receipt_only_then_second_can_reserve(transaction_ledger):
    from schulpilot.notebook_photo_pair_ledger import hold_pair, holds
    from schulpilot.notebook_photo_pair_settlement import claim_second_with_receipt

    db, usage = transaction_ledger
    second, other = "1" * 32, "2" * 32
    assert hold_pair(db.connection(), FIRST, QUOTE, PHOTO)
    db.execute(usage.insert().values(dict(RECEIPT, cost_source="estimate")))
    assert not claim_second_with_receipt(db, FIRST, second, QUOTE, PHOTO)
    assert db.scalar(sa.select(holds.c.second_job_id)) is None
    db.execute(usage.update().values(cost_source="generation"))
    assert claim_second_with_receipt(db, FIRST, second, QUOTE, PHOTO)
    assert not claim_second_with_receipt(db, FIRST, other, QUOTE, PHOTO)
    assert db.scalar(sa.select(holds.c.second_job_id)) == second


def test_second_claim_rolls_back_with_reservation_transaction(transaction_ledger):
    from schulpilot.notebook_photo_pair_ledger import hold_pair, holds
    from schulpilot.notebook_photo_pair_settlement import claim_second_with_receipt

    db, usage = transaction_ledger
    assert hold_pair(db.connection(), FIRST, QUOTE, PHOTO)
    db.execute(usage.insert().values(RECEIPT))
    db.commit()
    assert claim_second_with_receipt(db, FIRST, "1" * 32, QUOTE, PHOTO)
    db.rollback()
    assert db.scalar(sa.select(holds.c.second_job_id)) is None
    assert claim_second_with_receipt(db, FIRST, "2" * 32, QUOTE, PHOTO)
    db.commit()
    assert db.scalar(sa.select(holds.c.second_job_id)) == "2" * 32


def test_settled_receipt_does_not_override_source_revision_or_hold(transaction_ledger):
    from dataclasses import replace

    from schulpilot.notebook_photo_pair_ledger import hold_pair
    from schulpilot.notebook_photo_pair_settlement import claim_second_with_receipt

    db, usage = transaction_ledger
    db.execute(usage.insert().values(RECEIPT))
    assert not claim_second_with_receipt(db, FIRST, "1" * 32, QUOTE, PHOTO)
    assert hold_pair(db.connection(), FIRST, QUOTE, PHOTO)
    assert not claim_second_with_receipt(db, FIRST, "1" * 32, QUOTE,
                                        replace(PHOTO, material_revision=2))
    assert claim_second_with_receipt(db, FIRST, "1" * 32, QUOTE, PHOTO)
