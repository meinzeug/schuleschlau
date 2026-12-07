"""Private preview from a validated, exact-source simple-circuit plan."""
from .physics_circuit_followup_plan import validate_plan
from .schemas import UnitOutput

INTRODUCTION = ("Lies jede Frage und schau bei Bedarf auf die bestätigte Heftseite. "
                "Wähle die Antwort, die zu ihrem Inhalt passt.")
CORE = ("id", "type", "prompt", "answer", "options", "accepted", "hints")


def render(saved, payload, previous_prompts, *, prior_sources):
    """Build only from the verified plan, without dispatching or saving."""
    validate_plan(saved, payload, previous_prompts, prior_sources=prior_sources)
    return UnitOutput.model_validate({
        "subject": payload["required_subject"], "topic": payload["required_topic"],
        "explanation": INTRODUCTION,
        "questions": [{**{key: task[key] for key in CORE}, "explanation": task["source_excerpt"]}
                      for task in saved["tasks"]],
    }).model_dump(mode="json")
