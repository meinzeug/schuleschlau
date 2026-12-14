"""The actual HTTP send cannot precede the discount's final-body check."""
import hashlib
import io
import json
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from PIL import Image
from schulpilot import providers
from schulpilot.photo_tariff_binding import binding
from schulpilot.photo_tariff_dispatch import PhotoTariffDispatch
from schulpilot.photo_tariff_reserve import phase_reserve
from test_photo_tariff_binding import ENDPOINT


@pytest.mark.parametrize("change", ["none", "wrong_digest", "wrong_phase", "wrong_usd", "long_text", "not_photo"])
def test_scoped_adapter_gate_never_sends_invalid_body(monkeypatch, change):
    image = io.BytesIO()
    Image.new("RGB", (800, 600), "white").save(image, format="JPEG")
    jpeg = image.getvalue()
    model = ENDPOINT["model_id"]
    vision = {"model": model, "upstreams": ["azure"], "basis": "operator_estimate", "max_side": 3200,
              "max_pixels": 16_000_000, "image_tokens": 30_000}
    config = SimpleNamespace(provider="openrouter", model=model, encrypted_key="not-a-key", capability_evidence="",
                             max_output_tokens=8000, reserve_micros=3_620_000, pricing_evidence="checked",
                             privacy_approved=True, privacy_evidence="isolated fixture", image_capable=True,
                             structured_capable=True, emergency_stop=False, openrouter_free_only=False,
                             openrouter_require_zdr=True, input_per_million_micros=4_000_000,
                             output_per_million_micros=15_000_000,
                             _selected_route={"region": "standard", "route": {"model": model, "upstreams": ["azure"],
                                                                               "vision_budget": vision},
                                              "budget": {"eur_per_usd": "0.924215", "fee_reserve_bps": 800}})
    now = datetime.now(timezone.utc)
    pin = binding(ENDPOINT, observed_at=now, now=now)
    config.reserve_micros = phase_reserve(config, ENDPOINT, pinned=pin, observed_at=now, now=now).usd_micros
    digest = hashlib.sha256(jpeg).hexdigest() if change != "wrong_digest" else "0" * 64
    bound = PhotoTariffDispatch(json.dumps(ENDPOINT), json.dumps(pin), now, digest,
                               config.reserve_micros + (change == "wrong_usd"), change == "wrong_phase")
    attempted = []

    class Reached(Exception):
        pass

    class NoNetwork:
        def __init__(self, **kw):
            assert not kw["follow_redirects"]

        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

        def post(self, url, *, headers, json):
            attempted.append(url)
            raise Reached

    monkeypatch.setattr(providers, "external_allowed", lambda *_a, **_kw: None)
    monkeypatch.setattr(providers, "decrypt", lambda _k: "synthetic-only")
    monkeypatch.setattr(providers.httpx, "Client", NoNetwork)
    if change == "long_text":
        system_text = providers.system_text
        monkeypatch.setattr(providers, "system_text", lambda *a, **k: system_text(*a, **k) + "x" * 32769)
    payload = {}
    with pytest.raises(Reached if change == "none" else providers.ProviderError):
        providers.request_provider(config, "unit" if change == "not_photo" else "extract", payload, jpeg,
                                   _photo_tariff=bound)
    assert len(attempted) == (1 if change == "none" else 0)
