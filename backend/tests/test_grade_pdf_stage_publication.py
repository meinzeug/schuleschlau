"""One artificial grade correction crossing a delayed simulated study stage."""

import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from pdf_fixture import pdf
from schulpilot import worker
from schulpilot.db import DB, Child, Job, SchoolGrade, engine
from schulpilot.school_day import planning_fingerprint
from sqlalchemy import select
from test_grade_pdf_imports import confirm, confirmation, today_year, upload
from test_notebook_practice import stored_learning_evidence
from test_stage_evidence_writer_lock import start

pytest_plugins = ["test_study_path"]
pytestmark = pytest.mark.skipif(engine.dialect.name != "postgresql", reason="PostgreSQL locking")


def test_confirmed_pdf_correction_rejects_late_stage_without_changing_old_attempts(api, study, stage_transport):
    child = study["child"]
    child_id = child["id"]
    year = today_year(child_id)

    def document(value):
        return pdf(year, [("Mathematik", 1, "other", 1, value), ("Englisch", 1, "other", 1, "3")])

    def grades_and_plan():
        with DB() as db:
            rows = db.execute(select(SchoolGrade.id, SchoolGrade.subject, SchoolGrade.value, SchoolGrade.revision)
                              .where(SchoolGrade.child_id == child_id)).all()
            return ({row.subject: (row.id, int(row.value), row.revision) for row in rows},
                    planning_fingerprint(db, db.get(Child, child_id)))

    uploaded = upload(api, child, document("2"))
    assert uploaded.status_code == 201
    assert confirm(api, child, uploaded.json()).status_code == 200
    before, fingerprint = grades_and_plan()
    assert len(before) == 2
    assert before["Mathematik"][1] == 2
    _unit_id, job_id = start(study)
    evidence = stored_learning_evidence()
    assert evidence["attempts"]
    provider_entered, release_provider = threading.Event(), threading.Event()

    def hold_provider():
        provider_entered.set()
        assert release_provider.wait(30)

    stage_transport["effect"] = hold_provider
    with ThreadPoolExecutor(max_workers=1) as stages:
        stage = stages.submit(worker.process, job_id)
        try:
            assert provider_entered.wait(15)
            changed = upload(api, child, document("4"))
            assert changed.status_code == 201
            preview = changed.json()
            assert grades_and_plan() == (before, fingerprint)
            assert stored_learning_evidence() == evidence
            [slot] = [row for row in preview["items"] if row["status"] == "changed"]
            body = confirmation(preview, {slot["slot_key"]: "update"})
            applied = confirm(api, child, preview, body)
            assert applied.status_code == 200 and applied.json()["updated"] == 1
        finally:
            release_provider.set()
        stage.result(timeout=15)

    after, corrected_fingerprint = grades_and_plan()
    assert corrected_fingerprint != fingerprint
    assert len(after) == len(before)
    assert after["Englisch"] == before["Englisch"]
    identifier, _old_value, revision = before["Mathematik"]
    assert after["Mathematik"] == (identifier, 4, revision + 1)
    replayed = confirm(api, child, preview, body)
    assert replayed.status_code == 200 and replayed.json() == applied.json()
    assert grades_and_plan() == (after, corrected_fingerprint)
    assert len(stage_transport["calls"]) == 1
    assert stored_learning_evidence() == evidence
    with DB() as db:
        job = db.get(Job, job_id)
        assert job.status == "failed" and "Planung" in job.error
        assert not job.result
