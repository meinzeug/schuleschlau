"""Artificial source evidence only; no provider call or learner data."""
import copy

import pytest
from schulpilot import package_output_transport, package_part_output, package_transport, visual_references
from schulpilot.db import DB
from schulpilot.package_prepared_photosynthesis import REFERENCE, bases
from schulpilot.schemas import PackageOutput, PracticeUnitOutput, UnitOutput
from test_package_prepared_graphics import bind, payload_for, wire_step

SOURCE = ("Pflanzen und Photosynthese\n\nPflanzen nehmen Wasser und Kohlenstoffdioxid auf.\n"
          "Mit Licht bilden sie Zucker und geben Sauerstoff ab.")
SOURCE_PARTS = ("Pflanzen brauchen Licht\n\nBlätter nehmen Kohlenstoffdioxid aus der Luft auf.\n"
                "Die Wurzeln nehmen Wasser auf.\nMit Licht bilden Pflanzen Zucker und geben Sauerstoff ab.")
SOURCE_SPLIT = ("Pflanzen brauchen Licht.\nPflanzen nehmen Wasser über die Wurzeln auf.\n"
                "Die Blätter nehmen Kohlenstoffdioxid aus der Luft auf.\n"
                "Mit Licht können grüne Pflanzen Zucker bilden.\nDabei entsteht Sauerstoff.")


def test_split_original_sentences_offer_the_existing_source_bound_scene(api):
    selected = list(bases(SOURCE_SPLIT))
    assert len(selected) == 1
    block = selected[0]
    assert block["source_excerpt"] in SOURCE_SPLIT
    assert block["labels"] == ["Wasser", "Kohlenstoffdioxid", "Zucker", "Sauerstoff"]
    assert [phase["highlight"] for phase in block["scene"]["steps"]] == [["o0", "o1"], ["o2", "o3"]]
    assert all(not phase["edges"] for phase in block["scene"]["steps"])
    from schulpilot.subject_content import public_presentation

    public = public_presentation({"version": 1, "evidence_kind": "knowledge",
                                  "blocks": [{**block, "disclosure": "given"}]})["blocks"][0]
    assert public["photosynthesis_formation_only"] is True
    assert "source_excerpt" not in public
    original = list(bases(SOURCE))[0]
    original_public = public_presentation({"version": 1, "evidence_kind": "knowledge",
        "blocks": [{**original, "disclosure": "given"}]})["blocks"][0]
    assert "photosynthesis_formation_only" not in original_public
    payload = payload_for(SOURCE_SPLIT, "Biologie")
    with DB() as db:
        payload["visual_context"]["references"] = visual_references.candidates(
            db, "Biologie", SOURCE_SPLIT, package_prepared=True)
    _, binding = bind(payload)
    assert binding is not None
    assert all(not row["term_in_source"] for row in binding.candidates)


@pytest.mark.parametrize("source", [
    SOURCE_SPLIT.replace("nehmen Wasser über", "nehmen kein Wasser über"),
    SOURCE_SPLIT.replace("nehmen Kohlenstoffdioxid", "nehmen Sauerstoff"),
    SOURCE_SPLIT.replace("können grüne Pflanzen Zucker bilden", "können grüne Pflanzen keinen Zucker bilden"),
    SOURCE_SPLIT.replace("Dabei entsteht Sauerstoff.", "Dabei entsteht Kohlenstoffdioxid."),
    SOURCE_SPLIT.replace("Dabei entsteht Sauerstoff.", ""),
])
def test_split_original_sentences_reject_missing_or_contradictory_claims(source):
    assert not list(bases(source))


def test_leaf_and_root_wording_compiles_the_exact_three_source_sentences():
    selected = list(bases(SOURCE_PARTS))
    assert len(selected) == 1
    block = selected[0]
    assert block['source_excerpt'] in SOURCE_PARTS
    assert block['labels'] == ['Wasser', 'Kohlenstoffdioxid', 'Zucker', 'Sauerstoff']
    assert [phase['highlight'] for phase in block['scene']['steps']] == [['o0', 'o1'], ['o2', 'o3']]
    assert all(not phase['edges'] for phase in block['scene']['steps'])
    payload = payload_for(SOURCE_PARTS, 'Biologie')
    with DB() as db:
        payload['visual_context']['references'] = visual_references.candidates(db, 'Biologie', SOURCE_PARTS, package_prepared=True)
    _, binding = bind(payload)
    assert binding is not None
    assert all(not row['term_in_source'] for row in binding.candidates)
    assert binding.question_bound(binding.candidates[0], {'prompt': 'Was nehmen Pflanzen auf?'})
    assert not binding.question_bound(binding.candidates[0], {'prompt': 'Was nehmen Pflanzen bei Fotosynthese auf?'})


