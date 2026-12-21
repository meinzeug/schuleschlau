"""The concurrency gate cannot pass on skipped or incomplete reports."""

import importlib.util
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

path = Path(__file__).resolve().parents[1] / "check_postgres_ci_results.py"
spec = importlib.util.spec_from_file_location("postgres_ci_results", path)
check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check)


class PostgresCiResultsTest(unittest.TestCase):
    def test_first_install_requires_its_exact_successful_case(self):
        with tempfile.TemporaryDirectory() as directory:
            report = Path(directory) / "first-install.xml"
            good = ('<testcase classname="scripts.tests.test_first_install_guard" '
                    'name="test_fresh_database_and_systemd_states_on_disposable_cluster" />')
            report.write_text(f"<testsuites><testsuite>{good}</testsuite></testsuites>")
            self.assertEqual(check.verify_first_install(report), 1)
            for bad in ("", good + good, good.replace("disposable_cluster", "other"),
                        good.replace(" />", "><skipped /></testcase>"),
                        good.replace(" />", "><failure /></testcase>")):
                with self.subTest(case=bad), self.assertRaises(ValueError):
                    report.write_text(f"<testsuites><testsuite>{bad}</testsuite></testsuites>")
                    check.verify_first_install(report)

    def test_restore_evidence_requires_all_exact_successful_cases(self):
        with tempfile.TemporaryDirectory() as directory:
            report = Path(directory) / "erasure-audit.xml"
            audit = ('<testcase classname="scripts.tests.test_audit_erasure_journal" '
                     'name="test_real_postgres_read_only_comparison" />')
            writer = ('<testcase classname="scripts.tests.test_restore_independent_writer" '
                      'name="test_stopped_units_do_not_hide_an_independent_postgres_writer" />')
            prepared = ('<testcase classname="scripts.tests.test_restore_independent_writer" '
                        'name="test_detached_prepared_writer_is_not_counted_as_a_connected_session" />')
            admission = ('<testcase classname="scripts.tests.test_restore_independent_writer" '
                         'name="test_disabling_login_leaves_existing_writer_until_connection_drains" />')
            good = audit + writer + prepared + admission
            report.write_text(f"<testsuites><testsuite>{good}</testsuite></testsuites>")
            self.assertEqual(check.verify_erasure_audit(report), 4)
            for bad in ("", *(good.replace(case, "") for case in (audit, writer, prepared, admission)),
                        audit + writer + writer,
                        good.replace("read_only", "sqlite"),
                        good.replace("scripts.tests", "wrong.module"),
                        *(audit + writer + admission + prepared.replace(" />", f"><{tag} /></testcase>")
                          for tag in ("skipped", "failure", "error"))):
                with self.subTest(case=bad), self.assertRaises(ValueError):
                    report.write_text(f"<testsuites><testsuite>{bad}</testsuite></testsuites>")
                    check.verify_erasure_audit(report)

    def test_worker_restart_is_explicitly_required(self):
        self.assertIn(
            ("backend.tests.test_package_worker_process_restart",
             "test_real_worker_kill_preserves_parts_and_requires_explicit_retry"),
            check.REQUIRED_LIFECYCLE_TESTS,
        )
        self.assertIn(
            ("backend.tests.test_photo_worker_process_restart",
             "test_photo_worker_shutdown_resumes_from_each_saved_step"),
            check.REQUIRED_LIFECYCLE_TESTS,
        )
        for stage in ("first", "countercheck"):
            self.assertIn(
                ("backend.tests.test_photo_worker_process_restart",
                 f"test_photo_worker_kill_excludes_page_without_retry[{stage}]"),
                check.REQUIRED_LIFECYCLE_TESTS,
            )

    def test_photo_logout_cases_are_explicitly_required(self):
        for stage in ("before-countercheck", "before-package"):
            self.assertIn(
                ("backend.tests.test_photo_logout_resume",
                 f"test_logout_needs_current_access_and_one_explicit_submission[{stage}]"),
                check.REQUIRED_LIFECYCLE_TESTS,
            )

    def test_late_evidence_cases_are_explicitly_required(self):
        for event in ("answer", "hint", "explanation"):
            self.assertIn(
                ("backend.tests.test_automatic_evidence_guard",
                 f"test_new_evidence_before_dispatch_never_sends_an_obsolete_stage[{event}]"),
                check.REQUIRED_LIFECYCLE_TESTS,
            )

    def test_stage_dispatch_cases_are_explicitly_required(self):
        for mode in ("manual", "automatic"):
            for change in ("logout", "family", "source", "access", "provider", "stop", "consent"):
                self.assertIn(
                    ("backend.tests.test_study_authority", f"test_revalidate_after_stage_payload_assembly[{change}-{mode}]"),
                    check.REQUIRED_LIFECYCLE_TESTS,
                )
        self.assertIn(
            ("backend.tests.test_auto_stage_worker_interruption", "test_reaped_automatic_stage_stops_before_transport"),
            check.REQUIRED_LIFECYCLE_TESTS,
        )

    def test_push_refresh_revocations_are_required(self):
        names = {name for module, name in check.REQUIRED_LIFECYCLE_TESTS
                 if module == "backend.tests.test_push_refresh"}
        self.assertIn("test_parent_delivery_authority_after_refresh[revoked]", names)
        self.assertIn("test_child_round_delivery_after_refresh[consent]", names)
        self.assertIn("test_expired_synthetic_validation_is_not_submitted", names)
        self.assertIn("test_incoming_call_after_refresh[binding]", names)

    def test_account_assertion_cases_are_explicitly_required(self):
        expected = {
            ("backend.tests.test_expected_account_guard", name)
            for name in (
                "test_mismatch_rejects_read_and_mutation_without_logging_out[get-/api/auth/me]",
                "test_mismatch_rejects_read_and_mutation_without_logging_out[post-/api/auth/logout]",
                "test_header_does_not_grant_authentication",
                "test_child_session_remains_restricted_despite_parent_assertion",
                "test_explicit_login_switches_accounts_then_rejects_old_assertion",
                "test_stale_assertion_does_not_prevent_explicit_fresh_login",
                "test_stale_account_is_rejected_before_photo_intake",
                "test_push_config_does_not_treat_account_mismatch_as_anonymous",
            )
        }
        self.assertTrue(expected.issubset(check.REQUIRED_LIFECYCLE_TESTS))

    def test_valid_report_and_rejected_incomplete_reports(self):
        with tempfile.TemporaryDirectory() as directory:
            report = Path(directory) / "results.xml"
            cases = [f'<testcase classname="suite" name="case{i}" />' for i in range(13)]
            cases += [f'<testcase classname="suite" name="{name}" />' for name in sorted(check.REQUIRED_NOTICE_TESTS)]
            classname, name = check.REQUIRED_EXAM_ROLE_TEST
            cases += [f'<testcase classname="{classname}" name="{name}" />']
            cases += [f'<testcase classname="{cls}" name="{name}" />'
                      for cls, name in sorted(check.REQUIRED_LIFECYCLE_TESTS)]

            def write(rows):
                report.write_text("<testsuites><testsuite>" + "".join(rows) + "</testsuite></testsuites>")

            write(cases)
            self.assertEqual(check.verify(report), len(cases))
            for invalid in (
                cases[:-1],
                cases[:-1] + [cases[0]],
                cases[:-1] + ['<testcase classname="suite" name="skipped"><skipped /></testcase>'],
                cases[:-1] + ['<testcase classname="suite" name="failed"><failure /></testcase>'],
                cases[:-1] + ['<testcase classname="suite" name="errored"><error /></testcase>'],
                cases[:-1] + ['<testcase classname="suite" />'],
                cases[:-1] + ['<testcase classname="suite" name="replacement" />'],
                cases[:-1] + [f'<testcase classname="other.suite" name="{name}" />'],
            ):
                with self.subTest(invalid=invalid[-1]), self.assertRaises(ValueError):
                    write(invalid)
                    check.verify(report)
            for cls, name in check.REQUIRED_LIFECYCLE_TESTS:
                with self.subTest(missing=(cls, name)), self.assertRaises(ValueError):
                    needle = f'<testcase classname="{cls}" name="{name}" />'
                    write([case for case in cases if case != needle] +
                          ['<testcase classname="suite" name="unrelated-replacement" />'])
                    check.verify(report)
            report.write_text("<unrelated />")
            with self.assertRaises(ValueError):
                check.verify(report)
            report.write_text("<testsuite>")
            with self.assertRaises(ET.ParseError):
                check.verify(report)
            with self.assertRaises(FileNotFoundError):
                check.verify(Path(directory) / "missing.xml")


if __name__ == "__main__":
    unittest.main()
