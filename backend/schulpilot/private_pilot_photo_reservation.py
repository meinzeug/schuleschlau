"""Reconcile one photo check with the exact normal usage reservation."""

from sqlalchemy import select

from .db import Usage
from .model_routing import policy_hash, selection
from .private_pilot_credential import operator_record
from .private_pilot_exact_photo import exact_photo_proof


def approved_photo_reservation(db, job_id, prepared, *, purpose, boundary, load_record=operator_record):
    """No mutation or authority to send. Refresh the scope and reservation."""
    with db.no_autoflush:
        proof = exact_photo_proof(db, job_id, prepared, purpose=purpose, boundary=boundary, load_record=load_record)
        if proof is None:
            return None
        bound = proof.binding
        route = selection(prepared)
        if not route:
            return None
        rows = list(db.scalars(select(Usage).where(Usage.job_id == job_id).limit(2)
                               .execution_options(populate_existing=True)))
        if len(rows) != 1:
            return None
        usage = rows[0]
        if (usage.status != "reserved" or usage.settlement_version != 0
                or usage.function != "extract" or usage.family_id != bound.family_id
                or usage.child_id != bound.child_id or usage.provider != prepared.provider
                or usage.model != prepared.model or usage.config_revision != prepared.revision
                or usage.reserved_micros != proof.route.reserve_micros
                or usage.reservation_key != policy_hash([bound.family_id, bound.child_id, job_id, "extract"])
                or not isinstance(usage.route_snapshot, dict)
                or any(usage.route_snapshot.get(key) != value for key, value in route.items())):
            return None
        return proof
