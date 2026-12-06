"""Artificial authenticated archives only; no backup paths, keys or databases."""

import hashlib
import importlib
import io
import os
import tarfile
from pathlib import Path

import pytest
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

KEY = bytes(range(32))
PLAINTEXT = b"fake restore exercise contents" * 10
NONCE = b"fake-iv-0001"


@pytest.fixture
def restore(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "deploy"))
    return importlib.import_module("restore_check")


def archive(path, *, ciphertext=None):
    if ciphertext is None:
        ciphertext = b"SPB1" + NONCE + AESGCM(KEY).encrypt(NONCE, PLAINTEXT, b"SPB1")
    path.write_bytes(ciphertext)
    path.chmod(0o600)
    return path


def test_private_regular_ciphertext_can_be_authenticated(restore, tmp_path):
    source = archive(tmp_path / "fixture.enc")
    output = tmp_path / "isolated.tar"
    restore._decrypt_archive(source, output, KEY)
    assert output.read_bytes() == PLAINTEXT


@pytest.mark.parametrize("kind", ["short", "bad_tag", "existing_destination"])
def test_failed_authentication_never_leaves_a_partial_or_overwrites_existing(restore, tmp_path, kind):
    source = archive(tmp_path / "fixture.enc")
    output = tmp_path / "isolated.tar"
    if kind == "short":
        archive(source, ciphertext=source.read_bytes()[:20])
    elif kind == "bad_tag":
        damaged = bytearray(source.read_bytes())
        damaged[-1] ^= 1
        archive(source, ciphertext=damaged)
    else:
        output.write_bytes(b"existing private bytes")
    with pytest.raises((ValueError, InvalidTag, FileExistsError)):
        restore._decrypt_archive(source, output, KEY)
    if kind == "existing_destination":
        assert output.read_bytes() == b"existing private bytes"
    else:
        assert not output.exists()


@pytest.mark.parametrize("kind", ["symlink", "hardlink", "fifo", "mode"])
def test_aliased_or_nonprivate_ciphertext_is_refused_without_output(restore, tmp_path, kind):
    source = archive(tmp_path / "fixture.enc")
    choice = tmp_path / "chosen.enc"
    if kind == "symlink":
        choice.symlink_to(source)
    elif kind == "hardlink":
        os.link(source, choice)
    elif kind == "fifo":
        os.mkfifo(choice, 0o600)
    else:
        choice = source
        choice.chmod(0o644)
    output = tmp_path / "isolated.tar"
    with pytest.raises((ValueError, OSError)):
        restore._decrypt_archive(choice, output, KEY)
    assert not output.exists()


def test_unexpected_end_after_size_check_aborts_instead_of_waiting_for_more(restore, tmp_path):
    class InterruptedRead(io.BytesIO):
        def read(self, size=-1):
            if self.tell() == 16 and size > 16:
                return b""
            return super().read(size)

    path = archive(tmp_path / "fixture.enc")
    with pytest.raises(ValueError, match="ended before"):
        restore._decrypt_stream(InterruptedRead(path.read_bytes()), io.BytesIO(), KEY)


def test_authenticated_open_file_replaced_by_another_path_is_not_accepted(restore, tmp_path, monkeypatch):
    source = archive(tmp_path / "fixture.enc")
    replacement = archive(tmp_path / "replacement.enc")
    output = tmp_path / "isolated.tar"
    prior = restore._decrypt_stream

    def replace_before_publication(stream, destination, key):
        prior(stream, destination, key)
        replacement.replace(source)

    monkeypatch.setattr(restore, "_decrypt_stream", replace_before_publication)
    with pytest.raises(ValueError, match="changed during"):
        restore._decrypt_archive(source, output, KEY)
    assert not output.exists()


@pytest.mark.parametrize("with_upload", [False, True])
def test_current_backup_writer_supplies_both_rehearsal_inputs(restore, tmp_path, monkeypatch, with_upload):
    backup = importlib.import_module("backup")
    data_dir = tmp_path / "synthetic-store"
    uploads = data_dir / "uploads"
    uploads.mkdir(parents=True)
    (data_dir / "erasure-ledger.jsonl").touch(mode=0o600)
    key = tmp_path / "synthetic-key"
    key.write_bytes(KEY)
    if with_upload:
        (uploads / "fixture.jpg").write_bytes(b"synthetic upload")

    def artificial_dump(args, *, stdout, check):
        assert args[-3:] == ["pg_dump", "--format=custom", "schulpilot"]
        assert check
        stdout.write(b"PGDMPsynthetic body")

    monkeypatch.setattr(backup.subprocess, "run", artificial_dump)
    encrypted = backup.create_backup(tmp_path / "backups", data_dir, key)
    decrypted = tmp_path / "decrypted.tar"
    restore._decrypt_archive(encrypted, decrypted, hashlib.sha256(KEY).digest())
    out = tmp_path / "unpacked"
    restore.unpack_rehearsal_bundle(decrypted, out)

    assert (out / "database.dump").read_bytes() == b"PGDMPsynthetic body"
    assert (out / "uploads").is_dir()
    assert sorted(p.name for p in (out / "uploads").iterdir()) == (["fixture.jpg"] if with_upload else [])


@pytest.mark.parametrize(
    ("dump_contents", "include_uploads", "message"),
    [(None, True, "one database dump"),
     (b"not a custom dump", True, "custom-format PostgreSQL dump"),
     (b"PGDMPsynthetic body", False, "one upload directory")],
)
def test_incomplete_rehearsal_bundle_is_rejected_before_extraction(
    restore, tmp_path, dump_contents, include_uploads, message,
):
    archive = tmp_path / "synthetic.tar"
    with tarfile.open(archive, "w") as bundle:
        if dump_contents is not None:
            entry = tarfile.TarInfo("database.dump")
            entry.size = len(dump_contents)
            bundle.addfile(entry, io.BytesIO(dump_contents))
        if include_uploads:
            entry = tarfile.TarInfo("uploads")
            entry.type = tarfile.DIRTYPE
            bundle.addfile(entry)
    destination = tmp_path / "unpacked"
    with pytest.raises(ValueError, match=message):
        restore.unpack_rehearsal_bundle(archive, destination)
    assert not destination.exists()
