"""Prove the two read-only boundaries against real synthetic persisted lineage."""
import hashlib
import json
from dataclasses import asdict, replace

import pytest
from fastapi import HTTPException
from schulpilot import commerce
from schulpilot.db import (
    DB,
    Child,
    Family,
    Job,
    Material,
    PrivatePilotCall,
    PrivatePilotGrant,
    ProviderConfig,
    SchoolDay,
    Session,
    Usage,
    now,
)
from schulpilot.material_review import KEY, VERSION, policy
from schulpilot.model_routing import policy_hash, select_route, selection
from schulpilot.private_pilot_decision import PhotoDecision
from schulpilot.private_pilot_exact_photo import FIRST, SECOND, exact_photo_proof, submitted_photo_evidence
from schulpilot.private_pilot_photo_scope import photo_binding
from schulpilot.private_pilot_route import photo_route
from schulpilot.source_lineage_models import SourceRevision
from sqlalchemy import func, select
from test_material_auto_review import mode
from test_model_routing import setup_policy
from test_pilot_trial_preview import candidate  # noqa: F401

DAY, RUN, PHOTO, LOGIN, WORK = (i * 32 for i in "defab")
IMAGE = b"synthetic notebook photo"
DIGEST = hashlib.sha256(IMAGE).hexdigest()
WRONG = hashlib.sha256(b"different synthetic notebook photo").hexdigest()


@pytest.fixture
def exact_photo_scenario(candidate, monkeypatch, tmp_path):  # noqa: F811
    req, _, _ = candidate
    stamp = int(now())
    family_id, child_id = req["family_id"], req["child_id"]
    setup_policy(family_id)
    mode()
    with DB.begin() as db:
        cfg = db.get(ProviderConfig, 1)
        cfg.openrouter_free_only = False
        snapshots = [select_route(cfg, "extract", snapshot={
            "policy_hash": policy_hash(cfg.routing_policy), "tier": tier, "reason": "synthetic",
        }) for tier in ("luna", "sol")]
        first, second = [photo_route(purpose, proposed, cfg) for purpose, proposed in zip(
            (FIRST, SECOND), snapshots, strict=True,
        )]
        assert first and second
        child = db.get(Child, child_id)
        scope = {"version": VERSION, "session_id": LOGIN, "user_id": child.user_id,
                 "family_id": family_id, "policy_revision": 2}
        scope["policy_revision"] = policy(db)["revision"]
        state = {"status": "processing", "phase": "extract", "job_id": WORK, "run_id": RUN,
                 "day_revision": 1, "sources": [{"id": PHOTO, "revision": 1}],
                 "session_id": LOGIN, "user_id": child.user_id, "family_id": family_id, "review_origin": scope}
        db.add(Session(id=LOGIN, user_id=child.user_id, token_hash=hashlib.sha256(b"local only").hexdigest(),
                       device="local fixture", expires=stamp + 900))
        db.add(SchoolDay(id=DAY, child_id=child_id, school_date="2026-12-10", stage="review",
                         revision=1, preparation=state))
        db.flush()
        db.add(Material(id=PHOTO, child_id=child_id, school_day_id=DAY, title="Local artificial notebook",
                        purpose="notebook", revision=1, image_digest=DIGEST))
        db.add(Job(id=WORK, child_id=child_id, kind="extract", payload={
            "school_day_id": DAY, "preparation_id": RUN, "material_id": PHOTO, "material_revision": 1,
            "auto_review_origin": scope,
        }, status="queued", idempotency=f"prepare:{RUN}:extract:{PHOTO}"))
        decision = PhotoDecision(family_id, child_id, req["owner_id"], stamp - 100, stamp + 900, 2,
                                 first.reserve_micros + second.reserve_micros,
                                 submitted_photo_evidence(DAY, 1, RUN, PHOTO, 1, DIGEST),
                                 first.digest, second.digest)
        db.add(PrivatePilotGrant(family_id=family_id, child_id=child_id, owner_user_id=req["owner_id"],
                                 starts=decision.starts, ends=decision.ends, call_limit=decision.call_limit,
                                 budget_micros=decision.budget_micros, decision_digest=decision.digest()))
    folder = tmp_path / "creds"
    folder.mkdir(mode=0o700)
    credential = folder / "schuleschlau-photo-pilot-v1"

    def write_record(record):
        next_file = folder / "next"
        next_file.write_text(json.dumps({"version": 1, **asdict(record)}))
        next_file.chmod(0o400)
        next_file.replace(credential)

    write_record(decision)
    monkeypatch.setenv("CREDENTIALS_DIRECTORY", str(folder))

    return decision, scope, snapshots, first, second, write_record, credential, stamp


