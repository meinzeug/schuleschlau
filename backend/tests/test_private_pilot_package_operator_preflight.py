"""Exercise the local authorization preview without staging or transport."""
import json
from dataclasses import asdict, replace

import pytest
from schulpilot import private_pilot_package_preflight as gate
from schulpilot.db import DB, PrivatePilotCall, PrivatePilotGrant, ProviderConfig
from schulpilot.private_pilot_decision import MathPackageDecision
from schulpilot.private_pilot_route import package_route
from test_pilot_trial_preview import candidate  # noqa: F401
from test_private_pilot_package_calls import package_calls  # noqa: F401
from test_private_pilot_package_preflight import assert_no_admission, before_package  # noqa: F401
from test_private_pilot_package_route import prepared as prepare_route
from test_private_pilot_route import configs


def record(decision):
    return json.dumps({"version": 2, **asdict(decision)}).encode()


@pytest.fixture
def approved(before_package, monkeypatch):  # noqa: F811
    family, source = before_package
    monkeypatch.setattr(gate, "_locked_submitter_is_current", lambda _db, _scope: True)
    with DB.begin() as db:
        live = db.get(ProviderConfig, 1)
        fresh = configs()
        for col in ProviderConfig.__table__.columns:
            if col.name in vars(fresh):
                setattr(live, col.name, getattr(fresh, col.name))
        prepared = prepare_route(live)
        route = package_route(prepared, live)
        grant = db.get(PrivatePilotGrant, family)
        decision = MathPackageDecision(family, grant.child_id, grant.owner_user_id, grant.starts, grant.ends,
                                       grant.call_limit, route.reserve_micros + 40, "1"*64, "2"*64, "3"*64, route.digest)
        grant.budget_micros = decision.budget_micros
        grant.decision_digest = decision.digest()
    return family, source, prepared, decision, route


def test_exact_operator_route_and_shared_budget_are_checked_without_admission(approved):
    family, source, prepared, decision, route = approved
    with DB.begin() as db:
        preview = gate.preview_pending_package(db, family, source, prepared, load_record=lambda: record(decision))
        assert preview and preview.decision == decision and preview.route == route and preview.scope.source == source
    assert_no_admission()


@pytest.mark.parametrize("reason", ["record", "route", "budget", "stop", "source", "sender"])
def test_rejected_preview_never_admits(approved, monkeypatch, reason):
    family, source, prepared, decision, _ = approved
    must_not_read = reason in {"stop", "source", "sender"}
    with DB.begin() as db:
        if reason == "route":
            db.get(ProviderConfig, 1).revision += 1
        elif reason == "budget":
            db.get(PrivatePilotCall, source.first_job_id).charged_micros += 1
        elif reason == "stop":
            db.get(PrivatePilotGrant, family).stopped_at = 1003
        elif reason == "source":
            source = replace(source, revision=source.revision + 1)
        elif reason == "sender":
            monkeypatch.setattr(gate, "_locked_submitter_is_current", lambda *_: False)
        elif reason == "record":
            decision = replace(decision, evidence_digest="4"*64)

    def load():
        assert not must_not_read, "denied candidates must not read the operator record"
        return record(decision)

    with DB.begin() as db:
        assert gate.preview_pending_package(db, family, source, prepared, load_record=load) is None
    assert_no_admission()


def test_preview_checks_expiry_again_after_provider_lock(approved, monkeypatch):
    family, source, prepared, decision, _ = approved
    instants = iter((1003, 1100))
    monkeypatch.setattr(gate, "now", lambda: next(instants))
    with DB.begin() as db:
        assert gate.preview_pending_package(db, family, source, prepared, load_record=lambda: record(decision)) is None
    assert_no_admission()
