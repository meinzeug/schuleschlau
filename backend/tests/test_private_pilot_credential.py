"""Exercise only artificial records in a disposable credential directory."""
import os

import pytest
from schulpilot import private_pilot_credential as credential


@pytest.fixture
def folder(tmp_path, monkeypatch):
    folder = tmp_path / "service"
    folder.mkdir(mode=0o700)
    monkeypatch.setenv("CREDENTIALS_DIRECTORY", str(folder))
    return folder


def test_reads_exact_bytes_from_fixed_service_filename(folder):
    record = folder / credential._NAME
    record.write_bytes(b"synthetic record")
    record.chmod(0o400)
    assert credential.operator_record() == b"synthetic record"


@pytest.mark.parametrize("mode", [0o600, 0o440, 0o404, 0o477])
def test_writable_or_shared_record_is_refused(folder, mode):
    record = folder / credential._NAME
    record.write_bytes(b"synthetic record")
    record.chmod(mode)
    assert credential.operator_record() is None


def test_missing_or_untrusted_directory_is_refused(folder, monkeypatch):
    assert credential.operator_record() is None
    monkeypatch.delenv("CREDENTIALS_DIRECTORY")
    assert credential.operator_record() is None
    monkeypatch.setenv("CREDENTIALS_DIRECTORY", "relative")
    assert credential.operator_record() is None
    file = folder / credential._NAME
    file.write_bytes(b"synthetic record")
    file.chmod(0o400)
    folder.chmod(0o770)
    monkeypatch.setenv("CREDENTIALS_DIRECTORY", str(folder))
    assert credential.operator_record() is None


@pytest.mark.parametrize("size", [0, 1025])
def test_empty_or_oversized_record_is_refused(folder, size):
    record = folder / credential._NAME
    record.write_bytes(b"a" * size)
    record.chmod(0o400)
    assert credential.operator_record() is None


def test_no_fifos_or_symbolic_links(folder, monkeypatch):
    record = folder / credential._NAME
    os.mkfifo(record, mode=0o400)
    assert credential.operator_record() is None
    record.unlink()
    real = folder / "elsewhere"
    real.write_bytes(b"synthetic record")
    real.chmod(0o400)
    record.symlink_to(real)
    assert credential.operator_record() is None
    record.unlink()
    real.rename(record)
    alias = folder.parent / "link"
    alias.symlink_to(folder, target_is_directory=True)
    monkeypatch.setenv("CREDENTIALS_DIRECTORY", str(alias))
    assert credential.operator_record() is None
