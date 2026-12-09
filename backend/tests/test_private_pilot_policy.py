"""Pure scope lookup on isolated databases; never adds an application entitlement."""
import pytest
from fastapi import HTTPException
from schulpilot import commerce
from schulpilot.db import DB, Child, Family, FamilyTrial, Membership, User
from schulpilot.private_pilot_policy import Scope, current_scope
from sqlalchemy import event, select
from test_pilot_trial_preview import _grant, candidate  # noqa: F401


def _check(db, request, purpose="notebook_first_read", when=1000):
    return current_scope(db, request["family_id"], request["child_id"], purpose, current=when)


def test_current_scope_only_grants_a_read_only_result(candidate):  # noqa: F811
    request, _, _ = candidate
    with DB.begin() as db:
        db.add(_grant(request, starts=1000, ends=2000))
    with DB() as db:
        for purpose in ("notebook_first_read", "notebook_countercheck", "notebook_package", "notebook_coach"):
            assert _check(db, request, purpose) == Scope(1000, 2000, 8, 400_000)
        assert _check(db, request, when=999) is None
        assert _check(db, request, when=1999) is not None
        assert _check(db, request, when=2000) is None
        assert _check(db, request, "notebook_tutor") is None
        assert _check(db, request, []) is None
        assert _check(db, request, when=True) is None
        assert _check(db, request | {"family_id": "1"*32}) is None
        assert _check(db, request | {"child_id": "2"*32}) is None
        with pytest.raises(HTTPException) as exc:
            commerce.usage_terms(db, db.get(Family, request["family_id"]), enforce=True)
        assert exc.value.status_code == 403
        assert not db.new and not db.dirty and not db.deleted


@pytest.mark.parametrize("change", ["stopped", "wrong_family", "fake_digest", "owner_disabled", "owner_unverified",
                                    "owner_no_longer_owner", "child_disabled", "different_grade", "second_child",
                                    "regular_trial", "legacy", "synthetic", "expired_family"])
def test_scope_denies_changed_family_or_grant(candidate, change):  # noqa: F811
    request, _, _ = candidate
    with DB.begin() as db:
        terms = {"starts": 1000, "ends": 2000}
        if change == "stopped":
            terms["stopped_at"] = 1001
        if change == "wrong_family":
            other = Family(name="Synthetic second", commerce_required=True)
            db.add(other)
            db.flush()
            terms["family_id"] = other.id
        if change == "fake_digest":
            terms["decision_digest"] = "z" * 64
        db.add(_grant(request, **terms))
        if change in {"owner_disabled", "owner_unverified"}:
            owner = db.get(User, request["owner_id"])
            if change == "owner_disabled":
                owner.disabled = True
            else:
                owner.verified = False
        if change == "owner_no_longer_owner":
            db.scalar(select(Membership).where(Membership.user_id == request["owner_id"],
                                               Membership.family_id == request["family_id"])).permission = "manage"
        if change in {"child_disabled", "different_grade"}:
            child = db.get(Child, request["child_id"])
            if change == "child_disabled":
                db.get(User, child.user_id).disabled = True
            else:
                child.grade = 7
        if change == "second_child":
            learner = User(role="child", username="fixture-second", display_name="Synthetic",
                           password_hash="synthetic", verified=True)
            db.add(learner)
            db.flush()
            db.add(Child(family_id=request["family_id"], user_id=learner.id, grade=6))
        if change == "regular_trial":
            db.add(FamilyTrial(family_id=request["family_id"], child_limit=1, call_limit=1, budget_micros=1))
        family = db.get(Family, request["family_id"])
        if change == "legacy":
            family.commerce_required = False
        elif change == "synthetic":
            family.synthetic = True
        elif change == "expired_family":
            family.expires = 999
    with DB() as db:
        assert _check(db, request, when=1001) is None
        if change == "wrong_family":
            assert _check(db, request | {"family_id": terms["family_id"]}, when=1001) is None


def test_scope_reads_without_flushing_unrelated_pending_data(candidate):  # noqa: F811
    request, _, _ = candidate
    with DB.begin() as db:
        db.add(_grant(request, starts=1000, ends=2000))
    with DB() as db:
        connection = db.connection()
        commands = []

        def observe(_conn, _cursor, statement, _params, _context, _many):
            commands.append(statement.lstrip().split()[0].upper())

        event.listen(connection, "before_cursor_execute", observe)
        try:
            draft = Family(name="Unrelated pending row")
            db.add(draft)
            assert _check(db, request) is not None
            assert draft in db.new and commands == ["SELECT"]
        finally:
            event.remove(connection, "before_cursor_execute", observe)
