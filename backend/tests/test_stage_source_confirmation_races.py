"""Synthetic source confirmation, access changes and automatic-stage races."""
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from schulpilot import learning_evidence_marker, study_path, worker
from schulpilot.db import (
    DB,
    Family,
    Job,
    LearningUnit,
    Material,
    Membership,
    Session,
    UnitSource,
    Usage,
    User,
    engine,
    now,
)
from schulpilot.main import app
from sqlalchemy import event, select, update
from test_stage_evidence_writer_lock import start, wait_for_db_lock

pytest_plugins = ["test_study_path"]
pytestmark = pytest.mark.skipif(engine.dialect.name != "postgresql", reason="PostgreSQL real row locks")


def data_for(study):
    with DB() as db:
        page = db.get(Material, study["materials"][0])
        return {"subject": page.subject, "topic": page.topic, "content": page.content + " Neuer Satz.",
                "homework": [], "uncertainties_resolved": True, "revision": page.revision}


def confirm(api, material_id, payload):
    with TestClient(app, headers=dict(api.headers)) as client:
        return client.put(f"/api/materials/{material_id}/confirm", json=payload)


def test_new_linked_unit_during_lock_wait_makes_source_confirmation_retry(api, study, stage_transport, monkeypatch):
    _old, job_id = start(study)
    material_id, payload = study["materials"][0], data_for(study)
    reached, release, waiter = threading.Event(), threading.Event(), threading.Event()
    pids = []
    original = learning_evidence_marker.snapshot
    def snapshot(db, *args, **kwargs):
        value = original(db, *args, **kwargs)
        if threading.current_thread().name.startswith("stage-publish") and stage_transport["calls"]:
            reached.set()
            assert release.wait(15)
        return value
    def gate(_conn, cursor, statement, _params, _context, _executemany):
        if reached.is_set() and statement.lstrip().lower().startswith("update children"):
            pids.append(cursor.connection.info.backend_pid)
            waiter.set()
    monkeypatch.setattr(learning_evidence_marker, "snapshot", snapshot)
    event.listen(engine, "before_cursor_execute", gate)
    try:
        with ThreadPoolExecutor(max_workers=1, thread_name_prefix="stage-publish") as stages, \
             ThreadPoolExecutor(max_workers=1) as writers:
            stage = stages.submit(worker.process, job_id)
            assert reached.wait(15)
            result = writers.submit(confirm, api, material_id, payload)
            try:
                assert waiter.wait(15)
                wait_for_db_lock(pids[0])
            finally:
                release.set()
            stage.result(timeout=15)
            response = result.result(timeout=15)
    finally:
        release.set()
        event.remove(engine, "before_cursor_execute", gate)
    assert response.status_code == 409, response.text
    with DB() as db:
        job = db.get(Job, job_id)
        assert job.status == "completed", job.error
        unit_id = job.result["unit_id"]
        assert db.get(Material, material_id).revision == payload["revision"]
        assert db.get(UnitSource, (unit_id, material_id)) is not None
    # A second deliberate attempt sees and locks the just-created unit.
    response = confirm(api, material_id, payload)
    assert response.status_code == 200, response.text
    with DB() as db:
        assert db.get(Material, material_id).revision == payload["revision"] + 1
        assert db.get(LearningUnit, unit_id) is not None
        assert db.get(UnitSource, (unit_id, material_id)) is not None


