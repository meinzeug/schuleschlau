"""The opt-in notebook runner must not inherit provider or database settings."""

import importlib.util
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree

path = Path(__file__).with_name("run_notebook_local_browser.py")
spec = importlib.util.spec_from_file_location("notebook_local_runner", path)
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)


class LocalRunnerSafety(unittest.TestCase):
    def test_environment_is_allowlisted_and_points_to_fresh_scratch(self):
        with patch.dict(
            "os.environ",
            {
                "TEST_DATABASE_URL": "must-not-cross",
                "OPENROUTER_API_KEY": "must-not-cross",
                "CODEX_SOCKET": "must-not-cross",
            },
            clear=False,
        ):
            env = runner.test_environment(Path("/local/web"), Path("/local/scratch"), "/local/node:/bin")
        self.assertNotIn("TEST_DATABASE_URL", env)
        self.assertNotIn("OPENROUTER_API_KEY", env)
        self.assertNotIn("CODEX_SOCKET", env)
        self.assertEqual(env["TMPDIR"], "/local/scratch")
        self.assertEqual(env["NOTEBOOK_LOCAL_BROWSER"], "1")
        self.assertEqual(env["PHOTO_BROWSER_SIMULATED_REVIEW"], "1")
        self.assertEqual(env["PHOTO_BROWSER_MIXED_READY"], "1")
        self.assertEqual(env["PHOTO_BROWSER_MIXED_SOLVE"], "1")
        self.assertEqual(env["PHOTO_BROWSER_STALE_SOURCE"], "1")
        self.assertEqual(env["RECALL_MOBILE_BROWSER"], "1")
        self.assertEqual(env["BIOLOGY_STUDY_BROWSER"], "1")
        self.assertEqual(env["PHYSICS_CIRCUIT_ENTRY_BROWSER"], "1")
        self.assertEqual(env["PARENT_PREFS_CAS_BROWSER"], "1")
        self.assertEqual(env["NOTIFICATION_LOCAL_BROWSER"], "1")
        self.assertEqual(env["SCHULBUDDY_LOCAL_BROWSER"], "1")
        self.assertEqual(env["PARENT_MULTICHILD_BROWSER"], "1")
        self.assertEqual(env["PARENT_MULTICHILD_PDF_BROWSER"], "1")
        self.assertEqual(env["AUTH_LOCAL_BROWSER"], "1")
        self.assertEqual(env["PYTEST_DISABLE_PLUGIN_AUTOLOAD"], "1")

    def test_default_and_success_cleanup_and_failure_retention_are_independent(self):
        for keep, fail in ((False, False), (False, True), (True, False), (True, True)):
            with self.subTest(keep=keep, fail=fail), tempfile.TemporaryDirectory() as parent:
                # A sibling directory is not owned by this invocation.
                existing = Path(parent) / "existing"
                existing.mkdir()
                if fail:
                    with self.assertRaisesRegex(RuntimeError, "synthetic failure"):
                        with runner.browser_scratch(parent, keep) as scratch:
                            (scratch / "browser-results.xml").write_text("<testsuites/>")
                            raise RuntimeError("synthetic failure")
                else:
                    with runner.browser_scratch(parent, keep) as scratch:
                        (scratch / "browser-results.xml").write_text("<testsuites/>")
                self.assertEqual((scratch / "browser-results.xml").is_file(), fail and keep)
                self.assertEqual(scratch.is_dir(), fail and keep)
                self.assertTrue(existing.is_dir())

    def test_chromium_socket_preflight_counts_bytes_and_rejects_long_scratch(self):
        runner.validate_browser_scratch(Path("/tmp/sg/test"))
        for component in ("a" * 75, "ä" * 40):
            with self.subTest(component=component):
                with self.assertRaisesRegex(ValueError, "shorter --scratch-root"):
                    runner.validate_browser_scratch(Path("/tmp") / component)

    def test_workflow_runs_browser_contract_against_fresh_web_build(self):
        workflow = (path.parents[1] / ".github/workflows/checks.yml").read_text()
        build = workflow.index("flutter build web --release --no-pub --no-web-resources-cdn --csp")
        install = workflow.index("npm ci --ignore-scripts --no-audit --no-fund", build)
        contract = workflow.index("python -m unittest discover -s qa -p test_run_notebook_local_browser.py", install)
        run = workflow.index("python qa/run_notebook_local_browser.py --web-dir app/build/web --parallel", contract)
        self.assertLess(build, install)
        self.assertLess(install, contract)
        self.assertLess(contract, run)

    def test_runner_selects_and_validates_actual_worker_browser_case(self):
        with tempfile.TemporaryDirectory() as parent:
            web = Path(parent)
            (web / "main.dart.js").touch()
            with (
                patch("sys.argv", [str(path), "--web-dir", parent, "--scratch-root", parent]),
                patch.object(runner, "shutil_node", return_value="/local/node"),
                patch.object(runner.subprocess, "run") as run,
                patch.object(runner, "check_results") as validate,
            ):
                runner.main()
        run.assert_called_once()
        validate.assert_called_once()
        command = run.call_args.args[0]
        self.assertIn(
            "backend/tests/test_auto_round_service_loop.py::test_worker_prepared_round_is_ready_in_real_child_browser",
            command,
        )
        self.assertIn("backend/tests/test_seven_day_browser.py", command)
        self.assertIn("backend/tests/test_math_photo_browser.py", command)
        self.assertIn(
            "backend/tests/test_photo_logout_resume.py::test_child_explicitly_resumes_after_logout_in_browser",
            command,
        )
        self.assertNotIn("backend/tests/test_photo_logout_resume.py", command)
        self.assertNotIn("backend/tests/test_auto_round_service_loop.py", command)
        self.assertEqual(run.call_args.kwargs["env"]["NOTEBOOK_LOCAL_BROWSER"], "1")
        self.assertEqual(str(validate.call_args.args[0]), command[command.index("--junitxml") + 1])

    def test_parallel_runs_have_separate_storage_and_both_must_succeed(self):
        for fail in (False, True):
            with self.subTest(fail=fail), tempfile.TemporaryDirectory() as parent:
                (Path(parent) / "main.dart.js").touch()
                started = threading.Barrier(2, timeout=5)
                commands = {}

                def process(command, *, cwd, env, check):
                    root = Path(env["TMPDIR"])
                    self.assertTrue(root.is_dir() and check)
                    self.assertNotIn("TEST_DATABASE_URL", env)
                    self.assertEqual(root / "browser-results.xml", Path(command[-1]))
                    self.assertIn("no:cacheprovider", command)
                    commands[root] = tuple(value for value in command if value.startswith("backend/tests/"))
                    started.wait()
                    if fail and root.name == "0":
                        raise subprocess.CalledProcessError(1, command)
                    self.assertTrue(root.is_dir())

                with (
                    patch("sys.argv", [str(path), "--web-dir", parent, "--scratch-root", parent, "--parallel"]),
                    patch.object(runner, "shutil_node", return_value="/local/node"),
                    patch.object(runner.subprocess, "run", side_effect=process),
                    patch.object(runner, "check_results") as validate,
                ):
                    if fail:
                        with self.assertRaises(subprocess.CalledProcessError):
                            runner.main()
                        validate.assert_not_called()
                    else:
                        runner.main()
                        validate.assert_called_once_with(*(root / "browser-results.xml" for root in sorted(commands)))
                self.assertEqual(tuple(commands[root] for root in sorted(commands)), runner.GROUPS)
                self.assertFalse(set(runner.GROUPS[0]) & set(runner.GROUPS[1]))
                self.assertFalse(any(root.exists() for root in commands))

    def test_required_results_are_present_passed_and_unique(self):
        worker_browser = ("test_auto_round_service_loop", "test_worker_prepared_round_is_ready_in_real_child_browser")
        week = ("test_seven_day_browser", "test_seven_days_with_one_parent_setup_in_flutter_web")
        resume_check = ("test_photo_logout_resume", "test_child_explicitly_resumes_after_logout_in_browser[before-countercheck]")
        resume_package = ("test_photo_logout_resume", "test_child_explicitly_resumes_after_logout_in_browser[before-package]")
        cases = (
            worker_browser,
            ("test_notebook_local_browser", "test_notebook_local_browser"),
            ("test_notebook_local_browser", "test_notebook_browser_rejects_external_database_before_import"),
            ("test_notebook_local_browser", "test_automatic_notebook_round_becomes_openable_in_child_browser"),
            ("test_notebook_local_browser", "test_auto_notebook_failure_opens_source_without_retry_in_child_browser"),
            ("test_notebook_local_browser", "test_two_automatically_prepared_school_stages_in_child_browser"),
            ("test_notebook_local_browser", "test_automatically_prepared_school_stage_answer_survives_reload"),
            week,
            ("test_math_photo_browser", "test_two_math_photos_prepare_both_rounds_in_flutter_web"),
            resume_check,
            resume_package,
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
        )
        with tempfile.TemporaryDirectory() as scratch:
            reports = [Path(scratch) / f"{n}.xml" for n in range(2)]
            parts = [ElementTree.Element("testsuite") for _ in reports]
            first = {Path(test.split("::")[0]).stem for test in runner.GROUPS[0]}
            for module, name in cases:
                ElementTree.SubElement(parts[0 if module in first else 1], "testcase", classname=module, name=name)
            for block, report in zip(parts, reports, strict=True):
                ElementTree.ElementTree(block).write(report)
            runner.check_results(*reports)
            with self.assertRaises(RuntimeError):
                runner.check_results(*reversed(reports))
            with self.assertRaises(RuntimeError):
                runner.check_results(reports[0], reports[0])
            parts[1].append(parts[0][0])
            ElementTree.ElementTree(parts[1]).write(reports[1])
            with self.assertRaises(RuntimeError):
                runner.check_results(*reports)
            parts[1].remove(parts[0][0])
            ElementTree.SubElement(parts[1][0], "skipped")
            ElementTree.ElementTree(parts[1]).write(reports[1])
            with self.assertRaises(RuntimeError):
                runner.check_results(*reports)

        automatic = ("test_notebook_local_browser", "test_automatic_notebook_round_becomes_openable_in_child_browser")
        stopped = ("test_notebook_local_browser", "test_auto_notebook_failure_opens_source_without_retry_in_child_browser")
        biology = ("test_biology_study_browser", "test_longer_photosynthesis_retry_and_reopen_at_390px")
        biology_auto = ("test_biology_study_browser", "test_automatic_photosynthesis_retry_and_reopen_at_390px")
        transfer = ("test_biology_study_browser", "test_photosynthesis_transfer_answer_reopens_at_390px")
        circuit = ("test_physics_circuit_entry_browser", "test_local_circuit_pack_reveals_lamp_only_after_correct_answer")
        circuit_auto = ("test_physics_circuit_entry_browser", "test_automatic_circuit_round_opens_without_starting_at_390px")
        distinct_photo = ("test_photo_local_browser", "test_distinct_drawn_notebook_pages_remain_distinct")
        photo_prepare = ("test_photo_local_browser", "test_browser_photo_submission_queues_its_exact_school_day")
        photo_worker = ("test_photo_local_browser", "test_notebook_browser_file_picker_uses_real_worker_loop")
        private_pilot = ("test_photo_local_browser", "test_private_photo_grant_opens_one_round_and_keeps_first_feedback")
        photo_review = ("test_photo_local_browser", "test_browser_photo_retains_parent_review_after_simulated_extraction")
        notebook_photo_entry = ("test_photo_local_browser", "test_child_notebook_add_photo_reaches_review_on_its_school_day")
        recovery = ("test_photo_local_browser", "test_child_notebook_transport_error_offers_photo_entry[new-day]")
        parent_photo_review = ("test_photo_local_browser", "test_parent_browser_review_keeps_examples_out_of_homework")
        photo_mixed_solve = ("test_photo_mixed_answer_browser", "test_browser_mixed_notation_value_feedback_and_saved_graphic")
        photo_double = ("test_photo_local_browser", "test_child_browser_double_reads_photo_and_reopens_mixed_answer_without_parent")
        photo_minimal_intro = ("test_photo_local_browser", "test_double_checked_photo_practices_five_tasks_with_minimal_text_transport")
        photo_double_failure = ("test_photo_local_browser", "test_child_browser_keeps_failed_countercheck_safe_and_offers_new_photo")
        photo_mixed = ("test_photo_local_browser", "test_browser_confirmed_mixed_photo_becomes_ready_without_start")
        bounded_photo = ("test_photo_local_browser", "test_child_browser_uses_bounded_photo_pair")
        changed_reservation = ("test_photo_local_browser", "test_child_browser_rejects_changed_bounded_reservation_after_second_read")
        with tempfile.TemporaryDirectory() as scratch:
            path = Path(scratch) / "results.xml"
            for defect in (None, "missing_resume_check", "skipped_resume_package", "missing_week", "skipped_week", "missing", "missing_automatic", "missing_stopped", "skipped_stopped", "missing_private_pilot", "skipped_private_pilot", "missing_worker_browser", "skipped_worker_browser", "missing_biology", "missing_biology_auto", "missing_transfer", "skipped_transfer", "missing_circuit", "missing_circuit_auto", "missing_distinct_photo", "skipped_distinct_photo", "missing_photo_prepare", "missing_photo_worker", "skipped_photo_prepare", "skipped_photo_worker", "missing_photo_review", "skipped_photo_review", "missing_notebook_photo_entry", "skipped_notebook_photo_entry", "missing_recovery", "skipped_recovery", "missing_parent_photo_review", "skipped_parent_photo_review", "missing_photo_mixed", "skipped_photo_mixed", "missing_photo_mixed_solve", "skipped_photo_mixed_solve", "missing_photo_double", "skipped_photo_double", "missing_photo_minimal_intro", "skipped_photo_minimal_intro", "missing_bounded_photo", "missing_changed_reservation", "missing_photo_double_failure", "skipped_photo_double_failure", "duplicate", "skipped", "failure", "error", "unexpected"):
                with self.subTest(defect=defect):
                    root = ElementTree.Element("testsuites")
                    suite = ElementTree.SubElement(root, "testsuite")
                    selected = cases[:-1] if defect == "missing" else cases
                    for group, name in selected:
                        if (defect == "missing_week" and (group, name) == week
                                or defect == "missing_resume_check" and (group, name) == resume_check
                                or defect == "missing_automatic" and (group, name) == automatic
                                or defect == "missing_stopped" and (group, name) == stopped
                                or defect == "missing_worker_browser" and (group, name) == worker_browser
                                or defect == "missing_biology" and (group, name) == biology
                                or defect == "missing_biology_auto" and (group, name) == biology_auto
                                or defect == "missing_transfer" and (group, name) == transfer
                                or defect == "missing_circuit" and (group, name) == circuit
                                or defect == "missing_circuit_auto" and (group, name) == circuit_auto
                                or defect == "missing_distinct_photo" and (group, name) == distinct_photo
                                or defect == "missing_photo_prepare" and (group, name) == photo_prepare
                                or defect == "missing_photo_worker" and (group, name) == photo_worker
                                or defect == "missing_private_pilot" and (group, name) == private_pilot
                                or defect == "missing_photo_review" and (group, name) == photo_review
                                or defect == "missing_notebook_photo_entry" and (group, name) == notebook_photo_entry
                                or defect == "missing_recovery" and (group, name) == recovery
                                or defect == "missing_parent_photo_review" and (group, name) == parent_photo_review
                                or defect == "missing_photo_mixed" and (group, name) == photo_mixed
                                or defect == "missing_bounded_photo" and (group, name) == bounded_photo
                                or defect == "missing_changed_reservation" and (group, name) == changed_reservation
                                or defect == "missing_photo_double" and (group, name) == photo_double
                                or defect == "missing_photo_minimal_intro" and (group, name) == photo_minimal_intro
                                or defect == "missing_photo_double_failure" and (group, name) == photo_double_failure
                                or defect == "missing_photo_mixed_solve" and (group, name) == photo_mixed_solve):
                            continue
                        case = ElementTree.SubElement(suite, "testcase", classname=group, name=name)
                        if (defect == "skipped_transfer" and (group, name) == transfer
                                or defect == "skipped_week" and (group, name) == week
                                or defect == "skipped_resume_package" and (group, name) == resume_package
                                or defect == "skipped_worker_browser" and (group, name) == worker_browser
                                or defect == "skipped_stopped" and (group, name) == stopped
                                or defect == "skipped_distinct_photo" and (group, name) == distinct_photo
                                or defect == "skipped_photo_prepare" and (group, name) == photo_prepare
                                or defect == "skipped_photo_worker" and (group, name) == photo_worker
                                or defect == "skipped_private_pilot" and (group, name) == private_pilot
                                or defect == "skipped_photo_review" and (group, name) == photo_review
                                or defect == "skipped_notebook_photo_entry" and (group, name) == notebook_photo_entry
                                or defect == "skipped_recovery" and (group, name) == recovery
                                or defect == "skipped_parent_photo_review" and (group, name) == parent_photo_review
                                or defect == "skipped_photo_mixed" and (group, name) == photo_mixed
                                or defect == "skipped_photo_double" and (group, name) == photo_double
                                or defect == "skipped_photo_minimal_intro" and (group, name) == photo_minimal_intro
                                or defect == "skipped_photo_double_failure" and (group, name) == photo_double_failure
                                or defect == "skipped_photo_mixed_solve" and (group, name) == photo_mixed_solve):
                            ElementTree.SubElement(case, "skipped")
                    if defect in ("skipped", "failure", "error"):
                        ElementTree.SubElement(case, defect)
                    if defect == "duplicate":
                        ElementTree.SubElement(suite, "testcase", classname=cases[0][0], name=cases[0][1])
                    if defect == "unexpected":
                        ElementTree.SubElement(suite, "testcase", classname="other", name="unexpected")
                    ElementTree.ElementTree(root).write(path)
                    if defect is None:
                        runner.check_results(path)
                    else:
                        with self.assertRaises(RuntimeError):
                            runner.check_results(path)


if __name__ == "__main__":
    unittest.main()
