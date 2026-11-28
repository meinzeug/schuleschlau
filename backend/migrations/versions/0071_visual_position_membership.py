"""Bind parent positions to the explicit family membership that created them."""
import sqlalchemy as sa
from alembic import op

revision = "0071"
down_revision = "0070"
branch_labels = depends_on = None


def upgrade():
    # A historical parent position cannot safely be assigned to the current
    # membership: a revoke and reinvite may already have occurred. Keep NULL
    # and hide it until an explicit new save; existing child positions remain.
    with op.batch_alter_table("unit_visual_positions") as batch:
        batch.add_column(sa.Column("membership_id", sa.String(32), nullable=True))
        batch.create_foreign_key("fk_visual_position_membership", "memberships", ["membership_id"], ["id"],
                                 ondelete="SET NULL")
    op.create_index("ix_unit_visual_positions_membership_id", "unit_visual_positions", ["membership_id"])


def downgrade():
    raise RuntimeError("Position membership bindings require a forward correction.")
