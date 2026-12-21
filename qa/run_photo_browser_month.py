#!/usr/bin/env python3
"""Exercise the synthetic school month in local Flutter Web with a fresh SQLite DB."""

import argparse
import hashlib
import json
import os
import subprocess
import sys
from datetime import date, timedelta
from pathlib import Path
from xml.etree import ElementTree

from run_notebook_local_browser import ROOT, browser_scratch, shutil_node, validate_browser_scratch

CASE = "test_month_of_child_photo_rounds_in_mobile_chrome"


def read_days(scratch):
    cases = list(ElementTree.parse(scratch / "results.xml").getroot().iter("testcase"))
    if (len(cases) != 1 or cases[0].get("name") != CASE
            or any(cases[0].find(k) is not None for k in ("skipped", "failure", "error"))):
        raise ValueError("The mobile browser month did not complete successfully")
    [path] = (scratch / "pytest").rglob("browser-month.json")
    days = json.loads(path.read_text())
    span = (date(2026, 9, 1) + timedelta(days=n) for n in range(44))
    expected = [d.isoformat() for d in span if d.weekday() < 5 and d not in (date(2026, 9, 11), date(2026, 9, 21))]
    if len(days) != 30 or [d["day"] for d in days] != expected:
        raise ValueError("Expected 30 distinct days in order")
    for number, day in enumerate(days, 1):
        if (day["subject"] != ("Geographie" if number % 2 else "Geschichte")
                or day["revision"] != 2 or day["planned_parts"] != 1
                or type(day["followup"]) is not bool
                or day["first_assisted"] is not (number % 2 == 0)
                or day["second_outcome"] != ("uncertain" if number % 5 == 0 else "correct")):
            raise ValueError("Unexpected subject, assistance or result")
        last = ["coach", None, "unknown"] if number == 7 else ["coach", 0, "reported"]
        if day["jobs"] != [["extract", 17, "reported"]] * 2 + [["package", 23, "reported"], last]:
            raise ValueError("Missing or unexpected synthetic worker receipt")
    return days


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--web-dir", required=True, type=Path)
    parser.add_argument("--scratch-root", type=Path)
    args = parser.parse_args()
    web = args.web_dir.resolve(strict=True)
    if not (web / "main.dart.js").is_file():
        parser.error("Expected a Flutter Web build")
    with browser_scratch(args.scratch_root) as scratch:
        validate_browser_scratch(scratch)
        env = {
            "PATH": str(Path(shutil_node()).parent) + os.pathsep + os.defpath,
            "LANG": "C.UTF-8", "TMPDIR": str(scratch), "WEB_DIR": str(web),
            "SYNTHETIC_PHOTO_MONTH": "1", "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
            "PYTHONPATH": str(ROOT / "backend"),
        }
        subprocess.run([
            sys.executable, "-u", "-m", "pytest", "-q", "-s", "--tb=line",
            "backend/tests/test_photo_month_browser.py::" + CASE,
            "--basetemp", str(scratch / "pytest"), "--junitxml", str(scratch / "results.xml"),
        ], check=True, cwd=ROOT, env=env)
        print(json.dumps({
            "transport": "simulated", "viewport": [390, 900],
            "web_sha256": hashlib.sha256((web / "main.dart.js").read_bytes()).hexdigest(),
            "days": read_days(scratch),
        }))


if __name__ == "__main__":
    main()
