"""Exercise legacy-position migration on SQLite and isolated PostgreSQL schemas."""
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
from sqlalchemy import inspect, text
from schulpilot.db import DB, Child, Family, LearningUnit, Membership, User, engine

config = Config('backend/alembic.ini')
command.upgrade(config, '0070')
with DB.begin() as db:
    parent = User(id='a'*32, username='parent-synthetic', display_name='Parent', role='parent', password_hash='x')
    kid = User(id='b'*32, username='kid-synthetic', display_name='Child', role='child', password_hash='x')
    family = Family(id='c'*32, name='Synthetic')
    db.add_all([parent, kid, family]); db.flush()
    child = Child(id='d'*32, family_id=family.id, user_id=kid.id, grade=6)
    db.add(child); db.flush()
    db.add(Membership(id='e'*32, family_id=family.id, user_id=parent.id, permission='owner'))
    unit = LearningUnit(id='f'*32, child_id=child.id, subject='Synthetic', topic='Synthetic',
                        explanation='Synthetic', questions=[], provider='synthetic')
    db.add(unit); db.flush()
    for user in (parent, kid):
        db.execute(text('insert into unit_visual_positions (unit_id,user_id,source_signature,revision,position,updated) '
                        'values (:unit,:user,:sig,1,:position,1)'),
                   {'unit':unit.id,'user':user.id,'sig':'a'*64,'position':'{}'})
command.upgrade(config, '0071')
command.upgrade(config, '0071')
with engine.connect() as db:
    positions = db.execute(text('select user_id,membership_id from unit_visual_positions order by user_id')).all()
    assert positions == [('a'*32, None), ('b'*32, None)]
    assert db.execute(text('select version_num from alembic_version')).scalar_one() == '0071'
assert any(fk['referred_table']=='memberships' and fk['options'].get('ondelete','').upper()=='SET NULL'
           for fk in inspect(engine).get_foreign_keys('unit_visual_positions'))
assert 'ix_unit_visual_positions_membership_id' in {index['name'] for index in inspect(engine).get_indexes('unit_visual_positions')}
print('visual membership migration passed')
'''


def test_legacy_positions_remain_unbound_after_upgrade(tmp_path):
    original = os.environ.get('TEST_DATABASE_URL')
    schema = 'visual_membership_migration_' + uuid4().hex
    if original:
        from schulpilot.db import engine

        with engine.begin() as connection:
            connection.execute(text('CREATE SCHEMA "' + schema + '"'))
        url = make_url(original).update_query_dict({'options': '-csearch_path=' + schema}).render_as_string(hide_password=False)
    else:
        url = 'sqlite:///' + str(tmp_path / 'visual-membership.sqlite')
    root = Path(__file__).resolve().parents[2]
    env = {**os.environ, 'DATABASE_URL': url, 'DATA_DIR': str(tmp_path / 'data'), 'TEST_DATABASE_URL': '',
           'PYTHONPATH': os.pathsep.join(filter(None, (str(root / 'backend'), os.environ.get('PYTHONPATH'))))}
    try:
        run = subprocess.run([sys.executable, '-c', SCRIPT], cwd=root, env=env, capture_output=True, text=True, timeout=180)
        assert run.returncode == 0, run.stdout + run.stderr
        assert 'visual membership migration passed' in run.stdout
    finally:
        if original:
            with engine.begin() as connection:
                connection.execute(text('DROP SCHEMA "' + schema + '" CASCADE'))
