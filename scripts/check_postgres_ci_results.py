"""Fail closed when the dedicated PostgreSQL concurrency suite did not run."""

import sys
import xml.etree.ElementTree as ET
from pathlib import Path

REQUIRED_NOTICE_TESTS = {
    "test_confirmed_word_imports_do_not_hide_unreviewed_import",
    "test_foreign_view_only_calls_do_not_hide_eligible_call",
    "test_revoked_child_goal_events_do_not_hide_current_events",
    "test_displaced_round_receipt_rechecks_source_and_session",
    "test_displaced_exam_notice_rechecks_revision[ready]",
    "test_displaced_exam_notice_rechecks_revision[reminder]",
}
REQUIRED_EXAM_ROLE_TEST = (
    "backend.tests.test_exam_reviews", "test_parallel_parent_role_confirmations_have_one_winner"
)
REQUIRED_LIFECYCLE_TESTS = {
    ("backend.tests.test_push_refresh", name)
    for name in (
        "test_parent_delivery_authority_after_refresh[revoked]",
        "test_parent_delivery_authority_after_refresh[membership]",
        "test_parent_delivery_authority_after_refresh[approval]",
        "test_child_round_delivery_after_refresh[consent]",
        "test_child_round_delivery_after_refresh[source]",
        "test_expired_synthetic_validation_is_not_submitted",
        "test_incoming_call_after_refresh[binding]",
        "test_late_unregistered_response_keeps_replaced_device",
    )
} | {
    ("backend.tests.test_job_interruption_race_roadmap", name)
    for name in (
        "test_interrupted_package_never_publishes_a_late_provider_result",
        "test_completed_package_wins_over_an_already_selected_reaper",
    )
} | {
    ("backend.tests.test_package_worker_process_restart",
     "test_real_worker_kill_preserves_parts_and_requires_explicit_retry"),
    ("backend.tests.test_photo_worker_process_restart",
     "test_photo_worker_shutdown_resumes_from_each_saved_step"),
} | {
    ("backend.tests.test_photo_worker_process_restart",
     f"test_photo_worker_kill_excludes_page_without_retry[{stage}]")
    for stage in ("first", "countercheck")
} | {
    ("backend.tests.test_photo_logout_resume",
     f"test_logout_needs_current_access_and_one_explicit_submission[{stage}]")
    for stage in ("before-countercheck", "before-package")
} | {
    ("backend.tests.test_restore_push_consent", "test_postgresql_backup_0046_real_migration_and_restore"),
    ("backend.tests.test_nonfinite_attempt_time",
     "test_affected_round_stays_readable_with_unknown_attempt_and_assessment_times[nan]"),
    ("backend.tests.test_retention_family_call_race",
     "test_page_retention_defers_newly_linked_unit_until_next_ordered_pass"),
    ("backend.tests.test_operations", "test_expired_evidence_waits_for_child_without_blocking_another_child[child]"),
    ("backend.tests.test_operations", "test_expired_evidence_waits_for_child_without_blocking_another_child[unit]"),
    ("backend.tests.test_round_ready_notifications", "test_ready_notice_uses_the_child_local_day_at_midnight"),
    ("backend.tests.test_round_ready_notifications",
     "test_send_rechecks_optin_current_sources_session_and_quiet_time[later_round]"),
    ("backend.tests.test_round_ready_notifications",
     "test_send_rechecks_optin_current_sources_session_and_quiet_time[later_parent_assignment]"),
    ("backend.tests.test_preferences_cas_2026", "test_parallel_preferences_same_revision_has_one_winner"),
    ("backend.tests.test_learning_tips", "test_busy_session_lock_rejects_tip_action_without_waiting_or_writing"),
    ("backend.tests.test_learning_tips", "test_family_permission_change_during_tip_admission_does_not_save_rejection"),
    ("backend.tests.test_controller_media", "test_media_return_cannot_record_exposure_after_child_session_revocation"),
} | {
    (
        "backend.tests.test_fraction_practice_extended_worker",
        f"test_child_request_uses_exact_approved_plan_or_retains_two_task_path[{count}]",
    )
    for count in ("three", "four")
} | {
    ("backend.tests.test_fraction_practice_extended_worker",
     f"test_completed_count_is_bound_to_the_actual_saved_continuation[{case}]")
    for case in ("valid", "stale_result", "wrong_size", "unrelated_unit", "queued_with_next")
} | {
    ("backend.tests.test_notebook_auto_learning_status",
     f"test_secondary_source_must_be_current_before_offering_round[{damage}-{route}]")
    for damage in ("revision", "unconfirmed", "foreign", "exam")
    for route in ("job", "reused")
} | {
    ("backend.tests.test_notebook_auto_learning_status",
     f"test_standalone_auto_links_stop_after_primary_source_moves[{change}-{status}]")
    for change in ("exam", "school_day")
    for status in ("completed", "failed")
} | {
    ("backend.tests.test_notebook_completed_link_origin",
     "test_linked_intent_with_both_origin_markers_missing_holds_only_automatic_job"),
    ("backend.tests.test_notebook_fraction_comparison",
     "test_worker_holds_late_equivalent_comparison_without_changing_the_previous_answer[ascii]"),
    ("backend.tests.test_notebook_fraction_comparison",
     "test_worker_holds_late_equivalent_comparison_without_changing_the_previous_answer[typographic]"),
    ("backend.tests.test_notebook_fraction_comparison",
     "test_unusable_comparison_history_has_clear_status_and_never_asks_provider"),
} | {
    ("backend.tests.test_automatic_evidence_guard", f"test_grade_revision_during_automatic_preparation[{when}]")
    for when in ("building_payload", "provider_call")
} | {
    ("backend.tests.test_automatic_evidence_guard",
     f"test_new_evidence_before_dispatch_never_sends_an_obsolete_stage[{event}]")
    for event in ("answer", "hint", "explanation")
} | {
    ("backend.tests.test_grade_planning_writer_lock", f"test_grade_writer_rechecks_revoked_parent_after_child_lock[{action}]")
    for action in ("create", "edit", "settings", "goal")
} | {
    ("backend.tests.test_grade_planning_writer_lock", f"test_grade_edit_and_stage_publication_serialize[{first}]")
    for first in ("publication", "edit")
} | {
    ("backend.tests.test_grade_pdf_confirmation_race", f"test_waiting_pdf_confirmation_rechecks_revoked_parent[{replay}]")
    for replay in (False, True)
} | {
    ("backend.tests.test_grade_pdf_stage_publication",
     "test_confirmed_pdf_correction_rejects_late_stage_without_changing_old_attempts"),
} | {
    ("backend.tests.test_calendar_delivery_race", f"test_waiting_assignment_delete_rechecks_parent_session[{reason}]")
    for reason in ("revoked", "expired")
} | {
    ("backend.tests.test_learning_controller", f"test_waiting_draft_write_rechecks_revoked_session[{replay}]")
    for replay in (False, True)
} | {
    ("backend.tests.test_learning_controller", f"test_waiting_round_feedback_requires_current_child_session[{change}]")
    for change in ("revoked", "expired")
} | {
    ("backend.tests.test_daily_capture_authority", f"test_waiting_daily_capture_requires_current_actor[{scenario}]")
    for scenario in (
        "child_check_in-revoked-401", "child_begin-revoked-401", "parent_begin-revoked-401",
        "parent_resume-revoked-401", "parent_resume-view_only-403", "child_begin-family_expired-410",
    )
} | {
    ("backend.tests.test_school_day_capture_edit_authority", f"test_waiting_capture_edit_requires_current_child_session[{operation}]")
    for operation in ("extend", "reorder", "stage")
} | {
    ("backend.tests.test_school_day_prepare_admission", f"test_waiting_prepare_admission_rechecks_revoked_session[{replay}]")
    for replay in (False, True)
} | {
    ("backend.tests.test_adaptive_plan", f"test_waiting_adaptive_retry_rechecks_current_session[{replay}]")
    for replay in (False, True)
} | {
    ("backend.tests.test_coaching_stages", f"test_waiting_coach_practice_rechecks_revoked_session[{replay}]")
    for replay in (False, True)
} | {
    ("backend.tests.test_auto_stage_worker_interruption", "test_reaped_automatic_stage_stops_before_transport"),
} | {
    ("backend.tests.test_study_authority", f"test_revalidate_after_stage_payload_assembly[{change}-{mode}]")
    for mode in ("manual", "automatic")
    for change in ("logout", "family", "source", "access", "provider", "stop", "consent")
} | {
    ("backend.tests.test_study_path", f"test_waiting_study_path_writer_rechecks_access[{access}-{route}]")
    for access in ("revoked", "expired")
    for route in ("plan", "generate", "replay")
} | {
    ("backend.tests.test_stage_evidence_retention_lock",
     f"test_expiry_and_automatic_stage_use_same_child_lock[{first}-{expire}]")
    for first in ("publication", "retention")
    for expire in ("unit", "hint")
} | {
    ("backend.tests.test_stage_evidence_writer_lock",
     f"test_waiting_evidence_action_rechecks_revoked_session[controller_{kind}]")
    for kind in ("offer_break", "recommend_resource")
} | {
    ("backend.tests.test_prepared_round_start_evidence",
     f"test_waiting_start_rechecks_session_and_access_before_round_changes[{case}]")
    for case in ("not_started-revoked", "paused-expired", "active-revoked", "completed-revoked")
} | {
    ("backend.tests.test_prepared_round_start_evidence",
     f"test_waiting_active_round_write_rechecks_session_and_access[{access}-{action}]")
    for access in ("revoked", "expired")
    for action in ("heartbeat", "pause", "introduction")
} | {
    ("backend.tests.test_prepared_round_start_evidence",
     f"test_waiting_round_deferral_rechecks_current_child_access[{access}-{action}]")
    for access in ("expired", "role_changed")
    for action in ("defer", "restore")
} | {
    ("backend.tests.test_stage_evidence_writer_lock", f"{name}[controller_{kind}]")
    for name in (
        "test_publication_first_keeps_writer_waiting_and_later_start_warns",
        "test_writer_first_changes_marker_before_publication",
        "test_waiting_evidence_action_rechecks_revoked_session",
    )
    for kind in ("explain", "visual_example")
} | {
    (
        "backend.tests.test_source_evaluation",
        f"test_child_or_family_erased_during_diagnosis_keeps_no_private_output[{cleanup}-{when}-{target}]",
    )
    for cleanup in (True, False)
    for when in ("during_provider", "after_output")
    for target in ("child", "family")
} | {
    ("backend.tests.test_schulbuddy_session_serialization", name)
    for name in (
        "test_held_revocation_cannot_enqueue_a_tutor_request",
        "test_held_revocation_cannot_publish_a_late_tutor_reply[None]",
        "test_held_revocation_cannot_publish_a_late_tutor_reply[42]",
        "test_tutor_commit_wins_before_real_session_revocation[enqueue]",
        "test_tutor_commit_wins_before_real_session_revocation[publish]",
        "test_family_call_session_first_conflicts_without_deadlock",
        "test_user_lock_busy_fails_closed_before_enqueuing_parent_request",
        "test_admin_disabling_parent_does_not_deadlock_with_parent_tutor",
    )
} | {
    ("backend.tests.test_schulbuddy_config_serialization", name)
    for name in (
        "test_notstop_committed_after_snapshot_discards_reply",
        "test_locked_provider_row_fails_closed_after_provider_call",
        "test_locked_provider_row_rolls_back_new_reservation",
        "test_real_emergency_stop_waits_only_for_short_final_commit",
        "test_overrun_conflict_retains_exact_cost_and_sets_stop[provider]",
        "test_overrun_conflict_retains_exact_cost_and_sets_stop[child_fee]",
        "test_known_cost_and_fee_without_prior_balance_remain_successful",
    )
} | {
    ("backend.tests.test_installation_site_cas", name)
    for name in (
        "test_legacy_admin_write_fails_closed_without_changing_settings_or_revision",
        "test_legacy_site_conflict_does_not_block_emergency_stop",
        "test_stale_explicit_approval_cannot_undo_completed_revocation",
        "test_parallel_same_revision_has_exactly_one_winner",
        "test_settings_and_revision_come_from_same_snapshot_during_write",
        "test_malformed_revisions_fail_without_updates[0]",
        "test_malformed_revisions_fail_without_updates[-1]",
        "test_malformed_revisions_fail_without_updates[True]",
        "test_malformed_revisions_fail_without_updates[1]",
    )
} | {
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
} | {
    ("backend.tests.test_review_consent_stale_identity", name)
    for name in (
        "test_stale_loaded_installation_must_not_change_operator_approval[True]",
        "test_stale_loaded_installation_must_not_change_operator_approval[False]",
        "test_http_settings_interleaving_preserves_latest_approval[True]",
        "test_http_settings_interleaving_preserves_latest_approval[False]",
        "test_site_update_cannot_override_concurrent_material_review_cas[manual]",
        "test_site_update_cannot_override_concurrent_material_review_cas[automatic]",
    )
} | {
    ("backend.tests.test_schulbuddy_installation_serialization", name)
    for name in (
        "test_completed_revocation_before_installation_lock_discards_work[enqueue]",
        "test_completed_revocation_before_installation_lock_discards_work[publish]",
        "test_operator_revocation_waits_for_guarded_commit[enqueue]",
        "test_operator_revocation_waits_for_guarded_commit[publish]",
        "test_admin_can_revoke_during_provider_call_and_known_cost_survives[None]",
        "test_admin_can_revoke_during_provider_call_and_known_cost_survives[42]",
        "test_busy_installation_row_fails_closed_with_no_duplicate_cost[enqueue]",
        "test_busy_installation_row_fails_closed_with_no_duplicate_cost[publish]",
        "test_installation_first_actor_never_deadlocks_with_tutor_usage_and_provider",
        "test_busy_installation_keeps_overrun_cost_once_and_sets_stop[provider]",
        "test_busy_installation_keeps_overrun_cost_once_and_sets_stop[child_fee]",
    )
}


