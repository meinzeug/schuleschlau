"""Actual provider adapter with artificial data and only intercepted HTTP."""
import json
from types import SimpleNamespace

import httpx
import pytest
from schulpilot import private_pilot_package_transport as transport
from schulpilot import providers
from schulpilot.package_mixed_fraction_wire import recheck
from test_package_mixed_fraction_source_probe import case, plan
from test_package_mixed_fraction_wire import INTRO
from test_package_transport import artificial
from test_private_pilot_package_route import prepared
from test_private_pilot_route import configs


@pytest.fixture
def prepared_call(monkeypatch):
    cfg = prepared(configs())
    payload = artificial(monkeypatch, subjects=("Mathematik",), chars=160, catalog=True, entry=False)
    probe = plan(*case())
    payload.update(package_partition=0, package_plan_digest=probe["package_plan_digest"],
                   preferences={"note": "Artificial privacy canary"})
    payload["selected_groups"][0]["round_question_count"] = 5
    material, revision, _ = probe["source"]
    selected = SimpleNamespace(scope=SimpleNamespace(binding=SimpleNamespace(
        source=SimpleNamespace(material_id=material, revision=revision),
        plan_digest=probe["package_plan_digest"],
    )))
    guard = transport.PackageTransport(selected)
    calls, quotes = [], []
    actual_client = httpx.Client

    def handle(request):
        assert request.url.host == "openrouter.ai"
        assert request.headers["X-OpenRouter-Cache"] == "false"
        assert "Artificial privacy canary" not in request.content.decode()
        assert "9/4" not in request.content.decode()
        calls.append(json.loads(request.content))
        return httpx.Response(200, json={
            "id": "gen-synthetic-math", "provider": "Azure", "model": cfg.model,
            "choices": [{"finish_reason": "stop", "message": {"content": json.dumps({"introduction": INTRO})}}],
            "usage": {"prompt_tokens": 112, "completion_tokens": 20, "cost": 0.000123},
        })

    def charge(_selection, _prepared, *, quote):
        quotes.append(quote)
        return SimpleNamespace(route=SimpleNamespace(reserve_micros=cfg.reserve_micros))

    monkeypatch.setattr(transport, "claim_dispatch", charge)
    monkeypatch.setattr(transport, "ready_to_send", lambda *_: True)
    monkeypatch.setattr(transport, "lock_dispatch_result", lambda *_: True)
    monkeypatch.setattr(providers, "external_allowed", lambda *a, **kw: None)
    monkeypatch.setattr(providers, "decrypt", lambda _: "synthetic-no-network-key")
    monkeypatch.setattr(providers.httpx, "Client", lambda **kw: actual_client(transport=httpx.MockTransport(handle)))
    return cfg, payload, probe, guard, calls, quotes


def test_exact_production_wire_connects_to_receipt_without_sending_the_page(prepared_call):
    cfg, payload, probe, guard, calls, quotes = prepared_call
    result = providers.request_provider(cfg, "package", payload, mixed_source_probe=probe, _private_package=guard)
    assert len(calls) == len(quotes) == 1
    assert result.cost_micros == 123 and result.request_receipt["cost_preflight"] == quotes[0]
    assert recheck(probe, result.data) is None
    assert guard.publication_allowed(None, cfg, result)
    with pytest.raises(providers.ProviderError) as repeated:
        providers.request_provider(cfg, "package", payload, mixed_source_probe=probe, _private_package=guard)
    assert repeated.value.code == "access_changed"
    assert len(calls) == len(quotes) == 1


@pytest.mark.parametrize("reason", ["image", "missing", "stopped"])
def test_input_or_stop_denial_never_contacts_provider(prepared_call, monkeypatch, reason):
    cfg, payload, probe, guard, calls, quotes = prepared_call
    kwargs = {"mixed_source_probe": probe, "_private_package": guard}
    if reason == "image":
        kwargs["image_bytes"] = b"artificial"
    elif reason == "missing":
        kwargs["mixed_source_probe"] = None
    else:
        monkeypatch.setattr(transport, "ready_to_send", lambda *_: False)
    with pytest.raises(providers.ProviderError) as denied:
        providers.request_provider(cfg, "package", payload, **kwargs)
    assert denied.value.code == "access_changed"
    assert denied.value.billing_result.cost_source == "cancelled"
    assert not calls and len(quotes) == int(reason == "stopped")
