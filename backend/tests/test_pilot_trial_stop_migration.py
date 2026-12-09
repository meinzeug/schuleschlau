"""Actual additive 0072 -> 0075 on an isolated database."""
import os
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.engine import make_url

SCRIPT = r"""
from alembic import command
from alembic.config import Config
from sqlalchemy import inspect, select, text
from schulpilot.db import Child, DB, Family, FamilyTrial, PilotTrialStop, PrivatePilotCall, PrivatePilotGrant, User, engine
from schulpilot.pilot_trial_access import VERSION

config = Config("backend/alembic.ini")
command.upgrade(config, "0072")
with DB.begin() as db:
    db.add(Family(id="a"*32, name="Synthetic", commerce_required=True))
    db.flush()
    db.add(FamilyTrial(family_id="a"*32, starts=101, ends=2592101,
                       call_limit=8, budget_micros=1000, child_limit=1, version=VERSION))
command.upgrade(config, "0073")
command.upgrade(config, "0073")
with DB.begin() as db:
    [trial] = db.scalars(select(FamilyTrial))
    assert trial.starts == 101 and trial.ends == 2592101 and trial.call_limit == 8
    assert list(db.scalars(select(PilotTrialStop))) == []
    db.add(PilotTrialStop(family_id=trial.family_id, trial_starts=101, stopped_at=102))
with engine.begin() as db:
    assert db.scalar(text("select version_num from alembic_version")) == "0073"
    assert db.scalar(text("select stopped_at from pilot_trial_stops")) == 102
    [fk] = inspect(db).get_foreign_keys("pilot_trial_stops")
    assert fk["referred_table"] == "family_trials" and fk["options"]["ondelete"] == "CASCADE"
    db.execute(text("delete from family_trials"))
    assert db.scalar(text("select count(*) from pilot_trial_stops")) == 0
command.upgrade(config, "0074")
command.upgrade(config, "0074")
with engine.begin() as db:
    assert db.scalar(text("select version_num from alembic_version")) == "0074"
    assert db.scalar(text("select count(*) from private_pilot_grants")) == 0
    assert {fk["referred_table"]: fk["options"]["ondelete"]
            for fk in inspect(db).get_foreign_keys("private_pilot_grants")} == {
                "families": "CASCADE", "users": "CASCADE", "children": "CASCADE",
            }
    assert db.scalar(text("select count(*) from families where id=:family"), {"family": "a"*32}) == 1
command.upgrade(config, "0075")
command.upgrade(config, "0075")
with engine.begin() as db:
    assert db.scalar(text("select version_num from alembic_version")) == "0075"
    assert db.scalar(text("select count(*) from private_pilot_calls")) == 0
    [fk] = inspect(db).get_foreign_keys("private_pilot_calls")
    assert fk["referred_table"] == "private_pilot_grants" and fk["options"]["ondelete"] == "CASCADE"
    [index] = inspect(db).get_indexes("private_pilot_calls")
    assert index["column_names"] == ["family_id"]
    assert db.scalar(text("select count(*) from families where id=:family"), {"family": "a"*32}) == 1

with DB.begin() as db:
    db.add_all([
        User(id="b"*32, username="synthetic-owner", display_name="Synthetic owner", password_hash="not-a-login", role="parent"),
        User(id="c"*32, username="synthetic-child", display_name="Synthetic child", password_hash="not-a-login", role="child"),
    ])
    db.flush()
    db.add(Child(id="d"*32, family_id="a"*32, user_id="c"*32, grade=6))
    db.flush()
    db.add(PrivatePilotGrant(family_id="a"*32, owner_user_id="b"*32, child_id="d"*32,
                             starts=101, ends=201, call_limit=1, budget_micros=100, decision_digest="0"*64))
    db.flush()
    db.add(PrivatePilotCall(job_id="e"*32, family_id="a"*32, purpose="notebook_first_read",
                            charged_micros=50, claimed_at=102))
try:
    command.downgrade(config, "0074")
except RuntimeError as error:
    assert str(error) == "Private pilot dispatch charges must not be discarded."
else:
    raise AssertionError("The charged pilot attempt must survive a downgrade attempt")
with DB.begin() as db:
    assert db.scalar(text("select version_num from alembic_version")) == "0075"
    call = db.get(PrivatePilotCall, "e"*32)
    assert (call.family_id, call.purpose, call.charged_micros, call.claimed_at) == (
        "a"*32, "notebook_first_read", 50, 102,
    )


"""


def test_private_pilot_migrations_preserve_existing_records_and_cascade(tmp_path):
    original = os.environ.get("TEST_DATABASE_URL")
    schema = "pilot_stop_migration_" + uuid4().hex
    if original:
        from schulpilot.db import engine

        with engine.begin() as connection:
            connection.execute(text(f'CREATE SCHEMA "{schema}"'))
        url = make_url(original).update_query_dict(
            {"options": "-csearch_path=" + schema}).render_as_string(hide_password=False)
    else:
        url = "sqlite:///" + str(tmp_path / "pilot.sqlite")
    root = Path(__file__).resolve().parents[2]
    env = {**os.environ, "DATABASE_URL": url, "DATA_DIR": str(tmp_path / "data"), "TEST_DATABASE_URL": "",
           "PYTHONPATH": str(root / "backend")}
    try:
        job = subprocess.run([sys.executable, "-c", SCRIPT], cwd=root, env=env,
                             capture_output=True, text=True, timeout=180)
        assert job.returncode == 0, job.stdout + job.stderr
    finally:
        if original:
            with engine.begin() as connection:
                connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
