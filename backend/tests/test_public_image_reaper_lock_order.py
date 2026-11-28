"""The actual interruption reaper races a synthetic public image build."""
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from schulpilot import providers, public_image_jobs, worker
from schulpilot.db import DB, Child, Job, Usage, engine, now
from schulpilot.public_image_contract import ImageContractError, ImageReceipt
from schulpilot.public_image_models import PublicImage, PublicImageBuild
from sqlalchemy import event, select, update
from test_public_image_jobs import case as case
from test_public_image_jobs import image_case as image_case
from test_public_image_jobs import prepared as prepared
from test_public_image_jobs import start
from test_stage_evidence_writer_lock import wait_for_db_lock

pytestmark = pytest.mark.skipif(engine.dialect.name != "postgresql", reason="PostgreSQL real row locks")


@pytest.mark.parametrize("failed", [False, True])
def test_reaper_and_billed_image_build_do_not_deadlock(api, image_case, monkeypatch, failed):
    case_data, _, _ = image_case
    assert start(api, case_data).status_code == 202
    with DB() as db:
        job_id = worker.claim(db)
        assert db.get(Job, job_id).kind == "public_image"
    if failed:
        def bad_image(*_args, **_kwargs):
            raise ImageContractError("image_decode", {"input_tokens": 5, "output_tokens": 100,
                "cost_micros": 3000, "cost_source": "reported", "telemetry": {"generation_id": "gen-synthetic-image"}})
        monkeypatch.setattr(public_image_jobs, "request_resolved_image", bad_image)
    entered, release, reaper_waiting, pids, errors = threading.Event(), threading.Event(), threading.Event(), [], []
    original = providers.settle

    def pause(db, usage, result=None, failed=False):
        original(db, usage, result, failed=failed)
        if threading.current_thread().name.startswith("image-publish"):
            entered.set()
            assert release.wait(15)

    def before(_conn, cursor, statement, _params, _context, _executemany):
        if threading.current_thread().name.startswith("real-reaper") and statement.lstrip().lower().startswith("update jobs"):
            pids.append(cursor.connection.info.backend_pid)
            reaper_waiting.set()

    def capture(context):
        errors.append(getattr(context.original_exception, "sqlstate", None))

    monkeypatch.setattr(providers, "settle", pause)
    event.listen(engine, "before_cursor_execute", before)
    event.listen(engine, "handle_error", capture)
    try:
        with ThreadPoolExecutor(max_workers=1, thread_name_prefix="image-publish") as writers, \
             ThreadPoolExecutor(max_workers=1, thread_name_prefix="real-reaper") as reapers:
            publish = writers.submit(public_image_jobs.process, job_id)
            try:
                assert entered.wait(15)
                reap = reapers.submit(worker.reap_interrupted, int(now()) + 100)
                assert reaper_waiting.wait(15)
                wait_for_db_lock(pids[0])
            finally:
                release.set()
            publish.result(timeout=20)
            reap.result(timeout=20)
    finally:
        release.set()
        event.remove(engine, "before_cursor_execute", before)
        event.remove(engine, "handle_error", capture)
    assert "40P01" not in errors, "The actual reaper and public image worker deadlocked"
    with DB() as db:
        job = db.get(Job, job_id)
        usage = db.scalar(select(Usage).where(Usage.job_id == job_id))
        build = db.scalar(select(PublicImageBuild))
        assert job.status == ("failed" if failed else "completed")
        assert build.status == ("failed" if failed else "ready")
        assert usage.status == ("failed_billed" if failed else "completed") and usage.cost_micros == 3000


@pytest.mark.parametrize("failed", [False, True])
def test_reaper_wins_while_image_worker_waits_child_and_keeps_late_receipt(api, image_case, monkeypatch, failed):
    case_data, _, _ = image_case
    assert start(api, case_data).status_code == 202
    with DB() as db:
        job_id = worker.claim(db)
    original = public_image_jobs.request_resolved_image

    def late(*args, **kwargs):
        receipt = original(*args, **kwargs)
        billing = {**receipt.billing, "telemetry": {"generation_id": "gen-synthetic-image"}}
        if failed:
            raise ImageContractError("image_decode", billing)
        return ImageReceipt(receipt.png, receipt.width, receipt.height, billing)

    monkeypatch.setattr(public_image_jobs, "request_resolved_image", late)
    waiting, pids = threading.Event(), []

    def before(_conn, cursor, statement, _params, _context, _executemany):
        if (threading.current_thread().name.startswith("image-publish")
                and statement.lstrip().lower().startswith("update children")):
            pids.append(cursor.connection.info.backend_pid)
            waiting.set()

    with DB() as holder:
        holder.execute(update(Child).where(Child.id == case_data["child"]).values(grade=Child.grade))
        event.listen(engine, "before_cursor_execute", before)
        try:
            with ThreadPoolExecutor(max_workers=1, thread_name_prefix="image-publish") as pool:
                pending = pool.submit(public_image_jobs.process, job_id)
                try:
                    assert waiting.wait(15)
                    wait_for_db_lock(pids[0])
                    assert worker.reap_interrupted(int(now()) + 100) == 1
                finally:
                    holder.rollback()
                pending.result(timeout=15)
        finally:
            holder.rollback()
            event.remove(engine, "before_cursor_execute", before)
    with DB() as db:
        job = db.get(Job, job_id)
        usage = db.scalar(select(Usage).where(Usage.job_id == job_id))
        assert job.status == "failed" and job.error_code == "interrupted"
        assert db.scalar(select(PublicImage.cache_key)) is None
        assert usage.status == "failed_unknown" and usage.cost_micros is None and usage.reserved_micros > 0
        assert usage.telemetry["generation_id"] == "gen-synthetic-image" and usage.telemetry["late_discarded"] is True
        assert usage.telemetry["late_cost_hint_micros"] == 3000
