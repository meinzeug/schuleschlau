"""Bind a successful local health response to the selected release."""

from __future__ import annotations

import http.client
import json
import os
import re
import stat
import subprocess
import time
from pathlib import Path

_MAX_HEALTH_BYTES = 16_384
_WRITER_UNITS = ("schulpilot-api.service", "schulpilot-worker.service")
_STOPPED_PROPERTIES = {
    "LoadState": "loaded",
    "ActiveState": "inactive",
    "SubState": "dead",
    "MainPID": "0",
    "ControlPID": "0",
    "ControlGroup": "",
    "Job": "",
}


def _object(raw: bytes) -> dict:
    if len(raw) > _MAX_HEALTH_BYTES:
        raise ValueError("Release metadata is too large")
    result = json.loads(raw)
    if not isinstance(result, dict):
        raise ValueError("Release metadata is not an object")
    return result


def expected_commit(release: Path, release_id: str) -> str:
    """Read the selected release's small public metadata before restarting."""
    with os.fdopen(os.open(release / "release.json", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > _MAX_HEALTH_BYTES
                or info.st_uid != release.stat().st_uid or info.st_mode & 0o022):
            raise ValueError("Invalid public release metadata file")
        data = _object(stream.read(_MAX_HEALTH_BYTES + 1))
    value = data.get("source_commit")
    if (data.get("release_id") != release_id or not isinstance(value, str)
            or not re.fullmatch(r"[a-f0-9]{40}", value) or not value.startswith(release_id.rsplit("-", 1)[-1])):
        raise ValueError("Release metadata does not match the selected release")
    return value


def healthy_release(release_id: str, commit: str, *, port: int = 3240) -> bool:
    """Inspect one loopback response, without proxies or redirects."""
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=2)
    try:
        connection.request("GET", "/api/health")
        response = connection.getresponse()
        if response.status != 200:
            return False
        data = _object(response.read(_MAX_HEALTH_BYTES + 1))
        return data.get("status") == "ok" and data.get("release_id") == release_id and data.get("source_commit") == commit
    except (OSError, ValueError, http.client.HTTPException):
        return False
    finally:
        connection.close()


def running_release_pid(release: Path, service: str) -> int | None:
    """Check kernel-held cwd rather than the mutable current symlink."""
    try:
        process = subprocess.run(
            ["/usr/bin/systemctl", "show", service, "--value", "-p", "MainPID"],
            check=True, capture_output=True, text=True, timeout=3,
        )
        value = process.stdout.strip()
        if not re.fullmatch(r"[1-9][0-9]{0,9}", value):
            return None
        pid = int(value)
        cwd = Path("/proc", str(pid), "cwd").resolve(strict=True)
        return pid if cwd == release / "backend" else None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def require_stopped_writers(*, run=None) -> None:
    """Fail closed on an uncertain systemd snapshot, not a drain guarantee."""
    message = "API and worker are not confirmed inactive; release transition refused"
    try:
        shown = (run or subprocess.run)(
            ["/usr/bin/systemctl", "show", "--property=Id," + ",".join(_STOPPED_PROPERTIES), *_WRITER_UNITS],
            check=True, capture_output=True, text=True, timeout=5,
        ).stdout
    except (OSError, ValueError, subprocess.SubprocessError):
        raise RuntimeError(message) from None
    if len(shown) > _MAX_HEALTH_BYTES:
        raise RuntimeError(message)
    blocks = shown.strip().split("\n\n")
    identities = set()
    for block in blocks:
        fields = {}
        for line in block.splitlines():
            key, separator, value = line.partition("=")
            if not separator or key in fields:
                raise RuntimeError(message)
            fields[key] = value
        unit = fields.pop("Id", None)
        if unit not in _WRITER_UNITS or unit in identities or fields != _STOPPED_PROPERTIES:
            raise RuntimeError(message)
        identities.add(unit)
    if identities != set(_WRITER_UNITS):
        raise RuntimeError(message)


def wait_for_release(release: Path, release_id: str, commit: str) -> None:
    services = _WRITER_UNITS
    for attempt in range(30):
        before = tuple(running_release_pid(release, service) for service in services)
        if (all(before) and before[0] != before[1] and healthy_release(release_id, commit)
                and tuple(running_release_pid(release, service) for service in services) == before):
            return
        if attempt < 29:
            time.sleep(1)
    raise RuntimeError("API and worker did not confirm the selected release")
