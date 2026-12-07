"""Root-only, isolated restore rehearsal; production DB is never overwritten.

Authenticates ciphertext, restores a uniquely named temporary database, applies
the current signed erasure ledger, revokes old sessions/tokens, reports counts,
then drops only the database this invocation created.
"""

import hashlib
import json
import os
import re
import stat
import subprocess
import tarfile
import tempfile
import time
import uuid
from pathlib import Path

from backup import sync_directory
from backup_storage import archive_identity, guarded_operation
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from ledger_snapshot import backup_lock, locked_journal
from monitor import environment

# Always use the application that accompanies this particular checker. This
# also permits an independently staged recovery runtime to be checked before
# the production application begins writing a new erasure-ledger format.
RUNTIME_ROOT = Path(__file__).resolve().parent.parent
LOCAL_POSTGRES_SOCKET = "/var/run/postgresql"
LOCAL_POSTGRES_PORT = "5432"
REHEARSAL_DATABASE_NAME = re.compile(r"schulpilot_[a-f0-9]{12}_restore_test")


REHEARSAL_DB_GUARD = """import os
from sqlalchemy import text
from schulpilot.db import DB
with DB() as db:
 target=db.execute(text('SELECT current_database(), inet_server_addr()')).one()
 if target != (os.environ['SCHULPILOT_RESTORE_DATABASE'], None):
  raise RuntimeError('Unexpected rehearsal database connection')
"""

REHEARSAL_RECONCILE_CODE = """import json,os,sys
from sqlalchemy import select,func,text,update
from schulpilot.db import DB,Family,Child,Material,LearningUnit,Attempt,UnitCoaching,Session,Token,ProviderConfig
from schulpilot.erasure import verify,reconcile,retained_image_names
from schulpilot.db import UserAvatar
from schulpilot.profile_images import filename
from schulpilot.conversation_retention import purge_expired as purge_expired_conversations
from schulpilot.message_retention import purge_expired as purge_expired_messages
from schulpilot.restore_push import clear_restored_push
from schulpilot.config import settings
from schulpilot.migrate import upgrade
upgrade()
records=[verify(line,settings.master_key) for line in sys.stdin.read().splitlines() if line]
models=(Family,Child,Material,LearningUnit,Attempt,UnitCoaching)
with DB.begin() as db:
 before={m.__tablename__:db.scalar(select(func.count()).select_from(m)) for m in models}
 paths=reconcile(db,records)
 clear_restored_push(db)
 purge_expired_messages(db,int(os.environ['SCHULPILOT_RESTORE_RETENTION_AS_OF']))
 purge_expired_conversations(db,int(os.environ['SCHULPILOT_RESTORE_RETENTION_AS_OF']))
 db.execute(update(Session).values(revoked=True))
 db.execute(update(Token).values(used=True))
 db.execute(update(ProviderConfig).values(emergency_stop=True))
 after={m.__tablename__:db.scalar(select(func.count()).select_from(m)) for m in models}
 version=db.scalar(text('SELECT version_num FROM alembic_version'))
 retained=list(retained_image_names(db))
 digests=[list(row) for row in db.execute(select(Material.path,Material.image_digest).where(Material.path.is_not(None)))]
 digests.extend([filename(user_id,revision),digest] for user_id,revision,digest in db.execute(
  select(UserAvatar.user_id,UserAvatar.revision,UserAvatar.image_digest).where(UserAvatar.image_digest.is_not(None))))
print(json.dumps({'schema':version,'before':before,'after':after,'paths':paths,'retained_images':retained,
 'retained_image_digests':digests,'verified_erasure_records':len(records)}))
"""


def command(args, **kwargs):
    kwargs.setdefault("timeout", 120)
    return subprocess.run(args, check=True, capture_output=True, **kwargs)


def rehearsal_postgres(action, name, **kwargs):
    """Use only the local cluster and this invocation's generated database."""
    if not REHEARSAL_DATABASE_NAME.fullmatch(name):
        raise ValueError("Invalid rehearsal database name")
    targets = {"create": ("postgres", "createdb", ["--owner=schulpilot", name]),
               "import": ("schulpilot", "pg_restore", ["--exit-on-error", "--no-owner", "--no-acl", "-d", name]),
               "drop": ("postgres", "dropdb", [name])}
    if action not in targets:
        raise ValueError("Unknown rehearsal database action")
    user, executable, arguments = targets[action]
    return command(
        ["/usr/sbin/runuser", "-u", user, "--", "/usr/bin/" + executable,
         "--host", LOCAL_POSTGRES_SOCKET, "--port", LOCAL_POSTGRES_PORT, "--no-password", *arguments],
        env={"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LC_ALL": "C", "PGCONNECT_TIMEOUT": "5"},
        **kwargs,
    )


