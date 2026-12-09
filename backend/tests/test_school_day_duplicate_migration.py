"""The upload replay table is additive and retains its replay history."""

import os
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.engine import make_url

SCRIPT = r'''
from alembic import command
from alembic.config import Config
from sqlalchemy import inspect
from schulpilot.db import engine
config = Config('backend/alembic.ini')
command.upgrade(config, '0069')
assert 'material_upload_aliases' not in inspect(engine).get_table_names()
command.upgrade(config, '0070')
inspector = inspect(engine)
assert 'material_upload_aliases' in inspector.get_table_names()
assert {column['name'] for column in inspector.get_columns('material_upload_aliases')} == {
    'child_id', 'upload_key', 'material_id', 'image_digest', 'school_day_id', 'purpose'
}
assert set(inspector.get_pk_constraint('material_upload_aliases')['constrained_columns']) == {'child_id', 'upload_key'}
assert {fk['referred_table'] for fk in inspector.get_foreign_keys('material_upload_aliases')} == {'children', 'materials'}
try:
    command.downgrade(config, '0069')
except RuntimeError as error:
    assert str(error) == 'Published upload replay keys require a forward correction.'
else:
    raise AssertionError('Upload replay history must not be silently discarded')
with engine.connect() as connection:
    assert connection.exec_driver_sql('select version_num from alembic_version').scalar_one() == '0070'
print('upload alias migration passed')
'''


def test_upload_alias_upgrade_and_guarded_downgrade(tmp_path):
    original = os.environ.get("TEST_DATABASE_URL")
    schema = "upload_alias_migration_" + uuid4().hex
    if original:
        from schulpilot.db import engine

        with engine.begin() as connection:
            connection.execute(text('CREATE SCHEMA "' + schema + '"'))
        url = make_url(original).update_query_dict({"options": "-csearch_path=" + schema}).render_as_string(
            hide_password=False)
    else:
        url = "sqlite:///" + str(tmp_path / "upload-alias.sqlite")
    root = Path(__file__).resolve().parents[2]
    pythonpath = os.pathsep.join(filter(None, (str(root / "backend"), os.environ.get("PYTHONPATH"))))
    environment = {**os.environ, "DATABASE_URL": url, "DATA_DIR": str(tmp_path / "data"),
                   "TEST_DATABASE_URL": "", "PYTHONPATH": pythonpath}
    try:
        run = subprocess.run([sys.executable, "-c", SCRIPT], cwd=root, env=environment,
                             capture_output=True, text=True, timeout=180)
        assert run.returncode == 0, run.stdout + run.stderr
        assert "upload alias migration passed" in run.stdout
    finally:
        if original:
            with engine.begin() as connection:
                connection.execute(text('DROP SCHEMA "' + schema + '" CASCADE'))
