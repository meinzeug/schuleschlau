"""Exercise the queued sender through OAuth refresh, without Google or a device."""

import json
import secrets
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pytest
from google.oauth2 import service_account
from schulpilot import notifications as n
from schulpilot.config import settings
from schulpilot.db import (
    DB,
    Child,
    Family,
    FamilyCall,
    LearningUnit,
    Material,
    Membership,
    Message,
    PushDelivery,
    PushDevice,
    PushTestGrant,
    Session,
    now,
)
from sqlalchemy import delete, select
from test_family_calls import child_api, start, turn  # noqa: F401
from test_notifications import device, enable
from test_push_handoff import grant
from test_round_ready_notifications import case, child_device, remember  # noqa: F401


def deliver_with_refresh(monkeypatch, during_refresh, during_post=None):
    """Only retain counts and TTL. All registration material stays in the mock."""
    Path(settings.fcm_service_account_file).write_text(
        json.dumps(
            {
                "type": "service_account",
                "project_id": "synthetic-project",
                "token_uri": "https://oauth2.googleapis.com/token",
            }
        )
    )
    refreshes = []
    sends = []

    class Credentials:
        token = secrets.token_urlsafe(24)

        def refresh(self, request):
            refreshes.append(True)
            during_refresh()

    def post(client, url, *, headers, json):
        sends.append(json["message"]["android"]["ttl"])
        if during_post:
            during_post()
            return httpx.Response(404, json={"error": {"details": [{"errorCode": "UNREGISTERED"}]}})
        return httpx.Response(200, json={})

    with monkeypatch.context() as patch:
        patch.setattr(service_account.Credentials, "from_service_account_info", lambda *a, **k: Credentials())
        patch.setattr(httpx.Client, "post", post)
        assert n.deliver_one(DB)
        assert not n.deliver_one(DB)
    assert len(refreshes) == 1
    return sends


def assert_suppressed():
    with DB() as db:
        item = db.scalars(select(PushDelivery)).one()
        assert item.status == "suppressed"
        assert item.sent is None and item.error_code is None


def queue_help(api, household, tmp_path):
    enable(tmp_path)
    _, child = household
    identifier = device(api)["id"]
    current = int(now())
    with DB.begin() as db:
        db.get(Child, child["id"]).preferences = {"quiet_start": 0, "quiet_end": 0}
        db.add(Message(child_id=child["id"], kind="help", body="Synthetic", created=current - 1))
        n.prepare(db, current)
        assert db.scalars(select(PushDelivery)).one().kind == "help"
    return identifier


@pytest.mark.parametrize(
    "change",
    (
        "revoked",
        "membership",
        "family",
        "category",
        "registration",
        "quiet",
        "approval",
        "project",
        "resolved",
        "device_removed",
        "unmodified",
    ),
)
def test_parent_delivery_authority_after_refresh(api, household, tmp_path, monkeypatch, change):
    identifier = queue_help(api, household, tmp_path)

    def update():
        with DB.begin() as db:
            row = db.get(PushDevice, identifier)
            if change == "revoked":
                db.get(Session, row.session_id).revoked = True
            elif change == "membership":
                db.execute(delete(Membership).where(Membership.user_id == row.user_id))
            elif change == "family":
                db.get(Family, household[0]["families"][0]["id"]).expires = int(now()) - 1
            elif change == "category":
                row.help_requests = False
            elif change == "registration":
                row.token_hash = secrets.token_hex(32)
            elif change == "quiet":
                hour = datetime.now(timezone.utc).hour
                row.timezone, row.quiet_start, row.quiet_end = "UTC", hour, (hour + 2) % 24
            elif change == "approval":
                object.__setattr__(settings, "push_approved", False)
            elif change == "project":
                data = json.loads(settings.fcm_public_config)
                data["projectId"] = "other-fixture"
                object.__setattr__(settings, "fcm_public_config", json.dumps(data))
            elif change == "resolved":
                db.scalars(select(Message).where(Message.kind == "help")).one().resolved = True
            elif change == "device_removed":
                db.delete(row)

    sent = deliver_with_refresh(monkeypatch, update)
    if change == "unmodified":
        assert sent == ["60s"]
        with DB() as db:
            assert db.scalars(select(PushDelivery)).one().status == "accepted"
    else:
        assert sent == []
        if change == "device_removed":
            with DB() as db:
                assert db.scalar(select(PushDelivery)) is None
        else:
            assert_suppressed()


