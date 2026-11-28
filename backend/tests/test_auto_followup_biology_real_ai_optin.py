"""Real-provider follow-up with a fixed synthetic biology source, opt-in only."""
import io
import os

import pytest
from PIL import Image, ImageDraw, ImageFont
from schulpilot.db import DB, Child
from test_auto_followup_real_ai_optin import run_real_followup

pytestmark = pytest.mark.skipif(
    os.getenv("SCHOOLSCHLAU_ISOLATED_BIOLOGY_REAL_AI") != "1",
    reason="Explicit opt-in required for isolated paid-provider integration",
)

LINES = (
    "KÜNSTLICHER TEST – KEINE KINDERDATEN",
    "Biologie: Pflanzen und Fotosynthese",
    "Pflanzen nehmen Wasser mit ihren Wurzeln auf.",
    "Das Wasser gelangt durch den Stängel zu den Blättern.",
    "Die Blätter nehmen Kohlenstoffdioxid aus der Luft auf.",
    "Der grüne Blattfarbstoff nimmt Lichtenergie auf.",
    "Mit Lichtenergie stellt die Pflanze aus Wasser und",
    "Kohlenstoffdioxid bei der Fotosynthese Zucker her.",
    "Dabei entsteht Sauerstoff, der an die Luft gelangt.",
    "Den Zucker nutzt die Pflanze für Wachstum und Energie.",
    "Ohne Licht läuft die Fotosynthese nicht ab.",
    "Wurzeln: Wasseraufnahme aus dem Boden.",
    "Blätter: Lichtaufnahme und Gasaustausch mit der Luft.",
    "Der Stängel verbindet Wurzeln und Blätter miteinander.",
    "Fotosynthese ist die Herstellung von Zucker in Pflanzen.",
    "Wasser und Kohlenstoffdioxid sind Ausgangsstoffe.",
)


def artificial_biology_page():
    image = Image.new("RGB", (1650, 1800), "white")
    draw = ImageDraw.Draw(image)
    font = ImageFont.truetype("DejaVuSans.ttf", 38)
    for index, line in enumerate(LINES):
        draw.text((65, 65 + 102 * index), line, font=font, fill="black")
    output = io.BytesIO()
    image.save(output, "JPEG", quality=94)
    return output.getvalue()


def test_fixed_biology_photo_to_real_automatic_followup(api, household):
    _, child = household
    with DB.begin() as db:
        db.get(Child, child["id"]).subjects = ["Biologie"]

    def check(followup):
        assert len(followup.questions) >= 2

    run_real_followup(api, household, photo=artificial_biology_page(),
        expected_sha="498c8a83a295782a70e399d41fa21e838be3e1e4ad07d9d1518c5ed2dbcd3fc1", subject="Biologie", assert_followup=check)