@pytest.mark.parametrize('source', [
    SOURCE_PARTS.replace('nehmen Wasser auf', 'nehmen kein Wasser auf'),
    SOURCE_PARTS.replace('geben Sauerstoff ab', 'nehmen Sauerstoff auf'),
    SOURCE_PARTS.replace('Blätter nehmen Kohlenstoffdioxid', 'Blätter nehmen Sauerstoff'),
])
def test_leaf_and_root_variant_never_invents_missing_or_negated_facts(source):
    assert not list(bases(source))


@pytest.mark.parametrize("known", [False, True])
def test_prepared_questions_only_require_the_term_when_it_is_in_the_source(api, known):
    from schulpilot.package_prepared_photosynthesis import Binding, prompt_pattern

    source = SOURCE if known else SOURCE.split("\n\n", 1)[1]
    payload = payload_for(source, "Biologie")
    with DB() as db:
        payload["visual_context"]["references"] = visual_references.candidates(db, "Biologie", source, package_prepared=True)
    _, binding = bind(payload)
    assert isinstance(binding, Binding)
    candidate = next(row for row in binding.candidates if row["disclosure"] == "solution")
    assert candidate["term_in_source"] is known
    term_question = {"prompt": "Was nehmen Pflanzen bei der Fotosynthese auf?"}
    simple_question = {"prompt": "Was nehmen Pflanzen auf?"}
    assert binding.question_bound(candidate, term_question) is known
    assert binding.question_bound(candidate, simple_question) is not known
    assert bool(__import__("re").search(prompt_pattern(candidate), simple_question["prompt"])) is not known


def test_fotosynthese_uses_verified_exchange_not_unrelated_plant_anatomy():
    payload = payload_for(SOURCE, "Biologie")
    with DB() as db:
        payload["visual_context"]["references"] = visual_references.candidates(db, "Biologie", SOURCE, package_prepared=True)
    ids = {row["id"] for row in payload["visual_context"]["references"]}
    assert REFERENCE in ids
    assert "biology.plant.structure" not in ids
    schema, binding = bind(payload)
    assert binding is not None
    # Azure strict output rejects line breaks inside string enum literals.
    def enum_strings(node):
        if isinstance(node, dict):
            yield from (value for value in node.get("enum", []) if isinstance(value, str))
            for value in node.values():
                yield from enum_strings(value)
        elif isinstance(node, list):
            for value in node:
                yield from enum_strings(value)
    assert all("\n" not in value for value in enum_strings(schema))
    intro = next(row for row in binding.candidates if row["disclosure"] == "given")
    answer = next(row for row in binding.candidates if row["disclosure"] == "solution")
    assert {row["disclosure"] for row in binding.candidates} == {"given", "solution"}
    assert intro["text"] == answer["text"] == " ".join(intro["block"]["source_excerpt"].split())
    questions = []
    for n, (prompt, solution) in enumerate((("Welches Gas nehmen Pflanzen bei der Fotosynthese auf?", "Kohlenstoffdioxid"),
                                             ("Welches Gas geben Pflanzen bei der Fotosynthese ab?", "Sauerstoff"))):
        questions.append({"id": f"q{n}", "type": "short", "prompt": prompt, "answer": solution,
                          "options": [], "accepted": [], "hints": ["Lies den Satz genau."],
                          "explanation": SOURCE, "presentation": None, "field_group": None,
                          "explanation_steps": [wire_step(answer)]})
    output = {"units": [{"group_id": "g1", "subject": "Biologie", "topic": "Fotosynthese",
                        "explanation": SOURCE, "explanation_steps": [wire_step(intro)], "questions": questions}]}
    codec = package_output_transport.bind(package_transport.schema_projection(schema))
    result = binding.hydrate(codec.decode(codec.encode(output)))
    result = PackageOutput.model_validate(result).model_dump(mode="json")
    package_part_output.validate(result)
    with DB() as db:
        visual_references.validate_output(db, result, payload)
    block = result["units"][0]["explanation_steps"][0]["presentation"]["blocks"][0]
    assert block["labels"] == ["Wasser", "Kohlenstoffdioxid", "Zucker", "Sauerstoff"]
    assert [phase["highlight"] for phase in block["scene"]["steps"]] == [["o0", "o1"], ["o2", "o3"]]
    assert all(not phase["edges"] for phase in block["scene"]["steps"])


