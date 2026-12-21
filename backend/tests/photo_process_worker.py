"""Disposable worker for test_photo_worker_process_restart, never a service entry point."""

import os
import signal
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

    finish = stage in ("finish-first", "finish-countercheck", "finish-package")
    reading = stage.removeprefix("finish-")
    if finish:
        object.__setattr__(settings, "mixed_fraction_entry_enabled", True)

    def transport(config, function, payload, image_bytes=None, *, synthetic_fixture=False):
        expected = {
            "first": "transcribe_entire_image_verbatim",
            "countercheck": "independent_image_transcription_and_literal_countercheck",
        }
        if (reading not in expected or function != "extract" or not image_bytes or synthetic_fixture
                or config.model != "synthetic-mock-model" or payload.get("task") != expected[reading]):
            sys.exit("Unexpected transport")
        if finish:
            from hashlib import sha256

            from photo_browser_processing_fixture import MIXED_FRACTION_TEXT
            from schulpilot.db import DB, Material
            from schulpilot.extraction import TranscriptionOutput
            from schulpilot.providers import Result
            from sqlalchemy import select

            with DB() as db:
                if sha256(image_bytes).hexdigest() != db.scalars(select(Material.image_digest)).one():
                    sys.exit("Unexpected image")
            output = TranscriptionOutput.model_validate({
                "subject": "Mathematik", "topic": "Unechte Brüche als gemischte Zahlen",
                "blocks": [{"kind": "paragraph", "text": MIXED_FRACTION_TEXT}],
                "legibility": "readable", "uncertainties": [], "homework": [],
            }).as_material()
            print("READ", flush=True)
            return Result(output, 12, 30, 17, cost_source="reported")
        print("ENTERED", flush=True)
        time.sleep(90)
        sys.exit("Expected SIGKILL")

    worker.request_provider = material_review.request_provider = transport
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
        if finish:
            # The real service signal handler must drain this one claim on shutdown.
            os.kill(os.getpid(), signal.SIGTERM)
        elif cycles == 5:
            worker.stop()
        return identifier

    def no_wait(seconds):
        if seconds != 1:
            sys.exit("Worker entered error backoff")

    worker.claim = observe
    worker.time = SimpleNamespace(sleep=no_wait)
    worker.main()
    if cycles != (1 if finish else 5) or not (finish or stage == "recover"):
        sys.exit("Unexpected worker shutdown")


if __name__ == "__main__":
    main(os.environ["PHOTO_TEST_STAGE"])
