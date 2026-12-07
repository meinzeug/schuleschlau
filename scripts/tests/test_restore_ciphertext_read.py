"""Artificial authenticated archives only; no backup paths, keys or databases."""

import hashlib
import importlib
import io
import json
import os
import stat
import tarfile
from datetime import datetime, timezone
from pathlib import Path

import pytest
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

KEY = bytes(range(32))
PLAINTEXT = b"fake restore exercise contents" * 10
NONCE = b"fake-iv-0001"
PHOTO = "a" * 32 + ".jpg"
AVATAR = "avatar-" + "b" * 64 + "-" + "c" * 32 + ".jpg"
ERASED = "d" * 32 + ".jpg"
ORPHAN = "e" * 32 + ".jpg"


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
    proved, checksum = restore._decrypt_archive(source, output, KEY)
    assert proved == restore.archive_identity(source.stat())
    assert checksum == hashlib.sha256(source.read_bytes()).hexdigest()
    assert output.read_bytes() == PLAINTEXT


def test_authenticated_receipt_passes_monitor_and_binds_retention(restore, tmp_path):
    import backup_retention as retention
    import monitor

    now = int(datetime(2027, 1, 2, tzinfo=timezone.utc).timestamp())
    directory = tmp_path / "synthetic-backups"
    directory.mkdir()
    (directory / ".backup.lock").touch()
    recent = archive(directory / "20270101T230000Z.tar.enc")
    expired = archive(directory / "20261218T000000Z.tar.enc")
    os.utime(recent, (now - 3600, now - 3600))
    os.utime(expired, (now - 15 * 86400, now - 15 * 86400))
    for path in (recent, expired):
        retention.status_path(path).write_text(json.dumps({"backup": path.name, "journal": "present"}))

    identity, digest = restore._decrypt_archive(recent, tmp_path / "isolated.tar", KEY)
    report = {
        "backup": recent.name, "checked_at": now, "schema": "test",
        "production_overwritten": False, "authenticated_restore": True,
        "erasure_journal_present": True, "sessions_revoked": True, "ai_emergency_stop": True,
        "before": dict.fromkeys(monitor.RESTORE_TABLES, 0), "after": dict.fromkeys(monitor.RESTORE_TABLES, 0),
        "verified_erasure_records": 0, "orphan_images_removed": 0, "erasure_images_removed": 0,
        "archive_identity": identity, "archive_sha256": digest,
    }
    receipt = tmp_path / "monitor" / "restore-check.json"
    restore.publish_report(report, receipt)
    assert monitor.restore_status(receipt, receipt.parent / "restore-setup-started", now) == (
        "restore_journal_completeness_unverified", False,
    )
    with retention.backup_lock(directory, exclusive=True):
        assert retention.prune(directory, now, retention._json(receipt), dry_run=True) == 1
        replacement = archive(directory / "other-synthetic-copy")
        os.utime(replacement, (now - 3600, now - 3600))
        replacement.replace(recent)
        with pytest.raises(RuntimeError, match="Verified restore archive has changed"):
            retention.prune(directory, now, retention._json(receipt), dry_run=True)
    assert expired.exists() and retention.status_path(expired).exists()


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
        (uploads / PHOTO).write_bytes(b"synthetic upload")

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
    retained = {PHOTO} if with_upload else set()
    assert {p.name for p in (out / "uploads").iterdir()} == retained
    assert restore.cleanup_images(out / "uploads", retained, []) == (0, 0)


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


@pytest.mark.parametrize(
    ("case", "message"),
    [("duplicate", "repeated or noncanonical"), ("linked_upload", "only regular files"),
     ("missing_parent", "parent directory"), ("unexpected", "unsupported member")],
)
def test_rehearsal_preflights_every_member_before_extraction(restore, tmp_path, case, message):
    archive = tmp_path / "synthetic-layout.tar"

    def regular(bundle, name, data):
        entry = tarfile.TarInfo(name)
        entry.size = len(data)
        bundle.addfile(entry, io.BytesIO(data))

    with tarfile.open(archive, "w") as bundle:
        regular(bundle, "database.dump", b"PGDMPsynthetic body")
        uploads = tarfile.TarInfo("uploads")
        uploads.type = tarfile.DIRTYPE
        bundle.addfile(uploads)
        regular(bundle, "uploads/" + PHOTO, b"synthetic upload")
        if case == "duplicate":
            regular(bundle, "uploads/" + PHOTO, b"different fixture bytes")
        elif case == "linked_upload":
            linked = tarfile.TarInfo("uploads/" + AVATAR)
            linked.type = tarfile.LNKTYPE
            linked.linkname = "uploads/" + PHOTO
            bundle.addfile(linked)
        elif case == "missing_parent":
            regular(bundle, "uploads/folder/" + AVATAR, b"synthetic upload")
        else:
            regular(bundle, "operator-note.txt", b"not part of the backup format")

    destination = tmp_path / "unpacked"
    with pytest.raises(ValueError, match=message):
        restore.unpack_rehearsal_bundle(archive, destination)
    assert not destination.exists()


