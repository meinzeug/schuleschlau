"""Recognize package charges without changing existing photo receipts."""
import sqlalchemy as sa
from alembic import op

revision = "0076"
down_revision = "0075"
branch_labels = None
depends_on = None

TABLE = "private_pilot_calls"
CONSTRAINT = "ck_private_pilot_call_purpose"
PHOTO = "'notebook_first_read', 'notebook_countercheck'"


def _replace(allowed):
    with op.batch_alter_table(TABLE) as batch:
        batch.drop_constraint(CONSTRAINT, type_="check")
        batch.create_check_constraint(CONSTRAINT, f"purpose IN ({allowed})")


def upgrade():
    _replace(PHOTO + ", 'notebook_package'")


def downgrade():
    has_package = op.get_bind().scalar(sa.text(
        "SELECT 1 FROM private_pilot_calls WHERE purpose = 'notebook_package' LIMIT 1"
    ))
    if has_package:
        raise RuntimeError("Private pilot package charges must not be discarded.")
    _replace(PHOTO)
