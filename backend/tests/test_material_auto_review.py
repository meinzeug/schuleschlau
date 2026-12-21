"""Artificial local pixels and scripted transport only; no real child data."""

import copy
import hashlib
import json

import pytest
from conftest import HEADERS
from fastapi import HTTPException
from fastapi.testclient import TestClient
from schulpilot import material_review as review
from schulpilot.config import runtime_settings, settings
from schulpilot.db import (
    DB,
    Audit,
    Child,
    Installation,
    Job,
    Material,
    ProviderConfig,
    SchoolDay,
    Session,
    Usage,
    User,
    now,
)
from schulpilot.extraction import TranscriptionOutput
from schulpilot.main import app
from schulpilot.provider_attempts import counts
from schulpilot.providers import ProviderError, Result, request_provider
from schulpilot.school_preparation import advance_one as advance_day
from schulpilot.security import digest, encrypt
from schulpilot.source_lineage import learning_source
from schulpilot.source_lineage_models import SourceRevision
from schulpilot.worker import claim, process
from sqlalchemy import func, select, update
from test_extraction import fake_transport, transcription
from test_school_day import allow_synthetic_test_transport, image_bytes

PATH = "/api/admin/installation/material-review"


@pytest.fixture
def operator():
    with DB.begin() as db:
        user = User(
            username="synthetic-review-operator",
            display_name="Test Admin",
            role="admin",
            verified=True,
            password_hash="no-password",
        )
        db.add(user)
        db.flush()
        db.add(
            Session(
                user_id=user.id,
                token_hash=digest("synthetic-review-token"),
                device="Synthetic test",
                expires=int(now()) + 3600,
            )
        )
        identifier = user.id
    with TestClient(
        app, headers={**HEADERS, "Authorization": "Bearer synthetic-review-token", "X-Schulpilot-Account": identifier}
    ) as client:
        yield client


def mode(value="automatic"):
    with DB.begin() as db:
        item = db.get(Installation, 1)
        item.encrypted_settings = encrypt(json.dumps({"material_review_mode": value}))
        item.revision += 1


def reading(text="Ein Bruch besteht aus Zähler und Nenner.", **changes):
    return TranscriptionOutput.model_validate(
        transcription(blocks=[dict(kind="paragraph", text=text)], **changes)
    ).as_material()


@pytest.fixture
def pipeline(api, household, monkeypatch):
    allow_synthetic_test_transport()
    mode()
    calls = []
    outputs = [reading()]

    def provider(config, function, payload, image_bytes=None, *, synthetic_fixture=False):
        assert function == "extract"
        calls.append(copy.deepcopy(payload))
        out = outputs.pop(0) if len(outputs) > 1 else outputs[0]
        if isinstance(out, Exception):
            raise out
        return Result(copy.deepcopy(out), 12, 30, 17, cost_source="reported")

    monkeypatch.setattr("schulpilot.worker.request_provider", provider)
    monkeypatch.setattr(review, "request_provider", provider)
    return dict(api=api, child=household[1], parent=household[0], calls=calls, outputs=outputs)


def upload(pipeline, day=None):
    url = f"/api/children/{pipeline['child']['id']}/materials" + (f"?school_day_id={day['id']}" if day else "")
    response = pipeline["api"].post(url, files={"file": ("synthetic.jpg", image_bytes(), "image/jpeg")})
    assert response.status_code == 201, response.text
    return response.json()


def first(pipeline, page):
    response = pipeline["api"].post(
        f"/api/materials/{page['id']}/extract", headers={"Idempotency-Key": "first-" + page["id"]}
    )
    assert response.status_code == 202, response.text
    with DB() as db:
        assert claim(db) == response.json()["id"]
    process(response.json()["id"])
    with DB() as db:
        assert db.get(Job, response.json()["id"]).status == "completed"
    return response.json()["id"]


def check(pipeline):
    review.advance_one()
    with DB() as db:
        identifier = claim(db)
        assert identifier
        assert db.get(Job, identifier).payload.get(review.KEY)
    process(identifier)
    return identifier


def test_confirmed_page_reread_gets_independent_automatic_check(pipeline):
    page = upload(pipeline)
    first(pipeline, page)
    check(pipeline)
    with DB() as db:
        source = db.get(Material, page['id'])
        assert source.confirmed
        original_revision, original_content = source.revision, source.content
    headers = {'Idempotency-Key': 'synthetic-reread-with-check'}
    response = pipeline['api'].post(
        f"/api/materials/{page['id']}/reprocess", json={'revision': original_revision}, headers=headers
    )
    assert response.status_code == 202, response.text
    result = response.json()
    assert result['material_id'] != page['id']
    assert pipeline['api'].post(
        f"/api/materials/{page['id']}/reprocess", json={'revision': original_revision}, headers=headers
    ).json() == result
    with DB() as db:
        job = db.get(Job, result['id'])
        assert job.payload['auto_review_origin']['version'] == review.VERSION
        assert claim(db) == job.id
    process(result['id'])
    with DB() as db:
        assert db.get(Job, result['id']).status == 'completed'
    check(pipeline)
    with DB() as db:
        source, copy_page = db.get(Material, page['id']), db.get(Material, result['material_id'])
        assert (source.revision, source.content) == (original_revision, original_content)
        assert copy_page.confirmed
        assert review.public_status(db, copy_page)['status'] == 'checked'
    assert len(pipeline['calls']) == 4


def test_reread_automatic_check_rejects_changed_original(pipeline):
    page = upload(pipeline)
    first(pipeline, page)
    check(pipeline)
    with DB() as db:
        revision = db.get(Material, page['id']).revision
    result = pipeline['api'].post(
        f"/api/materials/{page['id']}/reprocess", json={'revision': revision},
        headers={'Idempotency-Key': 'synthetic-reread-original-changed'},
    ).json()
    with DB() as db:
        assert claim(db) == result['id']
    process(result['id'])
    with DB.begin() as db:
        db.get(Material, page['id']).revision += 1
    review.advance_one()
    with DB() as db:
        job = db.get(Job, result['id'])
        assert job.result['material_check_done'] == 'blocked'
        assert not db.get(Material, result['material_id']).confirmed
    assert len(pipeline['calls']) == 3


@pytest.mark.parametrize('change', ['source', 'session', 'policy'])
def test_reread_check_revalidates_authority_before_transport(pipeline, change):
    page = upload(pipeline)
    first(pipeline, page)
    check(pipeline)
    with DB() as db:
        revision = db.get(Material, page['id']).revision
    response = pipeline['api'].post(
        f"/api/materials/{page['id']}/reprocess", json={'revision': revision},
        headers={'Idempotency-Key': 'synthetic-reread-recheck-authority'},
    )
    assert response.status_code == 202, response.text
    result = response.json()
    with DB() as db:
        assert claim(db) == result['id']
    process(result['id'])
    review.advance_one()
    with DB.begin() as db:
        first_job = db.get(Job, result['id'])
        assert first_job.result['material_check_done'] == 'queued'
        check_job = db.scalar(select(Job).where(
            Job.child_id == first_job.child_id, Job.status == 'queued', Job.id != first_job.id
        ))
        assert check_job and check_job.payload.get(review.KEY)
        check_id = check_job.id
        if change == 'source':
            db.get(Material, page['id']).revision += 1
        elif change == 'session':
            db.get(Session, first_job.payload['reprocess_guard']['session_id']).revoked = True
        else:
            installation = db.get(Installation, 1)
            installation.encrypted_settings = encrypt(json.dumps({'material_review_mode': 'manual'}))
            installation.revision += 1
    with DB() as db:
        assert claim(db) == check_id
    process(check_id)
    with DB() as db:
        assert db.get(Job, check_id).status == 'failed'
        assert not db.get(Material, result['material_id']).confirmed
    assert len(pipeline['calls']) == 3


def test_localized_auto_conflict_preserves_only_independently_safe_content(pipeline):
    safe = dict(kind="paragraph", text="Künstliche Grundregel zum Vergleichen.",
                image_region=dict(left=20, top=20, right=400, bottom=100))
    old = dict(kind="formula", text="2 + 3 = 8", literal_role="student_work",
               image_region=dict(left=20, top=300, right=400, bottom=400))
    new = dict(kind="formula", text="2 + 3 = 5", literal_role="example",
               image_region=dict(left=20, top=300, right=400, bottom=400))
    pipeline["outputs"][:] = [
        TranscriptionOutput.model_validate(transcription(blocks=[safe, old])).as_material(),
        TranscriptionOutput.model_validate(transcription(blocks=[safe, new])).as_material(),
    ]
    page = upload(pipeline)
    first(pipeline, page)
    check(pipeline)
    with DB() as db:
        material = db.get(Material, page["id"])
        source = learning_source(db, material)
        assert source["content"] == safe["text"]
        assert len(source["exclusions"]) == 2
        assert all(item["reason"] == "reading_uncertain" for item in source["exclusions"])
        assert learning_source(None, material)["content"] == ""
        assert review.public_status(db, material)["status"] == "checked_with_gaps"
    # Missing or altered provenance must never release a previously blocked block.
    with DB.begin() as db:
        row = db.scalar(select(SourceRevision).where(SourceRevision.material_id == page["id"],
                                                     SourceRevision.cause == "auto_check_reading"))
        db.execute(update(SourceRevision).where(SourceRevision.id == row.id).values(
            receipt={**row.receipt, "job_id": "0" * 32}))
    with DB() as db:
        assert learning_source(db, db.get(Material, page["id"]))["content"] == ""


