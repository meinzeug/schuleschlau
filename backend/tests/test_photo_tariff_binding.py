from copy import deepcopy
from datetime import datetime, timedelta, timezone

import pytest
from schulpilot.photo_tariff_binding import binding, verify_binding
from test_photo_tariff_envelope import AZURE_SOL

NOW = datetime(2026, 12, 14, 7, tzinfo=timezone.utc)
ENDPOINT = {**AZURE_SOL, "model_id": "openai/gpt-6.1-sol", "tag": "azure", "name": "Azure | GPT-6.1 Sol"}


def test_current_verified_same_tariff_is_bound():
    saved = binding(ENDPOINT, observed_at=NOW - timedelta(hours=1), now=NOW)
    verify_binding(saved, deepcopy(ENDPOINT), latest_at=NOW, now=NOW)


@pytest.mark.parametrize("drift", ["cache", "tier_cache", "endpoint", "model", "limit", "stale", "future", "older"])
def test_drift_or_stale_tariff_stops_reduced_photo_reserve(drift):
    saved = binding(ENDPOINT, observed_at=NOW - timedelta(minutes=10), now=NOW)
    endpoint, latest_at, now = deepcopy(ENDPOINT), NOW, NOW
    if drift == "cache":
        endpoint["pricing"]["input_cache_write"] = "0.000006"
    elif drift == "tier_cache":
        endpoint["pricing"]["overrides"][0]["input_cache_write"] = "0.000006"
    elif drift == "endpoint":
        endpoint["name"] += " updated"
    elif drift == "model":
        endpoint["model_id"] = "openai/gpt-6-luna"
    elif drift == "limit":
        endpoint["max_prompt_tokens"] += 1
    elif drift == "stale":
        now += timedelta(hours=6)
        latest_at = now
    elif drift == "future":
        latest_at += timedelta(seconds=1)
    else:
        latest_at -= timedelta(minutes=11)
    with pytest.raises(ValueError, match="expired or changed"):
        verify_binding(saved, endpoint, latest_at=latest_at, now=now)
