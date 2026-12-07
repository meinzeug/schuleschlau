"""Synthetic-only recovery, monitoring and provider availability checks."""

import json

import pytest
from schulpilot.config import settings
from schulpilot.db import (
    DB,
    Audit,
    Base,
    Child,
    ErasureRequest,
    Family,
    Job,
    LearningUnit,
    Material,
    ProviderConfig,
    ServiceState,
    Usage,
    now,
)
from schulpilot.erasure import prune_journal, reconcile, signed, verify
from schulpilot.operations import snapshot
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session
from test_school_day import allow_synthetic_test_transport, image_bytes


def test_authenticated_erasure_journal_reconciles_a_separate_snapshot(api, household):
    user, child = household
    allow_synthetic_test_transport()
    material = api.post(
        f"/api/children/{child['id']}/materials", files={"file": ("synthetic.jpg", image_bytes())}
    ).json()
    with DB() as db:
        backup = {table: list(db.execute(table.select()).mappings()) for table in Base.metadata.sorted_tables}
    response = api.request("DELETE", "/api/account", json={"password": "secure-parent-pass-123"})
    assert response.status_code == 200, response.text
    ledger = settings.data_dir / "erasure-ledger.jsonl"
    records = [verify(line, settings.master_key) for line in ledger.read_text().splitlines()]
    assert any(r["scope"] == "family" and r["target"] == user["families"][0]["id"] for r in records)
    assert all("Testkind" not in json.dumps(r) and "password" not in json.dumps(r) for r in records)
    forged = json.loads(ledger.read_text().splitlines()[-1])
    forged["record"]["target"] = "f" * 32
    with pytest.raises(ValueError, match="authentication"):
        verify(json.dumps(forged), settings.master_key)
    restored = create_engine("sqlite:///:memory:")
    with restored.connect() as connection:
        connection.exec_driver_sql("PRAGMA foreign_keys=ON")
    Base.metadata.create_all(restored)
    with restored.begin() as connection:
        for table, rows in backup.items():
            if rows:
                connection.execute(table.insert(), [dict(row) for row in rows])
    with Session(restored) as db:
        restored_material = db.get(Material, material["id"])
        assert restored_material is not None
        expected_path = restored_material.path
        paths = reconcile(db, list(reversed(records)))
        db.commit()
        assert expected_path in paths and db.scalar(select(func.count()).select_from(Family)) == 0
        assert db.scalar(select(func.count()).select_from(Child)) == 0
        assert db.scalar(select(func.count()).select_from(Material)) == 0
    restored.dispose()


def test_deletion_ledger_retention_exceeds_backup_retention_but_is_bounded(api):
    from schulpilot.erasure import journal_write_lock

    record = {"id": "a" * 32, "scope": "material", "target": "b" * 32, "created": int(now()) - 36 * 86400}
    with (settings.data_dir / "erasure-ledger.jsonl").open("a") as output:
        output.write(signed(record, settings.master_key) + "\n")
    with journal_write_lock(), DB.begin() as db:
        db.add(ErasureRequest(**record, published=True))
    prune_journal()
    assert all(
        verify(line, settings.master_key)["id"] != record["id"]
        for line in (settings.data_dir / "erasure-ledger.jsonl").read_text().splitlines()
    )
    with DB() as db:
        assert db.get(ErasureRequest, record["id"]) is None