@pytest.mark.parametrize("case", ["unlocated", "independent_page_warning"])
def test_auto_conflict_never_bypasses_unlocalized_or_independent_warning(pipeline, case):
    safe = dict(kind="paragraph", text="Künstliche Grundregel.",
                image_region=dict(left=20, top=20, right=400, bottom=100))
    old = dict(kind="formula", text="2 + 3 = 8", literal_role="student_work")
    if case != "unlocated":
        old["image_region"] = dict(left=20, top=300, right=400, bottom=400)
    new = dict(kind="formula", text="2 + 3 = 5", literal_role="example",
               image_region=dict(left=20, top=300, right=400, bottom=400))
    first_reading = TranscriptionOutput.model_validate(transcription(blocks=[safe, old])).as_material()
    second_reading = TranscriptionOutput.model_validate(transcription(
        blocks=[safe, new], uncertainties=["Eine andere Stelle ist auf dem Foto unlesbar."]
        if case == "independent_page_warning" else [],
        legibility="partial" if case == "independent_page_warning" else "readable",
    )).as_material()
    pipeline["outputs"][:] = [first_reading, second_reading]
    page = upload(pipeline)
    first(pipeline, page)
    check(pipeline)
    with DB() as db:
        result = learning_source(db, db.get(Material, page["id"]))
        assert result["content"] == ""
        assert result["reading_status"] == "unresolved"


def test_policy_encrypted_admin_only_revision_cas_and_no_content(operator, api, household):
    assert runtime_settings().material_review_mode == "manual"
    assert api.get(PATH).status_code == 403
    current = operator.get(PATH).json()
    assert set(current) == {"mode", "revision"} and current["mode"] == "manual"
    body = dict(mode="automatic", expected_revision=current["revision"])
    changed = operator.put(PATH, json=body)
    assert changed.status_code == 200 and changed.json() == dict(mode="automatic", revision=current["revision"] + 1)
    assert operator.put(PATH, json=body).status_code == 409
    current = changed.json()
    assert operator.put(PATH, json=dict(mode="automatic", expected_revision=current["revision"])).json() == current
    with DB() as db:
        item = db.get(Installation, 1)
        assert "automatic" not in item.encrypted_settings
        assert runtime_settings(db).material_review_mode == "automatic"
        rows = list(db.scalars(select(Audit).where(Audit.action == "installation.material_review_update")))
        assert len(rows) == 1 and rows[0].target.endswith(":automatic")
    assert operator.put("/api/admin/installation/site", json={"material_review_mode": "manual"}).status_code == 409


@pytest.mark.parametrize(
    "body",
    [
        {"mode": "auto", "expected_revision": 1},
        {"mode": "automatic", "expected_revision": True},
        {"mode": "automatic", "expected_revision": 0},
        {"mode": "automatic", "expected_revision": 1, "child_id": "a" * 32},
    ],
)
def test_admin_policy_strict_contract(operator, body):
    assert operator.put(PATH, json=body).status_code == 422


def test_standalone_two_separate_saved_reserved_passes_and_idempotent_restart(pipeline):
    page = upload(pipeline)
    initial = first(pipeline, page)
    with DB() as db:
        assert not db.get(Material, page["id"]).confirmed
        assert db.scalar(select(func.count()).select_from(Usage)) == 1
    identifier = check(pipeline)
    with DB() as db:
        job = db.get(Job, identifier)
        m = db.get(Material, page["id"])
        assert job.status == "completed", job.error
        assert m.confirmed and m.revision == 2 and m.confirmation_digest is None
        assert review.public_status(db, m)["status"] == "checked"
        assert learning_source(db, m)["content"] == m.content
        assert len(list(db.scalars(select(Usage)))) == 2
        old = db.get(Job, initial)
        assert old.status == "completed" and old.result["material_check_done"] == "queued"
        versions = list(
            db.scalars(
                select(SourceRevision).where(SourceRevision.material_id == m.id).order_by(SourceRevision.sequence)
            )
        )
        assert [v.cause for v in versions] == ["extraction", "auto_check_reading", "auto_check"]
        for version in versions[:2]:
            assert version.receipt["factual_validation"] == "not_assessed"
            assert version.receipt["literal_checks"] == "applied_when_projecting_learning_source"
        assert versions[2].receipt["first_snapshot_id"] == versions[0].id
        assert versions[2].receipt["second_snapshot_id"] == versions[1].id
        assert versions[2].receipt["base_prompt_digest"] == hashlib.sha256(review.CHECK_SYSTEM.encode()).hexdigest()
        assert counts(db, m.child_id, "extract", [dict(id=m.id, revision=1)], 0) == (1, 1)
    review.advance_one()
    review.advance_one()
    process(identifier)
    assert len(pipeline["calls"]) == 2
    assert pipeline["calls"][0] == {
        "task": "transcribe_entire_image_verbatim",
        "reading_order": "top_to_bottom_including_every_paragraph_and_example",
    }
    assert set(pipeline["calls"][1]) == {"task", "transcription_check"}


