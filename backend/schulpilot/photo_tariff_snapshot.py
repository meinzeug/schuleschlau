"""Read the operator's bounded, public-only price snapshot without network I/O."""
import json
import os
import stat
from datetime import datetime, timezone

from .photo_tariff_binding import binding, verify_binding
from .photo_tariff_pair_book import PhotoTariffPairBook, PhotoTariffRecord

TARIFF_DIRECTORY = "/etc/schulpilot"
TARIFF_FILENAME = "photo-tariff.json"
TARIFF_PATH = f"{TARIFF_DIRECTORY}/{TARIFF_FILENAME}"
_MAX_BYTES = 65536
_MODELS = frozenset({"openai/gpt-6-luna", "openai/gpt-6.1-sol"})
_FIELDS = {"model_id", "tag", "name", "max_prompt_tokens", "max_completion_tokens", "pricing"}


def _unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate tariff field")
        result[key] = value
    return result


def book_from_snapshot(data, *, original_pins=None, now=None):
    """Build fresh observations, retaining the original pins on resumed work."""
    if type(data) is not bytes or not 1 <= len(data) <= _MAX_BYTES:
        raise ValueError("Invalid public tariff snapshot size")
    now = now or datetime.now(timezone.utc)
    snapshot = json.loads(data, object_pairs_hook=_unique_pairs)
    if (type(snapshot) is not dict or set(snapshot) != {"version", "observed_at", "endpoints"}
            or type(snapshot["version"]) is not int or snapshot["version"] != 1
            or type(snapshot["endpoints"]) is not list or len(snapshot["endpoints"]) != len(_MODELS)
            or (original_pins is not None and (type(original_pins) is not dict or set(original_pins) != _MODELS))):
        raise ValueError("Invalid public tariff snapshot")
    observed_at = datetime.fromisoformat(snapshot["observed_at"])
    records = {}
    for ep in snapshot["endpoints"]:
        if type(ep) is not dict or set(ep) != _FIELDS:
            raise ValueError("Unexpected endpoint metadata")
        model = ep["model_id"]
        if model not in _MODELS or model in records:
            raise ValueError("Duplicate or unknown model tariff")
        pin = binding(ep, observed_at=observed_at, now=now)
        if original_pins is not None:
            pin = original_pins[model]
            verify_binding(pin, ep, latest_at=observed_at, now=now)
        records[model] = PhotoTariffRecord(json.dumps(ep, sort_keys=True), json.dumps(pin, sort_keys=True), observed_at)
    return PhotoTariffPairBook(tuple(records[m] for m in sorted(records)))


def read_snapshot(path):
    """Read only a bounded root-owned file, never a link or streaming device."""
    if path != TARIFF_PATH:
        raise ValueError("Unapproved photo tariff snapshot path")
    directory = os.open(TARIFF_DIRECTORY, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        trusted = os.fstat(directory)
        if trusted.st_uid != 0 or trusted.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
            raise ValueError("Untrusted photo tariff directory")
        fd = os.open(TARIFF_FILENAME, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=directory)
        with os.fdopen(fd, "rb") as file:
            meta = os.fstat(file.fileno())
            if (not stat.S_ISREG(meta.st_mode) or meta.st_uid != 0 or meta.st_nlink != 1
                    or meta.st_mode & (stat.S_IWGRP | stat.S_IWOTH)
                    or not 1 <= meta.st_size <= _MAX_BYTES):
                raise ValueError("Untrusted photo tariff file")
            data = file.read(_MAX_BYTES + 1)
            if len(data) != meta.st_size:
                raise ValueError("Photo tariff snapshot changed while being read")
            return data
    finally:
        os.close(directory)


def pinned_models(book):
    """Return only public bindings for Usage; no credentials or user content."""
    return {json.loads(r.endpoint_json)["model_id"]: json.loads(r.pin_json) for r in book.records}
