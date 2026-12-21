"""Refuse incomplete browser evidence and explicit database targets."""

import json
import os
import subprocess
import sys
from datetime import date, timedelta
from pathlib import Path

import pytest
from run_photo_browser_month import CASE, ROOT, read_days


def test_photo_month_rejects_external_database_before_application_import():
    probe = subprocess.run(
        [sys.executable, "-c", "import conftest"],
        env={"PATH": os.defpath, "PYTHONPATH": str(ROOT / "backend/tests"),
             "SYNTHETIC_PHOTO_MONTH": "1", "TEST_DATABASE_URL": "not-a-database"},
        capture_output=True, timeout=15,
    )
    assert probe.returncode and b"automatically isolated SQLite database" in probe.stderr


@pytest.mark.parametrize("damage", ["skip", "day", "gap", "plan", "revision", "task", "unknown", "help", "outcome"])
def test_month_needs_all_receipts(tmp_path: Path, damage):
    report = tmp_path / "results.xml"
    report.write_text(f'<testsuite><testcase name="{CASE}"/></testsuite>')
    directory = tmp_path / "pytest"
    directory.mkdir()
    dates = [date(2026, 9, 1) + timedelta(days=n) for n in range(44)]
    days = [
        {"day": d.isoformat(), "revision": 2, "planned_parts": 1, "followup": True,
         "subject": "Geographie" if n % 2 else "Geschichte",
         "first_assisted": n % 2 == 0, "second_outcome": "uncertain" if n % 5 == 0 else "correct",
         "jobs": [["extract", 17, "reported"], ["extract", 17, "reported"], ["package", 23, "reported"],
                  ["coach", None, "unknown"] if n == 7 else ["coach", 0, "reported"]]}
        for n, d in enumerate([d for d in dates if d.weekday() < 5 and d.isoformat() not in ("2026-09-11", "2026-09-21")], 1)
    ]
    path = directory / "browser-month.json"
    path.write_text(json.dumps(days))
    assert read_days(tmp_path) == days
    if damage == "skip":
        report.write_text(f'<testsuite><testcase name="{CASE}"><skipped/></testcase></testsuite>')
    elif damage == "day":
        days[-1]["day"] = days[-2]["day"]
    elif damage == "gap":
        days[8]["day"] = "2026-09-11"
    elif damage == "plan":
        days[-1]["planned_parts"] = 2
    elif damage == "revision":
        days[0]["revision"] = 1
    elif damage == "task":
        days[0]["jobs"].pop()
    elif damage == "unknown":
        days[6]["jobs"][-1] = ["coach", 0, "reported"]
    elif damage == "help":
        days[1]["first_assisted"] = False
    else:
        days[4]["second_outcome"] = "correct"
    path.write_text(json.dumps(days))
    with pytest.raises(ValueError):
        read_days(tmp_path)
