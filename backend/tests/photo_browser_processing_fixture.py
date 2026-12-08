"""Single artificial OCR response for an observed, already saved browser upload."""

from hashlib import sha256

from schulpilot.providers import Result

MIXED_FRACTION_TEXT = (
    "Unechte Brüche als gemischte Zahlen darstellen. "
    "9 : 4 = 2 Rest 1. 9/4 = 2 + 1/4. "
    "Zwei volle Balken und ein Viertel. 7/4 = 1 + 3/4."
)


class MixedFractionReading:
    """Reject other jobs, other image bytes, and any second dispatch."""

    def __init__(self, normalized_digest):
        self.normalized_digest = normalized_digest
        self.calls = 0

    def __call__(self, config, function, payload, image_bytes=None, *, synthetic_fixture=False):
        assert self.calls == 0, "One simulated OCR dispatch is allowed"
        assert function == "extract" and synthetic_fixture is False
        assert config.model == "synthetic-mock-model"
        assert image_bytes and sha256(image_bytes).hexdigest() == self.normalized_digest
        self.calls += 1
        return Result(
            {
                "subject": "Mathematik",
                "topic": "Unechte Brüche als gemischte Zahlen",
                "content": MIXED_FRACTION_TEXT,
                "uncertainties": ["Künstlicher Prüffall: Abschrift vor dem Lernen vergleichen."],
                "homework": [],
            },
            10,
            20,
            0,
        )
