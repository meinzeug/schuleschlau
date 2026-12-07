"""Source-bound own visual recipes. No model calls, links or mastery writes."""
import hashlib
import json
import re
import unicodedata
from pathlib import Path

from sqlalchemy import select

from .subject_content import PROFILES, canonical_profile, public_presentation, validate_question
from .visual_reference_models import UnitVisualSnapshot, VisualReference
from .visual_reference_schemas import ExplanationStep

BUNDLE = Path(__file__).with_name("reference") / "visual-v1.json"
ORIGINAL_COMPARISONS = frozenset({"language.forms.original_comparison", "german.original_examples.comparison"})
REASONS = {"no_confirmed_source", "subject_unresolved", "no_reference", "missing_steps", "invalid_graphic", "source_changed"}
RULES = """\nVERBINDLICHE ERKLÄRSCHRITTE: visual_context enthält tatsächlich vorhandene, versionierte eigene Darstellungsrezepte.
Erzeuge für die Einführung 1–3 explanation_steps, für jede Frage 1–2 explanation_steps. Jeder Schritt benötigt einen fachlich passenden sichtbaren Graphic-Block, dieselben belegten Zahlen/Einheiten und einen erlaubten reference.id/version.
Schritte besitzen stabile kurze IDs, text, competence_id(null ohne ausdrücklich erlaubte Kompetenz), disclosure, presentation, reference und source_refs aus visual_context.sources.ref.
Einführungen verwenden given, Frageerklärungen solution oder passende hint1/2/3. Text und ALLE Grafikblöcke müssen dieselbe disclosure haben; keine ungesehenen Lösungen in gegebenen Blöcken.
Text ist keine grafische Ersatzdarstellung. Keine dekorativen Wortkästen, erfundenen Bilder, freier Code, SVG/HTML oder automatisch gestartete Medien.
Eine scene erklärt mindestens zwei belegte Phasen und verändert tatsächlich Hervorhebung oder Beziehungen; eine unbewegte Wortliste genügt nicht. Jede scene braucht mindestens einen Pfeil in mindestens einem Schritt. Für jeden Pfeil muss derselbe Schrittbeleg die beiden exakten Objektbeschriftungen unmittelbar als „Beschriftung A → Beschriftung B“ oder „Beschriftung A -> Beschriftung B“ enthalten. Fließtext, ungefähre Bedeutung und Pfeile aus anderen Belegen genügen nicht. Ohne solchen Originalpfeil eine andere passende Referenz wählen. Titel, Alternativtexte und alle Objektbeschriftungen müssen wortgetreu in den gewählten Grafik- oder Schrittbelegen stehen. Alle bestehenden Quellen-/Pfeil-/Antwortprüfungen bleiben verbindlich.
Wähle Quellen derselben Fach-/Paketgruppe. Quellenref ist nur die mitgelieferte p1,p2,... oder r1,r2,...; r bezeichnet ausdrücklich eigenes kuratiertes Zusatzwissen, niemals eine fotografierte Quelle; keine IDs, URLs oder internen Quellenfelder im Erklärungstext.
Bestehende explanation/hints und Antworten bleiben konsistent; neue Schritttexte dürfen keine andere Zahl/Einheit oder widersprechende Aussage einführen. Kein weiteres KI-Gespräch anfordern.
Bei kind fraction muss jeder im Schritttext genannte Bruch auch als eigener fraction-Block mit genau diesem Zähler und Nenner im selben Schritt sichtbar sein. Ein gleichwertiger Bruch ersetzt den geschriebenen Bruch nicht. Wenn mehrere Brüche nicht als eigene Blöcke darstellbar sind, formuliere einen kleineren Schritt mit nur dem dargestellten Bruch.
Bei kind triangle müssen im Schritttext genannte g- und h-Werte den Blockparametern entsprechen; bei kind reflection müssen genannte Winkel zur dargestellten Spiegelung passen. Texte und Grafik nie unabhängig voneinander wählen.
"""


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def seed(db):
    """Idempotent immutable recipe versions; safe on SQLite and PostgreSQL."""
    from sqlalchemy.dialects.postgresql import insert as pg_insert
    from sqlalchemy.dialects.sqlite import insert as sqlite_insert

    from .learning_labs import references as lab_references
    from .physics_circuit_followup_visuals import private_scene_recipes

    rows = [*json.loads(BUNDLE.read_text())["references"], *lab_references(), *private_scene_recipes()]
    insert = pg_insert if db.bind.dialect.name == "postgresql" else sqlite_insert
    for recipe in rows:
        key = recipe["id"], recipe["version"]
        encoded = digest(recipe)
        db.execute(insert(VisualReference).values(id=key[0], version=key[1], digest=encoded, recipe=recipe)
                   .on_conflict_do_nothing(index_elements=["id", "version"]))
        saved = db.get(VisualReference, key)
        if saved.digest != encoded or digest(saved.recipe) != encoded:
            raise ValueError("Eine Grafikreferenz wurde ohne neue Version geändert.")
    return rows


