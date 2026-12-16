"""Notebook actions use artificial uploads only; no real providers or children."""

import io
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from conftest import HEADERS, create_child
from fastapi.testclient import TestClient
from PIL import Image
from schulpilot import material_actions, materials
from schulpilot.config import settings
from schulpilot.db import (
    DB,
    Attempt,
    Job,
    LearningUnit,
    Material,
    Membership,
    ProviderConfig,
    Session,
    UnitSource,
    Usage,
    User,
    now,
)
from schulpilot.main import app
from schulpilot.providers import ProviderError
from schulpilot.security import crypt, password_hash
from schulpilot.synthetic import sample_unit
from sqlalchemy import func, select


def photo(api, child, *, title="Künstliche Seite", subject="Mathematik", confirmed=True):
    image = io.BytesIO()
    Image.new("RGB", (600, 800), "white").save(image, "JPEG")
    object.__setattr__(settings, "real_data_approved", True)
    object.__setattr__(settings, "privacy_evidence", "Isolated synthetic notebook action test")
    response = api.post(
        f"/api/children/{child['id']}/materials", files={"file": ("synthetic.jpg", image.getvalue(), "image/jpeg")}
    )
    assert response.status_code == 201, response.text
    material_id = response.json()["id"]
    with DB.begin() as db:
        material = db.get(Material, material_id)
        material.title, material.subject, material.topic = title, subject, "Künstlicher Unterrichtsstoff"
        material.status, material.confirmed = ("confirmed", True) if confirmed else ("review", False)
        path = settings.data_dir / "uploads" / material.path
    return material_id, path


def kid():
    client = TestClient(app, headers=HEADERS)
    response = client.post("/api/auth/login", json={"username": "test-child", "password": "secure-child-pass-123"})
    assert response.status_code == 200
    client.headers["Authorization"] = "Bearer " + response.json()["token"]
    return client


def preview(client, child, **selection):
    response = client.post(f"/api/children/{child['id']}/materials/delete-preview", json=selection)
    assert response.status_code == 200, response.text
    return response.json()


def confirm_delete(client, child, token):
    return client.post(f"/api/children/{child['id']}/materials/bulk-delete", json={"selection_token": token, "delete_linked_units": True})


def saved_round(child, material_id):
    with DB.begin() as db:
        unit = LearningUnit(
            child_id=child["id"],
            material_id=material_id,
            status="completed",
            completed=int(now()),
            synthetic=True,
            provider="synthetic",
            **sample_unit(),
        )
        db.add(unit)
        db.flush()
        db.add(UnitSource(unit_id=unit.id, material_id=material_id, revision=1))
        attempt = Attempt(
            unit_id=unit.id,
            question_id=unit.questions[0]["id"],
            answer="synthetic stored answer",
            outcome="correct",
            assisted=False,
        )
        db.add(attempt)
        db.flush()
        return unit.id, attempt.id


def test_child_cannot_delete_confirmed_photo_or_answers_but_parent_can(api, household):
    _, child = household
    mid, path = photo(api, child)
    unit_id, attempt_id = saved_round(child, mid)
    with kid() as client:
        assert client.delete(f"/api/materials/{mid}").status_code == 409
        assert client.post(f"/api/children/{child['id']}/materials/delete-preview", json={"ids": [mid]}).status_code == 409
        assert client.get(f"/api/materials/{mid}/image").status_code == 200
    with DB() as db:
        assert db.get(Material, mid) and db.get(LearningUnit, unit_id) and db.get(Attempt, attempt_id)
    data = preview(api, child, ids=[mid])
    assert data['unit_count'] == 1 and data['answer_count'] == 1
    assert confirm_delete(api, child, data['selection_token']).status_code == 200
    assert not path.exists()
    with DB() as db:
        assert db.get(Material, mid) is None
        assert db.get(LearningUnit, unit_id) is None
        assert db.get(Attempt, attempt_id) is None
        assert not list(db.scalars(select(UnitSource).where(UnitSource.unit_id == unit_id)))


def test_bulk_all_matching_spans_pages_and_filters_without_inference(api, household):
    _, child = household
    selected = [photo(api, child, title=f"Mathe {i}", confirmed=False)[0] for i in range(24)]
    keep, _ = photo(api, child, subject="Englisch")
    with kid() as client:
        before = client.get(f"/api/children/{child['id']}/materials?page_size=20").json()
        assert before["pages"] == 2
        data = preview(client, child, all_matching=True, filters={"subject": "Mathematik", "status": "review"})
        assert data["count"] == 24 and len(data["sample"]) == 5
        assert confirm_delete(client, child, data["selection_token"]).json() == {"deleted_count": 24}
        assert confirm_delete(client, child, data["selection_token"]).status_code == 409
    with DB() as db:
        assert list(db.scalars(select(Material.id))) == [keep]
        assert db.scalar(select(func.count()).select_from(Job)) == 0
        assert db.scalar(select(func.count()).select_from(Usage)) == 0
        assert not list(db.scalars(select(Material).where(Material.id.in_(selected))))


