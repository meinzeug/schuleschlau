#!/usr/bin/env python3
"""Run the synthetic notebook and learning journeys in a local pytest sandbox."""

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_environment(web_dir, scratch, path):
    """An allowlist excludes inherited DB/provider/credential settings."""
    return {
        "PATH": path,
        "LANG": "C.UTF-8",
        "TMPDIR": str(scratch),
        "WEB_DIR": str(web_dir),
        "NOTEBOOK_LOCAL_BROWSER": "1",
        "PHOTO_BROWSER_SIMULATED_REVIEW": "1",
        "PHOTO_BROWSER_MIXED_READY": "1",
        "PHOTO_BROWSER_MIXED_SOLVE": "1",
        "PHOTO_BROWSER_STALE_SOURCE": "1",
        "RECALL_MOBILE_BROWSER": "1",
        "BIOLOGY_STUDY_BROWSER": "1",
        "PHYSICS_CIRCUIT_ENTRY_BROWSER": "1",
        "PARENT_PREFS_CAS_BROWSER": "1",
        "NOTIFICATION_LOCAL_BROWSER": "1",
        "SCHULBUDDY_LOCAL_BROWSER": "1",
        "PARENT_MULTICHILD_BROWSER": "1",
        "PARENT_MULTICHILD_PDF_BROWSER": "1",
        "AUTH_LOCAL_BROWSER": "1",
        "PYTHONPATH": str(ROOT / "backend"),
        "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
    }


def validate_browser_scratch(scratch: Path) -> None:
    # Linux sockaddr_un.sun_path has 108 bytes including the trailing NUL.
    # Chromium creates this socket inside TMPDIR before loading any test page.
    socket_path = scratch.resolve() / "com.google.Chrome.XXXXXX" / "SingletonSocket"
    if len(os.fsencode(socket_path)) >= 108:
        raise ValueError("Chromium socket path is too long; use a shorter --scratch-root")


@contextmanager
def browser_scratch(parent, keep_failed=False):
    scratch = Path(tempfile.mkdtemp(prefix="notebook-browser-", dir=parent))
    try:
        yield scratch
    except BaseException:
        if keep_failed:
            print(f"Retained local synthetic diagnostics: {scratch}", file=sys.stderr)
        else:
            shutil.rmtree(scratch)
        raise
    else:
        shutil.rmtree(scratch)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--web-dir", required=True, type=Path, help="Locally built Flutter web release directory")
    parser.add_argument("--scratch-root", type=Path, help="Optional parent for disposable test directory")
    parser.add_argument("--keep-failed", action="store_true",
                        help="Keep artificial test screenshots, temporary data and JUnit on failure only")
    args = parser.parse_args()
    web_dir = args.web_dir.resolve(strict=True)
    if not (web_dir / "main.dart.js").is_file():
        parser.error("web directory needs a local main.dart.js")
    with browser_scratch(args.scratch_root, args.keep_failed) as scratch:
        try:
            validate_browser_scratch(Path(scratch))
        except ValueError as exc:
            parser.error(str(exc))
        subprocess.run(
            [
                sys.executable, "-m", "pytest", "-v",
                "backend/tests/test_notebook_local_browser.py",
                "backend/tests/test_auto_round_service_loop.py::test_worker_prepared_round_is_ready_in_real_child_browser",
                "backend/tests/test_seven_day_browser.py",
                "backend/tests/test_photo_logout_resume.py::test_child_explicitly_resumes_after_logout_in_browser",
                "backend/tests/test_recall_mobile_browser.py",
                "backend/tests/test_biology_study_browser.py",
                "backend/tests/test_physics_circuit_entry_browser.py",
                "backend/tests/test_preferences_browser_cas.py",
                "backend/tests/test_notification_cross_device_browser.py",
                "backend/tests/test_schulbuddy_local_browser.py",
                "backend/tests/test_photo_local_browser.py",
                "backend/tests/test_photo_mixed_answer_browser.py",
                "backend/tests/test_homework_clarify_local_browser.py",
                "backend/tests/test_parent_multichild_acceptance.py",
                "backend/tests/test_auth_local_browser.py",
                "--tb=short", "-ra", "--junitxml", str(Path(scratch) / "browser-results.xml"),
            ],
            cwd=ROOT,
            env=test_environment(web_dir, Path(scratch), str(Path(shutil_node()).parent) + ":" + os.defpath),
            check=True,
        )
        check_results(Path(scratch) / "browser-results.xml")


