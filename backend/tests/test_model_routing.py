"""Synthetic money and routes; these tests never call an external provider."""

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy

import httpx
import pytest
from fastapi import HTTPException
from pydantic import ValidationError
from schulpilot import db as database
from schulpilot import providers
from schulpilot.ai_accounting import allocate_fee, response_metrics
from schulpilot.config import settings
from schulpilot.db import DB, ChildCostBucket, CreditPurchase, Family, Job, ProviderConfig, Usage, UsageBucket, uid
from schulpilot.model_routing import RoutingPolicy, choose_tier, features_for, job_config, select_route
from schulpilot.providers import ProviderError, Result, reserve, settle
from sqlalchemy import func, select
from test_providers import configured


def policy():
    # Browser journeys can replace the domain clock after this module was imported.
    checked_at = int(database.now())
    routes = {}
    for tier, model, reserve_cost in [('luna', 'openai/gpt-6-luna', 10000), ('sol', 'openai/gpt-6.1-sol', 20000)]:
        routes[tier] = dict(model=model, upstreams=['azure'], input_per_million_micros=100000,
            output_per_million_micros=500000, max_output_tokens=1000, reserve_micros=reserve_cost,
            image_capable=True, capability_evidence='Synthetic supported parameters',
            pricing_evidence='Synthetic price ceiling', privacy_evidence='Synthetic ZDR route and disabled workspace logging',
            evaluated=True, under13_approved=True, verified_at=checked_at)
    return dict(version=1, enabled=True, revision='test-policy-1', routes=routes,
        budget=dict(eur_per_usd='1', fx_evidence='Synthetic conservative bound, not a market quote',
            fx_checked_at=checked_at, fee_reserve_bps=800))


def setup_policy(family_id, *, hard=None):
    configured(family_id)
    with DB.begin() as db:
        cfg = db.get(ProviderConfig, 1)
        cfg.provider = 'openrouter'
        cfg.model = 'openai/gpt-6.1-sol'
        cfg.routing_policy = policy()
        if hard is not None:
            cfg.routing_policy = {**cfg.routing_policy, 'budget': {**cfg.routing_policy['budget'],
                'target_eur_micros': hard, 'warning_eur_micros': hard, 'hard_eur_micros': hard}}
        cfg.reserve_micros = 100000
        cfg.production_block_reason = ''
        family = db.get(Family, family_id)
        family.call_limit, family.budget_micros = 1000, 1000000


def test_photo_policy_uses_the_simulated_day_and_enforces_freshness(monkeypatch, request):
    from datetime import date

    from schulpilot import model_routing
    from test_thirty_school_days import install_month_clock

    install_month_clock({"date": date(2024, 2, 29)}, monkeypatch, request)
    config = ProviderConfig(provider="openrouter", routing_policy=policy(),
                            reserve_micros=100000, max_output_tokens=4096)
    route = select_route(config, "extract")
    model_routing.validate_ready(route, image=True)
    now = int(model_routing.now())
    assert config.routing_policy["budget"]["fx_checked_at"] == now
    assert {r["verified_at"] for r in config.routing_policy["routes"].values()} == {now}

    # The fixture must not disable validation of either timestamp.
    for section, field in (("budget", "fx_checked_at"), ("route", "verified_at")):
        for delta in (301, -(31 * 86400 + 1)):
            changed = select_route(config, "extract")
            model_routing.selection(changed)[section][field] = now + delta
            with pytest.raises(HTTPException) as raised:
                model_routing.validate_ready(changed, image=True)
            assert raised.value.status_code == 503


def test_routes_use_recorded_need_and_do_not_fall_back(api, household):
    parent, child = household
    setup_policy(parent['families'][0]['id'])
    assert choose_tier('extract', {}) == ('luna', 'bounded_literal_transcription')
    assert choose_tier('extract', {'poor_image': True})[0] == 'sol'
    assert choose_tier('unit', {})[0] == 'sol'
    with DB() as db:
        cfg = db.get(ProviderConfig, 1)
        with pytest.raises(HTTPException) as raised:
            select_route(cfg, 'coach', {'uncertain': 2, 'errors': 3})
        assert raised.value.status_code == 503  # Missing Astra cannot silently use Sol.
        job = Job(child_id=child['id'], kind='unit', payload={}, idempotency='route-guard-001')
        db.add(job)
        db.flush()
        usage = reserve(db, db.get(Family, parent['families'][0]['id']), child['id'], job.id, 'unit')
        assert usage.model == 'openai/gpt-6.1-sol' and usage.route_snapshot['tier'] == 'sol'
        cfg.routing_policy = {**cfg.routing_policy, 'revision': 'changed-policy'}
        with pytest.raises(HTTPException) as raised:
            job_config(db, job)
        assert raised.value.status_code == 409


