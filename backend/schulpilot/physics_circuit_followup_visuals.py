"""The existing validated open-switch visual, bound to one exact task."""
import re

from .package_prepared_circuit import bases, prompt_pattern, validate
from .physics_circuit_followup_output import CORE, render
from .subject_content import Graphic

ERROR = "Das Schaubild passt nicht zur belegten Schalteraufgabe."


def open_switch_solution(saved, payload, previous_prompts, question, *, prior_sources):
    """Offer one solution-only scene using a freshly checked input context."""
    output = render(saved, payload, previous_prompts, prior_sources=prior_sources)
    task = next((task for task in saved["tasks"] if task["fact_id"] == "open_switch"), None)
    if task is None or not isinstance(question, dict):
        raise ValueError(ERROR)
    expected = next(row for row in output["questions"] if row["id"] == task["id"])
    if any(question.get(key) != expected[key] for key in (*CORE, "explanation")):
        raise ValueError(ERROR)
    anchor = saved["base_excerpt"]
    open_state = next((base for base in bases(anchor)
                       if base["variant"] == "open" and base["source_excerpt"] == anchor), None)
    if open_state is None:
        raise ValueError(ERROR)
    # The existing circuit rule additionally requires the state in the
    # actual question, not just in a drawing that happens to match the page.
    if not re.search(prompt_pattern({"block": open_state}), expected["prompt"]):
        raise ValueError(ERROR)
    graphic = Graphic.model_validate({**open_state, "disclosure": "solution"})
    source = payload["visual_context"]["sources"][0]
    validate(graphic, [source["content"]])
    return {"question_id": task["id"], "source_ref": saved["source_ref"],
            "reference": dict(saved["reference"]), "block": graphic.model_dump(mode="json")}
