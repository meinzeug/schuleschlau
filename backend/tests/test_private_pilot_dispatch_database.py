"""Combine the dispatch decision with real isolated grant, route and charge tables."""
import hashlib
from dataclasses import replace

import pytest
from schulpilot import private_pilot_calls as calls
from schulpilot import private_pilot_dispatch as dispatch
from schulpilot import private_pilot_photo_reservation as reservation
from schulpilot.db import DB, FamilyTrial, Job, PrivatePilotCall, PrivatePilotGrant, ProviderConfig, Usage, now
from schulpilot.model_routing import policy_hash, select_route, selection
from schulpilot.private_pilot_decision import PhotoDecision, matches_photo_decision
from schulpilot.private_pilot_exact_photo import ExactPhotoProof
from schulpilot.private_pilot_photo_scope import PhotoBinding
from schulpilot.private_pilot_policy import current_scope
from schulpilot.private_pilot_route import photo_route
from test_model_routing import setup_policy
from test_pilot_trial_preview import candidate  # noqa: F401

IMAGE = b"artificial image"
JOB = "b" * 32
FIRST, SECOND = "notebook_first_read", "notebook_countercheck"


def _composition_proof(db, job_id, prepared, *, purpose, boundary, bindings, decision):
    """Use a synthetic lineage binding here; the separate wire test uses real lineage."""
    assert boundary == "dispatch"
    job = db.get(Job, job_id, populate_existing=True)
    source = bindings.get(job_id)
    if (job is None or job.status != "running" or source is None or source.purpose != purpose
            or current_scope(db, *source.purpose_key()) is None):
        return None
    route = photo_route(purpose, prepared, db.get(ProviderConfig, 1, populate_existing=True))
    grant = db.get(PrivatePilotGrant, source.family_id, populate_existing=True)
    if not matches_photo_decision(grant, decision, route):
        return None
    return ExactPhotoProof(decision, source, route)


def _reserve_for_fixture(db, family, child, job, prepared, route):
    db.add(Usage(family_id=family, child_id=child, job_id=job, provider=prepared.provider,
                 model=prepared.model, config_revision=prepared.revision, function="extract",
                 reserved_micros=route.reserve_micros, bucket_ids=[], route_snapshot=selection(prepared),
                 reservation_key=policy_hash([family, child, job, "extract"])))


@pytest.mark.parametrize("reason", ["operator_stop", "route_revision", "job_cancelled", "valid"])
def test_dispatch_with_real_accounting_refuses_late_change(candidate, monkeypatch, reason):  # noqa: F811
    request, _, _ = candidate
    family, child = request["family_id"], request["child_id"]
    setup_policy(family)
    stamp = int(now())
    with DB.begin() as db:
        cfg = db.get(ProviderConfig, 1)
        cfg.openrouter_free_only = False
        snapshots = [
            select_route(cfg, "extract", snapshot={
                "policy_hash": policy_hash(cfg.routing_policy), "tier": tier, "reason": "synthetic",
            }) for tier in ("luna", "sol")
        ]
        prepared, _ = snapshots
        first, second = [photo_route(purpose, proposed, cfg) for purpose, proposed in zip(
            (FIRST, SECOND), snapshots, strict=True,
        )]
        assert first is not None and second is not None
        decision = PhotoDecision(family, child, request["owner_id"], stamp-100, stamp+100,
                                 2, 60_000, "a"*64, first.digest, second.digest)
        db.add(PrivatePilotGrant(family_id=family, child_id=child, owner_user_id=request["owner_id"],
            starts=decision.starts, ends=decision.ends, call_limit=decision.call_limit,
            budget_micros=decision.budget_micros, decision_digest=decision.digest()))
        db.add(Job(id=JOB, child_id=child, kind="extract", payload={},
                   status="running", idempotency="synthetic-pilot-writer"))
        _reserve_for_fixture(db, family, child, JOB, prepared, first)
    binding = PhotoBinding(family, child, FIRST, "2"*32, 1, hashlib.sha256(IMAGE).hexdigest())
    # Earlier source-lineage integration tests exercise the real binding
    # query; this fixture isolates its composition with real grant/accounting.
    monkeypatch.setattr(calls, "photo_binding", lambda _db, job: binding if job == JOB else None)
    monkeypatch.setattr(reservation, "exact_photo_proof", lambda db, job, prepared, *, purpose, boundary, load_record: _composition_proof(
        db, job, prepared, bindings={JOB: binding}, decision=decision, purpose=purpose, boundary=boundary,
    ))
    quote = {"projected_micros": 8765, "reserved_micros": first.reserve_micros}
    # The first-read job must not be charged when entered as a countercheck.
    assert dispatch.claim_dispatch(
        family, JOB, prepared, decision, image_bytes=IMAGE, quote=quote, expected_purpose=SECOND,
    ) is None
    with DB.begin() as db:
        assert db.get(PrivatePilotCall, JOB) is None
    # Same bytes, same purpose, but an independently revised source cannot spend.
    monkeypatch.setattr(calls, "photo_binding", lambda _db, _job: replace(binding, revision=2))
    assert dispatch.claim_dispatch(
        family, JOB, prepared, decision, image_bytes=IMAGE, quote=quote, expected_purpose=FIRST,
    ) is None
    with DB.begin() as db:
        assert db.get(PrivatePilotCall, JOB) is None
    monkeypatch.setattr(calls, "photo_binding", lambda _db, job: binding if job == JOB else None)
    ticket = dispatch.claim_dispatch(family, JOB, prepared, decision, image_bytes=IMAGE, quote=quote, expected_purpose=FIRST)
    assert ticket and dispatch.ready_to_send(ticket, prepared, image_bytes=IMAGE)
    assert dispatch.claim_dispatch(family, JOB, prepared, decision, image_bytes=IMAGE, quote=quote, expected_purpose=FIRST) is None
    transport = dispatch.PhotoTransport(family, JOB, decision)
    with DB.begin() as db:
        assert transport.publication_job(db, prepared, countercheck=False) is None
    transport.result_ticket = ticket
    with DB() as db:
        assert transport.publication_job(db, prepared, countercheck=False) is None
    with DB.begin() as db:
        assert transport.publication_job(db, prepared, countercheck=True) is None
        assert transport.publication_job(db, prepared, countercheck=False).id == JOB
    with DB.begin() as db:
        if reason == "operator_stop":
            db.get(PrivatePilotGrant, family).stopped_at = stamp
        elif reason == "route_revision":
            db.get(ProviderConfig, 1).revision += 1
        elif reason == "job_cancelled":
            db.get(Job, JOB).status = "failed"
    if reason in {"operator_stop", "route_revision"}:
        assert not dispatch.ready_to_send(ticket, prepared, image_bytes=IMAGE)
    with DB.begin() as db:
        job = transport.publication_job(db, prepared, countercheck=False)
        if reason == "valid":
            assert job is not None
            job.result = {"artificial": True}
            job.status = "completed"
        else:
            assert job is None
    with DB() as db:
        assert db.get(Job, JOB).result == ({"artificial": True} if reason == "valid" else None)
        assert db.get(PrivatePilotCall, JOB).charged_micros == first.reserve_micros
        assert db.get(FamilyTrial, family) is None


