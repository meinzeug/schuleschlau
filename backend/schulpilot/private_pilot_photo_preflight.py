"""Read-only admission proof for a private pilot's first, single-page photo job."""
import re
from dataclasses import dataclass

from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.exc import OperationalError

from .commerce import usage_terms
from .db import (
    Child,
    Family,
    Installation,
    Job,
    Material,
    PrivatePilotCall,
    PrivatePilotGrant,
    ProviderConfig,
    SchoolDay,
    Session,
    User,
    now,
)
from .material_review import VERSION, policy
from .model_routing import policy_hash, select_route
from .private_pilot_calls import _lock_grant
from .private_pilot_credential import operator_record
from .private_pilot_decision import PhotoDecision, decode_operator_record, matches_photo_decision
from .private_pilot_exact_photo import FIRST, SECOND, submitted_photo_evidence
from .private_pilot_photo_scope import _identifier
from .private_pilot_policy import current_scope
from .private_pilot_route import RouteBinding, photo_route


@dataclass(frozen=True)
class PhotoPreflight:
    decision: PhotoDecision
    first: RouteBinding
    second: RouteBinding
    image_digest: str
    material_id: str
    revision: int


def preview_first_photo(db, day_id, *, load_record=operator_record):
    """Match the exact original run after an ordinary access stop, never enqueue.

    The state itself is not authority: verify the original session, exact photo,
    inactive ordinary access, two current routes and protected operator proof.
    A future mutating caller must replay the match under its transaction locks.
    """
    with db.no_autoflush:
        day = db.get(SchoolDay, day_id, populate_existing=True)
        if not day or day.stage != "review":
            return None
        state = day.preparation
        if (not isinstance(state, dict) or state.get("status") != "blocked" or state.get("error_code") != "access_changed"
                or state.get("phase") != "extract" or state.get("job_id") is not None
                or state.get("day_revision") != day.revision):
            return None
        sources = state.get("sources")
        if not isinstance(sources, list) or len(sources) != 1 or not isinstance(sources[0], dict):
            return None
        source = sources[0]
        current_sources = list(db.execute(select(Material.id, Material.revision)
            .where(Material.school_day_id == day.id).limit(2)))
        if current_sources != [(source.get("id"), source.get("revision"))]:
            return None
        material = db.get(Material, source["id"], populate_existing=True) if isinstance(source.get("id"), str) else None
        child = db.get(Child, day.child_id, populate_existing=True)
        if (not material or not child or material.child_id != child.id or material.school_day_id != day.id
                or material.purpose != "notebook" or material.synthetic or material.fixture_id
                or material.confirmed or material.status != "uploaded"
                or source != {"id": material.id, "revision": material.revision}
                or not isinstance(material.image_digest, str)
                or re.fullmatch(r"[a-f0-9]{64}", material.image_digest) is None):
            return None
        actor = db.get(User, child.user_id, populate_existing=True)
        origin = state.get("review_origin")
        session_id = state.get("session_id")
        session = db.get(Session, session_id, populate_existing=True) if isinstance(session_id, str) else None
        current = int(now())
        auto = policy(db)
        if (not actor or actor.role != "child" or actor.disabled or not actor.verified
                or not session or session.user_id != actor.id or session.revoked
                or session.expires <= current or current - session.seen > 7 * 86400
                or state.get("user_id") != actor.id or state.get("family_id") != child.family_id
                or auto["mode"] != "automatic" or origin != {"version": VERSION,
                    "session_id": session.id, "user_id": actor.id, "family_id": child.family_id,
                    "policy_revision": auto["revision"]}):
            return None
        family = db.get(Family, child.family_id, populate_existing=True)
        if (family is None or usage_terms(db, family) != (f"{family.id}:inactive", 0, 0)
                or db.scalar(select(Job.id).where(
                    Job.child_id == child.id,
                    (Job.payload["preparation_id"].as_string() == state.get("run_id"))
                    | (Job.status.in_(("queued", "running"))),
                ).limit(1)) is not None):
            return None
        if any(current_scope(db, child.family_id, child.id, p, current=current) is None for p in (FIRST, SECOND)):
            return None
        grant = db.get(PrivatePilotGrant, child.family_id, populate_existing=True)
        decision = decode_operator_record(load_record(), grant)
        cfg = db.get(ProviderConfig, 1, populate_existing=True)
        if decision is None or decision.call_limit < 2 or not cfg or not isinstance(cfg.routing_policy, dict):
            return None
        evidence = submitted_photo_evidence(
            day.id, day.revision, state.get("run_id"), material.id, material.revision, material.image_digest,
        )
        if evidence is None or evidence != decision.evidence_digest:
            return None
        if db.scalar(select(PrivatePilotCall.job_id).where(
                PrivatePilotCall.family_id == child.family_id).limit(1)) is not None:
            return None
        if not cfg.routing_policy.get("enabled"):
            return None
        try:
            routes = [
                photo_route(purpose, select_route(cfg, "extract", snapshot={
                    "policy_hash": policy_hash(cfg.routing_policy), "tier": tier, "reason": "pilot_preflight",
                }), cfg)
                for purpose, tier in ((FIRST, "luna"), (SECOND, "sol"))
            ]
        except (HTTPException, KeyError, TypeError, ValueError):
            return None
        if (not all(matches_photo_decision(grant, decision, route) for route in routes)
                or sum(route.reserve_micros for route in routes) > decision.budget_micros):
            return None
        return PhotoPreflight(decision, *routes, material.image_digest, material.id, material.revision)


