"""Exercise abrupt and orderly worker restarts with a single artificial photo."""

import os
import select as io_select
import signal
import subprocess
import sys
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path

import pytest
from schulpilot import material_review, worker
from schulpilot.config import settings
from schulpilot.db import DB, Attempt, Job, LearningUnit, Material, SchoolDay, UnitSource, Usage, now
from schulpilot.source_lineage import learning_source
from schulpilot.source_lineage_models import SourceRevision
from sqlalchemy import select
from test_automatic_evidence_guard import add_attempt, make_practice
from test_daily_planner import login_child
from test_material_auto_review import pipeline as pipeline
from test_material_auto_review import upload
from test_notebook_practice import stored_learning_evidence
from test_school_preparation import step, submit


@contextmanager
def isolated_worker(stage):
    # Share only conftest's disposable database, photo directory and encryption key.
    assert settings.environment == "test" and settings.data_dir.name.startswith("schulpilot-tests-")
    with subprocess.Popen(
        [sys.executable, "-u", str(Path(__file__).with_name("photo_process_worker.py"))],
        env={
            "PATH": "/usr/bin:/bin", "PYTHONPATH": str(Path(__file__).resolve().parents[1]),
            "LANG": "C.UTF-8", "ENVIRONMENT": "test", "PUBLIC_URL": "http://testserver",
            "DATABASE_URL": os.environ["DATABASE_URL"], "MASTER_KEY": os.environ["MASTER_KEY"],
            "TEST_DATABASE_URL": os.environ.get("TEST_DATABASE_URL", ""), "TMPDIR": str(settings.data_dir.parent),
            "DATA_DIR": str(settings.data_dir), "PHOTO_TEST_STAGE": stage,
        },
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    ) as process:
        try:
            yield process
        finally:
            if process.poll() is None:
                process.kill()
            process.communicate(timeout=15)


def test_photo_worker_shutdown_resumes_from_each_saved_step(pipeline):
    child_id = pipeline["child"]["id"]
    with login_child() as learner:
        day = learner.post(f"/api/children/{child_id}/school-day/today").json()
        page = upload({**pipeline, "api": learner}, day)
        first = submit(learner, day, "one-photo-once")["job"]["id"]

    completed = set()
    for index, stage in enumerate(("first", "countercheck", "package"), start=1):
        with isolated_worker("finish-" + stage) as process:
            output, _ = process.communicate(timeout=45)
            assert process.returncode == 0
        with DB() as db:
            photo = db.get(Material, page["id"])
            assert output.splitlines() == (["READ"] if index <= 2 else [])
            jobs = list(db.scalars(select(Job)))
            assert len(jobs) == index
            assert all(job.status == "completed" and job.attempts == 1 for job in jobs)
            [current] = [job for job in jobs if job.id not in completed]
            completed.add(current.id)
            costs = list(db.scalars(select(Usage)))
            assert len(costs) == index and {u.job_id for u in costs} == completed
            assert all(u.settlement_version == 1 for u in costs)
            assert [u.cost_micros for u in costs if u.function == "extract"] == [17] * min(index, 2)
            assert photo.confirmed is (index >= 2)
            assert bool(learning_source(db, photo)["content"]) is (index >= 2)
            if index < 3:
                assert db.scalar(select(LearningUnit.id)) is None
            if stage == "first":
                assert current.id == first
            elif stage == "countercheck":
                assert current.payload[material_review.KEY]["first_job_id"] == first
            else:
                [local] = [u for u in costs if u.function == "package"]
                assert (local.cost_source, local.cost_micros) == ("local", 0)
                assert current.payload["sources"] == [{"id": photo.id, "revision": photo.revision}]

    # A fourth boot must find no more jobs before the child signs in again.
    with isolated_worker("recover") as fresh:
        fresh.communicate(timeout=45)
        assert fresh.returncode == 0
    with login_child() as learner:
        for _ in range(2):
            reopened = learner.get(f"/api/school-days/{day['id']}").json()
            assert reopened["preparation"]["status"] == "ready"
            assert [p["id"] for p in reopened["pages"]] == [page["id"]]
    with DB() as db:
        assert db.scalars(select(SchoolDay.id)).one() == day["id"]
        unit = db.scalars(select(LearningUnit)).one()
        assert (unit.child_id, unit.school_day_id, unit.status, unit.active_seconds) == (
            child_id, day["id"], "not_started", 0,
        )
        source = db.scalars(select(UnitSource)).one()
        assert (source.unit_id, source.material_id, source.revision) == (unit.id, page["id"], page["revision"] + 1)
        assert db.scalar(select(Attempt.id)) is None
        assert set(db.scalars(select(Job.id))) == completed
        assert sorted(db.scalars(select(Usage.job_id))) == sorted(completed)
    assert not pipeline["calls"]


