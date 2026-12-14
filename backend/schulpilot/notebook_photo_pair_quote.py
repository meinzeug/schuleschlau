"""Read-only rollout preflight; a quote never reserves funds or permits dispatch."""
from dataclasses import dataclass

from fastapi import HTTPException
from pydantic import ValidationError

from .ai_accounting import eur_amount
from .model_routing import (
    PRIVATE_NOTEBOOK_MAX_EUR_MICROS,
    enabled,
    policy_hash,
    select_route,
    selection,
    validate_ready,
)


@dataclass(frozen=True)
class Quote:
    first_tier: str
    second_tier: str
    first_eur_micros: int
    second_eur_micros: int
    config_revision: int
    plan_digest: str
    first_usd_micros: int | None = None
    second_usd_micros: int | None = None

    @property
    def total_eur_micros(self):
        return self.first_eur_micros + self.second_eur_micros

    @property
    def within_limit(self):
        return self.total_eur_micros <= PRIVATE_NOTEBOOK_MAX_EUR_MICROS


_ORDINARY_FIRST = {
    ("luna", "bounded_source_or_review"), ("luna", "bounded_literal_transcription"),
    ("sol", "recorded_transcription_failure"), ("sol", "recorded_difficulty"),
    ("sol", "extended_or_unclassified_teaching"), ("sol", "material_or_new_teaching"),
    ("astra", "recorded_ambiguity_after_support"),
}


def ordinary_pair_quote(config, *, first_features=None, first_snapshot=None, tariff_book=None, now=None):
    """Quote ordinary extraction and the independently routed second reading.

    Both quotes are from one configuration, but a caller must still pin this
    policy across both jobs, and enforce reservations before any transmission.
    At first reservation use recorded server-side features. For the second,
    use the first Usage route snapshot, not features that may have changed
    after the first transcription. Never pass a request-body snapshot.
    """
    if not (enabled(config) and config.privacy_approved and config.privacy_evidence
            and not config.production_block_reason and not config.emergency_stop):
        return None
    if (type(config.revision) is not int or config.revision < 0
            or (first_features is None) == (first_snapshot is None)
            or (first_features is not None and not isinstance(first_features, dict))
            or (first_snapshot is not None and not isinstance(first_snapshot, dict))):
        return None
    try:
        # The second real job carries material_check and the worker's feature
        # validator sets transcription_review on the server for that job.
        first = select_route(config, "extract", first_features, snapshot=first_snapshot)
        bound_first = selection(first)
        if (bound_first["tier"], bound_first["reason"]) not in _ORDINARY_FIRST:
            return None
        if first_snapshot is not None and any(first_snapshot.get(k) != v for k, v in bound_first.items()):
            # Extra accounting metadata is permitted, substituting a route,
            # pricing record, policy, or review reason is not.
            return None
        second = select_route(config, "extract", {"transcription_review": True})
        prices = []
        tiers = []
        bindings = []
        usd_prices = []
        if tariff_book is not None:
            from .photo_tariff_pair_book import PhotoTariffPairBook

            if type(tariff_book) is not PhotoTariffPairBook:
                return None
        for route in (first, second):
            validate_ready(route, image=True)
            selected = selection(route)
            if (not route.openrouter_require_zdr or not route.pricing_evidence
                    or route.input_per_million_micros is None or route.output_per_million_micros is None
                    or type(route.reserve_micros) is not int or route.reserve_micros <= 0):
                return None
            tariff_pin = None
            if tariff_book is None:
                usd_prices.append(route.reserve_micros)
                prices.append(eur_amount(route.reserve_micros, selected["budget"], reserve=True))
            else:
                phase, tariff_pin = tariff_book.quote_leg(route, now=now)
                usd_prices.append(phase.usd_micros)
                prices.append(phase.eur_micros)
            tiers.append(selected["tier"])
            bindings.append({
                "tier": selected["tier"],
                "reason": selected["reason"],
                "policy": selected["policy_hash"],
                "routing_version": selected["routing_version"],
                "prompt_version": selected["prompt_version"],
                "provider": route.provider,
                "reserve_usd_micros": usd_prices[-1],
                "reserve_eur_micros": prices[-1],
                "max_output_tokens": route.max_output_tokens,
            })
            if tariff_pin is not None:
                bindings[-1]["bounded_tariff"] = tariff_pin
        digest = policy_hash({"version": 1 if tariff_book is None else 2, "source": "notebook_photo_pair",
                              "provider_revision": config.revision, "phases": bindings})
        return Quote(*tiers, *prices, config.revision, digest, *(usd_prices if tariff_book is not None else (None, None)))
    except (HTTPException, ValidationError, KeyError, TypeError, ValueError):
        return None