@pytest.mark.parametrize(("second_fails", "package_cap"), [(False, False), (True, False), (False, True)])
def test_child_photo_does_not_need_parent_approval_after_two_reads(pipeline, monkeypatch, second_fails, package_cap):
    from schulpilot import worker
    from schulpilot.db import Attempt, Child, Family, LearningUnit, PrivatePilotCall, PrivatePilotGrant
    from schulpilot.private_pilot_package_plan import pending_package_plan
    from schulpilot.private_pilot_package_preflight import LockedPackageSource, _locked_submitter_is_current
    from schulpilot.private_pilot_package_source import (
        ScopedPackage,
        _read_pair_scope,
        package_binding,
        package_scope,
        package_source,
        pending_package_source,
    )
    from schulpilot.private_pilot_photo_scope import PhotoBinding, photo_binding, photo_purpose, photo_scope

    child_id = pipeline["child"]["id"]
    if second_fails:
        pipeline["outputs"][:] = [reading(), ProviderError("Artificial second read failed")]
    original = worker.request_provider
    seen = []

    def observe(config, function, payload, pixels=None, *, synthetic_fixture=False):
        assert function == "extract" and pixels
        seen.append((payload["task"], hashlib.sha256(pixels).hexdigest()))
        return original(config, function, payload, pixels, synthetic_fixture=synthetic_fixture)

    monkeypatch.setattr(worker, "request_provider", observe)
    monkeypatch.setattr(review, "request_provider", observe)
    with TestClient(app, headers=HEADERS) as kid:
        login = kid.post("/api/auth/login", json={"username": "test-child", "password": "secure-child-pass-123"})
        assert login.status_code == 200
        kid.headers["Authorization"] = "Bearer " + login.json()["token"]
        child_pipeline = {**pipeline, "api": kid}
        day = kid.post(f"/api/children/{child_id}/school-day/today")
        assert day.status_code == 201
        page = upload(child_pipeline, day.json())
        response = kid.post(f"/api/school-days/{day.json()['id']}/prepare",
                            headers={"Idempotency-Key": "child-double-reading"})
        assert response.status_code == 202
        first_id = response.json()["preparation"]["job"]["id"]
        with DB() as db:
            assert claim(db) == first_id
            first_kind = photo_purpose(db, first_id)
            assert first_kind == (db.get(Child, child_id).family_id, child_id, "notebook_first_read")
            assert photo_scope(db, first_id) is None  # ordinary test account, no private grant
            current = db.get(Material, page["id"])
            original_binding = photo_binding(db, first_id)
            assert original_binding == PhotoBinding(*first_kind, current.id, current.revision, current.image_digest)
        process(first_id)
        with DB() as db:
            material = db.get(Material, page["id"])
            assert not material.confirmed and not learning_source(db, material)["content"]
            assert len(seen) == 1
        advance_day()
        with DB() as db:
            second_id = claim(db)
            assert second_id and first_id != second_id
            assert db.get(Job, second_id).payload[review.KEY]["first_job_id"] == first_id
            assert photo_purpose(db, second_id) == (*first_kind[:2], "notebook_countercheck")
            assert photo_purpose(db, first_id) is None  # older, finished job cannot dispatch again
            assert photo_scope(db, second_id) is None
            compared = photo_binding(db, second_id)
            assert compared == PhotoBinding(*first_kind[:2], "notebook_countercheck",
                                            original_binding.material_id, original_binding.revision,
                                            original_binding.image_digest)
            assert compared.image_digest == seen[0][1]
            actual = db.get(Job, second_id)
            original_payload = actual.payload
            actual.payload = {**original_payload, review.KEY: {
                **original_payload[review.KEY], "image_digest": "0"*64,
            }}
            db.flush()
            assert photo_purpose(db, second_id) is None
            db.rollback()
        process(second_id)
        with DB() as db:
            material = db.get(Material, page["id"])
            assert [task for task, _ in seen] == [
                "transcribe_entire_image_verbatim", "independent_image_transcription_and_literal_countercheck",
            ]
            assert {digest for _, digest in seen} == {material.image_digest}
            assert material.confirmed is not second_fails and material.confirmation_digest is None
            bound = package_source(db, child_id, day.json()["id"], material.id, material.revision)
            if second_fails:
                assert bound is None
                assert pending_package_source(db, day.json()["id"]) is None
            else:
                assert bound is not None
                day_id = day.json()["id"]
                assert pending_package_source(db, day_id) == bound
                assert pending_package_source(db, "0" * 32) is None
                stored = db.get(SchoolDay, day_id)
                for changed in ({"job_id": first_id}, {"run_id": "0" * 32}, {"session_id": "0" * 32},
                                {"sources": []}, {"day_revision": stored.revision + 1}, {"phase": "package"}):
                    with db.begin_nested() as trial:
                        stored.preparation = {**stored.preparation, **changed}
                        db.flush()
                        assert pending_package_source(db, day_id) is None
                        trial.rollback()
                assert pending_package_source(db, day_id) == bound
                seed = pending_package_plan(db, bound)
                assert seed is not None
                assert seed.source == bound and seed.payload()["package_partition"] == 0
                assert pending_package_plan(db, None) is None
                with db.begin_nested() as trial:
                    stored.preparation = {**stored.preparation, "single_part_contract": False}
                    db.flush()
                    assert pending_package_plan(db, bound) is None
                    trial.rollback()
                with db.begin_nested() as trial:
                    stored.preparation = {**stored.preparation, "review_origin": {}}
                    db.flush()
                    assert pending_package_plan(db, bound) is None
                    trial.rollback()
                assert not db.scalar(select(Job.id).where(Job.child_id == child_id, Job.kind == "package"))
                assert (bound.first_job_id, bound.countercheck_job_id) == (first_id, second_id)
                assert bound.image_digest == material.image_digest
                assert package_source(db, child_id, "0" * 32, material.id, material.revision) is None
                assert package_source(db, child_id, day.json()["id"], material.id, material.revision - 1) is None
                check_job = db.get(Job, second_id)
                with db.begin_nested() as trial:
                    check_job.payload = {**check_job.payload, "preparation_id": "0" * 32}
                    db.flush()
                    assert package_source(db, child_id, day.json()["id"], material.id, material.revision) is None
                    trial.rollback()
                assert package_source(db, child_id, day.json()["id"], material.id, material.revision) == bound
                # Probe before a package job exists: the paired receipts may be
                # verified independently, without granting or changing anything.
                family_id = first_kind[0]
                assert _read_pair_scope(db, family_id, bound, current=1100) is None
                with db.begin_nested() as trial:
                    db.get(Family, family_id).commerce_required = True
                    grant = PrivatePilotGrant(
                        family_id=family_id, child_id=child_id, owner_user_id=pipeline["parent"]["id"],
                        starts=1000, ends=1200, call_limit=8, budget_micros=1000, decision_digest="a" * 64,
                    )
                    db.add(grant)
                    db.flush()
                    db.add(PrivatePilotCall(job_id=first_id, family_id=family_id, purpose="notebook_first_read",
                                            charged_micros=10, claimed_at=1010))
                    db.add(PrivatePilotCall(job_id=second_id, family_id=family_id, purpose="notebook_countercheck",
                                            charged_micros=10, claimed_at=1020))
                    db.flush()
                    assert not db.scalar(select(Job.id).where(Job.child_id == child_id, Job.kind == "package"))
                    assert _read_pair_scope(db, family_id, bound, current=1019) is None
                    terms = _read_pair_scope(db, family_id, bound, current=1020)
                    assert terms.ends == 1200
                    stored_submission = db.get(SchoolDay, day_id)
                    scope = LockedPackageSource(family_id, bound, terms)
                    assert _locked_submitter_is_current(db, scope)
                    session = db.get(Session, stored_submission.preparation["session_id"])
                    session.revoked = True
                    db.flush()
                    assert not _locked_submitter_is_current(db, scope)
                    session.revoked = False
                    db.flush()
                    grant.stopped_at = 1100
                    db.flush()
                    assert _read_pair_scope(db, family_id, bound, current=1100) is None
                    assert not db.scalar(select(Job.id).where(Job.child_id == child_id, Job.kind == "package"))
                    trial.rollback()
            assert bool(learning_source(db, material)["content"]) is not second_fails
            assert review.public_status(db, material)["status"] == ("failed" if second_fails else "checked")
            assert db.get(Job, second_id).status == ("failed" if second_fails else "completed")
            assert db.scalar(select(func.count()).select_from(LearningUnit)) == 0
            assert db.scalar(select(func.count()).select_from(Attempt)) == 0
            assert {row.job_id for row in db.scalars(select(Usage))} >= {first_id, second_id}
            assert not db.scalar(select(SourceRevision).where(
                SourceRevision.material_id == material.id, SourceRevision.cause == "confirmation"))
        if package_cap:
            day_id = day.json()["id"]
            with DB.begin() as db:
                db.get(Family, first_kind[0]).call_limit = 2
                old_preparation = db.get(SchoolDay, day_id).preparation
                old_usage = {row.job_id: (row.id, row.status, row.cost_micros)
                             for row in db.scalars(select(Usage))}
                assert set(old_usage) == {first_id, second_id}
            from schulpilot import school_preparation

            original_reserve = school_preparation.reserve
            staged = []

            def observe_reservation(db, family, child_id, job_id, kind, **kwargs):
                assert kind == "package"
                assert db.get(Job, job_id).payload["package_partition"] == 0
                staged.append(job_id)
                return original_reserve(db, family, child_id, job_id, kind, **kwargs)

            monkeypatch.setattr(school_preparation, "reserve", observe_reservation)
            # The real reservation is attempted after a job is staged (not an
            # earlier read-only refusal). It fails without a published job.
            advance_day()
            advance_day()
            assert len(staged) == 1
            with DB() as db:
                saved_day = db.get(SchoolDay, day_id)
                state = saved_day.preparation
                assert state["status"] == "blocked"
                assert state["error_code"] == "quota_exhausted"
                assert state["job_id"] == second_id and state["run_id"] == old_preparation["run_id"]
                assert state["sources"] == old_preparation["sources"]
                assert not state.get("package_plan") and not state.get("package_part_attempts")
                assert not state.get("auto_rounds")
                assert {row.job_id: (row.id, row.status, row.cost_micros)
                        for row in db.scalars(select(Usage))} == old_usage
                assert not db.scalar(select(Job.id).where(Job.child_id == child_id, Job.kind == "package"))
                assert db.get(Job, staged[0]) is None
                assert db.get(Material, page["id"]).confirmed
                assert not db.scalar(select(LearningUnit.id))
                assert not db.scalar(select(Attempt.id))
                assert len(seen) == 2
            return
        advance_day()
        with DB() as db:
            day_id = day.json()["id"]
            stored_day = db.get(SchoolDay, day_id)
            active_package = db.scalar(select(Job).where(Job.child_id == child_id, Job.kind == "package"))
            if second_fails:
                assert active_package is None
            else:
                assert active_package is not None, stored_day.preparation
                assert pending_package_source(db, day_id) is None
                binding = package_binding(db, active_package.id)
                assert binding is not None, stored_day.preparation
                assert binding.source == bound and binding.family_id == first_kind[0]
                assert seed.state_patch()["package_plan"] == stored_day.preparation["package_plan"]
                assert {k: active_package.payload[k] for k in seed.payload()} == seed.payload()
                assert pending_package_plan(db, bound) is None
                for changes in ({"package_partition": True}, {"package_partition_sources": []},
                                {"package_plan_digest": "0" * 64}, {"groups": []}):
                    with db.begin_nested() as trial:
                        active_package.payload = {**active_package.payload, **changes}
                        db.flush()
                        assert package_binding(db, active_package.id) is None
                        trial.rollback()
                assert package_binding(db, active_package.id) == binding
                assert package_scope(db, active_package.id, current=1100) is None
                with db.begin_nested() as trial:
                    db.get(Family, binding.family_id).commerce_required = True
                    grant = PrivatePilotGrant(
                        family_id=binding.family_id, child_id=child_id, owner_user_id=pipeline["parent"]["id"],
                        starts=1000, ends=1200, call_limit=8, budget_micros=1000, decision_digest="a" * 64,
                    )
                    db.add(grant)
                    db.flush()
                    assert package_scope(db, active_package.id, current=1100) is None
                    first_call = PrivatePilotCall(job_id=first_id, family_id=binding.family_id,
                                                  purpose="notebook_first_read", charged_micros=10, claimed_at=1010)
                    db.add(first_call)
                    db.flush()
                    assert package_scope(db, active_package.id, current=1100) is None
                    second_call = PrivatePilotCall(job_id=second_id, family_id=binding.family_id,
                                                   purpose="notebook_first_read", charged_micros=10, claimed_at=1020)
                    db.add(second_call)
                    db.flush()
                    assert package_scope(db, active_package.id, current=1100) is None
                    second_call.purpose = "notebook_countercheck"
                    db.flush()
                    assert package_scope(db, active_package.id, current=1019) is None
                    scoped = package_scope(db, active_package.id, current=1020)
                    assert isinstance(scoped, ScopedPackage) and scoped.binding == binding
                    assert scoped.terms.ends == 1200
                    assert db.get(PrivatePilotCall, active_package.id) is None
                    assert package_scope(db, active_package.id, current=1200) is None
                    grant.stopped_at = 1100
                    db.flush()
                    assert package_scope(db, active_package.id, current=1100) is None
                    trial.rollback()
            assert len(seen) == 2  # Evidence retrieval neither reserves nor calls another provider.


def test_manual_mode_never_queues_checks_or_confirms(pipeline):
    mode("manual")
    page = upload(pipeline)
    first(pipeline, page)
    review.advance_one()
    with DB() as db:
        m = db.get(Material, page["id"])
        assert not m.confirmed and m.status == "review"
        assert db.scalar(select(func.count()).select_from(Job)) == 1
    assert len(pipeline["calls"]) == 1


def test_ambiguous_block_excluded_while_safe_text_available(pipeline):
    first_text = reading()
    second = TranscriptionOutput.model_validate(
        transcription(
            blocks=[
                dict(kind="paragraph", text="Der Nenner zählt gleich große Teile."),
                dict(kind="formula", text="2/?", reading_uncertainties=["Nenner rechts unleserlich."]),
            ],
            legibility="partial",
            uncertainties=["Nenner rechts unleserlich."],
        )
    ).as_material()
    pipeline["outputs"][:] = [first_text, second]
    page = upload(pipeline)
    first(pipeline, page)
    identifier = check(pipeline)
    with DB() as db:
        assert db.get(Job, identifier).status == "completed"
        m = db.get(Material, page["id"])
        safe = learning_source(db, m)
        assert m.confirmed and m.uncertainties
        assert safe["content"] == "Der Nenner zählt gleich große Teile."
        assert safe["factual_status"] == "partly_excluded" and not m.confirmation_digest
        assert review.public_status(db, m)["status"] == "checked_with_gaps"


