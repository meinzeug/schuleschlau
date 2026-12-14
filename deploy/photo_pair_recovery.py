"""Use the active release's checked code when changing to a legacy release."""
import subprocess

MODULE = "backend/schulpilot/notebook_photo_pair_recovery.py"


def verify_target(previous, target, environment, *, require_stopped, run=subprocess.run):
    # First enablement defaults off; old worker -> new worker is not rollback.
    if previous is None or previous == target or (target / MODULE).is_file():
        return
    if not (previous / MODULE).is_file():
        return
    require_stopped(run=run)
    run(
        ["runuser", "-u", "schulpilot", "--", str(previous / "venv/bin/python"),
         "-m", "schulpilot.notebook_photo_pair_recovery"],
        cwd=previous / "backend", env=environment, check=True, timeout=15,
    )
