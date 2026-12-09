import hashlib
import json
import re
import tempfile
import zipfile
from pathlib import Path

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError
from starlette.background import BackgroundTask

from . import schemas as s
from .auth import consume_token, new_token
from .config import settings
from .db import (
    Activity,
    Assignment,
    Attempt,
    Child,
    Family,
    LearningUnit,
    Mastery,
    Material,
    Membership,
    Message,
    SchoolDay,
    Session,
    Subject,
    Token,
    TutorTurn,
    UnitCoaching,
    UnitSource,
    Usage,
    UsageBucket,
    User,
    get_db,
    now,
)
from .mail import require_mail, send_link
from .security import (
    audit,
    child_access,
    family_access,
    parent,
    password_hash,
    rate_limit,
    verify_password,
)

router = APIRouter(tags=["Familien"])


def child_data(db, child):
    user = db.get(User, child.user_id)
    profile = {"display_name": user.display_name, "grade": child.grade, "subjects": child.subjects,
               "school_type": child.school_type, "region": child.region}
    revision = hashlib.sha256(json.dumps(profile, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    return {
        "profile_revision": revision,
        "id": child.id,
        "display_name": user.display_name,
        "username": user.username,
        "grade": child.grade,
        "subjects": child.subjects,
        "school_type": child.school_type,
        "region": child.region,
        "preferences": s.Preferences(**child.preferences).model_dump(mode="json"),
        "preferences_revision": child.preferences_revision,
    }


@router.get("/families/{family_id}")
def family_detail(family_id: str, p=Depends(parent), db=Depends(get_db)):
    family, membership = family_access(db, p, family_id)
    from .commerce import effective_child_limit
    from .learning import learning_times, summary

    children = list(db.scalars(select(Child).where(Child.family_id == family.id)))
    measured = learning_times(db, children)
    open_assignments = dict(
        db.execute(
            select(Assignment.child_id, func.count())
            .where(Assignment.child_id.in_([c.id for c in children]), Assignment.done.is_(False),
                   Assignment.mandatory.is_(True), Assignment.source_status == "confirmed")
            .group_by(Assignment.child_id)
        ).all()
    )
    return {
        "id": family.id,
        "name": family.name,
        "synthetic": family.synthetic,
        "permission": membership.permission,
        "plan": family.plan,
        "child_limit": effective_child_limit(db, family),
        "expires": family.expires,
        "children": [
            {
                **child_data(db, c),
                "summary": summary(db, c, 1),
                "learning_time": measured[c.id],
                "open_assignments": open_assignments.get(c.id, 0),
            }
            for c in children
        ],
    }


@router.post("/families/{family_id}/children", status_code=201)
def create_child(family_id: str, data: s.ChildCreate, p=Depends(parent), db=Depends(get_db)):
    family, _ = family_access(db, p, family_id, write=True)
    # Lock the family row so concurrent requests cannot exceed the plan.
    if db.bind.dialect.name == "postgresql":
        db.execute(select(Family).where(Family.id == family.id).with_for_update())
    else:
        db.execute(update(Family).where(Family.id == family.id).values(name=Family.name))
    count = len(list(db.scalars(select(Child.id).where(Child.family_id == family.id))))
    from .commerce import effective_child_limit

    if count >= effective_child_limit(db, family):
        raise HTTPException(409, "Die enthaltene Kinderanzahl ist erreicht.")
    if any(len(x) > 80 for x in data.subjects):
        raise HTTPException(422, "Fachname zu lang.")
    user = User(
        username=data.username.lower(),
        display_name=data.display_name,
        role="child",
        password_hash=password_hash(data.password),
        verified=True,
    )
    db.add(user)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Benutzername ist bereits vergeben.") from None
    child = Child(
        family_id=family.id,
        user_id=user.id,
        grade=data.grade,
        subjects=data.subjects,
        school_type=data.school_type,
        region=data.region,
        preferences=s.Preferences(daily_minutes=30, reminders=data.reminders, push_consent=data.push_consent).model_dump(mode="json"),
    )
    db.add(child)
    db.flush()
    from .subject_registry import sync_profile

    sync_profile(db, child)
    audit(db, p.user.id, "child.create", child.id)
    db.commit()
    return child_data(db, child)


@router.put("/children/{child_id}")
def update_child(child_id: str, data: s.ChildUpdate,
                 if_match: str | None = Header(None, max_length=66, pattern=r'^"?[a-f0-9]{64}"?$'),
                 p=Depends(parent), db=Depends(get_db)):
    from .parent_insights import lock_parent

    child = lock_parent(db, p, child_id)
    # All explicit profile writes lock Child before its User. No learning unit
    # is modified or locked by sync_profile; historical subject snapshots stay.
    db.execute(update(User).where(User.id == child.user_id).values(display_name=User.display_name))
    db.get(User, child.user_id, populate_existing=True)
    # The user row can have waited for a concurrent account operation. Recheck
    # the parent session and family membership after that wait, before writing.
    child = lock_parent(db, p, child_id)
    if if_match is not None and if_match.strip('"') != child_data(db, child)["profile_revision"]:
        raise HTTPException(409, "Diese Kinderangaben wurden inzwischen geändert. Vergleiche zuerst den gespeicherten Stand; dein Entwurf bleibt erhalten.")
    if any(len(x) > 80 for x in data.subjects):
        raise HTTPException(422, "Fachname zu lang.")
    db.get(User, child.user_id).display_name = data.display_name
    for key in ("grade", "subjects", "school_type", "region"):
        setattr(child, key, getattr(data, key))
    from .subject_registry import sync_profile

    sync_profile(db, child)
    audit(db, p.user.id, "child.profile_update", child.id)
    db.commit()
    return child_data(db, child)


@router.put("/children/{child_id}/preferences")
def preferences(child_id: str, data: s.Preferences, if_match: str | None = Header(None),
                p=Depends(parent), db=Depends(get_db)):
    user_id, session_id = p.user.id, p.session.id
    child = child_access(db, p, child_id, write=True)
    if if_match is None:
        return JSONResponse(status_code=428, content={"code": "preferences_revision_required",
                            "detail": "Bitte die App aktualisieren und die Lernvorgaben neu öffnen."})
    if not re.fullmatch(r'(?:[1-9][0-9]{0,9}|"[1-9][0-9]{0,9}")', if_match):
        raise HTTPException(400, "Die Version der Lernvorgaben ist ungültig. Bitte neu öffnen.")
    expected = int(if_match.strip('"'))
    if expected > 2147483647:
        raise HTTPException(400, "Die Version der Lernvorgaben ist ungültig. Bitte neu öffnen.")
    db.execute(update(Child).where(Child.id == child.id).values(grade=Child.grade))
    # A parent can lose membership or have their session revoked while waiting
    # for this lock. Do not persist an older authorized request afterwards.
    db.expire_all()
    from .security import lock_session_after_child

    lock_session_after_child(db, user_id, session_id)
    child = child_access(db, p, child_id, write=True)
    if child.preferences_revision != expected:
        db.rollback()
        return JSONResponse(status_code=409, content={"code": "preferences_revision_conflict",
                            "detail": "Die Lernvorgaben wurden geändert. Bitte vergleiche den gespeicherten Stand; dein Entwurf bleibt erhalten."})
    if child.preferences_revision >= 2147483647:
        raise HTTPException(409, "Die Lernvorgaben können gerade nicht gespeichert werden. Bitte den Betreiber informieren.")
    values = data.model_dump(mode="json")
    # Older apps do not send the new field. Their unrelated settings must not
    # silently erase counts already saved by a newer client.
    if "subject_question_counts" not in data.model_fields_set:
        values["subject_question_counts"] = (child.preferences or {}).get("subject_question_counts", {})
    ids = set(values["subject_question_counts"])
    if ids:
        subjects = list(db.scalars(select(Subject).where(Subject.id.in_(ids))))
        if len(subjects) != len(ids) or any(subject.owner_family_id not in (None, child.family_id) for subject in subjects):
            raise HTTPException(422, "Bitte nur verfügbare Fächer dieser Familie auswählen.")
    child.preferences = values
    child.preferences_revision += 1
    if not data.push_consent:
        from .db import PushDevice

        db.execute(delete(PushDevice).where(PushDevice.user_id == child.user_id))
    # Persist explicit repetition goals as visible, binding parent assignments.
    marker = "Wiederholungsziel aus den Lernvorgaben."
    previous = list(db.scalars(select(Assignment).where(Assignment.child_id == child.id, Assignment.note == marker)))
    wanted = set()
    for spec in data.repeat_topics:
        subject, topic = (
            (x.strip() for x in spec.split(":", 1))
            if ":" in spec
            else ((data.focus_subjects or ["Allgemein"])[0], spec)
        )
        if not subject or not topic or len(subject) > 80 or len(topic) > 160:
            raise HTTPException(422, "Wiederholungsziel als Fach: Thema angeben.")
        wanted.add((subject, topic))
        if not any(a.subject == subject and a.topic == topic and not a.done for a in previous):
            material = db.scalar(
                select(Material).where(
                    Material.child_id == child.id,
                    Material.subject == subject,
                    Material.topic == topic,
                    Material.confirmed.is_(True),
                )
            )
            db.add(
                Assignment(
                    child_id=child.id,
                    subject=subject,
                    topic=topic,
                    note=marker,
                    kind="parent",
                    mandatory=True,
                    material_id=material.id if material else None,
                )
            )
    for a in previous:
        if (a.subject, a.topic) not in wanted and not a.done:
            db.delete(a)
    audit(db, p.user.id, "child.preferences", child.id)
    db.commit()
    return child.preferences


class ChildPassword(s.Strict):
    password: s.PasswordText = s.Field(min_length=12, max_length=128)
    parent_password: s.PasswordText = s.Field(min_length=1, max_length=128)


@router.put("/children/{child_id}/password")
def child_password(child_id: str, data: ChildPassword, p=Depends(parent), db=Depends(get_db)):
    from .admin_users import _target_rows
    from .schulbuddy import lock_sender_after_child

    user_id, session_id = p.user.id, p.session.id
    child = db.get(Child, child_id)
    if not child:
        raise HTTPException(404, "Kind nicht gefunden.")
    family_id, child_user_id = child.family_id, child.user_id
    _, initial_membership = family_access(db, p, family_id, write=True)
    membership_id = initial_membership.id
    child_access(db, p, child_id, write=True)
    rate_limit(db, "child-password:" + user_id, 5, 900)
    if not verify_password(data.parent_password, p.user.password_hash):
        raise HTTPException(403, "Elternpasswort ist nicht richtig.")
    new_hash = password_hash(data.password)
    if not db.execute(update(Child).where(Child.id == child_id).values(grade=Child.grade)).rowcount:
        raise HTTPException(404, "Kind nicht gefunden.")
    # Account deletion may take Family before Child; do not wait for Family
    # while holding Child. The same applies to later User/Session/Member rows.
    if not _target_rows(db, select(Family.id).where(Family.id == family_id), nowait=True):
        raise HTTPException(404, "Kind nicht gefunden.")
    lock_sender_after_child(db, user_id, session_id)
    if not _target_rows(db, select(Membership.id).where(Membership.id == membership_id,
                        Membership.user_id == user_id, Membership.family_id == family_id), nowait=True):
        raise HTTPException(404, "Kind nicht gefunden.")
    db.expire_all()
    child = child_access(db, p, child_id, write=True)
    _, current_membership = family_access(db, p, family_id, write=True)
    if (child.family_id != family_id or child.user_id != child_user_id or
            current_membership.id != membership_id or child_user_id == user_id):
        raise HTTPException(409, "Der Kinderzugang wurde geändert. Bitte erneut versuchen.")
    if not verify_password(data.parent_password, p.user.password_hash):
        raise HTTPException(403, "Elternpasswort ist nicht richtig.")
    if not _target_rows(db, select(User.id).where(User.id == child_user_id), nowait=True):
        raise HTTPException(404, "Kind nicht gefunden.")
    _target_rows(db, select(Session.id).where(Session.user_id == child_user_id).order_by(Session.id), nowait=True)
    db.get(User, child_user_id).password_hash = new_hash
    db.execute(update(Session).where(Session.user_id == child_user_id).values(revoked=True))
    from .exam_review import clear_user_drafts

    clear_user_drafts(db, child_user_id)
    audit(db, user_id, "child.password_reset", child_id)
    db.commit()
    return {"message": "Kinderpasswort erneuert und alle Kindersitzungen widerrufen."}


@router.get("/children/{child_id}/sessions")
def child_sessions(child_id: str, p=Depends(parent), db=Depends(get_db)):
    child = child_access(db, p, child_id)
    return [
        {"id": x.id, "device": x.device, "seen": x.seen, "created": x.created}
        for x in db.scalars(
            select(Session).where(Session.user_id == child.user_id, Session.revoked.is_(False), Session.expires > now())
        )
    ]


@router.delete("/children/{child_id}/sessions/{session_id}")
def revoke_child_session(child_id: str, session_id: str, p=Depends(parent), db=Depends(get_db)):
    child = child_access(db, p, child_id, write=True)
    result = db.execute(
        update(Session).where(Session.id == session_id, Session.user_id == child.user_id).values(revoked=True)
    )
    if not result.rowcount:
        raise HTTPException(404, "Sitzung nicht gefunden.")
    from .exam_review import clear_user_drafts

    clear_user_drafts(db, child.user_id, session_id)
    audit(db, p.user.id, "child.session_revoke", session_id)
    db.commit()
    return {"message": "Sitzung widerrufen."}


@router.post("/families/{family_id}/invitations", status_code=201)
def invite(family_id: str, data: s.InviteCreate, p=Depends(parent), db=Depends(get_db)):
    family, _ = family_access(db, p, family_id, owner=True)
    require_mail()
    rate_limit(db, "invite:" + p.user.id, 5, 3600)
    if family.synthetic:
        raise HTTPException(403, "Synthetische Testräume versenden keine Einladungen.")
    email = str(data.email).lower()
    token = new_token(db, "invite", family_id=family.id, email=email, permission=data.permission, ttl=2 * 86400)
    send_link(
        email,
        "SchuleSchlau: Einladung zur Familie",
        "Du wurdest als berechtigtes Elternteil eingeladen. Der Link gilt zwei Tage.",
        "invite",
        token,
    )
    audit(db, p.user.id, "family.invite", family.id)
    db.commit()
    return {"message": "Einladung wurde per E-Mail versandt."}


@router.post("/invitations/accept")
def accept_invite(data: s.InviteAccept, request: Request, db=Depends(get_db)):
    rate_limit(db, "accept:" + request.client.host, 10, 900)
    token = consume_token(db, data.token, "invite")
    user = db.scalar(select(User).where(User.email == token.email))
    if user:
        if user.role != "parent" or not verify_password(data.password, user.password_hash) or user.disabled:
            raise HTTPException(403, "Für das bestehende Elternkonto ist das aktuelle Passwort erforderlich.")
    else:
        if not data.display_name:
            raise HTTPException(422, "Anzeigename ist erforderlich.")
        user = User(
            username=token.email,
            email=token.email,
            display_name=data.display_name,
            password_hash=password_hash(data.password),
            role="parent",
            verified=True,
        )
        db.add(user)
        db.flush()
    if db.scalar(select(Membership).where(Membership.family_id == token.family_id, Membership.user_id == user.id)):
        raise HTTPException(409, "Dieses Elternkonto gehört bereits zur Familie.")
    user.verified = True  # Possession of the mail invitation verifies that address.
    db.add(Membership(family_id=token.family_id, user_id=user.id, permission=token.permission))
    audit(db, user.id, "family.invite_accept", token.family_id)
    db.commit()
    return {"message": "Einladung angenommen. Du kannst dich jetzt anmelden."}


@router.get("/families/{family_id}/members")
def members(family_id: str, p=Depends(parent), db=Depends(get_db)):
    family_access(db, p, family_id)
    return [
        {"id": m.id, "display_name": u.display_name, "permission": m.permission, "self": u.id == p.user.id}
        for m, u in db.execute(
            select(Membership, User).join(User, User.id == Membership.user_id).where(Membership.family_id == family_id)
        )
    ]


@router.get("/families/{family_id}/invitations")
def invitations(family_id: str, p=Depends(parent), db=Depends(get_db)):
    family_access(db, p, family_id, owner=True)
    return [
        {"id": t.id, "email": t.email, "permission": t.permission, "expires": t.expires}
        for t in db.scalars(
            select(Token).where(
                Token.family_id == family_id, Token.purpose == "invite", Token.used.is_(False), Token.expires > now()
            )
        )
    ]


@router.delete("/families/{family_id}/invitations/{invitation_id}")
def revoke_invite(family_id: str, invitation_id: str, p=Depends(parent), db=Depends(get_db)):
    from .admin_users import _target_rows
    from .schulbuddy import lock_sender_after_child

    user_id, session_id = p.user.id, p.session.id
    _, initial_membership = family_access(db, p, family_id, owner=True)
    membership_id = initial_membership.id
    if db.bind.dialect.name == 'sqlite':
        # Obtain the SQLite writer lock before the final authorization read.
        db.execute(update(Family).where(Family.id == family_id).values(name=Family.name))
    elif db.bind.dialect.name != 'postgresql':
        raise RuntimeError('Invitation changes require PostgreSQL or SQLite')
    # Invitation acceptance and account deletion lock Token before Family.
    # Do not wait while holding one row for another account operation.
    _target_rows(db, select(Token.id).where(Token.id == invitation_id, Token.family_id == family_id,
                 Token.purpose == 'invite'), nowait=True)
    if not _target_rows(db, select(Family.id).where(Family.id == family_id), nowait=True):
        raise HTTPException(404, 'Familie nicht gefunden.')
    lock_sender_after_child(db, user_id, session_id)
    if not _target_rows(db, select(Membership.id).where(Membership.id == membership_id,
                        Membership.family_id == family_id, Membership.user_id == user_id), nowait=True):
        raise HTTPException(404, 'Familie nicht gefunden.')
    db.expire_all()
    _, current_membership = family_access(db, p, family_id, owner=True)
    if current_membership.id != membership_id:
        raise HTTPException(409, 'Die Familienberechtigung hat sich geändert. Bitte erneut versuchen.')
    db.execute(
        update(Token)
        .where(Token.id == invitation_id, Token.family_id == family_id, Token.purpose == "invite")
        .values(used=True)
    )
    audit(db, user_id, "family.invite_revoke", invitation_id)
    db.commit()
    return {"message": "Einladung widerrufen."}


@router.delete("/families/{family_id}/members/{membership_id}")
def revoke_member(family_id: str, membership_id: str, p=Depends(parent), db=Depends(get_db)):
    from .erasure import flush_journal, journal_write_lock, request
    from .security import lock_session_after_child

    user_id, session_id = p.user.id, p.session.id
    with journal_write_lock():
        family_access(db, p, family_id, owner=True)
        membership = db.scalar(select(Membership).where(Membership.id == membership_id, Membership.family_id == family_id))
        if not membership or membership.permission == "owner":
            raise HTTPException(403, "Familieninhaber kann hier nicht entfernt werden.")

        # Personal reminder edits take Child before reading membership. Use the
        # same lock here, so an in-flight save cannot restore an opt-in after this
        # revocation. Keep saved checks and request receipts as historical facts.
        # Serialize with create_child before taking the family-wide child snapshot.
        db.execute(update(Family).where(Family.id == family_id).values(name=Family.name))
        child_ids = list(db.scalars(select(Child.id).where(Child.family_id == family_id).order_by(Child.id)))
        for child_id in child_ids:
            db.execute(update(Child).where(Child.id == child_id).values(grade=Child.grade))
        lock_session_after_child(db, user_id, session_id)
        # The journal lock may have delayed this request. Recheck that the
        # owner and target membership still exist under the family/child locks.
        db.expire_all()
        family_access(db, p, family_id, owner=True)
        membership = db.scalar(select(Membership).where(Membership.id == membership_id, Membership.family_id == family_id))
        if not membership or membership.permission == "owner":
            raise HTTPException(403, "Familieninhaber kann hier nicht entfernt werden.")
        from .parent_reminder_models import ParentGoalReminder

        db.execute(update(ParentGoalReminder).where(
            ParentGoalReminder.user_id == membership.user_id,
            ParentGoalReminder.child_id.in_(child_ids),
        ).values(enabled=False, revision=ParentGoalReminder.revision + 1, updated=int(now()), next_check=0))
        request(db, "membership", membership.id)
        db.delete(membership)
        # Revoke sessions as well as checking membership on every request.
        db.execute(update(Session).where(Session.user_id == membership.user_id).values(revoked=True))
        from .exam_review import clear_user_drafts

        clear_user_drafts(db, membership.user_id)
        audit(db, p.user.id, "family.member_revoke", membership_id)
        db.commit()
    flush_journal()
    return {"message": "Familienrechte und Sitzungen widerrufen."}


def remove_child(db, child, *, journal=True):
    from .erasure import request
    from .profile_images import deletion_paths as avatar_deletion_paths
    from .source_lineage import purge_diagnostic_outputs

    purge_diagnostic_outputs(db, list(db.scalars(select(Material.id).where(Material.child_id == child.id))),
                             unlink_files=journal)
    if journal:
        request(db, "child", child.id)
        request(db, "user", child.user_id)
    paths = list(db.scalars(select(Material.path).where(Material.child_id == child.id, Material.path.is_not(None))))
    user = db.get(User, child.user_id)
    if user:
        paths.extend(avatar_deletion_paths(db, user.id))
    db.delete(child)
    db.flush()
    from .subject_registry import purge_unused_private

    purge_unused_private(db, child.family_id)
    if user:
        db.delete(user)
    return paths


def remove_family(db, family, *, journal=True):
    from .commerce import erase_family_orders

    erase_family_orders(db, family.id)
    from .erasure import request

    if journal:
        request(db, "family", family.id)
    paths = []
    for child in list(db.scalars(select(Child).where(Child.family_id == family.id))):
        paths.extend(remove_child(db, child, journal=journal))
    db.execute(delete(UsageBucket).where(UsageBucket.id.like(f"{family.id}:%")))
    db.delete(family)
    return paths


def unlink_uploads(paths):
    from .private_images import remove

    for path in paths:
        remove(path)


@router.delete("/children/{child_id}")
def delete_child(child_id: str, data: s.ConfirmPassword, p=Depends(parent), db=Depends(get_db)):
    from .erasure import flush_journal, journal_write_lock
    from .security import lock_session_after_child

    user_id, session_id = p.user.id, p.session.id
    if not verify_password(data.password, p.user.password_hash):
        raise HTTPException(403, "Elternpasswort ist nicht richtig.")
    with journal_write_lock():
        child_access(db, p, child_id, write=True)
        # Use the same Unit → Child → Session order as material and tutor
        # mutations, while the journal snapshot boundary is held outside it.
        locked_units = list(db.scalars(select(LearningUnit.id).where(LearningUnit.child_id == child_id)
                                       .order_by(LearningUnit.id).with_for_update()))
        if db.bind.dialect.name == "postgresql":
            # Full FOR UPDATE also blocks FK KEY SHARE from a new Unit insert.
            db.scalar(select(Child.id).where(Child.id == child_id).with_for_update())
        elif db.bind.dialect.name == "sqlite":
            db.execute(update(Child).where(Child.id == child_id).values(grade=Child.grade))
        else:
            raise RuntimeError("Child deletion locking requires PostgreSQL or SQLite")
        db.expire_all()
        # A round may have been committed while acquiring Child. Deleting it
        # without the earlier Unit lock would violate the global lock order.
        current_units = list(db.scalars(select(LearningUnit.id).where(LearningUnit.child_id == child_id)
                                        .order_by(LearningUnit.id)))
        if current_units != locked_units:
            raise HTTPException(409, "Lernrunden wurden inzwischen geändert. Bitte erneut versuchen.")
        lock_session_after_child(db, user_id, session_id)
        child = child_access(db, p, child_id, write=True)
        if not verify_password(data.password, p.user.password_hash):
            raise HTTPException(403, "Elternpasswort ist nicht richtig.")
        # User/session cascades may otherwise wait while a concurrent action
        # holds the child's session and waits for this Child. Lock the user
        # first to prevent late session FK inserts, then its sessions, without
        # waiting while Child is held. The common helper rolls back on 409.
        from .admin_users import _target_rows

        _target_rows(db, select(User.id).where(User.id == child.user_id), nowait=True)
        _target_rows(db, select(Session.id).where(Session.user_id == child.user_id).order_by(Session.id), nowait=True)
        paths = remove_child(db, child)
        audit(db, p.user.id, "child.delete", child_id)
        db.commit()
    flush_journal()
    unlink_uploads(paths)
    return {"message": "Kinderkonto, Sitzungen und Lerndaten gelöscht. Backups verfallen spätestens nach 14 Tagen."}


@router.delete("/account")
def delete_account(data: s.ConfirmPassword, p=Depends(parent), db=Depends(get_db)):
    from .admin_users import deletion_shape, lock_target
    from .erasure import flush_journal, journal_write_lock, request
    from .security import lock_session_after_child

    user_id, session_id = p.user.id, p.session.id
    if not verify_password(data.password, p.user.password_hash):
        raise HTTPException(403, "Elternpasswort ist nicht richtig.")
    with journal_write_lock():
        # Reuse the existing cross-family Token → Family → Unit → Child → User
        # locking and its post-lock unit/token/family revision checks.
        user = lock_target(db, user_id, family_delete=True)
        lock_session_after_child(db, user_id, session_id)
        if user.role != "parent" or not verify_password(data.password, user.password_hash):
            raise HTTPException(403, "Elternpasswort ist nicht richtig.")
        impact, blockers, _ = deletion_shape(db, user, "account_and_sole_families")
        if blockers:
            raise HTTPException(409, "Das Konto kann so noch nicht gelöscht werden. "
                                "Bitte kläre zuerst die Mitglieder und Inhaberschaft der gemeinsamen Familie.")
        paths = []
        for family_id in impact["family_ids"]:
            paths.extend(remove_family(db, db.get(Family, family_id)))
        # Memberships in shared families are removed with the account, but the
        # shared family and the other parent's data must survive restoration.
        for member in db.scalars(select(Membership).where(Membership.user_id == user_id)):
            request(db, "membership", member.id)
        request(db, "user", user_id)
        from .profile_images import deletion_paths as avatar_deletion_paths

        paths.extend(avatar_deletion_paths(db, user_id))
        db.execute(delete(User).where(User.id == user_id))
        audit(db, user_id, "account.delete", user_id)
        db.commit()
    flush_journal()
    unlink_uploads(paths)
    return {
        "message": "Konto und eigene Familien gelöscht. Backups verfallen spätestens nach 14 Tagen. Gesetzlich erforderliche Zahlungsbelege bleiben ohne Kontozuordnung aufbewahrt."
    }


def export_usage(db, family_id, *, child_id=None):
    """The Child relationship, never the receipt's mutable family ID, grants access."""
    query = select(Usage).join(Child, Child.id == Usage.child_id).where(Child.family_id == family_id)
    if child_id is not None:
        query = query.where(Child.id == child_id)
    values = []
    for row in db.scalars(query.order_by(Usage.created, Usage.id)):
        value = {column.name: getattr(row, column.name) for column in Usage.__table__.columns}
        if row.family_id != family_id:
            # A corrupted reference is not an authority and must not disclose
            # another household's identifier even to the rightful child owner.
            value["family_id"] = None
            value["family_binding_mismatch"] = True
        values.append(value)
    return values


def export_child(db, child):
    from .catalog_models import CatalogRefresh, LearningTipContext, LearningTipInteraction
    from .db import (
        ChildCostBucket,
        ChildSubject,
        DeletedGradeRequest,
        GradeImport,
        GradeImportGradeLink,
        GradeSourceSlot,
        LanguageProject,
        LearningEvent,
        LearningMemory,
        LocalProcessingFailure,
        MaterialUploadAlias,
        NotificationRead,
        SchoolGrade,
        VocabularyAction,
        VocabularyCollection,
        VocabularyImport,
        VocabularyItem,
        VocabularyMembership,
        VocabularyReview,
        VocabularyReviewEvent,
    )
    from .profile_images import export_metadata as avatar_metadata

    result = {"child": child_data(db, child), "grade_settings": {"planning_enabled": child.grade_planning_enabled},
              "profile_image": avatar_metadata(db, child.user_id)}
    for model in (LearningMemory, LearningEvent, ChildCostBucket, MaterialUploadAlias):
        result[model.__tablename__] = [{c.name: getattr(row, c.name) for c in model.__table__.columns}
            for row in db.scalars(select(model).where(model.child_id == child.id))]
    from .local_processing_failures import failure_data

    result[LocalProcessingFailure.__tablename__] = [
        data for row in db.scalars(select(LocalProcessingFailure).where(LocalProcessingFailure.child_id == child.id,
            LocalProcessingFailure.created >= int(now()) - 30 * 86400)) if (data := failure_data(db, row)) is not None
    ]
    for model in (LearningTipContext, LearningTipInteraction, CatalogRefresh):
        result[model.__tablename__] = [{c.name: getattr(row, c.name) for c in model.__table__.columns}
            for row in db.scalars(select(model).where(model.child_id == child.id))]
    from .db import FamilyCall, ParentLearningReview

    result["parent_review_settings"] = child.parent_review_settings
    # No signalling, IP addresses, media or device credentials are recorded.
    result["family_calls"] = [
        {key: getattr(row, key) for key in ("id", "context_kind", "context_id", "status", "reason", "created", "accepted_at", "ended_at")}
        for row in db.scalars(select(FamilyCall).where(FamilyCall.child_id == child.id))
    ]
    for model in (Material, Assignment, LearningUnit, Activity, Mastery, Message, SchoolDay, TutorTurn, ParentLearningReview):
        rows = list(db.scalars(select(model).where(model.child_id == child.id)))
        result[model.__tablename__] = [{c.name: getattr(row, c.name) for c in model.__table__.columns} for row in rows]
    from .source_lineage_models import VisualObservationReview

    result["visual_observation_reviews"] = [
        {c.name: getattr(row, c.name) for c in VisualObservationReview.__table__.columns}
        for row in db.scalars(select(VisualObservationReview).where(VisualObservationReview.child_id == child.id))
    ]
    from .grades import grade_data

    result["school_grades"] = [grade_data(row) for row in db.scalars(select(SchoolGrade).where(SchoolGrade.child_id == child.id))]
    from .db import SchulbuddyTurn

    # Each parent's chat remains private to its author. The child's own chat
    # belongs to this child export; account export adds the requester's rows.
    result["schulbuddy_turns"] = [{c.name: getattr(row, c.name) for c in SchulbuddyTurn.__table__.columns
                                  if c.name != "session_id"}
        for row in db.scalars(select(SchulbuddyTurn).where(SchulbuddyTurn.child_id == child.id,
            SchulbuddyTurn.user_id == child.user_id))]
    for model in (GradeImport, GradeImportGradeLink, GradeSourceSlot, DeletedGradeRequest):
        result[model.__tablename__] = [{c.name: getattr(row, c.name) for c in model.__table__.columns}
                                     for row in db.scalars(select(model).where(model.child_id == child.id))]
    from .db import Subject
    from .subject_registry import child_subject_ids

    result["child_subjects"] = [{c.name: getattr(row, c.name) for c in ChildSubject.__table__.columns}
                                for row in db.scalars(select(ChildSubject).where(ChildSubject.child_id == child.id))]
    result["subject_definitions"] = [{c.name: getattr(row, c.name) for c in Subject.__table__.columns}
                                     for row in db.scalars(select(Subject).where(Subject.id.in_(child_subject_ids(db, child.id))))]
    from . import child_cost_controls, competences, curriculum, source_lineage, visual_positions, visual_references
    from .exam_review import export_review
    from .exams import export_exams
    from .notebook_auto_models import NotebookAutoIntent

    result["notebook_auto_intents"] = [
        {"id": row.id, "material_id": row.material_id, "revision": row.revision,
         "status": row.status, "job_id": row.job_id, "created": row.created}
        for row in db.scalars(select(NotebookAutoIntent).where(NotebookAutoIntent.child_id == child.id))
    ]
    result["source_lineage"] = source_lineage.export_sources(db, child.id)
    from .learning_assets import export_child as export_asset_instances

    result["learning_asset_instances"] = export_asset_instances(db, child.id)
    result["unit_visual_snapshots"] = visual_references.export_child(db, child.id)
    result["visual_positions"] = visual_positions.export_user(db, child.user_id, child_id=child.id)
    result["competences"] = competences.export_child(db, child.id)
    result["child_cost_controls"] = child_cost_controls.export_child(db, child.id)
    result["ai_cost_receipts"] = export_usage(db, child.family_id, child_id=child.id)
    result["curriculum"] = curriculum.export_child(db, child)
    result["exams"] = export_exams(db, child.id)
    result.update(export_review(db, child.id))
    units = [u["id"] for u in result["learning_units"]]
    result["attempts"] = [
        {c.name: getattr(row, c.name) for c in Attempt.__table__.columns}
        for row in db.scalars(select(Attempt).where(Attempt.unit_id.in_(units)))
    ]
    from .db import AttemptAssessment

    result["attempt_assessments"] = [
        {c.name: getattr(row, c.name) for c in AttemptAssessment.__table__.columns}
        for row in db.scalars(select(AttemptAssessment).where(
            AttemptAssessment.attempt_id.in_([row["id"] for row in result["attempts"]])))
    ]
    result["unit_sources"] = [
        {c.name: getattr(row, c.name) for c in UnitSource.__table__.columns}
        for row in db.scalars(select(UnitSource).where(UnitSource.unit_id.in_(units)))
    ]
    result["unit_coaching"] = [
        {c.name: getattr(row, c.name) for c in UnitCoaching.__table__.columns}
        for row in db.scalars(select(UnitCoaching).where(UnitCoaching.unit_id.in_(units)))
    ]
    for model in (VocabularyCollection, VocabularyItem, VocabularyImport, VocabularyReview, VocabularyAction, LanguageProject):
        result[model.__tablename__] = [{c.name: getattr(row, c.name) for c in model.__table__.columns}
            for row in db.scalars(select(model).where(model.child_id == child.id))]
    # A parent's own read receipts are private to that parent. Child receipts
    # belong to the child's export; another parent's reading is not disclosed.
    result["notification_reads"] = [{"event_key": row.event_key, "created": row.created}
        for row in db.scalars(select(NotificationRead).where(
            NotificationRead.child_id == child.id, NotificationRead.user_id == child.user_id))]
    for model, column, ids in ((VocabularyMembership, VocabularyMembership.item_id, [row["id"] for row in result["vocabulary_items"]]),
                              (VocabularyReviewEvent, VocabularyReviewEvent.review_id, [row["id"] for row in result["vocabulary_reviews"]])):
        result[model.__tablename__] = [{c.name: getattr(row, c.name) for c in model.__table__.columns}
                                      for row in db.scalars(select(model).where(column.in_(ids)))]
    return result


def add_material_photos(archive, materials):
    """Copy only safe photo bytes and make missing originals visible in the ZIP."""
    from .private_images import read

    missing = []
    for material in materials:
        data = read(material.path)
        if data is None:
            missing.append(material.id)
        else:
            archive.writestr("materials/" + material.path, data)
    return missing


def describe_missing_photos(archive, missing, missing_avatars):
    if missing or missing_avatars:
        archive.writestr("fehlende-fotos.json", json.dumps({
            "hinweis": "Diese gespeicherten Fotos waren beim Export nicht lesbar oder nicht verfügbar.",
            "material_ids": missing,
            "profilbilder": missing_avatars,
        }, ensure_ascii=False, indent=2))


def lock_export_authority(db, user_id, session_id, family_id, membership_id, permission, *, child_ids):
    """Release a completed archive only while the original grant is still valid."""
    from .admin_users import _target_rows
    from .schulbuddy import lock_sender_after_child
    from .security import Principal

    # The archive was built without holding private-data locks. Before its
    # response is authorized, fail closed rather than wait for a competing
    # revocation while holding User/Session. A new membership does not confer
    # authority to deliver an archive built under an older one.
    if db.bind.dialect.name == "sqlite":
        # SQLite has no row locks. Obtain its writer lock before revalidation,
        # rather than allowing a revocation between the read and audit commit.
        db.execute(update(User).where(User.id == user_id).values(display_name=User.display_name))
    session = lock_sender_after_child(db, user_id, session_id)
    locked = _target_rows(db, select(Membership.id).where(
        Membership.id == membership_id, Membership.user_id == user_id,
        Membership.family_id == family_id), nowait=True)
    if not locked:
        raise HTTPException(409, "Die Familienberechtigung wurde geändert. Bitte erneut beginnen.")
    # The archive can contain multiple children. Do not deliver data for a
    # child deleted or moved while the ZIP was built. NOWAIT avoids reversing
    # an erasure transaction's Child -> Session lock order.
    expected_children = set(child_ids)
    current_children = set(_target_rows(db, select(Child.id).where(
        Child.id.in_(expected_children), Child.family_id == family_id).order_by(Child.id), nowait=True))
    if current_children != expected_children:
        raise HTTPException(409, "Die Kinderkonten wurden geändert. Bitte den Export erneut beginnen.")
    if not _target_rows(db, select(Family.id).where(Family.id == family_id), nowait=True):
        raise HTTPException(409, "Die Familie wurde geändert. Bitte den Export erneut beginnen.")
    db.expire_all()
    user = db.get(User, user_id, populate_existing=True)
    principal = Principal(user, session)
    family, membership = family_access(db, principal, family_id)
    # Family exports contain owner-only order data. A surviving membership
    # with a lower role must not receive an archive built under higher rights.
    if membership.id != membership_id or membership.permission != permission:
        raise HTTPException(409, "Die Familienberechtigung wurde geändert. Bitte erneut beginnen.")
    for child_id in expected_children:
        child = child_access(db, principal, child_id)
        if child.family_id != family.id:
            raise HTTPException(409, "Das Kind gehört nicht mehr zu dieser Familie.")


@router.get("/children/{child_id}/export")
def export_one_child(child_id: str, include_photos: bool = True, p=Depends(parent), db=Depends(get_db)):
    """Explicit private child export; no other child, account, billing or receipts."""
    child = child_access(db, p, child_id)
    family, membership = family_access(db, p, child.family_id)
    user_id, session_id, family_id, membership_id, permission = (
        p.user.id, p.session.id, family.id, membership.id, membership.permission)
    directory = settings.data_dir / "exports"
    directory.mkdir(exist_ok=True, mode=0o700)
    with tempfile.NamedTemporaryFile(prefix="child-", suffix=".zip", dir=directory, delete=False) as temporary:
        output = Path(temporary.name)
    try:
        with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
            from .learning_assets import export_user as asset_instance_export
            from .parent_goal_reminders import export_own as export_parent_reminders

            archive.writestr("child.json", json.dumps(export_child(db, child) | {"parent_learning_asset_instances": asset_instance_export(db, p.user.id, [child.id]), "parent_goal_reminders": export_parent_reminders(db, p.user.id, [child.id]), "export_scope": {"include_photos": include_photos}}, ensure_ascii=False, indent=2))
            if include_photos:
                from .profile_images import add_to_export

                missing_avatars = []
                if add_to_export(db, child.user_id, archive, "profile/avatar.jpg") is False:
                    missing_avatars.append({"typ": "kind", "kind_id": child.id})
                materials = db.scalars(select(Material).where(Material.child_id == child.id, Material.path.is_not(None)))
                describe_missing_photos(archive, add_material_photos(archive, materials), missing_avatars)
        lock_export_authority(db, user_id, session_id, family_id, membership_id, permission, child_ids=[child_id])
        audit(db, user_id, "child.export" if include_photos else "child.export_without_photos", child_id)
        db.commit()
        return FileResponse(output, media_type="application/zip", filename="schuleschlau-kinderexport.zip",
            background=BackgroundTask(output.unlink, missing_ok=True))
    except BaseException:
        output.unlink(missing_ok=True)
        raise


@router.get("/families/{family_id}/export")
def export_family(family_id: str, p=Depends(parent), db=Depends(get_db)):
    from .beta_models import BetaApplication
    from .commerce import orders_export, trial_data
    from .db import FamilyTrial, NotificationRead, SchulbuddyTurn
    from .learning_assets import export_user as asset_instance_export
    from .parent_goal_reminders import export_own as export_parent_reminders
    from .pilot_trial_access import stopped_at
    from .profile_images import add_to_export
    from .profile_images import export_metadata as avatar_metadata
    from .visual_positions import export_user as visual_position_export

    family, membership = family_access(db, p, family_id)
    user_id, session_id, membership_id, permission = p.user.id, p.session.id, membership.id, membership.permission
    children = list(db.scalars(select(Child).where(Child.family_id == family.id)))
    child_ids = [child.id for child in children]
    directory = settings.data_dir / "exports"
    directory.mkdir(exist_ok=True, mode=0o700)
    with tempfile.NamedTemporaryFile(prefix="family-", suffix=".zip", dir=directory, delete=False) as temporary:
        output = Path(temporary.name)
    try:
        with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr(
                "family.json",
                json.dumps(
                    {
                        "name": family.name,
                        "account": {
                            "id": p.user.id,
                            "username": p.user.username,
                            "email": p.user.email,
                            "display_name": p.user.display_name,
                            "role": p.user.role,
                            **avatar_metadata(db, p.user.id),
                        },
                        "children": [export_child(db, c) for c in children],
                        "visual_positions": visual_position_export(db, p.user.id, family_id=family.id),
                        "learning_asset_instances": asset_instance_export(db, p.user.id, [c.id for c in children]),
                        "parent_goal_reminders": export_parent_reminders(db, p.user.id, [c.id for c in children]),
                        "schulbuddy_turns": [{column.name: getattr(row, column.name)
                            for column in SchulbuddyTurn.__table__.columns if column.name != "session_id"}
                            for row in db.scalars(select(SchulbuddyTurn).where(SchulbuddyTurn.user_id == p.user.id,
                                SchulbuddyTurn.child_id.in_([c.id for c in children])))],
                        "orders": orders_export(db, family.id, include_withdrawals=True) if membership.permission == "owner" else [],
                        "trial": trial_data(trial := db.get(FamilyTrial, family.id),
                                            stopped_at=stopped_at(db, trial)),
                        "beta_application": next(({"status": row.status, "revision": row.revision,
                            "created": row.created, "approved_at": row.approved_at, "decided_at": row.decided_at}
                            for row in db.scalars(select(BetaApplication).where(BetaApplication.family_id == family.id,
                                BetaApplication.user_id == p.user.id))), None),
                        "notification_reads": [{"event_key": row.event_key, "created": row.created}
                            for row in db.scalars(select(NotificationRead).where(
                                NotificationRead.user_id == p.user.id, NotificationRead.child_id.in_([c.id for c in children])))],
                        "usage": export_usage(db, family.id),
                    },
                    ensure_ascii=False,
                    indent=2,
                ),
            )
            missing_avatars = []
            if add_to_export(db, p.user.id, archive, "account/avatar.jpg") is False:
                missing_avatars.append({"typ": "konto"})
            missing_photos = []
            for c in children:
                if add_to_export(db, c.user_id, archive, f"children/{c.id}/avatar.jpg") is False:
                    missing_avatars.append({"typ": "kind", "kind_id": c.id})
                materials = db.scalars(select(Material).where(Material.child_id == c.id, Material.path.is_not(None)))
                missing_photos.extend(add_material_photos(archive, materials))
            describe_missing_photos(archive, missing_photos, missing_avatars)
        lock_export_authority(db, user_id, session_id, family_id, membership_id, permission, child_ids=child_ids)
        audit(db, user_id, "family.export", family_id)
        db.commit()
        return FileResponse(
            output,
            media_type="application/zip",
            filename="schuleschlau-export.zip",
            background=BackgroundTask(output.unlink, missing_ok=True),
        )
    except BaseException:
        output.unlink(missing_ok=True)
        raise