def rehearsal_environment(config, name, retention_as_of):
    if not REHEARSAL_DATABASE_NAME.fullmatch(name):
        raise ValueError("Invalid rehearsal database name")
    # Application settings still apply, but libpq defaults from the live
    # environment cannot silently redirect the rehearsal.
    return {
        **{key: value for key, value in config.items() if not key.startswith("PG")},
        "PATH": "/usr/sbin:/usr/bin:/sbin:/bin",
        "DATABASE_URL": f"postgresql+psycopg://schulpilot@/{name}?host={LOCAL_POSTGRES_SOCKET}&port={LOCAL_POSTGRES_PORT}",
        "SCHULPILOT_RESTORE_RETENTION_AS_OF": str(retention_as_of),
        "SCHULPILOT_RESTORE_DATABASE": name,
    }


def runtime_command(code):
    return ['runuser', '-u', 'schulpilot', '--', str(RUNTIME_ROOT / 'venv/bin/python'), '-c', code]


def synchronized_retention_time():
    """Fail closed if systemd does not report a synchronized server clock."""
    result = command(['/usr/bin/timedatectl', 'show', '--property=NTPSynchronized', '--value'],
                     env={'PATH': '/usr/bin:/bin', 'LC_ALL': 'C'})
    if result.stdout != b'yes\n':
        raise RuntimeError('Server clock synchronization is not confirmed')
    current = int(time.time())
    if current < 0:
        raise RuntimeError('Invalid server clock')
    return current


def _decrypt_stream(source, output, key):
    header = source.read(4)
    if header != b"SPB1":
        raise ValueError("Unsupported backup format")
    nonce = source.read(12)
    if len(nonce) != 12 or source.seek(0, os.SEEK_END) <= 32:
        raise ValueError("Incomplete backup envelope")
    end = source.seek(-16, os.SEEK_END)
    tag = source.read(16)
    if len(tag) != 16:
        raise ValueError("Incomplete backup authentication tag")
    digest = hashlib.sha256(header + nonce)
    decryptor = Cipher(algorithms.AES(key), modes.GCM(nonce, tag)).decryptor()
    decryptor.authenticate_additional_data(header)
    source.seek(16)
    remaining = end - 16
    while remaining:
        chunk = source.read(min(1024 * 1024, remaining))
        if not chunk:
            raise ValueError("Backup ended before its authentication tag")
        digest.update(chunk)
        output.write(decryptor.update(chunk))
        remaining -= len(chunk)
    output.write(decryptor.finalize())
    digest.update(tag)
    return digest.hexdigest()


def decrypt(backup, destination):
    key = hashlib.sha256(Path("/etc/schulpilot/backup.key").read_bytes()).digest()
    return _decrypt_archive(backup, destination, key)


