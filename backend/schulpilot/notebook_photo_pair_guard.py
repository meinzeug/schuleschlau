"""Pure checks for a pair hold; database locking and dispatch remain caller-owned."""
import re
from dataclasses import dataclass
from hmac import compare_digest

from .model_routing import PRIVATE_NOTEBOOK_MAX_EUR_MICROS, policy_hash
from .notebook_photo_pair_quote import Quote

_ID = re.compile(r"[0-9a-f]{32}")
_DIGEST = re.compile(r"[0-9a-f]{64}")


@dataclass(frozen=True)
class PhotoScope:
    family_id: str
    child_id: str
    material_id: str
    material_revision: int
    normalized_photo_sha256: str

    def digest(self):
        identifiers = (self.family_id, self.child_id, self.material_id)
        if (not all(isinstance(value, str) and _ID.fullmatch(value) for value in identifiers)
                or type(self.material_revision) is not int or self.material_revision < 1
                or not isinstance(self.normalized_photo_sha256, str)
                or not _DIGEST.fullmatch(self.normalized_photo_sha256)):
            return None
        return policy_hash([1, *identifiers, self.material_revision, self.normalized_photo_sha256])


def hold_fingerprint(quote, scope):
    """Fingerprint trusted database facts; not a signature or reservation."""
    if type(quote) is not Quote or type(scope) is not PhotoScope:
        return None
    if (type(quote.config_revision) is not int or quote.config_revision < 0
            or not isinstance(quote.plan_digest, str) or not _DIGEST.fullmatch(quote.plan_digest)
            or not all(type(value) is int and value > 0
                       for value in (quote.first_eur_micros, quote.second_eur_micros))
            or not quote.within_limit):
        return None
    scope_digest = scope.digest()
    if scope_digest is None:
        return None
    return policy_hash([1, scope_digest, quote.plan_digest, quote.config_revision,
                        quote.first_eur_micros, quote.second_eur_micros])


def fits_second_read(quote, scope, stored_hold_fingerprint, *, settled_first_eur_micros):
    """No second send if exact scope differs or the verified first bill is absent/too high."""
    current = hold_fingerprint(quote, scope)
    return (current is not None
            and isinstance(stored_hold_fingerprint, str)
            and _DIGEST.fullmatch(stored_hold_fingerprint) is not None
            and compare_digest(stored_hold_fingerprint, current)
            and type(settled_first_eur_micros) is int
            and 0 <= settled_first_eur_micros <= quote.first_eur_micros
            and settled_first_eur_micros + quote.second_eur_micros <= PRIVATE_NOTEBOOK_MAX_EUR_MICROS)
