"""Approving a route never substitutes for the ordinary saved cost reservation."""
from copy import deepcopy
from dataclasses import replace

import pytest
from schulpilot.db import DB, PrivatePilotGrant, ProviderConfig, Usage
from schulpilot.model_routing import selection
from schulpilot.private_pilot_package_reservation import approved_reservation
from schulpilot.private_pilot_package_selection import PackageSelection
from schulpilot.private_pilot_route import package_route
from test_pilot_trial_preview import candidate  # noqa: F401
from test_private_pilot_package_calls import MATH, package_calls  # noqa: F401
from test_private_pilot_package_route import prepared as prepare_route
from test_private_pilot_package_selection import prepared  # noqa: F401
from test_private_pilot_route import configs


@pytest.fixture
def reservation(prepared):  # noqa: F811
    family, decision, scoped = prepared
    with DB.begin() as db:
        cfg = db.get(ProviderConfig, 1)
        desired = configs()
        for column in ProviderConfig.__table__.columns:
            if column.name in vars(desired):
                setattr(cfg, column.name, getattr(desired, column.name))
        request = prepare_route(cfg)
        proof = package_route(request, cfg)
        decision = replace(decision, package_route=proof.digest, budget_micros=100_000)
        grant = db.get(PrivatePilotGrant, family)
        grant.budget_micros = decision.budget_micros
        grant.decision_digest = decision.digest()
        usage = Usage(family_id=family, child_id=decision.child_id, job_id=MATH,
                      provider=request.provider, model=request.model, config_revision=request.revision,
                      function="package", reserved_micros=proof.reserve_micros, bucket_ids=[],
                      route_snapshot={**selection(request), "child_cost_control": {"synthetic": True}})
        db.add(usage)
        db.flush()
        usage_id = usage.id
    return PackageSelection(scoped, decision), request, proof, usage_id


def test_exact_cost_reservation_matches_without_writes(reservation):
    selected, request, proof, row_id = reservation
    with DB() as db:
        assert approved_reservation(db, selected, request) == proof
        assert db.get(Usage, row_id).status == "reserved"
        assert not db.new and not db.dirty and not db.deleted


@pytest.mark.parametrize("reason", ["missing", "duplicate", "changed"])
def test_missing_duplicate_or_changed_normal_reservation_denied(reservation, reason):
    selected, request, _, row_id = reservation
    with DB.begin() as db:
        row = db.get(Usage, row_id)
        if reason == "missing":
            db.delete(row)
        elif reason == "duplicate":
            fields = ("family_id", "child_id", "job_id", "provider", "model", "config_revision", "function",
                      "reserved_micros", "bucket_ids", "route_snapshot")
            db.add(Usage(**{field: getattr(row, field) for field in fields}))
        else:
            row.reserved_micros -= 1
    with DB() as db:
        assert approved_reservation(db, selected, request) is None


def test_changed_snapshot_or_status_does_not_match(reservation):
    selected, request, proof, row_id = reservation
    with DB() as db:
        row = db.get(Usage, row_id)
        original = deepcopy(row.route_snapshot)
        row.route_snapshot = {**original, "tier": "sol"}
        db.flush()
        assert approved_reservation(db, selected, request) is None
        row.route_snapshot = original
        row.status = "failed"
        db.flush()
        assert approved_reservation(db, selected, request) is None
        row.status = "reserved"
        db.flush()
        assert approved_reservation(db, selected, request) == proof
