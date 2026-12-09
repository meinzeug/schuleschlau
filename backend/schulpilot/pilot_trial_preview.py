"""Read-only checks for the smallest supervised pilot.

A passing preview cannot enroll a household, record consent, waive an operator
decision, or prove that a deployed release and its fallback enforce the scope.
"""
import re

from sqlalchemy import select

from . import commerce
from .beta_models import BetaApplication
from .config import runtime_settings
from .db import BankOrder, Child, Family, FamilyTrial, Job, Membership, PrivatePilotGrant, User

_MAX_DAYS = 7
_IDS = ("family_id", "owner_id", "child_id")
_TERMS = ("days", "calls", "budget_micros")
_MANUAL = (
    "documented_family_opt_in",
    "approved_material_and_provider_scope",
    "verified_device_and_operator_decision",
    "verified_expiry_stop_and_supported_rollback",
)


def preview(db, request):
    """Check only the supplied household; return generic blockers, never identifiers."""
    if (not isinstance(request, dict) or set(request) != {*_IDS, *_TERMS}
            or any(not isinstance(request[key], str) or not re.fullmatch(r"[a-f0-9]{32}", request[key]) for key in _IDS)
            or len({request[key] for key in _IDS}) != len(_IDS)
            or any(type(request[key]) is not int or request[key] < 1 for key in _TERMS)
            or request["days"] > _MAX_DAYS):
        raise ValueError("Keine eindeutige, begrenzte Pilotvorprüfung angegeben.")

    family_id, owner_id, child_id = (request[key] for key in _IDS)
    family = db.execute(select(Family.synthetic, Family.commerce_required, Family.expires).where(
        Family.id == family_id)).one_or_none()
    owner = db.scalar(select(Membership.id).join(User, User.id == Membership.user_id).where(
        Membership.family_id == family_id, Membership.user_id == owner_id, Membership.permission == "owner",
        User.role == "parent", User.verified.is_(True), User.disabled.is_(False)))
    if (not family or family.synthetic or not family.commerce_required
            or family.expires is not None or not owner):
        # Do not distinguish a wrong account from an unavailable household.
        return _result(["household_unavailable"])

    blockers = []
    children = db.execute(select(Child.id, Child.grade, User.role, User.disabled).join(
        User, User.id == Child.user_id).where(Child.family_id == family_id).limit(2)).all()
    if (len(children) != 1 or children[0].id != child_id or children[0].grade != 6
            or children[0].role != "child" or children[0].disabled):
        blockers.append("one_selected_grade_six_child_required")
    if (db.scalar(select(PrivatePilotGrant.family_id).where(PrivatePilotGrant.family_id == family_id))
            or db.scalar(select(FamilyTrial.family_id).where(FamilyTrial.family_id == family_id))
            or db.scalar(select(BankOrder.id).where(BankOrder.family_id == family_id).limit(1))
            or db.scalar(select(BetaApplication.id).where(
                BetaApplication.family_id == family_id, BetaApplication.status.in_(("pending", "approved"))))
            or db.scalar(select(Job.id).join(Child, Child.id == Job.child_id).where(
                Child.family_id == family_id, Job.status.in_(("queued", "running"))).limit(1))):
        blockers.append("existing_access_or_pending_work")
    site = runtime_settings(db, fresh=True)
    config, _ = commerce.store(db)
    if config.trial_enabled or commerce.trial_prerequisites(db):
        blockers.append("private_trial_environment_unready")
    if not site.real_data_approved or not site.privacy_evidence:
        blockers.append("data_processing_unapproved")
    if request["calls"] > site.default_call_limit or request["budget_micros"] > site.default_budget_micros:
        blockers.append("requested_limits_above_site_limits")
    return _result(blockers)


def _result(blockers):
    return {"household_checks_passed": not blockers, "blockers": blockers,
            "manual_checks": list(_MANUAL), "enrollment_performed": False}
