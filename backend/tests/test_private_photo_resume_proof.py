import io
import json
from dataclasses import asdict, replace

import pytest
from conftest import HEADERS
from fastapi import HTTPException
from fastapi.testclient import TestClient
from PIL import Image
from schulpilot import school_preparation
from schulpilot.db import (
    DB,
    Child,
    Family,
    Installation,
    Job,
    Material,
    PrivatePilotCall,
    PrivatePilotGrant,
    ProviderConfig,
    SchoolDay,
    Session,
    Usage,
    User,
    now,
)
from schulpilot.main import app
from schulpilot.model_routing import policy_hash, select_route, selection
from schulpilot.private_pilot_decision import MathPackageDecision, PhotoDecision
from schulpilot.private_pilot_photo_preflight import (
    FIRST,
    SECOND,
    lock_first_photo_preflight,
    preview_first_photo,
    submitted_photo_evidence,
)
from schulpilot.private_pilot_route import package_route, photo_route
from sqlalchemy import func, select
from test_material_auto_review import mode, upload
from test_model_routing import setup_policy


@pytest.mark.parametrize("reason", (
    "valid", "valid_package", "stopped", "changed_source", "revoked", "changed_provider", "wrong_record",
    "expired", "second_page", "not_enough_for_both", "already_used", "wrong_bound_photo", "wrong_bound_run",
    "already_scheduled", "ambiguous_failure", "not_stopped",
    "ordinary_access_restored", "disabled_child", "changed_policy", "session_expired",
))
def test_exact_original_run_can_be_reviewed_after_ordinary_access_stop(household, monkeypatch, tmp_path, reason):
    owner, child = household
    valid = reason in ("valid", "valid_package")
    family_id = owner["families"][0]["id"]
    stamp = int(now())
    setup_policy(family_id)
    mode()
    with DB.begin() as db:
        cfg = db.get(ProviderConfig, 1)
        cfg.openrouter_free_only = False
        routes = [photo_route(phase, select_route(cfg, "extract", snapshot={
            "policy_hash": policy_hash(cfg.routing_policy), "tier": tier, "reason": "synthetic",
        }), cfg) for phase, tier in ((FIRST, "luna"), (SECOND, "sol"))]
        assert all(routes)
        first, second = routes
        budget = sum(route.reserve_micros for route in routes)
        if reason == "not_enough_for_both":
            budget = max(route.reserve_micros for route in routes)
        db.get(Family, family_id).commerce_required = True
        ends = stamp-1 if reason == "expired" else stamp+900
        if reason == "valid_package":
            from schulpilot.subject_registry import identity

            learner = db.get(Child, child["id"])
            learner.preferences = {**learner.preferences, "subject_question_counts": {identity("mathematik"): 5}}
            text = package_route(select_route(cfg, "package", snapshot={
                "policy_hash": policy_hash(cfg.routing_policy), "tier": "luna", "reason": "pilot_preflight",
            }), cfg)
            assert text is not None
            budget += text.reserve_micros
            record = MathPackageDecision(family_id, child["id"], owner["id"], stamp-30, ends, 3, budget,
                                         "a"*64, first.digest, second.digest, text.digest)
        else:
            record = PhotoDecision(family_id, child["id"], owner["id"], stamp-30, ends, 2, budget,
                                   "a"*64, first.digest, second.digest)
    # Make the real request and preserve its exact ordinary-worker outcome.
    with TestClient(app, headers=HEADERS) as kid:
        login = kid.post("/api/auth/login", json={"username": "test-child", "password": "secure-child-pass-123"})
        assert login.status_code == 200
        kid.headers["Authorization"] = "Bearer " + login.json()["token"]
        day_id = kid.post(f"/api/children/{child['id']}/school-day/today").json()["id"]
        page = upload(dict(api=kid, child=child), day={"id": day_id})
        if reason == "second_page":
            image = io.BytesIO()
            Image.new("RGB", (81, 60), "blue").save(image, "JPEG")
            extra = kid.post(f"/api/children/{child['id']}/materials?school_day_id={day_id}",
                             files={"file": ("second-synthetic.jpg", image.getvalue(), "image/jpeg")})
            assert extra.status_code == 201 and extra.json()["id"] != page["id"], extra.text
        response = kid.post(f"/api/school-days/{day_id}/prepare", headers={"Idempotency-Key": "scoped-preflight",
                                                                        "X-Schulpilot-Capabilities": "learning-entry-v1"})
        assert response.status_code == 202, response.text
    school_preparation.advance(day_id)
    with DB() as db:
        state = db.get(SchoolDay, day_id).preparation
        assert state["status"] == "blocked" and state["error_code"] == "access_changed"
        assert state.get("job_id") is None
        run_id = state["run_id"]
    with DB.begin() as db:
        day = db.get(SchoolDay, day_id)
        material = db.get(Material, page["id"])
        evidence = submitted_photo_evidence(
            day.id, day.revision,
            "b"*32 if reason == "wrong_bound_run" else day.preparation["run_id"],
            material.id, material.revision,
            "b"*64 if reason == "wrong_bound_photo" else material.image_digest,
        )
        assert evidence
        record = replace(record, evidence_digest=evidence)
        db.add(PrivatePilotGrant(family_id=family_id, child_id=child["id"], owner_user_id=owner["id"],
                                 starts=record.starts, ends=record.ends, call_limit=record.call_limit, budget_micros=budget,
                                 decision_digest=record.digest()))
        db.flush()
        if reason == "stopped":
            db.get(PrivatePilotGrant, family_id).stopped_at = stamp
        elif reason == "changed_source":
            db.get(Material, page["id"]).revision += 1
        elif reason == "revoked":
            state = db.get(SchoolDay, day_id).preparation
            db.get(Session, state["session_id"]).revoked = True
        elif reason == "ordinary_access_restored":
            db.get(Family, family_id).commerce_required = False
        elif reason == "disabled_child":
            db.get(User, day.preparation["user_id"]).disabled = True
        elif reason == "changed_policy":
            current = day.preparation["review_origin"]
            day.preparation = day.preparation | {"review_origin": current | {"policy_revision": -1}}
        elif reason == "session_expired":
            db.get(Session, day.preparation["session_id"]).expires = stamp - 1
        elif reason == "already_used":
            db.add(PrivatePilotCall(job_id="1"*32, family_id=family_id, purpose=FIRST,
                                    charged_micros=first.reserve_micros, claimed_at=stamp))
        elif reason == "changed_provider":
            db.get(ProviderConfig, 1).revision += 1
        elif reason == "already_scheduled":
            db.add(Job(id="7"*32, child_id=child["id"], kind="extract", status="failed",
                       payload={"preparation_id": run_id}, idempotency="previous-test-claim"))
        elif reason == "ambiguous_failure":
            day.preparation = day.preparation | {"error_code": "interrupted"}
        elif reason == "not_stopped":
            day.preparation = day.preparation | {"status": "processing"}
    if reason == "wrong_record":
        record = replace(record, evidence_digest="b"*64)
    folder = tmp_path / "creds"
    folder.mkdir(mode=0o700)
    credential = folder / "schuleschlau-photo-pilot-v1"
    credential.write_text(json.dumps({"version": 2 if reason == "valid_package" else 1, **asdict(record)}))
    credential.chmod(0o400)
    monkeypatch.setenv("CREDENTIALS_DIRECTORY", str(folder))
    with DB() as db:
        is_postgresql = db.bind.dialect.name == "postgresql"
        proof = preview_first_photo(db, day_id)
        if valid:
            assert proof is not None
            expected = db.get(Material, page["id"])
            assert (proof.material_id, proof.revision, proof.image_digest) == (
                expected.id, expected.revision, expected.image_digest)
            assert proof.decision == record and (proof.first, proof.second) == (first, second)
        else:
            assert proof is None
        assert db.get(SchoolDay, day_id).preparation["run_id"] == run_id
        assert db.scalar(select(func.count()).select_from(Usage)) == 0
        assert db.scalar(select(func.count()).select_from(Job)) == int(reason == "already_scheduled")
        assert db.scalar(select(func.count()).select_from(PrivatePilotCall)) == int(reason == "already_used")
        assert not db.new and not db.dirty and not db.deleted


    if is_postgresql and valid:
        with DB.begin() as writer, DB.begin() as contender:
            session_id = writer.get(SchoolDay, day_id).preparation["session_id"]
            assert writer.scalar(select(Session.id).where(Session.id == session_id).with_for_update())
            assert lock_first_photo_preflight(contender, day_id, family_id) is None
            # A NOWAIT conflict rolls back the inner savepoint, not the caller's transaction.
            assert contender.scalar(select(func.count()).select_from(Job)) == 0
            assert contender.scalar(select(func.count()).select_from(Usage)) == 0

    with DB.begin() as db:
        assert lock_first_photo_preflight(db, day_id, "0"*32) is None
        locked = lock_first_photo_preflight(db, day_id, family_id)
        assert locked == proof
        assert db.get(SchoolDay, day_id).preparation["run_id"] == run_id
        assert not db.new and not db.dirty and not db.deleted

        from schulpilot.private_pilot_photo_preflight import draft_first_photo_admission

        assert draft_first_photo_admission(db, "invalid", family_id) is None
        draft = draft_first_photo_admission(db, day_id, family_id)
        from schulpilot.private_pilot_first_photo_admission import stage_first_photo_admission

        if not valid:
            assert stage_first_photo_admission(db, day_id, family_id) is None
        if valid:
            saved = db.get(SchoolDay, day_id).preparation
            assert draft is not None and draft.proof == proof
            with db.begin_nested() as staged:
                new_id = stage_first_photo_admission(db, day_id, family_id)
                assert new_id is not None
                assert db.get(SchoolDay, day_id).preparation["job_id"] == new_id
                assert db.get(Job, new_id).payload == draft.payload()
                assert db.scalar(select(Usage).where(Usage.job_id == new_id)).reserved_micros == proof.first.reserve_micros
                assert stage_first_photo_admission(db, day_id, family_id) is None
                from schulpilot.private_pilot_first_photo_admission import checked_staged_first_photo

                new_job = db.get(Job, new_id)
                from schulpilot.material_review import validate_first
                from schulpilot.private_pilot_first_photo_admission import enforce_photo_job_access

                def original_worker_checks():
                    enforce_photo_job_access(db, db.get(Family, family_id), new_job)
                    school_preparation.validate_job(db, new_job)
                    validate_first(db, new_job)

                assert checked_staged_first_photo(db, new_job, family_id) is None
                with pytest.raises(HTTPException, match="403"):
                    original_worker_checks()
                new_job.status = "running"
                db.flush()
                assert checked_staged_first_photo(db, new_job, family_id).route == proof.first
                original_worker_checks()
                with monkeypatch.context() as no_credential:
                    no_credential.delenv("CREDENTIALS_DIRECTORY")
                    for check in (
                        lambda: enforce_photo_job_access(db, db.get(Family, family_id), new_job),
                        lambda: school_preparation.validate_job(db, new_job),
                        lambda: validate_first(db, new_job),
                    ):
                        with pytest.raises(HTTPException, match="403"):
                            check()
                assert checked_staged_first_photo(db, new_job, "0"*32) is None
                assert checked_staged_first_photo(db, new_job, family_id, load_record=lambda: None) is None
                reserved = db.scalar(select(Usage).where(Usage.job_id == new_id))
                reserved.bucket_ids = ["unexpected-normal-bucket"]
                db.flush()
                assert checked_staged_first_photo(db, new_job, family_id) is None
                reserved.bucket_ids = []
                db.flush()
                family = db.get(Family, family_id)
                family.commerce_required = False
                db.flush()
                assert checked_staged_first_photo(db, new_job, family_id) is None
                family.commerce_required = True
                db.flush()
                assert checked_staged_first_photo(db, new_job, family_id).route == proof.first
                staged.rollback()
            assert db.get(Job, new_id) is None
            assert db.scalar(select(Usage).where(Usage.job_id == new_id)) is None
            assert db.get(SchoolDay, day_id).preparation == saved
            withdrawn_after_staging = False

            def withdraw_when_usage_exists():
                nonlocal withdrawn_after_staging
                if db.scalar(select(Usage.id).where(Usage.family_id == family_id)) is not None:
                    withdrawn_after_staging = True
                    return None
                return credential.read_bytes()

            assert stage_first_photo_admission(db, day_id, family_id, load_record=withdraw_when_usage_exists) is None
            assert withdrawn_after_staging
            assert db.get(SchoolDay, day_id).preparation == saved
            assert db.scalar(select(func.count()).select_from(Job)) == 0
            assert db.scalar(select(func.count()).select_from(Usage)) == 0
            assert draft.idempotency == f"prepare:{run_id}:extract:{page['id']}"
            assert draft.payload() == {
                "material_id": page["id"], "material_revision": proof.revision,
                "school_day_id": day_id, "preparation_id": run_id, "learning_entry_enabled": False,
                "auto_review_origin": saved["review_origin"],
            }
            draft.payload()["auto_review_origin"]["session_id"] = "tampered"
            assert draft.payload()["auto_review_origin"] == saved["review_origin"]
            # Exercise the actual queued-job proof with the candidate shape,
            # without a durable queue row, a reservation, or credentials on wire.
            from schulpilot.db import uid
            from schulpilot.private_pilot_exact_photo import exact_photo_proof
            from schulpilot.private_pilot_photo_scope import photo_binding

            snapshot = db.get(ProviderConfig, 1)
            prepared = select_route(snapshot, "extract", snapshot={
                "policy_hash": policy_hash(snapshot.routing_policy), "tier": "luna", "reason": "synthetic",
            })
            test_job_id = uid()
            with db.begin_nested() as trial:
                test_day = db.get(SchoolDay, day_id)
                test_day.preparation = {
                    **saved, "status": "processing", "job_id": test_job_id, "error_code": None,
                }
                candidate = Job(id=test_job_id, child_id=child["id"], kind="extract",
                                payload=draft.payload(), idempotency=draft.idempotency)
                db.add(candidate)
                db.flush()
                binding = photo_binding(db, test_job_id)
                assert binding is not None and binding.purpose == FIRST
                exact = exact_photo_proof(db, test_job_id, prepared, purpose=FIRST, boundary="reservation")
                assert exact is not None and exact.route == proof.first
                assert exact_photo_proof(db, test_job_id, prepared, purpose=SECOND,
                                         boundary="reservation") is None
                assert exact_photo_proof(db, test_job_id, prepared, purpose=FIRST, boundary="dispatch") is None

                from schulpilot.private_pilot_photo_reservation import approved_photo_reservation

                def checked():
                    return approved_photo_reservation(
                        db, test_job_id, prepared, purpose=FIRST, boundary="reservation",
                    )

                assert checked() is None
                usage = Usage(family_id=family_id, child_id=child["id"], job_id=test_job_id,
                              provider=prepared.provider, model=prepared.model, config_revision=prepared.revision,
                              function="extract", reserved_micros=proof.first.reserve_micros, bucket_ids=[],
                              route_snapshot=selection(prepared),
                              reservation_key=policy_hash([family_id, child["id"], test_job_id, "extract"]))
                db.add(usage)
                db.flush()
                assert checked() == exact
                duplicate = Usage(family_id=family_id, child_id=child["id"], job_id=test_job_id,
                                  provider=prepared.provider, model=prepared.model, config_revision=prepared.revision,
                                  function="extract", reserved_micros=proof.first.reserve_micros, bucket_ids=[],
                                  route_snapshot=selection(prepared))
                db.add(duplicate)
                db.flush()
                assert checked() is None
                db.delete(duplicate)
                db.flush()
                assert checked() == exact
                usage.settlement_version = 1
                db.flush()
                assert checked() is None
                usage.settlement_version = 0
                usage.status = "failed"
                db.flush()
                assert checked() is None
                usage.status = "reserved"
                usage.reserved_micros -= 1
                db.flush()
                assert checked() is None
                usage.reserved_micros += 1
                usage.route_snapshot = {**selection(prepared), "tier": "sol"}
                db.flush()
                assert checked() is None
                usage.route_snapshot = selection(prepared)
                usage.reservation_key = "0"*64
                db.flush()
                assert checked() is None
                trial.rollback()
            assert db.get(Job, test_job_id) is None
            assert db.get(SchoolDay, day_id).preparation == saved
        else:
            assert draft is None
        assert db.scalar(select(func.count()).select_from(Usage)) == 0
        assert db.scalar(select(func.count()).select_from(Job)) == int(reason == "already_scheduled")
        assert not db.new and not db.dirty and not db.deleted

        if valid and db.bind.dialect.name == "postgresql":
            from sqlalchemy.exc import OperationalError


            # Every mutable authorization anchor must remain locked until
            # commit, including for a concurrent administrative writer.
            for model, predicate in (
                (PrivatePilotGrant, PrivatePilotGrant.family_id == family_id),
                (Child, Child.id == child["id"]),
                (ProviderConfig, ProviderConfig.id == 1),
                (SchoolDay, SchoolDay.id == day_id),
                (Material, Material.id == page["id"]),
                (User, User.id == saved["user_id"]),
                (Session, Session.id == saved["session_id"]),
                (Installation, Installation.id == 1),
            ):
                with DB() as competing, pytest.raises(OperationalError) as err:
                    competing.scalar(select(model).where(predicate).with_for_update(nowait=True))
                assert err.value.orig.sqlstate == "55P03"


    if is_postgresql and reason == "valid":
        from concurrent.futures import ThreadPoolExecutor
        from threading import Event

        started = Event()

        def competing_admission():
            with DB.begin() as competing:
                assert competing.scalar(select(func.count()).select_from(Job)) == 0
                assert competing.scalar(select(func.count()).select_from(Usage)) == 0
                started.set()
                return stage_first_photo_admission(competing, day_id, family_id)

        with ThreadPoolExecutor(max_workers=1) as pool:
            with DB.begin() as writer:
                committed_id = stage_first_photo_admission(writer, day_id, family_id)
                assert committed_id
                attempt = pool.submit(competing_admission)
                assert started.wait(5)
            assert attempt.result(timeout=10) is None
        with DB() as verify:
            assert verify.get(SchoolDay, day_id).preparation["job_id"] == committed_id
            assert verify.scalar(select(func.count()).select_from(Job)) == 1
            assert verify.scalar(select(func.count()).select_from(Usage)) == 1
            assert verify.scalar(select(func.count()).select_from(PrivatePilotCall)) == 0

    if valid:
        from schulpilot import material_review, worker
        from schulpilot.private_pilot_photo_tick import PhotoTick, tick_private_photo
        from schulpilot.providers import Result
        from test_material_auto_review import reading

        if is_postgresql and reason == "valid":
            worker_id = committed_id
        else:
            with DB.begin() as writer:
                assert tick_private_photo(writer, day_id, load_record=lambda: None) is PhotoTick.ORDINARY
            # No browser resubmission: resume the same durable intent when the
            # operator credential has become available to the worker.
            with monkeypatch.context() as without_credential:
                without_credential.delenv("CREDENTIALS_DIRECTORY")
                assert school_preparation.advance_one() is False
            assert school_preparation.advance_one() is True
            assert school_preparation.advance_one() is False
            with DB() as reader:
                original = reader.get(SchoolDay, day_id).preparation
                assert original["run_id"] == run_id
                worker_id = original["job_id"]

        assert school_preparation.advance(day_id) is False
        with DB.begin() as writer:
            assert tick_private_photo(writer, day_id) is PhotoTick.WAITING
            assert writer.scalar(select(func.count()).select_from(Job)) == 1

        sends = []

        def prepare_local_reply(config, function, payload, data, *, synthetic_fixture, _private_photo):
            assert function == "extract" and not synthetic_fixture
            countercheck = _private_photo.job_id != worker_id
            route = second if countercheck else first
            assert _private_photo.permit(config, image_bytes=data, countercheck=countercheck,
                quote={"projected_micros": route.reserve_micros, "reserved_micros": route.reserve_micros})
            sends.append(_private_photo.job_id)
            if reason == "valid_package":
                from test_package_mixed_fraction_evidence import OCR_EXAMPLES

                result = reading(OCR_EXAMPLES.replace("Unechte Brüche als gemischte Zahlen", "GEMISCHTE ZAHLEN"),
                                 topic="Gemischte Zahlen")
            else:
                result = reading()
            return Result(result, 12, 30, 17, cost_source="reported")

        real_provider = worker.request_provider
        monkeypatch.setattr(worker, "request_provider", prepare_local_reply)
        monkeypatch.setattr(material_review, "request_provider", prepare_local_reply)
        with DB() as db:
            assert worker.claim(db) == worker_id
        with DB.begin() as writer:
            assert tick_private_photo(writer, day_id) is PhotoTick.WAITING
        worker.process(worker_id)
        with DB() as db:
            completed = db.get(Job, worker_id)
            assert completed.status == "completed", completed.error
            assert completed.result["source_snapshot_id"]
            assert sends == [worker_id]
            assert db.scalar(select(func.count()).select_from(PrivatePilotCall)) == 1
            material = db.get(Material, page["id"])
            assert material.status == "review" and not material.confirmed
            from schulpilot.material_review import KEY
            from schulpilot.private_pilot_countercheck_preflight import draft_countercheck

            draft_second = draft_countercheck(db, day_id, family_id)
            assert draft_second is not None
            assert draft_second.payload[KEY]["first_job_id"] == worker_id
            assert draft_second.payload[KEY]["snapshot_id"] == completed.result["source_snapshot_id"]
            assert draft_second.payload[KEY]["image_digest"] == material.image_digest
            assert draft_second.reserve_micros == second.reserve_micros
            assert draft_countercheck(db, day_id, family_id, load_record=lambda: None) is None
            assert db.scalar(select(func.count()).select_from(Job)) == 1
            assert db.scalar(select(func.count()).select_from(Usage)) == 1
            assert not db.new and not db.dirty and not db.deleted


        from schulpilot.private_pilot_countercheck_preflight import stage_countercheck

        with DB.begin() as writer:
            old_state = dict(writer.get(SchoolDay, day_id).preparation)
            late_withdrawal_observed = False

            def withdraw_when_second_reservation_exists():
                nonlocal late_withdrawal_observed
                if writer.scalar(select(func.count()).select_from(Usage)) == 2:
                    late_withdrawal_observed = True
                    return None
                return credential.read_bytes()

            assert stage_countercheck(writer, day_id, family_id, load_record=withdraw_when_second_reservation_exists) is None
            assert late_withdrawal_observed
            assert writer.get(SchoolDay, day_id).preparation == old_state
            assert writer.scalar(select(func.count()).select_from(Usage)) == 1
            assert tick_private_photo(writer, day_id, load_record=lambda: None) is PhotoTick.ORDINARY
        assert school_preparation.advance_one() is True
        assert school_preparation.advance_one() is False
        with DB() as db:
            staged_second = db.get(SchoolDay, day_id).preparation["job_id"]
            assert tick_private_photo(db, day_id) is PhotoTick.WAITING
            assert stage_countercheck(db, day_id, family_id) is None
            second_job = db.get(Job, staged_second)
            assert second_job.status == "queued" and second_job.payload == draft_second.payload
            second_usage = db.scalar(select(Usage).where(Usage.job_id == staged_second))
            assert second_usage.reserved_micros == second.reserve_micros and second_usage.bucket_ids == []
            assert db.get(SchoolDay, day_id).preparation["job_id"] == staged_second
            assert db.scalar(select(func.count()).select_from(PrivatePilotCall)) == 1

        with DB() as db:
            assert worker.claim(db) == staged_second
        worker.process(staged_second)
        with DB() as db:
            second_job = db.get(Job, staged_second)
            assert second_job.status == "completed", second_job.error
            assert second_job.result["check_status"] == "checked"
            source = db.get(Material, page["id"])
            assert source.confirmed and source.confirmation_digest is None
            assert sends == [worker_id, staged_second]
            assert db.scalar(select(func.count()).select_from(PrivatePilotCall)) == 2

        from schulpilot.private_pilot_package_admission import stage_package

        with DB.begin() as writer:
            old_state = dict(writer.get(SchoolDay, day_id).preparation)
            assert stage_package(writer, day_id, family_id, load_record=lambda: None) is None
            assert writer.get(SchoolDay, day_id).preparation == old_state
            assert writer.scalar(select(func.count()).select_from(Usage)) == 2
            if reason == "valid_package":
                def withdrawn():
                    if writer.scalar(select(func.count()).select_from(Usage)) == 3:
                        return None
                    return credential.read_bytes()

                assert stage_package(writer, day_id, family_id, load_record=withdrawn) is None
                assert writer.get(SchoolDay, day_id).preparation == old_state
                assert writer.scalar(select(func.count()).select_from(Usage)) == 2
            else:
                assert stage_package(writer, day_id, family_id) is None
                assert writer.get(SchoolDay, day_id).preparation == old_state

        if reason == "valid_package":
            import httpx
            from schulpilot import providers
            from schulpilot.db import LearningUnit
            from schulpilot.model_routing import job_config
            from test_package_mixed_fraction_wire import INTRO

            if is_postgresql:
                # A concurrent same-day update is not an entitlement failure
                # and must not hide a successful second reading.
                with DB.begin() as blocker:
                    blocker.scalar(select(SchoolDay.id).where(SchoolDay.id == day_id).with_for_update())
                    assert school_preparation.advance_one() is False
                with DB() as reader:
                    assert reader.get(SchoolDay, day_id).preparation["job_id"] == staged_second
            assert school_preparation.advance_one() is True
            assert school_preparation.advance_one() is False
            with DB.begin() as writer:
                state = writer.get(SchoolDay, day_id).preparation
                package_id = state["job_id"]
                assert state["phase"] == "package"
                assert stage_package(writer, day_id, family_id) is None
                usage = writer.scalar(select(Usage).where(Usage.job_id == package_id))
                assert usage.reserved_micros == text.reserve_micros and usage.bucket_ids == []
                assert writer.scalar(select(func.count()).select_from(PrivatePilotCall)) == 2
                package_cfg = job_config(writer, writer.get(Job, package_id))
                upstream = selection(package_cfg)["route"]["upstreams"][0]

            calls = []
            actual_client = httpx.Client

            def intercept(request):
                request_body = json.loads(request.content)
                content = request_body["messages"][1]["content"][0]["text"]
                assert set(json.loads(content)) == {"thema", "stufe", "methode"}
                assert request_body["model"] == package_cfg.model
                with DB() as reader:
                    assert reader.get(PrivatePilotCall, package_id).charged_micros == text.reserve_micros
                    assert not reader.get(SchoolDay, day_id).preparation.get("package_outputs")
                calls.append(request_body)
                return httpx.Response(200, json={
                    "id": "gen-synthetic-math", "provider": upstream, "model": package_cfg.model,
                    "choices": [{"finish_reason": "stop", "message": {"content": json.dumps({"introduction": INTRO})}}],
                    "usage": {"prompt_tokens": 112, "completion_tokens": 20, "cost": 0.000123},
                })

            monkeypatch.setattr(worker, "request_provider", real_provider)
            monkeypatch.setattr(providers, "decrypt", lambda _: "synthetic-no-network-key")
            monkeypatch.setattr(providers.httpx, "Client", lambda **kw: actual_client(transport=httpx.MockTransport(intercept)))
            with DB() as reader:
                assert worker.claim(reader) == package_id
            worker.process(package_id)
            with DB() as reader:
                job = reader.get(Job, package_id)
                assert job.status == "completed", (job.error_code, job.error)
                assert len(calls) == 1
                packet = reader.get(SchoolDay, day_id).preparation
                assert packet["status"] == "ready" and not packet.get("auto_rounds")
                unit = reader.get(LearningUnit, job.result["unit_ids"][0])
                assert len(unit.questions) == 5 and unit.status == "not_started"
                assert reader.scalar(select(func.count()).select_from(PrivatePilotCall)) == 3
                unit_id = unit.id
                first_question = unit.questions[0]
            worker.process(package_id)
            assert len(calls) == 1
            base = f"/api/units/{unit_id}"
            token = "Bearer " + login.json()["token"]
            with TestClient(app, headers={**HEADERS, "Authorization": token}) as legacy_client:
                assert legacy_client.get(base).status_code == 426
            client_headers = {**HEADERS, "Authorization": token, "X-Schulpilot-Capabilities":
                "language-v1,grade-pdf-v1,visual-v1,messages-v1,exams-v1,adaptive_controller_v2,grouped-v1,learning-entry-v1,labs-v1"}
            with TestClient(app, headers=client_headers) as child_client:
                unopened = child_client.get(base)
                assert unopened.status_code == 200 and unopened.json()["status"] == "not_started", unopened.text
                assert len(unopened.json()["questions"]) == 5
                started = child_client.post(base + "/start")
                assert started.status_code == 200 and started.json()["status"] == "active", started.text
                qid = first_question["id"]
                reply = child_client.post(base + f"/questions/{qid}/answer",
                    json={"answer": first_question["answer"], "request_id": "pilot-synthetic-first-answer"})
                assert reply.status_code == 200 and reply.json()["outcome"] == "correct", reply.text
                assert child_client.post(base + "/pause").status_code == 200
            with TestClient(app, headers=client_headers) as reopened:
                read = reopened.get(base)
                assert read.status_code == 200, read.text
                question = next(q for q in read.json()["questions"] if q["id"] == qid)
                assert len(question["attempts"]) == 1 and question["attempts"][0]["outcome"] == "correct"
            with DB() as reader:
                assert reader.scalar(select(func.count()).select_from(PrivatePilotCall)) == 3
            assert len(calls) == 1
