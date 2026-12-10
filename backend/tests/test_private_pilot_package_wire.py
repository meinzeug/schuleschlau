"""The approved wire contains no notebook words, images, identifiers or history."""
import json
from copy import deepcopy

from schulpilot import package_mixed_fraction_wire as mixed
from schulpilot.model_routing import selection
from schulpilot.private_pilot_package_wire import mixed_topic, wire_digest
from test_private_pilot_package_route import prepared
from test_private_pilot_route import configs

URL = "https://openrouter.ai/api/v1/chat/completions"


def example():
    config = prepared(configs())
    content = json.dumps({
        "thema": "Gemischte Zahlen", "stufe": "Grundlagen",
        "methode": "Ganze bündeln und den Rest als Bruch schreiben",
    }, ensure_ascii=False, separators=(",", ":"))
    body = {
        "model": config.model, "max_tokens": min(config.max_output_tokens, 1500),
        "messages": [{"role": "system", "content": mixed.RULES},
                     {"role": "user", "content": [{"type": "text", "text": content}]}],
        "provider": {
            "only": selection(config)["route"]["upstreams"][:], "allow_fallbacks": False,
            "data_collection": "deny", "require_parameters": True, "zdr": True, "max_price": {
                "prompt": config.input_per_million_micros / 1_000_000,
                "completion": config.output_per_million_micros / 1_000_000, "request": 0,
            },
        },
        "response_format": {"type": "json_schema", "json_schema": {
            "name": "schulpilot", "strict": True, "schema": mixed.schema(),
        }},
        "reasoning": {"effort": "medium", "exclude": True},
        "store": False, "prompt_cache_options": {"mode": "explicit"},
    }
    return config, body


def test_exact_wire_returns_stable_proof_without_mutating_input():
    config, body = example()
    old = deepcopy(body)
    proof = wire_digest(config, URL, body, cache_header="false")
    assert proof and len(proof) == 64
    assert wire_digest(config, URL, body, cache_header="false") == proof
    assert body == old
    topic = mixed_topic()
    topic["private_notes"] = "never sent"
    assert "private_notes" not in mixed_topic()


def test_extra_context_tools_image_or_altered_schema_denied():
    config, body = example()
    for part in (
        {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,artificial"}},
        {"type": "text", "text": "Artificial private history canary"},
    ):
        changed = deepcopy(body)
        changed["messages"][1]["content"].append(part)
        assert not wire_digest(config, URL, changed, cache_header="false")
    for changes in ({"tools": []}, {"plugins": []}, {"store": 0}, {"max_tokens": 1501},
                    {"response_format": {"type": "json_object"}}):
        assert not wire_digest(config, URL, body | changes, cache_header="false")


def test_provider_region_cache_price_or_privacy_change_denied():
    config, body = example()
    assert not wire_digest(config, URL, body, cache_header="true")
    assert not wire_digest(config, URL.replace("openrouter.ai", "eu.openrouter.ai"), body, cache_header="false")
    for changes in ({"data_collection": "allow"}, {"zdr": False}, {"allow_fallbacks": True},
                    {"only": ["other"]}, {"max_price": {"prompt": 100}}):
        changed = body | {"provider": body["provider"] | changes}
        assert not wire_digest(config, URL, changed, cache_header="false")
    config.openrouter_require_zdr = False
    assert not wire_digest(config, URL, body, cache_header="false")