@pytest.mark.parametrize('function,features,tier', [
    ('tutor', {'sources_known': True, 'source_count': 1, 'source_chars': 1200, 'question_chars': 60}, 'luna'),
    ('coach', {'source_chars': 3000}, 'luna'),
    ('unit', {'sources_known': True, 'source_count': 1, 'source_chars': 1800, 'subject_count': 1}, 'luna'),
    ('coach_practice', {'sources_known': True, 'source_count': 2, 'source_chars': 2500, 'subject_count': 1}, 'luna'),
    ('package', {'sources_known': True, 'source_count': 9, 'source_chars': 6000, 'subject_count': 3}, 'sol'),
    ('tutor', {'sources_known': True, 'source_count': 1, 'source_chars': 1200, 'errors': 2}, 'sol'),
    ('coach', {'source_chars': 3000, 'uncertain': 1}, 'sol'),
    ('extract', {'poor_image': True}, 'sol'),
    ('unit', {}, 'sol'),
    ('language_project', {}, 'sol'),
    ('coach', {'uncertain': 2, 'errors': 3}, 'sol'),
])
def test_explicit_economy_policy_uses_recorded_scope_without_model_router(function, features, tier):
    assert choose_tier(function, features, economy=True)[0] == tier


def test_tutor_economy_route_reads_own_sources_and_preserves_reserved_choice(api, household):
    from schulpilot.db import Child, Material, TutorTurn

    parent, child = household
    setup_policy(parent['families'][0]['id'])
    with DB.begin() as db:
        cfg = db.get(ProviderConfig, 1)
        cfg.routing_policy = {**cfg.routing_policy, 'economy_mode': True}
        material = Material(child_id=child['id'], title='Künstliche Bruchregel', content='Zähler und Nenner gleich erweitern.',
                            subject='Mathematik', confirmed=True)
        db.add(material)
        db.flush()
        turn = TutorTurn(child_id=child['id'], user_id=db.get(Child, child['id']).user_id,
                         material_id=material.id, question='Was heißt erweitern?',
                         source_revisions=[{'id': material.id, 'revision': material.revision}])
        db.add(turn)
        db.flush()
        job = Job(child_id=child['id'], kind='tutor', payload={'turn_id': turn.id}, idempotency='economy-help-test')
        db.add(job)
        db.flush()
        facts = features_for(db, child['id'], job.id)
        assert facts['sources_known'] and facts['source_count'] == 1
        usage = reserve(db, db.get(Family, parent['families'][0]['id']), child['id'], job.id, 'tutor')
        assert usage.model == cfg.routing_policy['routes']['luna']['model']
        assert usage.route_snapshot['reason'] == 'bounded_source_help'
        # Later context growth cannot silently upgrade an already reserved job.
        material.content = 'Künstlicher umfangreicher Unterricht. ' * 400
        assert job_config(db, job, 'tutor').model == usage.model


def test_routing_features_reject_foreign_job_before_loading_private_context(api, household):
    from conftest import create_child

    parent, child = household
    sibling = create_child(api, parent, 'economy-sibling')
    with DB.begin() as db:
        job = Job(child_id=sibling['id'], kind='unit', payload={}, idempotency='foreign-economy-job')
        db.add(job)
        db.flush()
        with pytest.raises(HTTPException) as raised:
            features_for(db, child['id'], job.id)
        assert raised.value.status_code == 403