def test_exact_private_photo_both_read_only_boundaries(exact_photo_scenario):
    decision, scope, snapshots, first, second, write_record, _credential, stamp = exact_photo_scenario
    family_id, child_id = decision.family_id, decision.child_id

    def evaluated(boundary):
        with DB() as db:
            proof = exact_photo_proof(db, WORK, snapshots[0], purpose=FIRST, boundary=boundary)
            assert db.scalar(select(func.count()).select_from(Usage)) == 0
            assert db.scalar(select(func.count()).select_from(PrivatePilotCall)) == 0
            assert not db.new and not db.dirty and not db.deleted
            return proof

    assert evaluated("reservation").decision == decision
    assert evaluated("dispatch") is None
    with DB.begin() as db:
        db.get(Job, WORK).status = "running"
    assert evaluated("reservation") is None
    assert evaluated("dispatch").binding.image_digest == DIGEST

    for boundary, status in (("reservation", "queued"), ("dispatch", "running")):
        with DB.begin() as db:
            db.get(Job, WORK).status = status
        assert evaluated(boundary).route == first
        with DB.begin() as db:
            db.get(Material, PHOTO).image_digest = WRONG
        with DB() as db:
            assert photo_binding(db, WORK).image_digest == WRONG
        assert evaluated(boundary) is None
        with DB.begin() as db:
            db.get(Material, PHOTO).image_digest = DIGEST
            day = db.get(SchoolDay, DAY)
            day.preparation = day.preparation | {"run_id": LOGIN}
            job = db.get(Job, WORK)
            job.payload = job.payload | {"preparation_id": LOGIN}
            job.idempotency = f"prepare:{LOGIN}:extract:{PHOTO}"
        with DB() as db:
            assert photo_binding(db, WORK) is not None
        assert evaluated(boundary) is None
        with DB.begin() as db:
            day = db.get(SchoolDay, DAY)
            day.preparation = day.preparation | {"run_id": RUN}
            job = db.get(Job, WORK)
            job.payload = job.payload | {"preparation_id": RUN}
            job.idempotency = f"prepare:{RUN}:extract:{PHOTO}"
            db.get(Session, LOGIN).revoked = True
        assert evaluated(boundary) is None
        with DB.begin() as db:
            db.get(Session, LOGIN).revoked = False
            grant = db.get(PrivatePilotGrant, family_id)
            grant.stopped_at = stamp
        assert evaluated(boundary) is None
        with DB.begin() as db:
            grant = db.get(PrivatePilotGrant, family_id)
            expired = replace(decision, ends=stamp - 1)
            grant.stopped_at, grant.ends, grant.decision_digest = None, expired.ends, expired.digest()
        write_record(expired)
        assert evaluated(boundary) is None
        with DB.begin() as db:
            grant = db.get(PrivatePilotGrant, family_id)
            grant.ends, grant.decision_digest = decision.ends, decision.digest()
        write_record(replace(decision, evidence_digest=WRONG))
        assert evaluated(boundary) is None
        write_record(decision)
        assert evaluated(boundary).binding.image_digest == DIGEST
    check_id, snapshot_id = "1" * 32, "2" * 32
    snapshot_digest = "3" * 64
    with DB.begin() as db:
        material = db.get(Material, PHOTO)
        material.status = "extracted"
        reading = db.get(Job, WORK)
        reading.status = "completed"
        reading.result = {"source_snapshot_id": snapshot_id}
        db.add(SourceRevision(id=snapshot_id, material_id=PHOTO, child_id=child_id, revision=1,
                              sequence=1, digest=snapshot_digest, cause="extract", snapshot={},
                              receipt={"job_id": WORK, "image_digest": DIGEST}))
        db.add(Job(id=check_id, child_id=child_id, kind="extract", payload={
            "school_day_id": DAY, "preparation_id": RUN, "material_id": PHOTO, "material_revision": 1,
            KEY: {"version": VERSION, "origin": scope, "image_digest": DIGEST,
                  "first_job_id": WORK, "snapshot_id": snapshot_id, "snapshot_digest": snapshot_digest},
        }, status="queued", idempotency=f"material-check:{PHOTO}:1"))
        day = db.get(SchoolDay, DAY)
        day.preparation = day.preparation | {"phase": "material_check", "job_id": check_id}
    for boundary, status in (("reservation", "queued"), ("dispatch", "running")):
        with DB.begin() as db:
            db.get(Job, check_id).status = status
        with DB() as db:
            exact = exact_photo_proof(db, check_id, snapshots[1], purpose=SECOND, boundary=boundary)
            assert exact.route == second and exact.binding.image_digest == DIGEST
            assert exact_photo_proof(db, check_id, snapshots[0], purpose=SECOND, boundary=boundary) is None
            assert exact_photo_proof(db, check_id, snapshots[1], purpose=FIRST, boundary=boundary) is None
        with DB.begin() as db:
            job = db.get(Job, check_id)
            job.payload = job.payload | {KEY: job.payload[KEY] | {"snapshot_digest": WRONG}}
        with DB() as db:
            assert exact_photo_proof(db, check_id, snapshots[1], purpose=SECOND, boundary=boundary) is None
        with DB.begin() as db:
            job = db.get(Job, check_id)
            job.payload = job.payload | {KEY: job.payload[KEY] | {"snapshot_digest": snapshot_digest}}
    with DB() as db, pytest.raises(HTTPException) as exc:
        commerce.usage_terms(db, db.get(Family, family_id), enforce=True)
    assert exc.value.status_code == 403


