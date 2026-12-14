"""Last-mile estimator for a single already-paid-policy-bound notebook request."""
import base64
import binascii
import hashlib
import io
import json
import warnings

from PIL import Image

from .photo_tariff_envelope import projected_notebook_wire_cost

_PREFIX = "data:image/jpeg;base64,"
_MAX_JPEG_BYTES = 10 * 1024 * 1024
_MODELS = {"openai/gpt-6-luna", "openai/gpt-6.1-sol"}
_STANDARD_CHAT = "https://openrouter.ai/api/v1/chat/completions"


def project_openrouter_photo_dispatch(body, endpoint, *, url, cache_header, **quote):
    """Project the actual Standard-route adapter wire, not a generic HTTP body."""
    if url != _STANDARD_CHAT or cache_header != "false":
        raise ValueError("Photo transport endpoint or cache policy changed")
    try:
        policy = body["provider"]
        response_format = body["response_format"]
        schema = response_format["json_schema"]
        system, user = body["messages"]
        txt, img = user["content"]
        cap = policy["max_price"]
        if (set(body) != {"model", "max_tokens", "messages", "provider", "response_format",
                          "reasoning", "store", "prompt_cache_options"}
                or set(policy) != {"zdr", "data_collection", "only", "allow_fallbacks",
                                   "require_parameters", "max_price"}
                or set(cap) != {"prompt", "completion", "request"}
                or any(type(cap[k]) not in (int, float) or not 0 <= cap[k] < float("inf") for k in cap)
                or cap["request"] != 0
                or body["reasoning"] != {"effort": "medium", "exclude": True}
                or body["prompt_cache_options"] != {"mode": "explicit"}
                or set(response_format) != {"type", "json_schema"}
                or set(schema) != {"name", "strict", "schema"} or schema["name"] != "schulpilot"
                or schema["strict"] is not True or not isinstance(schema["schema"], dict)
                or set(system) != {"role", "content"} or set(user) != {"role", "content"}
                or set(txt) != {"type", "text"} or set(img) != {"type", "image_url"}
                or set(img["image_url"]) != {"url", "detail"}
                or type(body["max_tokens"]) is not int or not 0 < body["max_tokens"] <= 8000):
            raise ValueError
    except (AttributeError, KeyError, TypeError, ValueError):
        raise ValueError("Photo adapter request no longer matches approved shape") from None
    return project_photo_wire(body, endpoint, **quote)



def project_photo_wire(body, endpoint, *, digest, vision_profile, eur_per_usd, fee_buffer_bps):
    """Check actual prepared request; read no secrets, call no external service."""
    keys = {"model", "max_tokens", "messages", "provider", "response_format", "reasoning",
            "store", "prompt_cache_options", "usage"}
    if (not isinstance(body, dict) or set(body) - keys or body.get("store") is not False
            or body.get("model") not in _MODELS or endpoint.get("model_id") != body["model"]
            or endpoint.get("tag") != "azure" or vision_profile.get("model") != body["model"]
            or vision_profile.get("upstreams") != ["azure"]
            or vision_profile.get("basis") != "operator_estimate"):
        raise ValueError("Unbound or unsupported photo request")
    policy = body.get("provider")
    if (not isinstance(policy, dict) or policy.get("zdr") is not True
            or policy.get("data_collection") != "deny" or policy.get("allow_fallbacks") is not False
            or policy.get("only") != ["azure"] or policy.get("require_parameters") is not True):
        raise ValueError("Photo request lacks private single-provider routing")
    try:
        system, user = body["messages"]
        txt, img = user["content"]
        url = img["image_url"]["url"]
        if (system["role"] != "system" or user["role"] != "user" or txt["type"] != "text"
                or img["type"] != "image_url" or img["image_url"]["detail"] != "high"
                or not url.startswith(_PREFIX) or not isinstance(system["content"], str)
                or not isinstance(txt["text"], str) or body["response_format"]["type"] != "json_schema"):
            raise ValueError
        data = url[len(_PREFIX):]
        if len(data) > 4 * ((_MAX_JPEG_BYTES + 2) // 3):
            raise ValueError
        raw = base64.b64decode(data, validate=True)
        if not raw or len(raw) > _MAX_JPEG_BYTES or hashlib.sha256(raw).hexdigest() != digest:
            raise ValueError
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(raw)) as opened:
                w, h = opened.size
                if (opened.format != "JPEG" or max(w, h) > min(3200, vision_profile["max_side"])
                        or w * h > min(16_000_000, vision_profile["max_pixels"])):
                    raise ValueError
        size = len((system["content"] + txt["text"] + json.dumps(
            body["response_format"], ensure_ascii=False
        )).encode("utf-8"))
    except (AttributeError, KeyError, TypeError, ValueError, OSError, binascii.Error,
            Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise ValueError("Photo, request shape or source digest does not match the quote") from None
    return projected_notebook_wire_cost(
        endpoint, text_bytes=size, image_allowance=vision_profile["image_tokens"],
        output_cap=body["max_tokens"], eur_per_usd=eur_per_usd, fee_buffer_bps=fee_buffer_bps,
    )