def candidates(db, subject, text="", *, package_prepared=False, decimal_prepared=False):
    if subject not in PROFILES:
        return []
    result = []
    for row in db.scalars(select(VisualReference).where(
            VisualReference.recipe["scope"].as_string().is_(None)
    ).order_by(VisualReference.id, VisualReference.version)):
        recipe = row.recipe
        # Corrupt or dedicated recipes are never generic templates.
        if not isinstance(recipe, dict) or recipe.get("scope") is not None or digest(recipe) != row.digest:
            continue
        if row.id == "math.decimal.number_line_midpoint":
            from .package_prepared_midpoints import bases

            if not (package_prepared or decimal_prepared) or next(bases(text), None) is None:
                continue
        if row.id == "math.decimal.column_sum":
            from .package_decimal_addition import evidence

            if not (package_prepared or decimal_prepared) or evidence(text) is None:
                continue
        if row.id in ("math.fraction.wholes_remainder", "math.fraction.expansion", "math.fraction.integer_product", "math.fraction.reduction", "math.fraction.comparison", "math.multiples.common", "math.multiples.verified_sequence", "math.divisibility.verified_product", "math.divisibility.verified_set", "biology.photosynthesis.light_capture", "biology.photosynthesis.stem_water", "biology.photosynthesis.root_water", "biology.photosynthesis.sugar_use"):
            continue  # Only the dedicated Unit proof binder may offer this recipe.
        subjects, kind = recipe.get("subjects"), recipe.get("kind")
        if (not isinstance(subjects, list) or not all(isinstance(value, str) for value in subjects)
                or (canonical_profile(subject) not in subjects and "*" not in subjects)):
            continue
        if not isinstance(kind, str) or kind not in PROFILES[subject]:
            continue
        if row.id == "biology.plant.structure":
            # This fixed picture has four fixed organ positions, not arbitrary
            # plant-related labels. Offer it only when all four are evidenced.
            if not all(re.search(r"(?<!\w)" + term + r"(?!\w)", text, re.I)
                       for term in (r"blüte", r"blatt", r"st[äe]ngel", r"wurzel")):
                continue
        if row.id == "biology.heart.pump":
            from .package_prepared_heart import bases

            if not package_prepared or next(bases(text), None) is None:
                continue
        if row.id == "physics.shadow.size":
            from .package_prepared_shadow import bases

            if not package_prepared or next(bases(text), None) is None:
                continue
        if row.id == "biology.photosynthesis.exchange":
            if not package_prepared:
                continue  # This version requires the package's prepared-ID binder.
            from .package_prepared_photosynthesis import bases

            if next(bases(text), None) is None:
                continue
        if row.id == "geography.atlantic.between":
            if not package_prepared:
                continue
            from .package_prepared_geography import bases

            if next(bases(text), None) is None:
                continue
        if row.id == "physics.circuit.confirmed_states":
            if not package_prepared:
                continue
            from .package_prepared_circuit import bases

            if next(bases(text), None) is None:
                continue
        score = sum(term.casefold() in text.casefold() for term in recipe["terms"])
        if package_prepared and row.id == "math.fraction.part_whole" and not score:
            # A photographed page may write only a literal fraction, without
            # the word "Bruch". Offer the existing recipe only when the same
            # strict compiler can actually build a supported, exact model.
            from .package_prepared_graphics import _fraction_bases

            if next(_fraction_bases(text), None) is not None:
                score = 1
        # Universal source-relation scenes remain available for every profile;
        # their mandatory relation/phase validation prevents a fake word grid.
        if recipe["terms"] and not score:
            continue
        result.append({"id": row.id, "version": row.version, "digest": row.digest,
                       "kind": recipe["kind"], "purpose": recipe["purpose"],
                       "interaction": recipe["interaction"], "subject": subject, "score": score,
                       **{key: recipe[key] for key in ("variant", "lab_recipe_id") if recipe.get(key)}})
    return sorted(result, key=lambda row: (-row["score"], row["id"]))[:8]


def with_visual_context(db, child, payload, sources, *, groups=None):
    """Called only inside the existing explicit UNIT/PACKAGE reservation."""
    from .source_lineage import learning_source

    bindings = []
    group_map = {mid: group["id"] for group in groups or [] for mid in group["material_ids"]}
    for index, material in enumerate(sources[:24]):
        if material.child_id != child.id or material.purpose == "exam":
            continue
        safe = learning_source(db, material, revision=material.revision)
        if not safe["content"].strip():
            continue
        bindings.append({"ref": f"p{index + 1}", "material_id": material.id, "revision": material.revision,
                         "subject": material.subject, "topic": material.topic,
                         "group_id": group_map.get(material.id), "content": safe["content"],
                         "source_refs": safe.get("source_refs", []), "factual_status": safe["factual_status"]})
    if sources and (not bindings or (groups and any(not any(row["group_id"] == group["id"] for row in bindings) for group in groups))):
        raise ValueError("Die ausgewählten Seiten enthalten keinen ausreichend lesbaren, als Lehrgrundlage freigegebenen Inhalt für jedes Thema. Bitte prüfe die markierten Quellen.")
    value = dict(payload)
    # A single central content projection is shared with factual/graphic checks.
    if groups:
        value["materials"] = [{"subject": row["subject"], "topic": row["topic"],
                               "group_id": row["group_id"], "content": row["content"], "uncertainties": []}
                              for row in bindings]
    elif value.get("material") is not None and sources:
        value["material"] = {**value["material"], "content": "\n\n".join(row["content"] for row in bindings)}
    if not groups and value.get("materials") is not None:
        value["materials"] = [{"subject": row["subject"], "topic": row["topic"], "content": row["content"], "uncertainties": []}
                              for row in bindings]
    subjects = list(dict.fromkeys(row["subject"] for row in bindings))
    from .package_prepared_photosynthesis import study_scope as photosynthesis_study_scope

    references = [row for subject in subjects for row in candidates(db, subject,
                  "\n".join(item["topic"] + "\n" + item["content"] for item in bindings if item["subject"] == subject),
                  package_prepared=(payload.get("function") == "package" and type(payload.get("package_partition")) is int)
                  or (payload.get("review") is True and payload.get("practice_kind") in ("repair", "check")
                      and payload.get("required_subject") in ("Biologie", "Physik"))
                  or (payload.get("function") == "unit" and bool(payload.get("notebook_practice"))
                      and payload.get("required_subject") in ("Biologie", "Physik"))
                  or (subject == "Biologie" and photosynthesis_study_scope(payload)),
                  decimal_prepared=(payload.get("function") == "unit" or
                      (not groups and payload.get("required_subject") == "Mathematik"
                       and bool(payload.get("study_block") or payload.get("review")))))]
    if not payload.get("labs_enabled"):
        references = [row for row in references if row["kind"] != "lab"]
    lab_sources = []
    if payload.get("labs_enabled"):
        from .learning_labs import resolve as resolve_lab

        for subject in subjects:
            group_ids = list(dict.fromkeys(row.get("group_id") for row in bindings if row["subject"] == subject))
            for group_id in group_ids:
                text = "\n".join(row["topic"] + "\n" + row["content"] for row in bindings
                    if row["subject"] == subject and row.get("group_id") == group_id)
                for candidate in references:
                    if candidate["subject"] != subject or candidate["kind"] != "lab":
                        continue
                    recipe = db.get(VisualReference, (candidate["id"], candidate["version"])).recipe
                    actual = resolve_lab(recipe["lab_recipe_id"], 1)
                    if not any(term.casefold() in text.casefold() for term in actual["terms"]):
                        continue
                    lab_sources.append({"ref": f"r{len(lab_sources) + 1}", "source_type": "curated_lab",
                        "reference_id": actual["id"], "version": actual["version"], "digest": actual["digest"],
                        "subject": subject, "group_id": group_id, "content": actual["content"],
                        "factual_status": "own_curated_lab_example", "source_refs": []})
    reason = "no_confirmed_source" if not bindings else "subject_unresolved" if not any(s in PROFILES for s in subjects) else "no_reference" if not references else None
    from .curriculum import planning_context

    curriculum = planning_context(db, child, subjects)
    if curriculum is not None:
        value["curriculum_context"] = curriculum
    value["visual_context"] = {"version": 1, "required": reason is None, "reason": reason,
                               "references": references, "sources": [*bindings, *lab_sources],
                               **({"curriculum_binding": {key: curriculum[key] for key in ("revision", "state_code", "school_form_id", "grade", "profile_signature")}} if curriculum is not None else {})}
    from .unit_fraction_compositions import add_reference

    value = add_reference(db, value)
    from .study_fraction_expansions import add_reference as add_expansion_reference

    value = add_expansion_reference(db, value)
    from .study_fraction_product_graphics import add_reference as add_product_reference

    value = add_product_reference(db, value)
    from .biology_focused_graphics import add_references as add_biology_focused_references

    value = add_biology_focused_references(db, value)
    from .notebook_fraction_expansions import add_reference as add_notebook_expansion

    value = add_notebook_expansion(db, value)
    from .coach_fraction_expansions import add_reference as add_coach_expansion

    value = add_coach_expansion(db, value)
    from .unit_multiples_common import add_reference as add_multiples_reference

    value = add_multiples_reference(db, value)
    from .package_multiples_sequence import add_reference as add_multiples_sequence

    value = add_multiples_sequence(db, value)
    from .notebook_fraction_comparison import add_reference as add_comparison_reference

    return add_comparison_reference(db, value)