def test_expired_learning_unit_is_journaled_and_not_resurrected_by_restore(api, household):
    from schulpilot.worker import maintenance

    _, child = household
    with DB.begin() as db:
        old = LearningUnit(child_id=child["id"], subject="Mathematik", topic="Künstliche alte Runde",
                           explanation="Test", questions=[], provider="synthetic", created=int(now()) - 366 * 86400)
        recent = LearningUnit(child_id=child["id"], subject="Mathematik", topic="Künstliche neue Runde",
                              explanation="Test", questions=[], provider="synthetic", created=int(now()))
        db.add_all([old, recent])
        db.flush()
        old_id, recent_id = old.id, recent.id
    with DB() as db:
        backup = {table: list(db.execute(table.select()).mappings()) for table in Base.metadata.sorted_tables}

    maintenance()
    maintenance()
    with DB() as db:
        assert db.get(LearningUnit, old_id) is None
        assert db.get(LearningUnit, recent_id) is not None
        requests = list(db.scalars(select(ErasureRequest).where(
            ErasureRequest.scope == "unit", ErasureRequest.target == old_id)))
        assert len(requests) == 1 and requests[0].published

    ledger = settings.data_dir / "erasure-ledger.jsonl"
    records = [verify(line, settings.master_key) for line in ledger.read_text().splitlines()]
    assert any(r["scope"] == "unit" and r["target"] == old_id for r in records)
    restored = create_engine("sqlite:///:memory:")
    with restored.connect() as connection:
        connection.exec_driver_sql("PRAGMA foreign_keys=ON")
    Base.metadata.create_all(restored)
    try:
        with restored.begin() as connection:
            for table, rows in backup.items():
                if rows:
                    connection.execute(table.insert(), [dict(row) for row in rows])
        with Session(restored) as db:
            assert db.get(LearningUnit, old_id) is not None
            reconcile(db, records)
            db.commit()
            assert db.get(LearningUnit, old_id) is None
            assert db.get(LearningUnit, recent_id) is not None
    finally:
        restored.dispose()


@pytest.mark.parametrize("lock_kind", ["child", "unit"])
def test_expired_evidence_waits_for_child_without_blocking_another_child(api, household, lock_kind, monkeypatch):
    """A publication or answer lock must defer only that child's evidence."""
    from datetime import datetime

    from conftest import create_child
    from schulpilot import worker
    from schulpilot.db import Activity, Message

    if DB.kw["bind"].dialect.name != "postgresql":
        pytest.skip("requires PostgreSQL row-level locks")

    parent, child = household
    other_id = create_child(api, parent, username="retention-other-child")["id"]
    # Reproduce a second, unrelated write competing for the child row:
    # a due in-app reminder inserts a foreign key during the shared pass.
    class ReminderClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return super().now(tz).replace(hour=12, minute=0)

    monkeypatch.setattr(worker, "datetime", ReminderClock)
    cutoff = int(now()) - 366 * 86400
    with DB.begin() as db:
        busy_child = db.get(Child, child["id"])
        active = {"reminders": True, "weekdays": list(range(7))}
        busy_child.preferences = {**busy_child.preferences, **active}
        other = db.get(Child, other_id)
        other.preferences = {**other.preferences, **active}
        rows = {}
        for child_id in (child["id"], other_id):
            unit = LearningUnit(child_id=child_id, subject="Mathematik", topic="Künstliche Runde",
                                explanation="Test", questions=[], provider="synthetic", created=cutoff)
            activity = Activity(child_id=child_id, kind="explanation", created=cutoff)
            fresh = Activity(child_id=child_id, kind="explanation", created=int(now()))
            db.add_all([unit, activity, fresh])
            db.flush()
            rows[child_id] = unit.id, activity.id, fresh.id

    with DB.begin() as publication:
        held_unit, held_activity, held_fresh = rows[child["id"]]
        lock = (select(Child.id).where(Child.id == child["id"]) if lock_kind == "child" else
                select(LearningUnit.id).where(LearningUnit.id == held_unit))
        assert publication.scalar(lock.with_for_update())
        worker.maintenance()
        with DB() as db:
            other_unit, other_activity, other_fresh = rows[other_id]
            assert db.get(LearningUnit, held_unit) is not None
            assert db.get(Activity, held_activity) is not None
            assert db.get(Activity, held_fresh) is not None
            assert db.get(LearningUnit, other_unit) is None
            assert db.get(Activity, other_activity) is None
            assert db.get(Activity, other_fresh) is not None
            assert db.scalar(select(ErasureRequest.id).where(ErasureRequest.target == held_unit)) is None
            expected = {other_id} if lock_kind == "child" else {other_id, child["id"]}
            assert set(db.scalars(select(Message.child_id).where(Message.kind == "reminder"))) == expected

    worker.maintenance()
    with DB() as db:
        for unit_id, activity_id, fresh_id in rows.values():
            assert db.get(LearningUnit, unit_id) is None
            assert db.get(Activity, activity_id) is None
            assert db.get(Activity, fresh_id) is not None
            receipts = list(db.scalars(select(ErasureRequest).where(
                ErasureRequest.scope == "unit", ErasureRequest.target == unit_id)))
            assert len(receipts) == 1 and receipts[0].published
    worker.maintenance()
    with DB() as db:
        reminders = list(db.scalars(select(Message.child_id).where(Message.kind == "reminder")))
        assert sorted(reminders) == sorted(rows)


