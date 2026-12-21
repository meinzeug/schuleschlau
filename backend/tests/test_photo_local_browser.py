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
from datetime import date, timedelta
from pathlib import Path

import pytest
import uvicorn
from PIL import Image
from schulpilot import main
from schulpilot.competence_models import QuestionCompetence
from schulpilot.config import settings
from schulpilot.db import (
    DB,
    Attempt,
    Job,
    LearningMemory,
    LearningUnit,
    Material,
    MaterialUploadAlias,
    SchoolDay,
    UnitSource,
    Usage,
)
from schulpilot.main import app
from schulpilot.providers import request_provider as original_package_provider
from schulpilot.source_lineage_models import SourceImageReceipt, SourceRevision
from sqlalchemy import select
from sqlalchemy.engine import make_url

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.skipif(os.getenv('NOTEBOOK_LOCAL_BROWSER') != '1', reason='Requires isolated browser opt-in')
def test_photo_picker_and_crop_in_mobile_browser(household, monkeypatch, tmp_path):
    _exercise_browser_upload(household, monkeypatch, tmp_path, ['arbeitsblatt.jpg', 'arbeitsblatt.jpg'])


@pytest.mark.skipif(os.getenv('NOTEBOOK_LOCAL_BROWSER') != '1', reason='Requires isolated browser opt-in')
def test_distinct_drawn_notebook_pages_remain_distinct(household, monkeypatch, tmp_path):
    _exercise_browser_upload(household, monkeypatch, tmp_path, ['brueche-teile.jpg', 'brueche-gemischt.jpg'],
                             preview_draft_return=True)


@pytest.mark.skipif(os.getenv('NOTEBOOK_LOCAL_BROWSER') != '1', reason='Requires isolated browser opt-in')
def test_browser_photo_submission_queues_its_exact_school_day(household, monkeypatch, tmp_path):
    _exercise_browser_upload(household, monkeypatch, tmp_path, ['brueche-gemischt.jpg'], prepare=True)


@pytest.mark.skipif(os.getenv('PHOTO_BROWSER_MIXED_READY') != '1', reason='Requires isolated mixed-number opt-in')
def test_child_browser_double_reads_photo_and_reopens_mixed_answer_without_parent(household, monkeypatch, tmp_path):
    _exercise_browser_upload(household, monkeypatch, tmp_path, ['brueche-gemischt.jpg'],
                             prepare=True, process_photo=True, automatic_double=True, solve_mixed=True)


@pytest.mark.skipif(os.getenv('PHOTO_BROWSER_MIXED_READY') != '1', reason='Requires isolated mixed-number opt-in')
def test_double_checked_photo_practices_five_tasks_with_minimal_text_transport(household, monkeypatch, tmp_path):
    import httpx
    from schulpilot import providers
    from schulpilot.package_mixed_fraction_wire import schema
    from test_package_mixed_fraction_wire import INTRO

    calls = []
    real_client = httpx.Client

    def handle(request):
        assert request.url.scheme == "https"
        assert request.url.host == "openrouter.ai"
        assert request.url.path == "/api/v1/chat/completions"
        body = json.loads(request.content)
        assert not calls and body["max_tokens"] <= 1500
        assert body["response_format"]["json_schema"]["schema"] == schema()
        context = json.loads(body["messages"][1]["content"][0]["text"])
        assert context == {"thema": "Gemischte Zahlen", "stufe": "Grundlagen",
                           "methode": "Ganze bündeln und den Rest als Bruch schreiben"}
        assert "9/4" not in request.content.decode() and "7/4" not in request.content.decode()
        assert "image_url" not in request.content.decode()
        assert body["provider"]["allow_fallbacks"] is False
        assert body["provider"]["only"] == ["azure"]
        assert body["provider"]["data_collection"] == "deny" and body["provider"]["zdr"] is True
        assert request.headers.get("X-OpenRouter-Cache") == "false"
        calls.append(body["model"])
        return httpx.Response(200, json={
            "choices": [{"finish_reason": "stop", "message": {"content": json.dumps({"introduction": INTRO})}}],
            "usage": {"prompt_tokens": 112, "completion_tokens": 20, "cost": 0.000123},
        })

    monkeypatch.setattr(providers.httpx, "Client", lambda **kw: real_client(transport=httpx.MockTransport(handle)))
    _exercise_browser_upload(household, monkeypatch, tmp_path, ['brueche-gemischt.jpg'],
                             prepare=True, process_photo=True, automatic_double=True, mixed_five=True)
    assert len(calls) == 1


@pytest.mark.skipif(os.getenv('PHOTO_BROWSER_MIXED_READY') != '1', reason='Requires isolated mixed-number opt-in')
def test_child_browser_uses_bounded_photo_pair(household, monkeypatch, tmp_path):
    _exercise_browser_upload(household, monkeypatch, tmp_path, ['brueche-gemischt.jpg'],
                             prepare=True, process_photo=True, automatic_double=True, solve_mixed=True,
                             bounded_pair=True)


@pytest.mark.skipif(os.getenv('PHOTO_BROWSER_MIXED_READY') != '1', reason='Requires isolated mixed-number opt-in')
def test_child_browser_rejects_changed_bounded_reservation_after_second_read(household, monkeypatch, tmp_path):
    _exercise_browser_upload(household, monkeypatch, tmp_path, ['brueche-gemischt.jpg'],
                             prepare=True, process_photo=True, automatic_double=True, second_fails=True,
                             bounded_pair=True)