def with_foundation_context(db, payload):
    """Attach only server-curated rules and the server's fixed probe example."""
    from .competences import resolve_reference
    from .subject_registry import resolve

    entry = payload.get("learning_entry")
    context = payload.get("visual_context")
    if not entry or not context:
        return payload
    value = {**context, "sources": list(context["sources"]), "references": list(context["references"])}
    references = {row["reference_id"]: row for row in entry.get("references", [])}
    index = max([int(row["ref"][1:]) for row in value["sources"] if row["ref"].startswith("r")] or [0])
    for plan in entry.get("units", []):
        subject = resolve(db, plan["subject"])
        for probe in plan.get("probes", []):
            selected = references.get(probe.get("reference_id"))
            actual = resolve_reference(selected["reference_id"], selected["version"], selected["digest"]) if selected else None
            if not actual or not subject or subject.key != actual["subject_key"]:
                raise ValueError("Die eigene Grundlagenregel gehört nicht zum freigegebenen Fach.")
            index += 1
            # These core values are selected and validated server-side by
            # learning_entry, not taken from the model's answer or a pupil's work.
            example = probe["prompt"] + "\nGeprüfte Antwort des eigenen Grundlagenbeispiels: " + probe["answer"]
            value["sources"].append({"ref": f"r{index}", "source_type": "curated_foundation",
                "reference_id": actual["reference_id"], "version": actual["version"], "digest": actual["digest"],
                "example_question_id": probe["id"], "example_digest": digest({key: probe[key] for key in ("id","type","prompt","answer","options","accepted")}), "subject": plan["subject"], "group_id": plan["group_id"],
                "content": actual["content"] + "\n" + example,
                "factual_status": "curated_rule_and_server_example", "source_refs": []})
            for recipe in candidates(db, plan["subject"], actual["content"]):
                if recipe["kind"] == "lab" and not payload.get("labs_enabled"):
                    continue
                if recipe not in value["references"]:
                    value["references"].append(recipe)
    value["required"] = bool(value["sources"] and value["references"])
    return {**payload, "visual_context": value}

def bind_schema(schema, payload):
    context = payload.get("visual_context")
    if not context or not context["required"]:
        return
    definitions = schema.get("$defs", {})
    def nodes(node):
        if not isinstance(node, dict):
            return
        yield node
        for key in ("properties", "$defs"):
            for child in node.get(key, {}).values():
                yield from nodes(child)
        for key in ("anyOf", "oneOf", "allOf"):
            for child in node.get(key, []):
                yield from nodes(child)
        yield from nodes(node.get("items"))

    for node in nodes(schema):
        props = node.get("properties", {})
        if "explanation_steps" not in props:
            continue
        field = props["explanation_steps"]
        array = next((item for item in field.get("anyOf", []) if item.get("type") == "array"), field)
        props["explanation_steps"] = {**array, "minItems": 1, "maxItems": 1 if payload.get("visual_only") else 2 if "prompt" in props else 3}
        node["required"] = list(dict.fromkeys([*node.get("required", []), "explanation_steps"]))
    choice = definitions.get("VisualReferenceChoice", {}).get("properties", {})
    if choice:
        choice["id"]["enum"] = list(dict.fromkeys(row["id"] for row in context["references"]))
        choice["version"]["enum"] = sorted({row["version"] for row in context["references"]})
    step = definitions.get("ExplanationStep", {}).get("properties", {})
    if step:
        step["source_refs"]["items"]["enum"] = [row["ref"] for row in context["sources"]]
        allowed_competences = [row["id"] for row in context.get("competences", [])]
        step["competence_id"] = {"anyOf": [{"type": "string", "enum": allowed_competences}, {"type": "null"}]} if allowed_competences else {"type": "null"}