def test_rehearsal_preserves_reconciled_photos_and_avatars(restore, tmp_path):
    for name in (PHOTO, AVATAR, ERASED, ORPHAN):
        (tmp_path / name).write_bytes(b"synthetic-image")
    assert restore.cleanup_images(tmp_path, {PHOTO, AVATAR}, [ERASED]) == (1, 1)
    assert sorted(p.name for p in tmp_path.iterdir()) == sorted((PHOTO, AVATAR))
    assert all((tmp_path / name).read_bytes() == b"synthetic-image" for name in (PHOTO, AVATAR))


@pytest.mark.parametrize("problem", ["missing_photo", "missing_avatar", "empty_file", "directory", "conflict"])
def test_rehearsal_refuses_incomplete_file_snapshot_without_cleaning_it(restore, tmp_path, problem):
    paths = [ERASED]
    if problem != "missing_photo":
        (tmp_path / PHOTO).write_bytes(b"" if problem == "empty_file" else b"synthetic-photo")
    if problem == "directory":
        (tmp_path / AVATAR).mkdir()
    elif problem != "missing_avatar":
        (tmp_path / AVATAR).write_bytes(b"synthetic-avatar")
    if problem == "conflict":
        paths.append(PHOTO)
    for name in (ERASED, ORPHAN):
        (tmp_path / name).write_bytes(b"synthetic-pending-cleanup")
    snapshot = sorted(p.name for p in tmp_path.iterdir())
    with pytest.raises(RuntimeError, match="retained private image|image references disagree") as error:
        restore.cleanup_images(tmp_path, {PHOTO, AVATAR}, paths)
    assert sorted(p.name for p in tmp_path.iterdir()) == snapshot
    assert PHOTO not in str(error.value) and AVATAR not in str(error.value)


def test_restore_report_is_persisted_before_removing_first_run_marker(restore, tmp_path, monkeypatch):
    destination = tmp_path / "restore-check.json"
    marker = tmp_path / "restore-setup-started"
    marker.write_text("synthetic marker")
    events = []
    real_fsync, real_replace, real_unlink = os.fsync, Path.replace, Path.unlink

    def fsync(fd):
        events.append("directory" if stat.S_ISDIR(os.fstat(fd).st_mode) else "file")
        real_fsync(fd)

    def replace(name, target):
        assert target == destination and name.parent == destination.parent
        events.append("replace")
        return real_replace(name, target)

    def unlink(name, *args, **kwargs):
        if name == marker:
            events.append("marker")
        return real_unlink(name, *args, **kwargs)

    monkeypatch.setattr(restore.os, "fsync", fsync)
    monkeypatch.setattr(Path, "replace", replace)
    monkeypatch.setattr(Path, "unlink", unlink)
    report = {"checked_at": 123, "activation_authorized": False}
    restore.publish_report(report, destination)
    assert events == ["file", "replace", "directory", "marker", "directory"]
    assert json.loads(destination.read_text()) == report
    assert stat.S_IMODE(destination.stat().st_mode) == 0o600
    assert not marker.exists() and not list(tmp_path.glob("*.partial"))


def test_new_report_directory_is_created_and_synced(restore, tmp_path, monkeypatch):
    destination = tmp_path / "monitor" / "restore-check.json"
    synced = []
    real_sync = restore.sync_directory

    def sync(directory):
        synced.append(directory)
        real_sync(directory)

    monkeypatch.setattr(restore, "sync_directory", sync)
    restore.publish_report({"checked_at": 123}, destination)
    assert synced == [tmp_path, destination.parent]
    assert stat.S_IMODE(destination.parent.stat().st_mode) == 0o700
    assert json.loads(destination.read_text()) == {"checked_at": 123}


