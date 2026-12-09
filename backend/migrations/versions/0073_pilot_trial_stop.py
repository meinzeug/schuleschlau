"""Preserve the early stop of a narrowly scoped, private family pilot."""
import sqlalchemy as sa
from alembic import op

revision = "0073"
down_revision = "0072"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "pilot_trial_stops",
        sa.Column("family_id", sa.String(32), sa.ForeignKey("family_trials.family_id", ondelete="CASCADE"),
                  primary_key=True),
        sa.Column("trial_starts", sa.Integer(), nullable=False),
        sa.Column("stopped_at", sa.Integer(), nullable=False),
        sa.CheckConstraint("stopped_at >= trial_starts", name="ck_pilot_stop_after_start"),
    )


def downgrade():
    raise RuntimeError("The record of a pilot stop must not be discarded.")
