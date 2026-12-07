"""Same signed-replay check as the deploy preflight, on SQLite and PostgreSQL."""
from schulpilot.db import DB

from deploy.visual_restore_probe import probe


def test_visual_review_signed_erasure_replay_on_isolated_database():
    with DB.begin() as db:
        probe(db, "synthetic-test-key")
