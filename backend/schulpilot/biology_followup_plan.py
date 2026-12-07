"""New fact-bound follow-up for the narrow verified photosynthesis entry.

The planner is deliberately ineligible if any other same-day prompt exists.
Nothing is substituted after an invalid provider response.
"""
import copy

from .biology_entry_plan import REVISION as ENTRY_REVISION
from .biology_photosynthesis_facts import source_facts
from .package_prepared_graphics import _digest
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



LONGER_REVISION = "photosynthesis-followup-longer-1"
_LONGER_SECOND_HINTS = {
    "light_pigment": "Vergleiche, was der Blattfarbstoff laut Heft mit Licht macht. Achte auf das Wort „keine“.",
    "water_stem": "Zeichne Wurzeln, Stängel und Blätter. Verfolge den Wasserweg und vergleiche die Richtung der Antworten.",
    "carbon_leaves": "Unterstreiche im Heft den Pflanzenteil im Satz über das Gas. Vergleiche ihn mit den drei Optionen.",
    "light_needed": "Schau im Satz auf das Wort nach „Fotosynthese“. Prüfe, welche Wirkung dort beschrieben wird.",
    "inputs": "Unterscheide im Heft Stoffe vor und nach der Fotosynthese. Gesucht sind die Stoffe vor dem Vorgang.",
}
_LONGER_EXTRAS = (
    ("carbon_leaves", "Welcher Pflanzenteil nimmt Kohlenstoffdioxid aus der Luft auf?",
     ("Die Wurzeln", "Der Stängel", "Die Blätter"), 2,
     "Suche im Heft den Satz über Kohlenstoffdioxid aus der Luft."),
    ("light_needed", "Was passiert mit der Fotosynthese, wenn der Pflanze Licht fehlt?",
     ("Sie läuft nicht ab.", "Sie läuft unverändert weiter.", "Sie läuft schneller ab."), 0,
     "Suche im Heft den Satz, der mit „Ohne Licht“ beginnt."),
    ("inputs", "Welche beiden Stoffe braucht die Pflanze als Ausgangsstoffe für die Fotosynthese?",
     ("Zucker und Wasser", "Wasser und Kohlenstoffdioxid", "Zucker und Sauerstoff"), 1,
     "Suche im Heft nach dem Wort „Ausgangsstoffe“."),
)


def longer_plan(payload, previous, *, prior_sources):
    """Plan a longer round without changing dispatch, graphics or saved rounds.

    A longer plan is only a local candidate. It cannot replace a two-task
    request or use a different page to complete the selected revision.
    """
    block = payload.get("study_block") or {}
    count = block.get("question_count")
    if type(count) is not int or count not in (3, 4, 5):
        return None
    scoped = {**payload, "study_block": {**block, "question_count": 2}}
    entry = prepare(scoped, previous, prior_sources=prior_sources)
    if entry is scoped:
        return None
    plan = entry["biology_followup_plan"]
    context = payload["visual_context"]
    references = [row for row in context.get("references", []) if row.get("id") == REFERENCE]
    if len(references) != 1:
        return None
    reference = references[0]
    if (reference.get("subject") != "Biologie" or type(reference.get("version")) is not int
            or reference["version"] < 1 or not isinstance(reference.get("digest"), str)
            or not reference["digest"]):
        return None
    matches = [row for row in context.get("sources", []) if row.get("ref") == plan["source_ref"]]
    if len(matches) != 1 or not isinstance(plan["source_ref"], str) or not plan["source_ref"]:
        return None
    source = matches[0]
    material, revision = source.get("material_id"), source.get("revision")
    if not isinstance(material, str) or not material or type(revision) is not int or revision < 1:
        return None
    needed = count - 2
    for base in bases(source["content"]):
        facts = {}
        for fact in source_facts(source["content"], base["source_excerpt"]):
            facts.setdefault(fact["id"], fact["quote"])
        if not {"water_roots", "sugar_use", "water_stem", "light_pigment"} <= facts.keys():
            continue
        extras = [extra for extra in _LONGER_EXTRAS if extra[0] in facts][:needed]
        if len(extras) != needed:
            continue
        tasks = [{**task, "hints": [*task["hints"], _LONGER_SECOND_HINTS[key]],
                  "fact_id": key, "source_excerpt": facts[key]}
                 for task, key in zip(plan["tasks"], ("light_pigment", "water_stem"), strict=True)]
        for fact_id, prompt, options, correct, hint in extras:
            tasks.append({"id": f"q{len(tasks) + 1}", "type": "choice", "prompt": prompt,
                          "answer": options[correct], "options": list(options), "accepted": [],
                          "hints": [hint, _LONGER_SECOND_HINTS[fact_id]], "fact_id": fact_id, "source_excerpt": facts[fact_id]})
        return {"revision": LONGER_REVISION, "entry_revision": ENTRY_REVISION,
                "source_ref": source["ref"], "source_material_id": material, "source_revision": revision,
                "source_digest": _digest(source["content"]),
                "reference": {key: reference[key] for key in ("id", "version", "digest")}, "tasks": tasks}
    return None


def validate_longer_plan(saved, payload, previous, *, prior_sources):
    """Match the whole local plan against fresh scope and evidence.

    The caller must reload authorized sources and history; the digest is an
    equality check, not an authorization or a signature.
    """
    expected = longer_plan(payload, previous, prior_sources=prior_sources)
    try:
        valid = isinstance(saved, dict) and expected is not None and _digest(saved) == _digest(expected)
    except (TypeError, ValueError):
        valid = False
    if not valid:
        raise ValueError("Der vorbereitete längere Biologielernweg ist nicht mehr gültig.")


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


def plan_light_transfer(saved, payload, previous, *, prior_sources, previous_attempt, seen_prompts):
    """Prepare a separate same-concept candidate, not an assessment or a saved round.

    The caller must reload authorized source data and the exact latest attempt
    of this round. This pure planner is not wired into the learner API.
    """
    try:
        validate_longer_plan(saved, payload, previous, prior_sources=prior_sources)
    except ValueError:
        return None
    if not isinstance(previous_attempt, dict) or not isinstance(seen_prompts, (list, tuple)):
        return None
    original = next((task for task in saved["tasks"] if task["fact_id"] == "light_needed"), None)
    if (original is None or previous_attempt.get("question_id") != original["id"]
            or previous_attempt.get("outcome") != "correct" or previous_attempt.get("assisted") is not True):
        return None
    if not all(isinstance(prompt, str) for prompt in seen_prompts):
        return None
    prompt = ("Zwei gleiche Pflanzen haben genug Wasser und Kohlenstoffdioxid. "
              "Eine steht im Licht, die andere in völliger Dunkelheit. Bei welcher ist Fotosynthese möglich?")
    if " ".join(prompt.casefold().split()) in {" ".join(value.casefold().split()) for value in seen_prompts}:
        return None
    return {
        "revision": "photosynthesis-light-transfer-1",
        "source_material_id": saved["source_material_id"], "source_revision": saved["source_revision"],
        "source_digest": saved["source_digest"], "parent_plan_digest": _digest(saved),
        "previous_question_id": original["id"], "source_excerpt": original["source_excerpt"],
        "question": {
            "id": "q1", "type": "choice", "prompt": prompt,
            "answer": "Nur bei der Pflanze im Licht.",
            "options": ["Bei beiden Pflanzen.", "Nur bei der Pflanze im Licht.",
                        "Nur bei der Pflanze in der Dunkelheit."],
            "accepted": [],
        },
    }