@pytest.mark.parametrize("source", [
    "Pflanzen nehmen Wasser und Kohlenstoffdioxid auf.",
    "Pflanzen nehmen Wasser und Sauerstoff auf. Mit Licht bilden sie Zucker und geben Kohlenstoffdioxid ab.",
    "Pflanzen nehmen Wasser und Kohlenstoffdioxid nicht auf. Mit Licht bilden sie Zucker und geben Sauerstoff ab.",
])
def test_no_scene_is_invented_for_unmatched_or_negated_text(source):
    assert not list(bases(source))


def test_anatomy_remains_available_when_all_positions_are_proven():
    with DB() as db:
        refs = visual_references.candidates(db, "Biologie", "Die Pflanze: Blüte, Blatt, Stängel, Wurzel.")
    assert "biology.plant.structure" in {row["id"] for row in refs}


def test_prepared_scene_rejects_changed_labels_and_unrelated_questions():
    payload = payload_for(SOURCE, "Biologie")
    with DB() as db:
        payload["visual_context"]["references"] = visual_references.candidates(db, "Biologie", SOURCE, package_prepared=True)
    _, binding = bind(payload)
    candidate = next(row for row in binding.candidates if row["disclosure"] == "solution")
    block = copy.deepcopy(candidate["block"])
    block["labels"][0] = "Luft"
    from schulpilot.subject_content import Graphic

    with pytest.raises(ValueError):
        visual_references._meaningful(Graphic.model_validate(block), {"id": REFERENCE, "kind": "scene"},
                                      sources=[SOURCE])
    assert not binding.question_bound(candidate, {"prompt": "Welche Farbe hat das Meer?"})


def test_goal_bound_followup_keeps_questions_and_uses_same_proven_scene():
    from schulpilot import providers
    from schulpilot.package_prepared_photosynthesis import bind_followup
    from schulpilot.subject_content import bind_graphic_schema

    base = payload_for(SOURCE, "Biologie")
    with DB() as db:
        refs = visual_references.candidates(db, "Biologie", SOURCE, package_prepared=True)
    source = {**base["visual_context"]["sources"][0], "group_id": None}
    payload = {"review": True, "practice_kind": "repair", "required_subject": "Biologie",
               "required_topic": "Fotosynthese", "focus_goal_ids": ["g1"],
               "learning_goals": [{"id": "g1", "label": "Stoffaufnahme unterscheiden", "source_excerpt": SOURCE}],
               "visual_context": {"required": True, "references": refs, "sources": [source]}}
    schema = providers.strict_schema(PracticeUnitOutput, preserve_limits=True)
    providers.indexed_choice_schema(schema, bounded_matches=True)
    providers.bind_practice_tasks(schema, providers.practice_tasks(payload))
    bind_graphic_schema(schema, ["Biologie"])
    visual_references.bind_schema(schema, payload)
    binding = bind_followup(schema, payload)
    assert binding is not None
    intro = next(row for row in binding.candidates if row["disclosure"] == "given")
    solution = next(row for row in binding.candidates if row["disclosure"] == "solution")
    questions = []
    for n, answer in enumerate(("Kohlenstoffdioxid", "Wasser"), start=1):
        questions.append({"id": f"q{n}", "learning_goal_id": "g1", "type": "short",
                          "prompt": "Welches Gas nehmen Pflanzen bei der Fotosynthese auf?" if n == 1
                                    else "Was nehmen Pflanzen bei der Fotosynthese außer Kohlenstoffdioxid auf?",
                          "answer": answer, "options": [], "accepted": [], "hints": ["Lies genau."],
                          "explanation": SOURCE, "presentation": None, "field_group": None,
                          "explanation_steps": [wire_step(solution)]})
    wire = {"subject": "Biologie", "topic": "Fotosynthese", "explanation": SOURCE,
            "explanation_steps": [wire_step(intro)], "questions": questions}
    hydrated = binding.hydrate(wire)
    result = PracticeUnitOutput.model_validate(hydrated).model_dump(mode="json")
    with DB() as db:
        visual_references.validate_output(db, result, payload)
    assert [(q["id"], q["learning_goal_id"], q["answer"]) for q in result["questions"]] == [
        ("q1", "g1", "Kohlenstoffdioxid"), ("q2", "g1", "Wasser")]


