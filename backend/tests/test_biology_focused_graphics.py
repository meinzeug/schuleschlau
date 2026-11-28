"""Synthetic-only proof tests; candidates are deliberately not user-facing."""
import copy

import pytest
from schulpilot.biology_focused_graphics import candidate, validate
from test_auto_followup_biology_real_ai_optin import LINES


def source():
    return {"ref": "p1", "subject": "Biologie", "material_id": "a" * 32,
            "revision": 2, "group_id": None, "content": "\n".join(LINES)}


@pytest.mark.parametrize("fact_id,labels,edge_label", [
    ("light_pigment", ["Lichtenergie", "Blattfarbstoff"], ""),
    ("water_stem", ["Stängel", "Blätter"], "Wasser"),
    ("water_roots", ["Wasser", "Wurzeln"], ""),
    ("sugar_use", ["Zucker", "Wachstum und Energie"], ""),
])
def test_specific_solution_scene_reconstructs_literal_source(fact_id, labels, edge_label):
    original = source()
    proof = candidate(original, fact_id)
    assert proof is not None
    validate(proof, original, fact_id)
    block = proof["block"]
    assert block["disclosure"] == "solution"
    assert block["labels"] == labels
    assert block["source_excerpt"] in original["content"]
    assert block["scene"]["steps"][1]["edges"] == [
        {"start": "from", "end": "to", "label": edge_label}]
    changed = copy.deepcopy(proof)
    changed["block"]["scene"]["steps"][1]["edges"][0].update(start="to", end="from")
    with pytest.raises(ValueError):
        validate(changed, original, fact_id)
    with pytest.raises(ValueError):
        validate(proof, {**original, "revision": 3}, fact_id)
    with pytest.raises(ValueError):
        validate(proof, {**original, "ref": "p2"}, fact_id)
    changed = copy.deepcopy(proof)
    changed["block"]["disclosure"] = "given"
    with pytest.raises(ValueError):
        validate(changed, original, fact_id)


@pytest.mark.parametrize("fact_id,old,new", [
    ("light_pigment", "Der grüne Blattfarbstoff nimmt Lichtenergie auf.",
     "Der grüne Blattfarbstoff nimmt keine Lichtenergie auf."),
    ("water_stem", "Das Wasser gelangt durch den Stängel zu den Blättern.",
     "Das Wasser gelangt nicht durch den Stängel zu den Blättern."),
    ("water_roots", "Pflanzen nehmen Wasser mit ihren Wurzeln auf.",
     "Pflanzen nehmen Wasser nicht mit ihren Wurzeln auf."),
    ("sugar_use", "Den Zucker nutzt die Pflanze für Wachstum und Energie.",
     "Den Zucker nutzt die Pflanze nicht für Wachstum und Energie."),
])
def test_negated_or_foreign_facts_never_create_scene(fact_id, old, new):
    original = source()
    assert candidate({**original, "content": original["content"].replace(old, new)}, fact_id) is None
    assert candidate({**original, "subject": "Physik"}, fact_id) is None
    assert candidate({**original, "source_type": "curated_foundation"}, fact_id) is None
    assert candidate({**original, "content": old}, fact_id) is None
    assert candidate({**original, "content": original["content"].replace(old, old + " Das ist falsch.")}, fact_id) is None


def test_task_source_and_solution_binding_rejects_swaps_and_altered_output():
    from schulpilot.biology_focused_graphics import REFERENCES, task_candidate, validate_question_step
    from schulpilot.biology_followup_plan import fixed_tasks

    context = {"sources": [source()], "references": [
        {"id": recipe, "version": 1, "digest": "b" * 64, "subject": "Biologie"}
        for recipe in REFERENCES.values()]}
    first, second = fixed_tasks()
    selected = task_candidate(context, first, source_ref="p1")
    assert selected is not None
    step = {"id": selected["id"], "text": selected["text"], "competence_id": None,
        "disclosure": "solution", "reference": selected["reference"],
        "source_refs": selected["source_refs"], "presentation": {"version": 1,
        "evidence_kind": "knowledge", "blocks": [selected["block"]]}}
    validate_question_step(step, context, first)
    with pytest.raises(ValueError):
        validate_question_step(step, context, second)
    altered = copy.deepcopy(step)
    altered["presentation"]["blocks"][0]["scene"]["steps"][1]["edges"][0]["end"] = "from"
    with pytest.raises(ValueError):
        validate_question_step(altered, context, first)
    assert task_candidate(context, {**first, "answer": "erfunden"}, source_ref="p1") is None
    assert task_candidate(context, first, source_ref="p2") is None