@pytest.mark.skipif(os.getenv('PHOTO_BROWSER_MIXED_READY') != '1', reason='Requires isolated mixed-number opt-in')
def test_child_returns_after_closing_browser_during_photo_preparation(household, monkeypatch, tmp_path):
    _exercise_browser_upload(household, monkeypatch, tmp_path, ['brueche-gemischt.jpg'],
                             prepare=True, process_photo=True, automatic_double=True,
                             pending_reopen=True, actual_worker_loop=True)


@pytest.mark.skipif(os.getenv('PHOTO_BROWSER_MIXED_READY') != '1', reason='Requires isolated photo-review opt-in')
def test_child_browser_keeps_failed_countercheck_safe_and_offers_new_photo(household, monkeypatch, tmp_path):
    _exercise_browser_upload(household, monkeypatch, tmp_path, ['brueche-gemischt.jpg'],
                             prepare=True, process_photo=True, automatic_double=True, second_fails=True,
                             pending_reopen=True, actual_worker_loop=True)


@pytest.mark.skipif(os.getenv('PHOTO_BROWSER_SIMULATED_REVIEW') != '1', reason='Requires isolated simulated review opt-in')
def test_browser_photo_retains_parent_review_after_simulated_extraction(household, monkeypatch, tmp_path):
    _exercise_browser_upload(household, monkeypatch, tmp_path, ['brueche-gemischt.jpg'], prepare=True, process_photo=True)


@pytest.mark.skipif(os.getenv('PHOTO_BROWSER_SIMULATED_REVIEW') != '1', reason='Requires isolated simulated review opt-in')
def test_child_notebook_add_photo_reaches_review_on_its_school_day(household, monkeypatch, tmp_path):
    from schulpilot.subject_registry import identity

    _exercise_browser_upload(household, monkeypatch, tmp_path, ['brueche-gemischt.jpg'],
                             prepare=True, process_photo=True, notebook_subject=identity('mathematik'))


@pytest.mark.skipif(os.getenv('PHOTO_BROWSER_MIXED_READY') != '1', reason='Requires isolated mixed-number opt-in')
def test_browser_confirmed_mixed_photo_becomes_ready_without_start(api, household, monkeypatch, tmp_path):
    _exercise_browser_upload(household, monkeypatch, tmp_path, ['brueche-gemischt.jpg'],
                             prepare=True, process_photo=True, parent_api=api)



@pytest.mark.skipif(os.getenv('PHOTO_BROWSER_MIXED_READY') != '1', reason='Requires isolated mixed-number opt-in')
def test_parent_browser_review_keeps_examples_out_of_homework(api, household, monkeypatch, tmp_path):
    from schulpilot.subject_registry import identity

    _exercise_browser_upload(household, monkeypatch, tmp_path, ['brueche-gemischt.jpg'],
                             prepare=True, process_photo=True, parent_api=api,
                             notebook_subject=identity('mathematik'), browser_parent=True)

@pytest.mark.skipif(os.getenv('PHOTO_BROWSER_STALE_SOURCE') != '1', reason='Requires isolated source-change opt-in')
def test_browser_stale_source_waits_for_explicit_retry(api, household, monkeypatch, tmp_path):
    _exercise_browser_upload(household, monkeypatch, tmp_path, ['brueche-gemischt.jpg'],
                             prepare=True, process_photo=True, parent_api=api, stale_source=True)


@pytest.mark.skipif(os.getenv('NOTEBOOK_LOCAL_BROWSER') != '1', reason='Requires isolated browser opt-in')
@pytest.mark.parametrize('existing_day', [True, False], ids=['existing-day', 'new-day'])
def test_child_notebook_transport_error_offers_photo_entry(household, monkeypatch, tmp_path, existing_day):
    from schulpilot.db import Child
    from schulpilot.school_day import local_day

    with DB.begin() as db:
        child = db.get(Child, household[1]['id'])
        if existing_day:
            db.add(SchoolDay(child_id=child.id, school_date=local_day(child).isoformat()))
            db.flush()
        original_days = list(db.scalars(select(SchoolDay.id)))
    _exercise_browser_upload(household, monkeypatch, tmp_path, [], recovery_existing_day=existing_day)
    with DB() as db:
        days = list(db.scalars(select(SchoolDay.id).where(SchoolDay.child_id == household[1]['id'])))
        assert len(days) == 1
        if existing_day:
            assert days == original_days
        for model in (Material, Job, Usage, LearningUnit, Attempt):
            assert db.scalar(select(model.id).limit(1)) is None


@pytest.mark.skipif(os.getenv('PHOTO_BROWSER_MIXED_READY') != '1', reason='Requires isolated mixed-number opt-in')
def test_notebook_browser_file_picker_uses_real_worker_loop(household, monkeypatch, tmp_path):
    from schulpilot.subject_registry import identity

    _exercise_browser_upload(household, monkeypatch, tmp_path, ['brueche-gemischt.jpg'],
                             prepare=True, process_photo=True, automatic_double=True,
                             notebook_subject=identity('mathematik'), actual_worker_loop=True, solve_mixed=True)


@pytest.mark.skipif(os.getenv('PHOTO_BROWSER_MIXED_READY') != '1', reason='Requires isolated mixed-number opt-in')
def test_private_photo_grant_opens_one_round_and_keeps_first_feedback(household, monkeypatch, tmp_path):
    _exercise_browser_upload(household, monkeypatch, tmp_path, ['brueche-gemischt.jpg'],
                             prepare=True, process_photo=True, automatic_double=True, private_pilot=True)


