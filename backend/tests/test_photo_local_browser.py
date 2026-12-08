"""Real browser file picker and crop, with synthetic photos and no provider."""
import hashlib
import json
import os
import re
import shutil
import socket
import subprocess
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path

import pytest
import uvicorn
from PIL import Image
from schulpilot import main
from schulpilot.config import settings
from schulpilot.db import DB, Attempt, Job, LearningUnit, Material, MaterialUploadAlias, SchoolDay, Usage
from schulpilot.main import app
from schulpilot.source_lineage_models import SourceImageReceipt, SourceRevision
from sqlalchemy import select
from sqlalchemy.engine import make_url

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.skipif(os.getenv('NOTEBOOK_LOCAL_BROWSER') != '1', reason='Requires isolated browser opt-in')
def test_photo_picker_and_crop_in_mobile_browser(household, monkeypatch, tmp_path):
    _exercise_browser_upload(household, monkeypatch, tmp_path, ['arbeitsblatt.jpg', 'arbeitsblatt.jpg'])


@pytest.mark.skipif(os.getenv('NOTEBOOK_LOCAL_BROWSER') != '1', reason='Requires isolated browser opt-in')
def test_distinct_drawn_notebook_pages_remain_distinct(household, monkeypatch, tmp_path):
    _exercise_browser_upload(household, monkeypatch, tmp_path, ['brueche-teile.jpg', 'brueche-gemischt.jpg'])


@pytest.mark.skipif(os.getenv('NOTEBOOK_LOCAL_BROWSER') != '1', reason='Requires isolated browser opt-in')
def test_browser_photo_submission_queues_its_exact_school_day(household, monkeypatch, tmp_path):
    _exercise_browser_upload(household, monkeypatch, tmp_path, ['brueche-gemischt.jpg'], prepare=True)


@pytest.mark.skipif(os.getenv('PHOTO_BROWSER_SIMULATED_REVIEW') != '1', reason='Requires isolated simulated review opt-in')
def test_browser_photo_retains_parent_review_after_simulated_extraction(household, monkeypatch, tmp_path):
    _exercise_browser_upload(household, monkeypatch, tmp_path, ['brueche-gemischt.jpg'], prepare=True, process_photo=True)