def test_real_wire_refuses_missing_or_replaced_record_after_claim(exact_photo_scenario, monkeypatch):
    from schulpilot import private_pilot_dispatch as dispatch
    from schulpilot import providers

    decision, _scope, snapshots, first, _second, write_record, credential, stamp = exact_photo_scenario
    prepared = snapshots[0]
    with DB.begin() as db:
        db.get(Job, WORK).status = "running"
    args = {"image_bytes": IMAGE, "quote": {
        "projected_micros": 1, "reserved_micros": first.reserve_micros,
    }, "expected_purpose": FIRST}
    assert dispatch.claim_dispatch(decision.family_id, WORK, prepared, decision, **args) is None
    with DB.begin() as db:
        assert db.get(PrivatePilotCall, WORK) is None
        db.add(Usage(family_id=decision.family_id, child_id=decision.child_id, job_id=WORK,
                     provider=prepared.provider, model=prepared.model, config_revision=prepared.revision,
                     function="extract", reserved_micros=first.reserve_micros, bucket_ids=[],
                     route_snapshot=selection(prepared),
                     reservation_key=policy_hash([decision.family_id, decision.child_id, WORK, "extract"])))
    write_record(replace(decision, evidence_digest=WRONG))
    assert dispatch.claim_dispatch(decision.family_id, WORK, prepared, decision, **args) is None
    with DB() as db:
        assert db.get(PrivatePilotCall, WORK) is None
    write_record(decision)
    original = dispatch.claim_dispatch
    claimed = []
    network = []

    def claim_then_delete(*positional, **kwargs):
        ticket = original(*positional, **kwargs)
        assert ticket is not None
        claimed.append(ticket)
        credential.unlink()
        return ticket

    def unexpected_http(*args, **kwargs):
        network.append(True)
        raise AssertionError("The missing protected decision must prevent the provider request")

    monkeypatch.setattr(dispatch, "claim_dispatch", claim_then_delete)
    monkeypatch.setattr(providers.httpx.Client, "post", unexpected_http)
    transport = dispatch.PhotoTransport(decision.family_id, WORK, decision)
    with pytest.raises(providers.ProviderError) as error:
        providers.request_provider(prepared, "extract", {}, IMAGE, _private_photo=transport)
    assert error.value.billing_result.telemetry["pre_dispatch"] is True
    assert error.value.billing_result.cost_micros == 0
    assert not network and len(claimed) == 1 and transport.result_ticket is None
    ticket = claimed[0]
    assert not dispatch.ready_to_send(ticket, prepared, image_bytes=IMAGE)
    with DB.begin() as db:
        assert not dispatch.lock_dispatch_result(db, ticket, prepared)
    # Even a replacement matching a new, otherwise active grant cannot
    # authorize the stale ticket when that decision names different evidence.
    replaced = replace(decision, evidence_digest=WRONG)
    with DB.begin() as db:
        db.get(PrivatePilotGrant, decision.family_id).decision_digest = replaced.digest()
    write_record(replaced)
    assert not dispatch.ready_to_send(ticket, prepared, image_bytes=IMAGE)
    with DB.begin() as db:
        assert not dispatch.lock_dispatch_result(db, ticket, prepared)
    # A correctly bound record can also expire after claim.
    expired = replace(decision, ends=stamp - 1)
    with DB.begin() as db:
        grant = db.get(PrivatePilotGrant, decision.family_id)
        grant.ends, grant.decision_digest = expired.ends, expired.digest()
    write_record(expired)
    assert not dispatch.ready_to_send(ticket, prepared, image_bytes=IMAGE)
    with DB.begin() as db:
        assert not dispatch.lock_dispatch_result(db, ticket, prepared)
        assert db.get(PrivatePilotCall, WORK).charged_micros == first.reserve_micros
        assert db.get(Job, WORK).result is None