def _advance_after_upload(monkeypatch, upload):
    """Reopen the saved photo on the next local day, independent of runner time."""
    with DB() as db:
        day = db.get(SchoolDay, upload['day'])
        next_day = date.fromisoformat(day.school_date) + timedelta(days=1)
    monkeypatch.setattr('schulpilot.school_day.local_day', lambda _child: next_day)


def _exercise_browser_upload(household, monkeypatch, tmp_path, photos, *, prepare=False, process_photo=False,
                             parent_api=None, solve_mixed=False, notebook_subject=None, browser_parent=False,
                             stale_source=False, recovery_existing_day=None, preview_draft_return=False,
                             automatic_double=False, second_fails=False, pending_reopen=False, bounded_pair=False,
                             mixed_five=False, actual_worker_loop=False, private_pilot=False):

    if os.getenv('TEST_DATABASE_URL') or settings.environment != 'test' or make_url(settings.database_url).get_backend_name() != 'sqlite':
        pytest.fail('An isolated SQLite database is required')
    if not settings.web_dir or not (Path(settings.web_dir) / 'main.dart.js').is_file():
        pytest.fail('A local Flutter web build is required')
    previous_data_dir = settings.data_dir
    object.__setattr__(settings, 'data_dir', tmp_path / 'data')
    object.__setattr__(settings, 'real_data_approved', True)
    object.__setattr__(settings, 'privacy_evidence', 'Isolated synthetic browser photo fixture')
    child = household[1]
    if parent_api is not None or (automatic_double and not private_pilot):
        from schulpilot import worker
        monkeypatch.setattr(worker, 'settings', replace(settings, mixed_fraction_entry_enabled=True,
                                                         notebook_photo_pair_budget_enabled=bounded_pair))
    if private_pilot:
        import private_photo_browser_fixture as pilot

        pilot.configure(household)
    elif prepare:
        from test_school_day import allow_synthetic_test_transport

        allow_synthetic_test_transport()

    if automatic_double:
        from test_material_auto_review import mode

        mode()
    if bounded_pair:
        _configure_bounded_test_pair(monkeypatch, child['id'])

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

    # Keep pooled loopback connections alive across Flutter page transitions.
    # Requests still have the same deadlines and are not replayed.
    server = uvicorn.Server(uvicorn.Config(with_application_csp, log_level='error', access_log=False,
                                           lifespan='off', timeout_keep_alive=150))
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
                'prepare': prepare, 'processPhoto': process_photo, 'readyMixed': parent_api is not None,
                'solveMixed': solve_mixed, 'notebookSubject': notebook_subject, 'browserParent': browser_parent,
                'staleSource': stale_source, 'recoveryExistingDay': recovery_existing_day,
                'previewDraftReturn': preview_draft_return, 'automaticDouble': automatic_double,
                'secondFails': second_fails, 'pendingReopen': pending_reopen, 'privatePilot': private_pilot,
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
                    observed = json.loads(signal.read_text())
                    if private_pilot:
                        ready = pilot.process(household, observed, monkeypatch, original_package_provider)
                        (tmp_path / 'mixed-ready-id').write_text(ready)
                    elif automatic_double:
                        ready = _process_double_browser_photo(observed, child['id'], monkeypatch, unexpected_provider,
                                                              second_fails=second_fails, bounded_pair=bounded_pair,
                                                              mixed_five=mixed_five, actual_worker_loop=actual_worker_loop)
                        if second_fails:
                            assert ready is None
                            if bounded_pair:
                                _advance_after_upload(monkeypatch, observed['upload'])
                        else:
                            if solve_mixed:
                                _write_browser_questions(tmp_path, ready)
                            (tmp_path / 'mixed-ready-id').write_text(ready)
                    else:
                        _process_browser_photo(observed, child['id'], monkeypatch)
                    (tmp_path / 'photo-reviewed').touch()
                    if parent_api is not None:
                        review_seen = _browser_signal(tmp_path / 'review-seen', browser)
                        if review_seen:
                            if browser_parent:
                                _assert_browser_parent_review(parent_api, observed['upload'])
                                _advance_after_upload(monkeypatch, observed['upload'])
                            else:
                                _confirm_browser_photo(parent_api, observed['upload'])
                            (tmp_path / 'photo-confirmed').touch()
                            package = tmp_path / 'queued-mixed-package.json'
                            if _browser_signal(package, browser):
                                receipt = json.loads(package.read_text())
                                if stale_source:
                                    monkeypatch.setattr(worker, 'request_provider', unexpected_provider)
                                    original_usage = _reject_browser_stale_package(
                                        parent_api, receipt, observed['upload'])
                                    (tmp_path / 'mixed-stale-ready').touch()
                                    replacement = tmp_path / 'queued-mixed-retry.json'
                                    if _browser_signal(replacement, browser):
                                        retry = json.loads(replacement.read_text())
                                        assert retry['job'] != receipt['job']
                                        ready = _process_browser_mixed_package(retry, observed['upload'], corrected=True)
                                        _write_browser_questions(tmp_path, ready)
                                        (tmp_path / 'mixed-ready-id').write_text(ready)
                                else:
                                    ready = _process_browser_mixed_package(receipt, observed['upload'])
                                    if solve_mixed:
                                        _write_browser_questions(tmp_path, ready)
                                    (tmp_path / 'mixed-ready-id').write_text(ready)
                result = browser.result()
        else:
            result = run_browser()
        if result.returncode:
            # Playwright transport errors may include application request headers.
            stage = re.fullmatch(r'photo: [a-z0-9-]{1,60} at [0-9]{1,4}', result.stderr.strip())
            pytest.fail(stage[0] if stage else 'Photo browser or network guard failed', pytrace=False)
        evidence = json.loads(result.stdout)
        assert evidence['passed'] is True
        if private_pilot:
            pilot.verify(evidence, child['id'])
            return
        if automatic_double:
            [upload] = evidence['uploads']
            assert evidence['confirmRequests'] == 0
            assert evidence['startRequests'] == int(solve_mixed or (pending_reopen and not second_fails))
            assert evidence['submitRequests'] == 1
            assert evidence['resumedPending'] is pending_reopen
            with DB() as db:
                page = db.get(Material, upload['id'])
                assert page.child_id == child['id']
                if second_fails:
                    assert page.school_day_id == upload['day']
                    assert db.scalars(select(SchoolDay.id)).one() == upload['day']
                    assert not page.confirmed and page.confirmation_digest is None
                    assert page.status == 'review'
                    assert Counter((job.kind, job.status) for job in db.scalars(select(Job))) == {
                        ('extract', 'completed'): 1, ('extract', 'failed'): 1,
                    }
                    assert Counter(row.function for row in db.scalars(select(Usage))) == {'extract': 2}
                    if bounded_pair:
                        reserved = list(db.scalars(select(Usage).where(Usage.function == 'extract')))
                        assert {row.status for row in reserved} == {'completed', 'failed_billed'}
                        assert all(row.charged_eur_micros == 1050 for row in reserved)
                        assert all(row.settlement_version == 1 for row in reserved)
                    assert not list(db.scalars(select(LearningUnit)))
                    assert not list(db.scalars(select(Attempt)))
                    return
                assert page.revision == upload['revision'] + 1
                assert page.confirmed and page.confirmation_digest is None
                revisions = list(db.scalars(select(SourceRevision).where(
                    SourceRevision.material_id == page.id).order_by(SourceRevision.sequence)))
                assert [revision.cause for revision in revisions] == ['extraction', 'auto_check_reading', 'auto_check']
                assert revisions[-1].receipt['first_snapshot_id'] == revisions[0].id
                assert revisions[-1].receipt['second_snapshot_id'] == revisions[1].id
                jobs = list(db.scalars(select(Job)))
                usage = list(db.scalars(select(Usage)))
                expected = {'extract': 2, 'package': 1, **({'coach': 1} if solve_mixed else {})}
                assert Counter(job.kind for job in jobs) == expected
                assert {row.job_id for row in usage} == {job.id for job in jobs}
                if bounded_pair:
                    from schulpilot.notebook_photo_pair_reservation import TARIFF_PINS

                    pair = [row for row in usage if row.function == 'extract']
                    assert {row.route_snapshot['tier'] for row in pair} == {'luna', 'sol'}
                    assert pair[0].route_snapshot[TARIFF_PINS] == pair[1].route_snapshot[TARIFF_PINS]
                    assert 0 < sum(row.reserved_eur_micros for row in pair) < 520_000
                    assert all(row.charged_eur_micros == 1050 for row in pair)
                [local] = [row for row in usage if row.function == 'package']
                if mixed_five:
                    assert local.provider == 'openrouter' and local.cost_micros == 123
                else:
                    assert local.cost_source == 'local' and local.cost_micros == 0
                [unit] = list(db.scalars(select(LearningUnit).where(LearningUnit.school_day_id == page.school_day_id)))
                [source] = list(db.scalars(select(UnitSource).where(UnitSource.unit_id == unit.id)))
                assert (source.unit_id, source.material_id, source.revision) == (unit.id, page.id, page.revision)
                assert unit.id == evidence['readyUnit']
                if mixed_five:
                    assert len(unit.questions) == 5 and unit.provider == 'openrouter'
                    assert len(list(db.scalars(select(Attempt.id)))) == 6
                    assert [unit.questions[i]['answer'] for i in (2, 3)] == ['2 1/4', '1 3/4']
                if solve_mixed:
                    assert unit.status == 'completed'
                    attempts = list(db.scalars(select(Attempt).where(Attempt.unit_id == unit.id)))
                    assert len(attempts) == 3
                    answers = {attempt.answer: attempt for attempt in attempts}
                    assert answers['9/4'].evaluation['dimensions'] == {'content': 'correct', 'form': 'incorrect'}
                    assert answers['2 1/4'].outcome == 'correct' and answers['2 1/4'].assisted
                    [coach] = [row for row in jobs if row.kind == 'coach']
                    assert coach.status == 'queued' and coach.attempts == 0 and coach.payload['unit_id'] == unit.id
                elif pending_reopen:
                    assert unit.status == 'active'
                    assert not list(db.scalars(select(Attempt)))
                else:
                    assert unit.status == 'not_started' and unit.active_seconds == 0
                    assert not list(db.scalars(select(Attempt).where(Attempt.unit_id == unit.id)))
            return
        if recovery_existing_day is not None:
            assert evidence['abortedReads'] >= 1
            assert evidence['dayCreates'] == (0 if recovery_existing_day else 1)
            return
        if stale_source:
            [original, retry] = evidence['packages']
            [upload] = evidence['uploads']
            assert original['day'] == retry['day'] == upload['day'] and original['job'] != retry['job']
            assert evidence['startRequests'] == evidence['submitRequests'] == 1
            assert evidence['confirmRequests'] == 0
            with DB() as db:
                page = db.scalars(select(Material)).one()
                day = db.scalars(select(SchoolDay)).one()
                assert day.id == page.school_day_id == upload['day'] and day.preparation['status'] == 'ready'
                assert page.id == upload['id'] and page.revision == upload['revision'] + 2
                assert page.confirmed and page.topic.endswith('(korrigiert)')
                jobs = list(db.scalars(select(Job)))
                usage = list(db.scalars(select(Usage)))
                assert Counter((row.kind, row.status) for row in jobs) == {
                    ('extract', 'completed'): 1, ('package', 'failed'): 1, ('package', 'completed'): 1}
                assert Counter(row.id for row in jobs) == Counter(row.job_id for row in usage)
                old, fresh = (db.get(Job, item['job']) for item in (original, retry))
                assert old.status == 'failed' and fresh.status == 'completed'
                assert old.attempts == fresh.attempts == 1
                [failed] = [row for row in usage if row.job_id == old.id]
                assert _usage_receipt(failed) == original_usage
                assert old.payload['sources'] == [{'id': page.id, 'revision': page.revision - 1}]
                assert fresh.payload['sources'] == [{'id': page.id, 'revision': page.revision}]
                [local] = [row for row in usage if row.job_id == fresh.id]
                assert local.cost_source == 'local' and local.cost_micros == 0
                assert local.input_tokens == local.output_tokens == 0
                unit = db.scalars(select(LearningUnit)).one()
                assert (unit.id, unit.school_day_id, unit.child_id) == (evidence['readyUnit'], day.id, child['id'])
                assert unit.status == 'active'
                binding = db.scalars(select(UnitSource)).one()
                assert (binding.unit_id, binding.material_id, binding.revision) == (unit.id, page.id, page.revision)
                attempt = db.scalars(select(Attempt)).one()
                assert (attempt.id, attempt.unit_id, attempt.question_id) == (
                    evidence['reopenedAttempt'], unit.id, unit.questions[0]['id'])
                assert attempt.outcome == 'correct' and not attempt.assisted
            return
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
            expected_status = 'confirmed' if parent_api is not None else 'review' if process_photo else 'uploaded'
            assert all(page.status == expected_status and page.confirmed == (parent_api is not None) for page in pages)
            assert all(page.path and re.fullmatch(r'[0-9a-f]{64}', page.image_digest or '') for page in pages)
            assert len({page.image_digest for page in pages}) == len(pages)
            assert len({page.path for page in pages}) == len(pages)
            uploads = evidence['uploads']
            assert len(uploads) == len(photos)
            assert {receipt['id'] for receipt in uploads} == {page.id for page in pages}
            for receipt in uploads:
                page = db.get(Material, receipt['id'])
                assert (page.child_id, page.school_day_id, page.revision) == (
                    child['id'], receipt['day'], receipt['revision'] + int(parent_api is not None))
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
                assert day.preparation['status'] == ('ready' if parent_api is not None else
                                                      'needs_review' if process_photo else 'processing')
                expected_kinds = Counter({'extract': 1})
                if parent_api is not None:
                    expected_kinds['package'] = 1
                if solve_mixed:
                    expected_kinds['coach'] = 1
                assert Counter(row.kind for row in jobs) == expected_kinds
                assert Counter(row.function for row in usage) == expected_kinds
                assert Counter(row.id for row in jobs) == Counter(row.job_id for row in usage)
                job = next(row for row in jobs if row.kind == 'extract')
                assert (job.id, job.child_id, job.kind, job.status) == (
                    preparation['job'], child['id'], 'extract', 'completed' if process_photo else 'queued')
                extraction_usage = next(row for row in usage if row.job_id == job.id)
                assert extraction_usage.cost_micros == (0 if process_photo else None)
                if process_photo:
                    revision = db.get(SourceRevision, job.result['source_snapshot_id'])
                    assert (revision.material_id, revision.child_id, revision.revision) == (
                        pages[0].id, child['id'], pages[0].revision - int(parent_api is not None))
                    assert revision.cause == 'extraction'
                    assert revision.receipt['image_digest'] == pages[0].image_digest
                units = list(db.scalars(select(LearningUnit)))
                if parent_api is None:
                    assert not units
                else:
                    [unit] = units
                    assert (unit.id, unit.school_day_id, unit.child_id) == (evidence['readyUnit'], day.id, child['id'])
                    if solve_mixed:
                        assert unit.status == 'completed'
                        attempts = list(db.scalars(select(Attempt).where(Attempt.unit_id == unit.id)))
                        assert len(attempts) == 3
                        attempts_by_answer = {row.answer: row for row in attempts}
                        assert len(attempts_by_answer) == 3
                        wrong = attempts_by_answer['9/4']
                        assert wrong.outcome == 'incorrect'
                        assert wrong.evaluation['dimensions'] == {'content': 'correct', 'form': 'incorrect'}
                        retried = attempts_by_answer['2 1/4']
                        assert (retried.outcome, retried.assisted) == ('correct', True)
                        assert 'another_attempt' in retried.evaluation['support_reasons']
                        [prior_attempt] = [row for row in attempts if row.answer not in {'9/4', '2 1/4'}]
                        assert (prior_attempt.outcome, prior_attempt.assisted) == ('correct', False)
                        [coach] = [row for row in jobs if row.kind == 'coach']
                        [coach_usage] = [row for row in usage if row.job_id == coach.id]
                        assert coach.child_id == child['id'] and coach.payload['unit_id'] == unit.id
                        assert (coach.status, coach.attempts, coach.started, coach.result) == ('queued', 0, None, None)
                        assert (coach_usage.status, coach_usage.cost_micros, coach_usage.input_tokens,
                                coach_usage.output_tokens) == ('reserved', None, None, None)
                    else:
                        assert unit.status == 'not_started' and unit.active_seconds == 0
                    prior, practice = unit.questions
                    assert practice["prompt"] == "Schreibe 9/4 als gemischte Zahl."
                    assert practice["answer"] == "2 1/4"
                    entry = db.get(LearningMemory, unit.id).working["entry_plan"]
                    assert entry["entry_mode"] == "prerequisite_probe"
                    assert [(row["id"], row["role"]) for row in entry["questions"]] == [
                        (prior["id"], "prior_check"), (practice["id"], "practice")]
                    probe = db.get(QuestionCompetence, (unit.id, prior["id"]))
                    assert probe.competence_id == "math.fractions.meaning" and probe.role == "prior_check"
                    if solve_mixed:
                        applied = db.get(QuestionCompetence, (unit.id, practice["id"]))
                        assert applied.competence_id == "math.fractions.improper_to_mixed" and applied.role == "practice"
                    [binding] = list(db.scalars(select(UnitSource)))
                    assert (binding.unit_id, binding.material_id, binding.revision) == (
                        unit.id, pages[0].id, pages[0].revision)
                    [local] = [row for row in usage if row.function == 'package']
                    assert local.cost_source == 'local' and local.cost_micros == 0
                    assert local.input_tokens == local.output_tokens == 0
                if not solve_mixed:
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

