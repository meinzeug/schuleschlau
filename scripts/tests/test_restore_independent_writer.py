"""Reproduce the difference between stopped units and a drained test database."""
import os
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

import psycopg
import pytest
from sqlalchemy.engine import make_url

from deploy.activation_health import require_stopped_writers

DATABASE = "schulpilot_isolated_test"


def observe(connection_parameters):
    # Gather only counts and the configuration bit, never query text or IDs.
    # This is deliberately a snapshot, not an activation or fencing decision.
    with psycopg.connect(**connection_parameters) as connection:
        connection.execute("SET TRANSACTION READ ONLY")
        connection.execute("SET LOCAL statement_timeout = '2s'")
        return connection.execute("""
            SELECT count(*),
                   count(*) FILTER (WHERE xact_start IS NOT NULL AND backend_xid IS NOT NULL),
                   (SELECT count(*) FROM pg_prepared_xacts WHERE database = current_database()),
                   current_setting('max_prepared_transactions')::int > 0
            FROM pg_stat_activity
            WHERE datname = current_database() AND backend_type = 'client backend'
              AND pid <> pg_backend_pid()
        """).fetchone()


@pytest.fixture
def parameters(monkeypatch):
    url_string = os.environ.get("TEST_DATABASE_URL")
    if not url_string:
        pytest.skip("Requires the isolated PostgreSQL runner")
    url = make_url(url_string)
    socket = Path(url.query.get("host", ""))
    if (url.drivername != "postgresql+psycopg" or url.database != DATABASE
            or url.host or url.port or url.password or not url.username
            or set(url.query) != {"host", "port"} or url.query["port"] != "55440"
            or not socket.is_relative_to("/dev/shm") or socket.name != "socket"
            or not socket.parent.name.startswith("schulpilot-isolated-pg-")
            or socket != socket.resolve()):
        pytest.fail("Refusing a non-isolated PostgreSQL endpoint")
    for name in tuple(os.environ):
        if name.startswith("PG"):
            monkeypatch.delenv(name)
    parameters = dict(host=str(socket), port=55440, dbname=DATABASE,
                      user=url.username, connect_timeout=3,
                      passfile=str(socket.parent / "no-password-file"))
    with psycopg.connect(**parameters) as control:
        assert control.execute(
            "SELECT current_database(), inet_server_addr(), current_setting('data_directory')"
        ).fetchone() == (DATABASE, None, str(socket.parent / "database"))
    return parameters


def test_stopped_units_do_not_hide_an_independent_postgres_writer(parameters):
    initial = observe(parameters)
    assert initial[:3] == (0, 0, 0)
    prepared_enabled = initial[3]

    # The release's current service check sees precisely its two inactive
    # fixture units, and does not ask PostgreSQL about a separate connection.
    stopped = ("LoadState=loaded\nActiveState=inactive\nSubState=dead\nMainPID=0\n"
               "ControlPID=0\nControlGroup=\nJob=\n")
    stdout = "\n".join(f"Id=schulpilot-{role}.service\n{stopped}" for role in ("api", "worker"))

    def fake_systemd(*_args, **_kwargs):
        return SimpleNamespace(stdout=stdout)

    with psycopg.connect(**parameters) as control:
        control.execute("CREATE TABLE restore_writer_fixture (value integer)")
    try:
        with psycopg.connect(**parameters) as independent:
            assert observe(parameters) == (1, 0, 0, prepared_enabled)
            independent.execute("INSERT INTO restore_writer_fixture VALUES (1)")
            require_stopped_writers(run=fake_systemd)
            assert observe(parameters) == (1, 1, 0, prepared_enabled)
            independent.rollback()
            assert observe(parameters) == (1, 0, 0, prepared_enabled)
        assert observe(parameters) == (0, 0, 0, prepared_enabled)
        with psycopg.connect(**parameters) as control:
            assert control.execute("SELECT count(*) FROM restore_writer_fixture").fetchone() == (0,)
    finally:
        with psycopg.connect(**parameters) as cleanup:
            cleanup.execute("DROP TABLE restore_writer_fixture")

def test_detached_prepared_writer_is_not_counted_as_a_connected_session(parameters):
    assert observe(parameters) == (0, 0, 0, True), "Enable prepared transactions only in this test cluster"
    with psycopg.connect(**parameters) as control:
        control.execute("CREATE TABLE restore_prepared_fixture (value integer)")
    xid = psycopg.Xid(42, "restore-test-global", "fixture-branch")
    prepared = False
    try:
        with closing(psycopg.connect(**parameters)) as writer:
            writer.tpc_begin(xid)
            writer.execute("INSERT INTO restore_prepared_fixture VALUES (1)")
            assert observe(parameters) == (1, 1, 0, True)
            writer.tpc_prepare()
            prepared = True
        assert observe(parameters) == (0, 0, 1, True)
        with psycopg.connect(**parameters) as control:
            assert control.execute("SELECT count(*) FROM restore_prepared_fixture").fetchone() == (0,)
    finally:
        if prepared:
            with closing(psycopg.connect(**parameters)) as resolver:
                resolver.tpc_rollback(xid)
        with psycopg.connect(**parameters) as cleanup:
            assert cleanup.execute("SELECT count(*) FROM restore_prepared_fixture").fetchone() == (0,)
            cleanup.execute("DROP TABLE restore_prepared_fixture")
    assert observe(parameters) == (0, 0, 0, True)


def test_disabling_login_leaves_existing_writer_until_connection_drains(parameters):
    # A reversible database admission gate is not proof of complete drain.
    # Run only with the verified loopback cluster and a synthetic role.
    with psycopg.connect(**parameters) as control:
        control.execute("CREATE ROLE restore_admission_fixture LOGIN")
        control.execute("CREATE TABLE restore_admission_fixture (value integer)")
        control.execute("GRANT INSERT ON TABLE restore_admission_fixture TO restore_admission_fixture")
    writer_parameters = {**parameters, "user": "restore_admission_fixture"}
    try:
        assert observe(parameters)[:3] == (0, 0, 0)
        with closing(psycopg.connect(**writer_parameters)) as existing:
            with psycopg.connect(**parameters) as control:
                control.execute("ALTER ROLE restore_admission_fixture NOLOGIN")
            with pytest.raises(psycopg.OperationalError, match="not permitted to log in"):
                psycopg.connect(**writer_parameters)
            # Even without a new login and with no earlier transaction, the
            # old socket can still begin a new write. Closing rolls it back.
            existing.execute("INSERT INTO restore_admission_fixture VALUES (1)")
            assert observe(parameters)[:3] == (1, 1, 0)
        assert observe(parameters)[:3] == (0, 0, 0)
        with psycopg.connect(**parameters) as control:
            assert control.execute("SELECT count(*) FROM restore_admission_fixture").fetchone() == (0,)
            control.execute("ALTER ROLE restore_admission_fixture LOGIN")
        with psycopg.connect(**writer_parameters) as reopened:
            assert reopened.execute("SELECT current_user").fetchone() == ("restore_admission_fixture",)
    finally:
        with psycopg.connect(**parameters) as cleanup:
            cleanup.execute("DROP TABLE restore_admission_fixture")
            cleanup.execute("DROP ROLE restore_admission_fixture")
