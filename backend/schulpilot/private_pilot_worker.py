"""Common adapter for both stages of automatic photo checking."""
from .private_pilot_credential import operator_record
from .private_pilot_selection import PrivatePhotoNotPermitted, select_photo_transport
from .providers import ProviderError


def prepare_transport(db, job_id, *, countercheck):
    """Call after existing job/session checks; never read values from the payload."""
    try:
        # Keep a read-only credential loader behind the scoped selection call.
        # Ordinary jobs must not need or read a private pilot credential.
        return select_photo_transport(db, job_id, countercheck=countercheck, load_record=operator_record)
    except PrivatePhotoNotPermitted:
        raise ProviderError("Die Freigabe für diese Heftprüfung ist nicht mehr verfügbar. Das Foto bleibt gespeichert.") from None


def publication_job(db, job_id, prepared, transport, *, countercheck):
    """Call before taking source/account locks and before any result mutations."""
    from .db import Job

    if transport is None:
        return db.get(Job, job_id)
    if transport.job_id != job_id:
        raise ProviderError("Die Freigabe für diese Heftprüfung ist nicht mehr verfügbar. Das Foto bleibt gespeichert.")
    job = transport.publication_job(db, prepared, countercheck=countercheck)
    if job is None:
        raise ProviderError("Die Freigabe für diese Heftprüfung ist nicht mehr verfügbar. Das Foto bleibt gespeichert.")
    return job
