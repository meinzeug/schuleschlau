"""Store bounded pilot grants without extending regular trials."""
import sqlalchemy as sa
from alembic import op

revision = "0074"
down_revision = "0073"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "private_pilot_grants",
        sa.Column("family_id", sa.String(32), sa.ForeignKey("families.id", ondelete="CASCADE"),
                  primary_key=True),
        sa.Column("owner_user_id", sa.String(32), sa.ForeignKey("users.id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("child_id", sa.String(32), sa.ForeignKey("children.id", ondelete="CASCADE"),
                  nullable=False, unique=True),
        sa.Column("starts", sa.Integer(), nullable=False),
        sa.Column("ends", sa.Integer(), nullable=False),
        sa.Column("call_limit", sa.Integer(), nullable=False),
        sa.Column("budget_micros", sa.Integer(), nullable=False),
        sa.Column("decision_digest", sa.String(64), nullable=False),
        sa.Column("stopped_at", sa.Integer()),
        sa.CheckConstraint("starts > 0 AND ends > starts AND ends - starts <= 604800",
                           name="ck_private_pilot_period"),
        sa.CheckConstraint("call_limit > 0 AND budget_micros > 0", name="ck_private_pilot_caps"),
        sa.CheckConstraint("length(decision_digest) = 64", name="ck_private_pilot_decision"),
        sa.CheckConstraint("stopped_at IS NULL OR (stopped_at >= starts AND stopped_at < ends)",
                           name="ck_private_pilot_stop_window"),
    )


def downgrade():
    raise RuntimeError("Private pilot decisions and stops must not be discarded.")