def test_child_bulk_rejects_mixed_and_unconfirmed_linked_sources_atomically(api, household):
    _, child = household
    protected, _ = photo(api, child)
    unconfirmed, _ = photo(api, child, confirmed=False)
    linked, _ = photo(api, child, confirmed=False)
    unit, attempt = saved_round(child, linked)
    with kid() as client:
        endpoint = f"/api/children/{child['id']}/materials/delete-preview"
        for selection in ({"ids": [protected, unconfirmed]}, {"ids": [linked]},
                          {"all_matching": True, "filters": {"subject": "Mathematik"}}):
            assert client.post(endpoint, json=selection).status_code == 409
        assert client.delete(f"/api/materials/{protected}").status_code == 409
        assert client.delete(f"/api/materials/{linked}").status_code == 409
    with DB() as db:
        assert all(db.get(Material, mid) for mid in (protected, unconfirmed, linked))
        assert db.get(LearningUnit, unit) and db.get(Attempt, attempt)


@pytest.mark.parametrize("reference", ["day_stage", "assignment_direct", "assignment_source", "bad_assignment_source"])
def test_child_rejects_protected_day_and_assignment_sources_on_all_routes(api, household, reference):
    from schulpilot.db import Assignment, SchoolDay

    _, child = household
    mid, path = photo(api, child, confirmed=False)
    with DB.begin() as db:
        if reference == "day_stage":
            day = SchoolDay(child_id=child["id"], school_date="2026-11-02", stage="ready")
            db.add(day)
            db.flush()
            db.get(Material, mid).school_day_id = day.id
        else:
            db.add(Assignment(child_id=child["id"], kind="parent", subject="Mathematik", topic="Beispiel",
                              material_id=mid if reference == "assignment_direct" else None,
                              source_revisions=([{"id": mid, "revision": 1}] if reference == "assignment_source"
                                                else ["invalid"] if reference == "bad_assignment_source" else [])))
    with kid() as client:
        endpoint = f"/api/children/{child['id']}/materials/delete-preview"
        assert client.post(endpoint, json={"ids": [mid]}).status_code == 409
        assert client.post(endpoint, json={"all_matching": True}).status_code == 409
        assert client.delete(f"/api/materials/{mid}").status_code == 409
    assert path.exists()
    # The parent can still explicitly acknowledge and delete the source.
    if reference != "bad_assignment_source":
        data = preview(api, child, ids=[mid])
        assert confirm_delete(api, child, data["selection_token"]).status_code == 200


@pytest.mark.parametrize("change", ["confirmation", "learning"])
def test_child_delete_preview_rejects_later_confirmation_or_learning(api, household, change):
    _, child = household
    mid, _ = photo(api, child, confirmed=False)
    with kid() as client:
        data = preview(client, child, ids=[mid])
        if change == "confirmation":
            with DB.begin() as db:
                db.get(Material, mid).confirmed = True
        else:
            unit, attempt = saved_round(child, mid)
        assert confirm_delete(client, child, data['selection_token']).status_code == 409
    with DB() as db:
        assert db.get(Material, mid)
        if change == "learning":
            assert db.get(LearningUnit, unit) and db.get(Attempt, attempt)


@pytest.mark.parametrize("change", ["confirmation", "direct_unit", "unit_source", "day_stage", "assignment"])
def test_child_delete_rechecks_after_concurrent_change_under_child_lock(api, household, monkeypatch, change):
    from threading import Event

    from schulpilot.db import Assignment, Child, SchoolDay, engine
    from sqlalchemy import update

    if engine.dialect.name != "postgresql":
        pytest.skip("Requires genuine PostgreSQL row locks")
    _, child = household
    mid, path = photo(api, child, confirmed=False)
    if change == "day_stage":
        with DB.begin() as db:
            day = SchoolDay(child_id=child["id"], school_date="2026-11-02", stage="review")
            db.add(day)
            db.flush()
            day_id = day.id
            db.get(Material, mid).school_day_id = day_id
    reached = Event()
    original = material_actions.lock_units

    def before_child(db, child_id, ids):
        result = original(db, child_id, ids)
        reached.set()
        return result

    monkeypatch.setattr(material_actions, "lock_units", before_child)
    with kid() as client:
        data = preview(client, child, ids=[mid])
        headers = {**HEADERS, "Authorization": client.headers["Authorization"]}

        def remove():
            with TestClient(app, headers=headers) as concurrent:
                return confirm_delete(concurrent, child, data["selection_token"])

        with ThreadPoolExecutor(max_workers=1) as pool:
            with DB.begin() as locker:
                locker.execute(update(Child).where(Child.id == child["id"]).values(grade=Child.grade))
                if change == "confirmation":
                    locker.get(Material, mid).confirmed = True
                elif change == "day_stage":
                    locker.get(SchoolDay, day_id).stage = "ready"
                elif change == "assignment":
                    locker.add(Assignment(child_id=child["id"], kind="parent", subject="Mathematik",
                                          topic="Beispiel", source_revisions=[{"id": mid, "revision": 1}]))
                else:
                    unit = LearningUnit(child_id=child["id"], material_id=mid if change == "direct_unit" else None,
                                        status="completed", synthetic=True, provider="synthetic", **sample_unit())
                    locker.add(unit)
                    locker.flush()
                    if change == "unit_source":
                        locker.add(UnitSource(unit_id=unit.id, material_id=mid, revision=1))
                    attempt = Attempt(unit_id=unit.id, question_id=unit.questions[0]["id"],
                                      answer="synthetic", outcome="correct", assisted=False)
                    locker.add(attempt)
                    locker.flush()
                    unit_id, attempt_id = unit.id, attempt.id
                pending = pool.submit(remove)
                assert reached.wait(5)
            response = pending.result(10)
        assert response.status_code == 409, response.text
    assert path.exists()
    with DB() as db:
        assert db.get(Material, mid)
        if change in ("direct_unit", "unit_source"):
            assert db.get(LearningUnit, unit_id) and db.get(Attempt, attempt_id)