def _decrypt_archive(backup, destination, key):
    fd = os.open(backup, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as source:
        before = os.fstat(source.fileno())
        if (not stat.S_ISREG(before.st_mode) or before.st_uid != os.geteuid()
                or before.st_mode & 0o077 or before.st_nlink != 1):
            raise ValueError("Backup is not a private regular file")
        created = False
        try:
            with destination.open("xb") as output:
                created = True
                checksum = _decrypt_stream(source, output, key)
            identity = archive_identity(before)
            if (identity != archive_identity(os.fstat(source.fileno()))
                    or identity != archive_identity(backup.lstat())):
                raise ValueError("Backup changed during authenticated read")
            return identity, checksum
        except Exception:
            if created:
                destination.unlink(missing_ok=True)
            raise


def unpack_rehearsal_bundle(archive, destination):
    """Check that the authenticated archive contains both restoration inputs."""
    with tarfile.open(archive, mode="r:") as source:
        members = source.getmembers()
        dumps = [entry for entry in members if entry.name == "database.dump"]
        uploads = [entry for entry in members if entry.name == "uploads"]
        if len(dumps) != 1 or not dumps[0].isfile():
            raise ValueError("Restore archive must contain one database dump")
        if len(uploads) != 1 or not uploads[0].isdir():
            raise ValueError("Restore archive must contain one upload directory")
        seen = {}
        metadata = {"database.dump", "erasure-ledger.jsonl", "erasure-journal-status.json"}
        for entry in members:
            parts = entry.name.split("/")
            if any(part in ("", ".", "..") for part in parts) or entry.name in seen:
                raise ValueError("Restore archive contains a repeated or noncanonical member")
            if parts[0] == "uploads":
                if not (entry.isfile() or entry.isdir()):
                    raise ValueError("Restore uploads must contain only regular files and directories")
            elif len(parts) != 1 or parts[0] not in metadata or not entry.isfile():
                raise ValueError("Restore archive contains an unsupported member")
            seen[entry.name] = entry
        for name in seen:
            if "/" in name:
                parent = seen.get(name.rsplit("/", 1)[0])
                if parent is None or not parent.isdir():
                    raise ValueError("Restore upload parent directory is missing or not a directory")
        # This is only a format preflight. pg_restore still checks the dump,
        # and the upload directory's presence does not prove completeness.
        with source.extractfile(dumps[0]) as dump:
            if dump.read(5) != b"PGDMP":
                raise ValueError("Restore archive has no custom-format PostgreSQL dump")
        source.extractall(destination, members=members, filter="data")


def verify_image_digests(directory, retained, records):
    """Check all recorded image hashes before cleaning the isolated snapshot."""
    digests = {}
    seen = set()
    for name, digest in records:
        if not isinstance(name, str) or name not in retained or not re.fullmatch(
                r"(?:[a-f0-9]{32}|avatar-[a-f0-9]{64}-[a-f0-9]{32})\.jpg", name):
            raise RuntimeError("Unexpected retained private image digest")
        seen.add(name)
        if digest in (None, ""):  # Older uploads lacked an image digest.
            continue
        if not isinstance(digest, str) or not re.fullmatch(r"[a-f0-9]{64}", digest):
            raise RuntimeError("Invalid retained private image digest")
        if digests.setdefault(name, digest) != digest:
            raise RuntimeError("Conflicting retained private image digests")
    if seen != retained:
        raise RuntimeError("Incomplete retained private image digest inventory")
    for name, expected in digests.items():
        try:
            fd = os.open(directory / name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
        except OSError:
            raise RuntimeError("A retained private image cannot be read") from None
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or not 0 < info.st_size <= 10 * 1024 * 1024:
                raise RuntimeError("A retained private image is not a bounded regular file")
            data = stream.read(info.st_size + 1)
            if len(data) != info.st_size or hashlib.sha256(data).hexdigest() != expected:
                raise RuntimeError("A retained private image does not match its saved digest")
    return len(digests)


def cleanup_images(directory, retained, paths):
    # Only the two server-generated private JPEG filename families are accepted.
    def valid_name(name):
        return isinstance(name, str) and re.fullmatch(
            r"(?:[a-f0-9]{32}|avatar-[a-f0-9]{64}-[a-f0-9]{32})\.jpg", name
        ) is not None

    if not all(map(valid_name, paths)) or not all(map(valid_name, retained)):
        raise RuntimeError("Unexpected private image path")
    if retained.intersection(paths):
        raise RuntimeError("Reconciled image references disagree with erasure paths")
    # The test database can restore even when its file snapshot is incomplete.
    # Check before deleting anything from this isolated copy; don't log names.
    for name in retained:
        try:
            info = (directory / name).lstat()
        except FileNotFoundError:
            raise RuntimeError("A retained private image is missing from the restore") from None
        if not stat.S_ISREG(info.st_mode) or info.st_size == 0:
            raise RuntimeError("A retained private image is not a nonempty regular file")
    erased_images = 0
    for filename in paths:
        image = directory / filename
        if image.exists():
            image.unlink()
            erased_images += 1
    orphans = 0
    for photo in directory.glob("*.jpg"):
        if photo.name not in retained:
            photo.unlink()
            orphans += 1
    return erased_images, orphans


def publish_report(report, path):
    """Retire the first-run marker only after the new receipt is durable."""
    try:
        path.parent.mkdir(mode=0o700)
    except FileExistsError:
        if not stat.S_ISDIR(path.parent.lstat().st_mode):
            raise
    else:
        sync_directory(path.parent.parent)

    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent, prefix=".restore-", suffix=".partial", delete=False,
        ) as output:
            temporary = Path(output.name)
            json.dump(report, output)
            output.write("\n")
            output.flush()
            os.fsync(output.fileno())
        temporary.replace(path)
        temporary = None
        sync_directory(path.parent)
        marker = path.with_name("restore-setup-started")
        try:
            marker.unlink()
        except FileNotFoundError:
            pass
        else:
            sync_directory(path.parent)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def current_journal(path, check_pending=None):
    """Read the current journal; absence is not evidence of no deletions."""
    with locked_journal(path) as source:
        contents = source.read().decode("utf-8")
        if check_pending is not None and check_pending():
            raise RuntimeError("Unpublished erasure outbox records")
        return contents


def live_outbox_pending(config, *, timeout=120):
    """Read live outbox under the journal lock, without exposing its records."""
    code = """from sqlalchemy import select,text
from schulpilot.db import DB, ErasureRequest
with DB() as db:
 if db.bind.dialect.name == 'postgresql':
  db.execute(text('SET TRANSACTION READ ONLY'))
  db.execute(text("SET LOCAL statement_timeout = '5000ms'"))
  db.execute(text("SET LOCAL lock_timeout = '1000ms'"))
 print('pending' if db.scalar(select(ErasureRequest.id).where(ErasureRequest.published.is_(False)).limit(1)) else 'clean')
"""
    result = command(
        runtime_command(code),
        cwd=RUNTIME_ROOT / 'backend',
        env={**config, 'PATH': '/usr/sbin:/usr/bin:/sbin:/bin'},
        timeout=timeout,
    )
    state = result.stdout.decode().strip()
    if state not in ('clean', 'pending'):
        raise RuntimeError('Unknown erasure outbox status')
    return state == 'pending'


def main():
    if os.geteuid() != 0:
        raise SystemExit("Operator access required")
    os.umask(0o077)
    # Keep the selected ciphertext available throughout the rehearsal: backup
    # retention and publication use the same lock exclusively.
    with guarded_operation():
        with backup_lock(Path("/var/backups/schulpilot"), exclusive=False):
            restore()


def restore():
    candidates = sorted(Path("/var/backups/schulpilot").glob("*.tar.enc"))
    if not candidates:
        raise RuntimeError("No backup available")
    backup = candidates[-1]
    if not re.fullmatch(r"\d{8}T\d{6}Z\.tar\.enc", backup.name):
        raise RuntimeError("Invalid backup name")
    name = "schulpilot_" + uuid.uuid4().hex[:12] + "_restore_test"
    created = False
    config = environment("/etc/schulpilot/environment")
    report = {"backup": backup.name, "production_overwritten": False}
    try:
        with tempfile.TemporaryDirectory(prefix="schulpilot-restore-") as directory:
            directory = Path(directory)
            archive = directory / "backup.tar"
            # Authenticate before extracting; record exactly the file we checked.
            report["archive_identity"], report["archive_sha256"] = decrypt(backup, archive)
            unpack_rehearsal_bundle(archive, directory / "unpacked")
            rehearsal_postgres("create", name)
            created = True
            with (directory / "unpacked/database.dump").open("rb") as source:
                rehearsal_postgres("import", name, stdin=source)
            # An absent journal may mean lost deletion records. A missing file
            # must not be silently treated as a verified, empty journal.
            contents = current_journal(Path("/var/lib/schulpilot/erasure-ledger.jsonl"),
                                       lambda: live_outbox_pending(config))
            retention_as_of = synchronized_retention_time()
            result = command(
                runtime_command(REHEARSAL_DB_GUARD + REHEARSAL_RECONCILE_CODE),
                cwd=RUNTIME_ROOT / "backend",
                env=rehearsal_environment(config, name, retention_as_of),
                input=contents.encode(),
            )
            data = json.loads(result.stdout)
            retained = set(data.pop("retained_images"))
            verified_images = verify_image_digests(directory / "unpacked/uploads", retained, data.pop("retained_image_digests"))
            data["retained_image_digests_verified"] = verified_images
            data["retained_images_without_digest"] = len(retained) - verified_images
            erased_images, orphans = cleanup_images(directory / "unpacked/uploads", retained, data.pop("paths"))
            data["orphan_images_removed"] = orphans
            data["erasure_images_removed"] = erased_images
            data["retained_images_presence_verified"] = True
            report.update(data)
            report["authenticated_restore"] = True
            report["erasure_journal_present"] = True
            # Signed entries prove authenticity, not that newer deletions are present.
            report["erasure_journal_completeness_verified"] = False
            report["activation_authorized"] = False
            report["sessions_revoked"] = True
            report["ai_emergency_stop"] = True
    finally:
        if created:
            rehearsal_postgres("drop", name)
    report["checked_at"] = int(time.time())
    publish_report(report, Path("/var/backups/schulpilot-monitor/restore-check.json"))
    print(json.dumps(report))


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        # pg_restore errors can echo SQL values. Never print captured bodies.
        raise SystemExit("Restore rehearsal failed: " + type(error).__name__) from None