def test_operational_metrics_are_private_and_contain_no_child_content(api, household):
    assert api.get("/api/admin/operations").status_code == 403
    with DB.begin() as db:
        db.add(ServiceState(name="worker", updated=int(now()) - 12))
    with DB() as db:
        data = snapshot(db)
    assert 12 <= data["worker_age_seconds"] < 15
    assert "Testkind" not in json.dumps(data) and "subject" not in json.dumps(data)


def test_successful_queue_snapshot_reports_measured_zero_and_real_counts(api, household):
    _, child = household
    with DB.begin() as db:
        assert snapshot(db)['jobs']['queued'] == 0
        assert snapshot(db)['jobs']['running'] == 0
        db.add_all([
            Job(child_id=child['id'], kind='synthetic', payload={}, status='queued', idempotency='queue-test-1'),
            Job(child_id=child['id'], kind='synthetic', payload={}, status='running', idempotency='queue-test-2'),
        ])
    with DB() as db:
        assert snapshot(db)['jobs']['queued'] == 1
        assert snapshot(db)['jobs']['running'] == 1


def test_queue_age_is_aggregated_private_and_distinguishes_unknown(api, household, monkeypatch):
    _, child = household
    monkeypatch.setattr('schulpilot.operations.now', lambda: 10_000)
    with DB.begin() as db:
        initial = snapshot(db)
        assert initial['oldest_queued_seconds'] is None
        assert initial['oldest_running_seconds'] is None
        db.add_all([
            Job(child_id=child['id'], kind='synthetic', payload={}, status='queued',
                idempotency='queue-age-old', created=9_600),
            Job(child_id=child['id'], kind='synthetic', payload={}, status='queued',
                idempotency='queue-age-new', created=9_990),
            Job(child_id=child['id'], kind='synthetic', payload={}, status='running',
                idempotency='running-age-old', created=9_000, started=9_700),
            Job(child_id=child['id'], kind='synthetic', payload={}, status='completed',
                idempotency='completed-ignore', created=1, started=1),
        ])
    with DB() as db:
        data = snapshot(db)
        assert data['oldest_queued_seconds'] == 400
        assert data['oldest_running_seconds'] == 300
        assert data['stalled_queued'] == 1
        assert data['stalled_running'] == 1
        assert 'queue-age-old' not in json.dumps(data)


def test_queue_age_clamps_future_clock_values_and_handles_missing_started(household, monkeypatch):
    _, child = household
    monkeypatch.setattr('schulpilot.operations.now', lambda: 10_000)
    with DB.begin() as db:
        db.add_all([
            Job(child_id=child['id'], kind='synthetic', payload={}, status='queued',
                idempotency='queue-age-future', created=10_001),
            Job(child_id=child['id'], kind='synthetic', payload={}, status='running',
                idempotency='running-no-start', created=9_999, started=None),
        ])
    with DB() as db:
        data = snapshot(db)
        assert data['oldest_queued_seconds'] == 0
        assert data['oldest_running_seconds'] is None
        assert data['jobs']['running'] == 1