@pytest.mark.parametrize("change", ["confirmation", "unit_source", "day_stage", "assignment", "day_assignment", "session", "day_session"])
def test_child_direct_delete_rechecks_after_concurrent_change(api, household, monkeypatch, change):
    from threading import Event

    from schulpilot import school_day
    from schulpilot.db import Assignment, Child, SchoolDay, engine
    from sqlalchemy import update

    if engine.dialect.name != "postgresql":
        pytest.skip("Requires genuine PostgreSQL row locks")
    _, child = household
    mid, path = photo(api, child, confirmed=False)
    is_day = change in ("day_stage", "day_assignment", "day_session")
    if is_day:
        with DB.begin() as db:
            day = SchoolDay(child_id=child["id"], school_date="2026-11-02", stage="review")
            db.add(day)
            db.flush()
            day_id = day.id
            db.get(Material, mid).school_day_id = day_id
    reached = Event()
    target = school_day if is_day else materials
    original = target.lock_material_units

    def before_child(db, child_id, material_id):
        result = original(db, child_id, material_id)
        reached.set()
        return result

    monkeypatch.setattr(target, "lock_material_units", before_child)
    with kid() as client:
        headers = {**HEADERS, "Authorization": client.headers["Authorization"]}
        with DB() as db:
            user_id = db.scalar(select(User.id).where(User.username == "test-child"))
            session_id = db.scalar(select(Session.id).where(Session.user_id == user_id, Session.revoked.is_(False)))

        def remove():
            with TestClient(app, headers=headers) as concurrent:
                return concurrent.delete(f"/api/materials/{mid}")

        with ThreadPoolExecutor(max_workers=1) as pool:
            with DB.begin() as locker:
                locker.execute(update(Child).where(Child.id == child["id"]).values(grade=Child.grade))
                if change == "confirmation":
                    locker.get(Material, mid).confirmed = True
                elif change == "day_stage":
                    locker.get(SchoolDay, day_id).stage = "ready"
                elif change in ("assignment", "day_assignment"):
                    locker.add(Assignment(child_id=child["id"], kind="parent", subject="Mathematik",
                                          topic="Beispiel", source_revisions=[{"id": mid, "revision": 1}]))
                elif change in ("session", "day_session"):
                    locker.get(Session, session_id).revoked = True
                else:
                    unit = LearningUnit(child_id=child["id"], material_id=None, status="completed",
                                        synthetic=True, provider="synthetic", **sample_unit())
                    locker.add(unit)
                    locker.flush()
                    locker.add(UnitSource(unit_id=unit.id, material_id=mid, revision=1))
                    attempt = Attempt(unit_id=unit.id, question_id=unit.questions[0]["id"],
                                      answer="synthetic", outcome="correct", assisted=False)
                    locker.add(attempt)
                    locker.flush()
                    unit_id, attempt_id = unit.id, attempt.id
                pending = pool.submit(remove)
                assert reached.wait(5)
            response = pending.result(10)
        assert response.status_code == (401 if change in ("session", "day_session") else 409), response.text
    assert path.exists()
    with DB() as db:
        assert db.get(Material, mid)
        if change == "unit_source":
            assert db.get(LearningUnit, unit_id) and db.get(Attempt, attempt_id)