def _meaningful(block, recipe, *, sources=None, question=None):
    if block.kind != recipe["kind"] or (recipe.get("variant") and block.variant != recipe["variant"]):
        raise ValueError("Grafik passt nicht zur gewählten Referenz.")
    if recipe.get("id") == "math.decimal.number_line_midpoint":
        from .package_prepared_midpoints import validate

        validate(block, sources)
        return
    if block.kind == "decimal_sum":
        from .package_decimal_addition import REFERENCE, validate

        if recipe.get("id") != REFERENCE:
            raise ValueError("Dezimaladdition benötigt ihr geprüftes Stellenwertrezept.")
        validate(block, sources, question)
        return
    if block.kind == "lab" and block.lab.recipe_id != recipe.get("lab_recipe_id"):
        raise ValueError("Laborparameter passen nicht zur gewählten Referenz.")
    if block.kind == "timeline" and block.variant == "calendar":
        labels = [" ".join(label.split()) for label in block.labels]
        quote = " ".join(block.source_excerpt.split())
        positions = [quote.find(label) for label in labels]
        if (len(labels) < 2 or len(set(labels)) != len(labels)
                or any(position < 0 for position in positions) or positions != sorted(positions)):
            raise ValueError("Die Zeitachse benötigt mindestens zwei verschiedene, in Reihenfolge belegte Zeitpunkte.")
    if recipe.get("id") == "biology.heart.pump":
        from .package_prepared_heart import validate

        validate(block, sources)
        return
    if recipe.get("id") == "physics.shadow.size":
        from .package_prepared_shadow import validate

        validate(block, sources)
        return
    if recipe.get("id") == "biology.photosynthesis.exchange":
        from .package_prepared_photosynthesis import validate

        validate(block, sources)
        return
    if recipe.get("id") == "geography.atlantic.between":
        from .package_prepared_geography import validate

        validate(block, sources)
        return
    if recipe.get("id") == "physics.circuit.confirmed_states":
        from .package_prepared_circuit import validate

        validate(block, sources)
        return
    if recipe.get("id") in ORIGINAL_COMPARISONS or recipe.get("id") == "german.word_formation.parts":
        labels = [" ".join(label.split()) for label in block.labels]
        quote = " ".join(block.source_excerpt.split())
        if (not 2 <= len(labels) <= 4 or len(set(labels)) != len(labels)
                or any(len(label) > 160 for label in labels) or block.numbers or block.connections or block.marks or block.unit):
            raise ValueError("Der Originalvergleich benötigt zwei bis vier unterschiedliche kurze Originalausdrücke ohne Zusatzparameter.")
        if any(not re.search(r"(?<!\w)" + re.escape(label) + r"(?!\w)", quote) for label in labels):
            raise ValueError("Jeder Vergleichsausdruck muss vollständig und wortgetreu im Originalbeleg stehen.")
        if sources is not None and not any(quote in " ".join(source.split()) for source in sources):
            raise ValueError("Der Originalvergleich benötigt einen bestätigten Originalbeleg statt eines erzeugten Aufgabenbeispiels.")
        if recipe.get("id") == "german.word_formation.parts":
            from .package_prepared_scenes import word_part_bases

            originals = [base for base, _ in word_part_bases(block.source_excerpt)]
            if not originals or block.labels != originals[0]["labels"] or block.title != originals[0]["title"]:
                raise ValueError("Die Wortbausteine benötigen eine unveränderte sichtbare Plusfolge im Originalbeleg.")
        if question is not None:
            prompt = " ".join(question.get("prompt", "").split())
            if not any(re.search(r"(?<!\w)" + re.escape(label) + r"(?!\w)", prompt) for label in labels):
                raise ValueError("Die Frage muss mindestens einen vollständigen Originalausdruck ihres Vergleichs nennen.")
    if recipe.get("id") in ("general.original_evidence.focused_list", "general.original_evidence.focused_sentences",
                            "geography.original_evidence.focused_sentences"):
        from .package_prepared_focus import validate_focus

        validate_focus(block, sources=sources, question=question,
                       sentences=recipe["id"] in ("general.original_evidence.focused_sentences",
                                                  "geography.original_evidence.focused_sentences"))
        return  # Only this immutable recipe permits a noncausal reading focus.
    if block.kind == "scene":
        scene = block.scene
        if scene is None or len(scene.steps) < 2 or not any(step.edges for step in scene.steps):
            raise ValueError("Die Lernszene braucht belegte Beziehungen und mindestens zwei Phasen.")
        states = {digest({"highlight": step.highlight, "edges": [edge.model_dump() for edge in step.edges]}) for step in scene.steps}
        if len(states) < 2:
            raise ValueError("Unveränderte Wortkästen sind keine fachliche Phasenvisualisierung.")