def test_source_confirmation_first_discards_stale_automatic_stage(api, study, stage_transport, monkeypatch):
    old, job_id = start(study)
    material_id, payload = study["materials"][0], data_for(study)
    provider, release_provider, updated, release_confirm, waiting = (threading.Event() for _ in range(5))
    pids = []
    def provider_hold():
        provider.set()
        assert release_provider.wait(15)
    stage_transport["effect"] = provider_hold
    request = study_path.request_provider
    def priced(*args, **kwargs):
        result = request(*args, **kwargs)
        result.cost_micros, result.cost_source = 1234, "reported"
        return result
    monkeypatch.setattr(study_path, "request_provider", priced)
    def after(_conn, _cursor, statement, _params, _context, _executemany):
        if statement.lstrip().lower().startswith("update materials"):
            updated.set()
            assert release_confirm.wait(15)
    def before(_conn, cursor, statement, _params, _context, _executemany):
        if (threading.current_thread().name.startswith("stage-publish") and stage_transport["calls"]
                and statement.lstrip().lower().startswith("update children")):
            pids.append(cursor.connection.info.backend_pid)
            waiting.set()
    event.listen(engine, "after_cursor_execute", after)
    event.listen(engine, "before_cursor_execute", before)
    try:
        with ThreadPoolExecutor(max_workers=1, thread_name_prefix="stage-publish") as stages, \
             ThreadPoolExecutor(max_workers=1) as writers:
            stage = stages.submit(worker.process, job_id)
            assert provider.wait(15)
            result = writers.submit(confirm, api, material_id, payload)
            try:
                assert updated.wait(15)
                release_provider.set()
                assert waiting.wait(15)
                wait_for_db_lock(pids[0])
            finally:
                release_provider.set()
                release_confirm.set()
            response = result.result(timeout=15)
            stage.result(timeout=15)
    finally:
        release_provider.set()
        release_confirm.set()
        event.remove(engine, "after_cursor_execute", after)
        event.remove(engine, "before_cursor_execute", before)
    assert response.status_code == 200, response.text
    with DB() as db:
        job = db.get(Job, job_id)
        assert job.status == "failed"
        assert db.get(Material, material_id).revision == payload["revision"] + 1
        assert db.get(LearningUnit, old) is not None
        assert not job.result or not job.result.get("unit_id")
        usage = db.scalar(select(Usage).where(Usage.job_id == job_id))
        assert usage.status == "failed_billed" and usage.cost_micros == 1234
    assert len(stage_transport["calls"]) == 1


def test_delete_waiting_for_publication_never_removes_new_linked_round(api, study, stage_transport, monkeypatch):
    _old, job_id = start(study)
    material_id = study["materials"][0]
    reached, release, waiting = threading.Event(), threading.Event(), threading.Event()
    pids = []
    original = learning_evidence_marker.snapshot
    def snapshot(db, *args, **kwargs):
        value = original(db, *args, **kwargs)
        if threading.current_thread().name.startswith("stage-publish") and stage_transport["calls"]:
            reached.set()
            assert release.wait(15)
        return value
    def gate(_conn, cursor, statement, _params, _context, _executemany):
        if reached.is_set() and statement.lstrip().lower().startswith("update children"):
            pids.append(cursor.connection.info.backend_pid)
            waiting.set()
    def remove():
        with TestClient(app, headers=dict(api.headers)) as client:
            return client.delete(f"/api/materials/{material_id}")
    monkeypatch.setattr(learning_evidence_marker, "snapshot", snapshot)
    event.listen(engine, "before_cursor_execute", gate)
    try:
        with ThreadPoolExecutor(max_workers=1, thread_name_prefix="stage-publish") as stages, \
             ThreadPoolExecutor(max_workers=1) as writers:
            stage = stages.submit(worker.process, job_id)
            assert reached.wait(15)
            result = writers.submit(remove)
            try:
                assert waiting.wait(15)
                wait_for_db_lock(pids[0])
            finally:
                release.set()
            stage.result(timeout=15)
            response = result.result(timeout=15)
    finally:
        release.set()
        event.remove(engine, "before_cursor_execute", gate)
    assert response.status_code == 409, response.text
    with DB() as db:
        job = db.get(Job, job_id)
        assert job.status == "completed", job.error
        unit_id = job.result["unit_id"]
        assert db.get(Material, material_id) is not None
        assert db.get(LearningUnit, unit_id) is not None
        assert db.get(UnitSource, (unit_id, material_id)) is not None