def _exercise_browser_upload(household, monkeypatch, tmp_path, photos, *, prepare=False, process_photo=False):

    if os.getenv('TEST_DATABASE_URL') or settings.environment != 'test' or make_url(settings.database_url).get_backend_name() != 'sqlite':
        pytest.fail('An isolated SQLite database is required')
    if not settings.web_dir or not (Path(settings.web_dir) / 'main.dart.js').is_file():
        pytest.fail('A local Flutter web build is required')
    previous_data_dir = settings.data_dir
    object.__setattr__(settings, 'data_dir', tmp_path / 'data')
    object.__setattr__(settings, 'real_data_approved', True)
    object.__setattr__(settings, 'privacy_evidence', 'Isolated synthetic browser photo fixture')
    child = household[1]
    if prepare:
        from test_school_day import allow_synthetic_test_transport

        allow_synthetic_test_transport()

    def unexpected_provider(*args, **kwargs):
        pytest.fail('A browser-only enqueue test must never process a provider job')

    monkeypatch.setattr('schulpilot.worker.request_provider', unexpected_provider)
    monkeypatch.setattr('schulpilot.providers.request_provider', unexpected_provider)
    sock = socket.socket()
    sock.bind(('127.0.0.1', 0))
    sock.listen(128)
    port = sock.getsockname()[1]
    monkeypatch.setattr(main, 'settings', replace(settings, public_url=f'http://127.0.0.1:{port}'))
    caddy = (ROOT / 'deploy/Caddyfile.schulpilot').read_text()
    match = re.search(r'^\s*header @application Content-Security-Policy "([^"\n]+)"', caddy, re.MULTILINE)
    assert match, 'The deployed application CSP must be present'
    policy = match.group(1).encode('ascii')

    async def with_application_csp(scope, receive, send):
        async def with_policy(message):
            if message['type'] == 'http.response.start':
                headers = [(key, value) for key, value in message['headers'] if key.lower() != b'content-security-policy']
                message['headers'] = [*headers, (b'content-security-policy', policy)]
            await send(message)
        await app(scope, receive, with_policy)

    server = uvicorn.Server(uvicorn.Config(with_application_csp, log_level='error', lifespan='off'))
    thread = threading.Thread(target=server.run, kwargs={'sockets': [sock]}, daemon=True)
    thread.start()
    try:
        for _ in range(100):
            if server.started:
                break
            time.sleep(.05)
        assert server.started
        node = shutil.which('node')
        assert node
        data = {'base': f'http://127.0.0.1:{port}', 'child': child['id'], 'screens': str(tmp_path),
                'prepare': prepare, 'processPhoto': process_photo,
                'photos': [str(ROOT / 'testdata/notebook_synthetic' / name) for name in photos]}
        def run_browser():
            return subprocess.run([node, 'qa/photo_local_browser.mjs'], input=json.dumps(data), text=True,
                capture_output=True, timeout=240, env={'PATH': str(Path(node).parent) + ':/usr/bin:/bin',
                    'LANG': 'C.UTF-8', 'TMPDIR': os.environ.get('TMPDIR', '/tmp')})

        if process_photo:
            with ThreadPoolExecutor(max_workers=1) as pool:
                browser = pool.submit(run_browser)
                signal = tmp_path / 'queued-photo.json'
                for _ in range(900):
                    if browser.done() or signal.is_file():
                        break
                    time.sleep(.1)
                if signal.is_file():
                    _process_browser_photo(json.loads(signal.read_text()), child['id'], monkeypatch)
                    (tmp_path / 'photo-reviewed').touch()
                result = browser.result()
        else:
            result = run_browser()
        assert result.returncode == 0, result.stderr[-4000:]
        evidence = json.loads(result.stdout)
        assert evidence['passed'] is True
        for width in ((390,) if prepare else (390, 1280)):
            box = evidence['buttonBoxes'][str(width)]
            bounds = (int(box['x']), int(box['y']), int(box['x'] + box['width']), int(box['y'] + box['height']))
            with Image.open(tmp_path / f'photo-cropped-{width}.png') as image:
                colors = Counter(image.convert('RGB').crop(bounds).get_flattened_data())
            background = colors.most_common(1)[0][0]
            # Use colors that are actually present in the rendered control.
            def luminance(color):
                values = [channel / 255 for channel in color]
                values = [value / 12.92 if value <= .04045 else ((value + .055) / 1.055) ** 2.4 for value in values]
                return .2126 * values[0] + .7152 * values[1] + .0722 * values[2]
            foreground = max((color for color, count in colors.items() if count >= 8), key=luminance)
            low, high = sorted((luminance(background), luminance(foreground)))
            assert (high + .05) / (low + .05) >= 4.5
        with DB() as db:
            pages = list(db.scalars(select(Material).where(Material.child_id == child['id'])))
            assert len(pages) == len(set(photos))
            expected_status = 'review' if process_photo else 'uploaded'
            assert all(page.status == expected_status and not page.confirmed for page in pages)
            assert all(page.path and re.fullmatch(r'[0-9a-f]{64}', page.image_digest or '') for page in pages)
            assert len({page.image_digest for page in pages}) == len(pages)
            assert len({page.path for page in pages}) == len(pages)
            uploads = evidence['uploads']
            assert len(uploads) == len(photos)
            assert {receipt['id'] for receipt in uploads} == {page.id for page in pages}
            for receipt in uploads:
                page = db.get(Material, receipt['id'])
                assert (page.child_id, page.school_day_id, page.revision) == (
                    child['id'], receipt['day'], receipt['revision'])
                stored = settings.data_dir / 'uploads' / page.path
                image_receipt = db.get(SourceImageReceipt, page.id)
                assert hashlib.sha256(stored.read_bytes()).hexdigest() == page.image_digest
                assert image_receipt.image_digest == page.image_digest
            aliases = list(db.scalars(select(MaterialUploadAlias).where(MaterialUploadAlias.child_id == child['id'])))
            if len(photos) == 2 and len(pages) == 1:
                assert len(aliases) == 1 and aliases[0].material_id == pages[0].id
            else:
                assert not aliases
            jobs = list(db.scalars(select(Job)))
            usage = list(db.scalars(select(Usage)))
            if prepare:
                preparation = evidence['preparation']
                day = db.get(SchoolDay, preparation['day'])
                assert day.id == pages[0].school_day_id and day.child_id == child['id']
                assert day.preparation['status'] == ('needs_review' if process_photo else 'processing')
                assert len(jobs) == len(usage) == 1
                job = jobs[0]
                assert (job.id, job.child_id, job.kind, job.status) == (
                    preparation['job'], child['id'], 'extract', 'completed' if process_photo else 'queued')
                assert usage[0].job_id == job.id
                assert usage[0].cost_micros == (0 if process_photo else None)
                if process_photo:
                    revision = db.get(SourceRevision, job.result['source_snapshot_id'])
                    assert (revision.material_id, revision.child_id, revision.revision) == (
                        pages[0].id, child['id'], pages[0].revision)
                    assert revision.cause == 'extraction'
                    assert revision.receipt['image_digest'] == pages[0].image_digest
                assert not list(db.scalars(select(LearningUnit)))
                assert not list(db.scalars(select(Attempt)))
            else:
                assert not jobs and not usage
    finally:
        server.should_exit = True
        thread.join(timeout=15)
        sock.close()
        object.__setattr__(settings, 'data_dir', previous_data_dir)
        assert not thread.is_alive()


def _process_browser_photo(evidence, child_id, monkeypatch):
    from photo_browser_processing_fixture import MixedFractionReading
    from schulpilot import worker
    from schulpilot.school_preparation import advance

    upload, preparation = evidence['upload'], evidence['preparation']
    assert upload['day'] == preparation['day']
    with DB() as db:
        material = db.get(Material, upload['id'])
        assert (material.child_id, material.school_day_id, material.revision, material.status) == (
            child_id, upload['day'], upload['revision'], 'uploaded')
        job = db.get(Job, preparation['job'])
        assert (job.child_id, job.kind, job.status, job.payload['material_id'], job.payload['material_revision']) == (
            child_id, 'extract', 'queued', material.id, material.revision)
        provider = MixedFractionReading(material.image_digest)
        monkeypatch.setattr(worker, 'request_provider', provider)
        assert worker.claim(db) == job.id
    worker.process(preparation['job'])
    assert provider.calls == 1
    advance(upload['day'])
