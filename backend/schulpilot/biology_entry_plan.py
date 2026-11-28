"""Two bounded first-entry questions from one fully confirmed photo source.

These fixed examples are eligible only for a child's first generated round.
They do not import outside facts, replace prerequisite probes, or repair output.
"""
from .biology_photosynthesis_facts import source_facts
from .package_prepared_photosynthesis import TERM, bases

REVISION = "photosynthesis-entry-plan-1"


def fixed_tasks(prefix):
    return [
        {"id": "prior_" + prefix + "_1", "role": "prior_check", "type": "short",
         "prompt": "Mit welchem Teil nimmt die Pflanze bei der Fotosynthese Wasser auf?",
         "answer": "Wurzeln", "options": [], "accepted": [],
         "hints": ["Suche im Heft den Satz zur Wasseraufnahme. Welcher Pflanzenteil wird genannt?"]},
        {"id": "main_" + prefix + "_1", "role": "practice", "type": "short",
         "prompt": "Wofür nutzt die Pflanze den Zucker aus der Fotosynthese?",
         "answer": "Wachstum und Energie", "options": [], "accepted": [],
         "hints": ["Suche im Heft den Satz über die Nutzung von Zucker. Dort stehen zwei Zwecke."]},
    ]


def with_first_entry(payload, previous):
    if type(payload.get("package_partition")) is not int or previous:
        return payload
    groups = payload.get("selected_groups") or []
    entry = payload.get("learning_entry") or {}
    units = entry.get("units") or []
    if (len(groups) != 1 or len(units) != 1 or groups[0].get("subject") != "Biologie"
            or units[0].get("group_id") != groups[0].get("id")
            or units[0].get("entry_mode") != "source_probe" or units[0].get("probes")
            or units[0].get("allocation_version") != 2):
        return payload
    context = payload.get("visual_context") or {}
    if not context.get("required"):
        return payload
    matching_refs = [ref for ref in context.get("references", []) if ref.get("id") == "biology.photosynthesis.exchange"
        and ref.get("subject") == "Biologie" and type(ref.get("version")) is int and ref.get("digest")]
    if not matching_refs:
        return payload
    for source in context.get("sources", []):
        content = source.get("content")
        if (source.get("subject") != "Biologie" or source.get("group_id") != groups[0]["id"]
                or source.get("source_type") or not isinstance(content, str) or not TERM.search(content)):
            continue
        for base in bases(content):
            facts = {fact["id"] for fact in source_facts(content, base["source_excerpt"])}
            if not {"water_roots", "sugar_use"} <= facts:
                continue
            plan = units[0]
            prefix = plan.get("prefix")
            if not isinstance(prefix, str) or not prefix:
                return payload
            tasks = fixed_tasks(prefix)
            fixed = {"revision": REVISION, "source_ref": source["ref"], "tasks": tasks}
            return {**payload, "learning_entry": {**entry, "units": [{**plan, "biology_first_entry": fixed}]}}
    return payload
