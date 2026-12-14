"""Synthetic source/cost bindings; no dispatch or retained user data."""
from dataclasses import replace

import pytest
from schulpilot.notebook_photo_pair_guard import PhotoScope, fits_second_read, hold_fingerprint
from schulpilot.notebook_photo_pair_quote import Quote

QUOTE = Quote("luna", "sol", 1_800_000, 1_800_000, 3, "d" * 64)
SOURCE = PhotoScope("a" * 32, "b" * 32, "c" * 32, 1, "e" * 64)


def test_second_read_accepts_exact_limit_and_refuses_a_microunit_over():
    hold = hold_fingerprint(QUOTE, SOURCE)
    assert hold and fits_second_read(QUOTE, SOURCE, hold, settled_first_eur_micros=1_800_000)
    assert not fits_second_read(QUOTE, SOURCE, hold, settled_first_eur_micros=1_800_001)
    assert hold_fingerprint(replace(QUOTE, second_eur_micros=1_800_001), SOURCE) is None


@pytest.mark.parametrize("charge", [None, -1, True, 0.0, "0"])
def test_missing_or_unconfirmed_receipts_do_not_authorize_second_read(charge):
    assert not fits_second_read(QUOTE, SOURCE, hold_fingerprint(QUOTE, SOURCE),
                                settled_first_eur_micros=charge)


@pytest.mark.parametrize("change", [{"material_revision": 2}, {"normalized_photo_sha256": "f" * 64},
                                    {"child_id": "1" * 32}, {"family_id": "2" * 32}])
def test_exact_source_is_bound(change):
    assert not fits_second_read(QUOTE, replace(SOURCE, **change), hold_fingerprint(QUOTE, SOURCE),
                                settled_first_eur_micros=500)


def test_route_revision_change_fails_with_the_same_price():
    hold = hold_fingerprint(QUOTE, SOURCE)
    assert not fits_second_read(replace(QUOTE, config_revision=4), SOURCE, hold,
                                settled_first_eur_micros=500)