def test_operator_approval_is_distinct_from_an_unavailable_private_route(api):
    object.__setattr__(settings, "real_data_approved", True)
    object.__setattr__(settings, "privacy_evidence", "Operator approval; synthetic test")
    with DB.begin() as db:
        config = db.get(ProviderConfig, 1)
        config.privacy_approved = True
        config.provider = "openrouter"
        config.emergency_stop = False
        config.production_block_reason = "Synthetic technical routing failure"
    result = api.get("/api/status").json()
    assert result["real_data_enabled"] is True and result["ai_available"] is False
    assert result["ai_block_reason"] and "nicht verfügbar" in result["notice"]
    assert api.get("/api/legal").json()["operator_data_approval"] is True


def test_operational_metadata_retention_preserves_recent_records(api, household):
    from datetime import datetime, timezone

    from schulpilot.db import UsageBucket
    from schulpilot.worker import maintenance

    user, child = household
    with DB.begin() as db:
        current = datetime.now(timezone.utc).strftime("%Y-%m")
        db.add(UsageBucket(id="global:2000-01", calls=2, encumbered_micros=1000))
        db.add(UsageBucket(id="global:" + current, calls=3, encumbered_micros=2000))
        db.add(Audit(actor="synthetic", action="retention.test", target="expired", created=int(now()) - 181 * 86400))
        db.add(Audit(actor="synthetic", action="retention.test", target="recent", created=int(now())))
        for age in (0, 91):
            db.add(
                Usage(
                    family_id=user["families"][0]["id"],
                    child_id=child["id"],
                    job_id="synthetic-no-job",
                    provider="synthetic",
                    model="fixed",
                    config_revision=1,
                    function="unit",
                    status="completed",
                    reserved_micros=0,
                    bucket_ids=[],
                    created=int(now()) - age * 86400,
                )
            )
    maintenance()
    with DB() as db:
        assert db.get(UsageBucket, "global:2000-01") is None
        assert db.get(UsageBucket, "global:" + current).encumbered_micros == 2000
        assert db.scalar(select(func.count()).select_from(Usage)) == 1
        assert list(db.scalars(select(Audit.target).where(Audit.action == "retention.test"))) == ["recent"]


def test_orphan_cleanup_keeps_owned_and_in_flight_uploads(api, household):
    import os

    from schulpilot.erasure import prune_orphan_images

    _, child = household
    directory = settings.data_dir / "uploads"
    directory.mkdir(exist_ok=True)
    names = ["1" * 32 + ".jpg", "2" * 32 + ".jpg", "3" * 32 + ".jpg"]
    for name in names:
        (directory / name).write_bytes(image_bytes())
    for name in names[:2]:
        os.utime(directory / name, (now() - 7200, now() - 7200))
    with DB.begin() as db:
        db.add(Material(child_id=child["id"], title="Synthetic owned photo", path=names[0]))
    with DB() as db:
        assert prune_orphan_images(db) == 1
    assert (directory / names[0]).exists() and (directory / names[2]).exists()
    assert not (directory / names[1]).exists()


def test_interrupted_exports_are_removed_without_touching_recent_files(api, household):
    import os

    from schulpilot.config import settings
    from schulpilot.worker import maintenance

    directory = settings.data_dir / "exports"
    directory.mkdir(mode=0o700, exist_ok=True)
    old_child = directory / "child-interrupted.zip"
    old_family = directory / "family-interrupted.zip"
    recent = directory / "child-current.zip"
    unrelated = directory / "other-file.zip"
    for path in (old_child, old_family, recent, unrelated):
        path.write_bytes(b"synthetic")
    for path in (old_child, old_family, unrelated):
        os.utime(path, (now() - 7200, now() - 7200))

    try:
        maintenance()

        assert not old_child.exists()
        assert not old_family.exists()
        assert recent.exists()
        assert unrelated.exists()
    finally:
        for path in (old_child, old_family, recent, unrelated):
            path.unlink(missing_ok=True)
