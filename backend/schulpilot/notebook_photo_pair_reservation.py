"""Checked connection between normal photo jobs and transactional pair holds."""
from dataclasses import dataclass

from fastapi import HTTPException
from sqlalchemy import select

from .config import settings
from .db import Job, Material, Usage
from .model_routing import features_for, select_route, selection
from .notebook_photo_pair_guard import PhotoScope, fits_second_read, hold_fingerprint
from .notebook_photo_pair_ledger import hold_pair, holds, valid_id
from .notebook_photo_pair_quote import ordinary_pair_quote
from .notebook_photo_pair_settlement import (
    bounded_photo_credit_coverage,
    claim_second_with_receipt,
    first_photo_charge,
)

PAIR_ADMISSION = "notebook_photo_pair_admission_v1"
TARIFF_PINS = "notebook_photo_tariff_pins_v1"


@dataclass(frozen=True)
class TariffAdmission:
    usd_micros: int
    eur_micros: int
    pins: dict
    dispatch: object = None


def stop_if_disabled(*, enabled, job):
    """Turning off intake must not send an admitted photo down the old path."""
    if not enabled and PAIR_ADMISSION in (job.payload or {}):
        raise HTTPException(409, "Die abgesicherte Foto-Doppelprüfung ist pausiert.")


def checked_reserved_usd(db, job, usage, provider_config, legacy_usd, *, queued=False):
    """Use the committed, revalidated bounded quote, never a Usage value alone."""
    snapshot = usage.route_snapshot if usage else None
    if not isinstance(snapshot, dict) or TARIFF_PINS not in snapshot:
        return legacy_usd
    stop_if_disabled(enabled=settings.notebook_photo_pair_budget_enabled, job=job)
    if not settings.notebook_photo_pair_budget_enabled or not (job.payload or {}).get(PAIR_ADMISSION):
        raise HTTPException(409, "Die abgesicherte Foto-Doppelprüfung ist pausiert.")
    admission = enforce_pair_reservation(db, usage.family_id, job.child_id, job.id, provider_config, dispatch=True, queued=queued)
    if not isinstance(admission, TariffAdmission) or admission.dispatch is None:
        raise HTTPException(409, "Die Foto-Tarifprüfung ist nicht verfügbar.")
    return admission.usd_micros