def test_correction_location_conflict_survives_the_real_countercheck_pipeline(pipeline):
    """A conflict remains a local gap, not a failed check or a trusted answer."""
    def mark(top, bottom):
        return dict(kind="correction", quote="11/15", color="red",
                    image_region=dict(left=600, top=top, right=700, bottom=bottom))

    def version(annotation):
        return TranscriptionOutput.model_validate(transcription(blocks=[
            dict(kind="paragraph", text="Ein Bruch beschreibt Teile eines Ganzen."),
            dict(kind="formula", text="2/5 + 1/3 = 11/15", annotations=[annotation]),
        ])).as_material()

    pipeline["outputs"][:] = [version(mark(100, 200)), version(mark(400, 500))]
    page = upload(pipeline)
    first(pipeline, page)
    identifier = check(pipeline)
    with DB() as db:
        job = db.get(Job, identifier)
        assert job.status == "completed", job.error
        material = db.get(Material, page["id"])
        assert material.legibility == "partial" and material.confirmed
        assert material.source_blocks[1]["reading_uncertainties"]
        assert material.source_blocks[1]["reading_uncertainties"][0] in material.uncertainties
        assert len(material.source_blocks[1]["annotations"]) == 2
        source = learning_source(db, material)
        assert source["content"] == "Ein Bruch beschreibt Teile eines Ganzen."
        assert [item["reason"] for item in source["exclusions"]] == ["reading_uncertain"]
        assert review.public_status(db, material)["status"] == "checked_with_gaps"
        versions = list(db.scalars(select(SourceRevision).where(SourceRevision.material_id == material.id)
                                   .order_by(SourceRevision.sequence)))
        assert [v.cause for v in versions] == ["extraction", "auto_check_reading", "auto_check"]
        assert len(versions[0].snapshot["source_blocks"][1]["annotations"]) == 1
        assert len(versions[1].snapshot["source_blocks"][1]["annotations"]) == 1


def test_retained_first_reading_warning_downgrades_complete_second_reading(pipeline):
    """A second model's optimism does not silently clear a preserved warning."""
    mark = dict(kind="correction", quote="11/15", color="red",
                image_region=dict(left=600, top=100, right=700, bottom=200))
    text = "2/5 + 1/3 = 11/15"
    def version(uncertainties):
        return TranscriptionOutput.model_validate(transcription(blocks=[
            dict(kind="formula", text=text, annotations=[mark], reading_uncertainties=uncertainties),
        ])).as_material()

    pipeline["outputs"][:] = [version(["Die rote Markierung ist unklar."]), version([])]
    page = upload(pipeline)
    first(pipeline, page)
    identifier = check(pipeline)
    with DB() as db:
        assert db.get(Job, identifier).status == "completed"
        material = db.get(Material, page["id"])
        assert material.legibility == "partial"
        assert "Die rote Markierung ist unklar." in material.uncertainties
        assert learning_source(db, material)["content"] == ""
        assert review.public_status(db, material)["status"] == "checked_with_gaps"


def test_visible_wrong_student_work_preserved_not_replaced_with_right_answer(pipeline):
    wrong = TranscriptionOutput.model_validate(
        transcription(blocks=[dict(kind="formula", text="1+1=3", literal_role="student_work")])
    ).as_material()
    pipeline["outputs"][:] = [wrong, reading("1+1=2")]
    page = upload(pipeline)
    first(pipeline, page)
    check(pipeline)
    with DB() as db:
        m = db.get(Material, page["id"])
        assert "1+1=3" in m.content
        assert learning_source(db, m)["content"] == ""
        versions = list(db.scalars(select(SourceRevision).where(SourceRevision.material_id == m.id)))
        assert any(row.cause == "extraction" and row.snapshot["content"] == "1+1=3" for row in versions)
        assert any(row.cause == "auto_check_reading" and row.snapshot["content"] == "1+1=2" for row in versions)


@pytest.mark.parametrize("fault", ["revoked", "expired", "family", "source", "image", "policy", "provider", "snapshot"])
def test_second_pass_guard_rejects_change_before_transport(pipeline, fault):
    page = upload(pipeline)
    initial = first(pipeline, page)
    review.advance_one()
    with DB.begin() as db:
        job = db.scalar(select(Job).where(Job.payload[review.KEY]["version"].as_integer() == 1))
        identifier = job.id
        if fault == "revoked":
            db.get(Session, job.payload[review.KEY]["origin"]["session_id"]).revoked = True
        elif fault == "expired":
            db.get(Session, job.payload[review.KEY]["origin"]["session_id"]).expires = 1
        elif fault == "family":
            job.payload = {
                **job.payload,
                review.KEY: {
                    **job.payload[review.KEY],
                    "origin": {**job.payload[review.KEY]["origin"], "family_id": "f" * 32},
                },
            }
        elif fault == "source":
            db.get(Material, page["id"]).content = "Different saved source"
        elif fault == "image":
            (settings.data_dir / "uploads" / db.get(Material, page["id"]).path).write_bytes(b"changed")
        elif fault == "policy":
            db.get(Installation, 1).revision += 1
        elif fault == "provider":
            db.get(ProviderConfig, 1).revision += 1
        elif fault == "snapshot":
            job.payload = {**job.payload, review.KEY: {**job.payload[review.KEY], "snapshot_digest": "0" * 64}}
        assert claim(db) == identifier
    process(identifier)
    assert len(pipeline["calls"]) == 1
    with DB() as db:
        assert db.get(Job, identifier).status == "failed"
        assert not db.get(Material, page["id"]).confirmed
        assert db.get(Job, initial).status == "completed"


@pytest.mark.parametrize("change", ["source", "revoked", "policy", "provider", "image"])
def test_post_transport_guard_does_not_publish_late_check(pipeline, monkeypatch, change):
    page = upload(pipeline)
    first(pipeline, page)

    def late(*args, **kwargs):
        with DB.begin() as db:
            m = db.get(Material, page["id"])
            if change == "source":
                m.revision += 1
            elif change == "revoked":
                for session in db.scalars(select(Session).where(Session.user_id == pipeline["parent"]["id"])):
                    session.revoked = True
            elif change == "policy":
                db.get(Installation, 1).revision += 1
            elif change == "provider":
                db.get(ProviderConfig, 1).revision += 1
            else:
                (settings.data_dir / "uploads" / m.path).write_bytes(b"changed")
        return Result(reading(), 14, 40, 19, cost_source="reported")

    monkeypatch.setattr(review, "request_provider", late)
    identifier = check(pipeline)
    with DB() as db:
        assert db.get(Job, identifier).status == "failed"
        assert not db.get(Material, page["id"]).confirmed
        usage = db.scalar(select(Usage).where(Usage.job_id == identifier))
        assert usage.cost_micros == 19 and usage.status == "failed_billed"


def test_failed_check_is_honest_persistent_and_not_retried(pipeline):
    pipeline["outputs"][:] = [reading(), ProviderError("artificial failed call")]
    page = upload(pipeline)
    first(pipeline, page)
    identifier = check(pipeline)
    for _ in range(3):
        review.advance_one()
    with DB() as db:
        m = db.get(Material, page["id"])
        assert not m.confirmed and review.held(db, m)
        assert review.public_status(db, m)["status"] == "failed"
        assert learning_source(db, m)["content"] == ""
        assert db.get(Job, identifier).status == "failed"
        assert db.scalar(select(func.count()).select_from(Job)) == 2
    assert len(pipeline["calls"]) == 2


def test_second_pass_transport_uses_image_and_full_bounded_literal_not_history(pipeline, monkeypatch):
    page = upload(pipeline)
    first(pipeline, page)
    with DB() as db:
        firstjob = db.scalar(select(Job).where(Job.status == "completed"))
        snap = db.get(SourceRevision, firstjob.result["source_snapshot_id"])
        payload = review.request(snap)
        config = db.get(ProviderConfig, 1)
    captured = fake_transport(monkeypatch, transcription(), provider="openai")
    result = request_provider(
        config, "extract", {**payload, "grade": 6, "recent_outcomes": ["private not allowed"]}, image_bytes()
    )
    assert result.data["content"]
    assert len(captured) == 1
    body = json.dumps(captured[0], ensure_ascii=False)
    assert "EIGENEN ZWEITEN" in body and "transcription_check" in body
    assert "recent_outcomes" not in body and "private not allowed" not in body
    assert "data:image/jpeg;base64," in body


def test_multiple_day_pages_each_get_own_check_and_technical_failure_does_not_block_others(pipeline):
    api = pipeline["api"]
    day = api.post(f"/api/children/{pipeline['child']['id']}/school-day/today").json()
    p1 = upload(pipeline, day)
    p2 = upload(pipeline, day)
    pipeline["outputs"][:] = [reading(), ProviderError("artificial check failure"), reading(), reading()]
    response = api.post(f"/api/school-days/{day['id']}/prepare", headers={"Idempotency-Key": "day-auto-test"})
    assert response.status_code == 202, response.text
    for _ in range(4):
        advance_day()
        with DB() as db:
            identifier = claim(db)
        assert identifier
        process(identifier)
    # Do not execute package generation in this reading-only regression.
    with DB() as db:
        m1, m2 = db.get(Material, p1["id"]), db.get(Material, p2["id"])
        assert not m1.confirmed and review.held(db, m1)
        assert m2.confirmed
        saved = db.get(SchoolDay, day["id"])
        assert review.pipeline_ready(db, saved, [m1, m2])
        assert len(list(db.scalars(select(Usage)))) == 4
    assert len(pipeline["calls"]) == 4