def validate_steps(db, steps, subject, context, *, question=None, group_id=None, introduction=False):
    if not steps:
        raise ValueError("Jeder neue Erklärabschnitt benötigt passende Grafikschritte.")
    if len(steps) > (3 if introduction else 2):
        raise ValueError("Zu viele Erklärschritte.")
    allowed = {(row["id"], row["version"], row["subject"]) for row in context.get("references", [])}
    refs = {row["ref"]: row for row in context.get("sources", []) if row["subject"] == subject and row.get("group_id") == group_id}
    seen, checked = set(), []
    for raw in steps:
        step = ExplanationStep.model_validate(raw)
        if step.id in seen:
            raise ValueError("Doppelte Erklärungsschritt-ID.")
        seen.add(step.id)
        from .source_lineage import false_equality

        if false_equality(step.text):
            raise ValueError("Der Erklärtext enthält eine falsche rationale Gleichung.")
        if step.competence_id is not None and not any(row["id"] == step.competence_id and row["subject"] == subject for row in context.get("competences", [])):
            raise ValueError("Erklärschritt verwendet keine freigegebene Kompetenz-ID.")
        if introduction and step.disclosure != "given":
            raise ValueError("Einführungen dürfen keine versteckte Aufgabenlösung enthalten.")
        if not introduction and step.disclosure == "given":
            raise ValueError("Frageerklärungen öffnen erst über Hinweis oder Lösung.")
        if not set(step.source_refs) <= refs.keys():
            raise ValueError("Erklärung verweist auf fremde oder veraltete Quellen.")
        key = step.reference.id, step.reference.version
        if (*key, subject) not in allowed:
            raise ValueError("Referenz gehört nicht zum freigegebenen Fach und Auftrag.")
        stored = db.get(VisualReference, key, populate_existing=True)
        if stored is None:
            raise ValueError("Die gewählte Referenzversion existiert nicht.")
        selection = next((row for row in context.get("references", []) if
            (row.get("id"), row.get("version"), row.get("subject")) == (*key, subject)), None)
        if (not selection or not isinstance(stored.recipe, dict) or
                selection.get("digest") != stored.digest or digest(stored.recipe) != stored.digest):
            raise ValueError("Die ausgewählte Grafikreferenz wurde geändert oder ist beschädigt.")
        if stored.recipe.get("scope") == "longer_biology_only":
            raise ValueError("Diese Fotosynthese-Grafik benötigt ihren eigenen geprüften Plan.")
        if stored.recipe.get("scope") not in (None, "unit_composition_only") or stored.recipe.get("planner"):
            raise ValueError("Diese Grafik gehört nicht zum gewählten Lernweg.")
        texts = [refs[ref]["content"] for ref in step.source_refs]
        # The generated prose never serves as new source evidence for its graphic.
        fake = question or {"prompt": "", "type": "short", "answer": "", "accepted": []}
        if stored.id in ("math.fraction.expansion", "math.fraction.reduction") and step.id.startswith("pf_"):
            from .package_fraction_plan import validate_visual_step

            if subject != "Mathematik":
                raise ValueError("Ungültiger geplanter Bruchbeweis.")
            validate_visual_step(db, step, context, question, group_id=group_id, introduction=introduction)
            checked.append(step.model_dump())
            continue
        if stored.id in ("biology.photosynthesis.light_capture", "biology.photosynthesis.stem_water", "biology.photosynthesis.root_water", "biology.photosynthesis.sugar_use"):
            from .biology_focused_graphics import validate_question_step

            if introduction or subject != "Biologie":
                raise ValueError("Ungültiger quellgebundener Biologie-Szenenbeweis.")
            validate_question_step(step, context, question, group_id=group_id)
            checked.append(step.model_dump())
            continue
        if stored.id == "math.fraction.integer_product":
            from .study_fraction_product_graphics import validate_question_step

            if introduction or subject != "Mathematik" or group_id is not None:
                raise ValueError("Ungültiger vorabgeprüfter Bruchproduktbeweis.")
            validate_question_step(step, context, question)
            checked.append(step.model_dump())
            continue
        if stored.id == "math.fraction.reduction":
            # This dedicated recipe is never a generic provider-chosen proof.
            raise ValueError("Ungültiger geplanter Kürzungsbeweis.")
        if stored.id == "math.fraction.expansion":
            from .study_fraction_expansions import validate_question_step

            if introduction or not any(r.get("id") == stored.id and r.get("version") == stored.version
                    and r.get("digest") == stored.digest == digest(stored.recipe) for r in context.get("references", [])):
                raise ValueError("Ungültiger vorabgeprüfter Erweiterungsbeweis.")
            if step.id.startswith("cf_"):
                from .coach_fraction_expansions import validate_question_step as validate_coach_expansion

                validate_coach_expansion(step, context, question)
            else:
                validate_question_step(step, context, question)
            checked.append(step.model_dump())
            continue
        if stored.id == "math.fraction.comparison":
            from .notebook_fraction_comparison import validate_question_step

            if introduction or subject != "Mathematik" or group_id is not None:
                raise ValueError("Ungültiger vorabgeprüfter Bruchvergleich.")
            validate_question_step(step, context, question)
            checked.append(step.model_dump())
            continue
        if stored.id == "math.fraction.wholes_remainder":
            from .unit_fraction_compositions import compile_candidates, validate_step

            if not any(r.get("id") == stored.id and r.get("version") == stored.version
                    and r.get("digest") == stored.digest == digest(stored.recipe) for r in context.get("references", [])):
                raise ValueError("Ungültige vorabgeprüfte Ganzes-Rest-Komposition.")
            validate_step(step, compile_candidates(context), introduction=introduction, question=question)
            checked.append(step.model_dump())
            continue
        if stored.id == "math.multiples.verified_sequence":
            from .package_multiples_sequence import validate_step as validate_multiples_sequence

            if subject != "Mathematik" or group_id is None:
                raise ValueError("Ungültige vorabgeprüfte Vielfachenreihe.")
            validate_multiples_sequence(step, texts, None if introduction else question)
            checked.append(step.model_dump())
            continue
        if stored.id == "math.divisibility.verified_set":
            from .review_divisor_set import validate_step as validate_set

            if subject != "Mathematik" or group_id is not None or introduction or question is None:
                raise ValueError("Ungültige vorabgeprüfte Teilermenge.")
            if len(step.presentation.blocks) != 1:
                raise ValueError("Ungültige vorabgeprüfte Teilermenge.")
            match = re.fullmatch(r"Nenne alle positiven Teiler von ([1-9][0-9]{0,2})\. Trenne sie durch Kommas\.", question.get("prompt", ""))
            if match is None:
                raise ValueError("Ungültige vorabgeprüfte Teilermenge.")
            task = {"id": question.get("id"), "learning_goal_id": question.get("learning_goal_id"),
                "label": f"Die Teiler von {match[1]} vollständig angeben",
                "source_excerpt": step.presentation.blocks[0].source_excerpt}
            validate_set(step, context, question, task)
            checked.append(step.model_dump())
            continue
        if stored.id == "math.divisibility.verified_product":
            from .review_divisibility_product import validate_step as validate_product

            if subject != "Mathematik" or group_id is not None or introduction or question is None:
                raise ValueError("Ungültiger vorabgeprüfter Teilerbeweis.")
            if len(step.presentation.blocks) != 1:
                raise ValueError("Ungültiger vorabgeprüfter Teilerbeweis.")
            task = {"id": question.get("id"), "learning_goal_id": question.get("learning_goal_id"),
                "label": "Teilbarkeit", "source_excerpt": step.presentation.blocks[0].source_excerpt}
            validate_product(step, context, question, task)
            checked.append(step.model_dump())
            continue
        if stored.id == "math.multiples.common":
            from .unit_multiples_common import validate_step as validate_multiples_step

            if subject != "Mathematik" or group_id is not None:
                raise ValueError("Ungültiger vorabgeprüfter kgV-Beweis.")
            validate_multiples_step(step, context, None if introduction else question)
            checked.append(step.model_dump())
            continue
        validate_question(step.presentation.model_dump(), fake, texts, PROFILES.get(subject, ()), structured=True, subject=subject)
        for block in step.presentation.blocks:
            _meaningful(block, stored.recipe, sources=texts, question=question)
            # All explicitly repeated graphic values must agree with the same
            # step's literal source-bound parameter data. Prose may explain it.
            if block.kind == "reflection":
                from fractions import Fraction

                angle = Fraction(str(block.numbers[0]))
                allowed_angles = {angle, 90 - angle, 2 * angle, 180 - 2 * angle, Fraction(0), Fraction(90), Fraction(180)}
                mentions = re.findall(r"(?<![\d.])(\d+(?:[.,]\d+)?)\s*(?:Grad|°)", step.text, re.I)
                if any(Fraction(value.replace(",", ".")) not in allowed_angles for value in mentions):
                    raise ValueError("Erklärtext und Spiegelgrafik verwenden verschiedene Winkel.")
            if block.kind == "triangle":
                for name, number in zip(("g", "h"), block.numbers, strict=True):
                    mentions = re.findall(rf"\b{name}\s*=\s*(\d+(?:[.,]\d+)?)", step.text)
                    if any(float(value.replace(",", ".")) != number for value in mentions):
                        raise ValueError("Erklärtext und Dreieckgrafik verwenden verschiedene Grundseiten oder Höhen.")
            if block.kind == "fraction":
                fractions = re.findall(r"(?<!\d)(\d+)\s*/\s*([1-9]\d*)(?!\d)", step.text)
                fractions += re.findall(r"\\(?:d?frac)\{(\d+)\}\{([1-9]\d*)\}", step.text)
                fractions += re.findall(r"(?<!\d)(\d+)\s+(?:von|aus)\s+([1-9]\d*)(?!\d)", step.text)
                allowed_pairs = {(str(int(b.numbers[0])), str(int(b.numbers[1]))) for b in step.presentation.blocks if b.kind == "fraction"}
                if any(pair not in allowed_pairs for pair in fractions):
                    raise ValueError("Erklärtext und Bruchgrafik verwenden verschiedene Brüche.")
        checked.append(step.model_dump())
    return checked


