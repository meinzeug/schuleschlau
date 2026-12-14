"""This accepts synthetic model metadata only; no external transport."""
from copy import deepcopy
from types import SimpleNamespace

import pytest
from schulpilot.db import ProviderConfig
from schulpilot.notebook_photo_pair_quote import ordinary_pair_quote
from test_model_routing import policy


def configuration(first, second):
    value = policy()
    value["routes"]["luna"]["reserve_micros"] = first
    value["routes"]["sol"]["reserve_micros"] = second
    return ProviderConfig(provider="openrouter", model="openai/gpt-6.1-sol", routing_policy=value,
        revision=1, reserve_micros=3_500_000, max_output_tokens=1000,
        privacy_approved=True, privacy_evidence="Synthetic operator evidence", production_block_reason="",
        emergency_stop=False)


def test_refuses_unrouted_legacy_config():
    assert ordinary_pair_quote(SimpleNamespace(provider="openrouter", routing_policy={}), first_features={}) is None


def test_distinguishes_independent_phase_hold_from_combined_ceiling():
    config = configuration(1_600_000, 1_800_000)
    before = deepcopy(config.routing_policy)
    result = ordinary_pair_quote(config, first_features={})
    assert (result.first_tier, result.second_tier) == ("luna", "sol")
    assert result.first_eur_micros == 1_728_000
    assert result.second_eur_micros == 1_944_000
    assert result.total_eur_micros == 3_672_000
    assert not result.within_limit
    assert before == config.routing_policy


@pytest.mark.parametrize(("first", "second", "features", "expected"), [
    (1_500_000, 1_800_000, {}, 3_564_000),
    (1_500_000, 1_333_333, {"poor_image": True}, 2_880_000),
])
def test_applies_recorded_difficulty_and_conservative_rounding(first, second, features, expected):
    result = ordinary_pair_quote(configuration(first, second), first_features=features)
    assert result.total_eur_micros == expected
    assert result.second_tier == "sol" and result.within_limit


def test_missing_under13_approval_does_not_yield_a_quote():
    config = configuration(1_500_000, 1_800_000)
    config.routing_policy["routes"]["sol"]["under13_approved"] = False
    assert ordinary_pair_quote(config, first_features={}) is None


def test_pair_digest_pins_policy_revision_and_effective_limits():
    config = configuration(1_500_000, 1_800_000)
    initial = ordinary_pair_quote(config, first_features={})
    assert initial.within_limit and len(initial.plan_digest) == 64
    assert ordinary_pair_quote(config, first_features={}) == initial
    config.max_output_tokens = 20
    assert ordinary_pair_quote(config, first_features={}).plan_digest != initial.plan_digest
    config.max_output_tokens = 1000
    config.revision += 1
    assert ordinary_pair_quote(config, first_features={}).plan_digest != initial.plan_digest
    config.revision -= 1
    config.routing_policy["budget"]["fee_reserve_bps"] = 900
    assert ordinary_pair_quote(config, first_features={}).plan_digest != initial.plan_digest


def test_pair_digest_changes_when_first_read_routes_differently():
    config = configuration(1_500_000, 1_800_000)
    routine = ordinary_pair_quote(config, first_features={})
    harder = ordinary_pair_quote(config, first_features={"poor_image": True})
    assert routine.first_tier != harder.first_tier
    assert routine.plan_digest != harder.plan_digest


def test_pair_quote_restores_exact_original_route_after_photo_facts_change():
    from schulpilot.model_routing import select_route, selection

    config = configuration(1_500_000, 1_800_000)
    initial = ordinary_pair_quote(config, first_features={})
    saved = {**selection(select_route(config, "extract", {})), "child_cost_control": {}}
    assert ordinary_pair_quote(config, first_snapshot=saved) == initial
    assert ordinary_pair_quote(config, first_features={"poor_image": True}) != initial
    assert ordinary_pair_quote(config, first_snapshot=saved, first_features={}) is None
    assert ordinary_pair_quote(config) is None


@pytest.mark.parametrize("changes", [
    {"reason": "pilot_preflight"}, {"reason": "recorded_transcription_review"},
    {"routing_version": "unexpected"}, {"prompt_version": "unexpected"}, {"policy_hash": "0"*64},
    {"route": {}}, {"budget": {}},
])
def test_second_quote_rejects_altered_or_inapplicable_saved_first_route(changes):
    from schulpilot.model_routing import select_route, selection

    config = configuration(1_500_000, 1_800_000)
    saved = {**selection(select_route(config, "extract", {})), **changes}
    assert ordinary_pair_quote(config, first_snapshot=saved) is None
