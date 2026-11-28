"""One real, reserved OCR call for one fixed synthetic picture; opt-in only.

No production database, private images, automatic retry or fallback. This is
an observation of one model output, not a comprehensive OCR quality claim.
"""

import hashlib
import json
import os
from pathlib import Path

import pytest
from schulpilot import worker
from schulpilot.config import settings
from schulpilot.db import DB, Family, Job, Material, ProviderConfig, Usage, engine
from sqlalchemy import select
from test_material_auto_review import mode

pytestmark = pytest.mark.skipif(
    os.getenv('SCHOOLSCHLAU_UNLABELED_REAL_AI') != '1', reason='Explicit isolated real-provider opt-in required'
)

FIXTURE = Path(__file__).resolve().parents[2] / 'testdata/ocr_synthetic/05_unbeschriftetes_diagramm.png'
FIXTURE_SHA256 = '40ee7c4f2309ac706fc57bb9d4b2db9d89c1714b8ab84ede05c2cec637ef98e8'


def test_one_fixed_unlabeled_drawing_with_one_reserved_real_ocr(api, household, monkeypatch):
    from conftest import _EXPECTED_TEST_DATABASE_URL, require_test_database

    require_test_database(engine, settings, _EXPECTED_TEST_DATABASE_URL)
    assert settings.environment == 'test' and engine.dialect.name == 'sqlite'
    data = FIXTURE.read_bytes()
    assert hashlib.sha256(data).hexdigest() == FIXTURE_SHA256
    route = json.loads(Path(os.environ['SCHOOLSCHLAU_ISOLATED_ROUTE']).read_text())
    assert route['provider'] == 'openrouter' and route['privacy_approved']
    assert route['routing_policy']['enabled'] and not route['production_block_reason']
    key = Path(os.environ['SCHOOLSCHLAU_ISOLATED_KEY']).read_text().strip()
    assert key
    object.__setattr__(settings, 'openrouter_api_key', key)
    object.__setattr__(settings, 'real_data_approved', True)
    object.__setattr__(settings, 'privacy_evidence', 'Explicit single fixed artificial OCR test only')
    mode('manual')  # No implicit follow-up provider job.
    parent, child = household
    with DB.begin() as db:
        config = db.get(ProviderConfig, 1)
        for name, value in route.items():
            setattr(config, name, value)
        config.emergency_stop, config.encrypted_key = False, None
        family = db.get(Family, parent['families'][0]['id'])
        family.call_limit, family.budget_micros = 1, 2_000_000
    received = api.post(f"/api/children/{child['id']}/materials",
        files={'file': ('fixed-artificial-drawing.png', data, 'image/png')},
        headers={'Idempotency-Key': 'isolated-unlabeled-drawing-upload-v1'})
    assert received.status_code == 201, received.text
    mid = received.json()['id']
    queued = api.post(f'/api/materials/{mid}/extract',
                      headers={'Idempotency-Key': 'isolated-unlabeled-drawing-ocr-v1'})
    assert queued.status_code == 202, queued.text
    jid = queued.json()['id']
    calls = []
    actual_request = worker.request_provider

    def once(*args, **kwargs):
        assert not calls, 'A second real provider invocation is not authorized by this test'
        calls.append(True)
        return actual_request(*args, **kwargs)

    monkeypatch.setattr(worker, 'request_provider', once)
    with DB() as db:
        assert worker.claim(db) == jid
    worker.process(jid)
    with DB() as db:
        job, material = db.get(Job, jid), db.get(Material, mid)
        usage = db.scalar(select(Usage).where(Usage.job_id == jid))
        assert len(calls) == 1 and usage is not None
        print(json.dumps({'artificial_only': True, 'image_sha256': FIXTURE_SHA256,
            'job_status': job.status, 'error_code': job.error_code,
            'model': usage.model, 'usage_status': usage.status, 'cost_micros_usd': usage.cost_micros,
            'cost_source': usage.cost_source,
            'subject': material.subject, 'topic': material.topic, 'content': material.content,
            'legibility': material.legibility, 'uncertainties': material.uncertainties,
            'visual_observations': material.visual_observations}, ensure_ascii=False))
        assert job.status == 'completed', 'One OCR request failed; no retry was made'
