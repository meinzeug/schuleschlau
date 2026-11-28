"""Exact artificial photos and replay keys; no OCR or provider calls."""

import io
import json
import threading
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta

import pytest
from conftest import create_child
from fastapi.testclient import TestClient
from PIL import Image
from schulpilot import main, materials
from schulpilot.config import settings
from schulpilot.db import DB, Family, Job, Material, MaterialUploadAlias, SchoolDay
from sqlalchemy import func, select
from test_school_day import allow_synthetic_test_transport, image_bytes
from test_vocabulary_erasure_restore import records_for, restore, snapshot


def _post(api, child, day, key, image=None):
    return api.post(f"/api/children/{child}/materials?school_day_id={day}",
                    headers={"Idempotency-Key": key},
                    files={"file": ("artificial.jpg", image or image_bytes(), "image/jpeg")})


def _day(api, child):
    response = api.post(f"/api/children/{child}/school-day/today")
    assert response.status_code == 201
    return response.json()["id"]


@pytest.mark.parametrize("damage", ["missing", "altered", "symlink"])
def test_damaged_stored_photo_cannot_be_reused_by_new_or_prior_key(api, household, tmp_path, damage):
    allow_synthetic_test_transport()
    _, child = household
    day = _day(api, child["id"])
    first = _post(api, child["id"], day, "artificial-upload-key-0001")
    alias = _post(api, child["id"], day, "artificial-upload-key-0002")
    assert first.status_code == alias.status_code == 201
    assert alias.json()["id"] == first.json()["id"]
    with DB() as db:
        record = db.get(Material, first.json()["id"])
        filename = record.path
        expected_digest = record.image_digest
    stored = settings.data_dir / "uploads" / filename
    target = tmp_path / "other-family-synthetic.jpg"
    target_bytes = stored.read_bytes()
    target.write_bytes(target_bytes)
    stored.unlink()
    if damage == "altered":
        stored.write_bytes(b"synthetic damaged photo")
    elif damage == "symlink":
        # Even a link to byte-identical data must never become a capability.
        stored.symlink_to(target)

    for key in ("artificial-upload-key-0001", "artificial-upload-key-0002"):
        replay = _post(api, child["id"], day, key)
        assert replay.status_code == 409
        assert "nicht verfügbar" in replay.json()["detail"]
        assert str(target) not in replay.text and filename not in replay.text

    fresh = _post(api, child["id"], day, "artificial-upload-key-0003")
    assert fresh.status_code == 201
    assert fresh.json()["id"] != first.json()["id"]
    assert not fresh.json().get("already_saved", False)
    repeated = _post(api, child["id"], day, "artificial-upload-key-0004")
    assert repeated.status_code == 201
    assert repeated.json()["id"] == fresh.json()["id"]
    assert repeated.json()["already_saved"] is True
    with DB() as db:
        original = db.get(Material, first.json()["id"])
        replacement = db.get(Material, fresh.json()["id"])
        assert original.image_digest == replacement.image_digest == expected_digest
        assert original.path == filename and replacement.path != filename
        assert db.get(MaterialUploadAlias, (child["id"], "artificial-upload-key-0003")) is None
    assert target.read_bytes() == target_bytes


