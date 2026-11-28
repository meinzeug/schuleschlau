"""Short operator-policy commits against synthetic OCR on real PostgreSQL."""
import json
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from schulpilot import material_review, providers, worker
from schulpilot.db import DB, Installation, Job, Material, ProviderConfig, Usage, engine
from schulpilot.security import encrypt
from sqlalchemy import event, func, select, update
from test_extraction_unit_order import start
from test_material_auto_review import first, mode, upload
from test_material_auto_review_unit_order import queued
from test_stage_evidence_writer_lock import wait_for_db_lock

pytest_plugins = ["test_material_auto_review"]
pytestmark = pytest.mark.skipif(engine.dialect.name != "postgresql", reason="PostgreSQL real row locks")


@pytest.mark.parametrize("kind", ["first", "countercheck"])
@pytest.mark.parametrize("row", ["provider", "installation"])
def test_busy_operator_wins_before_ocr_commit_and_cost_is_recorded(pipeline, monkeypatch, kind, row):
    if kind == "first":
        page_id, job_id = start(pipeline)
        module = worker
    else:
        page_id, job_id = queued(pipeline)
        module = material_review
    initial_calls = len(pipeline["calls"])
    entered, release = threading.Event(), threading.Event()
    original = module.request_provider

    def delayed(*args, **kwargs):
        result = original(*args, **kwargs)
        entered.set()
        assert release.wait(15)
        return result

    monkeypatch.setattr(module, "request_provider", delayed)
    with DB() as db:
        before = db.get(Material, page_id).content
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(worker._process if kind == "first" else material_review.process, job_id)
        assert entered.wait(15)
        with DB() as holder:
            if row == "provider":
                holder.execute(update(ProviderConfig).where(ProviderConfig.id == 1)
                               .values(emergency_stop=ProviderConfig.emergency_stop))
            else:
                holder.execute(update(Installation).where(Installation.id == 1).values(revision=Installation.revision))
            try:
                release.set()
                pending.result(timeout=15)
            finally:
                holder.rollback()
    with DB() as db:
        assert db.get(Job, job_id).status == "failed"
        material = db.get(Material, page_id)
        assert not material.confirmed and material.content == before
        usage = db.scalar(select(Usage).where(Usage.job_id == job_id))
        assert usage.status == "failed_billed" and usage.cost_micros == 17
    assert len(pipeline["calls"]) == initial_calls + 1


def test_operator_changes_review_policy_during_reservation_rolls_back(pipeline, monkeypatch):
    page = upload(pipeline)
    first_id = first(pipeline, page)
    original = providers.external_allowed
    changed = []

    def concurrent_policy_change(*args, **kwargs):
        result = original(*args, **kwargs)
        if not changed:
            changed.append(True)
            mode("manual")
        return result

    monkeypatch.setattr(providers, "external_allowed", concurrent_policy_change)
    material_review.advance_one()
    with DB() as db:
        first_job = db.get(Job, first_id)
        assert first_job.result["material_check_done"] == "blocked"
        assert db.scalar(select(func.count()).select_from(Job).where(Job.child_id == pipeline["child"]["id"])) == 1
        assert db.scalar(select(func.count()).select_from(Usage).where(Usage.child_id == pipeline["child"]["id"])) == 1
        assert not db.get(Material, page["id"]).confirmed
    assert len(pipeline["calls"]) == 1


def test_privacy_withdrawn_during_first_reservation_rolls_back(pipeline, monkeypatch):
    page = upload(pipeline)
    original = providers.external_allowed
    changed = []

    def concurrent_privacy_change(*args, **kwargs):
        result = original(*args, **kwargs)
        if not changed:
            changed.append(True)
            with DB.begin() as db:
                installation = db.get(Installation, 1)
                installation.encrypted_settings = encrypt(json.dumps({"material_review_mode": "automatic",
                                                                         "real_data_approved": False}))
                installation.revision += 1
        return result

    monkeypatch.setattr(providers, "external_allowed", concurrent_privacy_change)
    response = pipeline["api"].post(f"/api/materials/{page['id']}/extract",
        headers={"Idempotency-Key": "privacy-reservation-" + page["id"]})
    assert response.status_code == 503
    with DB() as db:
        assert db.scalar(select(func.count()).select_from(Job).where(Job.child_id == pipeline["child"]["id"])) == 0
        assert db.scalar(select(func.count()).select_from(Usage).where(Usage.child_id == pipeline["child"]["id"])) == 0
    assert pipeline["calls"] == []


@pytest.mark.parametrize("kind", ["first", "countercheck"])
@pytest.mark.parametrize("row", ["provider", "installation"])
def test_operator_update_waits_for_checked_ocr_commit(pipeline, monkeypatch, kind, row):
    if kind == "first":
        page_id, job_id = start(pipeline)
    else:
        page_id, job_id = queued(pipeline)
    entered, release, waiting, pids = threading.Event(), threading.Event(), threading.Event(), []
    original = worker.check_extract_publication

    def checked(*args, **kwargs):
        original(*args, **kwargs)
        entered.set()
        assert release.wait(15)

    def gate(_conn, cursor, statement, _params, _context, _executemany):
        if statement.lstrip().lower().startswith("update " + ("provider_config" if row == "provider" else "installation")):
            pids.append(cursor.connection.info.backend_pid)
            waiting.set()

    def change():
        with DB.begin() as db:
            if row == "provider":
                db.execute(update(ProviderConfig).where(ProviderConfig.id == 1).values(revision=ProviderConfig.revision + 1))
            else:
                db.execute(update(Installation).where(Installation.id == 1).values(revision=Installation.revision + 1))

    monkeypatch.setattr(worker, "check_extract_publication", checked)
    event.listen(engine, "before_cursor_execute", gate)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            pending = pool.submit(worker._process if kind == "first" else material_review.process, job_id)
            try:
                assert entered.wait(15)
                changed = pool.submit(change)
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
        assert db.get(Material, page_id).confirmed is (kind == "countercheck")
        usage = db.scalar(select(Usage).where(Usage.job_id == job_id))
        assert usage.status == "completed" and usage.cost_micros == 17
