"""Test-only transport rejects unexpected inputs before producing a reading."""

from hashlib import sha256
from types import SimpleNamespace

import pytest
from photo_browser_processing_fixture import MixedFractionReading


@pytest.mark.parametrize("defect", ["job", "bytes", "model", "fixture", "repeat"])
def test_mixed_fraction_reading_accepts_one_exact_regular_extraction(defect):
    data = b"normalized artificial photo bytes"
    reading = MixedFractionReading(sha256(data).hexdigest())
    config = SimpleNamespace(model="synthetic-mock-model")
    if defect == "repeat":
        reading(config, "extract", {}, data)
    with pytest.raises(AssertionError):
        reading(
            SimpleNamespace(model="unexpected") if defect == "model" else config,
            "package" if defect == "job" else "extract",
            {},
            b"different" if defect == "bytes" else data,
            synthetic_fixture=defect == "fixture",
        )
    assert reading.calls == (1 if defect == "repeat" else 0)


def test_mixed_fraction_reading_marks_uncertainty_and_never_charges():
    data = b"normalized artificial photo bytes"
    reading = MixedFractionReading(sha256(data).hexdigest())
    result = reading(SimpleNamespace(model="synthetic-mock-model"), "extract", {}, data)
    assert reading.calls == 1
    assert "9/4 = 2 + 1/4" in result.data["content"]
    assert result.data["uncertainties"]
    assert result.cost_micros == 0