def test_invalid_or_stale_route_cannot_be_enabled(api, household):
    value = policy()
    value['routes']['sol']['model'] = value['routes']['luna']['model']
    with pytest.raises(ValidationError):
        RoutingPolicy.model_validate(value)
    value = policy()
    value['routes']['luna']['reasoning'] = 'low'
    with pytest.raises(ValidationError):
        RoutingPolicy.model_validate(value)
    parent, child = household
    fid = parent['families'][0]['id']
    setup_policy(fid)
    with DB.begin() as db:
        cfg = db.get(ProviderConfig, 1)
        value = deepcopy(cfg.routing_policy)
        value['routes']['sol']['under13_approved'] = False
        cfg.routing_policy = value
    with DB() as db, pytest.raises(HTTPException) as raised:
        reserve(db, db.get(Family, fid), child['id'], uid(), 'unit')
    assert raised.value.status_code == 503 and 'Datenschutz' in raised.value.detail


def test_parallel_child_budget_and_same_job_are_atomic(api, household):
    parent, child = household
    fid = parent['families'][0]['id']
    setup_policy(fid, hard=45000)  # Two Sol reservations of EUR 0.0216 each.
    def one(job_id):
        try:
            with DB.begin() as db:
                return reserve(db, db.get(Family, fid), child['id'], job_id, 'unit').id
        except HTTPException as e:
            return e.status_code
    shared = uid()
    with ThreadPoolExecutor(max_workers=4) as pool:
        duplicate = list(pool.map(one, [shared] * 4))
    assert len(set(duplicate)) == 1 and isinstance(duplicate[0], str)
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(one, [uid() for _ in range(4)]))
    assert sum(isinstance(v, str) for v in results) == 1
    assert results.count(429) == 3
    with DB() as db:
        assert db.scalar(select(func.count()).select_from(Usage)) == 2
        bucket = db.scalar(select(ChildCostBucket))
        assert (bucket.calls, bucket.encumbered_eur_micros, bucket.unknown_calls) == (2, 43200, 2)


def test_billed_invalid_output_is_counted_once_and_fee_receipts_are_separate(api, household):
    parent, child = household
    fid = parent['families'][0]['id']
    setup_policy(fid)
    with DB.begin() as db:
        db.add(CreditPurchase(id='synthetic-receipt', credits_micros=100000, fee_micros=5500))
        db.flush()
        usage = reserve(db, db.get(Family, fid), child['id'], uid(), 'unit')
        result = Result({}, 100, 200, 10000, telemetry={'reasoning_tokens': 50}, cost_source='reported')
        settle(db, usage, result, failed=True)
        settle(db, usage, result, failed=True)
    with DB() as db:
        usage = db.scalar(select(Usage))
        assert usage.status == 'failed_billed' and usage.cost_micros == 10000
        assert usage.allocated_fee_micros == 550 and usage.charged_eur_micros == 10550
        bucket = db.get(ChildCostBucket, usage.child_budget_id)
        assert bucket.calls == 1 and bucket.encumbered_eur_micros == 10550 and bucket.unknown_calls == 0
        receipt = db.get(CreditPurchase, 'synthetic-receipt')
        assert receipt.consumed_micros == 10000 and receipt.allocated_fee_micros == 550
        assert db.get(UsageBucket, usage.bucket_ids[0]).known_cost_micros == 10000


def test_missing_usage_or_fee_receipt_keeps_hold(api, household):
    parent, child = household
    fid = parent['families'][0]['id']
    setup_policy(fid)
    with DB.begin() as db:
        usage = reserve(db, db.get(Family, fid), child['id'], uid(), 'unit')
        settle(db, usage, Result({}, 100, 200, None, cost_source='unknown'), failed=True)
    with DB() as db:
        usage = db.scalar(select(Usage))
        assert usage.cost_micros is None
        assert db.get(UsageBucket, usage.bucket_ids[0]).encumbered_micros == 20000
        assert db.get(ChildCostBucket, usage.child_budget_id).encumbered_eur_micros == 21600
    with DB.begin() as db:
        usage = reserve(db, db.get(Family, fid), child['id'], uid(), 'unit')
        settle(db, usage, Result({}, 100, 200, 10000, cost_source='reported'))
        assert usage.charged_eur_micros is None  # A missing receipt is not zero fees.


