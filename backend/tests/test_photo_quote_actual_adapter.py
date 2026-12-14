"""Check both actual adapter request shapes with a fake HTTP client."""
import copy
import hashlib
import io
from types import SimpleNamespace

import pytest
from PIL import Image
from schulpilot import material_review, providers
from schulpilot.photo_quote_wire import project_openrouter_photo_dispatch
from test_photo_tariff_envelope import AZURE_LUNA, AZURE_SOL


class Captured(Exception):
    pass


@pytest.fixture
def pair_wire(monkeypatch):
    jpeg = io.BytesIO()
    Image.new("RGB", (800, 600), "white").save(jpeg, format="JPEG")
    image = jpeg.getvalue()
    monkeypatch.setattr(providers, "external_allowed", lambda *_a, **_kw: None)
    monkeypatch.setattr(providers, "decrypt", lambda _k: "synthetic-only")
    sent = []

    class CaptureOnly:
        def __init__(self, **kw):
            assert kw.get("follow_redirects") is False

        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

        def post(self, url, *, headers, json):
            sent.append((url, headers["X-OpenRouter-Cache"], copy.deepcopy(json)))
            raise Captured

    monkeypatch.setattr(providers.httpx, "Client", CaptureOnly)
    prices = (AZURE_LUNA, AZURE_SOL)
    calls = ({}, {"transcription_check": {"version": material_review.VERSION, "first_reading": {
        "subject": "Mathematik", "topic": "Gemischte Zahlen", "content": "9 : 4 = 2 Rest 1.",
        "source_blocks": [], "uncertainties": [], "homework": [], "legibility": "readable",
    }}})
    pair = []
    for model_suffix, endpoint, payload in zip(("gpt-6-luna", "gpt-6.1-sol"), prices, calls, strict=True):
        model = "openai/" + model_suffix
        vision = {"model": model, "upstreams": ["azure"], "basis": "operator_estimate", "max_side": 3200,
                  "max_pixels": 16_000_000, "image_tokens": 30_000}
        config = SimpleNamespace(provider="openrouter", model=model, encrypted_key="not-a-key",
                                 capability_evidence="", max_output_tokens=8000, reserve_micros=3_620_000,
                                 input_per_million_micros=4_000_000, output_per_million_micros=15_000_000,
                                 _selected_route={"region": "standard", "route": {"upstreams": ["azure"],
                                                                                   "vision_budget": vision}})
        with pytest.raises(Captured):
            providers.request_provider(config, "extract", payload, image)
        url, cache, body = sent[-1]
        pair.append((body, {"endpoint": {**endpoint, "model_id": model, "tag": "azure"}, "url": url,
                            "cache_header": cache, "digest": hashlib.sha256(image).hexdigest(),
                            "vision_profile": vision, "eur_per_usd": "0.924215", "fee_buffer_bps": 800}))
    assert len(sent) == 2
    return pair


def test_both_real_adapter_shapes_fit_under_fifty_cents_without_http(pair_wire):
    first, second = pair_wire
    assert "first_reading" not in first[0]["messages"][1]["content"][0]["text"]
    assert "first_reading" in second[0]["messages"][1]["content"][0]["text"]
    prices = [project_openrouter_photo_dispatch(body, **kw) for body, kw in pair_wire]
    assert 0 < prices[0] < prices[1] and sum(prices) < 500_000


@pytest.mark.parametrize("change", ["redirect", "implicit_cache", "plugin", "changed_cap", "extra_schema"])
def test_adapter_shape_changes_fail_closed(pair_wire, change):
    body, args = pair_wire[-1]
    if change == "redirect":
        args["url"] = "https://eu.openrouter.ai/api/v1/chat/completions"
    elif change == "implicit_cache":
        args["cache_header"] = None
    elif change == "plugin":
        body["provider"]["extra"] = True
    elif change == "changed_cap":
        body["max_tokens"] = 8001
    else:
        body["response_format"]["json_schema"]["additional"] = False
    with pytest.raises(ValueError):
        project_openrouter_photo_dispatch(body, **args)