def _write_browser_questions(tmp_path, identifier):
    with DB() as db:
        unit = db.get(LearningUnit, identifier)
        (tmp_path / 'mixed-test-tasks.json').write_text(json.dumps([
            {key: question[key] for key in ('id', 'prompt', 'answer')} for question in unit.questions
        ]))


def _configure_bounded_test_pair(monkeypatch, child_id):
    from datetime import datetime, timezone

    from schulpilot import photo_tariff_snapshot
    from schulpilot.db import Child, CreditPurchase, Family, ProviderConfig
    from schulpilot.notebook_photo_pair_ledger import metadata
    from test_notebook_photo_pair_quote import configuration
    from test_photo_tariff_snapshot import snapshot

    now = datetime.now(timezone.utc)
    bounded = configuration(1_500_000, 1_800_000)
    for route in bounded.routing_policy['routes'].values():
        route['max_output_tokens'] = 8000
        route['vision_budget'] = {'model': route['model'], 'upstreams': ['azure'],
                                  'basis': 'operator_estimate', 'max_side': 3200, 'max_pixels': 16_000_000,
                                  'image_tokens': 30_000, 'evidence': 'Artificial route profile',
                                  'approved_at': int(now.timestamp())}
    bounded.routing_policy['budget'].update(target_eur_micros=5_000_000, warning_eur_micros=6_000_000,
                                           hard_eur_micros=8_000_000)
    object.__setattr__(settings, 'notebook_photo_pair_budget_enabled', True)
    object.__setattr__(settings, 'notebook_photo_tariff_path', '/etc/schulpilot/photo-tariff.json')
    monkeypatch.setattr(photo_tariff_snapshot, 'read_snapshot', lambda _path: snapshot(t=now))
    with DB.begin() as db:
        metadata.create_all(db.connection())
        cfg = db.get(ProviderConfig, 1)
        cfg.provider, cfg.model, cfg.routing_policy = bounded.provider, bounded.model, bounded.routing_policy
        cfg.openrouter_free_only, cfg.max_output_tokens, cfg.global_limit_micros = False, 8000, 10_000_000
        cfg.openrouter_require_zdr = True
        cfg.reserve_micros = bounded.reserve_micros
        fam = db.get(Family, db.get(Child, child_id).family_id)
        fam.call_limit, fam.budget_micros = 10, 7_000_000
        db.add(CreditPurchase(id='browser-test-receipt', credits_micros=1_000_000, fee_micros=50_000))


