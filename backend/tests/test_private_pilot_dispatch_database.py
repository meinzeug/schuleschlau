"""Combine the dispatch decision with real isolated grant, route and charge tables."""
import hashlib
from dataclasses import replace

import pytest
from schulpilot import private_pilot_calls as calls
from schulpilot import private_pilot_dispatch as dispatch
from schulpilot.db import DB, FamilyTrial, Job, PrivatePilotCall, PrivatePilotGrant, ProviderConfig, now
from schulpilot.model_routing import policy_hash, select_route
from schulpilot.private_pilot_decision import PhotoDecision
from schulpilot.private_pilot_photo_scope import PhotoBinding
from schulpilot.private_pilot_route import photo_route
from test_model_routing import setup_policy
from test_pilot_trial_preview import candidate  # noqa: F401

IMAGE = b"artificial image"
JOB = "b" * 32
FIRST, SECOND = "notebook_first_read", "notebook_countercheck"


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
    binding = PhotoBinding(family, child, FIRST, "2"*32, 1, hashlib.sha256(IMAGE).hexdigest())
    # Earlier source-lineage integration tests exercise the real binding
    # query; this fixture isolates its composition with real grant/accounting.
    for module in (calls, dispatch):
        monkeypatch.setattr(module, "photo_binding", lambda _db, job: binding if job == JOB else None)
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
