"""Select bounded photo transport without falling back for an enrolled family."""
from .db import Child, Job, PrivatePilotGrant
from .private_pilot_decision import decode_operator_record
from .private_pilot_dispatch import PhotoTransport
from .private_pilot_photo_scope import _identifier, photo_binding
from .private_pilot_policy import current_scope


class PrivatePhotoNotPermitted(Exception):
    """No provider call permitted; the worker should retain the original photo."""


def select_photo_transport(db, job_id, *, countercheck, operator_record):
    """Prepare a scoped context from persisted child/job lineage.

    None preserves the existing path only for a valid extraction job whose
    family has never received a private-pilot grant (or unrelated job kinds).
    A grant row, even if stopped or stale, must never authorize normal fallback.
    The read-only operator record must come from protected configuration, not
    the job payload. This function performs no storage access or HTTP itself.
    Caller must still run original session and authority checks.
    """
    with db.no_autoflush:
        job = db.get(Job, job_id, populate_existing=True) if _identifier(job_id) else None
        if not job or job.status != "running":
            raise PrivatePhotoNotPermitted()
        if job.kind != "extract":
            return None
        child = db.get(Child, job.child_id, populate_existing=True)
        if child is None:
            raise PrivatePhotoNotPermitted()
        grant = db.get(PrivatePilotGrant, child.family_id, populate_existing=True)
        if grant is None:
            return None
        expected = "notebook_countercheck" if countercheck else "notebook_first_read"
        bound = photo_binding(db, job_id)
        if (bound is None or bound.purpose_key() != (child.family_id, child.id, expected)
                or current_scope(db, *bound.purpose_key()) is None):
            raise PrivatePhotoNotPermitted()
        decision = decode_operator_record(operator_record, grant)
        if decision is None:
            raise PrivatePhotoNotPermitted()
        return PhotoTransport(child.family_id, job_id, decision)
