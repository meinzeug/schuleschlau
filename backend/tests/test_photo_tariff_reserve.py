from types import SimpleNamespace

import pytest
from schulpilot.ai_accounting import eur_amount
from schulpilot.photo_tariff_binding import binding
from schulpilot.photo_tariff_reserve import phase_reserve
from test_photo_tariff_binding import ENDPOINT, NOW
from test_photo_tariff_envelope import AZURE_LUNA


def quote(endpoint, **changes):
    name = endpoint["model_id"]
    vision = {"model": name, "upstreams": ["azure"], "basis": "operator_estimate",
              "max_side": 3200, "max_pixels": 16_000_000, "image_tokens": 30_000}
    selected = {"region": "standard", "route": {"model": name, "upstreams": ["azure"], "vision_budget": vision},
                "budget": {"eur_per_usd": "0.924215", "fee_reserve_bps": 800}}
    kwargs = dict(provider="openrouter", model=name, openrouter_require_zdr=True, openrouter_free_only=False,
                  emergency_stop=False, privacy_approved=True, privacy_evidence="verified isolated test",
                  image_capable=True, structured_capable=True, pricing_evidence="known test rates",
                  max_output_tokens=8000, reserve_micros=3_620_000, _selected_route=selected)
    value = SimpleNamespace(**{**kwargs, **changes})
    reserve = phase_reserve(value, endpoint, pinned=binding(endpoint, observed_at=NOW, now=NOW),
                            observed_at=NOW, now=NOW)
    assert reserve.eur_micros == eur_amount(reserve.usd_micros, selected["budget"], reserve=True)
    return reserve


def test_identical_usd_amount_drives_reserve_and_eur_limit_for_both_phases():
    luna = {"name": "Azure | GPT-6 Luna", "tag": "azure", "model_id": "openai/gpt-6-luna", **AZURE_LUNA}
    first, second = quote(luna), quote(ENDPOINT)
    assert 0 < first.usd_micros < second.usd_micros < 500_000
    assert 470_000 < first.eur_micros + second.eur_micros < 500_000
    assert 900_000 < 2 * second.eur_micros < 1_000_000


@pytest.mark.parametrize("changes", [{"reserve_micros": 1}, {"emergency_stop": True}, {"max_output_tokens": 8001},
                                    {"openrouter_require_zdr": False}, {"privacy_approved": False},
                                    {"model": "openai/gpt-6-luna"}])
def test_reduced_reserve_does_not_override_existing_controls(changes):
    with pytest.raises(ValueError):
        quote(ENDPOINT, **changes)