def _process_double_browser_photo(evidence, child_id, monkeypatch, reject_generation, *, second_fails=False,
                                  bounded_pair=False, mixed_five=False, actual_worker_loop=False):
    from photo_browser_processing_fixture import MIXED_FRACTION_TEXT
    from schulpilot import material_review, worker
    from schulpilot.extraction import TranscriptionOutput
    from schulpilot.providers import ProviderError, Result
    from schulpilot.school_preparation import advance
    from test_extraction import transcription

    upload, preparation = evidence['upload'], evidence['preparation']
    assert upload['day'] == preparation['day']
    with DB() as db:
        page = db.get(Material, upload['id'])
        assert page.child_id == child_id and page.revision == upload['revision'] and not page.confirmed
        image_digest = page.image_digest
    calls = []

    def provider(config, function, payload, pixels=None, *, synthetic_fixture=False, _photo_tariff=None):
        assert function == 'extract' and not synthetic_fixture
        if bounded_pair:
            assert _photo_tariff is not None and _photo_tariff.second is bool(calls)
            assert config.model == ('openai/gpt-6.1-sol' if calls else 'openai/gpt-6-luna')
        else:
            assert _photo_tariff is None and config.model == 'synthetic-mock-model'
        assert pixels and hashlib.sha256(pixels).hexdigest() == image_digest
        calls.append(payload['task'])
        if second_fails and len(calls) == 2:
            if not bounded_pair:
                raise ProviderError('Artificial countercheck failure')
            with DB.begin() as db:
                usage = db.scalar(select(Usage).where(Usage.job_id == second_id))
                assert usage.status == 'reserved'
                usage.reserved_micros += 1
        output = TranscriptionOutput.model_validate(transcription(
            topic='Unechte Brüche als gemischte Zahlen',
            blocks=[dict(kind='paragraph', text=MIXED_FRACTION_TEXT)],
        )).as_material()
        return Result(output, 10, 20, 1000, cost_source="reported") if bounded_pair else Result(output, 10, 20, 0)

    monkeypatch.setattr(worker, 'request_provider', provider)
    monkeypatch.setattr(material_review, 'request_provider', provider)
    if actual_worker_loop:
        from types import SimpleNamespace

        assert not (bounded_pair or mixed_five)
        claim = worker.claim
        processed = []
        cycles = 0

        def observe_claim(db):
            nonlocal cycles
            cycles += 1
            job_id = claim(db)
            if job_id is not None:
                processed.append(job_id)
            if cycles == 1:
                # The service finishes its claimed job before leaving the loop.
                worker.stop()
            if cycles == 12:
                assert job_id is None
                worker.stop()
            return job_id

        def no_wait(seconds):
            assert seconds == 1, 'Worker must not enter its exception backoff'

        monkeypatch.setattr(worker, 'running', True)
        monkeypatch.setattr(worker, 'claim', observe_claim)
        monkeypatch.setattr(worker, 'time', SimpleNamespace(sleep=no_wait))
        monkeypatch.setattr(worker.signal, 'signal', lambda *_: None)
        monkeypatch.setattr('schulpilot.market_data.refresh_if_due', lambda: None)
        worker.main()
        assert cycles == 1 and processed == [preparation['job']]
        assert calls == ['transcribe_entire_image_verbatim']
        with DB() as db:
            assert db.get(Job, processed[0]).status == 'completed'
            assert not db.get(Material, upload['id']).confirmed
            assert db.scalar(select(LearningUnit.id)) is None

        # A fresh entry to the service must recover from the committed reading.
        monkeypatch.setattr(worker, 'running', True)
        worker.main()
        assert cycles == 12
        assert calls == ['transcribe_entire_image_verbatim', 'independent_image_transcription_and_literal_countercheck']
        assert len(processed) == len(set(processed)) == (2 if second_fails else 3)
        with DB() as db:
            page = db.get(Material, upload['id'])
            day = db.get(SchoolDay, upload['day'])
            second = db.get(Job, processed[1])
            assert second.payload[material_review.KEY]['first_job_id'] == processed[0]
            if second_fails:
                from schulpilot.source_lineage import learning_source

                assert second.status == 'failed' and day.preparation['status'] == 'saved'
                assert not page.confirmed and not learning_source(db, page)['content']
                assert db.scalar(select(Job.id).where(Job.kind == 'package')) is None
                return None
            assert second.status == 'completed'
            package = db.get(Job, processed[2])
            assert page.confirmed and page.revision == upload['revision'] + 1
            assert package.payload['sources'] == [{'id': page.id, 'revision': page.revision}]
            assert day.preparation['status'] == 'ready', day.preparation
            [unit] = list(db.scalars(select(LearningUnit).where(LearningUnit.school_day_id == day.id)))
            assert unit.status == 'not_started' and unit.active_seconds == 0
            return unit.id

    with DB() as db:
        assert worker.claim(db) == preparation['job']
    worker.process(preparation['job'])
    with DB() as db:
        assert not db.get(Material, upload['id']).confirmed
    advance(upload['day'])
    with DB() as db:
        second_id = worker.claim(db)
        assert second_id and second_id != preparation['job']
        job = db.get(Job, second_id)
        assert job.payload[material_review.KEY]['first_job_id'] == preparation['job']
    worker.process(second_id)
    if bounded_pair:
        worker.process(preparation['job'])
        worker.process(second_id)
    assert calls == ['transcribe_entire_image_verbatim', 'independent_image_transcription_and_literal_countercheck']
    if mixed_five:
        _seed_mixed_fraction_prior_recall(child_id)
        monkeypatch.setattr(worker, 'request_provider', original_package_provider)
    else:
        monkeypatch.setattr(worker, 'request_provider', reject_generation)
    advance(upload['day'])
    with DB() as db:
        day = db.get(SchoolDay, upload['day'])
        if second_fails:
            assert not db.get(Material, upload['id']).confirmed
            assert db.get(Job, second_id).status == 'failed'
            assert not list(db.scalars(select(Job).where(Job.kind == 'package')))
            return None
        assert day.preparation['phase'] == 'package', day.preparation
        identifier = day.preparation['job_id']
    return _process_browser_mixed_package({'day': upload['day'], 'job': identifier}, upload)



