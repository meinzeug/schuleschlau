import errno
import fcntl
import importlib.util
import os
import stat
import subprocess
import threading
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


stage = module('stage_release', ROOT / 'deploy/stage_release.py')
prune = module('prune_releases', ROOT / 'deploy/prune_releases.py')
RELEASE = '20261031T200000Z-abcdef0'
CURRENT = '20261030T200000Z-abcdef1'
PREVIOUS = '20261029T200000Z-abcdef2'


@pytest.fixture
def root(tmp_path):
    base = tmp_path / 'schulpilot'
    base.mkdir(mode=0o700)
    releases = base / 'releases'
    releases.mkdir(mode=0o755)
    for name in (CURRENT, PREVIOUS):
        (releases / name).mkdir()
    (base / 'current').symlink_to(releases / CURRENT)
    (base / 'previous').symlink_to(releases / PREVIOUS)
    return base


@pytest.mark.parametrize('replacement', ['guard', 'root'])
def test_waiting_lease_mutation_rejects_replaced_guard_or_root(root, tmp_path, monkeypatch, replacement):
    """A waiter must not mutate while another operation holds the new guard."""
    lease = stage.acquire_lock(root, 'deploy', RELEASE)
    guard = root / '.deploy.guard'
    old_fd = os.open(guard, os.O_RDWR | os.O_NOFOLLOW)
    real_flock = fcntl.flock
    real_flock(old_fd, fcntl.LOCK_EX)
    waiting = threading.Event()
    outcomes = []

    def observed_flock(fd, operation):
        if fd != old_fd and operation == fcntl.LOCK_EX:
            waiting.set()
        return real_flock(fd, operation)

    def mutate():
        try:
            stage.update_lock(root, lease['token'], stage='changed')
            outcomes.append('mutated')
        except Exception as exc:
            outcomes.append(exc)

    monkeypatch.setattr(stage.fcntl, 'flock', observed_flock)
    worker = threading.Thread(target=mutate)
    worker.start()
    new_fd = None
    try:
        assert waiting.wait(5)
        if replacement == 'guard':
            guard.rename(root / '.old-guard')
        else:
            old_root = tmp_path / 'old-root'
            root.rename(old_root)
            root.mkdir(mode=0o700)
            lock = root / '.deploy.lock'
            lock.write_bytes((old_root / '.deploy.lock').read_bytes())
            lock.chmod(0o600)
        guard.write_bytes(b'')
        guard.chmod(0o600)
        new_fd = os.open(guard, os.O_RDWR | os.O_NOFOLLOW)
        real_flock(new_fd, fcntl.LOCK_EX)
        real_flock(old_fd, fcntl.LOCK_UN)
        worker.join(5)
        assert not worker.is_alive()
        assert len(outcomes) == 1 and isinstance(outcomes[0], stage.ReleaseLockError)
        assert stage.check_lock(root)['stage'] == 'preparing'
    finally:
        real_flock(old_fd, fcntl.LOCK_UN)
        os.close(old_fd)
        if new_fd is not None:
            real_flock(new_fd, fcntl.LOCK_UN)
            os.close(new_fd)
        worker.join(5)


def test_unfinished_upload_is_invisible_to_old_prune_then_published_atomically(root):
    owner = os.geteuid()
    token = stage.prepare(root, RELEASE, owner)
    partial = root / 'staging' / RELEASE
    (partial / 'upload-in-progress').write_text('incomplete')
    (partial / 'upload-in-progress').chmod(0o644)
    assert stat.S_IMODE((root / 'staging').stat().st_mode) == 0o700
    assert prune.plan_prune(root / 'releases', root / 'current', root / 'previous') == []
    assert not (root / 'releases' / RELEASE).exists()
    (partial / 'upload-in-progress').write_text('verified')
    stage.publish(root, RELEASE, owner, token=token)
    assert not partial.exists()
    published = root / 'releases' / RELEASE
    assert (published / 'upload-in-progress').read_text() == 'verified'
    assert stat.S_IMODE(published.stat().st_mode) == 0o755
    # A published but not yet activated release is protected against premature pruning.
    assert prune.plan_prune(root / 'releases', root / 'current', root / 'previous') == []


