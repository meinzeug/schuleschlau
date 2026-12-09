"""Read-only pilot scope; this module does not grant or activate app access."""
import re
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import aliased

from .beta_models import BetaApplication
from .db import BankOrder, Child, Family, FamilyTrial, Membership, PrivatePilotGrant, User, now

PURPOSES = frozenset({"notebook_first_read", "notebook_countercheck", "notebook_package", "notebook_coach"})
_ID = re.compile(r"[a-f0-9]{32}")
_DIGEST = re.compile(r"[a-f0-9]{64}")


@dataclass(frozen=True)
class Scope:
    starts: int
    ends: int
    call_limit: int
    budget_micros: int


def current_scope(db, family_id, child_id, purpose, *, current=None):
    """Match one independently authorized scope without changing the caller's data.

    Callers must still enforce operator/provider policy, reserve against the
    pilot's own ledger, and recheck running jobs at their send/receipt boundary.
    A positive scope cannot substitute for any of these checks.
    """
    if (not isinstance(purpose, str) or purpose not in PURPOSES
            or any(not isinstance(key, str) or not _ID.fullmatch(key) for key in (family_id, child_id))):
        return None
    stamp = int(now()) if current is None else current
    if type(stamp) is not int or stamp <= 0:
        return None

    grant = PrivatePilotGrant
    owner, learner, sibling = aliased(User), aliased(User), aliased(Child)
    # Select values rather than identity-mapped ORM objects so a fresh database
    # read observes stops and account changes already committed elsewhere.
    statement = (
        select(grant.starts, grant.ends, grant.call_limit, grant.budget_micros, grant.decision_digest)
        .select_from(grant)
        .join(Family, Family.id == grant.family_id)
        .join(Child, (Child.id == grant.child_id) & (Child.family_id == grant.family_id))
        .join(learner, learner.id == Child.user_id)
        .join(Membership, (Membership.user_id == grant.owner_user_id) & (Membership.family_id == grant.family_id))
        .join(owner, owner.id == Membership.user_id)
        .where(
            grant.family_id == family_id, grant.child_id == child_id,
            grant.starts <= stamp, stamp < grant.ends, grant.stopped_at.is_(None),
            Family.synthetic.is_(False), Family.commerce_required.is_(True), Family.expires.is_(None),
            Child.grade == 6, learner.role == "child", learner.disabled.is_(False),
            Membership.permission == "owner", owner.role == "parent",
            owner.verified.is_(True), owner.disabled.is_(False),
            ~select(sibling.id).where(sibling.family_id == family_id, sibling.id != child_id).exists(),
            ~select(FamilyTrial.family_id).where(FamilyTrial.family_id == family_id).exists(),
            ~select(BankOrder.id).where(BankOrder.family_id == family_id).exists(),
            ~select(BetaApplication.id).where(
                BetaApplication.family_id == family_id, BetaApplication.status.in_(("pending", "approved"))).exists(),
        )
    )
    with db.no_autoflush:
        row = db.execute(statement).one_or_none()
    if row is None or not _DIGEST.fullmatch(row.decision_digest):
        return None
    return Scope(row.starts, row.ends, row.call_limit, row.budget_micros)