def test_empty_first_and_second_reading_persist_without_fabricated_text(pipeline):
    empty = TranscriptionOutput.model_validate(
        transcription(blocks=[], legibility="unreadable", uncertainties=["Das künstliche Foto ist leer."])
    ).as_material()
    pipeline["outputs"][:] = [empty, empty]
    page = upload(pipeline)
    first(pipeline, page)
    check(pipeline)
    with DB() as db:
        m = db.get(Material, page["id"])
        assert m.confirmed and not m.content and review.held(db, m)
        assert learning_source(db, m)["content"] == ""
        assert db.scalar(select(func.count()).select_from(SourceRevision)) == 3


def test_visual_only_page_is_retained_but_never_a_learning_source(pipeline):
    observation = {'description': 'Vier gezeichnete Balken.', 'image_region': None,
                   'uncertainty': 'Fach und Bedeutung nicht erkennbar.'}
    visual = TranscriptionOutput.model_validate({
        'blocks': [], 'visual_observations': [observation], 'legibility': 'partial',
        'subject': '', 'topic': '', 'uncertainties': ['Keine Beschriftung; Bedeutung unbekannt.'],
        'homework': [],
    }).as_material()
    pipeline['outputs'][:] = [visual, visual]
    page = upload(pipeline)
    first(pipeline, page)
    check(pipeline)
    view = pipeline['api'].get('/api/materials/' + page['id'])
    assert view.status_code == 200
    data = view.json()
    confirmed = pipeline['api'].put(f"/api/materials/{page['id']}/visual-observations/0/review", json={
        'revision': data['revision'], 'image_digest': data['image_digest'],
        'observations_digest': data['visual_observations_digest'], 'review_version': 0,
        'decision': 'confirmed', 'observation': observation,
    })
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json()['visual_observation_reviews'][0]['decision'] == 'confirmed'
    # A visual-only observation cannot pass the separate text-confirmation
    # endpoint as if it were a written, classified source.
    text_confirmation = pipeline['api'].put(f"/api/materials/{page['id']}/confirm", json={
        'revision': data['revision'], 'subject': '', 'topic': '', 'content': '',
        'uncertainties_resolved': True, 'homework': [], 'task_decisions': [],
    })
    assert text_confirmation.status_code == 422
    with DB() as db:
        from schulpilot.learning_sources import UnusableSources, project
        from schulpilot.notebook_practice import selection
        from schulpilot.schulbuddy import scope_context
        from schulpilot.schulbuddy_schemas import BuddyScope
        from schulpilot.security import Principal
        from schulpilot.source_lineage import usable_source
        from schulpilot.visual_references import with_visual_context

        material = db.get(Material, page['id'])
        assert material.confirmed and material.legibility == 'partial'
        assert material.content == material.subject == material.topic == ''
        assert material.visual_observations[0]['description'] == observation['description']
        assert review.held(db, material)
        assert learning_source(db, material)['content'] == ''
        assert not usable_source(db, material)
        child = db.get(Child, pipeline['child']['id'])
        with pytest.raises(UnusableSources):
            project(db, [material])
        with pytest.raises(HTTPException) as refused:
            selection(db, child, material.id, [{'id': material.id, 'revision': material.revision}], 2)
        assert refused.value.status_code == 409
        with pytest.raises(ValueError):
            with_visual_context(db, child, {'function': 'unit'}, [material])
        user = db.get(User, pipeline['parent']['id'])
        session = db.scalar(select(Session).where(Session.user_id == user.id, Session.revoked.is_(False)))
        scope = BuddyScope(page_kind='notebooks', child_id=child.id, material_id=material.id,
                           material_revision=material.revision)
        _, _, _, _, payload, refs, _ = scope_context(db, Principal(user, session), scope)
        assert refs == [] and payload['sources'] == []
        assert observation['description'] not in json.dumps(payload, ensure_ascii=False)

    # A mixed selection may use actual eligible text but must not silently
    # merge the same-page-independent drawing into references or prompts.
    with DB.begin() as db:
        from schulpilot.visual_references import with_visual_context

        material = db.get(Material, page['id'])
        child = db.get(Child, pipeline['child']['id'])
        normal = Material(child_id=child.id, title='Künstliche Regel', subject='Mathematik',
                          topic='Brüche', content='Der Nenner nennt die Anzahl gleich großer Teile.',
                          confirmed=True, status='confirmed')
        db.add(normal)
        db.flush()
        combined = with_visual_context(db, child, {'function': 'unit'}, [normal, material])
        assert [row['material_id'] for row in combined['visual_context']['sources']] == [normal.id]
        assert observation['description'] not in json.dumps(combined, ensure_ascii=False)


def test_day_after_check_failure_creates_only_safe_sources_package_and_path(pipeline, monkeypatch):
    from schulpilot.db import LearningUnit, UnitSource
    from schulpilot.study_path import sources
    from test_package_parts_worker import CASE, bounded_output

    api = pipeline["api"]
    day = api.post(f"/api/children/{pipeline['child']['id']}/school-day/today").json()
    p1, p2 = upload(pipeline, day), upload(pipeline, day)
    pipeline["outputs"][:] = [
        reading("Unsafe first reading", subject=CASE["subject"]),
        ProviderError("synthetic failed countercheck"),
        reading(CASE["source"], subject=CASE["subject"], topic="Künstlicher Wasserkreislauf"),
        reading(CASE["source"], subject=CASE["subject"], topic="Künstlicher Wasserkreislauf"),
    ]
    assert api.post(f"/api/school-days/{day['id']}/prepare", headers={"Idempotency-Key": "safe-day"}).status_code == 202
    for _ in range(4):
        advance_day()
        with DB() as db:
            identifier = claim(db)
        assert identifier
        process(identifier)

    calls = []

    def package(config, function, payload, *args, **kwargs):
        assert function == "package"
        assert payload["package_partition"] == 0
        calls.append(copy.deepcopy(payload))
        assert "Unsafe first reading" not in json.dumps(payload)
        return Result(
            bounded_output(payload),
            20,
            50,
            23,
            cost_source="reported",
        )

    monkeypatch.setattr("schulpilot.worker.request_provider", package)
    advance_day()
    with DB() as db:
        identifier = claim(db)
        assert identifier
    process(identifier)
    # Exercise finalization directly here so an internal regression produces
    # its real traceback instead of the generic user-facing failure message.
    from schulpilot.school_preparation import _advance

    with DB.begin() as db:
        _advance(db, db.get(SchoolDay, day["id"]))
    with DB() as db:
        job = db.get(Job, identifier)
        assert job.status == "completed", job.error
        saved = db.get(SchoolDay, day["id"])
        assert saved.preparation["status"] == "ready", saved.preparation.get("error")
        assert [m.id for m in sources(db, saved)] == [p2["id"]]
        assert db.scalar(select(func.count()).select_from(LearningUnit)) == 1
        assert set(db.scalars(select(UnitSource.material_id))) == {p2["id"]}
        assert not db.get(Material, p1["id"]).confirmed
        assert len(list(db.scalars(select(Usage)))) == 5
    assert len(calls) == 1


def test_policy_toggle_does_not_scan_old_manual_readings(pipeline):
    mode("manual")
    page = upload(pipeline)
    first(pipeline, page)
    mode("automatic")
    review.advance_one()
    with DB() as db:
        assert db.scalar(select(func.count()).select_from(Job)) == 1
        assert not db.get(Material, page["id"]).confirmed


def test_explicit_day_resubmit_can_check_existing_manual_reading(pipeline):
    mode("manual")
    api = pipeline["api"]
    day = api.post(f"/api/children/{pipeline['child']['id']}/school-day/today").json()
    page = upload(pipeline, day)
    assert (
        api.post(f"/api/school-days/{day['id']}/prepare", headers={"Idempotency-Key": "manual-day"}).status_code == 202
    )
    advance_day()
    with DB() as db:
        identifier = claim(db)
    process(identifier)
    advance_day()
    with DB() as db:
        assert db.get(SchoolDay, day["id"]).preparation["status"] == "needs_review"
    mode("automatic")
    response = api.post(f"/api/school-days/{day['id']}/prepare", headers={"Idempotency-Key": "explicit-auto-day"})
    assert response.status_code == 202, response.text
    advance_day()
    with DB() as db:
        identifier = claim(db)
        assert db.get(Job, identifier).payload.get(review.KEY)
    process(identifier)
    with DB() as db:
        assert db.get(Material, page["id"]).confirmed
        assert db.scalar(select(func.count()).select_from(Usage)) == 2


def test_failed_reservation_is_not_an_automatic_retry_loop(pipeline):
    page = upload(pipeline)
    initial = first(pipeline, page)
    with DB.begin() as db:
        db.get(ProviderConfig, 1).emergency_stop = True
    for _ in range(3):
        review.advance_one()
    with DB() as db:
        assert db.get(Job, initial).result["material_check_done"] == "blocked"
        assert db.scalar(select(func.count()).select_from(Job)) == 1
        assert db.scalar(select(func.count()).select_from(Usage)) == 1
        assert not db.get(Material, page["id"]).confirmed
    assert len(pipeline["calls"]) == 1


@pytest.mark.parametrize(
    "region",
    [
        dict(left=0, top=0, right=500, bottom=500),
        dict(left=0, top=0, right=501, bottom=501),
        dict(left=10, top=10, right=501, bottom=501),
        None,
    ],
)
def test_nearby_or_missing_boxes_cannot_make_substituted_student_answer_groundtruth(pipeline, region):
    old = TranscriptionOutput.model_validate(
        transcription(
            blocks=[
                dict(
                    kind="formula",
                    text="2+2=5",
                    literal_role="student_work",
                    image_region=dict(left=0, top=0, right=500, bottom=500),
                )
            ]
        )
    ).as_material()
    replacement = dict(kind="formula", text="2+2=4", literal_role="example")
    if region:
        replacement["image_region"] = region
    new = TranscriptionOutput.model_validate(transcription(blocks=[replacement])).as_material()
    pipeline["outputs"][:] = [old, new]
    page = upload(pipeline)
    first(pipeline, page)
    check(pipeline)
    with DB() as db:
        m = db.get(Material, page["id"])
        assert "2+2=5" in m.content
        assert learning_source(db, m)["content"] == ""
        assert m.confirmed and m.uncertainties


