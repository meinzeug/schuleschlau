"""Exercise the Android installer transition without network access or a device."""

import io
import itertools
import json
import sys
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

import android_update as update

INSTALLER = "com.google.android.packageinstaller"
CURRENT = "Installed version is current\n"


def button(text, package=INSTALLER, *, enabled="true", clickable="true"):
    return {"package": package, "text": text, "enabled": enabled, "clickable": clickable}


class UpgradeTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(
            patch.object(sys, "argv", ["android_update.py", "--upgrade", "--expected-version-code", "352"])
        )
        request = self.enterContext(patch.object(update.httpx, "get"))
        request.return_value.raise_for_status.return_value.json.return_value = {"version_code": 352}
        clock = self.enterContext(patch.object(update, "time"))
        clock.monotonic.side_effect = itertools.count()
        for name in ("adb", "screenshot", "nodes", "press", "tap_node", "installed_code", "log", "launch"):
            self.enterContext(patch.object(update, name))
        update.installed_code.side_effect = lambda: 352 if update.press.called else 351
        self.frames = iter(())
        update.nodes.side_effect = lambda: next(self.frames, []) if update.press.called else [button("Update")]
        update.log.return_value = CURRENT  # A previous launch does not prove a new check.

    def upgrade(self):
        output = io.StringIO()
        with redirect_stdout(output):
            update.main()
        update.press.assert_called_once_with("Update")
        update.adb.assert_called_once_with("shell", "am", "force-stop", update.PACKAGE)
        report = json.loads(output.getvalue())
        self.assertEqual((report["previous_code"], report["installed_code"]), (351, 352))
        self.assertFalse(report["adb_install_used_for_upgrade"])

    def test_waits_for_delayed_open_in_installer(self):
        correct = button("Open")
        self.frames = iter(
            [
                [],
                [button("Open", "other.app"), button("Open", enabled="false"), button("Open", clickable="false")],
                [button("Done"), correct],
            ]
        )
        update.log.side_effect = lambda: CURRENT * (1 + update.tap_node.call_count)
        self.upgrade()
        update.tap_node.assert_called_once_with(correct)
        update.launch.assert_called_once()

    def test_done_only_needs_one_launcher_intent_after_dismissal(self):
        done = button("Fertig", "com.android.packageinstaller")
        self.frames = iter([[], [done]])
        update.log.side_effect = lambda: CURRENT * (1 + int(update.tap_node.called and update.launch.call_count == 2))
        self.upgrade()
        update.tap_node.assert_called_once_with(done)
        self.assertEqual(update.launch.call_count, 2)

    def test_automatic_return_can_finish_before_version_poll(self):
        update.log.side_effect = lambda: CURRENT * (1 + int(update.press.called))
        self.upgrade()
        update.tap_node.assert_not_called()
        update.launch.assert_called_once()

    def test_stale_log_and_other_app_cannot_prove_success(self):
        self.frames = itertools.repeat([button("Open", "other.app")])
        with self.assertRaisesRegex(RuntimeError, "expected state"):
            self.upgrade()
        update.tap_node.assert_not_called()
        update.launch.assert_called_once()

    def test_no_retry_if_open_is_not_followed_by_a_new_check(self):
        opened = button("Öffnen")
        self.frames = itertools.repeat([opened])
        with self.assertRaisesRegex(RuntimeError, "expected state"):
            self.upgrade()
        update.tap_node.assert_called_once_with(opened)
        update.launch.assert_called_once()