def test_identical_day_upload_with_new_key_reuses_original_and_replays(api, household):
    allow_synthetic_test_transport()
    _, child = household
    day = _day(api, child["id"])
    with DB() as db:
        initial_revision = db.get(SchoolDay, day).revision
    first = _post(api, child["id"], day, "artificial-upload-key-0001")
    second = _post(api, child["id"], day, "artificial-upload-key-0002")
    assert first.status_code == second.status_code == 201
    assert second.json()["id"] == first.json()["id"]
    assert second.json()["already_saved"] is True
    wrong_context = api.post(f"/api/children/{child['id']}/materials",
                             headers={"Idempotency-Key": "artificial-upload-key-0002"},
                             files={"file": ("artificial.jpg", image_bytes(), "image/jpeg")})
    assert wrong_context.status_code == 409
    with DB() as db:
        assert db.scalar(select(func.count()).select_from(Material)) == 1
        assert db.scalar(select(func.count()).select_from(MaterialUploadAlias)) == 1
        assert db.scalar(select(func.count()).select_from(Job)) == 0
        assert db.get(SchoolDay, day).revision == initial_revision + 1
    assert api.put(f"/api/school-days/{day}/stage", json={"stage": "review"}).status_code == 200
    replay = _post(api, child["id"], day, "artificial-upload-key-0002")
    assert replay.status_code == 201 and replay.json()["id"] == first.json()["id"]
    new_key = _post(api, child["id"], day, "artificial-upload-key-0003")
    assert new_key.status_code == 409  # A new upload still respects the day's stage.
    different = io.BytesIO()
    Image.new("RGB", (80, 60), "black").save(different, "JPEG")
    assert _post(api, child["id"], day, "artificial-upload-key-0002", different.getvalue()).status_code == 409


def test_only_exact_same_school_day_photo_is_reused(api, household):
    allow_synthetic_test_transport()
    _, child = household
    day = _day(api, child["id"])
    first = _post(api, child["id"], day, "artificial-upload-key-0001")
    different = io.BytesIO()
    Image.new("RGB", (80, 60), "black").save(different, "JPEG")
    second = _post(api, child["id"], day, "artificial-upload-key-0002", different.getvalue())
    standalone = api.post(f"/api/children/{child['id']}/materials",
                          headers={"Idempotency-Key": "artificial-upload-key-0003"},
                          files={"file": ("artificial.jpg", image_bytes(), "image/jpeg")})
    assert [first.status_code, second.status_code, standalone.status_code] == [201, 201, 201]
    assert len({first.json()["id"], second.json()["id"], standalone.json()["id"]}) == 3


def test_identical_photo_on_a_new_school_day_is_a_separate_page(api, household):
    allow_synthetic_test_transport()
    _, child = household
    previous_day = _day(api, child["id"])
    first = _post(api, child["id"], previous_day, "artificial-previous-day-0001")
    assert first.status_code == 201
    with DB.begin() as db:
        previous = db.get(SchoolDay, previous_day)
        previous.school_date = (date.fromisoformat(previous.school_date) - timedelta(days=1)).isoformat()
    today = _day(api, child["id"])
    second = _post(api, child["id"], today, "artificial-current-day-0002")
    assert second.status_code == 201
    assert second.json()["id"] != first.json()["id"]
    assert not second.json().get("already_saved", False)


def test_old_clients_without_a_replay_key_keep_explicit_duplicate_warning(api, household):
    allow_synthetic_test_transport()
    _, child = household
    day = _day(api, child["id"])
    first = _post(api, child["id"], day, "artificial-upload-key-0001")
    second = api.post(f"/api/children/{child['id']}/materials?school_day_id={day}",
                      files={"file": ("artificial.jpg", image_bytes(), "image/jpeg")})
    assert first.status_code == second.status_code == 201
    assert first.json()["id"] != second.json()["id"]
    assert any("identisches Foto" in item for item in second.json()["quality_warnings"])


def test_duplicate_photo_is_submitted_once_for_processing(api, household):
    allow_synthetic_test_transport()
    _, child = household
    day = _day(api, child["id"])
    first = _post(api, child["id"], day, "artificial-upload-key-0001")
    second = _post(api, child["id"], day, "artificial-upload-key-0002")
    assert first.status_code == second.status_code == 201
    submitted = api.post(f"/api/school-days/{day}/prepare", headers={"Idempotency-Key": "artificial-submit-0001"})
    assert submitted.status_code == 202, submitted.text
    with DB() as db:
        state = db.get(SchoolDay, day).preparation
        assert len(state["sources"]) == 1
        assert state["sources"][0]["id"] == first.json()["id"]
        assert db.scalar(select(func.count()).select_from(Material).where(Material.school_day_id == day)) == 1


