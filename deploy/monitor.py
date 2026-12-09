"""Project-only health watchdog with optional neutral operator email.

This runs independently of the API/worker. It cannot detect loss of the whole
host; scripts/watch_public.py supplies the independent-host check.
"""

import argparse
import json
import os
import re
import shlex
import shutil
import smtplib
import ssl
import stat
import subprocess
import time
import urllib.request
import uuid
from email.message import EmailMessage
from pathlib import Path

try:
    from release_lock import check_lock
except ImportError:
    try:
        from deploy.release_lock import check_lock
    except ImportError:
        check_lock = None

RESTORE_MAX_AGE = 14 * 86400
RESTORE_COMPLETENESS_UNVERIFIED = "restore_journal_completeness_unverified"
RESTORE_TABLES = ("families", "children", "materials", "learning_units", "attempts", "unit_coaching")


def disk_space_low(disk, minimum_free=1024**3):
    """Compare used space to usable space, including reserved blocks correctly."""
    usable = disk.used + disk.free
    return disk.free < minimum_free or usable <= 0 or disk.used / usable > 0.9


def backup_volume_failure(config_path, mountpoint):
    """An optional configured volume must be the exact mounted UUID."""
    try:
        fd = os.open(config_path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK)
    except FileNotFoundError:
        return None  # An unconfigured installation may use its normal directory.
    except OSError:
        return 'backup_volume_unavailable'
    try:
        with os.fdopen(fd, 'r') as source:
            metadata = os.fstat(source.fileno())
            if (not stat.S_ISREG(metadata.st_mode) or metadata.st_uid != 0
                    or metadata.st_nlink != 1 or metadata.st_mode & 0o022):
                return 'backup_volume_unavailable'
            expected = source.read(128).strip()
        if str(uuid.UUID(expected)) != expected:
            return 'backup_volume_unavailable'
        result = subprocess.run(['findmnt', '--noheadings', '--output', 'UUID', '--mountpoint', mountpoint],
                                check=True, capture_output=True, text=True, timeout=10)
        return None if result.stdout.strip() == expected else 'backup_volume_unavailable'
    except (OSError, UnicodeError, ValueError, subprocess.SubprocessError):
        return 'backup_volume_unavailable'


def backup_retention_overdue(backups, now):
    """Alert after the maximum age, including during failed cleanup."""
    return any(now - backup.stat().st_mtime > RESTORE_MAX_AGE for backup in backups)


def restore_runtime_retention_failures(installed, deployment_in_progress, runner):
    if not installed or deployment_in_progress:
        return []
    def active_state(unit):
        try:
            result = runner(
                ["systemctl", "show", "--property=LoadState", "--property=ActiveState", unit],
                capture_output=True, text=True, timeout=10,
            )
        except (OSError, UnicodeError, subprocess.SubprocessError):
            return None
        if result.returncode:
            return None
        properties = {}
        for line in result.stdout.splitlines():
            key, separator, value = line.partition("=")
            if not separator or key not in {"LoadState", "ActiveState"} or key in properties:
                return None
            properties[key] = value
        if properties.get("LoadState") != "loaded":
            return None
        state = properties.get("ActiveState")
        return state if state in {"active", "inactive", "failed", "activating", "deactivating",
                                  "reloading", "maintenance", "refreshing"} else None

    timer = active_state("schulpilot-restore-retention.timer")
    service = active_state("schulpilot-restore-retention.service")
    failures = []
    if timer is None or service is None:
        failures.append("restore_runtime_retention_status_unavailable")
    if timer is not None and timer != "active":
        failures.append("restore_runtime_retention_timer_inactive")
    if service == "failed":
        failures.append("restore_runtime_retention_failed")
    return failures


def backup_journal_available(backup):
    """Presence only; this does not verify signatures or journal completeness."""
    try:
        path = backup.with_name(backup.name + ".journal.json")
        status = json.loads(path.read_text())
        return isinstance(status, dict) and status.get("backup") == backup.name and status.get("journal") == "present"
    except (OSError, UnicodeError, ValueError):
        return False