@pytest.mark.parametrize("change", ["view", "removed"])
def test_parent_direct_delete_rechecks_membership_after_child_lock(api, household, monkeypatch, change):
    from threading import Event

    from schulpilot.db import Child, engine
    from sqlalchemy import update

    if engine.dialect.name != "postgresql":
        pytest.skip("Requires genuine PostgreSQL row locks")
    parent, child = household
    mid, path = photo(api, child)
    reached = Event()
    original = materials.lock_material_units

    def before_child(db, child_id, material_id):
        result = original(db, child_id, material_id)
        reached.set()
        return result

    monkeypatch.setattr(materials, "lock_material_units", before_child)
    headers = {**HEADERS, "Authorization": api.headers["Authorization"]}

    def remove():
        with TestClient(app, headers=headers) as concurrent:
            return concurrent.delete(f"/api/materials/{mid}")

    with ThreadPoolExecutor(max_workers=1) as pool:
        with DB.begin() as locker:
            locker.execute(update(Child).where(Child.id == child["id"]).values(grade=Child.grade))
            membership = locker.scalar(select(Membership).where(Membership.user_id == parent["id"],
                Membership.family_id == parent["families"][0]["id"]))
            if change == "view":
                membership.permission = "view"
            else:
                locker.delete(membership)
            pending = pool.submit(remove)
            assert reached.wait(5)
        response = pending.result(10)
    assert response.status_code in (403, 404), response.text
    assert path.exists()
    with DB() as db:
        assert db.get(Material, mid)


@pytest.mark.parametrize("change", ["revision", "new_match", "delete", "confirmation"])
def test_bulk_rejects_changed_snapshot_without_partial_deletion(api, household, change):
    _, child = household
    mids = [photo(api, child)[0] for _ in range(2)]
    data = preview(api, child, all_matching=True, filters={"subject": "Mathematik"})
    with DB.begin() as db:
        if change == "revision":
            db.get(Material, mids[0]).revision += 1
        elif change == "confirmation":
            db.get(Material, mids[0]).confirmed = False
        elif change == "delete":
            db.delete(db.get(Material, mids[0]))
    if change == "new_match":
        photo(api, child)
    response = confirm_delete(api, child, data["selection_token"])
    assert response.status_code == 409, response.text
    with DB() as db:
        assert db.get(Material, mids[1]) is not None


def test_bulk_token_scope_expiry_tampering_and_cross_child(api, household):
    owner, child = household
    mid, _ = photo(api, child)
    sibling = create_child(api, owner, "synthetic-sibling")
    data = preview(api, child, ids=[mid])
    with kid() as client:
        assert confirm_delete(client, child, data["selection_token"]).status_code == 409
        assert (
            client.post(f"/api/children/{child['id']}/materials/delete-preview", json={"ids": ["f" * 32]}).status_code
            == 404
        )
    assert confirm_delete(api, sibling, data["selection_token"]).status_code == 409
    assert confirm_delete(api, child, data["selection_token"][:-4] + "AAAA").status_code == 409
    plain = crypt().decrypt(data["selection_token"].encode())
    expired = crypt().encrypt_at_time(plain, int(time.time()) - 601).decode()
    assert confirm_delete(api, child, expired).status_code == 409
    with DB() as db:
        assert db.get(Material, mid)


def test_bulk_child_cannot_select_sibling_and_view_parent_admin_blocked(api, household):
    owner, child = household
    mid, _ = photo(api, child)
    sibling = create_child(api, owner, "synthetic-sibling")
    other, _ = photo(api, sibling)
    with kid() as client:
        assert (
            client.post(f"/api/children/{child['id']}/materials/delete-preview", json={"ids": [mid, other]}).status_code
            == 404
        )
        assert (
            client.post(
                f"/api/children/{sibling['id']}/materials/delete-preview", json={"all_matching": True}
            ).status_code
            == 404
        )
    with DB.begin() as db:
        for role in ("parent", "admin"):
            user = User(
                username="synthetic-" + role,
                display_name="Artificial",
                role=role,
                verified=True,
                password_hash=password_hash("synthetic-secure-password"),
            )
            db.add(user)
            db.flush()
            if role == "parent":
                db.add(Membership(user_id=user.id, family_id=owner["families"][0]["id"], permission="view"))
    for role in ("parent", "admin"):
        with TestClient(app, headers=HEADERS) as client:
            response = client.post(
                "/api/auth/login", json={"username": "synthetic-" + role, "password": "synthetic-secure-password"}
            )
            assert response.status_code == 200, response.text
            client.headers["Authorization"] = "Bearer " + response.json()["token"]
            assert (
                client.post(f"/api/children/{child['id']}/materials/delete-preview", json={"ids": [mid]}).status_code
                == 403
            )
            assert client.delete(f"/api/materials/{mid}").status_code == 403
            assert (
                client.post(
                    f"/api/materials/{mid}/reprocess",
                    json={"revision": 1},
                    headers={"Idempotency-Key": "notebook-permission"},
                ).status_code
                == 403
            )


@pytest.mark.parametrize("status", ["queued", "running"])
def test_bulk_blocks_processing_including_after_preview(api, household, status):
    _, child = household
    mid, path = photo(api, child)
    data = preview(api, child, ids=[mid])
    with DB.begin() as db:
        db.add(
            Job(
                child_id=child["id"],
                kind="extract",
                status=status,
                payload={"material_id": mid},
                idempotency="pending-synthetic",
            )
        )
    assert confirm_delete(api, child, data["selection_token"]).status_code == 409
    assert api.delete(f"/api/materials/{mid}").status_code == 409
    assert path.exists()


