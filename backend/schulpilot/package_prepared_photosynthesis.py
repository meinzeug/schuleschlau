"""A bounded, literal source-bound illustration for one explicit science relation.

This is not a general inference engine: only explicitly supported complete
source sentences qualify. No model output, photo or saved answer is rewritten.
"""
import copy
import re

from . import package_prepared_graphics as prepared
from .subject_content import PROFILES, Graphic, validate_question

REFERENCE = "biology.photosynthesis.exchange"
REVISION = "photosynthesis-exchange-4"
PROMPT_PATTERN = r"([Pp]flanze(?:n)?.*(?:[Ff]oto|[Pp]hoto)synthese|(?:[Ff]oto|[Pp]hoto)synthese.*[Pp]flanze(?:n)?)"
TERM = re.compile(r"\b(?:foto|photo)synthese\b", re.IGNORECASE)
_SOURCE = re.compile(
    r"\b(Pflanzen)\s+nehmen\s+(Wasser)\s+und\s+(Kohlenstoffdioxid)\s+auf\s*\.\s*"
    r"Mit\s+(Licht)\s+bilden\s+sie\s+(Zucker)\s+und\s+geben\s+(Sauerstoff)\s+ab\s*\.",
    re.IGNORECASE,
)
_SOURCE_PARTS = re.compile(
    r"\bBlätter\s+nehmen\s+(Kohlenstoffdioxid)\s+aus\s+der\s+Luft\s+auf\s*\.\s*"
    r"Die\s+Wurzeln\s+nehmen\s+(Wasser)\s+auf\s*\.\s*"
    r"Mit\s+(Licht)\s+bilden\s+(Pflanzen)\s+(Zucker)\s+und\s+geben\s+(Sauerstoff)\s+ab\s*\.",
    re.IGNORECASE,
)
_SOURCE_SPLIT = re.compile(
    r"\b(Pflanzen)\s+nehmen\s+(Wasser)\s+über\s+die\s+Wurzeln\s+auf\s*\.\s*"
    r"Die\s+Blätter\s+nehmen\s+(Kohlenstoffdioxid)\s+aus\s+der\s+Luft\s+auf\s*\.\s*"
    r"Mit\s+(Licht)\s+können\s+grüne\s+Pflanzen\s+(Zucker)\s+bilden\s*\.\s*"
    r"Dabei\s+entsteht\s+(Sauerstoff)\s*\.",
    re.IGNORECASE,
)

# A literal two-sentence schoolbook formulation, including the explicit
# product and optional release clause. No facts are inferred from a heading.
_SOURCE_ENERGY = re.compile(
    r"\bMit\s+(Lichtenergie)\s+stellt\s+die\s+(Pflanze)\s+aus\s+(Wasser)\s+und\s+"
    r"(Kohlenstoffdioxid)\s+bei\s+der\s+(?:Foto|Photo)synthese\s+(Zucker)\s+her\s*\.\s*"
    r"Dabei\s+entsteht\s+(Sauerstoff)(?:\s*,\s*der\s+an\s+die\s+Luft\s+gelangt)?\s*\.",
    re.IGNORECASE,
)