def _seed_mixed_fraction_prior_recall(child_id):
    """Create consistent, explicitly artificial spaced-review evidence."""
    from schulpilot import competences
    from schulpilot.db import Child, now
    from schulpilot.subject_registry import identity
    from test_model_routing import setup_policy

    with DB.begin() as db:
        child = db.get(Child, child_id)
        family_id = child.family_id
        child.preferences = {**child.preferences, 'subject_question_counts': {identity('mathematik'): 5}}
    setup_policy(family_id)
    stamp = int(now())
    with DB.begin() as db:
        prior = Material(child_id=child_id, subject='Mathematik', subject_id=identity('mathematik'),
            title='Künstliches älteres Heft', topic='Bruchgrundlagen',
            content='Ein Bruch bezeichnet einen Teil eines Ganzen. Zähler und Nenner bestimmen den Anteil.',
            confirmed=True, status='confirmed')
        db.add(prior)
        db.flush()
        for days, numerator, denominator in ((8, 2, 5), (4, 3, 7), (1, 4, 9)):
            for key, prompt, answer in (
                ('meaning', f'Welcher Bruch bezeichnet {numerator} von {denominator} gleichen Teilen?', f'{numerator}/{denominator}'),
                ('components', f'Wie heißt der Nenner von {numerator}/{denominator}?', str(denominator)),
            ):
                question={'id':'recall','type':'short','prompt':prompt,'answer':answer,
                    'options':[],'accepted':[],'hints':['Betrachte den Bruch.'],'explanation':prior.content}
                unit=LearningUnit(child_id=child_id, material_id=prior.id, subject='Mathematik',
                    topic=prior.topic, explanation=prior.content, questions=[question],
                    status='completed', round_kind='spaced_review', provider='synthetic-fixture',
                    created=stamp - days * 86400-60, completed=stamp - days * 86400+30)
                db.add(unit)
                db.flush()
                db.add(UnitSource(unit_id=unit.id, material_id=prior.id, revision=prior.revision))
                db.add(QuestionCompetence(unit_id=unit.id, question_id='recall', child_id=child_id,
                    competence_id='math.fractions.'+key, catalog_version=competences.VERSION, role='recall',
                    question_digest=competences.question_digest(question),
                    source_refs=[competences.source_ref(db, prior)], reference_ids=[]))
                db.add(Attempt(unit_id=unit.id, question_id='recall', answer=answer,
                    outcome='correct', assisted=False, created=stamp - days * 86400))
        db.flush()
        states={r['id']:r['confidence'] for r in competences.evidence(db, child_id)}
        assert all(states.get(k)=='repeated_recall' for k in ('math.fractions.meaning','math.fractions.components')), states


