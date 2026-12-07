"""Deterministic first entry for one complete synthetic photosynthesis source."""

import copy
import hashlib
import json

import httpx
import pytest
from schulpilot import (
    learning_entry,
    package_output_transport,
    package_part_output,
    package_transport,
    providers,
    visual_references,
)
from schulpilot.biology_entry_plan import with_first_entry
from schulpilot.db import DB, Child, Material
from schulpilot.schemas import PackageOutput
from schulpilot.subject_content import bind_graphic_schema
from test_auto_followup_biology_real_ai_optin import LINES
from test_package_prepared_graphics import payload_for, wire_step

CONTENT = "\n".join(LINES)


def payload(content=CONTENT):
    result = payload_for(content, "Biologie")
    with DB() as db:
        result["visual_context"]["references"] = visual_references.candidates(
            db, "Biologie", content, package_prepared=True
        )
    result["learning_entry"] = {
        "units": [
            {
                "group_id": "g1",
                "subject": "Biologie",
                "prefix": hashlib.sha256(b"g1").hexdigest()[:8],
                "allocation_version": 2,
                "entry_mode": "source_probe",
                "probes": [],
            }
        ],
        "references": [],
    }
    from schulpilot.biology_focused_graphics import add_references
    with DB() as db:
        result = add_references(db, result)
    return result


def test_two_different_source_bound_tasks_are_fixed_in_the_final_transport():
    source = payload()
    second_page = copy.deepcopy(source["visual_context"]["sources"][0])
    second_page["ref"] = "p2"
    second_page["material_id"] = "c" * 32
    source["visual_context"]["sources"].append(second_page)
    planned = with_first_entry(source, set())
    specs = learning_entry._specs(planned["learning_entry"]["units"][0], 2)
    assert [s["answer"] for s in specs] == ["Wurzeln", "Wachstum und Energie"]
    assert [s["role"] for s in specs] == ["prior_check", "practice"]
    assert all("Pflanze" in s["prompt"] and "Fotosynthese" in s["prompt"] for s in specs)
    schema = providers.strict_schema(PackageOutput, preserve_limits=True)
    planned, _ = providers.prepare_package_schema(schema, planned, partition=True)
    bind_graphic_schema(schema, ["Biologie"])
    visual_references.bind_schema(schema, planned)
    learning_entry.bind_entry_schema(schema, planned)
    binding = package_part_output.bind_schema(schema, planned)
    assert binding is not None
    assert all(candidate["source_refs"] == ["p1"] for candidate in binding.candidates)
    codec = package_output_transport.bind(package_transport.schema_projection(schema))
    intro = next(row for row in binding.candidates if row["disclosure"] == "given")
    solutions = [row for row in binding.candidates if row["disclosure"] == "solution"]
    assert [row["reference"]["id"] for row in solutions] == [
        "biology.photosynthesis.root_water", "biology.photosynthesis.sugar_use"]
    questions = [
        {
            **{key: spec[key] for key in learning_entry.CORE},
            "hints": spec["hints"],
            "explanation": "Sieh auf die Heftseite.",
            "presentation": None,
            "field_group": None,
            "explanation_steps": [{**wire_step(solution), "id": solution["id"]}],
        }
        for spec, solution in zip(specs, solutions, strict=True)
    ]
    output = {
        "units": [
            {
                "group_id": "g1",
                "subject": "Biologie",
                "topic": "Fotosynthese",
                "explanation": "Die Quelle beschreibt die Fotosynthese.",
                "explanation_steps": [{**wire_step(intro), "id": intro["id"]}],
                "questions": questions,
            }
        ]
    }
    wire = codec.encode(output)
    decoded = PackageOutput.model_validate(binding.hydrate(codec.decode(wire))).model_dump(mode="json")
    learning_entry.validate_entry_output(planned, decoded)
    providers.validate_factual_package(decoded, planned)
    with DB() as db:
        visual_references.validate_output(db, decoded, planned)
    assert [q["answer"] for q in decoded["units"][0]["questions"]] == ["Wurzeln", "Wachstum und Energie"]
    wrong = copy.deepcopy(decoded)
    wrong["units"][0]["questions"][0]["prompt"] = "Eine Pflanze ohne Themenbezug?"
    with pytest.raises(ValueError):
        learning_entry.validate_entry_output(planned, wrong)


