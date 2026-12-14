"""Real reservation adapter and synthetic billing fixtures, no provider transport."""
from copy import deepcopy

import pytest
from fastapi import HTTPException
from schulpilot import notebook_photo_pair_reservation as gate
from schulpilot.db import Base, Job, Material, Usage
from schulpilot.model_routing import select_route, selection
from schulpilot.notebook_photo_pair_ledger import holds, metadata
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from test_notebook_photo_pair_quote import configuration

FAMILY, CHILD, PHOTO, FIRST, SECOND, OTHER = (c * 32 for c in "abcdef")
DIGEST = "1" * 64
ORIGIN = {"family_id": FAMILY, "session_id": "2" * 32, "policy_revision": 5, "version": 1}


def job(job_id, payload, status="queued"):
    return Job(id=job_id, child_id=CHILD, kind="extract", payload=deepcopy(payload), status=status,
               idempotency="test:" + job_id)


@pytest.fixture
def case(monkeypatch):
    eng = create_engine("sqlite://")
    with eng.begin() as conn:
        Base.metadata.create_all(conn)
        metadata.create_all(conn)
    monkeypatch.setattr(gate, "features_for", lambda *_: {})
    with Session(eng) as db:
        material = Material(id=PHOTO, child_id=CHILD, purpose="notebook", revision=1,
                            image_digest=DIGEST, title="Künstliche Seite", confirmed=False)
        first = job(FIRST, {"material_id": PHOTO, "material_revision": 1, "auto_review_origin": ORIGIN})
        db.add_all([material, first])
        db.flush()
        yield db, material, first
    eng.dispose()


def check_job(job_id=SECOND, **change):
    review = dict(origin=ORIGIN, first_job_id=FIRST, image_digest=DIGEST)
    review.update(change)
    return job(job_id, {"material_id": PHOTO, "material_revision": 1, "material_check": review})


def ready(db, first, cfg, billing_changes=None):
    assert gate.enforce_pair_reservation(db, FAMILY, CHILD, FIRST, cfg) == 1_620_000
    first.status = "completed"
    route = select_route(cfg, "extract", {})
    data = dict(family_id=FAMILY, child_id=CHILD, job_id=FIRST, provider="openrouter",
                model=route.model, config_revision=cfg.revision, function="extract",
                status="completed", reserved_micros=1_500_000, bucket_ids=[],
                settlement_version=1, route_snapshot=selection(route), cost_source="generation",
                charged_eur_micros=1000, reserved_eur_micros=1_620_000)
    db.add(Usage(**{**data, **(billing_changes or {})}))
    db.flush()


def test_both_paired_reservations_then_no_third(case):
    db, _, first = case
    cfg = configuration(1_500_000, 1_800_000)
    ready(db, first, cfg)
    db.add_all([check_job(), check_job(OTHER)])
    db.flush()
    assert gate.enforce_pair_reservation(db, FAMILY, CHILD, SECOND, cfg) == 1_944_000
    with pytest.raises(HTTPException, match="3,60"):
        gate.enforce_pair_reservation(db, FAMILY, CHILD, OTHER, cfg)
    assert db.scalar(select(holds.c.second_job_id)) == SECOND


def test_over_budget_does_not_create_first_hold(case):
    db, _, _ = case
    with pytest.raises(HTTPException, match="3,60"):
        gate.enforce_pair_reservation(db, FAMILY, CHILD, FIRST, configuration(1_600_000, 1_800_000))
    assert db.scalar(select(holds.c.first_job_id)) is None


@pytest.mark.parametrize("problem", ["fee-not-known", "photo-changed", "changed-policy", "other-family",
                                    "first-not-finished", "first-origin-changed"])
def test_failed_second_checks_do_not_claim(case, problem):
    db, material, first = case
    cfg = configuration(1_500_000, 1_800_000)
    ready(db, first, cfg, {"charged_eur_micros": None} if problem == "fee-not-known" else None)
    if problem == "photo-changed":
        material.image_digest = "0"*64
    elif problem == "changed-policy":
        cfg.revision += 1
    elif problem == "first-not-finished":
        first.status = "running"
    elif problem == "first-origin-changed":
        first.payload = {**first.payload, "auto_review_origin": {**ORIGIN, "session_id": "3"*32}}
    db.add(check_job())
    db.flush()
    with pytest.raises(HTTPException, match="3,60"):
        gate.enforce_pair_reservation(db, "4"*32 if problem=="other-family" else FAMILY, CHILD, SECOND, cfg)
    assert db.scalar(select(holds.c.second_job_id)) is None