def _browser_signal(path, browser):
    for _ in range(600):
        if path.is_file():
            return True
        if browser.done():
            return False
        time.sleep(.1)
    return False


def _confirm_browser_photo(api, upload):
    state = api.get(f"/api/school-days/{upload['day']}")
    assert state.status_code == 200 and state.json()['preparation']['status'] == 'needs_review'
    [page] = state.json()['pages']
    assert (page['id'], page['revision']) == (upload['id'], upload['revision'])
    request = {key: page[key] for key in ('subject', 'topic', 'content', 'homework', 'revision')}
    saved = api.put(f"/api/materials/{page['id']}/confirm", json={**request, 'uncertainties_resolved': True})
    assert saved.status_code == 200 and saved.json()['revision'] == page['revision'] + 1



def _assert_browser_parent_review(api, upload):
    from schulpilot.db import Assignment

    material = api.get(f"/api/materials/{upload['id']}")
    assert material.status_code == 200
    saved = material.json()
    assert saved['confirmed'] and saved['revision'] == upload['revision'] + 1
    assert saved['homework'] == []
    with DB() as db:
        day = db.get(SchoolDay, upload['day'])
        assert db.scalar(select(Assignment.id).where(Assignment.child_id == day.child_id).limit(1)) is None

def _process_browser_mixed_package(receipt, upload, *, corrected=False):
    from schulpilot import worker
    from schulpilot.school_preparation import advance

    assert receipt['day'] == upload['day']
    answers = select(Attempt.__table__).order_by(Attempt.id)
    with DB() as db:
        page = db.get(Material, upload['id'])
        job = db.get(Job, receipt['job'])
        assert page.confirmed and page.revision == upload['revision'] + (2 if corrected else 1)
        assert (job.kind, job.status, job.payload['school_day_id'], job.payload['sources']) == (
            'package', 'queued', page.school_day_id, [{'id': page.id, 'revision': page.revision}])
        # The five-question case starts with six completed spaced reviews.
        assert job.attempts == 0
        assert db.scalar(select(LearningUnit.id).where(LearningUnit.school_day_id == upload['day'])) is None
        previous = set(db.scalars(select(LearningUnit.id)))
        saved = db.execute(answers).all()
        assert worker.claim(db) == job.id
    worker.process(receipt['job'])
    advance(upload['day'])
    with DB() as db:
        [unit] = list(db.scalars(select(LearningUnit).where(LearningUnit.school_day_id == upload['day'])))
        assert unit.status == 'not_started' and unit.active_seconds == 0
        assert set(db.scalars(select(LearningUnit.id))) == previous | {unit.id}
        assert db.execute(answers).all() == saved
        return unit.id


