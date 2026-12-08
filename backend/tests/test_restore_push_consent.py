"""Restores cannot resurrect withdrawn child push consent (synthetic only)."""

import os
import subprocess
import sys
from pathlib import Path

import pytest
from restore_fixture_code import rehearsal_code
from schulpilot.db import DB, Base, Child, PushDelivery, PushDevice, now
from schulpilot.db import Session as UserSession
from schulpilot.restore_push import clear_restored_push
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

ROOT = Path(__file__).resolve().parents[2]


def seed(household):
    parent, child = household
    with DB.begin() as db:
        row = db.get(Child, child['id'])
        row.preferences = {'push_consent': True, 'daily_minutes': 35}
        row.preferences_revision = 7
        session = db.scalar(select(UserSession).where(UserSession.user_id == parent['id']))
        device = PushDevice(user_id=parent['id'], session_id=session.id, token_hash='e' * 64,
                            encrypted_token='synthetic-only', platform='web', timezone='Europe/Berlin',
                            quiet_start=0, quiet_end=0)
        db.add(device)
        db.flush()
        db.add(PushDelivery(device_id=device.id, dedup_key='synthetic-event', kind='test'))
    return child['id']


def test_restore_cleanup_is_idempotent_and_preserves_other_preferences(household):
    child_id = seed(household)
    with DB.begin() as db:
        clear_restored_push(db)
        db.flush()
        clear_restored_push(db)
    with DB() as db:
        child = db.get(Child, child_id)
        assert child.preferences == {'push_consent': False, 'daily_minutes': 35}
        assert child.preferences_revision == 8
        assert list(db.scalars(select(PushDevice))) == []
        assert list(db.scalars(select(PushDelivery))) == []


def test_exhausted_revision_fails_restore_transaction_closed(household):
    child_id = seed(household)
    with DB.begin() as db:
        db.get(Child, child_id).preferences_revision = 2147483647
    with pytest.raises(ValueError, match='revision exhausted'), DB.begin() as db:
        clear_restored_push(db)
    with DB() as db:
        assert db.get(Child, child_id).preferences['push_consent'] is True
        assert len(list(db.scalars(select(PushDevice)))) == 1


@pytest.mark.parametrize('route', ['cli', 'rehearsal'])
@pytest.mark.parametrize('condition', ['valid', 'tampered', 'missing-table', 'old-schema'])
def test_both_real_restore_paths_clear_only_after_verified_journal(tmp_path, household, route, condition):
    child_id = seed(household)
    with DB() as db:
        snapshot = {table: list(db.execute(table.select()).mappings()) for table in Base.metadata.sorted_tables}
    target = tmp_path / 'push_restore_test'
    engine = create_engine('sqlite:///' + str(target))
    Base.metadata.create_all(engine)
    with engine.begin() as connection:
        for table, rows in snapshot.items():
            if rows:
                connection.execute(table.insert(), [dict(row) for row in rows])
        if condition == 'missing-table':
            connection.exec_driver_sql('DROP TABLE push_devices')
        if condition == 'old-schema':
            connection.exec_driver_sql('ALTER TABLE children DROP COLUMN preferences_revision')
        connection.exec_driver_sql('CREATE TABLE alembic_version (version_num varchar(32) NOT NULL)')
        connection.exec_driver_sql("INSERT INTO alembic_version VALUES ('synthetic')")
    current = str(int(now()))
    ledger_data = '{"record":{},"signature":"invalid"}\n' if condition == 'tampered' else ''
    env = {**os.environ, 'ENVIRONMENT': 'test', 'PYTHONPATH': str(ROOT / 'backend')}
    if route == 'cli':
        key, ledger, uploads = tmp_path / 'key', tmp_path / 'ledger', tmp_path / 'uploads'
        key.write_text('synthetic-key')
        ledger.write_text(ledger_data)
        uploads.mkdir()
        cmd = [sys.executable, str(ROOT / 'scripts/reconcile_restore.py'), '--diagnostic-only', '--database-url', 'sqlite:///' + str(target),
               '--ledger', str(ledger), '--master-key-file', str(key), '--uploads', str(uploads),
               '--retention-as-of', current]
        result = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=30)
    else:
        code = rehearsal_code(postgres=False)
        env.update(DATABASE_URL='sqlite:///' + str(target), SCHULPILOT_RESTORE_RETENTION_AS_OF=current)
        prelude = 'import schulpilot.migrate as migration\nmigration.upgrade = lambda: None\n'
        result = subprocess.run([sys.executable, '-c', prelude + code], input=ledger_data,
                                env=env, capture_output=True, text=True, timeout=30)
    assert (result.returncode == 0) is (condition == 'valid'), result.stderr
    assert 'synthetic-only' not in result.stdout + result.stderr
    with Session(engine) as db:
        preferences = db.scalar(select(Child.preferences).where(Child.id == child_id))
        assert preferences['push_consent'] is (condition != 'valid')
        assert preferences['daily_minutes'] == 35
        if condition != 'old-schema':
            assert db.get(Child, child_id).preferences_revision == (8 if condition == 'valid' else 7)
        if condition != 'missing-table':
            assert len(list(db.scalars(select(PushDevice)))) == (0 if condition == 'valid' else 1)
            assert len(list(db.scalars(select(PushDelivery)))) == (0 if condition == 'valid' else 1)
    with DB() as db:
        original = db.get(Child, child_id)
        assert original.preferences['push_consent'] is True
        assert original.preferences_revision == 7
        assert len(list(db.scalars(select(PushDevice)))) == 1
        assert len(list(db.scalars(select(PushDelivery)))) == 1
    engine.dispose()


