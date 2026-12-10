"""Exercise the handoff contract without credentials, network or real data."""
from copy import deepcopy
from types import SimpleNamespace

import pytest
from schulpilot import private_pilot_package_transport as transport
from schulpilot.package_mixed_fraction_plan import REVISION
from schulpilot.package_prepared_graphics import _digest
from schulpilot.provider_receipts import request_receipt
from test_private_pilot_package_wire import URL, example


@pytest.fixture
def scenario(monkeypatch):
    cfg, body = example()
    source = SimpleNamespace(material_id="a"*32, revision=2)
    selected = SimpleNamespace(scope=SimpleNamespace(binding=SimpleNamespace(
        source=source, plan_digest="b"*64,
    )))
    plan = {"revision": REVISION, "package_plan_digest": "b"*64, "source": ["a"*32, 2, "p1"]}
    plan["digest"] = _digest(plan)
    quote = {"projected_micros": 90, "reserved_micros": cfg.reserve_micros}
    receipt = request_receipt("openrouter", body, body["response_format"]["json_schema"]["schema"])
    ticket = SimpleNamespace(route=SimpleNamespace(reserve_micros=cfg.reserve_micros))
    calls = []
    monkeypatch.setattr(transport, "claim_dispatch", lambda *_, **kw: calls.append(kw["quote"]) or ticket)
    monkeypatch.setattr(transport, "ready_to_send", lambda *_: True)
    monkeypatch.setattr(transport, "lock_dispatch_result", lambda _db, got, _cfg: got is ticket)
    result = SimpleNamespace(cost_source="reported", cost_micros=90, telemetry={
        "generation_id": "synthetic-generation", "finish_reason": "stop", "actual_model": cfg.model,
        "upstream": "Azure",
    }, request_receipt={**receipt, "cost_preflight": deepcopy(quote)})
    return transport.PackageTransport(selected), cfg, body, plan, quote, result, calls


def permit(scenario):
    guard, cfg, body, plan, quote, _, _ = scenario
    return guard.permit(cfg, probe=plan, url=URL, body=body, cache_header="false", quote=quote)


def test_one_exact_wire_and_actual_receipt(scenario):
    guard, cfg, _, _, quote, result, calls = scenario
    assert permit(scenario)
    assert not permit(scenario)
    assert calls == [quote]
    assert guard.publication_allowed(None, cfg, result)


def test_wrong_source_or_envelope_cannot_charge(scenario):
    guard, cfg, body, plan, quote, _, calls = scenario
    plan["source"][1] = 3
    plan["digest"] = _digest({key: value for key, value in plan.items() if key != "digest"})
    assert not permit(scenario)
    another = transport.PackageTransport(guard.selected)
    exact = {**plan, "source": ["a"*32, 2, "p1"]}
    exact["digest"] = _digest({key: value for key, value in exact.items() if key != "digest"})
    assert not another.permit(cfg, probe=exact, url=URL, body={**body, "tools": []}, cache_header="false", quote=quote)
    assert not calls


def test_wrong_receipt_or_unverified_cost_cannot_publish(scenario):
    guard, cfg, _, _, _, result, _ = scenario
    assert not guard.publication_allowed(None, cfg, result)
    assert permit(scenario)
    for field, value in (
        ("request_receipt", {}), ("cost_source", "unknown"), ("cost_micros", cfg.reserve_micros+1),
        ("telemetry", {**result.telemetry, "upstream": "different"}),
        ("telemetry", {**result.telemetry, "generation_id": None}),
    ):
        changed = SimpleNamespace(**(vars(result) | {field: value}))
        assert not guard.publication_allowed(None, cfg, changed)


def test_stop_blocks_after_claim_and_late_receipt(scenario, monkeypatch):
    guard, cfg, _, _, _, result, calls = scenario
    monkeypatch.setattr(transport, "ready_to_send", lambda *_: False)
    assert not permit(scenario)
    assert len(calls) == 1
    assert not guard.publication_allowed(None, cfg, result)