def test_real_entry_builder_uses_only_the_confirmed_group_source(household):
    with DB.begin() as db:
        child = db.get(Child, household[1]["id"])
        page = Material(child_id=child.id, subject="Biologie", topic="Fotosynthese",
            title="Künstliche Fotosyntheseseite", content=CONTENT, confirmed=True, status="confirmed")
        db.add(page)
        db.flush()
        groups = [{"id": "g1", "subject": "Biologie", "estimated_minutes": 8, "material_ids": [page.id]}]
        request = {"function": "package", "package_partition": 0, "package_plan_digest": "a" * 64,
            "selected_groups": [{"id": "g1", "subject": "Biologie", "estimated_minutes": 8}],
            "materials": [{"group_id": "g1", "subject": "Biologie", "topic": page.topic, "content": CONTENT}]}
        request = visual_references.with_visual_context(db, child, request, [page], groups=groups)
        request = learning_entry.with_learning_entry(db, child, request, [page], groups=groups, enabled=True)
        assert request["learning_entry"]["units"][0]["biology_first_entry"]["revision"] == "photosynthesis-entry-plan-1"


@pytest.mark.parametrize("topic,phase,offered", [
    ("Pflanzen und Fotosynthese", "understand", True),
    ("Zellaufbau", "understand", False),
    ("Pflanzen und Fotosynthese", "recall", False),
])
def test_real_study_context_offers_reference_only_for_matching_target(household, topic, phase, offered):
    from schulpilot.biology_followup_plan import ENTRY_PROMPTS, bind_schema, prepare, validate
    from schulpilot.package_prepared_photosynthesis import REFERENCE, bind_followup
    from schulpilot.schemas import UnitOutput

    with DB.begin() as db:
        child = db.get(Child, household[1]["id"])
        page = Material(child_id=child.id, subject="Biologie", topic="Fotosynthese",
            title="Künstliche Fotosyntheseseite", content=CONTENT, confirmed=True, status="confirmed")
        db.add(page)
        db.flush()
        request = {"required_subject": "Biologie", "required_topic": topic,
            "material": {"subject": "Biologie", "topic": topic, "content": CONTENT},
            "study_block": {"mode": phase, "question_count": 2, "tasks": [
                {"source_excerpt": "Pflanzen nehmen Wasser mit ihren Wurzeln auf."},
                {"source_excerpt": "Den Zucker nutzt die Pflanze für Wachstum und Energie."}]}}
        request = visual_references.with_visual_context(db, child, request, [page])
        assert (REFERENCE in {r["id"] for r in request["visual_context"]["references"]}) is offered
        if offered:
            request = prepare(request, list(ENTRY_PROMPTS), prior_sources={(page.id, page.revision)})
            assert [q["answer"] for q in request["biology_followup_plan"]["tasks"]] == [
                "Der grüne Blattfarbstoff nimmt Lichtenergie auf.",
                "Das Wasser gelangt durch den Stängel zu den Blättern."]
            assert [q["options"].index(q["answer"]) for q in request["biology_followup_plan"]["tasks"]] == [0, 1]
            schema = providers.strict_schema(UnitOutput, preserve_limits=True)
            bind_graphic_schema(schema, ["Biologie"])
            providers.indexed_choice_schema(schema, bounded_matches=True)
            bind_schema(schema, request["biology_followup_plan"], indexed=True)
            visual_references.bind_schema(schema, request)
            binding = bind_followup(schema, request)
            assert binding is not None
            intro = next(row for row in binding.candidates if row["disclosure"] == "given")
            solutions = [row for row in binding.candidates if row["disclosure"] == "solution"]
            assert {row["reference"]["id"] for row in solutions} == {
                "biology.photosynthesis.light_capture", "biology.photosynthesis.stem_water"}
            questions = [{**task, "explanation": "Sieh auf den Beleg.",
                "presentation": None, "field_group": None, "explanation_steps": [{**wire_step(solution), "id": solution["id"]}]}
                for task, solution in zip(request["biology_followup_plan"]["tasks"], solutions, strict=True)]
            wire = {"subject": "Biologie", "topic": topic, "explanation": "Ein künstlicher Testtext.",
                "explanation_steps": [{**wire_step(intro), "id": intro["id"]}], "questions": questions}
            decoded = UnitOutput.model_validate(binding.hydrate(wire)).model_dump(mode="json")
            validate(request, decoded)
            visual_references.validate_output(db, decoded, request)
            invalid = copy.deepcopy(decoded)
            invalid["questions"][0]["answer"] = "Sauerstoff"
            with pytest.raises(ValueError):
                validate(request, invalid)