def allow_reserved(monkeypatch):
    def reserve(db, family, child_id, job_id, kind, **kwargs):
        config = db.get(ProviderConfig, 1)
        db.add(
            Usage(
                family_id=family.id,
                child_id=child_id,
                job_id=job_id,
                function=kind,
                provider=config.provider,
                model=config.model,
                config_revision=config.revision,
                # Match the route bound to the reserved OCR job. Publication
                # deliberately rejects a receipt for another reservation.
                reserved_micros=config.reserve_micros,
                bucket_ids=[],
                input_tokens=0,
                output_tokens=0,
                cost_micros=None,
            )
        )

    monkeypatch.setattr(materials, "reserve", reserve)
    monkeypatch.setattr("schulpilot.providers.external_allowed", lambda *args, **kwargs: None)


def test_reprocess_copies_photo_once_and_keeps_original_unit_answers(api, household, monkeypatch):
    _, child = household
    mid, path = photo(api, child)
    unit_id, attempt_id = saved_round(child, mid)
    allow_reserved(monkeypatch)
    with kid() as client:
        headers = {"Idempotency-Key": "synthetic-reprocess-one"}
        response = client.post(f"/api/materials/{mid}/reprocess", json={"revision": 1}, headers=headers)
        assert response.status_code == 202, response.text
        data = response.json()
        assert data["material_id"] != mid
        assert client.post(f"/api/materials/{mid}/reprocess", json={"revision": 1}, headers=headers).json() == data
        assert client.post(f"/api/materials/{mid}/reprocess", json={"revision": 2}, headers=headers).status_code == 409
        fresh = client.get(f"/api/materials/{data['material_id']}").json()
        assert fresh["confirmed"] is False and fresh["status"] == "uploaded" and fresh["has_image"]
        assert fresh["processing_job"]["id"] == data["id"]
        assert fresh["processing_job"]["status"] == "queued"
        own_job = client.get(f"/api/jobs/{data['id']}").json()
        assert own_job["material_id"] == data["material_id"] and own_job["material_id"] != mid
    with DB() as db:
        old, new = db.get(Material, mid), db.get(Material, data["material_id"])
        assert old.confirmed and old.revision == 1
        assert old.path != new.path
        assert path.read_bytes() == (settings.data_dir / "uploads" / new.path).read_bytes()
        assert (settings.data_dir / "uploads" / new.path).stat().st_mode & 0o777 == 0o600
        assert db.get(Attempt, attempt_id).answer == "synthetic stored answer"
        assert db.get(LearningUnit, unit_id).material_id == mid
        assert db.scalar(select(func.count()).select_from(Job)) == 1
        assert db.scalar(select(func.count()).select_from(Usage)) == 1
        material_actions.validate_reprocess_job(db, db.get(Job, data["id"]))


@pytest.mark.parametrize("change", ["none", "edited", "linked"])
def test_reprocess_unconfirmed_day_page_in_place_preserves_batch_and_checks_concurrent_edits(
    api, household, monkeypatch, change
):
    from schulpilot import worker
    from schulpilot.db import SchoolDay
    from schulpilot.providers import Result

    _, child = household
    mid, path = photo(api, child, confirmed=False)
    with DB.begin() as db:
        day = SchoolDay(child_id=child["id"], school_date="2026-11-02")
        db.add(day)
        db.flush()
        day_id = day.id
        source = db.get(Material, mid)
        source.school_day_id, source.page_number, source.content = day_id, 2, "Alte künstliche Abschrift."
    allow_reserved(monkeypatch)
    headers = {"Idempotency-Key": "synthetic-day-reprocess-01"}
    response = api.post(f"/api/materials/{mid}/reprocess", json={"revision": 1}, headers=headers)
    assert response.status_code == 202, response.text
    result = response.json()
    assert result["material_id"] == mid
    assert api.post(f"/api/materials/{mid}/reprocess", json={"revision": 1}, headers=headers).json() == result
    with DB.begin() as db:
        job = db.get(Job, result["id"])
        assert job.payload["reprocess_guard"]["in_place"] is True
        job.status, job.started = "running", int(now())

    def transport(*args, **kwargs):
        if change == "edited":
            with DB.begin() as db:
                db.get(Material, mid).content = "Zwischenzeitlich geänderter künstlicher Text."
        elif change == "linked":
            saved_round(child, mid)
        return Result({"legibility": "readable", "subject": "Mathematik", "topic": "Brüche kürzen",
            "content": "Neue künstliche Abschrift.", "uncertainties": [], "homework": [], "source_blocks": []},
            30, 12, 9, cost_source="reported")

    monkeypatch.setattr(worker, "request_provider", transport)
    worker.process(result["id"])
    with DB() as db:
        source, job = db.get(Material, mid), db.get(Job, result["id"])
        assert db.scalar(select(func.count()).select_from(Material)) == 1
        assert source.school_day_id == day_id and source.page_number == 2 and not source.confirmed
        assert source.path == path.name
        expected = {"none": "Neue künstliche Abschrift.", "edited": "Zwischenzeitlich geänderter künstlicher Text.",
                    "linked": "Alte künstliche Abschrift."}[change]
        assert source.content == expected
        assert job.status == ("completed" if change == "none" else "failed")
        assert db.scalar(select(func.count()).select_from(Usage)) == 1