def _read_restore_metadata(path, limit):
    """Read bounded ordinary metadata, never follow links or wait on a pipe."""
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    with os.fdopen(fd, "rb") as source:
        metadata = os.fstat(source.fileno())
        if not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1:
            raise ValueError("Invalid restore metadata file")
        data = source.read(limit + 1)
        if len(data) > limit:
            raise ValueError("Oversized restore metadata")
        return data


def restore_status(report_path, setup_path, now):
    """Return a neutral failure code and whether initial setup is still pending."""
    try:
        report = json.loads(_read_restore_metadata(report_path, 8192).decode("utf-8"))
    except FileNotFoundError:
        try:
            started = int(_read_restore_metadata(setup_path, 64).strip())
            if 0 < started <= now and now - started <= RESTORE_MAX_AGE:
                return None, True
        except (OSError, UnicodeError, ValueError):
            pass
        return "restore_rehearsal_missing", False
    except (OSError, UnicodeError, ValueError):
        return "restore_rehearsal_invalid", False

    error = validate_restore_report(report, now)
    if error:
        return error, False
    # This rehearsal cannot prove that the journal contains all deletions.
    # No value asserted by the report can manufacture that missing evidence.
    return RESTORE_COMPLETENESS_UNVERIFIED, False


def validate_restore_report(report, now):
    """Validate the authenticated rehearsal report without inferring success."""
    def count(value):
        return type(value) is int and value >= 0

    if not isinstance(report, dict):
        return "restore_rehearsal_invalid"
    checked = report.get("checked_at")
    complete = (
        type(checked) is int and 0 < checked <= now
        and isinstance(report.get("backup"), str)
        and re.fullmatch(r"\d{8}T\d{6}Z\.tar\.enc", report["backup"]) is not None
        and isinstance(report.get("schema"), str) and bool(report["schema"].strip())
        and report.get("production_overwritten") is False
        and all(report.get(key) is True for key in ("authenticated_restore", "erasure_journal_present", "sessions_revoked", "ai_emergency_stop"))
        and all(count(report.get(key)) for key in ("verified_erasure_records", "orphan_images_removed", "erasure_images_removed"))
        and all(
            isinstance(report.get(group), dict) and all(count(report[group].get(table)) for table in RESTORE_TABLES)
            for group in ("before", "after")
        )
    )
    if not complete:
        return "restore_rehearsal_invalid"
    if now - checked > RESTORE_MAX_AGE:
        return "restore_rehearsal_stale"
    return None


def photo_service_failure(unit=Path('/etc/systemd/system/schulpilot-photo.service'),
                          required=Path('/opt/schulpilot/current/backend/schulpilot/photo_isolation.py')):
    """Check required photo service and its release-bound private socket."""
    if not required.is_file():
        return None  # A pre-photo release does not depend on this service.
    if not unit.is_file():
        return 'photo_service_missing'
    try:
        if subprocess.run(['systemctl', 'is-active', '--quiet', 'schulpilot-photo.service'], timeout=10).returncode:
            return 'photo_service_inactive'
        result = subprocess.run(
            ['runuser', '-u', 'schulpilot', '-g', 'schulpilot-photo', '--',
             '/opt/schulpilot/current/venv/bin/python', '-I',
             '/opt/schulpilot/current/backend/schulpilot/photo_health.py', '--monitor'],
            timeout=85, capture_output=True, check=False,
        )
        return None if result.returncode == 0 else 'photo_service_unavailable'
    except (OSError, subprocess.SubprocessError):
        return 'photo_service_unavailable'


def environment(path):
    values = {}
    for line in Path(path).read_text().splitlines():
        if line.strip() and not line.lstrip().startswith("#"):
            key, value = line.split("=", 1)
            values[key] = " ".join(shlex.split(value)) if value else ""
    return values


