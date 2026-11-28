"""New fact-bound follow-up for the narrow verified photosynthesis entry.

The planner is deliberately ineligible if any other same-day prompt exists.
Nothing is substituted after an invalid provider response.
"""
import copy

from .biology_entry_plan import REVISION as ENTRY_REVISION
from .biology_photosynthesis_facts import source_facts
from .package_prepared_photosynthesis import REFERENCE, bases, study_scope

REVISION = "photosynthesis-followup-plan-1"
ENTRY_PROMPTS = (
    "Mit welchem Teil nimmt die Pflanze bei der Fotosynthese Wasser auf?",
    "Wofür nutzt die Pflanze den Zucker aus der Fotosynthese?",
)
CORE = ("id", "type", "prompt", "answer", "options", "accepted")


def fixed_tasks():
    return [
        {"id": "q1", "type": "choice", "prompt":
            "Welche Aussage erklärt, wie Lichtenergie die Fotosynthese der Pflanze unterstützt?",
         "options": ["Der grüne Blattfarbstoff nimmt Lichtenergie auf.",
             "Der grüne Blattfarbstoff nimmt keine Lichtenergie auf.",
             "Ohne Licht läuft die Fotosynthese schneller ab."],
         "answer": "Der grüne Blattfarbstoff nimmt Lichtenergie auf.", "accepted": [],
         "hints": ["Suche im Heft den Satz zur Lichtenergie. Welche Aussage passt dazu?"]},
        {"id": "q2", "type": "choice", "prompt":
            "Wie gelangt Wasser bei der Pflanze zu den Blättern für die Fotosynthese?",
         "options": ["Das Wasser gelangt von den Blättern durch den Stängel zu den Wurzeln.",
             "Das Wasser gelangt durch den Stängel zu den Blättern.",
             "Das Wasser gelangt ausschließlich aus der Luft direkt in die Blätter."],
         "answer": "Das Wasser gelangt durch den Stängel zu den Blättern.", "accepted": [],
         "hints": ["Suche im Heft den Satz zum Wasserweg. Vergleiche die Richtungen."]},
    ]


def prepare(payload, previous, *, prior_sources):
    block = payload.get("study_block") or {}
    context = payload.get("visual_context") or {}
    if (not study_scope(payload) or block.get("question_count") != 2 or not context.get("required")
            or not isinstance(previous, list) or len(previous) != 2 or set(previous) != set(ENTRY_PROMPTS)
            or not any(ref.get("id") == REFERENCE and ref.get("subject") == "Biologie"
                       and type(ref.get("version")) is int and ref.get("digest")
                       for ref in context.get("references", []))):
        return payload
    for source in context.get("sources", []):
        content = source.get("content")
        if (source.get("subject") != "Biologie" or source.get("group_id") is not None
                or source.get("source_type") or not isinstance(content, str)
                or (source.get("material_id"), source.get("revision")) not in prior_sources):
            continue
        for base in bases(content):
            facts = {fact["id"]: fact["quote"] for fact in source_facts(content, base["source_excerpt"])}
            if not {"water_roots", "sugar_use", "water_stem", "light_pigment"} <= facts.keys():
                continue
            tasks = fixed_tasks()
            briefs = [{"number": index + 1, "action": "Verstehen",
                       "source_excerpt": facts[key]} for index, key in enumerate(("light_pigment", "water_stem"))]
            return {**payload, "study_block": {**block, "tasks": briefs},
                "biology_followup_plan": {"revision": REVISION, "entry_revision": ENTRY_REVISION,
                    "source_ref": source["ref"], "tasks": tasks}}
    return payload



def bind_schema(schema, plan, *, indexed):
    """Bind two fixed choice questions without weakening reasoning-stage rules."""
    definition = schema["$defs"].get("PracticeQuestion") or schema["$defs"]["Question"]
    formats = definition.get("anyOf", [copy.deepcopy(definition)])
    branches = []
    for task in plan["tasks"]:
        for variant in formats:
            props = variant.get("properties", {})
            if "choice" not in props.get("type", {}).get("enum", []):
                continue
            branch = copy.deepcopy(variant)
            fields = branch["properties"]
            for key in ("id", "type", "prompt"):
                fields[key]["enum"] = [task[key]]
            fields["answer"]["enum"] = [task["options"].index(task["answer"]) if indexed else task["answer"]]
            fields["options"].update(minItems=3, maxItems=3)
            fields["options"]["items"]["enum"] = task["options"]
            fields["accepted"]["maxItems"] = 0
            fields["hints"].update(minItems=1, maxItems=1)
            fields["hints"]["items"]["enum"] = task["hints"]
            branches.append(branch)
    if len(branches) != len(plan["tasks"]):
        raise ValueError("Der vorabgeprüfte Biologielernweg passt nicht zum Aufgabenformat.")
    definition.clear()
    definition["anyOf"] = branches

def validate(payload, data):
    plan = payload.get("biology_followup_plan")
    if not plan:
        return
    if plan.get("revision") != REVISION or not isinstance(data, dict):
        raise ValueError("Ungültiger vorabgeprüfter Biologielernweg.")
    questions, tasks = data.get("questions"), plan.get("tasks")
    if (not isinstance(questions, list) or not isinstance(tasks, list) or len(questions) != len(tasks)
            or [{key: question.get(key) for key in CORE} for question in questions]
            != [{key: copy.deepcopy(task[key]) for key in CORE} for task in tasks]):
        raise ValueError("Der vorabgeprüfte Biologielernweg wurde verändert.")
    if any(question.get("hints") != task["hints"] for question, task in zip(questions, tasks, strict=True)):
        raise ValueError("Der vorbereitete Biologiehinweis wurde verändert.")