def test_exactly_two_scoped_photo_transports_without_replay(candidate, monkeypatch):  # noqa: F811
    request, _, _ = candidate
    family, child = request["family_id"], request["child_id"]
    setup_policy(family)
    stamp = int(now())
    ids = ("b" * 32, "c" * 32, "d" * 32)
    digest = hashlib.sha256(IMAGE).hexdigest()
    purposes = (FIRST, SECOND)
    bindings = {
        job: PhotoBinding(family, child, phase, "2" * 32, 1, digest)
        for job, phase in zip(ids, (*purposes, SECOND), strict=True)
    }
    with DB.begin() as db:
        cfg = db.get(ProviderConfig, 1)
        cfg.openrouter_free_only = False
        proposed = [
            select_route(cfg, "extract", snapshot={
                "policy_hash": policy_hash(cfg.routing_policy), "tier": tier, "reason": "synthetic",
            }) for tier in ("luna", "sol")
        ]
        routes = [photo_route(phase, settings, cfg)
                  for phase, settings in zip(purposes, proposed, strict=True)]
        assert all(routes)
        first, second = routes
        total = first.reserve_micros + second.reserve_micros
        decision = PhotoDecision(family, child, request["owner_id"], stamp - 100, stamp + 100,
                                 2, total, "a" * 64, first.digest, second.digest)
        db.add(PrivatePilotGrant(family_id=family, child_id=child, owner_user_id=request["owner_id"],
                                 starts=decision.starts, ends=decision.ends, call_limit=2,
                                 budget_micros=total, decision_digest=decision.digest()))
        for job in ids:
            db.add(Job(id=job, child_id=child, kind="extract", payload={},
                       status="running", idempotency=f"synthetic-photo-{job}"))
        for job, prepared, route in zip(ids, (*proposed, proposed[-1]), (*routes, second), strict=True):
            _reserve_for_fixture(db, family, child, job, prepared, route)

    # Keep route, grants, billing and transport real; only source binding and
    # network data are synthetic in this accounting-focused test.
    monkeypatch.setattr(calls, "photo_binding", lambda _db, job: bindings.get(job))
    monkeypatch.setattr(reservation, "exact_photo_proof", lambda db, job, prepared, *, purpose, boundary, load_record: _composition_proof(
        db, job, prepared, bindings=bindings, decision=decision, purpose=purpose, boundary=boundary,
    ))
    for index, (job, route, settings) in enumerate(zip(ids[:2], routes, proposed, strict=True)):
        transport = dispatch.PhotoTransport(family, job, decision)
        args = {"image_bytes": IMAGE, "countercheck": bool(index),
                "quote": {"projected_micros": 1, "reserved_micros": route.reserve_micros}}
        assert transport.permit(settings, **args)
        assert not transport.permit(settings, **args)
        assert not dispatch.PhotoTransport(family, job, decision).permit(settings, **args)
    third = dispatch.PhotoTransport(family, ids[2], decision)
    assert not third.permit(proposed[1], image_bytes=IMAGE, countercheck=True,
                            quote={"projected_micros": 1, "reserved_micros": second.reserve_micros})
    with DB() as db:
        assert db.get(PrivatePilotCall, ids[2]) is None
        checks = [db.get(PrivatePilotCall, job) for job in ids[:2]]
        assert tuple(row.purpose for row in checks) == purposes
        assert sum(row.charged_micros for row in checks) == total
        assert db.get(FamilyTrial, family) is None