def bases(content):
    matches = [(match, "normal") for match in _SOURCE.finditer(content)]
    matches.extend((match, "parts") for match in _SOURCE_PARTS.finditer(content))
    matches.extend((match, "normal") for match in _SOURCE_SPLIT.finditer(content))
    matches.extend((match, "energy") for match in _SOURCE_ENERGY.finditer(content))
    for match, kind in sorted(matches, key=lambda row: row[0].start()):
        if kind == "energy":
            # Do not turn an explicitly labelled counterexample into a rule.
            boundary = max(content.rfind(mark, 0, match.start()) for mark in ("\n", ".", "!", "?"))
            prefix = content[boundary + 1:match.start()]
            suffix = content[match.end():match.end() + 90]
            if (re.search(r"\b(?:falsch\w*|gegenbeispiel|fehler\w*|irrtum|nicht|niemals|keinesfalls)\b", prefix, re.I)
                    or re.match(r"\s*(?:dies(?:e|er|es)?|das)\s+(?:aussage\s+)?ist\s+falsch\b", suffix, re.I)
                    or re.search(r"\b(?:falsch|gegenbeispiel|irrtum|widerlegt)\s*[.!:]\s*$",
                                 content[max(0, match.start() - 120):match.start()], re.I)):
                continue
        quote = match.group(0)
        if kind == "parts":
            carbon, water, light, plants, sugar, oxygen = match.groups()
        elif kind == "energy":
            light, plants, water, carbon, sugar, oxygen = match.groups()
        else:
            plants, water, carbon, light, sugar, oxygen = match.groups()
        labels = [water, carbon, sugar, oxygen]
        objects = [{"id": f"o{i}", "label": label, "shape": "box", "tone": "neutral"}
                   for i, label in enumerate(labels)]
        placements = [{"object_id": obj["id"], "slot": i} for i, obj in enumerate(objects)]
        phases = [
            {"caption": water, "source_excerpt": quote, "placements": placements,
             "highlight": ["o0", "o1"], "edges": []},
            {"caption": oxygen, "source_excerpt": quote, "placements": placements,
             "highlight": ["o2", "o3"], "edges": []},
        ]
        yield {"kind": "scene", "title": plants, "source_excerpt": quote, "labels": labels,
               "numbers": [], "connections": [], "marks": [], "unit": "", "variant": "",
               "scene": {"version": 1, "layout": "grid", "objects": objects, "steps": phases,
                         "transition_ms": 0}, "text_probe": None, "lab": None}


def validate(block, sources):
    actual = block.model_dump(mode="json")
    actual.pop("disclosure")
    if not any(actual == base for base in bases(block.source_excerpt)):
        raise ValueError("Die Fotosynthesegrafik benötigt den unveränderten vollständigen Quellbeleg.")
    if sources is not None and not any(block.source_excerpt in source for source in sources):
        raise ValueError("Die Fotosynthesegrafik benötigt eine bestätigte Originalquelle.")


def compile_candidates(payload):
    groups, context = payload.get("selected_groups") or [], payload.get("visual_context") or {}
    if (payload.get("package_partition") is None or not context.get("required")
            or len(groups) != 1 or groups[0].get("subject") != "Biologie"):
        return []
    group = groups[0]["id"]
    refs = [r for r in context.get("references", []) if r.get("id") == REFERENCE
            and r.get("subject") == "Biologie" and type(r.get("version")) is int and r.get("digest")]
    rows = []
    for source in context.get("sources", []):
        if (source.get("subject") != "Biologie" or source.get("group_id") != group
                or not isinstance(source.get("content"), str)):
            continue
        for base in list(bases(source["content"]))[:2]:
            for ref in refs:
                # The complete source includes the answers. It can be shown in
                # the introduction or an explicitly opened solution, not as an
                # incremental hint to a question.
                for stage in ("given", "solution"):
                    block = Graphic.model_validate({**base, "disclosure": stage})
                    validate(block, [source["content"]])
                    validate_question({"version": 1, "evidence_kind": "knowledge", "blocks": [block.model_dump()]},
                                      {"prompt": "", "type": "short", "answer": "", "accepted": []},
                                      [source["content"]], PROFILES["Biologie"], structured=True, subject="Biologie")
                    row = {"subject": "Biologie", "group_id": group,
                           "reference": {"id": REFERENCE, "version": ref["version"]}, "disclosure": stage,
                           "source_refs": [source["ref"]], "text": " ".join(base["source_excerpt"].split()),
                           "kind": "scene", "block": block.model_dump(mode="json"),
                           "term_in_source": bool(TERM.search(source["content"]))}
                    row["id"] = "pp_" + prepared._digest({"revision": REVISION, "plan": payload.get("package_plan_digest"),
                        "partition": payload["package_partition"], "source": source,
                        "reference_digest": ref["digest"], "candidate": row})[:24]
                    rows.append(row)
    return rows