@pytest.mark.parametrize('route', ['cli', 'rehearsal'])
@pytest.mark.parametrize('tampered', [False, True])
def test_restore_paths_on_separate_isolated_postgresql(tmp_path, household, route, tampered):
    """Use only the throwaway cluster created by scripts/test_postgres.py."""
    from uuid import uuid4

    from sqlalchemy.engine import make_url

    test_url = os.environ.get('TEST_DATABASE_URL', '')
    if not test_url:
        pytest.skip('PostgreSQL-only restore test')
    url = make_url(test_url)
    socket = url.query.get('host', '')
    if (url.database != 'schulpilot_isolated_test' or url.query.get('port') != '55440'
            or not Path(socket).parent.name.startswith('schulpilot-isolated-pg-')
            or Path(socket).name != 'socket'):
        pytest.skip('Requires the disposable scripts/test_postgres.py cluster')
    child_id = seed(household)
    with DB() as db:
        snapshot = {table: list(db.execute(table.select()).mappings()) for table in Base.metadata.sorted_tables}
    name = 'consent_' + uuid4().hex + '_restore_test'
    admin = create_engine(url, isolation_level='AUTOCOMMIT')
    target = None
    created = False
    try:
        with admin.connect() as connection:
            connection.exec_driver_sql(f'CREATE DATABASE "{name}"')
        created = True
        target = create_engine(url.set(database=name))
        Base.metadata.create_all(target)
        with target.begin() as connection:
            for table, rows in snapshot.items():
                if rows:
                    connection.execute(table.insert(), [dict(row) for row in rows])
            connection.exec_driver_sql('CREATE TABLE alembic_version (version_num varchar(32) NOT NULL)')
            connection.exec_driver_sql("INSERT INTO alembic_version VALUES ('synthetic')")
        ledger_data = '{"record":{},"signature":"invalid"}\n' if tampered else ''
        env = {**os.environ, 'ENVIRONMENT': 'test', 'PYTHONPATH': str(ROOT / 'backend'),
               'PGHOST': socket, 'PGPORT': '55440'}
        if route == 'cli':
            key, ledger, uploads = tmp_path / 'key', tmp_path / 'ledger', tmp_path / 'uploads'
            key.write_text('synthetic-key')
            ledger.write_text(ledger_data)
            uploads.mkdir()
            clean_url = url.set(database=name, query={})
            cmd = [sys.executable, str(ROOT / 'scripts/reconcile_restore.py'), '--diagnostic-only', '--database-url', str(clean_url),
                   '--ledger', str(ledger), '--master-key-file', str(key), '--uploads', str(uploads),
                   '--retention-as-of', str(int(now()))]
            # A real isolated PostgreSQL copy must not change without an explicit
            # diagnostic action, even if the supplied ledger happens to be signed.
            blocked = subprocess.run([item for item in cmd if item != '--diagnostic-only'],
                                     env=env, capture_output=True, text=True, timeout=30)
            assert blocked.returncode != 0
            assert 'only --diagnostic-only' in blocked.stderr
            with Session(target) as before:
                assert before.get(Child, child_id).preferences['push_consent'] is True
                assert len(list(before.scalars(select(PushDevice)))) == 1
            result = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=30)
        else:
            code = rehearsal_code(postgres=True)
            env.update(DATABASE_URL=str(url.set(database=name)), SCHULPILOT_RESTORE_RETENTION_AS_OF=str(int(now())),
                       SCHULPILOT_RESTORE_DATABASE=name)
            prelude = 'import schulpilot.migrate as migration\nmigration.upgrade = lambda: None\n'
            result = subprocess.run([sys.executable, '-c', prelude + code], input=ledger_data,
                                    env=env, capture_output=True, text=True, timeout=30)
        assert (result.returncode == 0) is (not tampered), result.stderr
        with Session(target) as db:
            restored = db.get(Child, child_id)
            assert restored.preferences['push_consent'] is tampered
            assert restored.preferences['daily_minutes'] == 35
            assert restored.preferences_revision == (7 if tampered else 8)
            assert len(list(db.scalars(select(PushDevice)))) == (1 if tampered else 0)
            assert len(list(db.scalars(select(PushDelivery)))) == (1 if tampered else 0)
        with DB() as db:
            assert db.get(Child, child_id).preferences['push_consent'] is True
            assert len(list(db.scalars(select(PushDevice)))) == 1
    finally:
        if target is not None:
            target.dispose()
        if created:
            with admin.connect() as connection:
                connection.exec_driver_sql(f'DROP DATABASE "{name}"')
        admin.dispose()


