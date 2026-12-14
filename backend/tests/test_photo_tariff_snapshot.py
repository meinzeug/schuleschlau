import json
from copy import deepcopy
from datetime import timedelta

import pytest
from schulpilot.photo_tariff_snapshot import book_from_snapshot, pinned_models, read_snapshot
from test_photo_tariff_binding import ENDPOINT, NOW
from test_photo_tariff_envelope import AZURE_LUNA

LUNA = {**AZURE_LUNA, "model_id": "openai/gpt-6-luna", "tag": "azure", "name": "Azure | GPT-6 Luna"}


def snapshot(ep=None, *, t=NOW):
    return json.dumps({"version": 1, "observed_at": t.isoformat(),
                       "endpoints": [LUNA, ENDPOINT if ep is None else ep]}).encode()


def test_only_same_recent_tariffs_can_refresh_a_pinned_pair():
    prior = pinned_models(book_from_snapshot(snapshot(), now=NOW))
    later = NOW + timedelta(hours=1)
    fresh = book_from_snapshot(snapshot(t=later), original_pins=prior, now=later)
    assert pinned_models(fresh) == prior and all(r.observed_at == later for r in fresh.records)
    changed = deepcopy(ENDPOINT)
    changed["pricing"]["input_cache_write"] = "0.001"
    with pytest.raises(ValueError):
        book_from_snapshot(snapshot(changed, t=later), original_pins=prior, now=later)


@pytest.mark.parametrize("data", [b"", b"x" * 65537, b'{"version":1,"version":1}', snapshot(LUNA),
                                  snapshot(t=NOW - timedelta(hours=7)),
                                  snapshot({**ENDPOINT, "secret": "unrecognized"})])
def test_bad_untrusted_or_stale_snapshot_cannot_enable_lower_quote(data):
    with pytest.raises(ValueError):
        book_from_snapshot(data, now=NOW)


@pytest.mark.parametrize("path", ["relative", "/tmp/file.json", "/etc/schuleschlau/../file"])
def test_snapshot_path_is_operator_only(path):
    with pytest.raises(ValueError):
        read_snapshot(path)
