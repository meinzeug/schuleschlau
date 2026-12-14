"""Bridge verified photo endpoint tariffs to existing USD/EUR accounting units."""
from dataclasses import dataclass

from .ai_accounting import eur_amount
from .model_routing import selection
from .photo_tariff_binding import verify_binding
from .photo_tariff_envelope import projected_notebook_wire_cost

_MAX_TEXT = 32768


@dataclass(frozen=True)
class PhaseReserve:
    usd_micros: int
    eur_micros: int


def phase_reserve(config, tariff, *, pinned, observed_at, now):
    """Bound one narrowly configured photo leg before a body exists.

    Do not copy this amount onto unrelated requests. A final-body check is
    required separately, and the ledger must still settle actual provider use.
    """
    verify_binding(pinned, tariff, latest_at=observed_at, now=now)
    route = selection(config)
    meta = route["route"]
    profile = meta.get("vision_budget") or {}
    if (config.provider != "openrouter" or route["region"] != "standard"
            or config.openrouter_require_zdr is not True or config.openrouter_free_only
            or config.emergency_stop or not config.privacy_approved or not config.privacy_evidence
            or not config.image_capable or not config.structured_capable or not config.pricing_evidence
            or config.model != meta["model"] or tariff["model_id"] != config.model
            or meta["upstreams"] != ["azure"] or profile.get("model") != config.model
            or profile.get("upstreams") != ["azure"] or profile.get("basis") != "operator_estimate"
            or type(profile.get("max_side")) is not int or not 0 < profile["max_side"] <= 3200
            or type(profile.get("max_pixels")) is not int or not 0 < profile["max_pixels"] <= 16_000_000
            or type(config.max_output_tokens) is not int or not 0 < config.max_output_tokens <= 8000):
        raise ValueError("Selected route cannot use bounded photo prices")
    usd = projected_notebook_wire_cost(
        tariff, text_bytes=_MAX_TEXT, image_allowance=profile.get("image_tokens"),
        output_cap=config.max_output_tokens, eur_per_usd=1, fee_buffer_bps=0,
    )
    if type(config.reserve_micros) is not int or not 0 < usd <= config.reserve_micros:
        raise ValueError("Bounded photo cost exceeds selected route reservation")
    eur = eur_amount(usd, route["budget"], reserve=True)
    if eur <= 0:
        raise ValueError("No usable EUR conversion")
    return PhaseReserve(usd, eur)
