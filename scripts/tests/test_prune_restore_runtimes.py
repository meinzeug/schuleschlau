import json
import os
import time
from contextlib import contextmanager

import pytest

from deploy import prune_restore_runtimes as retention
from deploy.prune_restore_runtimes import RetentionError, _reference_names, plan, process_references
from deploy.stage_release import acquire_lock, release_lock


def make(root, name, when):
    path = root / name
    path.mkdir(mode=0o700)
    os.utime(path, (when, when))
    return path


def test_keeps_current_previous_and_newest_and_only_removes_old_preparations(tmp_path):
    now = time.time() + 7200
    current, previous, newest, older = ('a' * 40, 'b' * 40, 'c' * 40, 'd' * 40)
    for i, name in enumerate((older, current, previous, newest), 1):
        make(tmp_path, name, i)
    stale = make(tmp_path, '.prepare-' + 'e' * 40, 1)
    fresh = make(tmp_path, '.prepare-' + 'f' * 40, now - 10)
    operator = tmp_path / 'operator-note'
    operator.write_text('kept')
    result = plan(tmp_path, {current, previous}, now=now)
    assert set(result) == {tmp_path / older, stale}
    assert fresh not in result and operator.exists()


def test_extra_slot_keeps_only_two_protected_versions(tmp_path):
    for i, name in enumerate(('a' * 40, 'b' * 40, 'c' * 40), 1):
        make(tmp_path, name, i)
    assert plan(tmp_path, {'a' * 40, 'b' * 40}, limit=2, now=time.time() + 7200) == [tmp_path / ('c' * 40)]


def test_never_deletes_a_runtime_in_use_even_when_over_limit(tmp_path):
    for name in ('a' * 40, 'b' * 40, 'c' * 40, 'd' * 40):
        make(tmp_path, name, 1)
    with pytest.raises(RetentionError, match='in use'):
        plan(tmp_path, {'a' * 40, 'b' * 40, 'c' * 40, 'd' * 40}, now=time.time() + 7200)


def test_never_removes_newly_prepared_runtime(tmp_path):
    for name in ('a' * 40, 'b' * 40, 'c' * 40, 'd' * 40):
        make(tmp_path, name, 1)
    with pytest.raises(RetentionError, match='in use'):
        plan(tmp_path, {'a' * 40, 'b' * 40})


def test_rejects_symlink_or_untrusted_directory(tmp_path):
    target = tmp_path / 'other'
    target.mkdir()
    (tmp_path / ('a' * 40)).symlink_to(target)
    with pytest.raises(RetentionError, match='Untrusted'):
        plan(tmp_path, set())
    assert target.is_dir()


def test_process_and_service_path_extraction_does_not_log_contents():
    commit = 'a' * 40
    assert _reference_names(f'path=/opt/schulpilot/restore-runtimes/{commit}/venv/bin/python ;') == {commit}
    assert _reference_names(f'/opt/schulpilot/restore-runtimes/{commit}\x00other') == {commit}


def test_process_scan_protects_command_mappings_and_file_descriptors(tmp_path):
    process = tmp_path / '123'
    process.mkdir()
    (process / 'fd').mkdir()
    (process / 'cmdline').write_bytes(b'python\x00/opt/schulpilot/restore-runtimes/' + b'a' * 40 + b'/run.py\x00')
    (process / 'maps').write_text('0-1 r-xp 0 0 0 /opt/schulpilot/restore-runtimes/' + 'b' * 40 + '/lib.so\n')
    (process / 'fd' / '4').symlink_to('/opt/schulpilot/restore-runtimes/' + 'c' * 40 + '/file')
    assert process_references(tmp_path) == {'a' * 40, 'b' * 40, 'c' * 40}


def fake_installation(tmp_path, monkeypatch):
    base = tmp_path / 'app'
    base.mkdir(mode=0o700)
    releases = base / 'releases'
    releases.mkdir()
    for name, commit in (('20261123T000001Z-aaaaaaa', 'a' * 40), ('20261123T000000Z-bbbbbbb', 'b' * 40)):
        path = releases / name
        path.mkdir()
        (path / 'release.json').write_text(json.dumps({'source_commit': commit}))
    (base / 'current').symlink_to(releases / '20261123T000001Z-aaaaaaa')
    (base / 'previous').symlink_to(releases / '20261123T000000Z-bbbbbbb')
    root = base / 'restore-runtimes'
    root.mkdir(mode=0o700)
    make(root, 'a' * 40, 1)
    make(root, 'b' * 40, 1)
    monkeypatch.setattr(retention, 'BASE', base)
    monkeypatch.setattr(retention, 'RUNTIMES', root)
    monkeypatch.setattr(retention, 'verify_restore', lambda _: None)
    monkeypatch.setattr(retention, 'systemd_references', lambda: set())
    monkeypatch.setattr(retention, 'process_references', lambda: set())
    monkeypatch.setattr(retention, 'require_root', lambda: None)
    return base


def test_unavailable_backup_volume_does_not_leave_a_maintenance_lease(tmp_path, monkeypatch):
    base = fake_installation(tmp_path, monkeypatch)
    @contextmanager
    def unavailable(**kwargs):
        raise RuntimeError('volume unavailable')
        yield
    monkeypatch.setattr(retention, 'guarded_operation', unavailable)
    monkeypatch.setattr('sys.argv', ['prune', '--apply'])
    assert retention.main() == 2
    assert not (base / '.deploy.lock').exists()


