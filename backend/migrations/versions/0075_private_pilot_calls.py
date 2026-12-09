"""Keep capped dispatch attempts separate from normal usage."""
import sqlalchemy as sa
from alembic import op

revision = "0075"
down_revision = "0074"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "private_pilot_calls",
        sa.Column("job_id", sa.String(32), primary_key=True),
        sa.Column("family_id", sa.String(32), sa.ForeignKey("private_pilot_grants.family_id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("purpose", sa.String(32), nullable=False),
        sa.Column("charged_micros", sa.Integer(), nullable=False),
        sa.Column("claimed_at", sa.Integer(), nullable=False),
        sa.CheckConstraint("charged_micros > 0 AND claimed_at > 0", name="ck_private_pilot_call_charge"),
        sa.CheckConstraint("purpose IN ('notebook_first_read', 'notebook_countercheck')",
                           name="ck_private_pilot_call_purpose"),
    )
    op.create_index("ix_private_pilot_calls_family_id", "private_pilot_calls", ["family_id"])


def downgrade():
    raise RuntimeError("Private pilot dispatch charges must not be discarded.")