def lock_first_photo_preflight(db, day_id, family_id, *, load_record=operator_record):
    """Acquire admission locks and replay the proof; do not queue or dispatch.

    Family comes from the operator's selected scope, not from preparation JSON.
    The caller must commit the admission or roll back before releasing the locks.
    """
    if not family_id or not _lock_grant(db, family_id):
        return None
    grant = db.get(PrivatePilotGrant, family_id, populate_existing=True)
    day = db.get(SchoolDay, day_id, populate_existing=True)
    if not grant or not day or day.child_id != grant.child_id:
        return None
    if db.execute(update(Child).where(Child.id == grant.child_id, Child.family_id == family_id)
                  .values(grade=Child.grade)).rowcount != 1:
        return None
    if db.scalar(select(ProviderConfig).where(ProviderConfig.id == 1).with_for_update()
                 .execution_options(populate_existing=True)) is None:
        return None
    # SQLite's Child update already holds its writer lock. In PostgreSQL,
    # never wait on other writers while holding the grant, child and provider.
    # Roll back only the attempted additional locks on ordinary contention.
    if db.bind.dialect.name == "postgresql":
        try:
            with db.begin_nested():
                day = db.scalar(select(SchoolDay).where(SchoolDay.id == day_id)
                                .with_for_update(nowait=True).execution_options(populate_existing=True))
                state = day.preparation if day is not None else None
                if not isinstance(state, dict):
                    return None
                sources = state.get("sources")
                if (not isinstance(sources, list) or len(sources) != 1
                        or not isinstance(sources[0], dict) or not _identifier(sources[0].get("id"))
                        or not _identifier(state.get("user_id")) or not _identifier(state.get("session_id"))):
                    return None
                for model, key in ((Material, sources[0]["id"]), (User, state["user_id"]),
                                   (Session, state["session_id"]), (Installation, 1)):
                    if db.scalar(select(model.id).where(model.id == key).with_for_update(nowait=True)) is None:
                        return None
        except OperationalError as error:
            if getattr(error.orig, "sqlstate", None) != "55P03":
                raise
            return None
    proof = preview_first_photo(db, day_id, load_record=load_record)
    return proof if proof is not None and proof.decision.family_id == family_id else None

@dataclass(frozen=True)
class FirstPhotoQueueDraft:
    """Prevalidated scalar inputs for an eventual atomic admission caller."""

    proof: PhotoPreflight
    day_id: str
    run_id: str
    session_id: str
    child_user_id: str
    policy_revision: int

    @property
    def idempotency(self):
        return f"prepare:{self.run_id}:extract:{self.proof.material_id}"

    def payload(self):
        return {
            "material_id": self.proof.material_id,
            "material_revision": self.proof.revision,
            "school_day_id": self.day_id,
            "preparation_id": self.run_id,
            "learning_entry_enabled": False,
            "auto_review_origin": {
                "version": VERSION,
                "session_id": self.session_id,
                "user_id": self.child_user_id,
                "family_id": self.proof.decision.family_id,
                "policy_revision": self.policy_revision,
            },
        }


def draft_first_photo_admission(db, day_id, family_id, *, load_record=operator_record):
    """Prepare the exact worker payload under locks, without staging any job.

    A caller still needs an atomic private reservation and must replay the
    persisted job/route proof. This function never queues or dispatches.
    """
    if not _identifier(day_id) or not _identifier(family_id):
        return None
    proof = lock_first_photo_preflight(db, day_id, family_id, load_record=load_record)
    if proof is None:
        return None
    day = db.get(SchoolDay, day_id, populate_existing=True)
    state = day.preparation if day is not None else None
    if not isinstance(state, dict):
        return None
    origin = state.get("review_origin")
    if (not isinstance(origin, dict) or type(origin.get("policy_revision")) is not int
            or origin["policy_revision"] < 1
            or any(not _identifier(state.get(key)) for key in ("run_id", "session_id", "user_id"))
            or state.get("status") != "blocked" or state.get("phase") != "extract"
            or state.get("error_code") != "access_changed" or state.get("job_id") is not None
            or state.get("day_revision") != day.revision
            or state.get("sources") != [{"id": proof.material_id, "revision": proof.revision}]
            or origin != {"version": VERSION, "session_id": state["session_id"], "user_id": state["user_id"],
                         "family_id": family_id, "policy_revision": origin["policy_revision"]}
            or submitted_photo_evidence(day.id, day.revision, state["run_id"], proof.material_id,
                                        proof.revision, proof.image_digest) != proof.decision.evidence_digest):
        return None
    return FirstPhotoQueueDraft(proof, day.id, state["run_id"], state["session_id"], state["user_id"],
                                origin["policy_revision"])
