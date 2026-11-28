"""Two families, one public image review and real PostgreSQL locking."""
import threading
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from conftest import HEADERS, create_child, register
from fastapi.testclient import TestClient
from schulpilot import public_image_review
from schulpilot.db import DB, Job, LearningUnit, ProviderConfig, Session, Usage, engine
from schulpilot.main import app
from schulpilot.providers import Result
from schulpilot.public_image_models import PublicImageReview
from schulpilot.synthetic import sample_unit
from sqlalchemy import event, select, update
from test_public_image_review import case as case
from test_public_image_review import generated
from test_public_image_review import image_case as image_case
from test_public_image_review import prepared as prepared
from test_stage_evidence_writer_lock import wait_for_db_lock

pytestmark = pytest.mark.skipif(engine.dialect.name != "postgresql", reason="PostgreSQL real row locks")


@pytest.mark.parametrize("caller", ["explicit", "automatic"])
def test_competing_family_and_review_settlement_do_not_deadlock(api, image_case, mailbox, monkeypatch, caller):
    _, creator = generated(api, image_case)
    public_image_review.enqueue_after_image(creator)
    with DB.begin() as db:
        job = db.scalar(select(Job).where(Job.kind == "public_image_review"))
        job.status = "running"
        job_id = job.id

    monkeypatch.setattr(public_image_review, "request_review", lambda *a, **kw: Result(
        {"verdict": "consistent", "observations": ["Synthetic"], "limitations": []},
        1, 2, 1000, cost_source="reported"))
    with TestClient(app, headers=HEADERS) as other:
        parent = register(other, mailbox, email="review-lock-order@example.org")
        child = create_child(other, parent, username="review-lock-order")
        other.headers["X-Schulpilot-Account"] = parent["id"]
        with DB.begin() as db:
            unit = LearningUnit(child_id=child["id"], synthetic=False, provider="synthetic-test", **sample_unit())
            unit.topic = "Öffentliche Tierkunde"
            db.add(unit)
            db.flush()
            unit_id = unit.id
            original = db.get(Job, creator)
            session = db.scalar(select(Session).where(Session.user_id == parent["id"], Session.revoked.is_(False)))
            other_creator = Job(child_id=child["id"], kind="public_image", status="completed",
                idempotency="synthetic-other-creator-" + uuid4().hex,
                payload={**original.payload, "unit_id": unit_id, "user_id": parent["id"],
                         "session_id": session.id, "family_id": parent["families"][0]["id"]})
            db.add(other_creator)
            db.flush()
            other_creator_id = other_creator.id
        locked, release, provider, waiting = (threading.Event() for _ in range(4))
        pids, db_errors = [], []

        def after(_conn, _cursor, statement, _params, _context, _executemany):
            sql, thread = statement.lower(), threading.current_thread().name
            if thread.startswith("review-worker") and "from public_image_reviews" in sql and "for update" in sql:
                locked.set()
                assert release.wait(15)
            if locked.is_set() and not thread.startswith("review-worker") and "from provider_config" in sql and "for update" in sql:
                provider.set()

        def before(_conn, cursor, statement, _params, _context, _executemany):
            sql, thread = statement.lower(), threading.current_thread().name
            if locked.is_set() and not thread.startswith("review-worker") and "from public_image_reviews" in sql and "for update" in sql:
                pids.append(cursor.connection.info.backend_pid)
                waiting.set()

        def capture(context):
            db_errors.append(getattr(context.original_exception, "sqlstate", None))

        event.listen(engine, "after_cursor_execute", after)
        event.listen(engine, "before_cursor_execute", before)
        event.listen(engine, "handle_error", capture)
        try:
            with ThreadPoolExecutor(max_workers=1, thread_name_prefix="review-worker") as workers, \
                 ThreadPoolExecutor(max_workers=1, thread_name_prefix="review-request") as requests:
                worker_result = workers.submit(public_image_review.process, job_id)
                try:
                    assert locked.wait(15)
                    if caller == "explicit":
                        request_result = requests.submit(other.post, f"/api/units/{unit_id}/public-image/review",
                                                        headers={"Idempotency-Key": uuid4().hex})
                    else:
                        request_result = requests.submit(public_image_review.enqueue_after_image, other_creator_id)
                    if not provider.wait(2):
                        assert waiting.wait(15)
                        wait_for_db_lock(pids[0])
                finally:
                    release.set()
                worker_result.result(timeout=20)
                response = request_result.result(timeout=20)
        finally:
            release.set()
            event.remove(engine, "after_cursor_execute", after)
            event.remove(engine, "before_cursor_execute", before)
            event.remove(engine, "handle_error", capture)
    assert "40P01" not in db_errors, "PostgreSQL detected a review/provider deadlock"
    if caller == "explicit":
        assert response.status_code == 202, response.text
    with DB() as db:
        job = db.get(Job, job_id)
        usage = db.scalar(select(Usage).where(Usage.job_id == job_id))
        review = db.scalar(select(PublicImageReview))
        assert job.status == "completed" and review.status == "approved"
        assert usage.status == "completed" and usage.cost_micros == 1000
        assert len(list(db.scalars(select(Job).where(Job.kind == "public_image_review")))) == 1


@pytest.mark.parametrize("caller", ["explicit", "automatic"])
def test_provider_stop_while_waiting_review_prevents_new_reservation(api, image_case, caller):
    case_data, creator = generated(api, image_case)
    public_image_review.enqueue_after_image(creator)
    with DB.begin() as db:
        job = db.scalar(select(Job).where(Job.kind == "public_image_review"))
        job.status = "failed"
        review = db.scalar(select(PublicImageReview))
        review.status = "unavailable"
        review_id = review.image_key
        baseline_jobs = len(list(db.scalars(select(Job))))
        baseline_usages = len(list(db.scalars(select(Usage))))
    waiting, pids = threading.Event(), []

    def before(_conn, cursor, statement, _params, _context, _executemany):
        sql = statement.lower()
        if "from public_image_reviews" in sql and "for update" in sql:
            pids.append(cursor.connection.info.backend_pid)
            waiting.set()

    headers = dict(api.headers)
    def request():
        if caller == "automatic":
            return public_image_review.enqueue_after_image(creator)
        with TestClient(app, headers=headers) as client:
            return client.post(f"/api/units/{case_data['unit']}/public-image/review",
                               headers={"Idempotency-Key": uuid4().hex})

    with DB() as holder:
        holder.scalar(select(PublicImageReview).where(PublicImageReview.image_key == review_id).with_for_update())
        event.listen(engine, "before_cursor_execute", before)
        try:
            with ThreadPoolExecutor(max_workers=1) as pool:
                pending = pool.submit(request)
                try:
                    assert waiting.wait(15)
                    wait_for_db_lock(pids[0])
                    holder.execute(update(ProviderConfig).where(ProviderConfig.id == 1)
                                   .values(emergency_stop=True, revision=ProviderConfig.revision + 1))
                finally:
                    holder.commit()
                response = pending.result(timeout=15)
        finally:
            holder.rollback()
            event.remove(engine, "before_cursor_execute", before)
    if caller == "explicit":
        assert response.status_code == 503, response.text
    else:
        assert response is None
    with DB() as db:
        assert len(list(db.scalars(select(Job)))) == baseline_jobs
        assert len(list(db.scalars(select(Usage)))) == baseline_usages