class Binding(prepared.Binding):
    @property
    def rules(self):
        return ("\nphotosynthesis-exchange-4: Wähle eine angebotene Grafik-ID derselben Quelle und Aufdeckstufe. "
                "Die Grafik hebt die im Original ausdrücklich aufgenommenen beziehungsweise gebildeten "
                "oder abgegebenen Stoffe hervor. Keine neuen Stoffe oder Pfeile erfinden. "
                "Übernimm den mitgelieferten quellengebundenen Erklärungstext unverändert; er gilt für beide Bildzustände. "
                "Jede Frage nennt Pflanzen und prüft den belegten Zusammenhang ohne die Lösung vorwegzunehmen. "
                "Nur bei term_in_source=true darf und soll die Frage Fotosynthese nennen; "
                "sonst verwende dieses nicht eingeführte Wort nicht.")

    def offered(self, candidate):
        return candidate["reference"]["id"] == REFERENCE

    def question_bound(self, candidate, question):
        prompt = question.get("prompt", "")
        return (isinstance(prompt, str)
                and bool(re.search(r"(?<!\w)pflanze(?:n)?(?!\w)", prompt, re.IGNORECASE))
                and bool(TERM.search(prompt)) == candidate["term_in_source"])

    def question_rejection(self, candidate, question):
        """Fixed categories only; no prompt, answer or source is retained."""
        prompt = question.get("prompt", "")
        if not isinstance(prompt, str) or not re.search(r"(?<!\w)pflanze(?:n)?(?!\w)", prompt, re.I):
            return "Der Pflanzenanker fehlt in der vorbereiteten Frage."
        if bool(TERM.search(prompt)) != candidate["term_in_source"]:
            return "Der Fotosyntheseanker passt nicht zur vorbereiteten Quelle."
        return "Vorbereitete Grafik passt nicht zu den ausdrücklichen Frageparametern."


def prompt_pattern(candidate):
    return PROMPT_PATTERN if candidate["term_in_source"] else r"[Pp]flanze(?:n)?"


def bind_schema(schema, payload):
    candidates = compile_candidates(payload)
    plans = (payload.get("learning_entry") or {}).get("units") or []
    fixed = plans[0].get("biology_first_entry") if len(plans) == 1 else None
    if isinstance(fixed, dict) and fixed.get("revision") == "photosynthesis-entry-plan-1":
        # The fixed questions were checked against one source. Never pair them
        # with the same-looking process or figure from another uploaded page.
        candidates = [row for row in candidates if row["source_refs"] == [fixed.get("source_ref")]]
        if not candidates:
            raise ValueError("Für den geplanten Biologieeinstieg fehlt die zugehörige geprüfte Grafikquelle.")
        from .biology_entry_plan import fixed_tasks
        from .biology_focused_graphics import task_candidate

        plan = plans[0]
        if fixed.get("tasks") != fixed_tasks(plan.get("prefix", "")):
            raise ValueError("Der vorabgeprüfte Biologieeinstieg wurde verändert.")
        group_id = plan.get("group_id")
        focused = [task_candidate(payload["visual_context"], task, source_ref=fixed.get("source_ref"),
                                  group_id=group_id) for task in fixed["tasks"]]
        if any(row is None for row in focused):
            raise ValueError("Für den Biologieeinstieg fehlen passende geprüfte Grafiken.")
        binding = FocusedPackageBinding(tuple([row for row in candidates if row["disclosure"] == "given"] + focused))

        def question_binding(node, candidate):
            core, props = candidate["question_core"], node["properties"]
            if any(props[key].get("enum") != [core[key]] for key in ("id", "type", "prompt", "answer")):
                return None
            props["presentation"] = {"type": "null"}
            return node

        prepared.bind_candidates(schema, binding, question_kinds=("scene",), question_binding=question_binding)
        lock_focused_step_ids(schema, binding)
        return binding
    if not candidates:
        return None
    return prepared.bind_candidates(schema, Binding(tuple(candidates)), question_kinds=("scene",),
        prompt_pattern=prompt_pattern)


