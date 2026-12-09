"""Exercise ordinary, stopped, and bounded photo selection using a local DB."""
import json
from dataclasses import asdict, replace

import pytest
from schulpilot import private_pilot_selection as selection
from schulpilot.db import DB, Job, PrivatePilotCall, PrivatePilotGrant, now
from schulpilot.private_pilot_decision import PhotoDecision
from schulpilot.private_pilot_photo_scope import PhotoBinding
from test_pilot_trial_preview import candidate  # noqa: F401

JOB = "7"*32
FIRST, SECOND = "notebook_first_read", "notebook_countercheck"


@pytest.mark.parametrize("reason", [
    "none", "first", "countercheck", "missing_record", "wrong_phase", "wrong_source",
    "stopped", "expired", "not_running",
])
def test_private_photo_selection_cannot_fallback(candidate, monkeypatch, reason):  # noqa: F811
    request, _, _ = candidate
    family, child, owner = (request[key] for key in ("family_id", "child_id", "owner_id"))
    stamp = int(now())
    approval = PhotoDecision(family, child, owner, stamp-60, stamp+60, 2, 60_000,
                             "a"*64, "b"*64, "c"*64)
    if reason == "expired":
        approval = replace(approval, ends=stamp-1)
    raw = json.dumps({"version": 1, **asdict(approval)}).encode()
    with DB.begin() as db:
        db.add(Job(id=JOB, child_id=child, kind="extract", payload={"operator_record": raw.decode()},
                   status="failed" if reason == "not_running" else "running", idempotency="artificial-selection"))
        if reason != "none":
            db.add(PrivatePilotGrant(family_id=family, child_id=child, owner_user_id=owner,
                starts=approval.starts, ends=approval.ends, call_limit=approval.call_limit,
                budget_micros=approval.budget_micros, decision_digest=approval.digest(),
                stopped_at=stamp if reason == "stopped" else None))
    bound = PhotoBinding(family, child, SECOND if reason == "countercheck" else FIRST, "8"*32, 1, "9"*64)
    monkeypatch.setattr(selection, "photo_binding", lambda _db, _job: bound if reason != "wrong_source" else None)
    loaded = []
    def record():
        loaded.append(True)
        return None if reason == "missing_record" else raw
    with DB() as db:
        kwargs = dict(countercheck=reason in {"countercheck", "wrong_phase"},
                      load_record=record)
        if reason == "none":
            assert selection.select_photo_transport(db, JOB, **kwargs) is None
        elif reason in {"first", "countercheck"}:
            scoped = selection.select_photo_transport(db, JOB, **kwargs)
            assert (scoped.family_id, scoped.job_id, scoped.decision) == (family, JOB, approval)
        else:
            with pytest.raises(selection.PrivatePhotoNotPermitted):
                selection.select_photo_transport(db, JOB, **kwargs)
        assert db.get(PrivatePilotCall, JOB) is None
    assert len(loaded) == int(reason in {"first", "countercheck", "missing_record"})
