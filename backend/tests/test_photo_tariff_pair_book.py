"""Apply cents-scale quote to both legs without changing general pricing."""
import json
from datetime import datetime, timedelta, timezone

from schulpilot.model_routing import select_route, selection
from schulpilot.notebook_photo_pair_quote import ordinary_pair_quote
from schulpilot.photo_tariff_binding import binding
from schulpilot.photo_tariff_pair_book import PhotoTariffPairBook, PhotoTariffRecord
from test_notebook_photo_pair_quote import configuration
from test_photo_tariff_binding import ENDPOINT
from test_photo_tariff_envelope import AZURE_LUNA


def test_both_legs_share_same_frozen_quote_and_phase_amounts():
    cfg = configuration(3_500_000, 3_500_000)
    cfg.max_output_tokens = 8000
    now = datetime.now(timezone.utc)
    for route in cfg.routing_policy["routes"].values():
        route["max_output_tokens"] = 8000
        route["vision_budget"] = {
            "version": 1, "model": route["model"], "upstreams": ["azure"], "basis": "operator_estimate",
            "max_side": 3200, "max_pixels": 16_000_000, "image_tokens": 30_000,
            "evidence": "Locally approved synthetic tariff test", "approved_at": int(now.timestamp()),
        }
    luna = {"name": "Azure | GPT-6 Luna", "tag": "azure", "model_id": "openai/gpt-6-luna", **AZURE_LUNA}
    records = tuple(PhotoTariffRecord(json.dumps(ep), json.dumps(binding(ep, observed_at=now, now=now)), now)
                    for ep in (luna, ENDPOINT))
    book = PhotoTariffPairBook(records)
    original = ordinary_pair_quote(cfg, first_features={})
    assert not original.within_limit and original.first_usd_micros is None
    discount = ordinary_pair_quote(cfg, first_features={}, tariff_book=book, now=now)
    assert discount.within_limit and 0 < discount.total_eur_micros < 520_000
    assert 0 < discount.first_usd_micros < discount.second_usd_micros < 500_000
    assert original.plan_digest != discount.plan_digest
    saved = selection(select_route(cfg, "extract", {}))
    refreshed = PhotoTariffPairBook(tuple(PhotoTariffRecord(r.endpoint_json, r.pin_json, now + timedelta(hours=1))
                                          for r in records))
    assert ordinary_pair_quote(cfg, first_snapshot=saved, tariff_book=refreshed, now=now+timedelta(hours=1)) == discount
    assert ordinary_pair_quote(cfg, first_features={}, tariff_book=book, now=now+timedelta(hours=7)) is None
    assert ordinary_pair_quote(cfg, first_features={}, tariff_book=PhotoTariffPairBook(records[:1]), now=now) is None
    assert ordinary_pair_quote(cfg, first_features={}, tariff_book=PhotoTariffPairBook(records + records[1:]), now=now) is None