@pytest.mark.parametrize("stage", ["first", "countercheck"])
def test_photo_worker_kill_excludes_page_without_retry(pipeline, stage):
    child_id = pipeline["child"]["id"]
    with DB.begin() as db:
        previous = make_practice(db, child_id)
        db.get(LearningUnit, previous).active_seconds = 17
        add_attempt(db, previous)
    evidence = stored_learning_evidence()
    with login_child() as learner:
        day = learner.post(f"/api/children/{child_id}/school-day/today").json()
        page = upload({**pipeline, "api": learner}, day)
        image_route = f"/api/materials/{page['id']}/image"
        image = learner.get(image_route)
        assert image.status_code == 200 and image.content
        submission_id = "interrupted-photo"
        first = submit(learner, day, submission_id)["job"]["id"]
        if stage == "countercheck":
            assert step() == first
        with DB() as db:
            queued = db.scalars(select(Job).where(Job.status == "queued")).one()
            identifier = queued.id
            if stage == "countercheck":
                assert queued.payload[material_review.KEY]["first_job_id"] == first
            else:
                assert identifier == first
            original = db.get(Material, page["id"])
            revision, content = original.revision, original.content
            reservation = db.scalar(select(Usage).where(Usage.job_id == identifier))
            assert reservation.status == "reserved" and reservation.reserved_micros > 0
            reserved = reservation.reserved_micros

        with isolated_worker(stage) as process:
            ready, _, _ = io_select.select([process.stdout], [], [], 45)
            assert ready and process.stdout.readline().strip() == "ENTERED"
            with DB() as db:
                job = db.get(Job, identifier)
                assert job.status == "running" and job.attempts == 1
            process.kill()
            assert process.wait(timeout=15) == -signal.SIGKILL

        # A fresh claim survives maintenance. Age only this claim past the
        # normal timeout, then let the new service process do the actual recovery.
        assert worker.reap_interrupted() == 0
        with DB.begin() as db:
            job = db.get(Job, identifier)
            assert job.status == "running"
            job.started = int(now()) - 300
        with isolated_worker("recover") as fresh:
            fresh.communicate(timeout=45)
            assert fresh.returncode == 0
        with DB() as db:
            assert db.get(SchoolDay, day["id"]).preparation["status"] == "saved"
        assert submit(learner, day, submission_id)["status"] == "saved"

    with login_child() as learner:
        for _ in range(3):
            current = learner.get(f"/api/school-days/{day['id']}").json()
            assert current["preparation"]["status"] == "saved"
            assert [item["id"] for item in current["pages"]] == [page["id"]]
            assert current["pages"][0]["material_review"]["status"] == "failed"
        reopened = learner.get(image_route)
        assert reopened.status_code == 200 and sha256(reopened.content).digest() == sha256(image.content).digest()
        assert worker.reap_interrupted() == 0 and step() is None

    assert stored_learning_evidence() == evidence
    assert len(pipeline["calls"]) == int(stage == "countercheck")
    with DB() as db:
        material = db.get(Material, page["id"])
        assert (material.revision, material.content) == (revision, content)
        assert not material.confirmed and material_review.held(db, material)
        assert not learning_source(db, material)["content"]
        report = db.get(SourceRevision, current["pages"][0]["material_review"]["snapshot_id"]).receipt
        assert report["job_id"] == identifier and report["first_job_id"] == first
        if stage == "first":
            assert report["second_check_performed"] is False
        assert set(db.scalars(select(Job.id))) == {first, identifier}
        assert sorted(db.scalars(select(Usage.job_id))) == sorted({first, identifier})
        failed = db.get(Job, identifier)
        assert failed.status == "failed" and failed.error_code == "interrupted"
        assert failed.attempts == 1 and failed.result is None
        usage = db.scalar(select(Usage).where(Usage.job_id == identifier))
        assert usage.status == "failed_unknown" and usage.cost_micros is None
        assert usage.reserved_micros == reserved and usage.settlement_version == 1
        if stage == "countercheck":
            assert db.get(Job, first).status == "completed" and content
            assert db.scalar(select(Usage.cost_micros).where(Usage.job_id == first)) == 17
