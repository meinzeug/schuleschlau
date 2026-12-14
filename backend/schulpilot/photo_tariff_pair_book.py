"""Immutable trusted tariff input for a scoped, two-phase photo quote."""
import json
from dataclasses import dataclass
from datetime import datetime, timezone

from .photo_tariff_reserve import phase_reserve


@dataclass(frozen=True)
class PhotoTariffRecord:
    endpoint_json: str
    pin_json: str
    observed_at: datetime


@dataclass(frozen=True)
class PhotoTariffPairBook:
    records: tuple[PhotoTariffRecord, ...]

    def quote_leg(self, config, *, now=None):
        matching = []
        for record in self.records:
            endpoint = json.loads(record.endpoint_json)
            if endpoint.get("model_id") == config.model:
                matching.append((endpoint, record))
        if len(matching) != 1:
            raise ValueError("A photo leg needs exactly one verified provider tariff")
        endpoint, record = matching[0]
        pin = json.loads(record.pin_json)
        phase = phase_reserve(config, endpoint, pinned=pin, observed_at=record.observed_at,
                              now=now or datetime.now(timezone.utc))
        # Do not use the refreshed observation timestamp as the pair identity:
        # only the original, still-valid reserved tariff pin belongs in the hold.
        return phase, pin