def test_fee_allocation_cumulative_rounding_and_unused_credit(api):
    with DB.begin() as db:
        db.add(CreditPurchase(id='synthetic-tiny-receipt', credits_micros=3, fee_micros=2))
        db.flush()
        assert [allocate_fee(db, 1) for _ in range(3)] == [0, 1, 1]
        assert allocate_fee(db, 1) is None


def test_usage_does_not_double_count_reasoning_and_ignores_private_metadata():
    result = response_metrics({'id': 'gen-test-001', 'provider': 'Azure', 'model': 'openai/gpt-6-luna',
        'secret': 'private', 'usage': {'cost': '0.00000001', 'prompt_tokens': 100,
            'completion_tokens': 200, 'completion_tokens_details': {'reasoning_tokens': 50}}}, 123)
    assert result['cost_micros'] == 1 and result['output_tokens'] == 200
    assert result['telemetry']['reasoning_tokens'] == 50 and 'private' not in str(result)
    assert response_metrics({'usage': {}}, 0)['cost_micros'] is None


def test_openrouter_payload_locks_privacy_model_and_reasoning_and_accounts_invalid_json(api, household, monkeypatch):
    parent, _ = household
    setup_policy(parent['families'][0]['id'])
    calls = []
    class Client:
        def __init__(self, **kwargs): pass
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def post(self, url, *, headers, json):
            assert headers['X-OpenRouter-Cache'] == 'false'
            calls.append((url, json))
            return httpx.Response(200, json={'id': 'gen-artificial-001', 'model': json['model'], 'provider': 'Azure',
                'usage': {'prompt_tokens': 100, 'completion_tokens': 20, 'cost': .00002},
                'choices': [{'finish_reason': 'stop', 'message': {'content': 'invalid JSON'}}]})
    monkeypatch.setattr(providers.httpx, 'Client', Client)
    with DB() as db:
        cfg = select_route(db.get(ProviderConfig, 1), 'unit')
    with pytest.raises(ProviderError) as raised:
        providers.request_provider(cfg, 'unit', {'material': {'content': 'Synthetic confirmed material'}})
    assert raised.value.billing_result.cost_micros == 20
    url, body = calls[0]
    assert url == 'https://openrouter.ai/api/v1/chat/completions'
    assert body['model'] == 'openai/gpt-6.1-sol'
    assert body['reasoning'] == {'effort': 'medium', 'exclude': True}
    assert body['provider']['only'] == ['azure']
    assert body['provider']['allow_fallbacks'] is False and body['provider']['zdr'] is True
    assert body['provider']['data_collection'] == 'deny' and body['provider']['require_parameters'] is True
    assert not any(k in body for k in ('tools', 'plugins', 'audio'))



