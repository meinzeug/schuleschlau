"""Actual stale-job reaper races a synthetic public image review."""
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from schulpilot import providers, public_image_review, worker
from schulpilot.db import DB, Child, Job, Usage, engine, now
from schulpilot.providers import ProviderError, Result
from schulpilot.public_image_models import PublicImageReview
from sqlalchemy import event, select, update
from test_public_image_review import case as case
from test_public_image_review import generated
from test_public_image_review import image_case as image_case
from test_public_image_review import prepared as prepared
from test_stage_evidence_writer_lock import wait_for_db_lock

pytestmark = pytest.mark.skipif(engine.dialect.name != "postgresql", reason="PostgreSQL real row locks")


@pytest.mark.parametrize("failed", [False, True])
def test_reaper_and_billed_review_commit_do_not_deadlock(api, image_case, monkeypatch, failed):
    _, creator = generated(api, image_case)
    public_image_review.enqueue_after_image(creator)
    with DB() as db:
        job_id = worker.claim(db)
        assert db.get(Job, job_id).kind == "public_image_review"
    def request(*_args, **_kwargs):
        result = Result({"verdict": "consistent", "observations": ["Synthetic"], "limitations": []},
                        1, 2, 1000, cost_source="reported", telemetry={"generation_id": "gen-synthetic-review"})
        if failed:
            raise ProviderError("Synthetic billed failure", billing_result=result)
        return result
    monkeypatch.setattr(public_image_review, "request_review", request)
    entered, release, reaper_waiting, pids, errors = threading.Event(), threading.Event(), threading.Event(), [], []
    original = providers.settle

    def pause(db, usage, result=None, failed=False):
        original(db, usage, result, failed=failed)
        if threading.current_thread().name.startswith("review-publish"):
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
        with ThreadPoolExecutor(max_workers=1, thread_name_prefix="review-publish") as writers, \
             ThreadPoolExecutor(max_workers=1, thread_name_prefix="real-reaper") as reapers:
            publish = writers.submit(public_image_review.process, job_id)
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
    assert "40P01" not in errors, "The real reaper and review worker deadlocked"
    with DB() as db:
        job = db.get(Job, job_id)
        usage = db.scalar(select(Usage).where(Usage.job_id == job_id))
        review = db.scalar(select(PublicImageReview))
        assert job.status == ("failed" if failed else "completed")
        assert review.status == ("unavailable" if failed else "approved")
        assert usage.status == ("failed_billed" if failed else "completed") and usage.cost_micros == 1000


def test_reaper_first_preserves_late_generation_without_approval(api, image_case, monkeypatch):
    _, creator = generated(api, image_case)
    public_image_review.enqueue_after_image(creator)
    with DB() as db:
        job_id = worker.claim(db)
    entered, release = threading.Event(), threading.Event()

    def late(*_args, **_kwargs):
        entered.set()
        assert release.wait(15)
        return Result({"verdict": "consistent", "observations": ["Synthetic"], "limitations": []},
                      1, 2, 1000, cost_source="reported", telemetry={"generation_id": "gen-synthetic-review"})

    monkeypatch.setattr(public_image_review, "request_review", late)
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(public_image_review.process, job_id)
        try:
            assert entered.wait(15)
            assert worker.reap_interrupted(int(now()) + 100) == 1
        finally:
            release.set()
        pending.result(timeout=15)
    with DB() as db:
        job = db.get(Job, job_id)
        usage = db.scalar(select(Usage).where(Usage.job_id == job_id))
        review = db.scalar(select(PublicImageReview))
        assert job.status == "failed" and job.error_code == "interrupted"
        assert review.status == "pending" and review.assessment is None
        assert usage.status == "failed_unknown" and usage.cost_micros is None and usage.reserved_micros > 0
        assert usage.telemetry["generation_id"] == "gen-synthetic-review"
        assert usage.telemetry["late_discarded"] is True and usage.telemetry["late_cost_hint_micros"] == 1000


@pytest.mark.parametrize("failed", [False, True])
def test_reaper_wins_while_review_waits_for_child_without_job_revival(api, image_case, monkeypatch, failed):
    case_data, creator = generated(api, image_case)
    public_image_review.enqueue_after_image(creator)
    with DB() as db:
        job_id = worker.claim(db)
    def request(*_args, **_kwargs):
        result = Result({"verdict": "consistent", "observations": ["Synthetic"], "limitations": []},
                        1, 2, 1000, cost_source="reported", telemetry={"generation_id": "gen-synthetic-review"})
        if failed:
            raise ProviderError("Synthetic billed failure", billing_result=result)
        return result
    monkeypatch.setattr(public_image_review, "request_review", request)
    waiting, pids = threading.Event(), []

    def before(_conn, cursor, statement, _params, _context, _executemany):
        if (threading.current_thread().name.startswith("review-publish")
                and statement.lstrip().lower().startswith("update children")):
            pids.append(cursor.connection.info.backend_pid)
            waiting.set()

    with DB() as holder:
        holder.execute(update(Child).where(Child.id == case_data["child"]).values(grade=Child.grade))
        event.listen(engine, "before_cursor_execute", before)
        try:
            with ThreadPoolExecutor(max_workers=1, thread_name_prefix="review-publish") as pool:
                pending = pool.submit(public_image_review.process, job_id)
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
        review = db.scalar(select(PublicImageReview))
        assert job.status == "failed" and job.error_code == "interrupted"
        assert review.status == "pending" and review.assessment is None
        assert usage.status == "failed_unknown" and usage.cost_micros is None
        assert usage.telemetry["generation_id"] == "gen-synthetic-review" and usage.telemetry["late_discarded"] is True
