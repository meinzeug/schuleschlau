"""Exercise the recovery gate on synthetic records; no provider or live database."""
import pytest
import sqlalchemy as sa
from schulpilot.notebook_photo_pair_ledger import holds, metadata
from schulpilot.notebook_photo_pair_recovery import require_legacy_recovery_safe
from schulpilot.notebook_photo_pair_reservation import PAIR_ADMISSION


def check(conn, **changes):
    return require_legacy_recovery_safe(
        conn, **({"writers_stopped": True, "automatic_intake_disabled": True} | changes)
    )


@pytest.fixture
def isolated_conn():
    with sa.create_engine("sqlite://").begin() as conn:
        conn.exec_driver_sql("CREATE TABLE jobs (id TEXT PRIMARY KEY, payload JSON NOT NULL)")
        yield conn


@pytest.mark.parametrize("changes", [{"writers_stopped": False}, {"automatic_intake_disabled": False}])
def test_unfenced_recovery_fails_closed(isolated_conn, changes):
    with pytest.raises(RuntimeError, match="stopped writers and disabled"):
        check(isolated_conn, **changes)


def test_empty_legacy_and_migrated_schemas_are_both_readable(isolated_conn):
    check(isolated_conn)
    metadata.create_all(isolated_conn)
    check(isolated_conn)
    assert isolated_conn.scalar(sa.select(sa.func.count()).select_from(holds)) == 0


@pytest.mark.parametrize("marker_value", ["true", "null"])
def test_marker_is_not_safe_without_the_hold_table(isolated_conn, marker_value):
    isolated_conn.execute(sa.text("INSERT INTO jobs VALUES (:id, :payload)"), {
        "id": "test", "payload": '{"' + PAIR_ADMISSION + '": ' + marker_value + '}',
    })
    with pytest.raises(RuntimeError, match="pair markers"):
        check(isolated_conn)
    assert isolated_conn.exec_driver_sql("SELECT count(*) FROM jobs").scalar() == 1


def test_hold_is_not_safe_without_the_original_job(isolated_conn):
    metadata.create_all(isolated_conn)
    isolated_conn.execute(holds.insert().values(
        first_job_id="A", family_id="F", child_id="C", material_id="M",
        material_revision=1, fingerprint="a"*64, first_eur_micros=1_800_000,
        second_eur_micros=1_800_000,
    ))
    with pytest.raises(RuntimeError, match="pair holds"):
        check(isolated_conn)
    assert isolated_conn.scalar(sa.select(sa.func.count()).select_from(holds)) == 1


def test_missing_jobs_are_not_mistaken_for_quiescent_recovery(isolated_conn):
    isolated_conn.exec_driver_sql("DROP TABLE jobs")
    with pytest.raises(RuntimeError, match="could not be verified"):
        check(isolated_conn)