def verify(path, minimum=20):
    root = ET.parse(path).getroot()
    if root.tag not in {"testsuite", "testsuites"}:
        raise ValueError("Not a JUnit test report")
    cases = root.findall(".//testcase")
    identities = [(case.get("classname"), case.get("name")) for case in cases]
    if len(cases) < minimum or len(set(identities)) != len(cases):
        raise ValueError("The expected distinct PostgreSQL tests did not all run")
    if any(not all(identity) for identity in identities):
        raise ValueError("A PostgreSQL test has no identity")
    if not REQUIRED_NOTICE_TESTS.issubset({name for _, name in identities}):
        raise ValueError("A required PostgreSQL notification regression is missing")
    if REQUIRED_EXAM_ROLE_TEST not in identities:
        raise ValueError("The PostgreSQL exam-role concurrency regression is missing")
    if not REQUIRED_LIFECYCLE_TESTS.issubset(set(identities)):
        raise ValueError("A required PostgreSQL lifecycle concurrency regression is missing")
    if any(next(root.iter(tag), None) is not None for tag in ("skipped", "failure", "error")):
        raise ValueError("A PostgreSQL test was skipped or failed")
    return len(cases)


def _verify_dedicated_cases(path, expected, label):
    root = ET.parse(path).getroot()
    if root.tag not in {"testsuite", "testsuites"}:
        raise ValueError(f"Not a {label} JUnit test report")
    cases = root.findall(".//testcase")
    identities = [(case.get("classname"), case.get("name")) for case in cases]
    if len(identities) != len(expected) or set(identities) != set(expected):
        raise ValueError(f"The expected PostgreSQL {label} cases did not all run")
    if any(next(root.iter(tag), None) is not None for tag in ("skipped", "failure", "error")):
        raise ValueError(f"The PostgreSQL {label} case was skipped or failed")
    return len(cases)