def check_results(path):
    """Refuse a successful process that omitted or skipped a required journey."""
    from xml.etree import ElementTree

    required = {
        ("test_notebook_local_browser", "test_notebook_local_browser"),
        ("test_notebook_local_browser", "test_notebook_browser_rejects_external_database_before_import"),
        ("test_notebook_local_browser", "test_automatic_notebook_round_becomes_openable_in_child_browser"),
        ("test_notebook_local_browser", "test_auto_notebook_failure_opens_source_without_retry_in_child_browser"),
        ("test_notebook_local_browser", "test_two_automatically_prepared_school_stages_in_child_browser"),
        ("test_notebook_local_browser", "test_automatically_prepared_school_stage_answer_survives_reload"),
        ("test_auto_round_service_loop", "test_worker_prepared_round_is_ready_in_real_child_browser"),
        ("test_seven_day_browser", "test_seven_days_with_one_parent_setup_in_flutter_web"),
        ("test_photo_logout_resume", "test_child_explicitly_resumes_after_logout_in_browser[before-countercheck]"),
        ("test_photo_logout_resume", "test_child_explicitly_resumes_after_logout_in_browser[before-package]"),
        ("test_recall_mobile_browser", "test_synthetic_recall_journey_across_web_widths"),
        ("test_recall_mobile_browser", "test_recall_browser_rejects_external_database_before_import"),
        ("test_biology_study_browser", "test_longer_photosynthesis_retry_and_reopen_at_390px"),
        ("test_biology_study_browser", "test_automatic_photosynthesis_retry_and_reopen_at_390px"),
        ("test_biology_study_browser", "test_photosynthesis_transfer_answer_reopens_at_390px"),
        ("test_physics_circuit_entry_browser", "test_local_circuit_pack_reveals_lamp_only_after_correct_answer"),
        ("test_physics_circuit_entry_browser", "test_automatic_circuit_round_opens_without_starting_at_390px"),
        ("test_preferences_browser_cas", "test_real_browser_preferences_cas"),
        ("test_preferences_browser_cas", "test_browser_cas_refuses_external_test_database_before_import"),
        ("test_notification_cross_device_browser", "test_browser_cross_device_notice_reads_and_round_link"),
        ("test_notification_cross_device_browser", "test_notification_browser_rejects_external_database_before_import"),
        ("test_schulbuddy_local_browser", "test_schulbuddy_source_and_saved_reply_in_mobile_browser"),
        ("test_schulbuddy_local_browser", "test_schulbuddy_browser_rejects_external_database_before_import"),
        ("test_photo_local_browser", "test_photo_picker_and_crop_in_mobile_browser"),
        ("test_photo_local_browser", "test_distinct_drawn_notebook_pages_remain_distinct"),
        ("test_photo_local_browser", "test_browser_photo_submission_queues_its_exact_school_day"),
        ("test_photo_local_browser", "test_notebook_browser_file_picker_uses_real_worker_loop"),
        ("test_photo_local_browser", "test_private_photo_grant_opens_one_round_and_keeps_first_feedback"),
        ("test_photo_local_browser", "test_browser_photo_retains_parent_review_after_simulated_extraction"),
        ("test_photo_local_browser", "test_child_notebook_add_photo_reaches_review_on_its_school_day"),
        ("test_photo_local_browser", "test_child_notebook_transport_error_offers_photo_entry[existing-day]"),
        ("test_photo_local_browser", "test_child_notebook_transport_error_offers_photo_entry[new-day]"),
        ("test_photo_local_browser", "test_parent_browser_review_keeps_examples_out_of_homework"),
        ("test_photo_local_browser", "test_browser_stale_source_waits_for_explicit_retry"),
        ("test_photo_local_browser", "test_browser_confirmed_mixed_photo_becomes_ready_without_start"),
        ("test_photo_local_browser", "test_child_browser_double_reads_photo_and_reopens_mixed_answer_without_parent"),
        ("test_photo_local_browser", "test_double_checked_photo_practices_five_tasks_with_minimal_text_transport"),
        ("test_photo_local_browser", "test_child_returns_after_closing_browser_during_photo_preparation"),
        ("test_photo_local_browser", "test_child_browser_keeps_failed_countercheck_safe_and_offers_new_photo"),
        ("test_photo_local_browser", "test_child_browser_uses_bounded_photo_pair"),
        ("test_photo_local_browser", "test_child_browser_rejects_changed_bounded_reservation_after_second_read"),
        ("test_photo_mixed_answer_browser", "test_browser_mixed_notation_value_feedback_and_saved_graphic"),
        ("test_homework_clarify_local_browser", "test_child_clarifies_homework_and_reopens_saved_task_in_mobile_browser"),
        ("test_parent_multichild_acceptance", "test_parent_reads_multiple_children_facts_without_creating_learning_or_provider_calls"),
        ("test_parent_multichild_acceptance", "test_parent_multichild_local_flutter_browser"),
        ("test_parent_multichild_acceptance", "test_parent_multichild_pdf_local_flutter_browser"),
        ("test_parent_multichild_acceptance", "test_browser_harness_rejects_external_test_database_before_import"),
        ("test_auth_local_browser", "test_cold_start_links_and_logout_in_two_web_sizes"),
        ("test_auth_local_browser", "test_auth_browser_rejects_external_database_before_import"),
    }
    root = ElementTree.parse(path).getroot()
    seen = set()
    for case in root.iter("testcase"):
        key = (case.get("classname", "").split(".")[-1], case.get("name"))
        if key not in required or key in seen or any(case.find(tag) is not None for tag in ("skipped", "failure", "error")):
            raise RuntimeError(f"Incomplete or unexpected browser test result: {key}")
        seen.add(key)
    if seen != required:
        raise RuntimeError(f"Missing browser test results: {sorted(required - seen)}")


def shutil_node():
    node = shutil.which("node")
    if not node:
        raise RuntimeError("Node.js 20+ is required for Playwright")
    return node


if __name__ == "__main__":
    main()
