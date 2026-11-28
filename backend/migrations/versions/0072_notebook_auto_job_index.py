"""Index automatic notebook intents by their bound job."""
from alembic import op

revision = "0072"
down_revision = "0071"
branch_labels = depends_on = None


def upgrade():
    op.create_index("ix_notebook_auto_job_id", "notebook_auto_intents", ["job_id"])


def downgrade():
    raise RuntimeError("Notebook intent lookup requires a forward correction.")