def test_explicit_notebook_round_can_use_same_source_bound_scene(monkeypatch):
    from schulpilot import providers
    from schulpilot.package_prepared_photosynthesis import bind_followup
    from schulpilot.subject_content import bind_graphic_schema

    base = payload_for(SOURCE, "Biologie")
    with DB() as db:
        refs = visual_references.candidates(db, "Biologie", SOURCE, package_prepared=True)
    source = {**base["visual_context"]["sources"][0], "group_id": None}
    payload = {"function": "unit", "notebook_practice": {"version": 1, "question_count": 2},
               "review": False, "required_subject": "Biologie", "required_topic": "Fotosynthese",
               "visual_context": {"required": True, "references": refs, "sources": [source]}}
    schema = providers.strict_schema(UnitOutput, preserve_limits=True)
    providers.indexed_choice_schema(schema, bounded_matches=True)
    bind_graphic_schema(schema, ["Biologie"])
    visual_references.bind_schema(schema, payload)
    binding = bind_followup(schema, payload)
    assert binding is not None
    intro = next(row for row in binding.candidates if row["disclosure"] == "given")
    solution = next(row for row in binding.candidates if row["disclosure"] == "solution")
    questions = [{"id": f"q{n}", "type": "short", "prompt": prompt, "answer": answer,
                  "options": [], "accepted": [], "hints": ["Lies genau."], "explanation": SOURCE,
                  "presentation": None, "field_group": None, "explanation_steps": [wire_step(solution)]}
                 for n, (prompt, answer) in enumerate([
                    ("Welches Gas nehmen Pflanzen bei der Fotosynthese auf?", "Kohlenstoffdioxid"),
                    ("Welches Gas geben Pflanzen bei der Fotosynthese ab?", "Sauerstoff")], 1)]
    wire = {"subject": "Biologie", "topic": "Fotosynthese", "explanation": SOURCE,
            "explanation_steps": [wire_step(intro)], "questions": questions}
    result = binding.hydrate(copy.deepcopy(wire))
    result = UnitOutput.model_validate(result).model_dump(mode="json")
    with DB() as db:
        visual_references.validate_output(db, result, payload)
    assert len(result["questions"]) == 2
    assert result["explanation_steps"][0]["reference"]["id"] == REFERENCE
    assert bind_followup(schema, {**payload, "notebook_practice": None}) is None
    assert bind_followup(schema, {**payload, "required_subject": "Physik"}) is None
    from test_presentation_capability_paths import _config, _transport

    calls = _transport(monkeypatch, "openrouter", wire)
    payload["material"] = {"subject": "Biologie", "topic": "Fotosynthese", "content": SOURCE, "uncertainties": []}
    result = providers.request_provider(_config("openrouter"), "unit", payload)
    assert len(calls) == 1
    assert result.data["explanation_steps"][0]["reference"]["id"] == REFERENCE


@pytest.mark.parametrize("mutation", ["not_review", "other_subject", "no_practice", "homework"])
def test_followup_does_not_replace_other_unit_contracts(mutation):
    from schulpilot.package_prepared_photosynthesis import bind_followup

    payload = {"review": True, "practice_kind": "repair", "required_subject": "Biologie"}
    payload.update({"not_review": {"review": False}, "other_subject": {"required_subject": "Physik"},
                    "no_practice": {"practice_kind": "other"}, "homework": {"homework_practice": True}}[mutation])
    assert bind_followup({}, payload) is None