def test_followup_plan_requires_exact_prior_questions_and_same_source_revision():
    from schulpilot.biology_followup_plan import ENTRY_PROMPTS, prepare

    base = payload()
    source = {**base["visual_context"]["sources"][0], "group_id": None}
    value = {"required_subject": "Biologie", "required_topic": "Fotosynthese",
        "study_block": {"mode": "understand", "question_count": 2, "tasks": []},
        "visual_context": {**base["visual_context"], "sources": [source]}}
    good = {(source["material_id"], source["revision"])}
    assert "biology_followup_plan" in prepare(value, list(ENTRY_PROMPTS), prior_sources=good)
    for prior, refs in (([], good), ([*ENTRY_PROMPTS, "Weitere Frage"], good),
                        (list(ENTRY_PROMPTS), {(source["material_id"], source["revision"] + 1)}),
                        (list(ENTRY_PROMPTS), set())):
        assert "biology_followup_plan" not in prepare(value, prior, prior_sources=refs)
    incomplete = copy.deepcopy(value)
    incomplete["visual_context"]["sources"][0]["content"] = CONTENT.replace(
        "Der grüne Blattfarbstoff nimmt Lichtenergie auf.", "Der grüne Blattfarbstoff nimmt keine Lichtenergie auf.")
    assert "biology_followup_plan" not in prepare(incomplete, list(ENTRY_PROMPTS), prior_sources=good)


