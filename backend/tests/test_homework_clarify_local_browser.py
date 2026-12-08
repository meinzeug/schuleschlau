"""Isolated UI-to-worker clarification with a synthetic confirmed source."""

import json
import os
import shutil
import socket
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path

import pytest
import uvicorn
from schulpilot import main
from schulpilot.config import settings
from schulpilot.db import DB, Attempt, Job, LearningUnit, Material, Usage
from sqlalchemy import func, select
from sqlalchemy.engine import make_url
from test_homework import TEXT, ask, detail, finish, output, prepare
from test_homework import book as book
from test_homework import transport as transport
from test_photo_local_browser import _browser_signal

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.skipif(os.getenv('NOTEBOOK_LOCAL_BROWSER') != '1', reason='Requires isolated browser opt-in')
def test_child_clarifies_homework_and_reopens_saved_task_in_mobile_browser(book, transport, monkeypatch, tmp_path):
    if os.getenv('TEST_DATABASE_URL') or settings.environment != 'test' or make_url(settings.database_url).get_backend_name() != 'sqlite':
        pytest.fail('An isolated SQLite database is required')
    if not settings.web_dir or not (Path(settings.web_dir) / 'main.dart.js').is_file():
        pytest.fail('A local Flutter web build is required')

    prepare(book)
    transport['output'] = output(analyze=True, phase='clarify', tasks=[],
                                 explanation='Welche Aufgabe meinst du?',
                                 understanding_question='Welche Zeile?')
    assert ask(book, 'analyze').status_code == 202
    finish()
    initial_data = detail(book)
    initial = initial_data['turns'][-1]
    revision = initial_data['material']['revision']
    assert initial['reply']['tasks'] == []
    assert len(transport['calls']) == 1
    transport['output'] = output(analyze=True)

    def totals():
        with DB() as db:
            return tuple(db.scalar(select(func.count()).select_from(model))
                         for model in (Job, Usage, LearningUnit, Attempt))

    before = totals()
    sock = socket.socket()
    sock.bind(('127.0.0.1', 0))
    sock.listen(128)
    port = sock.getsockname()[1]
    base = f'http://127.0.0.1:{port}'
    monkeypatch.setattr(main, 'settings', replace(settings, public_url=base))
    server = uvicorn.Server(uvicorn.Config(main.app, log_level='error', lifespan='off'))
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
        data = {'base': base, 'child': book['child']['id'], 'material': book['material_id'],
                'analysis': initial['id'], 'screens': str(tmp_path)}
        with ThreadPoolExecutor(max_workers=1) as pool:
            browser = pool.submit(
                subprocess.run, [node, 'qa/homework_clarify_local_browser.mjs'],
                cwd=ROOT, input=json.dumps(data), text=True, capture_output=True, timeout=220,
                env={'PATH': str(Path(node).parent) + ':/usr/bin:/bin', 'LANG': 'C.UTF-8',
                     'TMPDIR': os.environ.get('TMPDIR', '/tmp')},
            )
            if _browser_signal(tmp_path / 'answer-submitted', browser):
                assert len(transport['calls']) == 1
                assert totals() == (before[0]+1, before[1]+1, *before[2:])
                finish()
                (tmp_path / 'answer-ready').touch()
            result = browser.result()
        assert result.returncode == 0, result.stderr[-4000:]
        assert json.loads(result.stdout)['passed'] is True
        assert len(transport['calls']) == 2
        assert transport['calls'][-1]['sources'][0]['content'] == TEXT
        assert transport['calls'][-1]['homework']['previous_clarification']['next_question'] == 'Welche Zeile?'
        assert totals() == (before[0]+1, before[1]+1, *before[2:])
        turns = detail(book)['turns']
        assert len(turns) == 2
        assert turns[0]['id'] == initial['id'] and turns[0]['reply']['tasks'] == []
        assert turns[1]['status'] == 'ready' and turns[1]['reply']['tasks'][0]['source_quote'] == TEXT
        with DB() as db:
            source = db.get(Material, book['material_id'])
            assert source.revision == revision and source.content == TEXT
    finally:
        server.should_exit = True
        thread.join(timeout=15)
        sock.close()
        assert not thread.is_alive()
