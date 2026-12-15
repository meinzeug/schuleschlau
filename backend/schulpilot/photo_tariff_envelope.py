"""Conservative, read-only scenario model for one exact OpenRouter endpoint."""

from decimal import ROUND_CEILING, Decimal, InvalidOperation

# Only this wire profile is supported. Bundled search is not used for photos.
_TOKEN_PRICE = ("prompt", "completion", "input_cache_write", "input_cache_read")
_AUX = frozenset({"discount", "web_search", "overrides"})
_KNOWN_ZERO = frozenset({"image", "request", "audio", "video"})


def _cost(value):
    try:
        n = Decimal(value)
    except (InvalidOperation, ValueError, TypeError):
        raise ValueError("Invalid endpoint tariff") from None
    if not n.is_finite() or n < 0:
        raise ValueError("Invalid endpoint tariff")
    return n


def upper_list_price_eur_micros(endpoint, *, output_cap, eur_per_usd, fee_buffer_bps, input_allowance=None):
    """Model the worst input/cache/output tier; never return settlement evidence.

    Caller must verify the live model, upstream and data policy and enforce the
    declared output cap with exactly one image and no plugins or tools.
    """
    top = endpoint.get("pricing")
    bounds = (endpoint.get("max_prompt_tokens"), endpoint.get("max_completion_tokens"))
    if (not isinstance(top, dict) or any(type(x) is not int or x <= 0 for x in bounds)
            or type(output_cap) is not int or not 0 < output_cap <= bounds[1]
            or type(fee_buffer_bps) is not int or not 0 <= fee_buffer_bps <= 5000):
        raise ValueError("Missing or unusable endpoint bounds")
    if set(top) - set(_TOKEN_PRICE) - _AUX - _KNOWN_ZERO:
        raise ValueError("Unknown tariff component")
    if not {"image", "request"} <= top.keys():
        raise ValueError("Image and request fees must be explicit")
    if any(_cost(top.get(k, 0)) != 0 for k in _KNOWN_ZERO):
        raise ValueError("Unexpected separate media or request pricing")
    if not all(k in top for k in ("prompt", "completion")):
        raise ValueError("Input and output prices must be explicit")
    tiers = top.get("overrides", [])
    if not isinstance(tiers, list):
        raise ValueError("Malformed tiered pricing")
    charge = [
        {k: _cost(top[k]) if k in top else Decimal(0) for k in _TOKEN_PRICE}
    ]
    for item in tiers:
        if (not isinstance(item, dict) or set(item) - set(_TOKEN_PRICE) - {"min_prompt_tokens"}
                or type(item.get("min_prompt_tokens")) is not int or item["min_prompt_tokens"] < 0):
            raise ValueError("Unknown tiered pricing")
        charge.append({k: _cost(item[k]) if k in item else charge[0][k] for k in _TOKEN_PRICE})
    fx = _cost(eur_per_usd)
    if fx == 0:
        raise ValueError("Missing exchange rate")
    max_in = max(row[k] for row in charge for k in ("prompt", "input_cache_write", "input_cache_read"))
    max_out = max(row["completion"] for row in charge)
    # No discount or cache-hit assumption; the highest input rate is used on
    # every token, even if the request would normally fit a cheaper tier.
    if input_allowance is None:
        input_allowance = bounds[0]
    elif type(input_allowance) is not int or not 0 < input_allowance <= bounds[0]:
        raise ValueError("Invalid input allowance")
    gross = (input_allowance * max_in + output_cap * max_out) * fx * (1 + Decimal(fee_buffer_bps) / 10000)
    return int((gross * 1_000_000).to_integral_value(rounding=ROUND_CEILING))


def projected_notebook_wire_cost(
    endpoint, *, text_bytes, image_allowance, output_cap, eur_per_usd, fee_buffer_bps
):
    """Estimate a tightly scoped normal photo; do not treat as billing proof."""
    if type(text_bytes) is not int or not 0 < text_bytes <= 32768:
        raise ValueError("Photo instructions or source exceed the bounded wire profile")
    if type(image_allowance) is not int or not 0 < image_allowance <= 30000:
        raise ValueError("No matching approved one-photo allowance")
    return upper_list_price_eur_micros(
        endpoint, output_cap=output_cap, eur_per_usd=eur_per_usd,
        fee_buffer_bps=fee_buffer_bps, input_allowance=text_bytes + image_allowance + 4096,
    )