def test_provider_schema_binds_each_fixed_question_to_its_specific_scene():
    from schulpilot import providers, visual_references
    from schulpilot.biology_focused_graphics import REFERENCES
    from schulpilot.biology_followup_plan import ENTRY_PROMPTS, bind_schema, prepare, validate
    from schulpilot.package_prepared_photosynthesis import bind_followup
    from schulpilot.schemas import UnitOutput
    from schulpilot.subject_content import bind_graphic_schema

    original = source()
    references = [{"id": rid, "version": 1, "digest": "b" * 64, "subject": "Biologie", "kind": "scene"}
                  for rid in ["biology.photosynthesis.exchange", *REFERENCES.values()]]
    payload = {"required_subject": "Biologie", "required_topic": "Fotosynthese",
        "study_block": {"mode": "understand", "question_count": 2, "tasks": []},
        "visual_context": {"required": True, "references": references, "sources": [original]}}
    payload = prepare(payload, list(ENTRY_PROMPTS), prior_sources={(original["material_id"], original["revision"])})
    schema = providers.strict_schema(UnitOutput, preserve_limits=True)
    bind_graphic_schema(schema, ["Biologie"])
    providers.indexed_choice_schema(schema, bounded_matches=True)
    bind_schema(schema, payload["biology_followup_plan"], indexed=True)
    visual_references.bind_schema(schema, payload)
    binding = bind_followup(schema, payload)
    assert binding is not None
    diagrams = [row for row in binding.candidates if row["disclosure"] == "solution"]
    assert [row["reference"]["id"] for row in diagrams] == [REFERENCES["light_pigment"], REFERENCES["water_stem"]]
    tasks = payload["biology_followup_plan"]["tasks"]
    assert binding.question_bound(diagrams[0], {**tasks[0], "answer": 0})
    assert binding.question_bound(diagrams[1], {**tasks[1], "answer": 1})
    assert not binding.question_bound(diagrams[0], {**tasks[1], "answer": 1})
    def wire(row):
        return {"id": row["id"], "text": row["text"], "competence_id": None,
                "disclosure": row["disclosure"], "reference": row["reference"],
                "source_refs": row["source_refs"], "presentation": {"version": 1,
                "evidence_kind": "knowledge", "blocks": [row["id"]]}}
    intro = next(row for row in binding.candidates if row["disclosure"] == "given")
    questions = [{**task, "answer": i,
                  "explanation": "Sieh auf die Quelle.", "presentation": None,
                  "field_group": None, "explanation_steps": [wire(diagram)]}
                 for i, (task, diagram) in enumerate(zip(tasks, diagrams, strict=True))]
    model_output = {"subject": "Biologie", "topic": "Fotosynthese", "explanation": "Pflanzen.",
                    "explanation_steps": [wire(intro)], "questions": questions}
    decoded = binding.hydrate(model_output)
    providers.decode_choice_indices(decoded)
    unit = UnitOutput.model_validate(decoded).model_dump(mode="json")
    validate(payload, unit)
    wrong_hint = copy.deepcopy(unit)
    wrong_hint["questions"][0]["hints"] = [wrong_hint["questions"][0]["answer"]]
    with pytest.raises(ValueError):
        validate(payload, wrong_hint)
    from schulpilot.biology_focused_graphics import validate_question_step
    from schulpilot.scene_quote_repair import expand_scene_quotes

    expand_scene_quotes(unit, payload["visual_context"])
    for question in unit["questions"]:
        validate_question_step(question["explanation_steps"][0], payload["visual_context"], question)
    tampered = copy.deepcopy(unit)
    altered = tampered["questions"][1]["explanation_steps"][0]
    altered["presentation"]["blocks"][0]["source_excerpt"] = "Erfundener Beleg."
    expand_scene_quotes(tampered, payload["visual_context"])
    with pytest.raises(ValueError):
        validate_question_step(altered, payload["visual_context"], tampered["questions"][1])
    swapped = copy.deepcopy(model_output)
    swapped["questions"][1]["explanation_steps"] = [wire(diagrams[0])]
    with pytest.raises(ValueError):
        binding.hydrate(swapped)


def test_solution_visibility_only_after_answer():
    from schulpilot import visual_references
    from schulpilot.biology_focused_graphics import REFERENCES, task_candidate
    from schulpilot.biology_followup_plan import fixed_tasks

    context = {"sources": [source()], "references": [
        {"id": recipe, "version": 1, "digest": "b" * 64, "subject": "Biologie"}
        for recipe in REFERENCES.values()]}
    selected = task_candidate(context, fixed_tasks()[0], source_ref="p1")
    step = {"id": selected["id"], "text": selected["text"], "competence_id": None,
            "disclosure": "solution", "reference": selected["reference"],
            "source_refs": selected["source_refs"], "presentation": {"version": 1,
            "evidence_kind": "knowledge", "blocks": [selected["block"]]}}
    assert visual_references.public_steps([step], hints=3, closed=False) == []
    assert len(visual_references.public_steps([step], hints=3, closed=True)) == 1