@pytest.mark.parametrize("failure", ["file", "before_marker", "after_marker"])
def test_failed_report_sync_cannot_silently_report_success(restore, tmp_path, monkeypatch, failure):
    destination = tmp_path / "restore-check.json"
    previous = {"checked_at": 100}
    replacement = {"checked_at": 123}
    destination.write_text(json.dumps(previous))
    marker = tmp_path / "restore-setup-started"
    marker.write_text("synthetic marker")
    real_fsync = os.fsync

    def fsync(fd):
        kind = "file" if stat.S_ISREG(os.fstat(fd).st_mode) else (
            "before_marker" if marker.exists() else "after_marker"
        )
        if kind == failure:
            raise OSError("synthetic report sync failure")
        real_fsync(fd)

    monkeypatch.setattr(restore.os, "fsync", fsync)
    with pytest.raises(OSError, match="synthetic report sync failure"):
        restore.publish_report(replacement, destination)
    assert json.loads(destination.read_text()) == (previous if failure == "file" else replacement)
    assert marker.exists() is (failure != "after_marker")
    assert not list(tmp_path.glob("*.partial"))


@pytest.mark.parametrize(
    ("action", "utility", "user"),
    [("create", "createdb", "postgres"), ("import", "pg_restore", "schulpilot"), ("drop", "dropdb", "postgres")],
)
def test_rehearsal_utilities_use_only_the_local_socket_and_generated_target(restore, monkeypatch, action, utility, user):
    from unittest.mock import Mock

    call = Mock()
    monkeypatch.setattr(restore, "command", call)
    monkeypatch.setenv("PGHOST", "irrelevant.example.invalid")
    monkeypatch.setenv("PGPORT", "6543")
    monkeypatch.setenv("PGDATABASE", "not-the-test-name")
    name = "schulpilot_0123456789ab_restore_test"
    restore.rehearsal_postgres(action, name)
    args = call.call_args.args[0]
    assert args[:5] == ["/usr/sbin/runuser", "-u", user, "--", "/usr/bin/" + utility]
    assert args[5:10] == ["--host", "/var/run/postgresql", "--port", "5432", "--no-password"]
    assert args[-1] == name
    assert {k: v for k, v in call.call_args.kwargs["env"].items() if k.startswith("PG")} == {"PGCONNECT_TIMEOUT": "5"}


@pytest.mark.parametrize(("action", "name"), [("drop", "schulpilot"), ("create", "invalid-rehearsal-name"), ("other", "schulpilot_0123456789ab_restore_test")])
def test_rehearsal_refuses_undefined_action_or_non_rehearsal_database(restore, monkeypatch, action, name):
    from unittest.mock import Mock

    call = Mock()
    monkeypatch.setattr(restore, "command", call)
    with pytest.raises(ValueError):
        restore.rehearsal_postgres(action, name)
    call.assert_not_called()


def test_rehearsal_migration_gets_explicit_local_target_without_live_libpq_defaults(restore):
    name = "schulpilot_0123456789ab_restore_test"
    env = restore.rehearsal_environment(
        {"DATABASE_URL": "not-the-rehearsal-url", "PGHOST": "unused", "PGSERVICE": "unused",
         "PGOPTIONS": "unused", "APP_OPTION": "synthetic"}, name, 12,
    )
    assert env["SCHULPILOT_RESTORE_DATABASE"] == name
    assert env["DATABASE_URL"] == f"postgresql+psycopg://schulpilot@/{name}?host=/var/run/postgresql&port=5432"
    assert env["SCHULPILOT_RESTORE_RETENTION_AS_OF"] == "12"
    assert env["APP_OPTION"] == "synthetic"
    assert not any(key.startswith("PG") for key in env)
    with pytest.raises(ValueError, match="Invalid rehearsal database name"):
        restore.rehearsal_environment({}, "schulpilot", 12)


def test_restore_digest_check_distinguishes_legacy_and_conflicting_records(restore, tmp_path):
    (tmp_path / PHOTO).write_bytes(b"synthetic notebook photo")
    (tmp_path / AVATAR).write_bytes(b"synthetic older image")
    (tmp_path / ORPHAN).write_bytes(b"synthetic orphan")
    stamp = hashlib.sha256((tmp_path / PHOTO).read_bytes()).hexdigest()
    rows = [[PHOTO, stamp], [AVATAR, None]]
    retained = {PHOTO, AVATAR}
    assert restore.verify_image_digests(tmp_path, retained, rows) == 1
    with pytest.raises(RuntimeError, match="Conflicting"):
        restore.verify_image_digests(tmp_path, retained, [*rows, [PHOTO, "0" * 64]])
    with pytest.raises(RuntimeError, match="Incomplete"):
        restore.verify_image_digests(tmp_path, retained, [[PHOTO, stamp]])
    with pytest.raises(RuntimeError, match="Invalid"):
        restore.verify_image_digests(tmp_path, retained, [[PHOTO, "not-a-digest"], [AVATAR, None]])
    assert (tmp_path / ORPHAN).exists()