def test_simultaneous_same_image_with_different_keys_is_one_page(api, household, monkeypatch):
    allow_synthetic_test_transport()
    _, child = household
    day = _day(api, child["id"])
    monkeypatch.setattr(main, "_PHOTO_REQUEST_SLOT", threading.BoundedSemaphore(2))
    monkeypatch.setattr(materials, "_SYNC_PHOTO_SLOT", threading.BoundedSemaphore(2))
    normalizer = materials.normalize_photo
    barrier = threading.Barrier(2)

    def synchronized(raw):
        result = normalizer(raw)
        barrier.wait(timeout=30)
        return result

    monkeypatch.setattr(materials, "normalize_photo", synchronized)
    headers = dict(api.headers)

    def upload(number):
        with TestClient(main.app, headers=headers) as client:
            return _post(client, child["id"], day, f"artificial-concurrent-key-{number:04d}")

    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(upload, (1, 2)))
    assert [r.status_code for r in responses] == [201, 201], [r.text for r in responses]
    assert responses[0].json()["id"] == responses[1].json()["id"]
    with DB() as db:
        assert db.scalar(select(func.count()).select_from(Material).where(Material.child_id == child["id"])) == 1
        assert db.scalar(select(func.count()).select_from(MaterialUploadAlias).where(
            MaterialUploadAlias.child_id == child["id"])) == 1


def test_aliases_are_child_bound_exported_and_removed_with_the_photo(api, household):
    allow_synthetic_test_transport()
    parent, child = household
    with DB.begin() as db:
        db.get(Family, parent["families"][0]["id"]).child_limit = 3
    sibling = create_child(api, parent, username="artificial-sibling")
    first_day = _day(api, child["id"])
    other_day = _day(api, sibling["id"])
    first = _post(api, child["id"], first_day, "artificial-upload-key-0001")
    alias = _post(api, child["id"], first_day, "artificial-upload-key-0002")
    other = _post(api, sibling["id"], other_day, "artificial-upload-key-0002")
    assert first.status_code == alias.status_code == other.status_code == 201
    assert first.json()["id"] == alias.json()["id"] != other.json()["id"]
    exported = api.get(f"/api/children/{child['id']}/export?include_photos=false")
    assert exported.status_code == 200
    with zipfile.ZipFile(io.BytesIO(exported.content)) as archive:
        data = json.loads(archive.read("child.json"))
    assert len(data["material_upload_aliases"]) == 1
    assert data["material_upload_aliases"][0]["material_id"] == first.json()["id"]
    removed = api.delete(f"/api/school-days/{first_day}/pages/{first.json()['id']}")
    assert removed.status_code == 200, removed.text
    with DB() as db:
        assert db.get(MaterialUploadAlias, (child["id"], "artificial-upload-key-0002")) is None
        assert db.get(Material, other.json()["id"]) is not None
    replacement = _post(api, child["id"], first_day, "artificial-upload-key-0002")
    assert replacement.status_code == 201
    assert replacement.json()["id"] != first.json()["id"]


def test_deleted_photo_alias_does_not_return_from_an_older_backup(api, household):
    """A verified erasure journal removes replay aliases with their source."""
    allow_synthetic_test_transport()
    _, child = household
    day = _day(api, child["id"])
    first = _post(api, child["id"], day, "artificial-restore-key-0001")
    alias = _post(api, child["id"], day, "artificial-restore-key-0002")
    assert first.status_code == alias.status_code == 201
    material_id = first.json()["id"]
    before_deletion = snapshot()
    assert api.delete(f"/api/school-days/{day}/pages/{material_id}").status_code == 200
    records = records_for({material_id})
    assert any(record["scope"] == "material" for record in records)

    def check(db):
        assert db.get(Material, material_id) is None
        assert db.get(MaterialUploadAlias, (child["id"], "artificial-restore-key-0002")) is None
        assert db.get(SchoolDay, day) is not None

    restore(before_deletion, records, check)