SOURCE_ENERGY = ("Mit Lichtenergie stellt die Pflanze aus Wasser und\n"
                 "Kohlenstoffdioxid bei der Fotosynthese Zucker her.\n\n"
                 "Dabei entsteht Sauerstoff, der an die Luft gelangt.")


def test_literally_taught_energy_formulation_selects_source_bound_graphic(api):
    selected = list(bases(SOURCE_ENERGY))
    assert len(selected) == 1
    block = selected[0]
    assert block["source_excerpt"] == SOURCE_ENERGY
    assert block["labels"] == ["Wasser", "Kohlenstoffdioxid", "Zucker", "Sauerstoff"]
    assert [phase["highlight"] for phase in block["scene"]["steps"]] == [["o0", "o1"], ["o2", "o3"]]
    payload = payload_for(SOURCE_ENERGY, "Biologie")
    with DB() as db:
        payload["visual_context"]["references"] = visual_references.candidates(
            db, "Biologie", SOURCE_ENERGY, package_prepared=True)
    _, binding = bind(payload)
    assert binding is not None
    assert all(row["reference"]["id"] == REFERENCE and row["term_in_source"] for row in binding.candidates)


@pytest.mark.parametrize("source", [
    SOURCE_ENERGY.replace("stellt die Pflanze", "stellt die Pflanze nicht"),
    SOURCE_ENERGY.replace("Lichtenergie", "Wärmeenergie"),
    SOURCE_ENERGY.replace("Kohlenstoffdioxid", "Sauerstoff", 1),
    SOURCE_ENERGY.replace("Zucker her", "keinen Zucker her"),
    SOURCE_ENERGY.replace("entsteht Sauerstoff", "entsteht kein Sauerstoff"),
    SOURCE_ENERGY.replace("Dabei entsteht Sauerstoff, der an die Luft gelangt.", ""),
    "Falsch: " + SOURCE_ENERGY,
    SOURCE_ENERGY + " Diese Aussage ist falsch.",
])
def test_energy_formulation_requires_every_positive_source_fact(source):
    assert not list(bases(source))


def test_energy_binding_accepts_plant_singular_without_inventing_another_subject(api):
    import re

    from schulpilot.package_prepared_photosynthesis import prompt_pattern

    payload = payload_for(SOURCE_ENERGY, "Biologie")
    with DB() as db:
        payload["visual_context"]["references"] = visual_references.candidates(
            db, "Biologie", SOURCE_ENERGY, package_prepared=True)
    _, binding = bind(payload)
    candidate = binding.candidates[0]
    for text in ("Was braucht die Pflanze für die Fotosynthese?", "Was brauchen Pflanzen für die Fotosynthese?"):
        assert binding.question_bound(candidate, {"prompt": text})
        assert re.search(prompt_pattern(candidate), text)
    assert not binding.question_bound(candidate, {"prompt": "Was brauchen Pflanzenteile für die Fotosynthese?"})
    assert not binding.question_bound(candidate, {"prompt": "Was braucht das Tier für die Fotosynthese?"})
    assert not binding.question_bound(candidate, {"prompt": "Was braucht die Pflanze?"})