def enforce_pair_reservation(db, family_id, child_id, job_id, provider_config, *, dispatch=False, queued=False):
    """Call under child/provider locks, before the regular usage buckets are charged.

    Returns the phase ceiling in EUR micros or None for unrelated jobs.
    The calling reservation owns the transaction and must roll it back if
    any later rate-limit, authority or accounting check fails. For dispatch
    use read-only verification of the committed Usage and pair hold instead.
    """
    job = db.get(Job, job_id)
    payload = (job.payload or {}) if job else {}
    first_phase = "auto_review_origin" in payload
    second_phase = "material_check" in payload
    if not first_phase and not second_phase:
        return None

    def stop():
        raise HTTPException(409, "Die beiden Foto-Lesungen sind nicht sicher innerhalb von 3,60 € reservierbar.")

    if (provider_config is None or first_phase == second_phase
            or job.kind != "extract" or job.child_id != child_id):
        stop()
    binding = payload.get("auto_review_origin") if first_phase else payload.get("material_check")
    authority = binding if first_phase else binding.get("origin") if isinstance(binding, dict) else None
    if not isinstance(authority, dict) or authority.get("family_id") != family_id:
        stop()
    material_id = payload.get("material_id")
    if not valid_id(material_id):
        stop()
    material = db.get(Material, material_id, populate_existing=True)
    if (not material or material.child_id != child_id or material.purpose != "notebook"
            or material.confirmed or material.revision != payload.get("material_revision")):
        stop()
    scope = PhotoScope(family_id, child_id, material.id, material.revision, material.image_digest)
    if scope.digest() is None:
        stop()

    dispatch_use = None
    if dispatch:
        uses = db.scalars(select(Usage).where(Usage.job_id == job_id).limit(2)).all()
        if job.status != ("queued" if queued else "running") or len(uses) != 1:
            stop()
        dispatch_use = uses[0]
        if (dispatch_use.family_id != family_id or dispatch_use.child_id != child_id
                or dispatch_use.function != "extract" or dispatch_use.status != "reserved"
                or dispatch_use.settlement_version != 0
                or dispatch_use.config_revision != provider_config.revision
                or type(dispatch_use.reserved_eur_micros) is not int
                or not isinstance(dispatch_use.route_snapshot, dict)):
            stop()

    def committed(first_id, second_id, quote):
        hold = db.execute(select(holds.c.fingerprint, holds.c.second_job_id).where(
            holds.c.first_job_id == first_id,
            holds.c.family_id == family_id, holds.c.child_id == child_id,
            holds.c.material_id == scope.material_id, holds.c.material_revision == scope.material_revision,
            holds.c.first_eur_micros == quote.first_eur_micros,
            holds.c.second_eur_micros == quote.second_eur_micros,
        )).one_or_none()
        return (hold is not None and hold[0] == hold_fingerprint(quote, scope)
                and hold[1] == second_id)

    def price(*, source=None, features=None):
        from .photo_tariff_snapshot import book_from_snapshot, read_snapshot

        pins = source.get(TARIFF_PINS) if isinstance(source, dict) else None
        path = settings.notebook_photo_tariff_path
        if not path:
            if pins is not None:
                stop()
            book = None
        else:
            if source is not None and not isinstance(pins, dict):
                # Never re-price an in-flight legacy reservation.
                stop()
            try:
                book = book_from_snapshot(read_snapshot(path), original_pins=pins)
            except (OSError, ValueError, TypeError, KeyError, AttributeError):
                stop()
        return ordinary_pair_quote(provider_config, first_features=features, first_snapshot=source, tariff_book=book), book

    def admission(quote, book, second):
        ceiling = quote.second_eur_micros if second else quote.first_eur_micros
        if book is None:
            return ceiling
        import json

        from .photo_tariff_dispatch import PhotoTariffDispatch
        from .photo_tariff_snapshot import pinned_models

        usd = quote.second_usd_micros if second else quote.first_usd_micros
        pins = pinned_models(book)
        ticket = None
        if dispatch:
            if dispatch_use.reserved_micros != usd or dispatch_use.route_snapshot.get(TARIFF_PINS) != pins:
                stop()
            records = [r for r in book.records
                       if json.loads(r.endpoint_json)["model_id"] == dispatch_use.model]
            if len(records) != 1:
                stop()
            record = records[0]
            ticket = PhotoTariffDispatch(record.endpoint_json, record.pin_json, record.observed_at,
                                         material.image_digest, usd, second)
        return TariffAdmission(usd, ceiling, pins, ticket)

    def require_credit_coverage(quote, book, *, second_only=False):
        if book is None:
            return
        from .child_cost_controls import quote_for

        phases = [(quote.second_usd_micros, quote.second_eur_micros)]
        if not second_only:
            phases.insert(0, (quote.first_usd_micros, quote.first_eur_micros))
        if not bounded_photo_credit_coverage(db, phases, quote_for(provider_config)):
            raise HTTPException(
                409, "Die Foto-Prüfung wurde nicht gestartet. Der Guthabennachweis deckt die Kostenreserve nicht."
            )

    if first_phase:
        if dispatch:
            quote, book = price(source=dispatch_use.route_snapshot)
            if (not quote or not quote.within_limit or not committed(job_id, None, quote)
                    or not 0 < dispatch_use.reserved_eur_micros <= quote.first_eur_micros
                    or dispatch_use.model != dispatch_use.route_snapshot["route"]["model"]):
                stop()
            require_credit_coverage(quote, book)
            return admission(quote, book, False)
        quote, book = price(features=features_for(db, child_id, job_id))
        if not quote or not quote.within_limit:
            stop()
        require_credit_coverage(quote, book)
        if not hold_pair(db.connection(), job_id, quote, scope):
            stop()
        job.payload = {**payload, PAIR_ADMISSION: True}
        return admission(quote, book, False)

    first_id = binding.get("first_job_id")
    if not valid_id(first_id) or binding.get("image_digest") != material.image_digest:
        stop()
    first = db.get(Job, first_id, populate_existing=True)
    first_payload = (first.payload or {}) if first else {}
    if (not first or first.child_id != child_id or first.kind != "extract" or first.status != "completed"
            or first_payload.get("material_id") != material.id
            or first_payload.get("material_revision") != material.revision
            or first_payload.get("auto_review_origin") != authority or "material_check" in first_payload):
        stop()
    snapshots = db.execute(select(Usage.route_snapshot).where(Usage.job_id == first_id).limit(2)).all()
    if len(snapshots) != 1:
        stop()
    quote, book = price(source=snapshots[0][0])
    if not quote or not quote.within_limit:
        stop()
    require_credit_coverage(quote, book, second_only=True)
    if dispatch:
        second = select_route(provider_config, "extract", {"transcription_review": True})
        expected_route = selection(second)
        if (not committed(first_id, job_id, quote)
                or not 0 < dispatch_use.reserved_eur_micros <= quote.second_eur_micros
                or dispatch_use.model != second.model
                or any(dispatch_use.route_snapshot.get(k) != v for k, v in expected_route.items())
                or not fits_second_read(quote, scope, hold_fingerprint(quote, scope),
                                         settled_first_eur_micros=first_photo_charge(db, first_id, quote, scope))):
            stop()
    elif not claim_second_with_receipt(db, first_id, job_id, quote, scope):
        stop()
    if not dispatch:
        job.payload = {**payload, PAIR_ADMISSION: True}
    return admission(quote, book, True)