def validate_output(db, data, payload):
    context = payload.get("visual_context")
    if not context:
        return
    if not context.get("required"):
        if any(unit.get("explanation_steps") or any(q.get("explanation_steps") for q in unit.get("questions", [])) for unit in data.get("units") or [data]):
            raise ValueError("Erklärgrafiken ohne freigegebene Referenz und Quelle sind nicht zulässig.")
        return
    for unit in data.get("units") or [data]:
        subject, group = unit["subject"], unit.get("group_id")
        validate_steps(db, unit.get("explanation_steps"), subject, context, group_id=group, introduction=True)
        for question in unit.get("questions", []):
            validate_steps(db, question.get("explanation_steps"), subject, context, question=question, group_id=group)



def source_binding(value, *, question_source_bound=False):
    if value.get("source_type") == "curated_lab":
        return {"source_kind": "curated_lab", "reference_id": value["reference_id"],
            "version": value["version"], "digest": value["digest"], "label": "Eigenes kuratiertes Laborbeispiel",
            "_question_source_bound": question_source_bound}
    if value.get("source_type") == "curated_foundation":
        return {"source_kind": "curated_foundation", "reference_id": value["reference_id"],
                "version": value["version"], "digest": value["digest"],
                "example_question_id": value["example_question_id"], "label": "Eigenes kuratiertes Zusatzwissen",
                "_example_digest": value.get("example_digest"), "_question_source_bound": question_source_bound}
    return {"material_id": value["material_id"], "revision": value["revision"],
            "block_ids": [ref["block_id"] for ref in value.get("source_refs", []) if ref.get("block_id")],
            "_content_digest": digest(value["content"]), "_question_source_bound": question_source_bound}

def _hydrate(steps, context):
    sources = {row["ref"]: row for row in context.get("sources", [])}
    result = []
    for raw in steps or []:
        step = dict(raw)
        reference = next(row for row in context["references"] if row["id"] == step["reference"]["id"] and row["version"] == step["reference"]["version"])
        step["reference"] = {**step["reference"], "digest": reference["digest"], "parameter_digest": digest(public_presentation(step["presentation"], closed=True, hints=3))}
        step["source_refs"] = [source_binding(sources[ref]) for ref in step["source_refs"]]
        result.append(step)
    return result


def remember(db, unit, data, payload, *, longer_biology=None, longer_physics=None):
    if longer_biology is not None and longer_physics is not None:
        raise ValueError("Nur ein geprüfter Fachplan pro Lernrunde ist erlaubt.")
    context = payload.get("visual_context")
    if context is None:
        if longer_biology is not None or longer_physics is not None:
            raise ValueError("Für den Fachplan fehlt der geprüfte Grafikkontext.")
        return
    guard_context(db, unit.child_id, context)
    signature = digest([[row.get("material_id") or row.get("reference_id"), row.get("revision") or row.get("version"), row["content"]] for row in context["sources"]])
    reason, steps, question_steps = context.get("reason"), [], {}
    if longer_biology is not None or longer_physics is not None:
        if longer_biology is not None:
            from .biology_longer_visuals import validate as validate_longer

            validate_longer(db, data, context, **longer_biology)
        else:
            from .physics_circuit_followup_visuals import validate_visuals

            validate_visuals(db, data, context, **longer_physics)
        keys = ("subject", "topic", "explanation", "questions")
        if digest({key: getattr(unit, key) for key in keys}) != digest({key: data[key] for key in keys}):
            raise ValueError("Die gespeicherten Aufgaben stimmen nicht mit den Fachbelegen überein.")
        steps = _hydrate(data["explanation_steps"], context)
        question_steps = {question["id"]: _hydrate(question["explanation_steps"], context) for question in unit.questions}
    elif context.get("required"):
        try:
            validate_output(db, data, payload)
            steps = _hydrate(data.get("explanation_steps"), context)
            question_steps = {question["id"]: _hydrate(question.get("explanation_steps"), context) for question in unit.questions}
        except ValueError:
            reason = "missing_steps" if not data.get("explanation_steps") else "invalid_graphic"
    if not steps:
        unit.questions = [{key: value for key, value in question.items() if key != "explanation_steps"} for question in unit.questions]
    row = UnitVisualSnapshot(unit_id=unit.id, source_signature=signature, status="ready" if steps else "incomplete",
                            reason=reason, steps=steps, question_steps=question_steps, source_bindings=[source_binding(ref, question_source_bound=True) for ref in context["sources"]], receipts=[{"reference": step["reference"], "source_refs": step["source_refs"]} for step in steps],
                            notice="" if steps else "Die fachliche Grafik ist noch nicht vollständig vorbereitet. Der gespeicherte Text bleibt lesbar.")
    db.add(row)


def public_steps(steps, *, closed=False, hints=0):
    allowed = {"given", *[f"hint{i}" for i in range(1, min(3, hints) + 1)]} | ({"solution"} if closed else set())
    return [{k: v for k, v in step.items() if k not in {"presentation"}} |
            {"source_refs": [{k: v for k, v in ref.items() if not k.startswith("_")} for ref in step.get("source_refs", []) if isinstance(ref, dict)],
             "presentation": public_presentation(step["presentation"], closed=closed, hints=hints)}
            for step in steps or [] if step.get("disclosure") in allowed]


def visibly_cut_off(step):
    value = step.get("text") if isinstance(step, dict) else None
    return isinstance(value, str) and len(value) == 350 and value[-1] in "„‚([{\\"


def _complete_saved_text(value):
    return isinstance(value, str) and bool(re.search(r"[.!?…][\s\"”’»)]*$", value))