def test_running_deployment_blocks_runtime_cleanup(tmp_path, monkeypatch):
    base = fake_installation(tmp_path, monkeypatch)
    lock = acquire_lock(base, 'deploy', '20261123T000002Z-ccccccc')
    try:
        monkeypatch.setattr('sys.argv', ['prune', '--apply'])
        assert retention.main() == 2
        assert len(list((base / 'restore-runtimes').iterdir())) == 2
    finally:
        release_lock(base, lock['token'])


@pytest.fixture
def isolated_retention(tmp_path, monkeypatch):
    from deploy import backup_storage

    base = fake_installation(tmp_path, monkeypatch)
    root = base / 'restore-runtimes'
    # Model mature directories without changing the operating-system clock.
    now = time.time() + 7200
    monkeypatch.setattr(retention, 'plan', lambda *args, **kwargs: plan(*args, now=now, **kwargs))
    monkeypatch.setattr(backup_storage, 'OPERATION_LOCK', tmp_path / 'backup-operation.lock')
    monkeypatch.setattr(backup_storage, 'VOLUME_CONFIG', tmp_path / 'absent-volume-config')
    monkeypatch.setattr('sys.argv', ['prune', '--apply'])
    return base, root


def test_new_reference_between_initial_and_locked_scan_is_retained(isolated_retention, monkeypatch):
    base, root = isolated_retention
    oldest = make(root, 'c' * 40, 100)
    newer = make(root, 'd' * 40, 200)
    scans = []

    def references():
        scans.append((base / '.deploy.lock').is_file())
        return {oldest.name} if len(scans) == 2 else set()

    monkeypatch.setattr(retention, 'process_references', references)
    assert retention.main() == 0
    assert scans == [False, True]
    assert set(root.iterdir()) == {root / ('a' * 40), root / ('b' * 40), oldest}
    assert not newer.exists()
    assert not (base / '.deploy.lock').exists()


def test_restore_proof_lost_during_locked_scan_preserves_every_runtime(isolated_retention, monkeypatch):
    base, root = isolated_retention
    candidate = make(root, 'c' * 40, 100)
    make(root, 'd' * 40, 200)
    marker = candidate / 'synthetic-proof'
    marker.write_bytes(b'preserve this runtime')
    original = {p.name: p.stat().st_ino for p in root.iterdir()}
    checks = []

    def verify(_current):
        checks.append((base / '.deploy.lock').is_file())
        if len(checks) == 2:
            raise RetentionError('synthetic restore check no longer valid')

    monkeypatch.setattr(retention, 'verify_restore', verify)
    assert retention.main() == 2
    assert checks == [False, True]
    assert {p.name: p.stat().st_ino for p in root.iterdir()} == original
    assert marker.read_bytes() == b'preserve this runtime'
    assert not (base / '.deploy.lock').exists()


def test_interrupted_runtime_cleanup_preserves_lease_and_protected_versions(isolated_retention, monkeypatch):
    base, root = isolated_retention
    oldest = make(root, 'c' * 40, 100)
    blocked = make(root, 'd' * 40, 200)
    newest = make(root, 'e' * 40, 300)
    removals, real_remove = [], retention.shutil.rmtree

    def stop_after_first(path):
        removals.append(path)
        if path == blocked:
            raise OSError('synthetic filesystem interruption')
        real_remove(path)

    monkeypatch.setattr(retention.shutil, 'rmtree', stop_after_first)
    assert retention.main() == 2
    assert removals == [oldest, blocked]
    assert set(root.iterdir()) == {root / ('a' * 40), root / ('b' * 40), blocked, newest}
    assert (base / '.deploy.lock').is_file()
    assert retention.main() == 2
    assert removals == [oldest, blocked]


def test_reserve_slot_reports_systemd_only_blocker_without_mutation(isolated_retention, monkeypatch, capsys):
    base, root = isolated_retention
    stale = make(root, 'c' * 40, 100)
    absent = 'd' * 40
    original = {p.name: p.stat().st_ino for p in root.iterdir()}
    monkeypatch.setattr(retention, 'systemd_references', lambda: {stale.name, absent})
    monkeypatch.setattr(retention, 'process_references', lambda: {'a' * 40})
    for extra in ([], ['--apply']):
        monkeypatch.setattr('sys.argv', ['prune', '--reserve-slot', *extra])
        assert retention.main() == 2
        message = capsys.readouterr().err
        assert '(3 > 2)' in message
        assert 'a' * 40 + ': current release, running process' in message
        assert 'b' * 40 + ': previous release' in message
        assert stale.name + ': systemd reference' in message
        assert absent not in message
        assert {p.name: p.stat().st_ino for p in root.iterdir()} == original
        assert not (base / '.deploy.lock').exists()


def test_reserve_slot_distinguishes_explicit_keep_and_recent_preparation(tmp_path, monkeypatch, capsys):
    base = fake_installation(tmp_path, monkeypatch)
    root = base / 'restore-runtimes'
    candidate = make(root, 'c' * 40, 1)
    monkeypatch.setattr('sys.argv', ['prune', '--reserve-slot', '--keep-commit', candidate.name])
    assert retention.main() == 2
    assert candidate.name + ': explicit keep, recent preparation' in capsys.readouterr().err
    assert candidate.is_dir()