@pytest.mark.parametrize("invalid", ["revision", "missing_photo", "synthetic"])
def test_reprocess_rejects_invalid_photo_without_job(api, household, invalid):
    _, child = household
    mid, path = photo(api, child)
    with DB.begin() as db:
        row = db.get(Material, mid)
        if invalid == "revision":
            row.revision = 2
        if invalid == "synthetic":
            row.synthetic = True
    if invalid == "missing_photo":
        path.unlink()
    response = api.post(
        f"/api/materials/{mid}/reprocess", json={"revision": 1}, headers={"Idempotency-Key": "synthetic-invalid"}
    )
    assert response.status_code == 409
    with DB() as db:
        assert db.scalar(select(func.count()).select_from(Job)) == 0
        assert db.scalar(select(func.count()).select_from(Material)) == 1


def test_reprocess_reservation_failure_rolls_back_new_source_and_file(api, household, monkeypatch):
    _, child = household
    mid, path = photo(api, child)
    existing_files = set(path.parent.glob("*.jpg"))
    monkeypatch.setattr(
        materials, "reserve", lambda *args, **kwargs: (_ for _ in ()).throw(ProviderError("synthetic quota failure"))
    )
    response = api.post(
        f"/api/materials/{mid}/reprocess", json={"revision": 1}, headers={"Idempotency-Key": "synthetic-quota"}
    )
    assert response.status_code == 503
    with DB() as db:
        assert db.scalar(select(func.count()).select_from(Job)) == 0
        assert db.scalar(select(func.count()).select_from(Material)) == 1
    assert set(path.parent.glob("*.jpg")) == existing_files


@pytest.mark.parametrize("change", ["source", "session", "provider", "family_permission"])
def test_reprocess_guard_rejects_revoked_authority_or_changed_source(api, household, monkeypatch, change):
    owner, child = household
    mid, _ = photo(api, child)
    allow_reserved(monkeypatch)
    response = api.post(
        f"/api/materials/{mid}/reprocess", json={"revision": 1}, headers={"Idempotency-Key": "synthetic-guard"}
    )
    assert response.status_code == 202, response.text
    with DB.begin() as db:
        job = db.get(Job, response.json()["id"])
        if change == "source":
            db.get(Material, mid).revision += 1
        elif change == "session":
            db.get(Session, job.payload["reprocess_guard"]["session_id"]).revoked = True
        elif change == "provider":
            db.get(ProviderConfig, 1).revision += 1
        elif change == "family_permission":
            db.scalar(select(Membership).where(Membership.family_id == owner["families"][0]["id"])).permission = "view"
    with DB() as db:
        with pytest.raises((ProviderError, __import__("fastapi").HTTPException)):
            material_actions.validate_reprocess_job(db, db.get(Job, response.json()["id"]))


def test_parallel_reprocess_requests_create_one_source_and_reservation(api, household, monkeypatch):
    _, child = household
    if settings.database_url.startswith("sqlite"):
        pytest.skip("PostgreSQL row-lock concurrency check")
    mid, _ = photo(api, child)
    allow_reserved(monkeypatch)

    def send():
        with TestClient(app, headers={**HEADERS, "Authorization": api.headers["Authorization"]}) as client:
            return client.post(
                f"/api/materials/{mid}/reprocess",
                json={"revision": 1},
                headers={"Idempotency-Key": "same-synthetic-reprocess"},
            )

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: send(), range(2)))
    assert [r.status_code for r in results] == [202, 202]
    assert results[0].json()["material_id"] == results[1].json()["material_id"]
    with DB() as db:
        assert db.scalar(select(func.count()).select_from(Material)) == 2
        assert db.scalar(select(func.count()).select_from(Job)) == 1
        assert db.scalar(select(func.count()).select_from(Usage)) == 1


def test_all_matching_token_stays_small_for_thousands_of_pages(api, household):
    _, child = household
    with DB.begin() as db:
        db.add_all(
            [
                Material(
                    child_id=child["id"],
                    title=f"Künstliche Notiz {index}",
                    subject="Mathematik",
                    content="Nur synthetische Daten",
                    confirmed=True,
                    status="confirmed",
                )
                for index in range(1100)
            ]
        )
    data = preview(api, child, all_matching=True)
    assert data["count"] == 1100
    assert len(data["selection_token"]) < 2000
    assert confirm_delete(api, child, data["selection_token"]).json() == {"deleted_count": 1100}


