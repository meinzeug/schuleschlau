"""Synthetic image generation/review against operator policy changes."""
import json
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from conftest import HEADERS, register
from fastapi.testclient import TestClient
from schulpilot import providers, public_image_jobs, public_image_review, worker
from schulpilot.child_cost_models import UsageCostBalance
from schulpilot.db import DB, Audit, Installation, Job, ProviderConfig, Usage, UsageBucket, engine
from schulpilot.main import app
from schulpilot.providers import Result
from schulpilot.public_image_contract import ImageReceipt
from schulpilot.public_image_models import PublicImage, PublicImageReview
from schulpilot.security import encrypt
from sqlalchemy import event, select, update
from test_material_auto_review import operator as operator
from test_public_image_jobs import start
from test_public_image_review import case as case
from test_public_image_review import generated
from test_public_image_review import image_case as image_case
from test_public_image_review import prepared as prepared
from test_stage_evidence_writer_lock import wait_for_db_lock

pytestmark = pytest.mark.skipif(engine.dialect.name != "postgresql", reason="PostgreSQL real row locks")


def queued(api, image_case, monkeypatch, kind):
    if kind == "image":
        case_data, _, _ = image_case
        assert start(api, case_data).status_code == 202
        run = public_image_jobs.process
    else:
        _, creator = generated(api, image_case)
        public_image_review.enqueue_after_image(creator)
        monkeypatch.setattr(public_image_review, "request_review", lambda *a, **kw: Result(
            {"verdict": "consistent", "observations": ["Synthetic"], "limitations": []},
            1, 2, 1000, cost_source="reported"))
        run = public_image_review.process
    with DB() as db:
        job_id = worker.claim(db)
        assert db.get(Job, job_id).kind == ("public_image" if kind == "image" else "public_image_review")
    return job_id, run


def withdraw(row):
    with DB.begin() as db:
        if row == "provider":
            db.execute(update(ProviderConfig).where(ProviderConfig.id == 1)
                       .values(emergency_stop=True, revision=ProviderConfig.revision + 1))
        else:
            item = db.get(Installation, 1)
            item.encrypted_settings = encrypt(json.dumps({"real_data_approved": False}))
            item.revision += 1


@pytest.mark.parametrize("kind", ["image", "review"])
@pytest.mark.parametrize("row", ["provider", "installation"])
def test_operator_revocation_after_first_final_check_discards_result(api, image_case, monkeypatch, kind, row):
    job_id, run = queued(api, image_case, monkeypatch, kind)
    checked, release = threading.Event(), threading.Event()
    original, calls = providers.external_allowed, []

    def guard(*args, **kwargs):
        value = original(*args, **kwargs)
        calls.append(True)
        if len(calls) == 2:
            checked.set()
            assert release.wait(15)
        return value

    monkeypatch.setattr(providers, "external_allowed", guard)
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(run, job_id)
        try:
            assert checked.wait(15)
            withdraw(row)
        finally:
            release.set()
        pending.result(timeout=15)
    with DB() as db:
        assert db.get(Job, job_id).status == "failed"
        usage = db.scalar(select(Usage).where(Usage.job_id == job_id))
        assert usage.status == "failed_billed" and usage.cost_micros == (3000 if kind == "image" else 1000)
        if kind == "image":
            assert db.scalar(select(PublicImage.cache_key)) is None
        else:
            review = db.scalar(select(PublicImageReview))
            assert review.status == "unavailable" and review.assessment is None


