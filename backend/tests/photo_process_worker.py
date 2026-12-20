"""Disposable worker for test_photo_worker_process_restart, never a service entry point."""

import os
import socket
import sys
import time
from types import SimpleNamespace


def local_only(event, args):
    if event == "socket.getaddrinfo" or (event == "socket.connect" and args[0].family != socket.AF_UNIX):
        raise RuntimeError("The artificial worker has no network transport")


def main(stage):
    sys.addaudithook(local_only)
    from schulpilot.config import settings

    if settings.environment != "test" or not settings.data_dir.name.startswith("schulpilot-tests-"):
        raise RuntimeError("Requires the disposable test environment")
    if os.environ["DATABASE_URL"] != "sqlite:///" + str(settings.data_dir / "test.sqlite"):
        from capacity_guard import require_private_profile_database

        require_private_profile_database(helper=True)
    from schulpilot import market_data, material_review, worker

    object.__setattr__(settings, "real_data_approved", True)
    object.__setattr__(settings, "privacy_evidence", "Artificial isolated transport")
    market_data.refresh_if_due = lambda: None

    def blocked(config, function, payload, image_bytes=None, *, synthetic_fixture=False):
        expected = {
            "first": "transcribe_entire_image_verbatim",
            "countercheck": "independent_image_transcription_and_literal_countercheck",
        }
        if (stage not in expected or function != "extract" or not image_bytes
                or config.model != "synthetic-mock-model" or payload.get("task") != expected[stage]):
            sys.exit("Unexpected transport")
        print("ENTERED", flush=True)
        time.sleep(90)
        sys.exit("Expected SIGKILL")

    worker.request_provider = material_review.request_provider = blocked
    # Exercise the service entry point and real scheduler in both processes.
    # A recovery may neither claim work nor fall back to the error backoff.
    claim = worker.claim
    cycles = 0

    def observe(db):
        nonlocal cycles
        cycles += 1
        identifier = claim(db)
        if (identifier is None) != (stage == "recover"):
            sys.exit("Unexpected job state")
        if cycles == 5:
            worker.stop()
        return identifier

    def no_wait(seconds):
        if seconds != 1:
            sys.exit("Worker entered error backoff")

    worker.claim = observe
    worker.time = SimpleNamespace(sleep=no_wait)
    worker.main()
    if cycles != 5 or stage != "recover":
        sys.exit("Worker did not finish its recovery passes")


if __name__ == "__main__":
    main(os.environ["PHOTO_TEST_STAGE"])