class UnitBinding(Binding):
    def hydrate(self, data):
        return super().hydrate({"units": [data]})["units"][0]


class StudyUnitBinding(UnitBinding):
    @property
    def rules(self):
        return (super().rules + " Bei diesen Übungen darf die gesuchte Antwort nicht wörtlich "
                "in der Einführungsgrafik oder ihrem erklärenden Quelltext stehen.")

    def question_bound(self, candidate, question):
        if not super().question_bound(candidate, question):
            return False
        answer = question.get("answer")
        if question.get("type") == "choice":
            options = question.get("options")
            if not isinstance(options, list):
                return False
            if type(answer) is int and 0 <= answer < len(options):
                answers = [options[answer]]
            elif isinstance(answer, str) and options.count(answer) == 1:
                answers = [answer]
            else:
                return False
        elif question.get("type") == "short":
            answers = [answer, *(question.get("accepted") or [])]
        else:
            return False
        intro = " ".join([candidate["text"], *candidate["block"]["labels"]]).casefold()
        for value in answers:
            if not isinstance(value, str):
                return False
            word = " ".join(value.casefold().split()).strip(" .!?")
            if len(word) < 3 or re.search(r"(?<!\w)" + re.escape(word) + r"(?!\w)", intro):
                return False
        return True

    def question_rejection(self, candidate, question):
        if super().question_bound(candidate, question):
            return "Die vorbereitete Frage passt nicht zur geschützten Einführung."
        return super().question_rejection(candidate, question)


class FocusedStudyBinding(StudyUnitBinding):
    """Pair fixed questions only with their independently reconstructed scene."""
    def offered(self, candidate):
        from .biology_focused_graphics import REFERENCES
        return candidate["reference"]["id"] in {REFERENCE, *REFERENCES.values()}

    def question_rejection(self, candidate, question):
        return "Die geprüfte Biologiegrafik gehört nicht zu dieser Aufgabe."

    def question_bound(self, candidate, question):
        from .biology_followup_plan import CORE

        if candidate.get("disclosure") != "solution" or not candidate.get("question_core"):
            return False
        normalized = dict(question)
        if type(normalized.get("answer")) is int:
            options = normalized.get("options")
            if not isinstance(options, list) or not 0 <= normalized["answer"] < len(options):
                return False
            normalized["answer"] = options[normalized["answer"]]
        if any(normalized.get(key) != candidate["question_core"][key] for key in CORE):
            return False
        # An answer is not allowed in any given introduction on this source.
        answer = normalized["answer"].casefold()
        return all(answer not in " ".join([row["text"], *row["block"]["labels"]]).casefold()
                   for row in self.candidates if row["disclosure"] == "given")


class FocusedPackageBinding(FocusedStudyBinding):
    def hydrate(self, data):
        return prepared.Binding.hydrate(self, data)


def lock_focused_step_ids(schema, binding):
    for definition in schema["$defs"].values():
        props = definition.get("properties", {})
        ids = props.get("presentation", {}).get("properties", {}).get("blocks", {}).get("items", {}).get("enum", [])
        if len(ids) == 1 and ids[0] in {candidate["id"] for candidate in binding.candidates}:
            props["id"] = {"type": "string", "enum": ids}
            props["competence_id"] = {"type": "null"}


def study_scope(payload):
    """The exact topic/phase contract shared by selection and binding."""
    study = payload.get("study_block")
    return (isinstance(study, dict) and study.get("mode") == "understand"
            and payload.get("required_subject") == "Biologie"
            and isinstance(payload.get("required_topic"), str)
            and bool(re.fullmatch(r"\s*(?:(?:die\s+)?pflanzen?\s+und\s+)?(?:foto|photo)synthese\s*",
                                  payload["required_topic"], re.I))
            and not payload.get("review") and not payload.get("notebook_practice")
            and not payload.get("selected_groups")
            and not any(payload.get(key) for key in ("homework_practice", "exam_preparation", "exam_review_practice")))