def test_understanding_stage_binds_only_supported_source_and_hides_literal_answer():
    from schulpilot import providers
    from schulpilot.package_prepared_photosynthesis import bind_followup
    from schulpilot.subject_content import bind_graphic_schema

    base = payload_for(SOURCE_ENERGY, "Biologie")
    with DB() as db:
        refs = visual_references.candidates(db, "Biologie", SOURCE_ENERGY, package_prepared=True)
    source = {**base["visual_context"]["sources"][0], "group_id": None}
    payload = {"required_subject": "Biologie", "required_topic": "Fotosynthese",
               "study_block": {"mode": "understand", "question_count": 2, "tasks": [
                   {"source_excerpt": "Mit Lichtenergie stellt die Pflanze aus Wasser und Kohlenstoffdioxid bei der Fotosynthese Zucker her."},
                   {"source_excerpt": "Dabei entsteht Sauerstoff, der an die Luft gelangt."}]},
               "visual_context": {"required": True, "references": refs, "sources": [source]}}
    schema = providers.strict_schema(UnitOutput, preserve_limits=True)
    providers.indexed_choice_schema(schema, bounded_matches=True)
    bind_graphic_schema(schema, ["Biologie"])
    visual_references.bind_schema(schema, payload)
    binding = bind_followup(schema, payload)
    assert binding is not None
    solution = next(row for row in binding.candidates if row["disclosure"] == "solution")
    assert not binding.question_bound(solution, {"type": "short", "prompt": "Was bilden Pflanzen bei der Fotosynthese?",
                                                "answer": "Zucker", "accepted": []})
    assert not binding.question_bound(solution, {"type": "choice", "prompt": "Was brauchen Pflanzen bei der Fotosynthese?",
                                                "answer": 0, "options": ["Wasser", "Erde"]})
    assert binding.question_bound(solution, {"type": "choice", "prompt": "Wozu nutzen Pflanzen Fotosynthese?",
                                            "answer": 0, "options": ["Zum Wachstum", "Zum Laufen"]})
    assert binding.question_bound(solution, {"type": "choice", "prompt": "Wozu nutzen Pflanzen Fotosynthese?",
                                            "answer": "Zum Wachstum", "options": ["Zum Wachstum", "Zum Laufen"]})
    intro = next(row for row in binding.candidates if row["disclosure"] == "given")
    questions = [{"id": f"q{number}", "type": "choice", "prompt": prompt,
                  "answer": 0, "options": options, "accepted": [], "hints": ["Überlege genau."],
                  "explanation": "Ein künstlicher Testtext.", "presentation": None,
                  "field_group": None, "explanation_steps": [wire_step(solution)]}
                 for number, (prompt, options) in enumerate([
                     ("Was geschieht ohne Licht bei der Fotosynthese der Pflanze?", ["Sie läuft nicht ab", "Sie läuft schneller"]),
                     ("Wofür nutzt die Pflanze Zucker aus der Fotosynthese?", ["Für Wachstum und Energie", "Zum Fliegen"])], 1)]
    wire = {"subject": "Biologie", "topic": "Fotosynthese", "explanation": "Ein künstlicher Testtext.",
            "explanation_steps": [wire_step(intro)], "questions": questions}
    decoded = binding.hydrate(copy.deepcopy(wire))
    providers.decode_choice_indices(decoded)
    result = UnitOutput.model_validate(decoded).model_dump(mode="json")
    with DB() as db:
        visual_references.validate_output(db, result, payload)
    assert [q["answer"] for q in result["questions"]] == ["Sie läuft nicht ab", "Für Wachstum und Energie"]
    from schulpilot.visual_references import public_steps
    assert public_steps(result["questions"][0]["explanation_steps"], hints=3, closed=False) == []
    invalid = copy.deepcopy(wire)
    invalid["questions"][0]["prompt"] = "PRIVATE Fotosynthese?"
    with pytest.raises(ValueError, match="Pflanzenanker") as rejected:
        binding.hydrate(invalid)
    assert "PRIVATE" not in str(rejected.value)
    assert bind_followup(schema, {**payload, "study_block": {"mode": "recall"}}) is None
    assert bind_followup(schema, {**payload, "required_topic": "Zellaufbau"}) is None
    assert bind_followup(schema, {**payload, "required_topic": "Zellaufbau und Fotosynthese"}) is None
    mixed_tasks = {**payload["study_block"], "tasks": [payload["study_block"]["tasks"][0],
        {"source_excerpt": "Der Zellkern steuert die Zelle."}]}
    assert bind_followup(schema, {**payload, "study_block": mixed_tasks}) is None
    assert bind_followup(schema, {**payload, "study_block": {"mode": "understand", "question_count": 2}}) is None
    water = "Pflanzen nehmen Wasser mit ihren Wurzeln auf."
    related_source = {**source, "content": water + "\n\n" + SOURCE_ENERGY}
    related_tasks = {**payload["study_block"], "tasks": [{"source_excerpt": water}, payload["study_block"]["tasks"][1]]}
    related = {**payload, "study_block": related_tasks,
        "visual_context": {**payload["visual_context"], "sources": [related_source]}}
    assert bind_followup(schema, related) is not None
    # A matching sentence from another source cannot complete this process.
    separate = {**related, "visual_context": {**related["visual_context"], "sources": [source,
        {**source, "ref": "p2", "content": water}]}}
    assert bind_followup(schema, separate) is None
    incomplete = {**payload, "visual_context": {**payload["visual_context"],
        "sources": [{**source, "content": SOURCE_ENERGY.replace("Dabei entsteht Sauerstoff, der an die Luft gelangt.", "")}]}}
    assert bind_followup(schema, incomplete) is None