def test_bulk_filters_match_library_date_subject_status_and_search(api, household):
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from schulpilot.db import Subject

    _, child = household
    selected, _ = photo(api, child, title="Künstliche Bruchseite")
    photo(api, child, title="Künstliche Bruchseite", subject="Englisch")
    photo(api, child, title="Künstliche Bruchseite", confirmed=False)
    photo(api, child, title="Alte Bruchseite")
    with DB.begin() as db:
        subject_id = db.scalar(select(Subject.id).where(Subject.title == "Mathematik"))
        for row in db.scalars(select(Material).where(Material.subject == "Mathematik")):
            row.subject_id = subject_id
            row.created = int(
                datetime(
                    2026, 10, 19 if row.title.startswith("Künstliche") else 18, 14, tzinfo=ZoneInfo("Europe/Berlin")
                ).timestamp()
            )
    filters = {
        "q": "Künstliche Bruchseite",
        "subject_id": subject_id,
        "status": "confirmed",
        "since": "2026-10-19",
        "until": "2026-10-19",
        "sort": "oldest",
    }
    listing = api.get(f"/api/children/{child['id']}/materials", params=filters).json()
    assert [row["id"] for row in listing["items"]] == [selected]
    data = preview(api, child, all_matching=True, filters=filters)
    assert data["count"] == 1 and data["sample"][0]["id"] == selected
    assert confirm_delete(api, child, data["selection_token"]).json() == {"deleted_count": 1}
    assert api.get(f"/api/children/{child['id']}/materials").json()["total"] == 3


def test_bulk_snapshot_detects_ocr_text_update_without_revision_increment(api, household):
    _, child = household
    mid, path = photo(api, child, confirmed=False)
    data = preview(api, child, ids=[mid])
    with DB.begin() as db:
        db.get(Material, mid).content = "Eine neue künstliche Abschrift derselben OCR-Revision."
    assert confirm_delete(api, child, data["selection_token"]).status_code == 409
    assert path.exists()


def test_bulk_keeps_unit_before_child_lock_order_with_concurrent_answer(api, household):
    from threading import Event

    from schulpilot.db import Child, engine
    from sqlalchemy import update

    if engine.dialect.name != "postgresql":
        pytest.skip("Requires genuine PostgreSQL row locks")
    _, child = household
    mid, _ = photo(api, child)
    unit_id, attempt_id = saved_round(child, mid)
    data = preview(api, child, ids=[mid])
    begun = Event()

    def remove():
        with TestClient(app, headers={**HEADERS, "Authorization": api.headers["Authorization"]}) as client:
            begun.set()
            return confirm_delete(client, child, data["selection_token"])

    with ThreadPoolExecutor(max_workers=1) as pool:
        with DB.begin() as answer:
            answer.scalar(select(LearningUnit).where(LearningUnit.id == unit_id).with_for_update())
            pending = pool.submit(remove)
            assert begun.wait(5)
            # The deletion must wait for Unit, leaving Child obtainable by the
            # answer transaction. PostgreSQL's bounded timeout catches reversal.
            answer.execute(__import__("sqlalchemy").text("SET LOCAL lock_timeout = '2s'"))
            answer.execute(update(Child).where(Child.id == child["id"]).values(grade=Child.grade))
        response = pending.result(10)
    assert response.status_code == 200, response.text
    with DB() as db:
        assert db.get(Attempt, attempt_id) is None


@pytest.mark.parametrize("change", ["none", "source_after", "session_before", "provider_after"])
def test_reprocess_worker_checks_before_and_after_transport_and_keeps_billed_errors(
    api, household, monkeypatch, change
):
    from schulpilot import worker
    from schulpilot.providers import Result

    _, child = household
    mid, _ = photo(api, child)
    allow_reserved(monkeypatch)
    response = api.post(
        f"/api/materials/{mid}/reprocess", json={"revision": 1}, headers={"Idempotency-Key": "synthetic-worker"}
    )
    assert response.status_code == 202, response.text
    job_id, clone_id = response.json()["id"], response.json()["material_id"]
    with DB.begin() as db:
        job = db.get(Job, job_id)
        job.status, job.started = "running", int(now())
        if change == "session_before":
            db.get(Session, job.payload["reprocess_guard"]["session_id"]).revoked = True
    calls = []

    def transport(*args, **kwargs):
        calls.append(True)
        with DB.begin() as db:
            if change == "source_after":
                db.get(Material, mid).revision += 1
            elif change == "provider_after":
                db.get(ProviderConfig, 1).revision += 1
        return Result(
            {
                "legibility": "readable",
                "subject": "Mathematik",
                "topic": "Brüche kürzen",
                "content": "Künstlicher Stoff: Beim Kürzen teilen wir Zähler und Nenner durch dieselbe Zahl.",
                "uncertainties": [],
                "homework": [],
                "source_blocks": [],
            },
            30,
            12,
            9,
            cost_source="reported",
        )

    monkeypatch.setattr(worker, "request_provider", transport)
    worker.process(job_id)
    with DB() as db:
        job, clone = db.get(Job, job_id), db.get(Material, clone_id)
        usage = db.scalar(select(Usage).where(Usage.job_id == job_id))
        if change == "none":
            assert job.status == "completed" and clone.status == "review" and clone.content
            from schulpilot.source_lineage_models import SourceRevision

            assert job.result["material_id"] == clone_id and not clone.confirmed
            source = db.get(SourceRevision, job.result["source_snapshot_id"])
            assert source and source.material_id == clone_id and source.revision == clone.revision
            assert usage.cost_micros == 9
        else:
            assert job.status == "failed" and clone.status == "uploaded" and clone.content == ""
            assert usage.cost_micros == (0 if change == "session_before" else 9)
            if change == "session_before":
                assert usage.cost_source == "cancelled" and not calls
            assert usage.status == ("failed_not_sent" if change == "session_before" else "failed_billed")
        assert db.get(Material, mid).confirmed
    assert len(calls) == (0 if change == "session_before" else 1)