def test_bulk_delete_old_preview_cannot_remove_newly_published_round(api, study, stage_transport, monkeypatch):
    material_id = study["materials"][0]
    preview = api.post(f"/api/children/{study['child']['id']}/materials/delete-preview", json={"ids": [material_id]})
    assert preview.status_code == 200, preview.text
    token = preview.json()["selection_token"]
    _old, job_id = start(study)
    reached, release, waiting = threading.Event(), threading.Event(), threading.Event()
    pids = []
    original = learning_evidence_marker.snapshot
    def snapshot(db, *args, **kwargs):
        value = original(db, *args, **kwargs)
        if threading.current_thread().name.startswith("stage-publish") and stage_transport["calls"]:
            reached.set()
            assert release.wait(15)
        return value
    def gate(_conn, cursor, statement, _params, _context, _executemany):
        if reached.is_set() and statement.lstrip().lower().startswith("update children"):
            pids.append(cursor.connection.info.backend_pid)
            waiting.set()
    def remove():
        with TestClient(app, headers=dict(api.headers)) as client:
            return client.post(f"/api/children/{study['child']['id']}/materials/bulk-delete",
                               json={"selection_token": token, "delete_linked_units": True})
    monkeypatch.setattr(learning_evidence_marker, "snapshot", snapshot)
    event.listen(engine, "before_cursor_execute", gate)
    try:
        with ThreadPoolExecutor(max_workers=1, thread_name_prefix="stage-publish") as stages, \
             ThreadPoolExecutor(max_workers=1) as writers:
            stage = stages.submit(worker.process, job_id)
            assert reached.wait(15)
            result = writers.submit(remove)
            try:
                assert waiting.wait(15)
                wait_for_db_lock(pids[0])
            finally:
                release.set()
            stage.result(timeout=15)
            response = result.result(timeout=15)
    finally:
        release.set()
        event.remove(engine, "before_cursor_execute", gate)
    assert response.status_code == 409, response.text
    with DB() as db:
        job = db.get(Job, job_id)
        assert job.status == "completed", job.error
        unit_id = job.result["unit_id"]
        assert db.get(Material, material_id) is not None
        assert db.get(LearningUnit, unit_id) is not None
        assert db.get(UnitSource, (unit_id, material_id)) is not None


@pytest.mark.parametrize("change,expected", [("session", 401), ("membership", 403), ("expiry", 410), ("role", 403)])
def test_parent_confirmation_revalidates_after_waiting_unit(api, study, change, expected):
    unit_id, _ = start(study)
    material_id, payload = study["materials"][0], data_for(study)
    with DB.begin() as db:
        db.add(UnitSource(unit_id=unit_id, material_id=material_id, revision=payload["revision"]))
    waiting, pids = threading.Event(), []
    def gate(_conn, cursor, statement, _params, _context, _executemany):
        value = statement.lower()
        if "from learning_units" in value and "for update" in value:
            pids.append(cursor.connection.info.backend_pid)
            waiting.set()
    with DB() as holder:
        holder.execute(update(LearningUnit).where(LearningUnit.id == unit_id).values(status=LearningUnit.status))
        event.listen(engine, "before_cursor_execute", gate)
        try:
            with ThreadPoolExecutor(max_workers=1) as pool:
                result = pool.submit(confirm, api, material_id, payload)
                try:
                    assert waiting.wait(15)
                    wait_for_db_lock(pids[0])
                    with DB.begin() as db:
                        user_id = study["parent"]["id"]
                        if change == "session":
                            db.execute(update(Session).where(Session.user_id == user_id).values(revoked=True))
                        elif change == "membership":
                            db.scalar(select(Membership).where(Membership.user_id == user_id)).permission = "view"
                        elif change == "role":
                            db.get(User, user_id).role = "child"
                        else:
                            db.get(Family, study["parent"]["families"][0]["id"]).expires = int(now()) - 1
                finally:
                    holder.rollback()
                response = result.result(timeout=15)
        finally:
            holder.rollback()
            event.remove(engine, "before_cursor_execute", gate)
    assert response.status_code == expected, response.text
    with DB() as db:
        assert db.get(Material, material_id).revision == payload["revision"]
        assert db.get(UnitSource, (unit_id, material_id)) is not None


def test_source_confirmation_does_not_wait_on_locked_parent_before_actor_fks(api, study):
    material_id, payload = study["materials"][0], data_for(study)
    with DB() as holder:
        user = holder.scalar(select(User).where(User.id == study["parent"]["id"]).with_for_update())
        assert user
        with ThreadPoolExecutor(max_workers=1) as writers:
            result = writers.submit(confirm, api, material_id, payload)
            try:
                response = result.result(timeout=8)
            finally:
                holder.rollback()
    assert response.status_code == 409, response.text
    with DB() as db:
        assert db.get(Material, material_id).revision == payload["revision"]
