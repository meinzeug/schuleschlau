import os
import stat
from datetime import timedelta

import pytest
from schulpilot.photo_tariff_publish import _install
from test_photo_tariff_binding import NOW
from test_photo_tariff_snapshot import snapshot


def test_tariff_atomic_update_and_reject_older_observation(tmp_path):
    now = NOW + timedelta(hours=1)
    target = tmp_path / 'photo-tariff.json'
    old = snapshot(t=NOW)
    fresh = snapshot(t=now)
    _install(tmp_path, old, owner=os.geteuid(), now=now)
    with target.open('rb') as original:
        _install(tmp_path, fresh, owner=os.geteuid(), now=now)
        assert original.read() == old
    assert target.read_bytes() == fresh
    assert stat.S_IMODE(target.stat().st_mode) == 0o644
    with pytest.raises(ValueError, match='newer tariff'):
        _install(tmp_path, old, owner=os.geteuid(), now=now)
    with pytest.raises(ValueError):
        _install(tmp_path, b'not-json', owner=os.geteuid(), now=now)
    assert list(tmp_path.iterdir()) == [target] and target.read_bytes() == fresh


def test_tariff_refuses_unsafe_directory_and_symlink(tmp_path):
    directory = tmp_path / 'tariffs'
    directory.mkdir(mode=0o770)
    directory.chmod(0o770)
    with pytest.raises(PermissionError):
        _install(directory, snapshot(), owner=os.geteuid(), now=NOW)
    directory.chmod(0o750)
    destination = tmp_path / 'unchanged'
    destination.write_text('leave me alone')
    (directory / 'photo-tariff.json').symlink_to(destination)
    with pytest.raises(OSError):
        _install(directory, snapshot(), owner=os.geteuid(), now=NOW)
    wrong_dir = tmp_path / 'redirect'
    wrong_dir.symlink_to(directory, target_is_directory=True)
    with pytest.raises(OSError):
        _install(wrong_dir, snapshot(), owner=os.geteuid(), now=NOW)
    assert destination.read_text() == 'leave me alone'
