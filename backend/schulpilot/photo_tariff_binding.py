"""Compare current public endpoint tariffs with a time-bounded reserved copy.

This helper grants no dispatch rights. Use only with independently fetched
operator-approved endpoint metadata; no request payload can supply a tariff.
"""
import hashlib
import json
from datetime import datetime, timedelta, timezone

from .photo_tariff_envelope import upper_list_price_eur_micros

_MAX_AGE = timedelta(hours=6)
_KEYS = ("model_id", "tag", "name", "max_prompt_tokens", "max_completion_tokens", "pricing")
_MODELS = {"openai/gpt-6-luna", "openai/gpt-6.1-sol"}


def _identity(endpoint):
    if (endpoint.get("model_id") not in _MODELS or endpoint.get("tag") != "azure"
            or not isinstance(endpoint.get("name"), str) or not endpoint["name"].strip()):
        raise ValueError("Missing selected Azure endpoint identity")
    # Validate pricing shape and finite nonnegative rates before fingerprinting.
    upper_list_price_eur_micros(endpoint, output_cap=8000, input_allowance=1,
                               eur_per_usd=1, fee_buffer_bps=0)
    return hashlib.sha256(json.dumps({k: endpoint[k] for k in _KEYS}, sort_keys=True,
                                     separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def _age(observed_at, now):
    if (not isinstance(now, datetime) or now.utcoffset() != timedelta(0)
            or not isinstance(observed_at, datetime) or observed_at.utcoffset() != timedelta(0)
            or not timedelta(0) <= now - observed_at <= _MAX_AGE):
        raise ValueError("No current verified photo tariff")


def binding(endpoint, *, observed_at, now):
    _age(observed_at, now)
    return {"fingerprint": _identity(endpoint), "observed_at": observed_at.isoformat(),
            "version": 1}


def verify_binding(saved, latest, *, latest_at, now):
    """Stop when either observation expired or a price or endpoint drifted."""
    try:
        if set(saved) != {"fingerprint", "observed_at", "version"} or type(saved["version"]) is not int or saved["version"] != 1:
            raise ValueError
        original = datetime.fromisoformat(saved["observed_at"])
        _age(original, now)
        _age(latest_at, now)
        if latest_at.astimezone(timezone.utc) < original or _identity(latest) != saved["fingerprint"]:
            raise ValueError
    except (AttributeError, KeyError, TypeError, ValueError):
        raise ValueError("Reserved photo tariff expired or changed") from None