@pytest.mark.parametrize("kind", ["image", "review"])
@pytest.mark.parametrize("row", ["provider", "installation"])
def test_operator_change_waits_for_final_locked_policy_check(api, image_case, monkeypatch, kind, row):
    job_id, run = queued(api, image_case, monkeypatch, kind)
    checked, release, waiting, pids = threading.Event(), threading.Event(), threading.Event(), []
    original, calls = providers.external_allowed, []

    def guard(*args, **kwargs):
        value = original(*args, **kwargs)
        calls.append(True)
        if len(calls) == 3:
            checked.set()
            assert release.wait(15)
        return value

    def gate(_conn, cursor, statement, _params, _context, _executemany):
        table = "provider_config" if row == "provider" else "installation"
        if statement.lstrip().lower().startswith("update " + table):
            pids.append(cursor.connection.info.backend_pid)
            waiting.set()

    monkeypatch.setattr(providers, "external_allowed", guard)
    event.listen(engine, "before_cursor_execute", gate)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            pending = pool.submit(run, job_id)
            try:
                assert checked.wait(15)
                changed = pool.submit(withdraw, row)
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
        usage = db.scalar(select(Usage).where(Usage.job_id == job_id))
        assert usage.status == "completed" and usage.cost_micros == (3000 if kind == "image" else 1000)
        if kind == "image":
            assert db.scalar(select(PublicImage.cache_key)) is not None
        else:
            assert db.scalar(select(PublicImageReview)).status == "approved"


@pytest.mark.parametrize("kind", ["image", "review"])
@pytest.mark.parametrize("row", ["provider", "installation"])
def test_busy_operator_fails_closed_and_preserves_billed_receipt(api, image_case, monkeypatch, kind, row):
    job_id, run = queued(api, image_case, monkeypatch, kind)
    checked, release, denied = threading.Event(), threading.Event(), threading.Event()
    original, calls = providers.external_allowed, []

    def guard(*args, **kwargs):
        value = original(*args, **kwargs)
        calls.append(True)
        if len(calls) == 2:
            checked.set()
            assert release.wait(15)
        return value

    def capture(context):
        if getattr(context.original_exception, "sqlstate", None) == "55P03":
            denied.set()

    monkeypatch.setattr(providers, "external_allowed", guard)
    event.listen(engine, "handle_error", capture)
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            pending = pool.submit(run, job_id)
            assert checked.wait(15)
            with DB() as holder:
                if row == "provider":
                    holder.execute(update(ProviderConfig).where(ProviderConfig.id == 1)
                                   .values(revision=ProviderConfig.revision))
                else:
                    holder.execute(update(Installation).where(Installation.id == 1).values(revision=Installation.revision))
                try:
                    release.set()
                    assert denied.wait(15)
                finally:
                    holder.rollback()
            pending.result(timeout=15)
    finally:
        release.set()
        event.remove(engine, "handle_error", capture)
    with DB() as db:
        assert db.get(Job, job_id).status == "failed"
        usage = db.scalar(select(Usage).where(Usage.job_id == job_id))
        assert usage.status == "failed_billed" and usage.cost_micros == (3000 if kind == "image" else 1000)
        if kind == "image":
            assert db.scalar(select(PublicImage.cache_key)) is None
        else:
            review = db.scalar(select(PublicImageReview))
            assert review.status == "unavailable" and review.assessment is None