def _usage_receipt(row):
    return (row.id, row.status, row.reserved_micros, row.settlement_version, row.cost_micros,
            row.input_tokens, row.output_tokens)


def _reject_browser_stale_package(api, receipt, upload):
    from schulpilot import worker
    from schulpilot.school_preparation import advance

    assert receipt['day'] == upload['day']
    response = api.get(f"/api/materials/{upload['id']}")
    assert response.status_code == 200
    page = response.json()
    request = {key: page[key] for key in ('subject', 'topic', 'content', 'homework', 'revision')}
    # Edit the heading without modifying the solved examples or their block marks.
    request['topic'] += ' (korrigiert)'
    edited = api.put(f"/api/materials/{page['id']}/confirm", json={**request, 'uncertainties_resolved': True})
    assert edited.status_code == 200 and edited.json()['revision'] == page['revision'] + 1
    with DB() as db:
        assert worker.claim(db) == receipt['job']
    worker.process(receipt['job'])
    advance(upload['day'])
    status = api.get(f"/api/school-days/{upload['day']}")
    assert status.status_code == 200
    preparation = status.json()['preparation']
    assert preparation['status'] in ('failed', 'blocked') and preparation['sources_changed'] and preparation['can_retry'], preparation
    with DB() as db:
        assert db.scalar(select(LearningUnit.id)) is None
        [usage] = list(db.scalars(select(Usage).where(Usage.job_id == receipt['job'])))
        assert (usage.cost_micros or 0, usage.input_tokens or 0, usage.output_tokens or 0) == (0, 0, 0)
        return _usage_receipt(usage)
