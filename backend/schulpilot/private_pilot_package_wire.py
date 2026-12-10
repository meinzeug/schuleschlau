"""Exact, text-only OpenRouter envelope for the first mixed-number pilot slice."""
import json

from . import package_mixed_fraction_wire as mixed
from .model_routing import policy_hash, selection

_HOSTS = {"standard": "openrouter.ai", "eu": "eu.openrouter.ai", "us": "us.openrouter.ai"}


def mixed_topic():
    # Keep a fresh small mapping; callers must never merge private context.
    return {"thema": "Gemischte Zahlen", "stufe": "Grundlagen",
            "methode": "Ganze bündeln und den Rest als Bruch schreiben"}


def wire_digest(config, url, body, *, cache_header):
    """Fingerprint only the exact allowed envelope, never credentials."""
    if config.provider != "openrouter" or cache_header != "false" or not isinstance(body, dict):
        return None
    try:
        evidence = selection(config)
        upstreams = evidence["route"]["upstreams"]
        host = _HOSTS[evidence["region"]]
        if (len(upstreams) != 1 or not upstreams[0] or config.model.endswith(":free")
                or config.openrouter_require_zdr is not True
                or type(config.max_output_tokens) is not int or config.max_output_tokens <= 0):
            return None
        if url != "https://" + host + "/api/v1/chat/completions":
            return None
        expected = {
            "model": config.model,
            "max_tokens": min(config.max_output_tokens, 1500),
            "messages": [
                {"role": "system", "content": mixed.RULES},
                {"role": "user", "content": [{"type": "text",
                    "text": json.dumps(mixed_topic(), ensure_ascii=False, separators=(",", ":"))}]},
            ],
            "provider": {
                "only": upstreams, "allow_fallbacks": False, "require_parameters": True,
                "data_collection": "deny", "zdr": True, "max_price": {
                    "prompt": config.input_per_million_micros / 1_000_000,
                    "completion": config.output_per_million_micros / 1_000_000, "request": 0,
                },
            },
            "response_format": {"type": "json_schema", "json_schema": {
                "name": "schulpilot", "strict": True, "schema": mixed.schema(),
            }},
            "reasoning": {"effort": "medium", "exclude": True},
            "store": False,
        }
        if config.model.startswith("openai/gpt-6"):
            expected["prompt_cache_options"] = {"mode": "explicit"}
        approved = policy_hash({"url": url, "body": expected, "cache": cache_header})
        actual = policy_hash({"url": url, "body": body, "cache": cache_header})
    except (AttributeError, KeyError, TypeError, ValueError):
        return None
    return approved if actual == approved else None