@pytest.mark.parametrize("count,length", [(80, 4), (3, 11000)])
def test_conservative_merge_stays_within_original_schema_or_fails_honestly(pipeline, count, length):
    # Each individual provider result is valid, but retaining the old protected
    # reading must not silently overflow the shared block/content limits.
    old_blocks = [
        dict(kind="paragraph", text=("A" * length) + str(i), literal_role="student_work") for i in range(count)
    ]
    new_blocks = [dict(kind="paragraph", text=("B" * length) + str(i)) for i in range(count)]
    if count == 3:
        old_blocks, new_blocks = old_blocks[:2], new_blocks[:2]
    old = TranscriptionOutput.model_validate(transcription(blocks=old_blocks)).as_material()
    new = TranscriptionOutput.model_validate(transcription(blocks=new_blocks)).as_material()
    pipeline["outputs"][:] = [old, new]
    page = upload(pipeline)
    first(pipeline, page)
    identifier = check(pipeline)
    with DB() as db:
        m = db.get(Material, page["id"])
        assert db.get(Job, identifier).status == "failed"
        assert review.held(db, m) and not m.confirmed
        assert m.content == old["content"]
        assert learning_source(db, m)["content"] == ""


def test_auto_check_routing_uses_verified_binding_and_preserves_reserved_reason(pipeline, monkeypatch):
    from schulpilot.model_routing import selection
    from test_model_routing import setup_policy

    setup_policy(pipeline["parent"]["families"][0]["id"])
    with DB.begin() as db:
        family = db.get(
            __import__("schulpilot.db", fromlist=["Family"]).Family, pipeline["parent"]["families"][0]["id"]
        )
        family.budget_micros = 2_000_000
    page = upload(pipeline)
    first(pipeline, page)
    captured = []

    def bound(config, function, payload, *args, **kwargs):
        captured.append(selection(config))
        return Result(reading(), 12, 30, 17, cost_source="reported")

    monkeypatch.setattr(review, "request_provider", bound)
    identifier = check(pipeline)
    with DB() as db:
        usage = db.scalar(select(Usage).where(Usage.job_id == identifier))
        assert usage.route_snapshot["tier"] == "sol"
        assert usage.route_snapshot["reason"] == "recorded_transcription_review"
        assert captured == [usage.route_snapshot]
        assert db.get(Job, identifier).status == "completed"


def test_double_coordinator_does_not_reserve_second_check_again(pipeline):
    page = upload(pipeline)
    first(pipeline, page)
    review.advance_one()
    for _ in range(5):
        review.advance_one()
    with DB() as db:
        assert db.scalar(select(func.count()).select_from(Job)) == 2
        assert db.scalar(select(func.count()).select_from(Usage)) == 2
    assert len(pipeline["calls"]) == 1


@pytest.mark.parametrize("fault", ["status", "settled", "family", "child", "function", "key", "amount"])
def test_only_current_real_unsettled_bound_reservation_can_dispatch(pipeline, fault):
    page = upload(pipeline)
    first(pipeline, page)
    review.advance_one()
    with DB.begin() as db:
        job = db.scalar(select(Job).where(Job.payload[review.KEY]["version"].as_integer() == 1))
        identifier = job.id
        usage = db.scalar(select(Usage).where(Usage.job_id == identifier))
        if fault == "status":
            usage.status = "failed_not_sent"
        elif fault == "settled":
            usage.settlement_version = 1
        elif fault in ("family", "child"):
            # Closed synthetic mismatch: existing FK identifiers avoid invalid
            # database fixtures while a mocked guard-facing projection proves
            # these fields are checked independently of provider metadata.
            from schulpilot.db import Family

            family = db.get(Family, usage.family_id)
            family_id = usage.family_id
            if fault == "family":
                other = Family(name="Other synthetic family", commerce_required=False)
                db.add(other)
                db.flush()
                usage.family_id = other.id
            else:
                other_user = User(
                    username="other-synthetic-reservation-child",
                    display_name="Other synthetic child",
                    role="child",
                    verified=True,
                    password_hash="synthetic",
                )
                db.add(other_user)
                db.flush()
                other = Child(family_id=family_id, user_id=other_user.id, grade=6)
                db.add(other)
                db.flush()
                usage.child_id = other.id
            assert family
        elif fault == "function":
            usage.function = "unit"
        elif fault == "key":
            usage.reservation_key = "0" * 64
        else:
            usage.reserved_micros += 1
        assert claim(db) == identifier
    process(identifier)
    assert len(pipeline["calls"]) == 1
    with DB() as db:
        assert not db.get(Material, page["id"]).confirmed
        assert db.get(Job, identifier).status == "failed"


def test_settled_during_transport_rejects_publication_without_double_settlement(pipeline, monkeypatch):
    from schulpilot.providers import settle

    page = upload(pipeline)
    first(pipeline, page)

    def concurrent_cancel(*args, **kwargs):
        with DB.begin() as db:
            job = db.scalar(select(Job).where(Job.payload[review.KEY]["version"].as_integer() == 1))
            usage = db.scalar(select(Usage).where(Usage.job_id == job.id))
            settle(db, usage, Result({}, 0, 0, 0, cost_source="cancelled"), failed=True)
        return Result(reading(), 30, 40, 19, cost_source="reported")

    monkeypatch.setattr(review, "request_provider", concurrent_cancel)
    identifier = check(pipeline)
    with DB() as db:
        assert db.get(Job, identifier).status == "failed"
        assert not db.get(Material, page["id"]).confirmed
        usage = db.scalar(select(Usage).where(Usage.job_id == identifier))
        assert usage.settlement_version == 1 and usage.cost_micros == 0


def test_all_unreadable_day_is_saved_without_false_learning_or_human_blocker(pipeline):
    from schulpilot.db import LearningUnit
    from test_daily_planner import login_child

    api = pipeline["api"]
    day = api.post(f"/api/children/{pipeline['child']['id']}/school-day/today").json()
    page = upload(pipeline, day)
    empty = TranscriptionOutput.model_validate(
        transcription(blocks=[], legibility="unreadable", uncertainties=["Künstliche unleserliche Fläche."])
    ).as_material()
    pipeline["outputs"][:] = [empty, empty]
    assert (
        api.post(f"/api/school-days/{day['id']}/prepare", headers={"Idempotency-Key": "empty-day"}).status_code == 202
    )
    for _ in range(2):
        advance_day()
        with DB() as db:
            identifier = claim(db)
        process(identifier)
    for _ in range(3):
        advance_day()
    response = api.get(f"/api/school-days/{day['id']}")
    assert response.status_code == 200
    assert response.json()["preparation"]["status"] == "saved"
    assert response.json()["preparation"]["error"] is None
    assert response.json()["stage"] == "ready"
    with DB() as db:
        saved = db.get(SchoolDay, day["id"])
        before = saved.revision, saved.preparation
    with login_child() as learner:
        late = learner.post(f"/api/school-days/{day['id']}/prepare", headers={"Idempotency-Key": "late-empty-day"})
        assert late.status_code == 202 and late.json()["preparation"]["status"] == "saved"
    with DB() as db:
        saved = db.get(SchoolDay, day["id"])
        assert (saved.revision, saved.preparation) == before
        assert db.get(Material, page["id"])
        assert db.scalar(select(func.count()).select_from(LearningUnit)) == 0
        assert db.scalar(select(func.count()).select_from(Job)) == 2


def test_visual_only_day_does_not_invent_a_subject_or_generate_a_round(pipeline):
    from schulpilot.db import LearningUnit

    api = pipeline['api']
    day = api.post(f"/api/children/{pipeline['child']['id']}/school-day/today").json()
    page = upload(pipeline, day)
    visual = TranscriptionOutput.model_validate({
        'blocks': [], 'visual_observations': [{'description': 'Vier schraffierte Balken.',
            'image_region': None, 'uncertainty': 'Bedeutung unbekannt.'}],
        'legibility': 'partial', 'subject': '', 'topic': '',
        'uncertainties': ['Das Bild ist nicht beschriftet; das Fach ist unklar.'], 'homework': [],
    }).as_material()
    pipeline['outputs'][:] = [visual, visual]
    response = api.post(f"/api/school-days/{day['id']}/prepare",
                        headers={'Idempotency-Key': 'artificial-visual-only-day'})
    assert response.status_code == 202
    for _ in range(2):
        advance_day()
        with DB() as db:
            identifier = claim(db)
        process(identifier)
    for _ in range(3):
        advance_day()
    with DB() as db:
        saved = db.get(Material, page['id'])
        assert saved.subject == saved.topic == saved.content == ''
        assert saved.visual_observations and review.held(db, saved)
        assert learning_source(db, saved)['content'] == ''
        assert db.scalar(select(func.count()).select_from(LearningUnit)) == 0
        assert db.scalar(select(func.count()).select_from(Job)) == 2


def test_completed_gets_never_create_or_advance_ai_jobs(pipeline):
    page = upload(pipeline)
    first(pipeline, page)
    for _ in range(3):
        assert pipeline["api"].get(f"/api/materials/{page['id']}").status_code == 200
    with DB() as db:
        assert db.scalar(select(func.count()).select_from(Job)) == 1
        assert db.scalar(select(func.count()).select_from(Usage)) == 1
    assert len(pipeline["calls"]) == 1


