"""Actual worker call sites with artificial input and no network."""
from types import SimpleNamespace

import pytest
from schulpilot import material_review as review
from schulpilot import private_pilot_worker as boundary
from schulpilot import worker
from schulpilot.db import DB, Job, Material
from schulpilot.providers import ProviderError
from test_material_auto_review import check, first, pipeline, upload  # noqa: F401


@pytest.mark.parametrize("stage", ["first", "countercheck"])
@pytest.mark.parametrize("moment", ["before_send", "before_store", "allowed"])
def test_scoped_rejection_in_actual_photo_runner(pipeline, monkeypatch, stage, moment):  # noqa: F811
    original = worker.request_provider
    seen = []

    def prepare(_db, job_id, *, countercheck):
        if countercheck != (stage == "countercheck"):
            return None
        seen.append(("prepare", job_id))
        if moment == "before_send":
            raise ProviderError("Artificial denied worker scope")
        return SimpleNamespace(job_id=job_id)

    def fake_request(config, function, payload, data, *, synthetic_fixture, **optional):
        if "_private_photo" in optional:
            seen.append(("request", optional["_private_photo"].job_id))
        return original(config, function, payload, data, synthetic_fixture=synthetic_fixture)

    def lock(db, job_id, _config, transport, *, countercheck):
        assert (transport.job_id, countercheck) == (job_id, stage == "countercheck")
        seen.append(("store", job_id))
        if moment == "allowed":
            return db.get(Job, job_id)
        raise ProviderError("Artificial later operator stop")

    monkeypatch.setattr(boundary, "prepare_transport", prepare)
    monkeypatch.setattr(boundary, "publication_job", lock)
    monkeypatch.setattr(worker, "request_provider", fake_request)
    monkeypatch.setattr(review, "request_provider", fake_request)
    page = upload(pipeline)
    if stage == "first":
        response = pipeline["api"].post(f"/api/materials/{page['id']}/extract",
                                        headers={"Idempotency-Key": "synthetic-worker-wire"})
        assert response.status_code == 202, response.text
        job_id = response.json()["id"]
        with DB() as db:
            assert worker.claim(db) == job_id
        worker.process(job_id)
    else:
        initial = first(pipeline, page)
        job_id = check(pipeline)
        assert job_id != initial
    assert seen == [(name, job_id) for name in (
        ["prepare"] if moment == "before_send" else ["prepare", "request", "store"]
    )]
    with DB() as db:
        material = db.get(Material, page["id"])
        job = db.get(Job, job_id)
        assert job.status == ("completed" if moment == "allowed" else "failed")
        assert material.confirmed == (moment == "allowed" and stage == "countercheck")
        if moment == "allowed":
            assert job.result["source_snapshot_id"]
