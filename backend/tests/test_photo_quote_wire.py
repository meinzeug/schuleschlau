"""Normalized fake JPEG and pure cost checks, no transport."""
import base64
import hashlib
import io

import pytest
from PIL import Image
from schulpilot.photo_quote_wire import project_photo_wire
from test_photo_tariff_envelope import AZURE_SOL


@pytest.fixture
def example():
    model = "openai/gpt-6.1-sol"
    image = io.BytesIO()
    Image.new("RGB", (800, 600), "white").save(image, format="JPEG")
    jpeg = image.getvalue()
    quote_args = dict(
        digest=hashlib.sha256(jpeg).hexdigest(), eur_per_usd="0.924215", fee_buffer_bps=800,
        endpoint={**AZURE_SOL, "model_id": model, "tag": "azure"},
        vision_profile={"model": model, "upstreams": ["azure"], "basis": "operator_estimate",
                        "max_side": 3200, "max_pixels": 16_000_000, "image_tokens": 30000},
    )
    body = {
        "model": model, "max_tokens": 8000, "store": False,
        "provider": {"zdr": True, "data_collection": "deny", "only": ["azure"],
                     "allow_fallbacks": False, "require_parameters": True},
        "response_format": {"type": "json_schema", "json_schema": {}},
        "messages": [{"role": "system", "content": "Eine Test-Heftseite."},
                     {"role": "user", "content": [{"type": "text", "text": "Nur ablesen."},
                      {"type": "image_url", "image_url": {"detail": "high", "url":
                       "data:image/jpeg;base64," + base64.b64encode(jpeg).decode()}}]}],
    }
    return body, quote_args


def test_cost_follows_measured_instructions_and_schema(example):
    body, args = example
    compact = project_photo_wire(body, **args)
    body["messages"][0]["content"] = "Prüftext " * 2048
    expanded = project_photo_wire(body, **args)
    assert 0 < compact < expanded < 460000


@pytest.mark.parametrize("change", ["wrong_digest", "fallback", "no_zdr", "extra_image", "long_text", "tools",
                                    "wrong_tariff", "wrong_geometry", "wrong_detail"])
def test_narrow_quote_rejects_changed_or_unbounded_wire(example, change):
    b, a = example
    if change == "wrong_digest":
        a["digest"] = "f"*64
    elif change == "fallback":
        b["provider"]["allow_fallbacks"] = True
    elif change == "no_zdr":
        b["provider"]["zdr"] = False
    elif change == "extra_image":
        b["messages"][1]["content"].append(b["messages"][1]["content"][1])
    elif change == "long_text":
        b["messages"][1]["content"][0]["text"] = "x"*32769
    elif change == "tools":
        b["tools"] = ["unsupported"]
    elif change == "wrong_tariff":
        a["endpoint"]["tag"] = "other"
    elif change == "wrong_geometry":
        a["vision_profile"]["max_side"] = 512
    else:
        b["messages"][1]["content"][1]["image_url"]["detail"] = "low"
    with pytest.raises(ValueError):
        project_photo_wire(b, **a)
