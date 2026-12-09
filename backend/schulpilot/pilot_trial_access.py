"""Domain boundary for stopping one opted-in private trial.

No enrollment, HTTP route, configuration change or activation is provided here.
Do not start this pilot on an installation that could fall back to code that
does not honor this stop record.
"""
import re

from sqlalchemy import select, update

from .db import Family, FamilyTrial, PilotTrialStop, now
from .security import audit

VERSION = "supervised-private-pilot-1"


def stopped_at(db, trial):
    if trial is None or trial.version != VERSION:
        return None
    # Always read the current database value, not any cached absent marker.
    marker = db.get(PilotTrialStop, trial.family_id, populate_existing=True)
    return marker.stopped_at if marker else None


def stop(db, family_id, *, expected_start):
    """Stop only a matching pilot, once, in the caller's transaction."""
    if (not isinstance(family_id, str) or not re.fullmatch(r"[a-f0-9]{32}", family_id)
            or type(expected_start) is not int or expected_start <= 0):
        raise ValueError("Keine eindeutige private Testberechtigung angegeben.")
    if db.bind.dialect.name == "sqlite":
        # Obtain the SQLite writer reservation before reading existing state.
        db.execute(update(FamilyTrial).where(FamilyTrial.family_id == family_id,
                   FamilyTrial.version == VERSION, FamilyTrial.starts == expected_start)
                   .values(version=FamilyTrial.version))
    trial = db.scalar(select(FamilyTrial).where(FamilyTrial.family_id == family_id)
                      .with_for_update().execution_options(populate_existing=True))
    family = db.get(Family, family_id, populate_existing=True)
    if (not family or family.synthetic or not family.commerce_required or not trial
            or trial.version != VERSION or trial.starts != expected_start or not trial.ends
            or trial.child_limit != 1):
        raise ValueError("Keine passende private Testberechtigung gefunden.")
    existing = db.get(PilotTrialStop, family_id, populate_existing=True)
    if existing is not None:
        if existing.trial_starts != expected_start:
            raise ValueError("Die gespeicherte Stoppmarke passt nicht zur Testberechtigung.")
        return {"stopped_at": existing.stopped_at, "already_stopped": True}
    stamp = int(now())
    if not trial.starts <= stamp < trial.ends:
        raise ValueError("Die private Testberechtigung ist nicht aktiv.")
    db.add(PilotTrialStop(family_id=family_id, trial_starts=trial.starts, stopped_at=stamp))
    audit(db, "local-operator", "trial.private_pilot_stopped", family_id)
    return {"stopped_at": stamp, "already_stopped": False}
