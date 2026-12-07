"""Artificial source sentences only; no provider calls or pupil data."""
import pytest
from schulpilot.biology_photosynthesis_facts import REVISION, source_facts, supports_anchor

PROCESS = ("Mit Lichtenergie stellt die Pflanze aus Wasser und Kohlenstoffdioxid bei der Fotosynthese Zucker her.\n"
           "Dabei entsteht Sauerstoff, der an die Luft gelangt.")
WATER = "Pflanzen nehmen Wasser mit ihren Wurzeln auf."
PIGMENT = "Der grüne Blattfarbstoff nimmt Lichtenergie auf."
SUGAR = "Den Zucker nutzt die Pflanze für Wachstum und Energie."
CONTENT = "\n\n".join([WATER, PIGMENT, PROCESS, SUGAR])


def test_source_facts_are_versioned_literal_and_bound_to_the_same_process_source():
    facts = source_facts(CONTENT, PROCESS)
    assert {(f["id"], f["quote"], f["revision"]) for f in facts} == {
        ("water_roots", WATER, REVISION), ("light_pigment", PIGMENT, REVISION), ("sugar_use", SUGAR, REVISION)}
    assert supports_anchor(CONTENT, PROCESS, WATER)
    assert supports_anchor(CONTENT, PROCESS, PIGMENT)
    assert supports_anchor(CONTENT, PROCESS, "Dabei entsteht Sauerstoff, der an die Luft gelangt.")
    assert not supports_anchor(CONTENT.replace(PROCESS, ""), PROCESS, WATER)
    assert not supports_anchor(CONTENT, PROCESS, "Der Zellkern steuert die Fotosynthese.")
    assert not supports_anchor(CONTENT, PROCESS, "Der grüne Blattfarbstoff")


@pytest.mark.parametrize("statement", [
    "Pflanzen nehmen kein Wasser mit ihren Wurzeln auf.",
    "Falsch: Pflanzen nehmen Wasser mit ihren Wurzeln auf.",
    "Das ist falsch.\nPflanzen nehmen Wasser mit ihren Wurzeln auf.",
    "Ein Fehler: Pflanzen nehmen Wasser mit ihren Wurzeln auf.",
    f"Stimmt diese Behauptung: {WATER}",
    f"Diskutiere mit deiner Gruppe: {WATER}",
    f"Beispiel für eine unbewiesene Aussage: {WATER}",
    f"„{WATER}“",
    f"{WATER}?",
    f"{WATER} Das ist nicht richtig.",
    f"Markiere die richtige Aussage:\n{WATER}",
    WATER + " Diese Aussage ist falsch.",
    "Der grüne Blattfarbstoff nimmt keine Lichtenergie auf.",
    "Den Zucker nutzt die Pflanze nicht für Wachstum und Energie.",
])
def test_negated_or_retracted_fact_cannot_be_a_supported_anchor(statement):
    content = PROCESS + "\n\n" + statement
    assert not source_facts(content, PROCESS)
    assert not supports_anchor(content, PROCESS, statement)
    assert not supports_anchor(content, PROCESS, WATER)


def test_standalone_facts_can_share_a_line_or_follow_a_heading():
    content = f"{PROCESS}\n\nWas die Pflanze braucht\n  {WATER} {PIGMENT}"
    assert [fact["id"] for fact in source_facts(content, PROCESS)] == ["water_roots", "light_pigment"]