def test_failed_first_read_is_not_retried_and_other_day_page_continues(pipeline):
    api = pipeline["api"]
    day = api.post(f"/api/children/{pipeline['child']['id']}/school-day/today").json()
    p1, p2 = upload(pipeline, day), upload(pipeline, day)
    pipeline["outputs"][:] = [ProviderError("artificial first read unavailable"), reading(), reading()]
    assert (
        api.post(f"/api/school-days/{day['id']}/prepare", headers={"Idempotency-Key": "failed-first-day"}).status_code
        == 202
    )
    for _ in range(3):
        advance_day()
        with DB() as db:
            identifier = claim(db)
        assert identifier
        process(identifier)
    with DB() as db:
        bad, good = db.get(Material, p1["id"]), db.get(Material, p2["id"])
        assert not bad.confirmed and review.held(db, bad)
        assert good.confirmed
        assert review.pipeline_ready(db, db.get(SchoolDay, day["id"]), [bad, good])
        receipt = db.scalar(select(SourceRevision).where(SourceRevision.material_id == bad.id))
        assert receipt.receipt["second_check_performed"] is False
        assert review.public_status(db, bad)["status"] == "failed"
        assert db.scalar(select(func.count()).select_from(Job)) == 3
    assert len(pipeline["calls"]) == 3


def test_automatic_many_pages_use_existing_finite_separately_reserved_package_parts(pipeline, monkeypatch):
    from schulpilot.db import LearningUnit
    from test_package_parts_worker import CASE, bounded_output

    api = pipeline["api"]
    day = api.post(f"/api/children/{pipeline['child']['id']}/school-day/today").json()
    pages = [upload(pipeline, day) for _ in range(4)]
    pipeline["outputs"][:] = [reading(CASE["source"], subject=CASE["subject"], topic="Künstlicher Wasserkreislauf")]
    assert (
        api.post(f"/api/school-days/{day['id']}/prepare", headers={"Idempotency-Key": "four-auto-pages"}).status_code
        == 202
    )
    for _ in range(8):
        advance_day()
        with DB() as db:
            identifier = claim(db)
        assert identifier
        process(identifier)
    calls = []

    def package(config, function, payload, *args, **kwargs):
        assert function == "package"
        assert type(payload["package_partition"]) is int
        assert len(payload["materials"]) <= 3
        calls.append(copy.deepcopy(payload))
        return Result(bounded_output(payload), 30, 70, 31, cost_source="reported")

    monkeypatch.setattr("schulpilot.worker.request_provider", package)
    for _ in range(2):
        advance_day()
        with DB() as db:
            identifier = claim(db)
        assert identifier
        process(identifier)
        with DB() as db:
            job = db.get(Job, identifier)
            assert job.status == "completed", job.error
    advance_day()
    with DB() as db:
        saved = db.get(SchoolDay, day["id"])
        assert saved.preparation["status"] == "ready", saved.preparation.get("error")
        assert saved.preparation["package_completed_parts"] == 2
        assert db.scalar(select(func.count()).select_from(LearningUnit)) == 2
        # Eight image checks and two package parts have run. The newly
        # prepared learning path may reserve its first background stage in
        # this worker tick, but must not execute it implicitly here.
        reservations = list(db.scalars(select(Job).where(Job.kind == "study_block")))
        assert len(reservations) == 1 and reservations[0].status == "queued"
        assert db.scalar(select(func.count()).select_from(Usage)) == 11
        assert all(db.get(Material, p["id"]).confirmed for p in pages)
    assert [c["package_partition"] for c in calls] == [0, 1]


def test_parallel_auto_policy_saves_use_one_revision_and_one_audit(operator):
    from concurrent.futures import ThreadPoolExecutor

    from schulpilot.db import engine

    if engine.dialect.name != "postgresql":
        pytest.skip("Real row-lock policy CAS is covered on PostgreSQL")
    revision = operator.get(PATH).json()["revision"]
    headers = dict(operator.headers)

    def save(_):
        with TestClient(app, headers=headers) as client:
            return client.put(PATH, json={"mode": "automatic", "expected_revision": revision}).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(save, range(2)))
    assert sorted(results) == [200, 409]
    with DB() as db:
        assert db.get(Installation, 1).revision == revision + 1
        assert (
            db.scalar(
                select(func.count()).select_from(Audit).where(Audit.action == "installation.material_review_update")
            )
            == 1
        )


def test_parallel_auto_coordinators_reserve_exactly_one_second_job(pipeline):
    from concurrent.futures import ThreadPoolExecutor

    from schulpilot.db import engine

    if engine.dialect.name != "postgresql":
        pytest.skip("Real row-lock coordinator race is covered on PostgreSQL")
    page = upload(pipeline)
    first(pipeline, page)
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(lambda _: review.advance_one(), range(2)))
    with DB() as db:
        assert db.scalar(select(func.count()).select_from(Job)) == 2
        assert db.scalar(select(func.count()).select_from(Usage)) == 2
    assert len(pipeline["calls"]) == 1


@pytest.mark.parametrize("marker", [{}, None, [], "invalid", False])
def test_malformed_check_marker_fails_closed_without_becoming_first_ocr(pipeline, marker):
    page = upload(pipeline)
    first(pipeline, page)
    review.advance_one()
    with DB.begin() as db:
        job = db.scalar(select(Job).where(Job.payload[review.KEY]["version"].as_integer() == 1))
        identifier = job.id
        job.payload = {**job.payload, review.KEY: marker}
        assert claim(db) == identifier
    process(identifier)
    with DB() as db:
        assert db.get(Job, identifier).status == "failed"
        assert not db.get(Material, page["id"]).confirmed
    assert len(pipeline["calls"]) == 1


@pytest.mark.parametrize('first_has_duplicate', [True, False])
def test_automatic_review_preserves_ambiguous_repeated_marked_text(pipeline, first_has_duplicate):
    mark = dict(kind='correction', quote='11/15', color='red',
                image_region=dict(left=100, top=100, right=140, bottom=140))
    safe = dict(kind='paragraph', text='Ein Bruch beschreibt Teile eines Ganzen.')
    marked = dict(kind='paragraph', text='Ergebnis 11/15', annotations=[mark])
    unmarked = dict(kind='paragraph', text='Ergebnis 11/15')

    def version(blocks):
        return TranscriptionOutput.model_validate(transcription(blocks=blocks)).as_material()

    first_blocks = [safe, marked, unmarked] if first_has_duplicate else [safe, unmarked]
    second_blocks = [safe, unmarked] if first_has_duplicate else [safe, marked, unmarked]
    pipeline['outputs'][:] = [version(first_blocks), version(second_blocks)]
    page = upload(pipeline)
    first(pipeline, page)
    identifier = check(pipeline)
    with DB() as db:
        job = db.get(Job, identifier)
        assert job.status == 'completed', job.error
        material = db.get(Material, page['id'])
        assert material.confirmed and material.legibility == 'partial'
        assert sum(block['text'] == 'Ergebnis 11/15' for block in material.source_blocks) == 2
        source = learning_source(db, material)
        assert source['content'] == safe['text']
        assert [item['reason'] for item in source['exclusions']] == ['reading_uncertain'] * 2
        assert review.public_status(db, material)['status'] == 'checked_with_gaps'
        versions = list(db.scalars(select(SourceRevision).where(SourceRevision.material_id == material.id)
                                   .order_by(SourceRevision.sequence)))
        assert [v.cause for v in versions] == ['extraction', 'auto_check_reading', 'auto_check']
        assert len(versions[0].snapshot['source_blocks']) == len(first_blocks)
        assert len(versions[1].snapshot['source_blocks']) == len(second_blocks)


def test_automatic_review_keeps_other_numbered_reading_beside_repeated_text(pipeline):
    def version(blocks):
        return TranscriptionOutput.model_validate(transcription(blocks=blocks)).as_material()

    repeated = dict(kind='paragraph', text='1. Dieselbe Aufgabe', literal_role='student_work')
    other = dict(kind='paragraph', text='1. Ein anderer neuer Inhalt')
    pipeline['outputs'][:] = [version([repeated, repeated]), version([repeated, other])]
    page = upload(pipeline)
    first(pipeline, page)
    identifier = check(pipeline)
    with DB() as db:
        job = db.get(Job, identifier)
        assert job.status == 'completed', job.error
        material = db.get(Material, page['id'])
        assert material.confirmed and material.legibility == 'partial'
        assert [item['text'] for item in material.source_blocks].count(repeated['text']) == 2
        candidate = next(item for item in material.source_blocks if item['text'] == other['text'])
        assert candidate['reading_uncertainties']
        assert learning_source(db, material)['content'] == ''
        versions = list(db.scalars(select(SourceRevision).where(SourceRevision.material_id == material.id)
                                   .order_by(SourceRevision.sequence)))
        assert [v.cause for v in versions] == ['extraction', 'auto_check_reading', 'auto_check']
        assert versions[1].snapshot['source_blocks'][1]['text'] == other['text']


