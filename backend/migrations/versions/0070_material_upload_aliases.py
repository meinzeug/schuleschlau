"""Retain replay keys for exact repeated school-day photo uploads."""
import sqlalchemy as sa
from alembic import op

revision = "0070"
down_revision = "0069"
branch_labels = depends_on = None


def upgrade():
    op.create_table(
        "material_upload_aliases",
        sa.Column("child_id", sa.String(32), sa.ForeignKey("children.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("upload_key", sa.String(80), primary_key=True),
        sa.Column("material_id", sa.String(32), sa.ForeignKey("materials.id", ondelete="CASCADE"), nullable=False),
        sa.Column("image_digest", sa.String(64), nullable=False),
        sa.Column("school_day_id", sa.String(32), nullable=False),
        sa.Column("purpose", sa.String(16), nullable=False),
    )
    op.create_index("ix_material_upload_aliases_material_id", "material_upload_aliases", ["material_id"])


def downgrade():
    raise RuntimeError("Published upload replay keys require a forward correction.")