def test_entry_schema_binds_two_specific_figures_without_answer_disclosure():
    import hashlib

    from schulpilot import learning_entry, package_part_output, providers, visual_references
    from schulpilot.biology_entry_plan import with_first_entry
    from schulpilot.biology_focused_graphics import REFERENCES, validate_question_step
    from schulpilot.schemas import PackageOutput
    from schulpilot.subject_content import bind_graphic_schema

    page = {**source(), "group_id": "g1"}
    refs = [{"id": rid, "version": 1, "digest": "b" * 64, "subject": "Biologie", "kind": "scene"}
            for rid in ["biology.photosynthesis.exchange", *REFERENCES.values()]]
    payload = {"package_partition": 1, "package_plan_digest": "a" * 64,
        "selected_groups": [{"id": "g1", "subject": "Biologie", "estimated_minutes": 8}],
        "materials": [{"group_id": "g1", "subject": "Biologie", "content": page["content"]}],
        "visual_context": {"required": True, "references": refs, "sources": [page]},
        "learning_entry": {"units": [{"group_id": "g1", "subject": "Biologie", "allocation_version": 2,
            "prefix": hashlib.sha256(b"g1").hexdigest()[:8], "entry_mode": "source_probe", "probes": []}],
            "references": []}}
    payload = with_first_entry(payload, set())
    specs = learning_entry._specs(payload["learning_entry"]["units"][0], 2)
    schema = providers.strict_schema(PackageOutput, preserve_limits=True)
    payload, _ = providers.prepare_package_schema(schema, payload, partition=True)
    bind_graphic_schema(schema, ["Biologie"])
    visual_references.bind_schema(schema, payload)
    learning_entry.bind_entry_schema(schema, payload)
    binding = package_part_output.bind_schema(schema, payload)
    diagrams = [row for row in binding.candidates if row["disclosure"] == "solution"]
    assert [row["reference"]["id"] for row in diagrams] == [REFERENCES["water_roots"], REFERENCES["sugar_use"]]
    def wire(row):
        return {"id": row["id"], "text": row["text"], "competence_id": None,
                "disclosure": row["disclosure"], "reference": row["reference"],
                "source_refs": row["source_refs"], "presentation": {"version": 1,
                "evidence_kind": "knowledge", "blocks": [row["id"]]}}
    intro = next(row for row in binding.candidates if row["disclosure"] == "given")
    questions = [{**{key: spec[key] for key in learning_entry.CORE}, "hints": spec["hints"],
        "explanation": "Sieh auf die Seite.", "presentation": None, "field_group": None,
        "explanation_steps": [wire(diagram)]} for spec, diagram in zip(specs, diagrams, strict=True)]
    model_output = {"units": [{"group_id": "g1", "subject": "Biologie", "topic": "Fotosynthese",
        "explanation": "Pflanzen.", "explanation_steps": [wire(intro)], "questions": questions}]}
    decoded = PackageOutput.model_validate(binding.hydrate(model_output)).model_dump(mode="json")
    learning_entry.validate_entry_output(payload, decoded)
    wrong_hint = copy.deepcopy(decoded)
    wrong_hint["units"][0]["questions"][1]["hints"] = ["Die Pflanze wächst und braucht Energie."]
    with pytest.raises(ValueError):
        learning_entry.validate_entry_output(payload, wrong_hint)
    from schulpilot.scene_quote_repair import expand_scene_quotes

    expand_scene_quotes(decoded, payload["visual_context"])
    for question in decoded["units"][0]["questions"]:
        validate_question_step(question["explanation_steps"][0], payload["visual_context"], question, group_id="g1")
        assert visual_references.public_steps(question["explanation_steps"], hints=3, closed=False) == []
        stale = copy.deepcopy(payload["visual_context"])
        stale["sources"][0]["revision"] += 1
        with pytest.raises(ValueError):
            validate_question_step(question["explanation_steps"][0], stale, question, group_id="g1")
        with pytest.raises(ValueError):
            validate_question_step(question["explanation_steps"][0], payload["visual_context"], question, group_id="g2")
    swapped = copy.deepcopy(model_output)
    swapped["units"][0]["questions"][1]["explanation_steps"] = [wire(diagrams[0])]
    with pytest.raises(ValueError):
        binding.hydrate(swapped)


def test_public_mobile_fixture_matches_exact_synthetic_candidates():
    import json
    import re
    from pathlib import Path

    from schulpilot import learning_scenes

    path = Path(__file__).resolve().parents[2] / "testdata" / "biology_focused_scenes_synthetic.json"
    fixtures = json.loads(path.read_text())
    dart = (path.parents[1] / "app" / "test" / "biology_focused_scene_test.dart").read_text()
    embedded = re.search(r"jsonDecode\(\s*r'''(.*?)'''\s*,?\s*\)", dart, re.S)
    assert embedded and json.loads(embedded.group(1)) == fixtures
    for row in fixtures:
        block = copy.deepcopy(candidate(source(), row["id"])["block"])
        block.pop("source_excerpt")
        block["scene"] = learning_scenes.public_scene(learning_scenes.SceneV1.model_validate(block["scene"]))
        assert row["block"] == block


@pytest.mark.parametrize("index,answer", [
    (0, "mit den Wurzeln"),
    (1, "Energie und Wachstum"),
])
def test_other_correct_prose_is_not_mistakenly_marked_incorrect(index, answer):
    from schulpilot.answer_evaluation import evaluate
    from schulpilot.biology_entry_plan import fixed_tasks

    task = fixed_tasks("12345678")[index]
    assert evaluate(task, task["answer"])["outcome"] == "correct"
    assert evaluate(task, answer)["outcome"] == "uncertain"