def verify_first_install(path):
    return _verify_dedicated_cases(path, ((
        "scripts.tests.test_first_install_guard",
        "test_fresh_database_and_systemd_states_on_disposable_cluster",
    ),), "first-install")


def verify_erasure_audit(path):
    return _verify_dedicated_cases(path, (
        ("scripts.tests.test_audit_erasure_journal", "test_real_postgres_read_only_comparison"),
        ("scripts.tests.test_restore_independent_writer", "test_stopped_units_do_not_hide_an_independent_postgres_writer"),
        ("scripts.tests.test_restore_independent_writer",
         "test_detached_prepared_writer_is_not_counted_as_a_connected_session"),
        ("scripts.tests.test_restore_independent_writer",
         "test_disabling_login_leaves_existing_writer_until_connection_drains"),
    ), "restore-evidence")


if __name__ == "__main__":
    if len(sys.argv) != 4:
        raise SystemExit("Usage: check_postgres_ci_results.py REPORT.xml FIRST_INSTALL.xml ERASURE_AUDIT.xml")
    try:
        count = verify(Path(sys.argv[1]))
        count += verify_first_install(Path(sys.argv[2]))
        count += verify_erasure_audit(Path(sys.argv[3]))
    except (OSError, ET.ParseError, ValueError) as exc:
        raise SystemExit(f"PostgreSQL results not verified: {exc}") from exc
    print(f"Verified {count} distinct PostgreSQL test cases without skips.")
