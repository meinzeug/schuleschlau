"""Read-only preflight for recovery to code that cannot enforce pair holds."""
from sqlalchemy import cast, func, inspect, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.exc import SQLAlchemyError

from .db import Job
from .notebook_photo_pair_ledger import holds
from .notebook_photo_pair_reservation import PAIR_ADMISSION


def require_legacy_recovery_safe(conn, *, writers_stopped, automatic_intake_disabled):
    """Call under the deploy fence; leave the schema and records intact."""
    if writers_stopped is not True or automatic_intake_disabled is not True:
        raise RuntimeError("Legacy recovery requires stopped writers and disabled automatic photo intake.")
    try:
        # Even terminal jobs or holds remain a reason to require marker-aware
        # binaries. Old retry and cleanup code has no obligation to honor them.
        if inspect(conn).has_table(holds.name) and conn.execute(
            select(holds.c.first_job_id).limit(1)
        ).first() is not None:
            raise RuntimeError("Photo pair holds require a marker-aware recovery release.")
        if conn.dialect.name == "sqlite":
            marked = func.json_type(Job.payload, f'$.{PAIR_ADMISSION}').is_not(None)
        elif conn.dialect.name == "postgresql":
            marked = cast(Job.payload, JSONB).has_key(PAIR_ADMISSION)
        else:
            raise RuntimeError("Legacy photo recovery could not be verified.")
        if conn.execute(select(Job.id).where(marked).limit(1)).first() is not None:
            raise RuntimeError("Photo pair markers require a marker-aware recovery release.")
    except SQLAlchemyError:
        raise RuntimeError("Legacy photo recovery could not be verified.") from None


def main():
    from .config import runtime_settings
    from .db import DB, engine

    if engine.dialect.name != "postgresql":
        raise RuntimeError("Deployment photo recovery requires PostgreSQL.")
    with DB.begin() as db:
        conn = db.connection()
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        conn.exec_driver_sql("SET LOCAL statement_timeout = '4s'")
        require_legacy_recovery_safe(
            conn, writers_stopped=True,
            automatic_intake_disabled=runtime_settings(db, fresh=True).material_review_mode == "manual",
        )


if __name__ == "__main__":
    try:
        main()
    except Exception:
        # CLI output is deliberately generic; the underlying exception may
        # describe an encrypted settings row or the database URL.
        raise SystemExit("Cannot safely activate an older photo recovery release.") from None