@pytest.mark.parametrize("region,host", [("standard", "openrouter.ai"), ("eu", "eu.openrouter.ai")])
def test_both_photo_reads_keep_exact_region_privacy_and_wire_quote(household, monkeypatch, region, host):
    """Test the actual request assembly without any live provider account or call."""
    import base64
    import io
    import json

    from PIL import Image
    from schulpilot.extraction import request_payload
    from schulpilot.material_review import VERSION, check_request
    from schulpilot.model_routing import policy_hash
    from test_extraction import transcription

    setup_policy(household[0]["families"][0]["id"])
    mixed = {**policy(), "region": region}
    if region == "eu":
        mixed["regional_access_evidence"] = "Mock regional endpoint only"
    photo = io.BytesIO()
    Image.new("RGB", (240, 320), "white").save(photo, "JPEG")
    jpeg = photo.getvalue()
    calls = []

    class RecordingClient:
        def __init__(self, *, timeout, follow_redirects):
            assert not follow_redirects

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def post(self, url, *, headers, json):
            assert headers["X-OpenRouter-Cache"] == "false"
            calls.append((url, json))
            return httpx.Response(200, json={
                "id": f"gen-mock-read-{len(calls)}", "model": json["model"], "provider": "Azure",
                "usage": {"prompt_tokens": 100, "completion_tokens": 20, "cost": .00002},
                "choices": [{"finish_reason": "stop", "message": {"content": payload_json}}],
            })

    payload_json = json.dumps(transcription())
    monkeypatch.setattr(providers.httpx, "Client", RecordingClient)
    with DB.begin() as db:
        cfg = db.get(ProviderConfig, 1)
        cfg.routing_policy = mixed
        read = select_route(cfg, "extract", snapshot={
            "policy_hash": policy_hash(mixed), "tier": "luna", "reason": "bounded_literal_transcription",
        })
        check = select_route(cfg, "extract", snapshot={
            "policy_hash": policy_hash(mixed), "tier": "sol", "reason": "independent_countercheck",
        })
    # Explicitly probe that extra context supplied by a caller is not sent.
    extra = {"recent_outcomes": ["never forwarded"], "family_id": "not for transport"}
    first = providers.request_provider(read, "extract", extra, jpeg)
    check_payload = {"version": VERSION, "first_reading": first.data}
    second = providers.request_provider(check, "extract", extra | {"transcription_check": check_payload}, jpeg)
    assert len(calls) == 2
    for (url, body), config, result, allowed in zip(
        calls, (read, check), (first, second), (request_payload(), check_request(check_payload)), strict=True,
    ):
        assert url == f"https://{host}/api/v1/chat/completions"
        assert body["model"] == config.model
        assert body["store"] is False
        assert not {"tools", "plugins", "audio", "metadata"}.intersection(body)
        assert body["provider"] == {
            "only": ["azure"], "allow_fallbacks": False, "require_parameters": True,
            "data_collection": "deny", "zdr": True,
            "max_price": {"prompt": .1, "completion": .5, "request": 0},
        }
        system, user = body["messages"]
        prompt, image = user["content"]
        assert json.loads(prompt["text"]) == allowed
        src = image["image_url"]
        assert src["detail"] == "high"
        assert base64.b64decode(src["url"].split(",", 1)[1], validate=True) == jpeg
        raw_schema = body["response_format"]["json_schema"]["schema"]
        wire_text = len((system["content"] + prompt["text"] + json.dumps(raw_schema)).encode())
        receipt = result.request_receipt
        estimate = receipt["cost_preflight"]
        assert body["max_tokens"] == receipt["max_output_tokens"] == config.max_output_tokens
        assert estimate["text_bytes"] == wire_text
        assert estimate["image_input_allowance"] == len(src["url"].split(",", 1)[1])
        assert estimate["guaranteed_invoice_ceiling"] is False
        assert 0 < estimate["projected_micros"] <= estimate["reserved_micros"] == config.reserve_micros
        assert "never forwarded" not in repr(receipt) and "data:image" not in repr(receipt)

        # One micro below the exact quoted request must be refused before HTTP
        # dispatch, rather than producing a billed failure or a retry.
        config.reserve_micros = estimate["projected_micros"] - 1
        phase_payload = extra if config is read else extra | {"transcription_check": check_payload}
        before = len(calls)
        with pytest.raises(ProviderError) as refused:
            providers.request_provider(config, "extract", phase_payload, jpeg)
        assert len(calls) == before
        error = refused.value
        assert error.code == "cost_preflight"
        billing = error.billing_result
        assert billing.cost_micros == 0 and billing.cost_source == "cancelled"
        assert billing.telemetry == {
            "pre_dispatch": True,
            "cost_preflight": {**estimate, "reserved_micros": config.reserve_micros},
        }


def test_paid_operator_probe_uses_fixed_templates_is_metered_and_does_not_approve_astra(api, household, monkeypatch):
    from schulpilot import operator_probe
    from schulpilot.db import OperatorJob

    parent, _ = household
    setup_policy(parent['families'][0]['id'])
    object.__setattr__(settings, 'synthetic_ai_enabled', True)
    calls = []
    def fixed(config, function, payload, **kwargs):
        assert kwargs == {'synthetic_fixture': True, 'private_probe': True}
        assert payload == {}
        calls.append((function, config.model))
        return Result({}, 100, 50, 1000, telemetry={'upstream': 'Azure'}, cost_source='reported')
    monkeypatch.setattr(operator_probe, 'request_provider', fixed)
    with DB() as db:
        job_id = operator_probe.enqueue('synthetic-operator', db)['id']
    assert operator_probe.work_one()
    with DB() as db:
        job = db.get(OperatorJob, job_id)
        assert job.status == 'completed'
        assert len(job.report) == 3 and all(r['available'] for r in job.report)
        assert sum(r['cost_micros_usd'] for r in job.report) == 3000
        assert db.get(UsageBucket, 'routing-probe:' + job_id).encumbered_micros == 3000
        assert db.get(ProviderConfig, 1).production_block_reason == ''
    assert calls == [('extract', 'openai/gpt-6-luna'), ('unit', 'openai/gpt-6.1-sol'), ('package', 'openai/gpt-6.1-sol')]