def test_fixed_fixture_in_bulk_is_never_silently_omitted_or_deleted(api, household):
    from schulpilot.fixtures import FIXTURE_ID

    _, child = household
    own, path = photo(api, child)
    fixed, fixed_path = photo(api, child)
    with DB.begin() as db:
        db.get(Material, fixed).fixture_id = FIXTURE_ID
        db.get(Material, fixed).synthetic = True
    response = api.post(f"/api/children/{child['id']}/materials/delete-preview", json={"all_matching": True})
    assert response.status_code == 409
    assert api.delete(f"/api/materials/{fixed}").status_code == 409
    assert path.exists() and fixed_path.exists()
    with DB() as db:
        assert db.get(Material, own) and db.get(Material, fixed)


def test_bulk_rechecks_session_revocation_after_waiting_for_child_lock(api, household, monkeypatch):
    from threading import Event

    from schulpilot.db import Child, engine
    from sqlalchemy import update

    if engine.dialect.name != "postgresql":
        pytest.skip("Requires genuine PostgreSQL row locks")
    _, child = household
    mid, path = photo(api, child)
    data = preview(api, child, ids=[mid])
    reached = Event()
    original = material_actions.lock_units

    def before_child(db, child_id, ids):
        result = original(db, child_id, ids)
        reached.set()
        return result

    monkeypatch.setattr(material_actions, "lock_units", before_child)

    def remove():
        with TestClient(app, headers={**HEADERS, "Authorization": api.headers["Authorization"]}) as client:
            return confirm_delete(client, child, data["selection_token"])

    payload = __import__("json").loads(crypt().decrypt(data["selection_token"].encode()))
    with ThreadPoolExecutor(max_workers=1) as pool:
        with DB.begin() as locker:
            locker.execute(update(Child).where(Child.id == child["id"]).values(grade=Child.grade))
            pending = pool.submit(remove)
            assert reached.wait(5)
            locker.get(Session, payload["session"]).revoked = True
        response = pending.result(10)
    assert response.status_code == 401, response.text
    assert path.exists()
    with DB() as db:
        assert db.get(Material, mid)


def test_job_status_binds_extract_to_its_actual_material_and_denies_sibling(api, household):
    owner, child = household
    sibling = create_child(api, owner, "synthetic-job-sibling")
    first, _ = photo(api, child)
    second, _ = photo(api, child)
    foreign, _ = photo(api, sibling)
    with DB.begin() as db:
        own = Job(
            child_id=child["id"], kind="extract", payload={"material_id": second}, idempotency="synthetic-own-status"
        )
        other = Job(
            child_id=sibling["id"],
            kind="extract",
            payload={"material_id": foreign},
            idempotency="synthetic-foreign-status",
        )
        db.add_all([own, other])
        db.flush()
        own_id, foreign_id = own.id, other.id
    with kid() as client:
        response = client.get(f"/api/jobs/{own_id}")
        assert response.status_code == 200
        assert response.json()["material_id"] == second and response.json()["material_id"] != first
        assert client.get(f"/api/jobs/{foreign_id}").status_code == 404
        assert client.get(f"/api/materials/{foreign}").status_code == 404
    with DB() as db:
        assert db.scalar(select(func.count()).select_from(Usage)) == 0


def test_extract_publication_rejects_a_mismatched_reserved_amount(monkeypatch):
    from types import SimpleNamespace

    from schulpilot import providers, worker

    config = SimpleNamespace(provider="openrouter", model="artificial", revision=3, reserve_micros=250000)
    job = SimpleNamespace(id="test-job", child_id="test-child")
    usage = SimpleNamespace(child_id=job.child_id, function="extract", provider=config.provider,
                            model=config.model, config_revision=config.revision, reserved_micros=17, route_snapshot={})

    class FakeDB:
        def get(self, *_args):
            return config

        def refresh(self, _row):
            pass

        def scalar(self, _query):
            return usage

    seen = []
    monkeypatch.setattr(worker, "job_config", lambda *_args: config)
    monkeypatch.setattr(providers, "external_allowed", lambda *_args, **_kwargs: seen.append(True))
    with pytest.raises(ProviderError, match="KI-Einstellung"):
        worker.check_extract_publication(FakeDB(), job, False)
    assert not seen
    usage.reserved_micros = config.reserve_micros
    worker.check_extract_publication(FakeDB(), job, False)
    assert seen == [True]