def test_followup_real_provider_adapter_keeps_choice_contract_and_source_bound_graphic(household, monkeypatch):
    from schulpilot.biology_followup_plan import ENTRY_PROMPTS, bind_schema, prepare
    from schulpilot.package_prepared_photosynthesis import bind_followup
    from schulpilot.schemas import UnitOutput
    from test_presentation_capability_paths import _config

    with DB.begin() as db:
        child = db.get(Child, household[1]["id"])
        page = Material(child_id=child.id, subject="Biologie", topic="Fotosynthese",
            title="Künstliche Fotosyntheseseite", content=CONTENT, confirmed=True, status="confirmed")
        db.add(page)
        db.flush()
        request = {"required_subject": "Biologie", "required_topic": "Fotosynthese", "grade": 6,
            "material": {"subject": "Biologie", "topic": "Fotosynthese", "content": CONTENT},
            "previous_prompts": list(ENTRY_PROMPTS),
            "study_block": {"mode": "understand", "question_count": 2, "tasks": []}}
        request = visual_references.with_visual_context(db, child, request, [page])
        request = prepare(request, list(ENTRY_PROMPTS), prior_sources={(page.id, page.revision)})
    schema = providers.strict_schema(UnitOutput, preserve_limits=True)
    bind_graphic_schema(schema, ["Biologie"])
    providers.indexed_choice_schema(schema, bounded_matches=True)
    bind_schema(schema, request["biology_followup_plan"], indexed=True)
    visual_references.bind_schema(schema, request)
    binding = bind_followup(schema, request)
    assert binding is not None
    intro = next(row for row in binding.candidates if row["disclosure"] == "given")
    solutions = [row for row in binding.candidates if row["disclosure"] == "solution"]
    questions = [{**task, "answer": task["options"].index(task["answer"]), "explanation": "Sieh auf den Beleg.",
        "presentation": None, "field_group": None, "explanation_steps": [{**wire_step(solution), "id": solution["id"]}]}
        for task, solution in zip(request["biology_followup_plan"]["tasks"], solutions, strict=True)]
    wire = {"subject": "Biologie", "topic": "Fotosynthese", "explanation": "Ein künstlicher Testtext.",
        "explanation_steps": [{**wire_step(intro), "id": intro["id"]}], "questions": questions}
    calls, real = [], httpx.Client
    def handler(http_request):
        calls.append(json.loads(http_request.content))
        return httpx.Response(200, json={"choices": [{"finish_reason": "stop", "message": {"content": json.dumps(wire)}}],
            "usage": {"prompt_tokens": 100, "completion_tokens": 500, "cost": .001}})
    monkeypatch.setattr(providers.httpx, "Client", lambda **kw: real(transport=httpx.MockTransport(handler)))
    config = _config("openrouter")
    config.max_output_tokens, config.reserve_micros = 8000, 250000
    config.input_per_million_micros, config.output_per_million_micros = 2000000, 10000000
    result = providers.request_provider(config, "unit", request)
    assert len(calls) == 1 and result.cost_micros == 1000
    assert [question["answer"] for question in result.data["questions"]] == [
        task["answer"] for task in request["biology_followup_plan"]["tasks"]]
    assert all(question["explanation_steps"][0]["disclosure"] == "solution" for question in result.data["questions"])


@pytest.mark.parametrize(
    "change",
    [
        "missing_water",
        "missing_sugar_use",
        "negated_fact",
        "quoted_fact",
        "missing_process",
        "prior_questions",
        "other_source",
        "no_reference",
        "existing_probe",
        "other_subject",
    ],
)
def test_unconfirmed_or_nonfirst_material_never_manufactures_fixed_questions(change):
    value = payload()
    previous = set()
    source = value["visual_context"]["sources"][0]
    if change == "missing_water":
        source["content"] = source["content"].replace("Pflanzen nehmen Wasser mit ihren Wurzeln auf.", "")
    elif change == "missing_sugar_use":
        source["content"] = source["content"].replace("Den Zucker nutzt die Pflanze für Wachstum und Energie.", "")
    elif change == "negated_fact":
        source["content"] = source["content"].replace("Pflanzen nehmen Wasser", "Pflanzen nehmen kein Wasser")
    elif change == "quoted_fact":
        source["content"] = source["content"].replace(
            "Pflanzen nehmen Wasser mit ihren Wurzeln auf.",
            "Diskutiert die Behauptung: „Pflanzen nehmen Wasser mit ihren Wurzeln auf.“")
    elif change == "missing_process":
        source["content"] = source["content"].replace("Dabei entsteht Sauerstoff, der an die Luft gelangt.", "")
    elif change == "prior_questions":
        previous = {"Eine bereits existierende Frage"}
    elif change == "other_source":
        source["group_id"] = "other"
    elif change == "no_reference":
        value["visual_context"]["references"] = []
    elif change == "existing_probe":
        value["learning_entry"]["units"][0]["entry_mode"] = "prerequisite_probe"
    elif change == "other_subject":
        value["selected_groups"][0]["subject"] = "Geschichte"
    assert "biology_first_entry" not in with_first_entry(value, previous)["learning_entry"]["units"][0]
