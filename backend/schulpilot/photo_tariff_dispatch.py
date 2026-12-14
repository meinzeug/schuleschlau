"""Dispatch authorization for an already reserved, scoped normal photo leg."""
import json
from dataclasses import dataclass
from datetime import datetime, timezone

from .photo_quote_wire import project_openrouter_photo_dispatch
from .photo_tariff_reserve import phase_reserve


@dataclass(frozen=True)
class PhotoTariffDispatch:
    endpoint_json: str
    pinned_json: str
    observed_at: datetime
    digest: str
    usd_micros: int
    second: bool

    def permit(self, config, *, body, url, cache_header, second, now=None):
        """Check the final body against the exact amount already held in USD."""
        from .model_routing import selection

        if type(self.second) is not bool or second is not self.second or type(self.usd_micros) is not int:
            return False
        if not 0 < self.usd_micros == config.reserve_micros:
            return False
        try:
            tariff = json.loads(self.endpoint_json)
            reserved = phase_reserve(config, tariff, pinned=json.loads(self.pinned_json),
                                     observed_at=self.observed_at, now=now or datetime.now(timezone.utc))
            if reserved.usd_micros != self.usd_micros:
                return False
            used = project_openrouter_photo_dispatch(
                body, tariff, url=url, cache_header=cache_header, digest=self.digest,
                vision_profile=selection(config)["route"]["vision_budget"], eur_per_usd=1, fee_buffer_bps=0,
            )
            return 0 < used <= reserved.usd_micros
        except (AttributeError, KeyError, TypeError, ValueError):
            return False
