"""Conservative, internal authority for the private pilot's two photo phases.

This is not called by current workers. Only after adding the actual call sites
may a matched decision be used, with full provider/runtime consent still in force.
"""
from dataclasses import dataclass, field

from .db import DB, Job, PrivatePilotGrant, ProviderConfig
from .private_pilot_calls import _Attempt, claim_photo_attempt, lock_photo_result, photo_attempt_ready
from .private_pilot_decision import PhotoDecision, matches_photo_decision
from .private_pilot_photo_scope import _identifier, photo_binding
from .private_pilot_policy import current_scope
from .private_pilot_route import RouteBinding, photo_route


@dataclass(frozen=True)
class PhotoDispatch:
    attempt: _Attempt
    decision: PhotoDecision
    route: RouteBinding


def _approved(db, family_id, job_id, prepared, decision):
    bound = photo_binding(db, job_id)
    if bound is None or bound.family_id != family_id or current_scope(db, *bound.purpose_key()) is None:
        return None
    current = db.get(ProviderConfig, 1, populate_existing=True)
    grant = db.get(PrivatePilotGrant, family_id, populate_existing=True)
    route = photo_route(bound.purpose, prepared, current) if current else None
    return (route, bound) if matches_photo_decision(grant, decision, route) else None


def claim_dispatch(family_id, job_id, prepared, decision, *, image_bytes, quote, expected_purpose):
    """Charge the full approved reservation once, not the smaller wire estimate.

    The only future caller is the exact prepared transport, after building the
    canonical quote. This method never sends HTTP and never accepts app input.
    A stop during this step may leave a conservative charge but cannot allow
    dispatch: the transport must also call ready_to_send immediately before HTTP.
    """
    if (not _identifier(family_id) or not _identifier(job_id) or not isinstance(quote, dict)
            or type(quote.get("projected_micros")) is not int
            or type(quote.get("reserved_micros")) is not int):
        return None
    with DB() as db:
        approval = _approved(db, family_id, job_id, prepared, decision)
    if approval is None:
        return None
    route, bound = approval
    if (route.purpose != expected_purpose or quote["reserved_micros"] != route.reserve_micros
            or not 0 < quote["projected_micros"] <= route.reserve_micros):
        return None
    attempt = claim_photo_attempt(family_id, job_id, route.reserve_micros, image_bytes=image_bytes,
                                  expected_binding=bound)
    if attempt is None or attempt.purpose != route.purpose:
        return None
    return PhotoDispatch(attempt, decision, route)


def ready_to_send(dispatch, prepared, *, image_bytes):
    if not isinstance(dispatch, PhotoDispatch):
        return False
    with DB() as db:
        approval = _approved(db, dispatch.attempt.family_id, dispatch.attempt.job_id, prepared, dispatch.decision)
    # No database lock is kept over a provider call. This is a linearization
    # boundary; a stop during an already-starting request can still incur cost.
    return (approval == (dispatch.route, dispatch.attempt.source)
            and photo_attempt_ready(dispatch.attempt, image_bytes=image_bytes))


def lock_dispatch_result(db, dispatch, prepared):
    """Use from the result write transaction before any other row lock."""
    if not isinstance(dispatch, PhotoDispatch) or not lock_photo_result(db, dispatch.attempt):
        return False
    return _approved(db, dispatch.attempt.family_id, dispatch.attempt.job_id, prepared,
                     dispatch.decision) == (dispatch.route, dispatch.attempt.source)


@dataclass
class PhotoTransport:
    """One local worker invocation, never an API payload or reusable token."""
    family_id: str
    job_id: str
    decision: PhotoDecision
    _used: bool = field(default=False, init=False)
    result_ticket: PhotoDispatch | None = field(default=None, init=False)

    def permit(self, prepared, *, image_bytes, quote, countercheck):
        if self._used:
            return False
        self._used = True
        expected = "notebook_countercheck" if countercheck else "notebook_first_read"
        scoped = claim_dispatch(self.family_id, self.job_id, prepared, self.decision,
                                image_bytes=image_bytes, quote=quote, expected_purpose=expected)
        if scoped is None or scoped.route.purpose != expected:
            return False
        if not ready_to_send(scoped, prepared, image_bytes=image_bytes):
            return False
        self.result_ticket = scoped
        return True

    def publication_job(self, db, prepared, *, countercheck):
        """Return the exact running job under the publication grant lock.

        Call before taking source, child or provider locks in the existing
        write transaction. None means discard the content, not the charge.
        The caller still applies its own source and CAS guards before commit.
        """
        ticket = self.result_ticket
        expected = "notebook_countercheck" if countercheck else "notebook_first_read"
        if (not db.in_transaction() or ticket is None
                or (ticket.attempt.family_id, ticket.attempt.job_id, ticket.route.purpose)
                != (self.family_id, self.job_id, expected)):
            return None
        if not lock_dispatch_result(db, ticket, prepared):
            return None
        job = db.get(Job, self.job_id, populate_existing=True)
        if (job is None or job.kind != "extract" or job.status != "running"
                or job.child_id != ticket.attempt.child_id):
            return None
        return job