def test_publish_requires_own_live_lease(root):
    token = stage.prepare(root, RELEASE, os.geteuid())
    staging = root / 'staging' / RELEASE
    for supplied in (None, '', 'wrong-token'):
        with pytest.raises(stage.ReleaseLockError):
            stage.publish(root, RELEASE, os.geteuid(), token=supplied)
        assert staging.is_dir()
        assert not (root / 'releases' / RELEASE).exists()
    with pytest.raises(stage.ReleaseLockError):
        stage.publish(root, '20261101T200000Z-abcdef3', os.geteuid(), token=token)
    stage.abort(root, RELEASE, os.geteuid(), token=token)
    with pytest.raises(stage.ReleaseLockError):
        stage.publish(root, RELEASE, os.geteuid(), token=token)
    assert staging.is_dir()


def test_publish_rejects_non_deployment_lease(root):
    token = stage.acquire_lock(root, 'rollback', RELEASE, stage='staging')['token']
    staging = root / 'staging' / RELEASE
    staging.mkdir(parents=True)
    with pytest.raises(stage.ReleaseLockError):
        stage.publish(root, RELEASE, os.geteuid(), token=token)
    assert staging.is_dir()
    assert not (root / 'releases' / RELEASE).exists()


@pytest.mark.parametrize('later_stage', ['activating', 'activated'])
def test_publish_rejects_lease_after_activation_started(root, later_stage):
    token = stage.prepare(root, RELEASE, os.geteuid())
    stage.update_lock(root, token, stage=later_stage)
    with pytest.raises(stage.ReleaseLockError):
        stage.publish(root, RELEASE, os.geteuid(), token=token)
    assert (root / 'staging' / RELEASE).is_dir()
    assert stage.check_lock(root)['stage'] == later_stage


def test_prune_during_paused_upload_cannot_delete_staging(root, monkeypatch):
    owner = os.geteuid()
    stage.prepare(root, RELEASE, owner)
    partial = root / 'staging' / RELEASE
    stale = root / 'releases' / '20261028T200000Z-abcdef3'
    stale.mkdir()
    started, proceed = threading.Event(), threading.Event()

    def upload():
        (partial / 'part').write_text('first')
        started.set()
        assert proceed.wait(5)
        (partial / 'part').write_text('complete')

    thread = threading.Thread(target=upload)
    thread.start()
    try:
        assert started.wait(5)
        monkeypatch.setattr(prune, 'BASE', root)
        monkeypatch.setattr(prune, 'RELEASES', root / 'releases')
        monkeypatch.setattr(prune, '_assert_services_use_kept_releases', lambda *_: None)
        monkeypatch.setattr(prune.sys, 'argv', ['prune', '--apply'])
        # Release coordination ensures prune skips mutating cleanup while upload is active
        assert prune.main() == 2
        assert stale.exists()
        assert (partial / 'part').read_text() == 'first'
    finally:
        proceed.set()
        thread.join(timeout=5)
    assert not thread.is_alive()
    assert (partial / 'part').read_text() == 'complete'


def test_collision_preserves_existing_release_and_staging(root):
    owner = os.geteuid()
    token = stage.prepare(root, RELEASE, owner)
    destination = root / 'releases' / RELEASE
    destination.mkdir()
    (destination / 'keep').write_text('original')
    with pytest.raises(FileExistsError):
        stage.publish(root, RELEASE, owner, token=token)
    assert (destination / 'keep').read_text() == 'original'
    assert stat.S_IMODE((root / 'staging' / RELEASE).stat().st_mode) == 0o700


def test_same_release_is_not_prepared_twice(root):
    stage.prepare(root, RELEASE, os.geteuid())
    with pytest.raises((FileExistsError, stage.ReleaseLockError)):
        stage.prepare(root, RELEASE, os.geteuid())


@pytest.mark.parametrize('invalid', ['../escape', 'a', '20261031T200000Z-ABCD123', '20261031T200000Z-abcdef0/other'])
def test_invalid_release_id_is_rejected(root, invalid):
    with pytest.raises(ValueError):
        stage.prepare(root, invalid, os.geteuid())