def _safe_fraction_introduction(unit):
    """Conservative narrow check for the two server-planned numeric tasks."""
    from .study_fraction_integer import evaluate

    raw_text = unit.explanation if isinstance(unit.explanation, str) else ""
    text = unicodedata.normalize("NFKC", raw_text)
    if not _complete_saved_text(text) or not unit.questions:
        return False
    from fractions import Fraction

    fractions_in_text = set()
    for match in re.finditer(r"(?<!\d)(\d{1,3})\s*[/⁄]\s*([1-9]\d{0,2})(?!\d)"
                             r"|\\(?:d|t)?frac\s*\{\s*(\d{1,3})\s*\}\s*\{\s*([1-9]\d{0,2})\s*\}", text):
        numerator, denominator = (match.group(1, 2) if match.group(1) is not None else match.group(3, 4))
        fractions_in_text.add(Fraction(int(numerator), int(denominator)))
    for match in re.finditer(r"(?<!\d)\d{1,3}[.,]\d{1,6}(?!\d)", text):
        fractions_in_text.add(Fraction(match.group().replace(",", ".")))
    word = {0: "null", 1: "ein", 2: "zwei", 3: "drei", 4: "vier", 5: "fünf", 6: "sechs",
            7: "sieben", 8: "acht", 9: "neun", 10: "zehn", 11: "elf", 12: "zwölf"}
    fractions = {2: "halb", 3: "drittel", 4: "viertel", 5: "fünftel", 6: "sechstel",
                 7: "siebtel", 8: "achtel", 9: "neuntel", 10: "zehntel"}
    for question in unit.questions:
        answer = question.get("answer") if isinstance(question, dict) else None
        if not isinstance(question, dict) or question.get("accepted") not in (None, []) or question.get("options") not in (None, []):
            return False
        verdict = evaluate(question, answer) if isinstance(answer, str) else None
        if not verdict or verdict.get("outcome") != "correct":
            return False
        if Fraction(answer) in fractions_in_text:
            return False
        if "/" in answer:
            n, d = map(int, answer.split("/"))
            # Only a bounded set of spelled-out values is safely checkable.
            if n not in word or d not in fractions:
                return False
            pattern = (r"(?<!\d)" + str(n) + r"\s*[/⁄]\s*" + str(d) + r"(?!\d)"
                       r"|\\(?:d|t)?frac\s*\{\s*" + str(n) + r"\s*\}\s*\{\s*" + str(d) + r"\s*\}"
                       r"|\b" + word[n].replace("ü", "(?:ü|ue)") + r"(?:e|en|er|es)?\s+"
                       + fractions[d].replace("ü", "(?:ü|ue)") + r"\b"
                       r"|(?<!\w)(?:" + str(n) + "|" + word[n].replace("ü", "(?:ü|ue)")
                       + r")(?:e|en|er|es)?\s+von\s+(?:" + str(d) + "|"
                       + word[d].replace("ü", "(?:ü|ue)") + r")(?!\w)")
        else:
            number = int(answer)
            if number not in word:
                return False
            pattern = r"(?<!\d)" + str(number) + r"(?!\d)|\b" + word[number].replace("ü", "(?:ü|ue)") + r"(?:e|en|er|es)?\b"
        if re.search(pattern, text, re.I):
            return False
    return True


def readable_single_step(steps, saved_explanation, *, allow_cutoff=False):
    """Use the saved explanation for an empty, caption-only or cut-off step.

    This is a read projection, not a change to a model result or a new
    explanation. Restrict it to one step so earlier steps never expose later
    content. Callers must only pass an explanation already safe to show.
    """
    if len(steps) != 1 or not isinstance(saved_explanation, str):
        return steps
    step = steps[0]
    value = step.get("text")
    blocks = step.get("presentation", {}).get("blocks", [])
    quote = blocks[0].get("source_excerpt") if len(blocks) == 1 and isinstance(blocks[0], dict) else None
    caption_only = (isinstance(quote, str) and step.get("reference", {}).get("id") == "general.source_relation.phases"
                    and value == "Die belegte Pfeilfolge: " + quote)
    caption_only = caption_only or (step.get("reference", {}).get("id") in (
        "general.original_evidence.focused_list", "general.original_evidence.focused_sentences",
        "geography.original_evidence.focused_sentences")
        and value == "Vergleiche die vollständig belegten Originaleinträge.")
    # A structured-output limit can leave an opening quote or bracket as the
    # final character. Do not guess the missing words or modify the snapshot.
    # A whole, separately validated explanation is already safe in this view.
    cut_off = (allow_cutoff and visibly_cut_off(step) and _complete_saved_text(saved_explanation))
    if (not isinstance(value, str) or (any(c.isalpha() for c in value) and not caption_only and not cut_off)
            or len(saved_explanation.strip()) < 20
            or not any(c.isalpha() for c in saved_explanation)):
        return steps
    return [{**step, "text": saved_explanation, "text_source": "saved_explanation"}]



def _binding_current(db, unit, ref):
    from .competences import resolve_reference
    from .db import Material
    from .source_lineage import learning_source, usable_source

    if not isinstance(ref, dict):
        return False
    if ref.get("source_kind") == "curated_lab":
        from .learning_labs import resolve as resolve_lab

        if not isinstance(ref.get("reference_id"), str):
            return False
        actual = resolve_lab(ref.get("reference_id"), ref.get("version"), ref.get("digest"))
        return actual is not None and unit.subject in actual["subjects"]
    if ref.get("source_kind") == "curated_foundation":
        if not isinstance(ref.get("reference_id"), str):
            return False
        question = next((q for q in unit.questions if q["id"] == ref.get("example_question_id")), None)
        return bool(resolve_reference(ref.get("reference_id"), ref.get("version"), ref.get("digest")) is not None and question
            and (not ref.get("_example_digest") or ref["_example_digest"] == digest({key: question[key]
                for key in ("id","type","prompt","answer","options","accepted")})))
    if not isinstance(ref.get("material_id"), str) or type(ref.get("revision")) is not int:
        return False
    block_ids = ref.get("block_ids", [])
    if not isinstance(block_ids, list) or not all(isinstance(block_id, str) for block_id in block_ids):
        return False
    material = db.get(Material, ref["material_id"])
    if material is None or material.child_id != unit.child_id or not usable_source(db, material, revision=ref["revision"]):
        return False
    safe = learning_source(db, material, revision=ref["revision"])
    ids = {item["block_id"] for item in safe.get("source_refs", []) if item.get("block_id")}
    return (set(ref.get("block_ids", [])) <= ids and
        (not ref.get("_content_digest") or ref["_content_digest"] == digest(safe["content"])))


def source_bindings_current(db, unit, *, require_question_binding=False):
    """A graphics-only legacy sidecar never certifies old answer generation."""
    row = db.get(UnitVisualSnapshot, unit.id)
    bindings = row.source_bindings if row else []
    return bool(isinstance(bindings, list) and bindings and all(_binding_current(db, unit, ref) and
        (not require_question_binding or ref.get("_question_source_bound") is True) for ref in bindings))