def test_chargeable_invalid_operator_output_is_not_a_success(api, household, monkeypatch):
    from schulpilot import operator_probe
    from schulpilot.db import OperatorJob

    parent, _ = household
    setup_policy(parent['families'][0]['id'])
    object.__setattr__(settings, 'synthetic_ai_enabled', True)
    def invalid(*args, **kwargs):
        raise ProviderError('Synthetic invalid schema', billing_result=Result({}, 100, 20, 1000, cost_source='reported'))
    monkeypatch.setattr(operator_probe, 'request_provider', invalid)
    with DB() as db:
        job_id = operator_probe.enqueue('synthetic-operator', db)['id']
    operator_probe.work_one()
    with DB() as db:
        job = db.get(OperatorJob, job_id)
        assert job.status == 'failed' and not any(r['available'] for r in job.report)
        assert all(r['cost_micros_usd'] == 1000 for r in job.report)
        assert db.get(UsageBucket, 'routing-probe:' + job_id).known_cost_micros == 3000
        assert db.get(ProviderConfig, 1).production_block_reason


def test_local_switch_needs_server_key_and_preserves_stricter_limits(api, household, monkeypatch):
    import io
    import json

    from schulpilot import openrouter_setup

    parent, _ = household
    fid = parent['families'][0]['id']
    configured(fid)
    document = json.dumps({'policy': policy(), 'evidence': 'Synthetic explicit operator switch for a local test.'})
    monkeypatch.setattr('sys.stdin', io.StringIO(document))
    with pytest.raises(SystemExit):
        openrouter_setup.configure()
    object.__setattr__(settings, 'openrouter_api_key', 'SYNTHETIC-NOT-A-REAL-KEY')
    monkeypatch.setattr('sys.stdin', io.StringIO(document))
    openrouter_setup.configure()
    with DB() as db:
        cfg = db.get(ProviderConfig, 1)
        assert cfg.provider == 'openrouter' and cfg.reasoning_effort == 'medium'
        assert cfg.global_limit_micros == 1000000 and cfg.reserve_micros == 1000
        assert cfg.production_block_reason
        assert db.get(Family, fid).call_limit == 3 and db.get(Family, fid).budget_micros == 3000


def test_local_paid_switch_can_explicitly_resize_hold_without_raising_quotas(api, household, monkeypatch):
    import io
    import json

    from schulpilot import openrouter_setup
    from schulpilot.db import Audit

    parent, _ = household
    fid = parent['families'][0]['id']
    configured(fid)
    object.__setattr__(settings, 'openrouter_api_key', 'SYNTHETIC-NOT-A-REAL-KEY')
    document = {'policy': policy(), 'evidence': 'Synthetic explicit paid reservation and switch.',
                'reservation_micros': 150000}
    monkeypatch.setattr('sys.stdin', io.StringIO(json.dumps(document)))
    openrouter_setup.configure()
    with DB() as db:
        cfg = db.get(ProviderConfig, 1)
        assert cfg.reserve_micros == 150000 and cfg.global_limit_micros == 1000000
        assert cfg.production_block_reason
        assert db.get(Family, fid).call_limit == 3 and db.get(Family, fid).budget_micros == 3000
        assert db.scalar(select(Audit.id).where(Audit.action == 'provider.explicit_paid_reservation'))
    # The explicitly configured reservation may exceed the historical 0.25 USD
    # bound; the operator schema now caps it at 10 USD without changing quotas.
    document['reservation_micros'] = 10_000_000
    assert openrouter_setup.Configuration.model_validate(document).reservation_micros == 10_000_000
    document['reservation_micros'] = 10_000_001
    with pytest.raises(ValidationError):
        openrouter_setup.Configuration.model_validate(document)
