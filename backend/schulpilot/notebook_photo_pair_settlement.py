"""Read verified first-photo charges under the caller's existing transaction and fences."""
from sqlalchemy import func, select

from .db import CreditPurchase, Usage
from .notebook_photo_pair_guard import hold_fingerprint
from .notebook_photo_pair_ledger import valid_id


def first_photo_credit_coverage(db, reserved_usd_micros):
    """Check recorded credit headroom, not payment, allocation, or a fee estimate.

    Caller holds the established provider fence. This cannot promise later
    allocation: other usage can consume credit after the fence is released.
    The second-phase settled-receipt guard remains authoritative.
    """
    if type(reserved_usd_micros) is not int or reserved_usd_micros <= 0:
        return False
    available = db.scalar(select(func.coalesce(func.sum(
        CreditPurchase.credits_micros - CreditPurchase.consumed_micros), 0)).where(
            CreditPurchase.consumed_micros >= 0,
            CreditPurchase.consumed_micros < CreditPurchase.credits_micros))
    return type(available) is int and available >= reserved_usd_micros

def first_photo_charge(db, first_job_id, quote, scope):
    """Return all-in EUR micros, or None if absent, ambiguous, stale or not billed."""
    if not valid_id(first_job_id) or hold_fingerprint(quote, scope) is None:
        return None
    # Deliberately don't filter out malformed/foreign rows before checking
    # cardinality. A duplicate for the job must block, not pick a winner.
    rows = db.execute(select(
        Usage.family_id, Usage.child_id, Usage.function, Usage.provider,
        Usage.config_revision, Usage.status, Usage.settlement_version,
        Usage.cost_source, Usage.charged_eur_micros, Usage.reserved_eur_micros,
    ).where(Usage.job_id == first_job_id).limit(2)).all()
    if len(rows) != 1:
        return None
    (family, child, function, provider, revision, status, version, source, charge, reserved) = rows[0]
    if (family != scope.family_id or child != scope.child_id
            or function != "extract" or provider != "openrouter"
            or revision != quote.config_revision or status != "completed" or version != 1
            or source not in ("reported", "generation")
            or type(charge) is not int or type(reserved) is not int
            or not 0 <= charge <= reserved <= quote.first_eur_micros
            or reserved == 0):
        return None
    return charge


def claim_second_with_receipt(db, first_job_id, second_job_id, quote, scope):
    """Claim the pair exactly once in the same bound transaction as its verified charge.

    The caller must hold the existing photo authority fences, resolve the first
    job from its source receipt, and roll back if saving the reservation fails.
    """
    from .notebook_photo_pair_ledger import claim_second

    charge = first_photo_charge(db, first_job_id, quote, scope)
    if charge is None:
        return False
    return claim_second(db.connection(), first_job_id, second_job_id, quote, scope,
                        settled_first_eur_micros=charge)
