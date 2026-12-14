"""Transactional pair-hold statements; no automatic enablement or provider I/O."""
from sqlalchemy import CheckConstraint, Column, Integer, MetaData, String, Table, UniqueConstraint, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from .model_routing import PRIVATE_NOTEBOOK_MAX_EUR_MICROS
from .notebook_photo_pair_guard import fits_second_read, hold_fingerprint

# Statement metadata only. Migration 0077 owns physical FKs and lifecycle constraints.
metadata = MetaData()
holds = Table(
    "notebook_photo_pair_holds", metadata,
    Column("first_job_id", String(32), primary_key=True),
    Column("family_id", String(32), nullable=False),
    Column("child_id", String(32), nullable=False),
    Column("material_id", String(32), nullable=False),
    Column("material_revision", Integer, nullable=False),
    Column("fingerprint", String(64), nullable=False),
    Column("first_eur_micros", Integer, nullable=False),
    Column("second_eur_micros", Integer, nullable=False),
    Column("second_job_id", String(32), unique=True),
    UniqueConstraint("material_id", "material_revision", name="uq_photo_pair_material_revision"),
    CheckConstraint("first_eur_micros > 0 AND second_eur_micros > 0"),
    CheckConstraint(f"first_eur_micros + second_eur_micros <= {PRIVATE_NOTEBOOK_MAX_EUR_MICROS}"),
)


def valid_id(value):
    return isinstance(value, str) and len(value) == 32 and all(c in "0123456789abcdef" for c in value)


def hold_pair(conn, first_job_id, quote, scope):
    """Insert once in the surrounding reservation transaction; no commit."""
    fingerprint = hold_fingerprint(quote, scope)
    if fingerprint is None or not valid_id(first_job_id):
        return False
    insert = {"sqlite": sqlite_insert, "postgresql": pg_insert}.get(conn.dialect.name)
    if insert is None:
        return False
    conn.execute(
        insert(holds).values(
            first_job_id=first_job_id, fingerprint=fingerprint,
            family_id=scope.family_id, child_id=scope.child_id,
            material_id=scope.material_id, material_revision=scope.material_revision,
            first_eur_micros=quote.first_eur_micros, second_eur_micros=quote.second_eur_micros,
        ).on_conflict_do_nothing()
    )
    stored = conn.scalar(select(holds.c.fingerprint).where(
        holds.c.first_job_id == first_job_id,
        holds.c.family_id == scope.family_id,
        holds.c.child_id == scope.child_id,
        holds.c.material_id == scope.material_id,
        holds.c.material_revision == scope.material_revision,
    ))
    return stored == fingerprint


def claim_second(conn, first_job_id, second_job_id, quote, scope, *, settled_first_eur_micros):
    """Claim the second reservation once. Pass only independently verified settlement."""
    if not valid_id(first_job_id) or not valid_id(second_job_id) or first_job_id == second_job_id:
        return False
    fingerprint = hold_fingerprint(quote, scope)
    if not fits_second_read(quote, scope, fingerprint, settled_first_eur_micros=settled_first_eur_micros):
        return False
    result = conn.execute(update(holds).where(
        holds.c.first_job_id == first_job_id,
        holds.c.fingerprint == fingerprint,
        holds.c.family_id == scope.family_id,
        holds.c.child_id == scope.child_id,
        holds.c.material_id == scope.material_id,
        holds.c.material_revision == scope.material_revision,
        holds.c.first_eur_micros == quote.first_eur_micros,
        holds.c.second_eur_micros == quote.second_eur_micros,
        holds.c.second_job_id.is_(None),
    ).values(second_job_id=second_job_id))
    return result.rowcount == 1
