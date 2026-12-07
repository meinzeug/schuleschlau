"""Render only the verified facts; no generated prose is needed."""

from .biology_followup_plan import CORE, validate_longer_plan
from .schemas import UnitOutput

INTRODUCTION = ("Lies jede Frage und vergleiche die Antworten mit deinem Heft. "
                "Wähle die Aussage, die zur passenden Stelle im Heft passt.")


def render_longer_unit(saved, payload, previous, *, prior_sources):
    """Build the private round content after checking the exact local plan.

    The caller must reload authorized history and sources. This preview
    neither persists a round nor creates a provider request or learning event.
    Every solution explanation is the complete, verified source sentence.
    """
    validate_longer_plan(saved, payload, previous, prior_sources=prior_sources)
    return UnitOutput.model_validate({
        "subject": payload["required_subject"], "topic": payload["required_topic"],
        "explanation": INTRODUCTION,
        "questions": [{**{key: task[key] for key in CORE}, "hints": task["hints"],
                       "explanation": task["source_excerpt"]} for task in saved["tasks"]],
    }).model_dump(mode="json")
