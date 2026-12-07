"""Read the production rehearsal program without importing host utilities."""

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def rehearsal_code(*, postgres):
    tree = ast.parse((ROOT / "deploy/restore_check.py").read_text())
    names = ("REHEARSAL_DB_GUARD", "REHEARSAL_RECONCILE_CODE")
    blocks = {
        node.targets[0].id: ast.literal_eval(node.value)
        for node in tree.body
        if isinstance(node, ast.Assign) and len(node.targets) == 1
        and isinstance(node.targets[0], ast.Name) and node.targets[0].id in names
    }
    # SQLite checks only the transaction body; the real scheduled program
    # always requires a PostgreSQL connection.
    return "".join(blocks[name] for name in (names if postgres else names[1:]))
