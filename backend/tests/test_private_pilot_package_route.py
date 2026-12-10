"""Pure checks for a capped text package; no network or credentials."""
from copy import deepcopy

import pytest
from schulpilot.model_routing import policy_hash, select_route
from schulpilot.private_pilot_route import package_route, photo_route
from test_private_pilot_route import FIRST, configs


def prepared(config, tier="luna"):
    return select_route(config, "package", snapshot={
        "policy_hash": policy_hash(config.routing_policy),
        "tier": tier, "reason": "focused_source_practice",
    })


def test_text_package_has_its_own_route_evidence():
    current = configs()
    request = prepared(current)
    package = package_route(request, current)
    photo = photo_route(FIRST, request, current)
    assert package and photo
    assert package.purpose == "notebook_package" and package.reserve_micros == 10_000
    assert package.digest != photo.digest
    assert package_route(prepared(current, "sol"), current) is None


@pytest.mark.parametrize("change", ["structured", "upstream", "under13", "stop", "price", "region", "zdr"])
def test_changed_package_route_denies_original_request(change):
    original = configs()
    request = prepared(original)
    current = configs()
    current.routing_policy = deepcopy(original.routing_policy)
    route = current.routing_policy["routes"]["luna"]
    if change == "structured":
        request.structured_capable = False
    elif change == "upstream":
        route["upstreams"].append("different")
        request = prepared(current)
    elif change == "under13":
        route["under13_approved"] = False
        request = prepared(current)
    elif change == "stop":
        current.emergency_stop = True
    elif change == "price":
        route["output_per_million_micros"] += 1
    elif change == "region":
        current.routing_policy.update(region="eu", regional_access_evidence="Synthetic approval only")
    else:
        request.openrouter_require_zdr = False
    assert package_route(request, current) is None