def bind_followup(schema, payload):
    """Bind the exact source in explicit Biology notebook or goal-bound rounds."""
    is_followup = payload.get("review") is True and payload.get("practice_kind") in ("repair", "check")
    is_notebook = (payload.get("function") == "unit" and bool(payload.get("notebook_practice"))
                   and not payload.get("review"))
    study = payload.get("study_block")
    is_study = study_scope(payload)
    if (not (is_followup or is_notebook or is_study)
            or payload.get("required_subject") != "Biologie" or payload.get("selected_groups")
            or any(payload.get(key) for key in ("homework_practice", "exam_preparation", "exam_review_practice"))):
        return None
    unit_payload = {**payload, "package_partition": 0,
                    "selected_groups": [{"id": None, "subject": "Biologie"}]}
    candidates = compile_candidates(unit_payload)
    fixed = payload.get("biology_followup_plan") if is_study else None
    if isinstance(fixed, dict) and fixed.get("revision") == "photosynthesis-followup-plan-1":
        candidates = [row for row in candidates if row["source_refs"] == [fixed.get("source_ref")]]
    if not candidates:
        return None
    if is_study:
        tasks = study.get("tasks")
        count = study.get("question_count")
        if type(count) is not int or not isinstance(tasks, list) or len(tasks) != count:
            return None
        from .biology_photosynthesis_facts import supports_anchor

        # Keep each additional fact on the very same source as the verified
        # process. Only complete, specifically supported sentences qualify.
        selected = candidates[0]
        refs = selected["source_refs"]
        sources = (payload.get("visual_context") or {}).get("sources", [])
        matches = [row for row in sources if row.get("ref") in refs and isinstance(row.get("content"), str)]
        if len(refs) != 1 or len(matches) != 1:
            return None
        content = matches[0]["content"]
        quote = selected["block"]["source_excerpt"]
        for task in tasks:
            anchor = task.get("source_excerpt") if isinstance(task, dict) else None
            if not supports_anchor(content, quote, anchor):
                return None
    if fixed:
        from .biology_focused_graphics import task_candidate
        from .biology_followup_plan import fixed_tasks

        if fixed.get("tasks") != fixed_tasks():
            raise ValueError("Der vorabgeprüfte Biologielernweg wurde verändert.")
        context = payload["visual_context"]
        focused = [task_candidate(context, task, source_ref=fixed.get("source_ref")) for task in fixed_tasks()]
        if any(row is None for row in focused):
            raise ValueError("Für diese Aufgaben fehlen passende geprüfte Biologiegrafiken.")
        candidates = [row for row in candidates if row["disclosure"] == "given"] + focused
        binding = FocusedStudyBinding(tuple(candidates))
    else:
        binding = StudyUnitBinding(tuple(candidates)) if is_study else UnitBinding(tuple(candidates))
    wrapper = {"$defs": schema["$defs"], "properties": {"units": {"items": copy.deepcopy(
        {key: value for key, value in schema.items() if key != "$defs"})}}}

    def question_binding(node, candidate):
        props = node["properties"]
        if fixed:
            core = candidate["question_core"]
            if any(props[key].get("enum") != [core[key]] for key in ("id", "type", "prompt")):
                return None
            props["presentation"] = {"type": "null"}
            return node
        prompt = props["prompt"]
        pattern = prompt_pattern(candidate)
        if prompt.get("pattern") and prompt["pattern"] != pattern:
            return None
        if prompt.get("enum") and not all(re.search(pattern, value) for value in prompt["enum"]):
            return None
        prompt["pattern"] = pattern
        props["presentation"] = {"type": "null"}
        return node

    prepared.bind_candidates(wrapper, binding, question_kinds=("scene",), question_binding=question_binding)
    if fixed:
        lock_focused_step_ids(wrapper, binding)
    body = wrapper["properties"]["units"]["items"]
    schema.clear()
    schema.update(body, **{"$defs": wrapper["$defs"]})
    return binding
