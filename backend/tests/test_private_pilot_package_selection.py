"""Guard the narrow selection boundary with an isolated DB and artificial approvals."""
import json
from dataclasses import asdict, replace

import pytest
from schulpilot import private_pilot_package_selection as selection
from schulpilot.db import DB, Job, PrivatePilotGrant
from schulpilot.private_pilot_decision import MathPackageDecision, PhotoDecision
from schulpilot.private_pilot_policy import current_scope
from test_pilot_trial_preview import candidate  # noqa: F401
from test_private_pilot_package_calls import MATH, package_calls  # noqa: F401


@pytest.fixture
def prepared(package_calls, monkeypatch):  # noqa: F811
    family, bindings = package_calls
    with DB.begin() as db:
        grant = db.get(PrivatePilotGrant, family)
        decision = MathPackageDecision(family, grant.child_id, grant.owner_user_id, grant.starts, grant.ends,
                                       grant.call_limit, grant.budget_micros, "1"*64, "2"*64, "3"*64, "4"*64)
        grant.decision_digest = decision.digest()
        terms = current_scope(db, family, grant.child_id, "notebook_package", current=1003)
    scoped = selection.ScopedPackage(bindings[MATH], terms)
    monkeypatch.setattr(selection, "package_scope", lambda *_: scoped)
    return family, decision, scoped


def raw(decision, version=2):
    return json.dumps({"version": version, **asdict(decision)}).encode()


def not_called():
    pytest.fail("Should not access the operator record for this job")


def test_exact_scope_loads_only_version_two(prepared):
    family, decision, scoped = prepared
    with DB() as db:
        assert selection.select_package(db, MATH, load_record=lambda: raw(decision)) == selection.PackageSelection(
            scoped, decision
        )
        with pytest.raises(selection.PrivatePackageNotPermitted):
            selection.select_package(db, MATH, load_record=lambda: None)
        with pytest.raises(selection.PrivatePackageNotPermitted):
            selection.select_package(db, MATH, load_record=lambda: raw(replace(decision, package_route="0"*64)))
    fields = asdict(decision)
    fields.pop("package_route")
    v1 = PhotoDecision(**fields)
    with DB.begin() as db:
        db.get(PrivatePilotGrant, family).decision_digest = v1.digest()
    with DB() as db, pytest.raises(selection.PrivatePackageNotPermitted):
        selection.select_package(db, MATH, load_record=lambda: raw(v1, 1))


def test_ordinary_package_without_grant_does_not_read_credential(candidate):  # noqa: F811
    request, _, _ = candidate
    with DB.begin() as db:
        db.add(Job(id=MATH, child_id=request["child_id"], kind="package", status="running",
                   payload={}, idempotency="synthetic-ordinary-package"))
    with DB() as db:
        assert selection.select_package(db, MATH, load_record=not_called) is None


@pytest.mark.parametrize("reason", ["missing", "foreign", "queued", "other-kind"])
def test_scoped_rejection_never_reads_or_falls_through(prepared, monkeypatch, reason):
    _, _, scoped = prepared
    if reason == "missing":
        monkeypatch.setattr(selection, "package_scope", lambda *_: None)
    elif reason == "foreign":
        other = replace(scoped, binding=replace(scoped.binding, family_id="0"*32))
        monkeypatch.setattr(selection, "package_scope", lambda *_: other)
    else:
        with DB.begin() as db:
            job = db.get(Job, MATH)
            if reason == "queued":
                job.status = "queued"
            else:
                job.kind = "extract"
    with DB() as db, pytest.raises(selection.PrivatePackageNotPermitted):
        selection.select_package(db, MATH, load_record=not_called)
