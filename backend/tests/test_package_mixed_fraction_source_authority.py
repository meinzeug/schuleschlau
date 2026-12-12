from copy import deepcopy
from types import SimpleNamespace

import pytest
from schulpilot import package_mixed_fraction_authority as authority
from schulpilot import package_mixed_fraction_snapshot as snapshot
from schulpilot import package_mixed_fraction_wire as wire
from test_package_mixed_fraction_evidence import DAY, MID
from test_package_mixed_fraction_source_probe import case
from test_package_mixed_fraction_wire import INTRO


def current_inputs(monkeypatch, *, mode="source_probe", count=5):
    value, _ = case()
    value["visual_context"]["references"] = []
    auth = {"day_id": DAY, "day_revision": 3, "source_revisions": {MID: 2}, "reference_digest": "9" * 64,
            "question_count": count, "learning_entry": {"units": [{"group_id": "g1", "subject": "Mathematik",
                "prefix": "math", "allocation_version": 2, "entry_mode": mode, "probes": []}]}}

    def fake_current(db, job, plan, *, queued=False):
        return value, auth

    monkeypatch.setattr(authority, "_current", fake_current)
    return value, auth


def test_rederive_exact_snapshot_for_provider_output(monkeypatch):
    _, auth = current_inputs(monkeypatch)
    monkeypatch.setattr(snapshot, "guard_context", lambda *_: None)
    job = SimpleNamespace(child_id="child")
    current = authority.source_probe_current(None, job, {}, expected_entry=auth["learning_entry"])
    value = wire.hydrate(current["wire"], {"introduction": INTRO})
    visuals, entry = snapshot.checked_source_probe(None, job, {}, current["marker"], value)
    assert visuals["status"] == "ready"
    assert visuals["steps"][0]["disclosure"] == "given"
    assert [len(steps) for steps in visuals["question_steps"].values()] == [0, 0, 1, 1, 0]
    assert len(visuals["receipts"]) == 3
    assert visuals["source_bindings"][0]["revision"] == 2
    assert entry == {"learning_entry": auth["learning_entry"]}
    for key in current["marker"]:
        changed = deepcopy(current["marker"])
        changed[key] = "b" * 64
        with pytest.raises(ValueError, match=wire.INVALID):
            snapshot.checked_source_probe(None, job, {}, changed, value)
    auth["day_revision"] += 1
    with pytest.raises(ValueError, match=wire.INVALID):
        snapshot.checked_source_probe(None, job, {}, current["marker"], value)


@pytest.mark.parametrize(("mode", "count"), [("source_probe", 3), ("prerequisite_probe", 5), ("reuse_evidence", 5)])
def test_different_learning_routes_remain_unchanged(monkeypatch, mode, count):
    current_inputs(monkeypatch, mode=mode, count=count)
    assert authority.source_probe_current(None, None, {}) is None