def notify(config, failures, previous, path, *, dry_run=False):
    fingerprint = ",".join(sorted(failures))
    stamp = int(time.time())
    should_send = fingerprint != previous.get("fingerprint", "") or (
        failures and stamp - previous.get("sent", 0) > 21600
    )
    if not failures and not previous.get("sent"):
        should_send = False
    state = {"checked_at": stamp, "fingerprint": fingerprint, "failures": failures, "sent": previous.get("sent", 0)}
    recipient = config.get("OPERATIONS_ALERT_EMAIL", "")
    if should_send and recipient and not dry_run:
        message = EmailMessage()
        if fingerprint == RESTORE_COMPLETENESS_UNVERIFIED:
            message["Subject"] = "SCHULPILOT: Wiederherstellungsnachweis noch offen"
        else:
            message["Subject"] = (
                "SCHULPILOT: Betriebsprüfung fehlgeschlagen" if failures else "SCHULPILOT: Betrieb wieder erreichbar"
            )
        if config.get("ALERT_TEST_TOKEN"):
            message.replace_header("Subject", "TEST SCHULPILOT Alarmtest " + config["ALERT_TEST_TOKEN"])
        message["From"] = config["SMTP_FROM"]
        message["To"] = recipient
        message.set_content(
            "Technische Prüfungen: " + (fingerprint or "wieder erfolgreich") + ". Keine Lerninhalte enthalten."
        )
        if config.get("ALERT_TEST_TOKEN"):
            message.set_content(
                "Dies ist ein ausdrücklich ausgelöster technischer Alarmtest von SCHULPILOT. Es liegt keine gemeldete Betriebsstörung vor. Testkennung: "
                + config["ALERT_TEST_TOKEN"]
            )
        try:
            mode = config.get("SMTP_MODE", "starttls")
            context = ssl.create_default_context()
            if mode not in ("tls", "starttls"):
                raise ValueError("TLS configuration required")
            server = (
                smtplib.SMTP_SSL(config["SMTP_HOST"], int(config.get("SMTP_PORT", "465")), timeout=15, context=context)
                if mode == "tls"
                else smtplib.SMTP(config["SMTP_HOST"], int(config.get("SMTP_PORT", "587")), timeout=15)
            )
            with server:
                if mode == "starttls":
                    server.starttls(context=context)
                if config.get("SMTP_USER"):
                    server.login(config["SMTP_USER"], config["SMTP_PASSWORD"])
                server.send_message(message)
            state["sent"] = stamp
        except Exception as error:
            # Keep the previous fingerprint so the next scheduled check retries
            # the alert, independently of application mail delivery.
            state["fingerprint"] = previous.get("fingerprint", "")
            state["alert_error"] = "smtp_" + type(error).__name__
            if isinstance(getattr(error, "smtp_code", None), int):
                state["smtp_code"] = error.smtp_code
    if not dry_run:
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        partial = path.with_suffix(".partial")
        partial.write_text(json.dumps(state) + "\n")
        partial.chmod(0o600)
        partial.replace(path)
    return state


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    os.umask(0o077)
    config = environment("/etc/schulpilot/environment")
    failures = []
    deployment_in_progress = False
    release_in_progress = False
    if check_lock is not None:
        try:
            lock = check_lock(Path("/opt/schulpilot"))
            release_in_progress = bool(lock and lock.get('operation') in ('deploy', 'activate', 'rollback'))
            if lock and lock.get("stage") in ("activating", "published") and time.time() - lock.get("updated_at", 0) < 180:
                deployment_in_progress = True
        except Exception:
            pass

    for service in ("schulpilot-api", "schulpilot-worker", "schulpilot-backup.timer", "schulpilot-backup-retention.timer"):
        if subprocess.run(["systemctl", "is-active", "--quiet", service]).returncode:
            if not (deployment_in_progress and service in ("schulpilot-api", "schulpilot-worker")):
                failures.append(service + "_inactive")
    try:
        with urllib.request.urlopen("http://127.0.0.1:3240/api/health", timeout=10) as response:
            if response.status != 200 and not deployment_in_progress:
                failures.append("api_health")
    except Exception:
        if not deployment_in_progress:
            failures.append("api_health")
    if not deployment_in_progress:
        photo_failure = photo_service_failure()
        if photo_failure:
            failures.append(photo_failure)
        try:
            result = subprocess.run(
                [
                    "runuser",
                    "-u",
                    "schulpilot",
                    "--",
                    "/opt/schulpilot/current/venv/bin/python",
                    "-m",
                    "schulpilot.operations",
                ],
                cwd="/opt/schulpilot/current/backend",
                env={**config, "PATH": "/usr/sbin:/usr/bin:/sbin:/bin"},
                timeout=20,
                capture_output=True,
                check=True,
                text=True,
            )
            metrics = json.loads(result.stdout)
            if metrics["worker_age_seconds"] is None or metrics["worker_age_seconds"] > 240:
                failures.append("worker_heartbeat")
            if metrics["stalled_queued"] or metrics["stalled_running"]:
                failures.append("jobs_stalled")
            if metrics["pending_erasure_journal"]:
                failures.append("erasure_journal_pending")
        except Exception:
            failures.append("database_metrics")
    try:
        backups = list(Path("/var/backups/schulpilot").glob("*.tar.enc"))
        if not backups or time.time() - max(p.stat().st_mtime for p in backups) > 30 * 3600:
            failures.append("backup_stale")
        if backups and not backup_journal_available(max(backups, key=lambda p: p.name)):
            failures.append("backup_journal_unavailable")
        if backups and backup_retention_overdue(backups, time.time()):
            failures.append("backup_retention_overdue")
    except OSError:
        backups = []
        failures.append("backup_unavailable")
    restore = Path("/var/backups/schulpilot-monitor/restore-check.json")
    if Path("/etc/schulpilot/offsite-enabled").exists():
        marker = Path("/var/backups/schulpilot-monitor/offsite-last-success.json")
        try:
            offsite_checked = json.loads(marker.read_text())["checked_at"]
            offsite_fresh = type(offsite_checked) is int and 0 < offsite_checked <= time.time() and time.time() - offsite_checked <= 3600
        except (OSError, UnicodeError, ValueError, TypeError, KeyError):
            offsite_fresh = False
        if not offsite_fresh:
            failures.append("offsite_copy_stale")
    if subprocess.run(["systemctl", "is-failed", "--quiet", "schulpilot-backup-retention.service"]).returncode == 0:
        failures.append("backup_retention_failed")
    if subprocess.run(["systemctl", "is-failed", "--quiet", "schulpilot-restore-check.service"]).returncode == 0:
        failures.append("restore_rehearsal_failed")
    failures.extend(restore_runtime_retention_failures(
        Path('/etc/systemd/system/schulpilot-restore-retention.timer').is_file(),
        release_in_progress, subprocess.run))
    restore_failure, restore_initializing = restore_status(
        restore, restore.with_name("restore-setup-started"), time.time()
    )
    if restore_failure:
        failures.append(restore_failure)
    volume_failure = backup_volume_failure('/etc/schulpilot/backup-volume.uuid', '/var/backups/schulpilot')
    if volume_failure:
        failures.append(volume_failure)
    try:
        if disk_space_low(shutil.disk_usage("/var/lib/schulpilot")):
            failures.append("disk_space")
    except OSError:
        failures.append("disk_space_unavailable")
    try:
        # Leave room for two copies of the largest observed archive, plus
        # 1 GiB of headroom. Archive sizes are not a growth guarantee.
        largest = max((backup.stat().st_size for backup in backups), default=0)
        if disk_space_low(shutil.disk_usage("/var/backups/schulpilot"), 1024**3 + 2 * largest):
            failures.append("backup_disk_space")
    except OSError:
        failures.append("backup_disk_space_unavailable")
    path = Path("/var/backups/schulpilot-monitor/state.json")
    try:
        previous = json.loads(path.read_text())
        if not isinstance(previous, dict) or not isinstance(previous.get("fingerprint", ""), str) or type(previous.get("sent", 0)) is not int:
            previous = {}
    except (OSError, UnicodeError, ValueError):
        previous = {}
    state = notify(config, failures, previous, path, dry_run=args.dry_run)
    print(
        json.dumps(
            {
                "failures": failures,
                "alert_configured": bool(config.get("OPERATIONS_ALERT_EMAIL")),
                "dry_run": args.dry_run,
                "alert_error": state.get("alert_error"),
                "restore_rehearsal_initializing": restore_initializing,
                "deployment_in_progress": deployment_in_progress,
            }
        )
    )
    return bool(failures or state.get("alert_error"))


if __name__ == "__main__":
    raise SystemExit(main())
