"""Read verified first-photo charges under the caller's existing transaction and fences."""
from fractions import Fraction
from math import ceil

from sqlalchemy import select

from .child_cost_controls import convert
from .db import CreditPurchase, Usage
from .notebook_photo_pair_guard import hold_fingerprint
from .notebook_photo_pair_ledger import valid_id


def bounded_photo_credit_coverage(db, phases, fx_quote):
    """Check current verified lots before sending, never promise later allocation.

    Actual allocation is FIFO. Unrelated usage can advance the FIFO position
    before settlement, so bound any allocation across the currently open lots.
    Apply the same separate upward EUR conversions as the accounting ledger.
    """
    if not phases or any(type(usd) is not int or usd <= 0 or type(eur) is not int or eur <= 0
                         for usd, eur in phases):
        return False
    lots = db.execute(select(
        CreditPurchase.credits_micros, CreditPurchase.consumed_micros,
        CreditPurchase.fee_micros, CreditPurchase.allocated_fee_micros,
    ).where(CreditPurchase.consumed_micros < CreditPurchase.credits_micros)
        .limit(129)).all()
    if not lots or len(lots) > 128:
        return False
    selectable = []
    for principal, used, fee, allocated in lots:
        if (not all(type(v) is int for v in (principal, used, fee, allocated))
                or not 0 <= used < principal or fee < 0 or allocated != fee * used // principal):
            return False
        selectable.append((Fraction(fee, principal), principal - used))
    if sum(remaining for _, remaining in selectable) < sum(usd for usd, _ in phases):
        return False
    selectable.sort(reverse=True)
    fee_lots = sum(rate > 0 for rate, _ in selectable)
    for usd, ceiling in phases:
        # Fill highest-rate lots first for the maximal fractional fee. Actual
        # fee attribution is a difference of floors per lot; each positive
        # lot can round its share up by less than one USD micro.
        remaining = usd
        worst = Fraction()
        for rate, available in selectable:
            take = min(available, remaining)
            worst += take * rate
            remaining -= take
            if not remaining:
                break
        fee_bound = ceil(worst) + max(0, min(fee_lots, usd) - 1)
        if convert(usd, fx_quote) + convert(fee_bound, fx_quote) > ceiling:
            return False
    return True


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
