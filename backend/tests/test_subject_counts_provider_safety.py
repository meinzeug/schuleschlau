"""Synthetic guards for the separate fixed-photo real-provider harness."""
import json
from types import SimpleNamespace

import pytest
from test_auto_followup_real_ai_optin import checked_inherited_key, checked_reserved_route, checked_route
from test_model_routing import policy


def expected_for(value):
    return {tier: {"model": route["model"], "upstreams": route["upstreams"]}
            for tier, route in value["routes"].items()}


def test_route_requires_private_file_and_explicit_exact_single_upstreams(tmp_path):
    routes = policy()
    config = {"provider": "openrouter", "privacy_approved": True,
              "emergency_stop": False, "production_block_reason": "", "routing_policy": routes}
    path = tmp_path / 'route.json'
    path.write_text(json.dumps(config))
    path.chmod(0o600)
    expected = expected_for(routes)
    assert checked_route(path, expected) == config
    with pytest.raises(AssertionError):
        checked_route(path, {**expected, 'sol': {**expected['sol'], 'upstreams': ['other']}})
    with pytest.raises(AssertionError):
        checked_route(path, {**expected, 'sol': {**expected['sol'], 'model': 'other'}})
    path.chmod(0o644)
    with pytest.raises(AssertionError):
        checked_route(path, expected)
    path.chmod(0o600)
    link = tmp_path / 'link'
    link.symlink_to(path)
    with pytest.raises(AssertionError):
        checked_route(link, expected)


def test_no_key_file_and_explicit_inherited_key_required():
    checked_inherited_key({'SCHOOLSCHLAU_ISOLATED_USE_INHERITED_KEY': '1'}, 'synthetic')
    for env, key in [({}, 'synthetic'), ({'SCHOOLSCHLAU_ISOLATED_USE_INHERITED_KEY': '1'}, ''),
                     ({'SCHOOLSCHLAU_ISOLATED_USE_INHERITED_KEY': '1', 'SCHOOLSCHLAU_ISOLATED_KEY': '/tmp/key'}, 'synthetic')]:
        with pytest.raises(AssertionError):
            checked_inherited_key(env, key)


def test_every_reservation_requires_exact_model_upstream_status_and_bound():
    expected = expected_for(policy())
    item = SimpleNamespace(status='reserved', model=expected['sol']['model'], reserved_micros=1,
        route_snapshot={'tier': 'sol', 'route': expected['sol']})
    checked_reserved_route(item, expected)
    for override in [dict(status='settled'), dict(model='foreign'), dict(reserved_micros=5_000_001),
                     dict(route_snapshot={'tier': 'sol', 'route': {**expected['sol'], 'upstreams': ['foreign']}})]:
        invalid = SimpleNamespace(**{**vars(item), **override})
        with pytest.raises(AssertionError):
            checked_reserved_route(invalid, expected)