@pytest.mark.parametrize("kind", ["image", "review"])
@pytest.mark.parametrize("corruption", ["family", "reservation"])
def test_corrupt_usage_binding_does_not_publish_or_lose_price(api, image_case, mailbox, monkeypatch, operator, kind, corruption):
    foreign_family = None
    if corruption == "family":
        with TestClient(app, headers=HEADERS) as other:
            parent = register(other, mailbox, email="artificial-other-billing@example.org")
            foreign_family = parent["families"][0]["id"]
    job_id, run = queued(api, image_case, monkeypatch, kind)
    module = public_image_jobs if kind == "image" else public_image_review
    name = "request_resolved_image" if kind == "image" else "request_review"
    original = getattr(module, name)
    bucket_before = []
    balance_before = []

    def corrupt_after_response(*args, **kwargs):
        result = original(*args, **kwargs)
        if kind == "image":
            result = ImageReceipt(result.png, result.width, result.height,
                                  {**result.billing, "telemetry": {"generation_id": "gen-quarantine-test"}})
        else:
            result.telemetry = {"generation_id": "gen-quarantine-test"}
        with DB.begin() as db:
            usage = db.scalar(select(Usage).where(Usage.job_id == job_id))
            balance = db.get(UsageCostBalance, usage.id)
            if balance is None:
                balance = UsageCostBalance(usage_id=usage.id, child_id=usage.child_id, created=usage.created,
                    fee_reserved_eur_micros=55, held_eur_micros=2000, accounted_eur_micros=2055,
                    fee_state="estimated", fx_snapshot={"source": "synthetic"})
                db.add(balance)
            balance_before.append((balance.held_eur_micros, balance.accounted_eur_micros, balance.fee_state, balance.fx_snapshot))
            bucket_before.extend((row.id, row.encumbered_micros, row.known_cost_micros, row.unknown_calls)
                for row in db.scalars(select(UsageBucket).where(UsageBucket.id.in_(usage.bucket_ids)).order_by(UsageBucket.id)))
            if corruption == "family":
                usage.family_id = foreign_family
            else:
                usage.reserved_micros += 1
        return result

    monkeypatch.setattr(module, name, corrupt_after_response)
    run(job_id)
    with DB() as db:
        assert db.get(Job, job_id).status == "failed"
        usage = db.scalar(select(Usage).where(Usage.job_id == job_id))
        assert usage.status == "failed_unknown" and usage.cost_micros is None and usage.settlement_version == 1
        detail = usage.telemetry["billing_integrity"]
        assert detail == {"state": "quarantined", "reason": corruption,
            "reported_cost_micros": 3000 if kind == "image" else 1000, "reported_cost_source": "reported"}
        assert [(row.id, row.encumbered_micros, row.known_cost_micros, row.unknown_calls)
                for row in db.scalars(select(UsageBucket).where(UsageBucket.id.in_(usage.bucket_ids)).order_by(UsageBucket.id))] == bucket_before
        balance = db.get(UsageCostBalance, usage.id)
        assert (balance.held_eur_micros, balance.accounted_eur_micros, balance.fee_state, balance.fx_snapshot) == balance_before[0]
        assert db.scalar(select(Audit.id).where(Audit.action == "billing.reservation_quarantined", Audit.target == usage.id))
        from schulpilot.ai_accounting import report
        from schulpilot.child_cost_controls import cost_calls

        summary = report(db, 0)["billing_integrity"]
        assert summary["quarantined_calls"] == 1
        assert summary["reported_cost_hint_micros_usd"] == detail["reported_cost_micros"]
        assert report(db, usage.created + 1)["billing_integrity"]["quarantined_calls"] == 1
        entry = next(item for item in cost_calls(usage.child_id, limit=50, cursor=None, p=None, db=db)["items"]
                     if item["id"] == usage.id)
        assert entry["receipt_state"] == "billing_review" and entry["reserved_usd_micros"] is None
        assert entry["accounted_eur_micros"] is None and entry["billing_integrity"] == detail
        usage_id = usage.id
        if kind == "image":
            assert db.scalar(select(PublicImage.cache_key)) is None
        else:
            review = db.scalar(select(PublicImageReview))
            assert review.status == "unavailable" and review.assessment is None
    cost_view = operator.get("/api/admin/ai-costs")
    assert cost_view.status_code == 200
    assert cost_view.json()["billing_integrity"]["quarantined_calls"] == 1
    refresh = operator.post(f"/api/admin/usage/{usage_id}/refresh-cost",
                            headers={"Idempotency-Key": "quarantine-manual-refresh"})
    assert refresh.status_code == 409
    import httpx
    from schulpilot.ai_accounting import reconcile_one

    monkeypatch.setattr(httpx, "get", lambda *a, **kw: pytest.fail("Quarantined receipt must not be refreshed"))
    reconcile_one()
    with DB() as db:
        usage = db.get(Usage, usage_id)
        assert usage.telemetry["generation_id"] == "gen-quarantine-test"
        assert usage.telemetry["billing_integrity"]["state"] == "quarantined" and usage.cost_micros is None
