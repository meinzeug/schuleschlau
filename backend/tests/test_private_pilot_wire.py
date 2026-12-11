"""Actual provider dispatch seam, with no network or access to a real account."""
import hashlib
from types import SimpleNamespace

import httpx
import pytest
from schulpilot import private_pilot_dispatch as permission
from schulpilot import providers
from schulpilot.db import DB, ProviderConfig
from schulpilot.material_review import VERSION
from schulpilot.model_routing import policy_hash, select_route
from test_material_auto_review import reading
from test_model_routing import setup_policy

FIXTURE = b"synthetic notebook image for dispatch only"
FIRST, SECOND = "notebook_first_read", "notebook_countercheck"


@pytest.mark.parametrize("countercheck,purpose,ready,posts,status", [
    (False, FIRST, True, 1, 200), (True, SECOND, True, 1, 200),
    (True, FIRST, True, 0, 200), (False, FIRST, False, 0, 200),
    (False, None, False, 0, 200),
    (False, FIRST, True, 1, 402), (True, SECOND, True, 1, 402),
    (False, FIRST, True, 1, 502), (True, SECOND, True, 1, 502),
])
def test_exact_provider_wire_must_obtain_matching_single_use_permission(
    household, monkeypatch, countercheck, purpose, ready, posts, status,
):
    family = household[0]["families"][0]["id"]
    setup_policy(family)
    with DB.begin() as db:
        cfg = db.get(ProviderConfig, 1)
        cfg.openrouter_free_only = False
        prepared = select_route(cfg, "extract", snapshot={
            "policy_hash": policy_hash(cfg.routing_policy), "tier": "sol" if countercheck else "luna",
            "reason": "synthetic photo test",
        })
    phases, requested = [], []
    expected = hashlib.sha256(FIXTURE).hexdigest()

    def claim(_family, _job, config, _decision, *, image_bytes, quote, expected_purpose):
        assert (_family, _job) == (family, "a"*32)
        assert config is prepared
        assert expected_purpose == (SECOND if countercheck else FIRST)
        assert hashlib.sha256(image_bytes).hexdigest() == expected
        assert 0 < quote["projected_micros"] <= quote["reserved_micros"] == prepared.reserve_micros
        phases.append("reserve")
        return SimpleNamespace(route=SimpleNamespace(purpose=purpose)) if purpose else None

    def before_post(scoped, config, *, image_bytes):
        assert config is prepared and scoped.route.purpose == purpose and image_bytes == FIXTURE
        phases.append("ready")
        return ready

    class NoNetwork:
        def __init__(self, *, timeout, follow_redirects):
            assert not follow_redirects
        def __enter__(self):
            return self
        def __exit__(self, *exc):
            pass
        def post(self, url, *, headers, json):
            assert phases == ["reserve", "ready"]
            requested.append(url)
            assert json["store"] is False
            assert json["provider"]["data_collection"] == "deny" and json["provider"]["zdr"] is True
            if status != 200:
                retry = {"Retry-After": "1"} if status == 402 else {}
                metadata = {"limit_source": "openrouter_in_flight_budget"} if status == 402 else {}
                return httpx.Response(status, headers=retry, json={
                    "error": {"code": status, "message": "synthetic provider failure", "metadata": metadata},
                })
            return httpx.Response(200, json={
                "id": "artificial-wire", "model": json["model"], "provider": "Azure",
                "usage": {"prompt_tokens": 10, "completion_tokens": 5, "cost": .00001},
                "choices": [{"finish_reason": "stop", "message": {"content": "not a valid transcription"}}],
            })

    monkeypatch.setattr(permission, "claim_dispatch", claim)
    monkeypatch.setattr(permission, "ready_to_send", before_post)
    monkeypatch.setattr(providers.httpx, "Client", NoNetwork)
    context = permission.PhotoTransport(family, "a"*32, None)
    payload = {"transcription_check": {"version": VERSION, "first_reading": reading()}} if countercheck else {}
    with pytest.raises(providers.ProviderError) as error:
        providers.request_provider(prepared, "extract", payload, FIXTURE, _private_photo=context)
    assert len(requested) == posts and (context.result_ticket is not None) == bool(posts)
    if status != 200:
        assert error.value.billing_result.telemetry["error_http_status"] == status
        assert error.value.code == ("not_configured" if status == 402 else "provider_unavailable")
    if not posts:
        assert error.value.billing_result.cost_micros == 0
        assert error.value.billing_result.telemetry["pre_dispatch"] is True
    with pytest.raises(providers.ProviderError):
        providers.request_provider(prepared, "extract", payload, FIXTURE, _private_photo=context)
    assert len(requested) == posts and phases.count("reserve") == 1
