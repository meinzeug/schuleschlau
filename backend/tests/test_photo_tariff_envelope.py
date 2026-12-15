"""Explicit synthetic endpoint records; no network or private database."""
import pytest
from schulpilot.photo_tariff_envelope import projected_notebook_wire_cost, upper_list_price_eur_micros

AZURE_LUNA = {"max_prompt_tokens": 922000, "max_completion_tokens": 128000, "pricing": {
    "image": "0", "request": "0", "prompt": "0.0000001", "completion": "0.0000005", "input_cache_write": "0.000000125",
    "web_search": "0.01", "overrides": [{"min_prompt_tokens": 272000, "prompt": "0.0000002",
                                        "input_cache_write": "0.00000025", "completion": "0.00000075"}]}}
FLEX_SOL = {"max_prompt_tokens": 922000, "max_completion_tokens": 128000, "pricing": {
    "image": "0", "request": "0", "prompt": "0.000001", "completion": "0.000005", "input_cache_write": "0.00000125",
    "overrides": [{"min_prompt_tokens": 272000, "prompt": "0.000002",
                   "input_cache_write": "0.0000025", "completion": "0.0000075"}]}}


@pytest.mark.parametrize("output_cap,buffer,expected", [(8000, 800, 2596693), (8000, 5000, 3606519), (6000, 5000, 3583644)])
def test_two_full_context_bounds(output_cap, buffer, expected):
    def quote(ep):
        return upper_list_price_eur_micros(ep, output_cap=output_cap, eur_per_usd="0.924215", fee_buffer_bps=buffer)
    assert quote(AZURE_LUNA) + quote(FLEX_SOL) == expected


@pytest.mark.parametrize("extra", [{"unknown": "0.01"}, {"image": "0.01"}, {"request": "-1"},
                                  {"prompt": "NaN"}, {"overrides": [{"min_prompt_tokens": 4, "image": "0.01"}]}])
def test_unaccounted_pricing_fails_closed(extra):
    endpoint = {**FLEX_SOL, "pricing": {**FLEX_SOL["pricing"], **extra}}
    with pytest.raises(ValueError):
        upper_list_price_eur_micros(endpoint, output_cap=8000, eur_per_usd="0.924215", fee_buffer_bps=800)

AZURE_SOL = {**FLEX_SOL, "pricing": {
    "image": "0", "request": "0", "prompt": "0.000002", "completion": "0.00001", "input_cache_write": "0.0000025",
    "overrides": [{"min_prompt_tokens": 272000, "prompt": "0.000004",
                   "input_cache_write": "0.000005", "completion": "0.000015"}]}}


def test_current_azure_photo_scenario_uses_actual_wire_size():
    common = dict(image_allowance=30000, output_cap=8000, eur_per_usd="0.924215", fee_buffer_bps=800)
    def pair(text_bytes):
        return sum(projected_notebook_wire_cost(ep, text_bytes=text_bytes, **common) for ep in (AZURE_LUNA, AZURE_SOL))
    assert 0 < pair(8192) < pair(32768) < 500000


@pytest.mark.parametrize("text,allowance", [(0, 30000), (32769, 30000), (3200, 0), (3200, 30001), (True, 30000)])
def test_unknown_or_large_photo_request_cannot_use_the_lower_estimate(text, allowance):
    with pytest.raises(ValueError):
        projected_notebook_wire_cost(AZURE_SOL, text_bytes=text, image_allowance=allowance,
                                     output_cap=8000, eur_per_usd="0.924215", fee_buffer_bps=800)

@pytest.mark.parametrize("missing", ["image", "request"])
def test_missing_fee_is_not_equivalent_to_explicit_zero(missing):
    pricing = {k: v for k, v in AZURE_SOL["pricing"].items() if k != missing}
    with pytest.raises(ValueError, match="fees must be explicit"):
        projected_notebook_wire_cost({**AZURE_SOL, "pricing": pricing}, text_bytes=3200,
                                     image_allowance=5000, output_cap=8000,
                                     eur_per_usd="0.924215", fee_buffer_bps=800)
