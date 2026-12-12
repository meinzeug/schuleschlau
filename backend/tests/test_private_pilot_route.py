"""Pure photo-route checks, no live request and no secrets."""
from copy import deepcopy

import pytest
from schulpilot.db import ProviderConfig
from schulpilot.model_routing import policy_hash, select_route
from schulpilot.private_pilot_route import photo_route
from test_model_routing import policy

FIRST, SECOND = "notebook_first_read", "notebook_countercheck"


def configs(region="standard"):
    value = policy()
    value["region"] = region
    if region != "standard":
        value["regional_access_evidence"] = "Artificial regional evidence for tests only"
    return ProviderConfig(
        revision=1, provider="openrouter", model=value["routes"]["sol"]["model"], routing_policy=value,
        privacy_approved=True, privacy_evidence="Synthetic operator settings", emergency_stop=False,
        production_block_reason="", openrouter_free_only=False, reserve_micros=100_000, max_output_tokens=5000,
    )


def prepared(current, tier="luna"):
    return select_route(current, "extract", snapshot={
        "policy_hash": policy_hash(current.routing_policy), "tier": tier, "reason": "test_only"
    })


def test_route_binding_is_distinct_by_purpose_and_region():
    standard, eu = configs(), configs("eu")
    first = photo_route(FIRST, prepared(standard), standard)
    second = photo_route(SECOND, prepared(standard, "sol"), standard)
    other = photo_route(FIRST, prepared(eu), eu)
    assert all(proof is not None for proof in (first, second, other))
    assert len({proof.digest for proof in (first, second, other)}) == 3
    assert (first.reserve_micros, second.reserve_micros) == (10_000, 20_000)
    assert not photo_route(SECOND, prepared(standard), standard)
    assert not photo_route("notebook_coach", prepared(standard), standard)


@pytest.mark.parametrize("change", ["revision", "region", "upstream", "price", "reservation", "stopped",
    "privacy", "free_only", "model", "zdr", "reasoning", "budget", "providers", "prepared_policy"])
def test_changed_route_cannot_reuse_old_binding(change):
    source = configs()
    request = prepared(source)
    target = configs()
    # Ignore tiny clock drift when constructing the target synthetic fixture.
    target.routing_policy = deepcopy(source.routing_policy)
    if change == "revision":
        target.revision += 1
    elif change == "region":
        target.routing_policy.update(region="eu", regional_access_evidence="Synthetic approval only")
    elif change == "upstream":
        target.routing_policy["routes"]["luna"]["upstreams"] = ["other-upstream"]
    elif change == "price":
        target.routing_policy["routes"]["luna"]["output_per_million_micros"] += 1
    elif change == "budget":
        target.routing_policy["budget"]["fee_reserve_bps"] += 1
    elif change == "reservation":
        request.reserve_micros -= 1
    elif change == "stopped":
        target.emergency_stop = True
    elif change == "privacy":
        target.privacy_approved = False
    elif change == "free_only":
        target.openrouter_free_only = True
    elif change == "model":
        request.model = "openai/alternate"
    elif change == "zdr":
        request.openrouter_require_zdr = False
    elif change == "reasoning":
        request.reasoning_effort = "high"
    elif change == "prepared_policy":
        request.routing_policy = deepcopy(request.routing_policy)
        request.routing_policy["enabled"] = False
    else:
        request._selected_route["route"]["upstreams"].append("different")
    assert not photo_route(FIRST, request, target)


def test_current_multi_upstream_and_unapproved_minor_route_are_rejected():
    cfg = configs()
    route = cfg.routing_policy["routes"]["luna"]
    route["upstreams"].append("different")
    assert not photo_route(FIRST, prepared(cfg), cfg)
    route["upstreams"].pop()
    route["under13_approved"] = False
    assert not photo_route(FIRST, prepared(cfg), cfg)

@pytest.mark.parametrize("target", ["current", "prepared", "snapshot"])
def test_malformed_policy_or_selection_returns_no_binding(target):
    cfg = configs()
    request = prepared(cfg)
    if target == "current":
        cfg.routing_policy = ["malformed"]
    elif target == "prepared":
        request.routing_policy = ["malformed"]
    else:
        request._selected_route = ["malformed"]
    assert photo_route(FIRST, request, cfg) is None


@pytest.mark.parametrize(("function", "tier", "purpose"), [
    ("extract", "luna", FIRST), ("extract", "sol", SECOND), ("package", "luna", "notebook_package"),
])
def test_private_reservation_enforces_eur_cap_with_fees_without_changing_normal_route(function, tier, purpose):
    from schulpilot.ai_accounting import eur_amount
    from schulpilot.model_routing import selection
    from schulpilot.private_pilot_route import package_route

    cfg = configs()
    cfg.reserve_micros = 4_000_000
    cfg.routing_policy["routes"][tier]["reserve_micros"] = 3_617_499
    budget = cfg.routing_policy["budget"]
    budget.update(eur_per_usd="0.924", fee_reserve_bps=800)
    snapshot = {"policy_hash": policy_hash(cfg.routing_policy), "tier": tier, "reason": "pilot_preflight"}
    confined = select_route(cfg, function, snapshot=snapshot)
    normal = select_route(cfg, function, snapshot={**snapshot, "reason": "reserved_route"})
    get_route = package_route if function == "package" else lambda x, y: photo_route(purpose, x, y)
    assert normal.reserve_micros == 3_617_499
    assert eur_amount(normal.reserve_micros, budget, reserve=True) > 3_600_000
    assert eur_amount(confined.reserve_micros, budget, reserve=True) <= 3_600_000
    assert eur_amount(confined.reserve_micros + 1, budget, reserve=True) > 3_600_000
    assert cfg.routing_policy["routes"][tier]["reserve_micros"] == 3_617_499
    assert (confined.model, confined.max_output_tokens) == (normal.model, normal.max_output_tokens)
    assert get_route(normal, cfg) is None
    assert get_route(confined, cfg).reserve_micros == confined.reserve_micros
    replayed = select_route(cfg, function, snapshot=selection(confined))
    assert get_route(replayed, cfg) == get_route(confined, cfg)