def test_postgresql_backup_0046_real_migration_and_restore(tmp_path, household, monkeypatch):
    """Restore a copied, encrypted synthetic 0046 dump and reconcile push state."""
    import importlib
    import json
    import shutil
    from hashlib import sha256
    from types import SimpleNamespace
    from uuid import uuid4

    from alembic.config import Config
    from alembic.script import ScriptDirectory
    from schulpilot.db import Material, UserAvatar
    from schulpilot.profile_images import filename
    from sqlalchemy import MetaData
    from sqlalchemy.engine import make_url

    raw_url = os.environ.get('TEST_DATABASE_URL', '')
    if not raw_url:
        pytest.skip('PostgreSQL-only migration and dump test')
    url = make_url(raw_url)
    socket = url.query.get('host', '')
    if (url.database != 'schulpilot_isolated_test' or url.query.get('port') != '55440'
            or not Path(socket).parent.name.startswith('schulpilot-isolated-pg-')
            or Path(socket).name != 'socket'):
        pytest.skip('Requires the disposable scripts/test_postgres.py cluster')
    child_id = seed(household)
    parent = household[0]
    upload = "a" * 32 + ".jpg"
    revision = "b" * 32
    avatar = filename(parent["id"], revision)
    fixtures = ROOT / "testdata/notebook_synthetic"
    originals = {upload: (fixtures / "arbeitsblatt.jpg").read_bytes(),
                 avatar: (fixtures / "hefter.jpg").read_bytes()}
    digests = {name: sha256(value).hexdigest() for name, value in originals.items()}
    assert digests[upload] != digests[avatar]
    with DB.begin() as db:
        db.add(Material(child_id=child_id, title="Künstliches Wiederherstellungsfoto",
                        path=upload, image_digest=digests[upload], synthetic=True))
        db.add(UserAvatar(user_id=parent["id"], revision=revision, image_digest=digests[avatar],
                          updated=int(now()), request_key="synthetic-avatar-proof", request_digest=digests[avatar]))
    monkeypatch.syspath_prepend(str(ROOT / "deploy"))
    rehearsal = importlib.import_module("restore_check")
    # Copy only the artificial household and consent records used by the
    # assertions. The migration itself owns catalog/configuration seed rows.
    fixture_tables = ("families", "users", "memberships", "children", "materials", "user_avatars",
                      "sessions", "push_devices", "push_deliveries")
    snapshot = {}
    with DB() as db:
        for name in fixture_tables:
            table = Base.metadata.tables[name]
            snapshot[name] = list(db.execute(table.select()).mappings())
            assert snapshot[name], f"Missing required synthetic fixture: {name}"
    names = ['old_' + uuid4().hex + '_restore_test', 'new_' + uuid4().hex + '_restore_test']
    admin = create_engine(url, isolation_level='AUTOCOMMIT')
    engines = []
    created = []
    try:
        with admin.connect() as connection:
            for name in names:
                connection.exec_driver_sql(f'CREATE DATABASE "{name}"')
                created.append(name)
        old_url = url.set(database=names[0])
        old = create_engine(old_url)
        engines.append(old)
        config = Config()
        config.set_main_option("script_location", str(ROOT / "backend/migrations"))
        expected_head = ScriptDirectory.from_config(config).get_current_head()
        environment = {**os.environ, "DATABASE_URL": str(old_url), "ENVIRONMENT": "test",
                       "PYTHONPATH": str(ROOT / "backend")}
        # Create the historical schema, not today's metadata stamped as 0046.
        # A newer table in that approximation makes its real migration fail.
        command = [sys.executable, "-m", "alembic", "-c", str(ROOT / "backend/alembic.ini"), "upgrade", "0046"]
        migrated = subprocess.run(command, env=environment, capture_output=True, text=True, timeout=60)
        assert migrated.returncode == 0, migrated.stderr
        historical = MetaData()
        historical.reflect(old)
        with old.begin() as connection:
            assert connection.exec_driver_sql("SELECT version_num FROM alembic_version").scalar_one() == "0046"
            for name, rows in snapshot.items():
                legacy = historical.tables[name]
                connection.execute(legacy.insert(), [
                    {key: value for key, value in row.items() if key in legacy.c} for row in rows
                ])
        old.dispose()
        binaries = Path('/usr/lib/postgresql/16/bin')
        db_args = ['-h', socket, '-p', '55440', '-U', url.username]
        captured = tmp_path / "synthetic-store"
        captured_uploads = captured / "uploads"
        captured_uploads.mkdir(parents=True, mode=0o700)
        (captured / "erasure-ledger.jsonl").touch(mode=0o600)
        (captured / ".erasure-ledger.lock").touch(mode=0o600)
        stray = "c" * 32 + ".jpg"
        for name, value in originals.items():
            (captured_uploads / name).write_bytes(value)
        (captured_uploads / stray).write_bytes((fixtures / "buchseite.jpg").read_bytes())

        writer = importlib.import_module("backup")
        backup_key = tmp_path / "synthetic-archive-key"
        backup_key.write_bytes(os.urandom(32))
        backup_key.chmod(0o600)
        dump_calls = []

        def dump_only_from_isolated_cluster(args, *, stdout, check):
            assert args == ["runuser", "-u", "schulpilot", "--", "pg_dump", "--format=custom", "schulpilot"]
            assert check
            dump_calls.append(True)
            return subprocess.run([str(binaries / 'pg_dump'), *db_args, '--format=custom', names[0]],
                                  stdout=stdout, check=True, timeout=30)

        # Reuse real publication and cryptography, not the production command,
        # credentials, journal, directory or default PostgreSQL connection.
        with monkeypatch.context() as patch:
            patch.setattr(writer, "subprocess", SimpleNamespace(run=dump_only_from_isolated_cluster))
            encrypted = writer.create_backup(tmp_path / "synthetic-origin", captured, backup_key,
                                             require_journal=True)
        assert dump_calls == [True]
        before_digest = sha256(encrypted.read_bytes()).hexdigest()
        copy_dir = tmp_path / "synthetic-copy"
        copy_dir.mkdir(mode=0o700)
        copied = copy_dir / encrypted.name
        with encrypted.open("rb") as source, copied.open("xb") as target:
            shutil.copyfileobj(source, target)
        copied.chmod(0o600)
        assert (copied.stat().st_dev, copied.stat().st_ino) != (encrypted.stat().st_dev, encrypted.stat().st_ino)
        assert sha256(copied.read_bytes()).hexdigest() == before_digest

        bundle = tmp_path / "authenticated-test-copy.tar"
        _, authenticated_digest = rehearsal._decrypt_archive(copied, bundle, sha256(backup_key.read_bytes()).digest())
        assert authenticated_digest == before_digest
        unpacked = tmp_path / "isolated"
        rehearsal.unpack_rehearsal_bundle(bundle, unpacked)
        assert json.loads((unpacked / "erasure-journal-status.json").read_text()) == {"journal": "present"}
        assert (unpacked / "erasure-ledger.jsonl").read_bytes() == b""
        subprocess.run([str(binaries / 'pg_restore'), *db_args, '--exit-on-error', '--no-owner', '--no-acl',
                        '-d', names[1], str(unpacked / "database.dump")], check=True, capture_output=True, timeout=30)
        restored = create_engine(url.set(database=names[1]))
        engines.append(restored)
        key, ledger, uploads = tmp_path / 'key', tmp_path / 'ledger', unpacked / "uploads"
        key.write_text('synthetic-key')
        ledger.write_text('')
        env = {**os.environ, 'ENVIRONMENT': 'test', 'PYTHONPATH': str(ROOT / 'backend'),
               'PGHOST': socket, 'PGPORT': '55440'}
        clean_url = url.set(database=names[1], query={})
        cmd = [sys.executable, str(ROOT / 'scripts/reconcile_restore.py'), '--diagnostic-only', '--database-url', str(clean_url),
               '--ledger', str(ledger), '--master-key-file', str(key), '--uploads', str(uploads),
               '--retention-as-of', str(int(now()))]
        offline = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=30)
        assert offline.returncode != 0
        with restored.connect() as connection:
            assert connection.exec_driver_sql('SELECT version_num FROM alembic_version').scalar_one() == '0046'
            assert connection.exec_driver_sql('SELECT preferences FROM children').scalar_one()['push_consent'] is True
            assert connection.exec_driver_sql('SELECT count(*) FROM push_devices').scalar_one() == 1
        code = rehearsal_code(postgres=True)
        env.update(DATABASE_URL=str(url.set(database=names[1])), SCHULPILOT_RESTORE_RETENTION_AS_OF=str(int(now())),
                   SCHULPILOT_RESTORE_DATABASE=names[1])
        refused = subprocess.run([sys.executable, '-c', code], input='', env={**env, 'SCHULPILOT_RESTORE_DATABASE': names[0]},
                                 capture_output=True, text=True, timeout=45)
        assert refused.returncode != 0 and 'Unexpected rehearsal database connection' in refused.stderr
        with restored.connect() as connection:
            assert connection.exec_driver_sql('SELECT version_num FROM alembic_version').scalar_one() == '0046'
            assert connection.exec_driver_sql('SELECT preferences FROM children').scalar_one()['push_consent'] is True
            assert connection.exec_driver_sql('SELECT count(*) FROM push_devices').scalar_one() == 1
        result = subprocess.run([sys.executable, '-c', code], input='', env=env,
                                capture_output=True, text=True, timeout=45)
        assert result.returncode == 0, result.stderr
        report = json.loads(result.stdout)
        retained = set(report["retained_images"])
        assert retained == {upload, avatar}
        checksums = report["retained_image_digests"]
        assert dict(checksums) == digests
        assert rehearsal.verify_image_digests(uploads, retained, checksums) == 2
        (uploads / upload).write_bytes(originals[avatar])
        (uploads / avatar).write_bytes(originals[upload])
        with pytest.raises(RuntimeError, match="does not match its saved digest"):
            rehearsal.verify_image_digests(uploads, retained, checksums)
        assert (uploads / stray).exists()
        for name, value in originals.items():
            (uploads / name).write_bytes(value)
        assert rehearsal.cleanup_images(uploads, retained, report["paths"]) == (0, 1)
        assert not (uploads / stray).exists()
        assert {name: sha256((uploads / name).read_bytes()).hexdigest() for name in retained} == digests
        with Session(restored) as db:
            restored_child = db.get(Child, child_id)
            assert restored_child.preferences == {'push_consent': False, 'daily_minutes': 35}
            assert restored_child.preferences_revision == 2
            assert list(db.scalars(select(PushDevice))) == []
            assert list(db.scalars(select(PushDelivery))) == []
            assert all(session.revoked for session in db.scalars(select(UserSession)))
            assert db.connection().exec_driver_sql('SELECT version_num FROM alembic_version').scalar_one() == expected_head
        with old.connect() as connection:
            assert connection.exec_driver_sql('SELECT version_num FROM alembic_version').scalar_one() == '0046'
            assert connection.exec_driver_sql('SELECT preferences FROM children').scalar_one()['push_consent'] is True
            assert connection.exec_driver_sql('SELECT count(*) FROM push_devices').scalar_one() == 1
    finally:
        for engine in engines:
            engine.dispose()
        with admin.connect() as connection:
            for name in reversed(created):
                connection.exec_driver_sql(f'DROP DATABASE "{name}"')
        admin.dispose()
