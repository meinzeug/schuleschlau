"""Fail closed when an image usage no longer matches its bound reservation."""
from fastapi import HTTPException
from sqlalchemy import select

from .db import Usage


class BillingBindingMismatch(HTTPException):
    def __init__(self, reason):
        self.reason = reason
        super().__init__(409, "Die Kostenbuchung muss vom Betreiber geprüft werden.")


def integrity(usage):
    telemetry = usage.telemetry if isinstance(usage.telemetry, dict) else {}
    value = telemetry.get("billing_integrity")
    return value if isinstance(value, dict) and value.get("state") == "quarantined" else None


def quarantine(db, job, result, reason):
    """Retain the original bucket holds; do not infer or correct their amount."""
    from .ai_accounting import identifier, integer
    from .security import audit

    db.flush()
    usage = db.scalar(select(Usage).where(Usage.job_id == job.id, Usage.child_id == job.child_id)
                      .with_for_update().execution_options(populate_existing=True))
    if not usage or usage.settlement_version:
        return
    source = getattr(result, "cost_source", None)
    cost = integer(getattr(result, "cost_micros", None)) if source in ("reported", "generation", "cancelled") else None
    raw = getattr(result, "telemetry", None)
    raw = raw if isinstance(raw, dict) else {}
    saved = dict(usage.telemetry) if isinstance(usage.telemetry, dict) else {}
    generation = identifier(raw.get("generation_id"))
    if generation:
        saved["generation_id"] = generation
    saved["billing_integrity"] = {"state": "quarantined", "reason": reason,
        "reported_cost_micros": cost, "reported_cost_source": source if cost is not None else None}
    usage.telemetry = saved
    usage.input_tokens = integer(getattr(result, "input_tokens", None))
    usage.output_tokens = integer(getattr(result, "output_tokens", None))
    usage.cost_micros, usage.cost_source = None, "unknown"
    usage.status, usage.settlement_version = "failed_unknown", 1
    audit(db, "system", "billing.reservation_quarantined", usage.id)