def test_refuses_symlink_or_public_staging(root, tmp_path):
    (root / 'staging').symlink_to(tmp_path, target_is_directory=True)
    with pytest.raises(OSError):
        stage.prepare(root, RELEASE, os.geteuid())
    (root / 'staging').unlink()
    (root / 'staging').mkdir(mode=0o755)
    (root / 'staging').chmod(0o755)  # Explicitly public, independent of the caller's umask.
    with pytest.raises(ValueError, match='permissions'):
        stage.prepare(root, RELEASE, os.geteuid())


def test_refuses_changed_staging_or_release_parent(root):
    owner = os.geteuid()
    token = stage.prepare(root, RELEASE, owner)
    (root / 'releases').chmod(0o777)
    with pytest.raises(ValueError, match='permissions'):
        stage.publish(root, RELEASE, owner, token=token)
    assert (root / 'staging' / RELEASE).is_dir()


def test_rename_failure_is_closed_and_leaves_private_stage(root, monkeypatch):
    owner = os.geteuid()
    token = stage.prepare(root, RELEASE, owner)
    def fail(*_args):
        raise OSError(errno.EXDEV, 'different devices')
    monkeypatch.setattr(stage, '_rename_noreplace', fail)
    with pytest.raises(OSError) as failure:
        stage.publish(root, RELEASE, owner, token=token)
    assert failure.value.errno == errno.EXDEV
    assert not (root / 'releases' / RELEASE).exists()
    assert stat.S_IMODE((root / 'staging' / RELEASE).stat().st_mode) == 0o700


@pytest.mark.parametrize('bad_mode', [0o664, 0o666, 0o600, 0o4644])
def test_publish_refuses_writable_private_or_special_public_files(root, bad_mode):
    owner = os.geteuid()
    token = stage.prepare(root, RELEASE, owner)
    web = root / 'staging' / RELEASE / 'web'
    web.mkdir(mode=0o755)
    web.chmod(0o755)
    content = web / 'index.html'
    content.write_text('public page')
    content.chmod(bad_mode)
    with pytest.raises(ValueError):
        stage.publish(root, RELEASE, owner, token=token)
    assert not (root / 'releases' / RELEASE).exists()


@pytest.mark.parametrize('bad_mode', [0o775, 0o750])
def test_publish_refuses_writable_or_untraversable_directories(root, bad_mode):
    owner = os.geteuid()
    token = stage.prepare(root, RELEASE, owner)
    web = root / 'staging' / RELEASE / 'web'
    web.mkdir()
    web.chmod(bad_mode)
    with pytest.raises(ValueError):
        stage.publish(root, RELEASE, owner, token=token)


@pytest.mark.parametrize('directory_link', [False, True])
def test_publish_refuses_symlinks_in_release(root, tmp_path, directory_link):
    owner = os.geteuid()
    token = stage.prepare(root, RELEASE, owner)
    (root / 'staging' / RELEASE / 'link').symlink_to(tmp_path, target_is_directory=directory_link)
    with pytest.raises(ValueError, match='Non-regular'):
        stage.publish(root, RELEASE, owner, token=token)


def test_publish_checks_ownership_and_repair_archive_group(root):
    owner = os.geteuid()
    token = stage.prepare(root, RELEASE, owner)
    partial = root / 'staging' / RELEASE
    archive = partial / 'repair-source.tar.gz'
    archive.write_text('private')
    archive.chmod(0o640)
    with pytest.raises(ValueError, match='archive permissions'):
        stage.publish(root, RELEASE, owner, token=token, repair_gid=os.getegid() + 1)
    with os.scandir(partial) as entries:
        assert next(entries).stat().st_uid == owner
    fd = os.open(partial, os.O_RDONLY | os.O_DIRECTORY)
    try:
        with pytest.raises(ValueError, match='owner'):
            stage._check_contents(fd, owner + 1, os.getegid(), os.getegid())
    finally:
        os.close(fd)
    stage.publish(root, RELEASE, owner, token=token, repair_gid=os.getegid())
    assert stat.S_IMODE((root / 'releases' / RELEASE / 'repair-source.tar.gz').stat().st_mode) == 0o640


