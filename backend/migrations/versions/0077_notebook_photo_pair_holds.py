"""Draft: provenance and lifecycle for a two-reading notebook cost hold."""
import sqlalchemy as sa
from alembic import op

revision = "0077"
down_revision = "0076"
branch_labels = None
depends_on = None

TABLE = "notebook_photo_pair_holds"
CHILD_SCOPE = "ux_children_id_family_photo_pair"
MATERIAL_SCOPE = "ux_materials_id_child_photo_pair"


def upgrade():
    op.create_index(CHILD_SCOPE, "children", ["id", "family_id"], unique=True)
    op.create_index(MATERIAL_SCOPE, "materials", ["id", "child_id"], unique=True)
    op.create_table(
        TABLE,
        # Keep job IDs only as opaque attempt identifiers. Job retention does
        # not release/reopen the entitlement for this photo revision.
        sa.Column("first_job_id", sa.String(32), primary_key=True),
        sa.Column("second_job_id", sa.String(32), unique=True),
        sa.Column("family_id", sa.String(32), nullable=False),
        sa.Column("child_id", sa.String(32), nullable=False),
        sa.Column("material_id", sa.String(32), nullable=False),
        sa.Column("material_revision", sa.Integer(), nullable=False),
        sa.Column("fingerprint", sa.String(64), nullable=False),
        sa.Column("first_eur_micros", sa.Integer(), nullable=False),
        sa.Column("second_eur_micros", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["child_id", "family_id"], ["children.id", "children.family_id"],
                                ondelete="CASCADE", name="fk_photo_pair_child_family"),
        sa.ForeignKeyConstraint(["material_id", "child_id"], ["materials.id", "materials.child_id"],
                                ondelete="CASCADE", name="fk_photo_pair_material_child"),
        sa.UniqueConstraint("material_id", "material_revision", name="uq_photo_pair_material_revision"),
        sa.CheckConstraint("material_revision > 0 AND length(fingerprint) = 64",
                           name="ck_photo_pair_source"),
        sa.CheckConstraint("first_eur_micros BETWEEN 1 AND 3600000 AND "
                           "second_eur_micros BETWEEN 1 AND 3600000 AND "
                           "first_eur_micros + second_eur_micros <= 3600000",
                           name="ck_photo_pair_eur_micros"),
        sa.CheckConstraint("second_job_id IS NULL OR second_job_id <> first_job_id",
                           name="ck_photo_pair_distinct_jobs"),
    )
    op.create_index("ix_photo_pair_child_family", TABLE, ["child_id", "family_id"])


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT 1 FROM notebook_photo_pair_holds LIMIT 1")) is not None:
        raise RuntimeError("Existing notebook pair holds must survive rollback.")
    op.drop_table(TABLE)
    op.drop_index(MATERIAL_SCOPE, table_name="materials")
    op.drop_index(CHILD_SCOPE, table_name="children")
