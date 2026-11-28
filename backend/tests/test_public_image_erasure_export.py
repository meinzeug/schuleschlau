"""Synthetic billing corruption: household exports and child erasure stay scoped."""
import io
import json
import zipfile
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest
from conftest import HEADERS, register
from fastapi.testclient import TestClient
from schulpilot import public_image_jobs, public_image_review
from schulpilot.db import DB, Child, Family, Job, Usage, UsageBucket, engine
from schulpilot.main import app
from schulpilot.public_image_models import PublicImage, PublicImageBuild, PublicImageReview
from sqlalchemy import select
from test_public_image_operator_commit_race import image_case as image_case
from test_public_image_operator_commit_race import queued
from test_public_image_review import case as case
from test_public_image_review import prepared as prepared

pytestmark = pytest.mark.skipif(engine.dialect.name != 'postgresql', reason='PostgreSQL cascade and locking')


def exported(client, path, filename):
    response = client.get(path)
    assert response.status_code == 200, response.text
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        return json.loads(archive.read(filename))


@pytest.mark.parametrize('kind', ['image', 'review'])
def test_quarantined_foreign_family_cannot_read_receipt_and_child_erasure_is_scoped(
        api, household, image_case, mailbox, monkeypatch, kind):
    parent, child = household
    own_family = parent['families'][0]['id']
    with TestClient(app, headers=HEADERS) as foreign:
        other = register(foreign, mailbox, email='other-artificial-family@example.org')
        other_family = other['families'][0]['id']
        job_id, run = queued(api, image_case, monkeypatch, kind)
        module = public_image_jobs if kind == 'image' else public_image_review
        name = 'request_resolved_image' if kind == 'image' else 'request_review'
        original = getattr(module, name)

        def corrupt(*args, **kwargs):
            result = original(*args, **kwargs)
            with DB.begin() as db:
                db.scalar(select(Usage).where(Usage.job_id == job_id)).family_id = other_family
            return result

        monkeypatch.setattr(module, name, corrupt)
        run(job_id)
        with DB() as db:
            usage = db.scalar(select(Usage).where(Usage.job_id == job_id))
            assert usage.telemetry['billing_integrity']['reason'] == 'family'
            usage_id = usage.id
        own = exported(api, f'/api/families/{own_family}/export', 'family.json')
        mine = next(row for row in own['usage'] if row['id'] == usage_id)
        assert mine['child_id'] == child['id'] and mine['family_id'] is None
        assert mine['family_binding_mismatch'] is True
        assert mine['telemetry']['billing_integrity']['state'] == 'quarantined'
        child_export = exported(api, f'/api/children/{child["id"]}/export?include_photos=false', 'child.json')
        assert any(row['id'] == usage_id for row in child_export['ai_cost_receipts'])
        foreign_export = exported(foreign, f'/api/families/{other_family}/export', 'family.json')
        assert all(row['id'] != usage_id for row in foreign_export['usage'])
        assert child['id'] not in json.dumps(foreign_export)
        assert foreign.get(f'/api/children/{child["id"]}/export').status_code == 404

        response = api.request('DELETE', f'/api/children/{child["id"]}',
                               json={'password': 'secure-parent-pass-123'})
        assert response.status_code == 200, response.text
        with DB() as db:
            assert db.get(Child, child['id']) is None
            assert db.get(Job, job_id) is None and db.get(Usage, usage_id) is None
            assert db.get(Family, other_family) is not None
            if kind == 'image':
                assert db.scalar(select(PublicImageBuild)).job_id is None
            else:
                assert db.scalar(select(PublicImage)) is not None
                assert db.scalar(select(PublicImageReview)).job_id is None


@pytest.mark.parametrize('kind', ['image', 'review'])
def test_child_erasure_while_provider_inflight_prevents_late_publication(
        api, household, image_case, monkeypatch, kind):
    """The late price has no remaining personal receipt; this is not a billing fix."""
    _, child = household
    job_id, run = queued(api, image_case, monkeypatch, kind)
    module = public_image_jobs if kind == 'image' else public_image_review
    name = 'request_resolved_image' if kind == 'image' else 'request_review'
    original = getattr(module, name)
    entered, release = Event(), Event()
    with DB() as db:
        usage = db.scalar(select(Usage).where(Usage.job_id == job_id))
        buckets = {row.id: (row.encumbered_micros, row.known_cost_micros, row.unknown_calls)
                   for row in db.scalars(select(UsageBucket).where(UsageBucket.id.in_(usage.bucket_ids)))}

    def pause(*args, **kwargs):
        result = original(*args, **kwargs)
        entered.set()
        assert release.wait(15)
        return result

    monkeypatch.setattr(module, name, pause)
    with ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(run, job_id)
        try:
            assert entered.wait(15)
            response = api.request('DELETE', f'/api/children/{child["id"]}',
                                   json={'password': 'secure-parent-pass-123'})
            assert response.status_code == 200, response.text
        finally:
            release.set()
        future.result(timeout=20)
    with DB() as db:
        assert db.get(Child, child['id']) is None and db.get(Job, job_id) is None
        assert db.scalar(select(Usage).where(Usage.job_id == job_id)) is None
        assert {row.id: (row.encumbered_micros, row.known_cost_micros, row.unknown_calls)
                for row in db.scalars(select(UsageBucket).where(UsageBucket.id.in_(buckets)))} == buckets
        if kind == 'image':
            assert db.scalar(select(PublicImage)) is None
        else:
            review = db.scalar(select(PublicImageReview))
            assert review.assessment is None and review.job_id is None
