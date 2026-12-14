"""Test the draft schema without introducing data or touching the app database."""
import os
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from uuid import uuid4

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

path = Path(__file__).parents[1] / "migrations/versions/0077_notebook_photo_pair_holds.py"
spec = spec_from_file_location("photo_pair_migration", path)
migration = module_from_spec(spec)
spec.loader.exec_module(migration)

BASE = dict(first_job_id="A", family_id="F", child_id="C", material_id="M",
            material_revision=1, fingerprint="a"*64, first_eur_micros=1_800_000,
            second_eur_micros=1_800_000)


@pytest.fixture
def schema(monkeypatch):
    url = os.environ.get("TEST_DATABASE_URL") or "sqlite://"
    target = sa.engine.make_url(url)
    if target.get_backend_name() == "postgresql":
        assert target.database == "schulpilot_isolated_test" and not target.host
        assert target.query["host"].startswith("/tmp/schulpilot-isolated-pg-")
    else:
        assert url == "sqlite://"
    engine = sa.create_engine(url)
    with engine.begin() as conn:
        if conn.dialect.name == "postgresql":
            assert conn.exec_driver_sql("SELECT current_database(), inet_server_addr()").one() == (
                "schulpilot_isolated_test", None)
            scratch = "photo_pair_" + uuid4().hex
            conn.exec_driver_sql(f"CREATE SCHEMA {scratch}")
            conn.exec_driver_sql(f"SET LOCAL search_path TO {scratch}")
        else:
            conn.exec_driver_sql("PRAGMA foreign_keys=ON")
        conn.exec_driver_sql("CREATE TABLE families (id TEXT PRIMARY KEY)")
        conn.exec_driver_sql("CREATE TABLE children (id TEXT PRIMARY KEY, family_id TEXT NOT NULL "
                             "REFERENCES families (id) ON DELETE CASCADE)")
        conn.exec_driver_sql("CREATE TABLE materials (id TEXT PRIMARY KEY, child_id TEXT NOT NULL "
                             "REFERENCES children (id) ON DELETE CASCADE)")
        conn.exec_driver_sql("INSERT INTO families VALUES ('F'), ('G')")
        conn.exec_driver_sql("INSERT INTO children VALUES ('C','F'), ('D','G')")
        conn.exec_driver_sql("INSERT INTO materials VALUES ('M','C'), ('N','D')")
        monkeypatch.setattr(migration, "op", Operations(MigrationContext.configure(conn)))
        migration.upgrade()
        table = sa.Table(migration.TABLE, sa.MetaData(), autoload_with=conn)
        yield conn, table
    engine.dispose()


@pytest.mark.parametrize("changes", [
    {"child_id": "D", "family_id": "G"}, {"family_id": "G"}, {"material_id": "N"},
    {"first_eur_micros": 1_800_001}, {"first_eur_micros": 0}, {"second_job_id": "A"},
    {"material_revision": 0},
])
def test_bad_provenance_or_budget_is_rejected(schema, changes):
    conn, table = schema
    with pytest.raises(sa.exc.IntegrityError), conn.begin_nested():
        conn.execute(table.insert().values(dict(BASE, **changes)))
    assert conn.scalar(sa.select(sa.func.count()).select_from(table)) == 0


@pytest.mark.parametrize("table_name,row_id", [("materials", "M"), ("children", "C"), ("families", "F")])
def test_deletion_clears_the_hold(schema, table_name, row_id):
    conn, table = schema
    conn.execute(table.insert().values(BASE))
    conn.execute(sa.text(f"DELETE FROM {table_name} WHERE id=:id"), {"id": row_id})
    assert conn.scalar(sa.select(sa.func.count()).select_from(table)) == 0


def test_new_job_cannot_reset_hold_for_same_photo_revision(schema):
    conn, table = schema
    conn.execute(table.insert().values(BASE))
    with pytest.raises(sa.exc.IntegrityError), conn.begin_nested():
        conn.execute(table.insert().values(dict(BASE, first_job_id="B")))
    conn.execute(table.insert().values(dict(BASE, first_job_id="B", material_revision=2)))
    assert conn.scalar(sa.select(sa.func.count()).select_from(table)) == 2


def test_schema_downgrade_only_empty(schema):
    conn, table = schema
    conn.execute(table.insert().values(BASE))
    with pytest.raises(RuntimeError, match="survive rollback"):
        migration.downgrade()
    conn.execute(table.delete())
    migration.downgrade()
    assert not sa.inspect(conn).has_table(migration.TABLE)


def test_runtime_statements_work_on_the_physical_migration(schema):
    from schulpilot.notebook_photo_pair_guard import PhotoScope
    from schulpilot.notebook_photo_pair_ledger import claim_second, hold_pair
    from schulpilot.notebook_photo_pair_quote import Quote

    conn, table = schema
    family, child, material = "a"*32, "b"*32, "c"*32
    first, duplicate, second = "d"*32, "e"*32, "f"*32
    conn.execute(sa.text("INSERT INTO families VALUES (:f)"), {"f": family})
    conn.execute(sa.text("INSERT INTO children VALUES (:c,:f)"), {"c": child, "f": family})
    conn.execute(sa.text("INSERT INTO materials VALUES (:m,:c)"), {"m": material, "c": child})
    scope = PhotoScope(family, child, material, 1, "7"*64)
    quote = Quote("luna", "sol", 1_800_000, 1_800_000, 3, "8"*64)
    assert hold_pair(conn, first, quote, scope)
    assert hold_pair(conn, first, quote, scope)
    # Conflict on a different first job for the same photo revision stops
    # without breaking the caller's transaction.
    assert not hold_pair(conn, duplicate, quote, scope)
    assert claim_second(conn, first, second, quote, scope, settled_first_eur_micros=1000)
    assert conn.scalar(sa.select(table.c.second_job_id)) == second