def test_expired_synthetic_validation_is_not_submitted(api, household, tmp_path, monkeypatch):
    enable(tmp_path)
    object.__setattr__(settings, "push_approved", False)
    parent, child = household
    grant(parent, child)
    device(api)
    assert api.post("/api/notifications/test", json={"mode": "validate"}).status_code == 202

    def expire():
        with DB.begin() as db:
            db.get(PushTestGrant, parent["id"]).expires = int(now()) - 1

    assert deliver_with_refresh(monkeypatch, expire) == []
    assert_suppressed()


@pytest.mark.parametrize("change", ("source", "consent", "round_started", "unchanged"))
def test_child_round_delivery_after_refresh(api, case, tmp_path, monkeypatch, change):  # noqa: F811
    assert remember(case)
    client, _ = child_device(api, case, tmp_path)
    try:
        with DB.begin() as db:
            n.prepare(db)
            assert db.scalars(select(PushDelivery)).one().kind == "round_ready"

        def change_round():
            with DB.begin() as db:
                if change == "source":
                    db.get(Material, case["material"]).revision += 1
                elif change == "consent":
                    child = db.get(Child, case["child"])
                    child.preferences = {**child.preferences, "push_consent": False}
                elif change == "round_started":
                    db.get(LearningUnit, case["unit"]).status = "active"

        sent = deliver_with_refresh(monkeypatch, change_round)
        if change == "unchanged":
            assert sent == ["60s"]
        else:
            assert sent == []
            assert_suppressed()
    finally:
        client.__exit__(None, None, None)


def test_late_unregistered_response_keeps_replaced_device(api, household, tmp_path, monkeypatch):
    identifier = queue_help(api, household, tmp_path)

    def replace():
        with DB.begin() as db:
            db.get(PushDevice, identifier).token_hash = secrets.token_hex(32)

    assert deliver_with_refresh(monkeypatch, lambda: None, replace) == ["60s"]
    with DB() as db:
        assert db.get(PushDevice, identifier) is not None


@pytest.mark.parametrize("data", ("null", "[]", "false"))
def test_non_object_config_fails_closed(data):
    object.__setattr__(settings, "fcm_public_config", data)
    assert not n.public_config()["available"]


@pytest.mark.parametrize("delay", [7, 18])
def test_refresh_can_shorten_but_never_extend_quiet_deadline(api, household, tmp_path, monkeypatch, delay):
    identifier = queue_help(api, household, tmp_path)
    # The next whole hour is the start of quiet time in the fixture.
    boundary = (int(now()) // 3600 + 1) * 3600
    start = datetime.fromtimestamp(boundary, timezone.utc).hour
    current = boundary - 17
    with DB.begin() as db:
        row = db.get(PushDevice, identifier)
        row.timezone, row.quiet_start, row.quiet_end = "UTC", start, (start + 1) % 24
    monkeypatch.setattr(n, "now", lambda: current)

    def advance():
        nonlocal current
        current += delay

    sent = deliver_with_refresh(monkeypatch, advance)
    if delay < 17:
        assert sent == ["10s"]
    else:
        assert sent == []
        assert_suppressed()


@pytest.mark.parametrize("change", ["binding", "declined", "unchanged"])
def test_incoming_call_after_refresh(api, child_api, turn, household, tmp_path, monkeypatch, change):  # noqa: F811
    enable(tmp_path)
    _, child = household
    with DB.begin() as db:
        db.get(Child, child["id"]).preferences = {"quiet_start": 0, "quiet_end": 0}
    registered = api.put(
        "/api/notifications/device",
        json={
            "token": secrets.token_hex(48),
            "platform": "android",
            "quiet_start": 0,
            "quiet_end": 0,
            "family_calls": True,
            "call_binding": secrets.token_hex(32),
        },
    )
    assert registered.status_code == 200
    identifier = registered.json()["id"]
    call = start(child_api)

    def refresh():
        with DB.begin() as db:
            row = db.get(PushDevice, identifier)
            if change == "binding":
                row.call_binding = secrets.token_hex(32)
            elif change == "declined":
                db.get(FamilyCall, call["id"]).declined_users = [row.user_id]

    sent = deliver_with_refresh(monkeypatch, refresh)
    if change == "unchanged":
        assert len(sent) == 1 and 0 < int(sent[0].removesuffix("s")) <= 45
    else:
        assert sent == []
        assert_suppressed()