@pytest.mark.parametrize("scenario", [
    "two_reads", "no_fee_receipt", "fee_evidence_lost_in_queue",
    "disabled_before_first_dispatch", "disabled_before_second_queue", "disabled_before_second_dispatch",
])
def test_ordinary_photo_api_budget_with_scripted_transport(pipeline, scenario):
    with_fee_receipt = scenario != "no_fee_receipt"
    from schulpilot.db import CreditPurchase, Family
    from schulpilot.notebook_photo_pair_ledger import holds, metadata
    from test_model_routing import policy

    object.__setattr__(settings, "notebook_photo_pair_budget_enabled", True)
    with DB.begin() as db:
        metadata.create_all(db.connection())
        cfg = db.get(ProviderConfig, 1)
        cfg.provider, cfg.model = "openrouter", "openai/gpt-6.1-sol"
        cfg.routing_policy = policy()
        cfg.reserve_micros = 100000
        cfg.production_block_reason = ""
        family = db.get(Family, pipeline["parent"]["families"][0]["id"])
        family.budget_micros = 1_000_000
        if with_fee_receipt:
            db.add(CreditPurchase(id="scripted-photo-receipt", credits_micros=1000000, fee_micros=50000))

    page = upload(pipeline)
    if scenario == "disabled_before_first_dispatch":
        response = pipeline["api"].post(
            f"/api/materials/{page['id']}/extract", headers={"Idempotency-Key": "first-" + page["id"]}
        )
        assert response.status_code == 202, response.text
        first_id = response.json()["id"]
        with DB() as db:
            assert claim(db) == first_id
        object.__setattr__(settings, "notebook_photo_pair_budget_enabled", False)
        process(first_id)
        with DB() as db:
            first_use = db.scalar(select(Usage).where(Usage.job_id == first_id))
            assert db.get(Job, first_id).status == "failed"
            assert first_use.status == "failed_not_sent" and first_use.cost_micros == 0
            assert not db.get(Material, page["id"]).confirmed
        assert not pipeline["calls"]
        return
    first_id = first(pipeline, page)
    with DB() as db:
        first_use = db.scalar(select(Usage).where(Usage.job_id == first_id))
        assert first_use.reserved_eur_micros > 0
        assert first_use.cost_source == "reported"
        assert (first_use.charged_eur_micros is not None) == with_fee_receipt
        assert db.scalar(select(holds.c.first_job_id).where(holds.c.material_id == page["id"])) == first_id

    if scenario == "disabled_before_second_queue":
        object.__setattr__(settings, "notebook_photo_pair_budget_enabled", False)
        review.advance_one()
        with DB() as db:
            assert db.get(Job, first_id).result["material_check_done"] == "blocked"
            assert db.scalar(select(holds.c.second_job_id).where(holds.c.first_job_id == first_id)) is None
            assert not db.get(Material, page["id"]).confirmed
        assert len(pipeline["calls"]) == 1
    elif scenario in {"fee_evidence_lost_in_queue", "disabled_before_second_dispatch"}:
        review.advance_one()
        with DB() as db:
            second_id = db.scalar(select(holds.c.second_job_id).where(holds.c.first_job_id == first_id))
            assert second_id and claim(db) == second_id
        if scenario == "disabled_before_second_dispatch":
            object.__setattr__(settings, "notebook_photo_pair_budget_enabled", False)
        else:
            with DB.begin() as db:
                first_use = db.scalar(select(Usage).where(Usage.job_id == first_id))
                first_use.charged_eur_micros = None
        process(second_id)
        with DB() as db:
            second_use = db.scalar(select(Usage).where(Usage.job_id == second_id))
            assert db.get(Job, second_id).status == "failed"
            assert second_use.cost_micros == 0
            assert second_use.status == "failed_not_sent"
            assert second_use.cost_source == "cancelled"
            assert not db.get(Material, page["id"]).confirmed
        assert len(pipeline["calls"]) == 1
    elif with_fee_receipt:
        second_id = check(pipeline)
        with DB() as db:
            charges = list(db.scalars(select(Usage).where(Usage.job_id.in_([first_id, second_id]))))
            assert len(charges) == 2
            assert 0 < sum(u.reserved_eur_micros for u in charges) <= 3_600_000
            assert 0 < sum(u.charged_eur_micros for u in charges) <= 3_600_000
            assert db.get(Material, page["id"]).confirmed
            assert db.scalar(select(holds.c.second_job_id).where(holds.c.first_job_id == first_id)) == second_id
        assert len(pipeline["calls"]) == 2
    else:
        review.advance_one()
        with DB() as db:
            assert db.get(Job, first_id).result["material_check_done"] == "blocked"
            assert db.scalar(select(holds.c.second_job_id).where(holds.c.first_job_id == first_id)) is None
            assert not db.get(Material, page["id"]).confirmed
        assert len(pipeline["calls"]) == 1


@pytest.mark.parametrize("open_round", [False, True])
def test_child_school_day_uses_ordinary_photo_pair_budget(pipeline, monkeypatch, open_round):
    from schulpilot.db import CreditPurchase, Family
    from schulpilot.notebook_photo_pair_ledger import holds, metadata
    from schulpilot.private_pilot_photo_scope import photo_scope
    from test_model_routing import policy

    object.__setattr__(settings, "notebook_photo_pair_budget_enabled", True)
    child_id = pipeline["child"]["id"]
    with DB.begin() as db:
        metadata.create_all(db.connection())
        cfg = db.get(ProviderConfig, 1)
        cfg.provider, cfg.model = "openrouter", "openai/gpt-6.1-sol"
        cfg.routing_policy = policy()
        cfg.reserve_micros = 100000
        cfg.production_block_reason = ""
        family = db.get(Family, pipeline["parent"]["families"][0]["id"])
        family.budget_micros = 1_000_000
        db.add(CreditPurchase(id="scripted-child-school-day-receipt", credits_micros=1000000, fee_micros=50000))

    if open_round:
        from test_visual_references import SOURCE as first_literal

        second_literal = "Ein Bruch 1/3 beschreibt 1 von 3 gleich großen Teilen."
        pipeline["outputs"][:] = [reading(f"{first_literal} {second_literal}", topic="Brüche")]

    with TestClient(app, headers=HEADERS) as kid:
        login = kid.post("/api/auth/login", json={"username": "test-child", "password": "secure-child-pass-123"})
        assert login.status_code == 200
        kid.headers["Authorization"] = "Bearer " + login.json()["token"]
        day = kid.post(f"/api/children/{child_id}/school-day/today")
        assert day.status_code == 201
        page = upload({**pipeline, "api": kid}, day.json())
        response = kid.post(
            f"/api/school-days/{day.json()['id']}/prepare", headers={"Idempotency-Key": "child-ordinary-pair-budget"}
        )
        assert response.status_code == 202, response.text
        first_id = response.json()["preparation"]["job"]["id"]
        with DB() as db:
            assert claim(db) == first_id
            assert photo_scope(db, first_id) is None
        process(first_id)
        with DB() as db:
            assert not db.get(Material, page["id"]).confirmed
            assert db.scalar(select(holds.c.first_job_id).where(holds.c.material_id == page["id"])) == first_id
        advance_day()
        with DB() as db:
            second_id = claim(db)
            assert second_id and photo_scope(db, second_id) is None
            assert db.scalar(select(holds.c.second_job_id).where(holds.c.first_job_id == first_id)) == second_id
        process(second_id)
        with DB() as db:
            material = db.get(Material, page["id"])
            assert material.confirmed and material.confirmation_digest is None
            assert learning_source(db, material)["content"]
            charges = list(db.scalars(select(Usage).where(Usage.job_id.in_([first_id, second_id]))))
            assert len(charges) == 2
            assert 0 < sum(u.reserved_eur_micros for u in charges) <= 3_600_000
            assert 0 < sum(u.charged_eur_micros for u in charges) <= 3_600_000
        assert [x["task"] for x in pipeline["calls"]] == [
            "transcribe_entire_image_verbatim", "independent_image_transcription_and_literal_countercheck",
        ]
        if open_round:
            from schulpilot import worker
            from test_visual_references import question as fraction_question
            from test_visual_references import step as fraction_step

            package_calls = []

            def package_provider(config, function, payload, pixels=None, **kwargs):
                assert function == "package" and not pixels
                assert len(payload["selected_groups"]) == 1
                assert len(payload["materials"]) == 1
                assert all(x in payload["materials"][0]["content"] for x in (first_literal, second_literal))
                package_calls.append(function)
                group = payload["selected_groups"][0]
                assert group.get("round_question_count", 2) == 2
                first_question = fraction_question()
                second_step = fraction_step("solution")
                second_step["text"] = second_literal
                block = second_step["presentation"]["blocks"][0]
                block.update(title="1/3", source_excerpt=second_literal, numbers=[1, 3])
                second_question = {
                    **first_question, "id": "q2", "prompt": "Welcher Bruch beschreibt 1 von 3 Teilen?",
                    "answer": "1/3", "explanation": second_literal, "explanation_steps": [second_step],
                }
                unit = {
                    "group_id": group["id"], "subject": group["subject"], "topic": "Brüche",
                    "explanation": first_literal, "explanation_steps": [fraction_step()],
                    "questions": [first_question, second_question],
                }
                return Result({"units": [unit]}, 50, 100, 19, cost_source="reported")

            monkeypatch.setattr(worker, "request_provider", package_provider)
            for _ in range(3):
                advance_day()
                with DB() as db:
                    job_id = claim(db)
                    if job_id:
                        assert db.get(Job, job_id).kind == "package"
                if job_id:
                    process(job_id)
            view = kid.get(f"/api/school-days/{day.json()['id']}")
            assert view.status_code == 200, view.text
            assert view.json()["stage"] == "ready", view.json()["preparation"]
            unit, = view.json()["units"]
            assert unit["source_material_ids"] == [page["id"]]
            assert len(package_calls) == 1
            url = f"/api/units/{unit['id']}"
            assert kid.post(url + "/start").status_code == 200
            q = kid.get(url).json()["questions"][0]
            assert "answer" not in q
            outcome = kid.post(url + f"/questions/{q['id']}/answer", json={"answer": "1/2"})
            assert outcome.status_code == 200, outcome.text
            assert outcome.json()["outcome"] == "correct"
            reopened = kid.get(url)
            assert reopened.status_code == 200 and reopened.json()["id"] == unit["id"]
            attempt = reopened.json()["questions"][0]["attempts"][0]
            assert attempt["answer"] == "1/2"