def visual_references_current(db, steps):
    """A saved graphic must still match its chosen recipe and visible data."""
    cache = {}
    for step in steps:
        if not isinstance(step, dict) or not isinstance(step.get("reference"), dict):
            return False
        ref = step["reference"]
        if not isinstance(ref.get("id"), str) or type(ref.get("version")) is not int:
            return False
        key = (ref.get("id"), ref.get("version"))
        if key not in cache:
            recipe = db.get(VisualReference, key, populate_existing=True)
            cache[key] = recipe.digest if recipe and isinstance(recipe.recipe, dict) and digest(recipe.recipe) == recipe.digest else None
        if not ref.get("digest") or cache[key] != ref["digest"]:
            return False
        try:
            actual = digest(public_presentation(step.get("presentation"), closed=True, hints=3))
        except (TypeError, ValueError, KeyError):
            return False
        if not ref.get("parameter_digest") or actual != ref["parameter_digest"]:
            return False
    return True


def projection(db, unit, *, show_introduction=True):
    from .db import Job

    job = db.scalar(select(Job).where(Job.child_id == unit.child_id, Job.kind == "unit_visuals",
        Job.payload["unit_id"].as_string() == unit.id).order_by(Job.created.desc(), Job.id.desc()).limit(1))
    preparation = {"visual_preparation": {"id": job.id, "status": job.status, "error": job.error} if job else None}
    row = db.get(UnitVisualSnapshot, unit.id)
    if row is None:
        return {**preparation, "explanation_steps": [], "explanation_visual_status": "legacy_text", "explanation_visual_reason": "missing_steps"}
    # Check the saved safe block identities and content, not just the existence
    # of some still-usable paragraph on the same material revision.
    valid_shape = (isinstance(row.steps, list) and isinstance(row.question_steps, dict) and
        all(isinstance(steps, list) for steps in row.question_steps.values()))
    all_steps = [*row.steps, *[step for steps in row.question_steps.values() for step in steps]] if valid_shape else []
    valid_shape = valid_shape and all(isinstance(step, dict) and isinstance(step.get("source_refs"), list)
        and step["source_refs"] and all(isinstance(ref, dict) for ref in step["source_refs"]) for step in all_steps)
    valid_source = source_bindings_current(db, unit) and (not valid_shape or all(_binding_current(db, unit, ref)
        for step in all_steps for ref in step["source_refs"]))
    from .physics_circuit_entry_snapshot import REASON as CIRCUIT_ENTRY_REASON
    from .physics_circuit_entry_snapshot import solution_only_shape

    intro_shape = (solution_only_shape(unit, row) if valid_shape and row.reason == CIRCUIT_ENTRY_REASON else bool(row.steps))
    valid_graphics = valid_shape and (row.status != "ready" or intro_shape and visual_references_current(db, all_steps))
    valid = valid_source and valid_graphics
    clipped_intro = valid and any(visibly_cut_off(step) for step in row.steps)
    readable = readable_single_step(row.steps, unit.explanation,
        allow_cutoff=bool(clipped_intro and _safe_fraction_introduction(unit))) if valid else []
    complete = not any(visibly_cut_off(step) for step in readable)
    steps = public_steps(readable) if show_introduction and valid and complete else []
    return {**preparation, "explanation_steps": steps,
            "_hide_cutoff_explanation": bool(clipped_intro and not complete),
            "explanation_visual_status": row.status if valid and complete else "incomplete",
            "explanation_visual_reason": (row.reason if valid and complete else "source_changed" if not valid_source
                else "text_cut_off" if clipped_intro and not complete else "invalid_graphic")}


def introduction_fingerprint(db, unit, *, visual=None):
    """Bind an explicit opening to this exact source-checked introduction.

    Only the digest is retained in the existing activity record; no source,
    picture or graphics are copied into an additional disclosure record.
    """
    visual = visual if visual is not None else projection(db, unit)
    row = db.get(UnitVisualSnapshot, unit.id)
    if (visual.get("explanation_visual_status") != "ready" or not visual.get("explanation_steps")
            or row is None):
        return None
    return digest({"version": 1, "unit_id": unit.id, "text": unit.explanation,
        "source_signature": row.source_signature, "source_bindings": row.source_bindings,
        "steps": row.steps})


def guard_context(db, child_id, context):
    from .db import Child, Material
    from .source_lineage import learning_source

    if context.get("curriculum_binding") is not None:
        from .curriculum import guard_planning_context

        child = db.get(Child, child_id, populate_existing=True)
        if child is None:
            raise ValueError("Der Kinderzugang wurde geändert.")
        guard_planning_context(db, child, context["curriculum_binding"])
    for ref in context.get("sources", []):
        if ref.get("source_type") == "curated_lab":
            from .learning_labs import resolve as resolve_lab

            actual = resolve_lab(ref.get("reference_id"), ref.get("version"), ref.get("digest"))
            if actual is None or actual["content"] != ref.get("content") or ref.get("subject") not in actual["subjects"]:
                raise ValueError("Die eigene Laborgrundlage wurde geändert.")
            continue
        if ref.get("source_type") == "curated_foundation":
            from .competences import resolve_reference

            if resolve_reference(ref["reference_id"], ref["version"], ref["digest"]) is None:
                raise ValueError("Die eigene Grundlagenregel wurde geändert.")
            continue
        material = db.get(Material, ref["material_id"])
        if material is None or material.child_id != child_id or material.revision != ref["revision"]:
            raise ValueError("Die Grafikquelle wurde während der Vorbereitung geändert.")
        current = learning_source(db, material, revision=ref["revision"])
        if current["content"] != ref["content"] or not current["content"].strip():
            raise ValueError("Die Grafikquelle ist nicht mehr als Lehrgrundlage freigegeben.")


def export_child(db, child_id):
    from .db import LearningUnit

    return [{column.name: getattr(row, column.name) for column in UnitVisualSnapshot.__table__.columns}
            for row in db.scalars(select(UnitVisualSnapshot).join(LearningUnit).where(LearningUnit.child_id == child_id))]


def question_projection(db, unit, question, *, closed=False, hints=0):
    row = db.get(UnitVisualSnapshot, unit.id)
    if row is None or projection(db, unit)["explanation_visual_status"] != "ready":
        return []
    if not closed:
        from .db import Activity

        closed = db.scalar(select(Activity.id).where(Activity.unit_id == unit.id,
            Activity.kind == "explanation", Activity.detail["question_id"].as_string() == question["id"]).limit(1)) is not None
    steps = row.question_steps.get(question["id"], [])
    # An unopened hint must never expose the separate full solution.
    if closed:
        steps = readable_single_step(steps, question.get("explanation"), allow_cutoff=True)
    visible = public_steps(steps, closed=closed, hints=hints)
    return [step for step in visible if not visibly_cut_off(step)]