def test_manual_job_preserves_existing_reservation_path(case):
    db, _, _ = case
    db.add(job(OTHER, {"material_id": PHOTO, "material_revision": 1}))
    db.flush()
    assert gate.enforce_pair_reservation(db, FAMILY, CHILD, OTHER, None) is None
    assert db.scalar(select(holds.c.first_job_id)) is None


@pytest.mark.parametrize("bounded", [False, True])
def test_real_reserve_and_settle_preserve_combined_cap(case, monkeypatch, bounded):
    import dataclasses

    from schulpilot import model_routing, providers
    from schulpilot.config import settings
    from schulpilot.db import Child, CreditPurchase, Family, Installation, UsageBucket, User

    db, _, first = case
    user_id = "3"*32
    family = Family(id=FAMILY, name="Synthetic", call_limit=8, budget_micros=6_000_000)
    db.add_all([family, User(id=user_id, username="synthetic", display_name="Synthetic",
                            role="child", password_hash="disabled"), Installation(id=1, completed=True)])
    db.flush()
    db.add(Child(id=CHILD, user_id=user_id, family_id=FAMILY, grade=6))
    cfg = configuration(1_500_000, 1_800_000)
    cfg.global_limit_micros = 10_000_000
    b = dict(cfg.routing_policy["budget"], target_eur_micros=5_000_000,
             warning_eur_micros=6_000_000, hard_eur_micros=8_000_000)
    cfg.routing_policy = {**cfg.routing_policy, "budget": b}
    if bounded:
        from datetime import datetime, timezone

        from schulpilot import photo_tariff_snapshot
        from test_photo_tariff_snapshot import snapshot

        at = datetime.now(timezone.utc)
        config_patch = dataclasses.replace(settings, notebook_photo_pair_budget_enabled=True,
                                           notebook_photo_tariff_path="/etc/schulpilot/photo-tariff.json")
        monkeypatch.setattr(gate, "settings", config_patch)
        monkeypatch.setattr(photo_tariff_snapshot, "read_snapshot", lambda _path: snapshot(t=at))
        cfg.max_output_tokens = 8000
        for route in cfg.routing_policy["routes"].values():
            route["max_output_tokens"] = 8000
            route["vision_budget"] = {"model": route["model"], "upstreams": ["azure"],
                "basis": "operator_estimate", "max_side": 3200, "max_pixels": 16_000_000,
                "image_tokens": 30_000, "evidence": "Bounded artificial route profile", "approved_at": int(at.timestamp())}
    db.add(cfg)
    db.add(CreditPurchase(id="synthetic-receipt", credits_micros=1000000, fee_micros=50000))
    db.commit()

    from dataclasses import replace
    monkeypatch.setattr(providers, "settings", replace(settings, notebook_photo_pair_budget_enabled=True))
    # This test controls route-input and privacy fixtures, and never invokes
    # a transport. The actual Usage buckets, FX/fees and settlement are used.
    monkeypatch.setattr(model_routing, "features_for",
                        lambda _, child, jobid: {"transcription_review": jobid != FIRST})
    monkeypatch.setattr(providers, "external_allowed", lambda *args, **kwargs: None)

    if bounded:
        lot = db.get(CreditPurchase, "synthetic-receipt")
        lot.consumed_micros = lot.credits_micros
        db.flush()
        with pytest.raises(HTTPException, match="Guthabennachweis"):
            providers.reserve(db, family, CHILD, FIRST, "extract")
        assert db.scalar(select(holds.c.first_job_id)) is None
        assert db.scalar(select(Usage.id).where(Usage.job_id == FIRST)) is None
        lot.consumed_micros = 0
        lot.credits_micros, lot.fee_micros = 5_000_000, 800_000
        db.flush()
        with pytest.raises(HTTPException, match="Guthabennachweis"):
            providers.reserve(db, family, CHILD, FIRST, "extract")
        assert db.scalar(select(holds.c.first_job_id)) is None
        assert db.scalar(select(Usage.id).where(Usage.job_id == FIRST)) is None
        lot.credits_micros, lot.fee_micros = 1_000_000, 50_000
        db.flush()
    usage_one = providers.reserve(db, family, CHILD, FIRST, "extract")
    first_eur = usage_one.reserved_eur_micros
    assert 0 < first_eur < 30_000 if bounded else first_eur == 1_620_000
    assert usage_one.route_snapshot["tier"] == "luna"
    first.status = "running"
    db.flush()
    if bounded:
        lot.consumed_micros = lot.credits_micros
        db.flush()
        with pytest.raises(HTTPException, match="Guthabennachweis"):
            gate.enforce_pair_reservation(db, FAMILY, CHILD, FIRST, cfg, dispatch=True)
        assert usage_one.cost_micros is None
        lot.consumed_micros = 0
        db.flush()
    admission_one = gate.enforce_pair_reservation(db, FAMILY, CHILD, FIRST, cfg, dispatch=True)
    if bounded:
        assert admission_one.dispatch.usd_micros == usage_one.reserved_micros
    else:
        assert admission_one == 1_620_000
    first.status = "completed"
    providers.settle(db, usage_one, providers.Result({}, 30, 25, 1000, cost_source="reported"))
    db.commit()
    assert usage_one.charged_eur_micros == 1050
    db.add(check_job())
    db.flush()
    usage_two = providers.reserve(db, family, CHILD, SECOND, "extract")
    assert usage_two.route_snapshot["tier"] == "sol"
    second_eur = usage_two.reserved_eur_micros
    assert 430_000 < second_eur < 520_000 if bounded else second_eur == 1_944_000
    assert usage_one.reserved_eur_micros + usage_two.reserved_eur_micros <= 3_600_000
    assert providers.reserve(db, family, CHILD, SECOND, "extract").id == usage_two.id
    assert db.scalar(select(holds.c.second_job_id)) == SECOND
    assert db.scalar(select(UsageBucket.calls).where(UsageBucket.id.like("global:%"))) == 2
    second_job = db.get(Job, SECOND)
    if bounded:
        legacy_usd = 1_800_000
        # A newly recorded expensive lot can invalidate an already queued leg.
        expensive = CreditPurchase(id="synthetic-card-minimum", credits_micros=5_000_000, fee_micros=800_000)
        db.add(expensive)
        db.flush()
        with pytest.raises(HTTPException, match="Guthabennachweis"):
            gate.checked_reserved_usd(db, second_job, usage_two, cfg, legacy_usd, queued=True)
        assert usage_two.cost_micros is None
        db.delete(expensive)
        db.flush()
        assert gate.checked_reserved_usd(db, second_job, usage_two, cfg, legacy_usd,
                                         queued=True) == usage_two.reserved_micros
        with pytest.raises(HTTPException, match="3,60"):
            gate.checked_reserved_usd(db, second_job, usage_two, cfg, legacy_usd)
        captured = usage_two.reserved_micros
        usage_two.reserved_micros = captured + 1
        db.flush()
        with pytest.raises(HTTPException, match="3,60"):
            gate.checked_reserved_usd(db, second_job, usage_two, cfg, legacy_usd, queued=True)
        usage_two.reserved_micros = captured
        db.flush()
    second_job.status = "running"
    db.flush()
    admission_two = gate.enforce_pair_reservation(db, FAMILY, CHILD, SECOND, cfg, dispatch=True)
    if bounded:
        assert admission_two.dispatch.usd_micros == usage_two.reserved_micros
        assert admission_two.pins == admission_one.pins
        assert admission_two.dispatch.second
        assert usage_one.reserved_eur_micros + usage_two.reserved_eur_micros < 520_000
    else:
        assert admission_two == 1_944_000
    usage_one.charged_eur_micros = first_eur + 1
    db.flush()
    with pytest.raises(HTTPException, match="3,60"):
        gate.enforce_pair_reservation(db, FAMILY, CHILD, SECOND, cfg, dispatch=True)
    usage_one.charged_eur_micros = 1050
    usage_two.route_snapshot = {**usage_two.route_snapshot, "tier": "luna"}
    db.flush()
    with pytest.raises(HTTPException, match="3,60"):
        gate.enforce_pair_reservation(db, FAMILY, CHILD, SECOND, cfg, dispatch=True)
    assert db.scalar(select(UsageBucket.calls).where(UsageBucket.id.like("global:%"))) == 2
