"""Private pilot preview: no account changes in any branch."""
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from schulpilot import commerce, pilot_trial_preview
from schulpilot.beta_models import BetaApplication
from schulpilot.db import DB, Child, Family, FamilyTrial, Job, PrivatePilotGrant, now
from sqlalchemy import event
from sqlalchemy.exc import IntegrityError


@pytest.fixture
def candidate(household, monkeypatch):
    parent, child = household
    family_id = parent["families"][0]["id"]
    request = {"family_id": family_id, "owner_id": parent["id"], "child_id": child["id"],
               "days": 2, "calls": 8, "budget_micros": 400_000}
    with DB.begin() as db:
        db.get(Family, family_id).commerce_required = True
    site = SimpleNamespace(operator_name="Artificial", operator_address="Synthetic",
                           operator_support_email="fixture@example.org", operator_phone="Fixture",
                           mail_ready=True, real_data_approved=True, privacy_evidence="Synthetic evidence",
                           default_call_limit=10, default_budget_micros=500_000)
    config = commerce.StoreSettings()
    monkeypatch.setattr(pilot_trial_preview, "runtime_settings", lambda *_args, **_kw: site)
    monkeypatch.setattr(commerce, "runtime_settings", lambda *_args, **_kw: site)
    monkeypatch.setattr(commerce, "store", lambda _db: (config, 1))
    return request, site, config


def test_preview_is_read_only_and_cannot_approve_or_enroll(candidate):
    request, _, _ = candidate
    statements = []

    def sql(_conn, _cursor, statement, _parameters, _context, _executemany):
        assert statement.lstrip().upper().startswith("SELECT")
        statements.append(statement)

    with DB() as db:
        connection = db.connection()
        event.listen(connection, "before_cursor_execute", sql)
        try:
            result = pilot_trial_preview.preview(db, request)
            assert result["household_checks_passed"] and result["blockers"] == []
            assert result["enrollment_performed"] is False
            assert len(result["manual_checks"]) == 4 and statements
            assert not set(request[key] for key in ("family_id", "owner_id", "child_id")) & set(map(str, result.values()))
            assert db.get(FamilyTrial, request["family_id"]) is None
            assert not db.new and not db.dirty and not db.deleted
        finally:
            event.remove(connection, "before_cursor_execute", sql)


@pytest.mark.parametrize(("fault", "blocker"), [
    ("wrong_owner", "household_unavailable"),
    ("legacy_family", "household_unavailable"),
    ("wrong_child", "one_selected_grade_six_child_required"),
    ("wrong_grade", "one_selected_grade_six_child_required"),
    ("existing_trial", "existing_access_or_pending_work"),
    ("beta", "existing_access_or_pending_work"),
    ("job", "existing_access_or_pending_work"),
    ("public_trial", "private_trial_environment_unready"),
    ("privacy", "data_processing_unapproved"),
    ("limits", "requested_limits_above_site_limits"),
])
def test_preflight_separates_existing_entitlements_and_scope(candidate, fault, blocker):
    request, site, config = candidate
    with DB.begin() as db:
        if fault == "wrong_owner":
            request["owner_id"] = "0" * 32
        elif fault == "legacy_family":
            db.get(Family, request["family_id"]).commerce_required = False
        elif fault == "wrong_child":
            request["child_id"] = "0" * 32
        elif fault == "wrong_grade":
            db.get(Child, request["child_id"]).grade = 7
        elif fault == "existing_trial":
            stamp = int(now())
            db.add(FamilyTrial(family_id=request["family_id"], owner_user_id=request["owner_id"],
                               starts=stamp, ends=stamp + 30 * commerce.DAY,
                               call_limit=8, budget_micros=200_000, child_limit=1))
        elif fault == "beta":
            db.add(BetaApplication(family_id=request["family_id"], user_id=request["owner_id"], status="pending"))
        elif fault == "job":
            db.add(Job(child_id=request["child_id"], kind="package", payload={}, status="queued", idempotency="pilot-preview-queued"))
        elif fault == "public_trial":
            config.trial_enabled = True
        elif fault == "privacy":
            site.real_data_approved = False
        elif fault == "limits":
            request["calls"] = 20
    with DB() as db:
        result = pilot_trial_preview.preview(db, request)
        assert not result["household_checks_passed"] and result["enrollment_performed"] is False
        assert blocker in result["blockers"]


@pytest.mark.parametrize("changes", [{"days": 8}, {"days": True}, {"calls": 0}, {"budget_micros": -1}])
def test_preview_refuses_unbounded_terms(candidate, changes):
    request, _, _ = candidate
    with pytest.raises(ValueError), DB() as db:
        pilot_trial_preview.preview(db, request | changes)


def _grant(request, **changes):
    stamp = int(now())
    return PrivatePilotGrant(**({"family_id": request["family_id"], "owner_user_id": request["owner_id"],
                                 "child_id": request["child_id"], "starts": stamp, "ends": stamp + 86400,
                                 "call_limit": 8, "budget_micros": 400_000,
                                 "decision_digest": "a" * 64} | changes))


def test_pilot_record_blocks_repeat_preview_but_does_not_authorize_ai(candidate):
    request, _, _ = candidate
    with DB.begin() as db:
        db.add(_grant(request))
    with DB() as db:
        result = pilot_trial_preview.preview(db, request)
        assert not result["enrollment_performed"]
        assert result["blockers"] == ["existing_access_or_pending_work"]
        family = db.get(Family, request["family_id"])
        assert commerce.current_trial(db, family) is None
        with pytest.raises(HTTPException) as exc:
            commerce.usage_terms(db, family, enforce=True)
        assert exc.value.status_code == 403


@pytest.mark.parametrize("changes", [
    {"starts": 0, "ends": 1},
    {"starts": 1000, "ends": 1000},
    {"starts": 1000, "ends": 605801},
    {"call_limit": 0},
    {"budget_micros": 0},
    {"decision_digest": "short"},
    {"starts": 1000, "ends": 2000, "stopped_at": 2000},
    {"starts": 1000, "ends": 2000, "stopped_at": 999},
])
def test_private_pilot_schema_rejects_out_of_scope_stored_terms(candidate, changes):
    request, _, _ = candidate
    with DB() as db:
        with pytest.raises(IntegrityError):
            with db.begin():
                db.add(_grant(request, **changes))