def test_publish_refuses_hard_linked_release_files(root, tmp_path):
    owner = os.geteuid()
    token = stage.prepare(root, RELEASE, owner)
    outside = tmp_path / 'outside'
    outside.write_text('shared')
    outside.chmod(0o644)
    os.link(outside, root / 'staging' / RELEASE / 'linked')
    with pytest.raises(ValueError, match='Hard-linked'):
        stage.publish(root, RELEASE, owner, token=token)


def test_web_rsync_removes_group_write_without_breaking_readability(root, tmp_path):
    owner, group = os.geteuid(), os.getegid()
    token = stage.prepare(root, RELEASE, owner)
    source = tmp_path / 'web-source'
    source.mkdir(mode=0o775)
    source.chmod(0o775)
    page = source / 'index.html'
    page.write_text('web page')
    page.chmod(0o664)
    executable = source / 'executable'
    executable.write_text('executable bit retained for attestation')
    executable.chmod(0o754)
    dest = root / 'staging' / RELEASE / 'web'
    subprocess.run([
        'rsync', '-a', f'--chown={owner}:{group}', '--chmod=Dgo=rx,Fgo=rX',
        str(source) + '/', str(dest) + '/',
    ], check=True)
    assert stat.S_IMODE(dest.stat().st_mode) == 0o755
    assert stat.S_IMODE((dest / 'index.html').stat().st_mode) == 0o644
    assert stat.S_IMODE((dest / 'executable').stat().st_mode) & 0o111
    stage.publish(root, RELEASE, owner, token=token, public_gid=group)


def test_interrupted_activation_never_executes_a_later_pointer_write(root):
    token = stage.acquire_lock(root, 'deploy', RELEASE, stage='activating')['token']
    target = root / 'releases' / CURRENT
    current = root / 'current'
    old_inode = current.lstat().st_ino
    with pytest.raises(stage.ReleaseLockError, match='no longer permits'):
        stage.activation_checkpoint(root, 'another-token', RELEASE)
    stage.abort(root, RELEASE, token=token)
    with pytest.raises(stage.ReleaseLockError, match='no longer permits'):
        stage.activation_checkpoint(root, token, RELEASE, effect=lambda: current.unlink())
    assert current.resolve() == target and current.lstat().st_ino == old_inode
    assert stage.check_lock(root)['stage'] == 'interrupted'


def test_pointer_effect_and_abort_are_serialized(root):
    token = stage.acquire_lock(root, 'deploy', RELEASE, stage='activating')['token']
    entered = threading.Event()
    abort_called = threading.Event()
    abort_finished = threading.Event()
    resume = threading.Event()
    order = []

    def effect():
        entered.set()
        assert resume.wait(5)
        order.append('pointer')

    def abort():
        assert entered.wait(5)
        abort_called.set()
        stage.abort(root, RELEASE, token=token)
        abort_finished.set()
        order.append('abort')

    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(max_workers=2) as pool:
        pointer = pool.submit(stage.activation_checkpoint, root, token, RELEASE, effect=effect)
        aborter = pool.submit(abort)
        try:
            assert abort_called.wait(5)
            assert not abort_finished.wait(.1)
        finally:
            resume.set()
        pointer.result(timeout=5)
        aborter.result(timeout=5)
    assert order == ['pointer', 'abort']
    with pytest.raises(stage.ReleaseLockError, match='no longer permits'):
        stage.activation_checkpoint(root, token, RELEASE)


def test_current_rollback_holder_can_checkpoint(root):
    with stage.release_operation(root, 'rollback', PREVIOUS, stage='activating') as lease:
        replacement = root / 'current.pending'
        replacement.symlink_to(root / 'releases' / PREVIOUS)
        stage.activation_checkpoint(root, lease['token'], PREVIOUS, effect=lambda: replacement.replace(root / 'current'))
        assert (root / 'current').resolve() == root / 'releases' / PREVIOUS
        assert (root / 'releases/.deploy-in-progress').is_file()
    assert stage.check_lock(root) is None