def test_plant_anchor_survives_wire_projection():
    import json

    from schulpilot.package_prepared_photosynthesis import prompt_pattern

    payload = payload_for(SOURCE_ENERGY, "Biologie")
    with DB() as db:
        payload["visual_context"]["references"] = visual_references.candidates(
            db, "Biologie", SOURCE_ENERGY, package_prepared=True)
    schema, binding = bind(payload)
    expected = prompt_pattern(binding.candidates[0])
    wire = package_output_transport.bind(package_transport.schema_projection(schema)).wire_schema

    def patterns(value):
        if isinstance(value, dict):
            if isinstance(value.get("pattern"), str):
                yield value["pattern"]
            for child in value.values():
                yield from patterns(child)
        elif isinstance(value, list):
            for child in value:
                yield from patterns(child)

    assert expected in set(patterns(wire)), json.dumps(sorted(set(patterns(wire))))


def test_anchor_rejections_are_fixed_content_free_categories():
    from schulpilot.package_prepared_photosynthesis import Binding

    binding = Binding(())
    candidate = {"term_in_source": True}
    assert binding.question_rejection(candidate, {"prompt": "PRIVATE Wortfolge Fotosynthese"}) == \
        "Der Pflanzenanker fehlt in der vorbereiteten Frage."
    assert binding.question_rejection(candidate, {"prompt": "PRIVATE Pflanze"}) == \
        "Der Fotosyntheseanker passt nicht zur vorbereiteten Quelle."
    assert binding.question_rejection(candidate, {"prompt": "Pflanze und Fotosynthese"}) == \
        "Vorbereitete Grafik passt nicht zu den ausdrücklichen Frageparametern."


@pytest.mark.parametrize("mode", ["source_probe", "reuse_evidence", "prerequisite_probe"])
def test_every_entry_question_keeps_plant_and_photosynthesis_anchor_in_final_wire_schema(mode):
    from schulpilot import learning_entry, providers
    from schulpilot.package_prepared_photosynthesis import PROMPT_PATTERN
    from schulpilot.subject_content import bind_graphic_schema

    payload = payload_for(SOURCE_ENERGY, "Biologie")
    payload["learning_entry"] = {"units": [{"group_id": "g1", "subject": "Biologie",
        "entry_mode": mode, "prefix": "bio", "probes": [], "allocation_version": 2}]}
    with DB() as db:
        payload["visual_context"]["references"] = visual_references.candidates(db, "Biologie", SOURCE_ENERGY, package_prepared=True)
    schema = providers.strict_schema(PackageOutput, preserve_limits=True)
    providers.prepare_package_schema(schema, payload, partition=True)
    bind_graphic_schema(schema, ["Biologie"])
    visual_references.bind_schema(schema, payload)
    learning_entry.bind_entry_schema(schema, payload)
    assert package_part_output.bind_schema(schema, payload) is not None
    codec = package_output_transport.bind(package_transport.schema_projection(schema))
    wire = codec.wire_schema
    prompt_key = codec.aliases["prompt"]
    definitions = wire["$defs"]
    seen = set()
    found = []

    def walk(node):
        if isinstance(node, list):
            for child in node:
                walk(child)
        elif isinstance(node, dict):
            ref = node.get("$ref")
            if isinstance(ref, str) and ref.startswith("#/$defs/"):
                name = ref.rsplit("/", 1)[1]
                if name not in seen:
                    seen.add(name)
                    walk(definitions[name])
            properties = node.get("properties", {})
            if prompt_key in properties:
                field = properties[prompt_key]
                while "$ref" in field:
                    field = definitions[field["$ref"].rsplit("/", 1)[1]]
                found.append(field)
            for key, child in node.items():
                if key != "$defs":
                    walk(child)

    walk(wire)
    assert found
    assert all(field.get("pattern") == PROMPT_PATTERN for field in found)
