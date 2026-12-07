"""Public artificial selectors and mock results; never real provider requests."""
import copy
import json
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import httpx
import pytest
from conftest import HEADERS, create_child, register
from fastapi.testclient import TestClient
from schulpilot import providers
from schulpilot.catalog_models import CatalogContent, CatalogMembership, CatalogSnapshot, CatalogState, CatalogTopic
from schulpilot.db import (
    DB,
    Activity,
    Attempt,
    Child,
    Family,
    Job,
    LearningUnit,
    Membership,
    ProviderConfig,
    Session,
    Usage,
    User,
    now,
)
from schulpilot.learning_asset_models import LearningAssetBuild, LearningAssetInstance
from schulpilot.learning_assets import (
    BUILDER_VERSION,
    checked_output,
    export_user,
    process,
    profile_subjects,
    public_spec,
    purge_expired,
)
from schulpilot.main import app
from schulpilot.model_routing import choose_tier, job_config
from schulpilot.providers import ProviderError, Result
from schulpilot.subject_content import PROFILES, canonical_profile
from schulpilot.visual_reference_models import VisualReference
from schulpilot.visual_references import candidates, digest
from sqlalchemy import select
from test_model_routing import setup_policy
from test_round_ready_notifications import case as case

REAL_ADAPTER = providers.request_provider

TEXT = "KI-Beispiel: Start → Ziel. Ziel → Abschluss."


def test_image_prompt_resolves_only_current_curated_public_content(prepared):
    from fastapi import HTTPException
    from pydantic import ValidationError
    from schulpilot.public_image_contract import public_prompt

    with DB.begin() as db:
        db.add(CatalogState(provider="test", snapshot_id="public-artificial-v1"))
        db.add(CatalogContent(id="artificial:image:1", title="Öffentliche Tierkunde",
            url="https://example.org/public", content_type="article", title_verified=True,
            data={}, snapshot_id="public-artificial-v1"))
        db.add(CatalogMembership(topic_id="artificial-mathematik", content_id="artificial:image:1",
            url="https://example.org/public", curated=True, data={}, snapshot_id="public-artificial-v1"))
    selector = {**spec(), "catalog_content_id": "artificial:image:1"}
    with DB() as db:
        resolved, prompt = public_prompt(db, selector)
        assert resolved["catalog_content"]["id"] == "artificial:image:1"
        assert "Öffentliche Tierkunde" in prompt and "artificial:image:1" not in prompt
        with pytest.raises(ValidationError):
            public_prompt(db, {**selector, "private_note": "private Heftseite"})
    with DB.begin() as db:
        db.get(CatalogContent, "artificial:image:1").title_verified = False
    with DB() as db, pytest.raises(HTTPException):
        public_prompt(db, selector)


def test_public_images_are_immutable_reusable_and_require_current_catalogue(prepared):
    import base64
    import io

    from fastapi import HTTPException
    from PIL import Image
    from schulpilot.public_image_catalog import find_current, publish
    from schulpilot.public_image_contract import parse_response, public_prompt
    from schulpilot.public_image_models import PublicImage

    with DB.begin() as db:
        db.add(CatalogState(provider="test", snapshot_id="public-artificial-v1"))
        db.add(CatalogContent(id="artificial:image:2", title="Öffentliche Tierkunde",
            url="https://example.org/public", content_type="article", title_verified=True,
            data={}, snapshot_id="public-artificial-v1"))
        db.add(CatalogMembership(topic_id="artificial-mathematik", content_id="artificial:image:2",
            url="https://example.org/public", curated=True, data={}, snapshot_id="public-artificial-v1"))
    selector = {**spec(), "catalog_content_id": "artificial:image:2"}

    def picture(color):
        out = io.BytesIO()
        Image.new("RGB", (80, 80), color).save(out, "PNG")
        return parse_response(json.dumps({"data": [{"b64_json": base64.b64encode(out.getvalue()).decode()}]}).encode())

    with DB.begin() as db:
        public, _ = public_prompt(db, selector)
        one = publish(db, selector, public, picture("red"), model="test/image", upstream="azure", region="standard")
        key = one.cache_key
        assert publish(db, selector, public, picture("red"), model="test/image", upstream="azure", region="standard").cache_key == key
        two = publish(db, selector, public, picture("blue"), model="test/image", upstream="azure", region="standard")
        assert two.cache_key != key
        assert db.query(PublicImage).count() == 2
    with DB() as db:
        found = find_current(db, selector)
        assert found and found.factual_status == "unassessed"
        assert "child_id" not in PublicImage.__table__.columns
        assert "private" not in json.dumps(found.specification).lower()
    with DB.begin() as db:
        db.get(CatalogContent, "artificial:image:2").title_verified = False
    with DB() as db, pytest.raises(HTTPException):
        find_current(db, selector)


def test_concurrent_identical_public_images_are_idempotent_postgres(prepared):
    import base64
    import io

    from PIL import Image
    from schulpilot.db import engine
    from schulpilot.public_image_catalog import publish
    from schulpilot.public_image_contract import parse_response, public_prompt
    from schulpilot.public_image_models import PublicImage

    if engine.dialect.name != "postgresql":
        pytest.skip("Real PostgreSQL concurrency test")
    with DB.begin() as db:
        db.add(CatalogState(provider="test", snapshot_id="public-artificial-v1"))
        db.add(CatalogContent(id="artificial:image:race", title="Öffentliche Tierkunde",
            url="https://example.org/public", content_type="article", title_verified=True,
            data={}, snapshot_id="public-artificial-v1"))
        db.add(CatalogMembership(topic_id="artificial-mathematik", content_id="artificial:image:race",
            url="https://example.org/public", curated=True, data={}, snapshot_id="public-artificial-v1"))
    selector = {**spec(), "catalog_content_id": "artificial:image:race"}
    out = io.BytesIO()
    Image.new("RGB", (80, 80), "blue").save(out, "PNG")
    receipt = parse_response(json.dumps({"data": [{"b64_json": base64.b64encode(out.getvalue()).decode()}]}).encode())

    def write():
        with DB.begin() as db:
            public, _ = public_prompt(db, selector)
            return publish(db, selector, public, receipt, model="test/image", upstream="azure", region="standard").cache_key

    with ThreadPoolExecutor(max_workers=2) as pool:
        keys = list(pool.map(lambda _: write(), range(2)))
    assert keys[0] == keys[1]
    with DB() as db:
        assert db.query(PublicImage).count() == 1


def output(subject="Mathematik"):
    steps = []
    for caption, first, last in (("Start → Ziel", "a", "b"), ("Ziel → Abschluss", "b", "c")):
        steps.append({"caption": caption, "source_excerpt": caption,
            "placements": [{"object_id": key, "slot": index} for index, key in enumerate("abc")],
            "highlight": [first], "edges": [{"start": first, "end": last, "label": ""}]})
    graphic = {"kind": "scene", "title": "KI-Beispiel", "disclosure": "given", "source_excerpt": TEXT,
        "labels": ["Start", "Ziel", "Abschluss"], "numbers": [], "connections": [], "marks": [], "unit": "", "variant": "",
        "scene": {"version": 1, "layout": "row", "transition_ms": 300,
            "objects": [{"id": key, "label": label, "shape": "box", "tone": "neutral"}
                for key, label in zip("abc", ("Start", "Ziel", "Abschluss"), strict=True)], "steps": steps}}
    return {"subject": subject, "title": "Ein unbewertetes KI-Beispiel", "text": TEXT,
            "presentation": {"version": 1, "evidence_kind": "creative", "blocks": [graphic]},
            "explorations": [{"prompt": "Was ändert sich zwischen den beiden Schritten?"}]}


@pytest.fixture
def prepared(api, household, monkeypatch):
    parent, child = household
    setup_policy(parent["families"][0]["id"])
    api.headers["X-Schulpilot-Account"] = parent["id"]
    api.headers["X-Schulpilot-Capabilities"] = "visual-v1"
    with DB.begin() as db:
        db.add(CatalogSnapshot(id="public-artificial-v1", provider="test", schema_version="1", metadata_json={}, report={}, created=1, last_import=1))
        db.flush()
        subjects = list(profile_subjects(db).values())
        for subject in subjects:
            db.add(CatalogTopic(id="artificial-" + subject.key, subject_id=subject.id, title="Künstliches öffentliches Thema " + subject.title,
                entry_url="https://example.org/public", search_text="artificial", empty_curated=True, data={}, snapshot_id="public-artificial-v1"))
    calls = []
    def generate(config, function, payload, **kwargs):
        calls.append(copy.deepcopy(payload))
        return Result(output(payload["required_subject"]), 10, 20, 12)
    monkeypatch.setattr(providers, "request_provider", generate)
    return parent, child, calls


def spec(subject="Mathematik"):
    with DB() as db:
        row = profile_subjects(db)[subject]
        topic = "artificial-" + row.key
    return {"subject": subject, "recipe_id": "general.source_relation.phases", "recipe_version": 1,
            "foundation_ids": [], "catalog_topic_id": topic, "locale": "de-DE", "level_band": "lower_secondary"}


def start(api, child, body=None, key=None):
    return api.post(f"/api/children/{child}/learning-assets/prepare", json=body or spec(),
        headers={"Idempotency-Key": key or uuid4().hex})


def run(instance):
    with DB.begin() as db:
        build = db.get(LearningAssetBuild, instance["build"]["build_key"])
        job = db.get(Job, build.job_id)
        job.status = "running"
        job_id = job.id
    process(job_id)
    return job_id


def read(api, instance):
    response = api.get("/api/learning-asset-instances/" + instance["id"])
    assert response.status_code == 200, response.text
    return response.json()


def test_missing_unit_auto_prepares_one_public_build_and_unit_can_read_it(api, prepared, case, monkeypatch, mailbox):
    from schulpilot import learning_assets, visual_references
    _, child, calls = prepared
    monkeypatch.setattr(visual_references, "projection", lambda db, unit: {
        "explanation_visual_status": "incomplete", "explanation_visual_reason": "missing_steps"})
    with DB.begin() as db:
        unit = db.get(LearningUnit, case["unit"])
        unit.topic = "Künstliches öffentliches Thema Mathematik"
    assert learning_assets.prepare_missing_unit_visual(case["job"]) == "queued"
    # Replaying the post-commit path returns the existing private receipt.
    assert learning_assets.prepare_missing_unit_visual(case["job"]) == "queued"
    with DB() as db:
        unit_job = db.get(Job, case["job"])
        key = unit_job.result["public_visual_build"]
        assert db.query(LearningAssetBuild).count() == 1
        assert db.query(LearningAssetInstance).count() == 1
        assert db.query(Job).filter(Job.kind == "learning_asset").count() == 1
    assert api.get('/api/units/' + case['unit'] + '/public-visual').json()['status'] == 'queued'
    run({"build": {"build_key": key}})
    visible = api.get('/api/units/' + case['unit'] + '/public-visual').json()
    assert visible['status'] == 'ready' and visible['factual_status'] == 'unassessed'
    with monkeypatch.context() as isolated:
        isolated.setattr(learning_assets, 'public_focus_for_unit', lambda *args: 'different.focus')
        assert api.get('/api/units/' + case['unit'] + '/public-visual').json()['status'] == 'missing'
    assert child['id'] not in json.dumps(calls) and case['material'] not in json.dumps(calls)
    assert calls[0]['public_spec']['catalog_topic']['title'] == 'Künstliches öffentliches Thema Mathematik'
    monkeypatch.setattr(visual_references, "projection", lambda db, unit: {
        "explanation_visual_status": "incomplete", "explanation_visual_reason": "source_changed"})
    assert api.get('/api/units/' + case['unit'] + '/public-visual').json()['status'] == 'unavailable'
    other = register(api, mailbox, "unrelated-parent@example.org")
    api.headers["X-Schulpilot-Account"] = other["id"]
    assert api.get('/api/units/' + case['unit'] + '/public-visual').status_code in (403, 404)


@pytest.mark.parametrize("legacy_version", ["public-assets-1", "public-assets-2", "public-assets-3", "public-assets-4", "public-assets-5"])
def test_new_generator_reuses_valid_existing_public_build(api, prepared, legacy_version):
    from schulpilot import learning_assets
    _, child, calls = prepared
    with DB() as db:
        old = learning_assets.public_spec(db, spec(), builder_version=legacy_version)
    with DB.begin() as db:
        recipe = {"asset": output()}
        db.add(VisualReference(id="generated.synthetic-old", version=1, digest=digest(recipe), recipe=recipe))
        db.add(LearningAssetBuild(build_key=digest(old), specification=old, status="ready",
            reference_id="generated.synthetic-old", reference_version=1, reference_digest=digest(recipe),
            technical_status="validated", factual_status="unassessed"))
    with DB() as db:
        assert learning_assets.current_spec(db, db.get(LearningAssetBuild, digest(old))) == old
        assert learning_assets.reusable_spec(db, learning_assets.public_spec(db, spec())) == old
    result = start(api, child["id"]).json()
    assert result["build"]["build_key"] == digest(old)
    assert result["build"]["status"] == "ready"
    with DB() as db:
        assert db.query(Job).count() == 0
    assert not calls


def test_verified_public_content_extends_automatic_coverage_without_private_payload(api, prepared, case, monkeypatch):
    from schulpilot import learning_assets, visual_references
    _, child, calls = prepared
    monkeypatch.setattr(visual_references, "projection", lambda db, unit: {
        "explanation_visual_status": "incomplete", "explanation_visual_reason": "missing_steps"})
    with DB.begin() as db:
        db.add(CatalogState(provider="test", snapshot_id="public-artificial-v1"))
        db.add(CatalogContent(id="artificial:content:1", title="Sichere Sachfrage",
            url="https://example.org/public-video", content_type="video", title_verified=True,
            data={}, snapshot_id="public-artificial-v1"))
        db.add(CatalogMembership(topic_id="artificial-mathematik", content_id="artificial:content:1",
            url="https://example.org/public-video", curated=True, data={}, snapshot_id="public-artificial-v1"))
        db.get(LearningUnit, case["unit"]).topic = "  SICHERE   SACHFRAGE  "
    with DB() as db:
        topic, content = learning_assets.public_selection_for_unit(db, "Mathematik", "  SICHERE   SACHFRAGE  ")
        assert (topic.id, content.id) == ("artificial-mathematik", "artificial:content:1")
        assert learning_assets.public_selection_for_unit(db, "Deutsch", "Sichere Sachfrage") == (None, None)
        assert learning_assets.public_selection_for_unit(db, "Mathematik", "Sichere Sachfrage plus privater Zusatz") == (None, None)
    assert learning_assets.prepare_missing_unit_visual(case["job"]) == "queued"
    with DB() as db:
        job = db.get(Job, case["job"])
        key = job.result["public_visual_build"]
        build = db.get(LearningAssetBuild, key)
        assert build.specification["catalog_content"]["id"] == "artificial:content:1"
        assert build.specification["catalog_content"]["title"] == "Sichere Sachfrage"
    run({"build": {"build_key": key}})
    assert api.get('/api/units/' + case['unit'] + '/public-visual').json()['status'] == 'ready'
    assert "  SICHERE   SACHFRAGE  " not in json.dumps(calls)
    assert child["id"] not in json.dumps(calls) and case["material"] not in json.dumps(calls)
    hit = start(api, child["id"], body={**spec(), "catalog_content_id": "artificial:content:1"}).json()
    assert hit["build"]["build_key"] == key
    with DB() as db:
        assert db.query(Job).filter(Job.kind == "learning_asset").count() == 1
    with DB.begin() as db:
        db.get(CatalogContent, "artificial:content:1").title_verified = False
    assert api.get('/api/units/' + case['unit'] + '/public-visual').json()['status'] == 'missing'
    with DB() as db:
        assert learning_assets.build_data(db, db.get(LearningAssetBuild, key))["status"] == "stale"


def test_content_selection_rejects_ambiguous_or_unverified_memberships(api, prepared):
    from schulpilot import learning_assets
    with DB.begin() as db:
        db.add(CatalogState(provider="test", snapshot_id="public-artificial-v1"))
        for index in (1, 2):
            identifier = f"artificial:duplicate:{index}"
            db.add(CatalogContent(id=identifier, title="Gleicher Titel", url="https://example.org/video",
                content_type="video", title_verified=True, data={}, snapshot_id="public-artificial-v1"))
            db.add(CatalogMembership(topic_id="artificial-mathematik", content_id=identifier,
                url="https://example.org/video", curated=True, data={}, snapshot_id="public-artificial-v1"))
    with DB() as db:
        assert learning_assets.public_selection_for_unit(db, "Mathematik", "Gleicher Titel") == (None, None)
    with DB.begin() as db:
        db.get(CatalogMembership, ("artificial-mathematik", "artificial:duplicate:2")).curated = False
    with DB() as db:
        topic, content = learning_assets.public_selection_for_unit(db, "Mathematik", "Gleicher Titel")
        assert (topic.id, content.id) == ("artificial-mathematik", "artificial:duplicate:1")
    with DB.begin() as db:
        db.get(CatalogContent, "artificial:duplicate:1").title_verified = False
    with DB() as db:
        assert learning_assets.public_selection_for_unit(db, "Mathematik", "Gleicher Titel") == (None, None)


def test_public_content_selection_across_subjects_and_unsafe_titles(api, prepared):
    from schulpilot import learning_assets
    examples = {"Biologie": "Aufbau einer künstlichen Zelle", "Deutsch": "Satzglieder erkennen", "Englisch": "Simple past bilden",
                "Geschichte": "Quellen der Antike", "Physik": "Kraft und Bewegung"}
    with DB.begin() as db:
        db.add(CatalogState(provider="test", snapshot_id="public-artificial-v1"))
        for index, (subject, title) in enumerate(examples.items()):
            identifier = f"artificial:subject:{index}"
            subject_key = profile_subjects(db)[subject].key
            db.add(CatalogContent(id=identifier, title=title, url="https://example.org/video",
                content_type="video", title_verified=True, data={}, snapshot_id="public-artificial-v1"))
            db.add(CatalogMembership(topic_id="artificial-" + subject_key, content_id=identifier,
                url="https://example.org/video", curated=True, data={}, snapshot_id="public-artificial-v1"))
    with DB() as db:
        for index, (subject, title) in enumerate(examples.items()):
            topic, content = learning_assets.public_selection_for_unit(db, subject, title.upper())
            assert topic is not None and content.id == f"artificial:subject:{index}"
            assert learning_assets.public_selection_for_unit(db, "Mathematik", title) == (None, None)
            if subject == "Englisch":
                assert learning_assets.public_selection_for_unit(db, "Engl.", title)[1].id == content.id
    assert not learning_assets.allowed_public_content_title("https://example.org/geheime-seite")
    assert not learning_assets.allowed_public_content_title("A" * 161)


def test_bee_material_maps_only_to_the_public_insect_catalogue(api, prepared):
    from schulpilot import learning_assets
    with DB.begin() as db:
        biology = profile_subjects(db)["Biologie"]
        db.add(CatalogTopic(id="sofatutor:topic:5690", subject_id=biology.id, title="Insekten",
            entry_url="https://example.org/insects", search_text="insekten", empty_curated=True,
            data={}, snapshot_id="public-artificial-v1"))
    with DB() as db:
        chosen = learning_assets.public_topic_for_unit(db, "Biologie", "Körperbau der Biene – private Notiz")
        assert chosen.id == "sofatutor:topic:5690" and chosen.title == "Insekten"
        assert learning_assets.public_topic_for_unit(db, "Mathematik", "Biene") is None
        focus = learning_assets.public_focus_for_unit("Biologie", "Körperbau der Biene – private Notiz")
        assert focus == "biology.honey_bee.anatomy.v2"
        assert learning_assets.public_focus_for_unit("Biologie", "Herz und Blutkreislauf der Biene", "Körperbau der Biene") == "biology.honey_bee.circulation.v1"
        assert learning_assets.public_focus_for_unit("Biologie", "Tanz der Biene", "Körperbau der Biene") is None
        circulation = learning_assets.public_spec(db, {**spec("Biologie"), "catalog_topic_id": chosen.id,
            "public_focus_id": "biology.honey_bee.circulation.v1"})
        from schulpilot.learning_asset_schemas import LearningAssetOutput
        circulation_schema = providers.strict_schema(LearningAssetOutput, preserve_limits=True)
        learning_assets.bind_schema(circulation_schema, {"public_spec": circulation})
        assert set(circulation_schema["$defs"]["SceneObject"]["properties"]["label"]["enum"]) == {"Röhrenherz", "Kopf", "Körperraum"}
        assert set(circulation_schema["$defs"]["SceneStep"]["properties"]["caption"]["enum"]) == {"Röhrenherz → Kopf", "Kopf → Körperraum"}
        circulation_excerpt = circulation["public_focus"]["content"]
        circulation_labels = ["Röhrenherz", "Kopf", "Körperraum"]
        circulation_ids = ["heart", "head", "body"]
        circulation_steps = [{"caption": caption, "source_excerpt": circulation_excerpt,
            "placements": [{"object_id": key, "slot": i} for i, key in enumerate(circulation_ids)],
            "highlight": [start, end], "edges": [{"start": start, "end": end, "label": ""}]}
            for caption, start, end in (("Röhrenherz → Kopf", "heart", "head"), ("Kopf → Körperraum", "head", "body"))]
        circulation_block = {"kind": "scene", "title": "Blutkreislauf der Honigbiene", "disclosure": "given",
            "source_excerpt": circulation_excerpt, "labels": circulation_labels, "numbers": [], "connections": [], "marks": [],
            "unit": "", "variant": "", "scene": {"version": 1, "layout": "row", "transition_ms": 300,
                "objects": [{"id": key, "label": label, "shape": "box", "tone": "neutral"}
                            for key, label in zip(circulation_ids, circulation_labels, strict=True)], "steps": circulation_steps}}
        candidate = {"subject": "Biologie", "title": "Blutkreislauf der Honigbiene", "text": circulation_excerpt,
            "presentation": {"version": 1, "evidence_kind": "creative", "blocks": [circulation_block]},
            "explorations": [{"prompt": "Wohin fließt die Hämolymphe?"}]}
        assert checked_output(db, candidate, circulation)["subject"] == "Biologie"
        circulation_steps[0]["edges"][0]["start"] = "head"
        circulation_steps[0]["edges"][0]["end"] = "body"
        with pytest.raises(ValueError, match="Pfeil passt nicht"):
            checked_output(db, candidate, circulation)
        public = learning_assets.public_spec(db, {**spec("Biologie"), "catalog_topic_id": chosen.id,
            "public_focus_id": focus})
        assert "private Notiz" not in json.dumps(public)
        assert public["public_focus"]["title"] == "Körperbau der Honigbiene"
        broad = learning_assets.public_spec(db, {**spec("Biologie"), "catalog_topic_id": chosen.id})
        assert digest(public) != digest(broad)
        from schulpilot.learning_asset_schemas import LearningAssetOutput
        schema = providers.strict_schema(LearningAssetOutput, preserve_limits=True)
        learning_assets.bind_schema(schema, {"public_spec": public})
        assert schema["$defs"]["SceneStep"]["properties"]["edges"]["minItems"] == 1
        objects = schema["$defs"]["SceneV1"]["properties"]["objects"]
        assert objects["minItems"] == objects["maxItems"] == 3
        assert set(schema["$defs"]["SceneObject"]["properties"]["label"]["enum"]) == {"Kopf", "Brust", "Hinterleib"}
        assert schema["$defs"]["SceneStep"]["properties"]["source_excerpt"]["enum"] == [public["public_focus"]["content"]]
        assert set(schema["$defs"]["SceneStep"]["properties"]["caption"]["enum"]) == {"Kopf → Brust", "Brust → Hinterleib"}
        with pytest.raises(ValueError, match="drei bestätigten Körperabschnitte"):
            checked_output(db, output("Biologie"), public)
        excerpt = public["public_focus"]["content"]
        ids = ["head", "thorax", "abdomen"]
        labels = ["Kopf", "Brust", "Hinterleib"]
        placements = [{"object_id": key, "slot": i} for i, key in enumerate(ids)]
        phases = [{"caption": caption, "source_excerpt": excerpt, "placements": placements,
                   "highlight": [start], "edges": [{"start": start, "end": end, "label": ""}]}
                  for caption, start, end in (("Kopf → Brust", "head", "thorax"),
                                               ("Brust → Hinterleib", "thorax", "abdomen"))]
        graphic = {"kind": "scene", "title": "Körperbau der Honigbiene", "disclosure": "given",
            "source_excerpt": excerpt, "labels": labels, "numbers": [], "connections": [], "marks": [],
            "unit": "", "variant": "", "scene": {"version": 1, "layout": "row", "transition_ms": 300,
                "objects": [{"id": key, "label": label, "shape": "box", "tone": "neutral"}
                            for key, label in zip(ids, labels, strict=True)], "steps": phases}}
        candidate = {"subject": "Biologie", "title": "Körperbau der Honigbiene", "text": excerpt,
            "presentation": {"version": 1, "evidence_kind": "creative", "blocks": [graphic]},
            "explorations": [{"prompt": "Welche Körperteile folgen aufeinander?"}]}
        assert checked_output(db, candidate, public)["subject"] == "Biologie"
        graphic["scene"]["steps"][0]["edges"][0]["end"] = "abdomen"
        with pytest.raises(ValueError, match="keine belegte Richtung"):
            checked_output(db, candidate, public)


def test_complete_vertical_path_and_cache_hit_never_create_learning_evidence(api, prepared):
    parent, child, calls = prepared
    key = uuid4().hex
    created = start(api, child["id"], key=key)
    assert created.status_code == 202, created.text
    instance = created.json()
    assert instance["build"]["status"] == "queued" and instance["build"]["asset"] is None
    assert start(api, child["id"], key=key).json() == instance
    with DB() as db:
        checked_output(db, output(), db.get(LearningAssetBuild, instance["build"]["build_key"]).specification)
    job_id = run(instance)
    ready = read(api, instance)
    assert ready["build"]["status"] == "ready"
    assert ready["mode"] == "unassessed_exploration" and ready["build"]["factual_status"] == "unassessed"
    assert ready["build"]["asset"]["presentation"]["blocks"][0]["scene"]["steps"][1]["highlight"] == ["b"]
    assert "fachlich nicht unabhängig geprüft" in ready["build"]["notice"]
    assert len(calls) == 1
    hit = start(api, child["id"])
    assert hit.status_code == 202 and hit.json()["build"] == ready["build"]
    with DB() as db:
        assert db.query(Job).filter_by(kind="learning_asset").count() == db.query(Usage).count() == 1
        assert db.query(Attempt).count() == db.query(Activity).count() == db.query(LearningUnit).count() == 0
        assert db.get(Job, job_id).status == "completed"
        assert not any(row["id"].startswith("generated.") for row in candidates(db, "Mathematik", TEXT))
        reference = db.get(VisualReference, (ready["build"]["reference"]["id"], 1))
        assert reference.recipe["scope"] == "exploration_only" and reference.recipe["subjects"] == []
        # Even the pre-cache rollback reader (no scope filter) cannot select it.
        legacy = [row.id for row in db.scalars(select(VisualReference))
                  if "Mathematik" in row.recipe["subjects"] or "*" in row.recipe["subjects"]]
        assert reference.id not in legacy
        from schulpilot.subject_content import public_presentation
        persisted = reference.recipe["asset"]
        public = ready["build"]["asset"]
        assert public["presentation"] == public_presentation(persisted["presentation"])
        assert "source_excerpt" in persisted["presentation"]["blocks"][0]["scene"]["steps"][0]
        assert "source_excerpt" not in public["presentation"]["blocks"][0]["scene"]["steps"][0]
        assert all(public[field] == persisted[field] for field in ("subject", "title", "text", "explorations"))
    assert calls[0].keys() == {"public_spec", "required_subject"}
    assert child["id"] not in json.dumps(calls) and parent["id"] not in json.dumps(calls)


def test_every_supported_subject_has_a_real_public_selector_and_renderer_contract(api, prepared):
    # Contract breadth, deliberately NOT 24 claims of factual content review.
    with DB() as db:
        for subject in set(map(canonical_profile, PROFILES)):
            public = public_spec(db, spec(subject))
            assert checked_output(db, output(subject), public)["subject"] == subject
            assert public["subject_id"] and public["catalog_topic"]["id"]


@pytest.mark.parametrize("canonical,alias", [("Englisch", "Engl."), ("Deutsch als Zweitsprache", "DaZ")])
def test_known_public_aliases_reuse_the_same_canonical_asset_key(api, prepared, canonical, alias):
    original = spec(canonical)
    with DB() as db:
        expected = public_spec(db, original)
        actual = public_spec(db, {**original, "subject": alias})
    assert actual == expected
    assert digest(actual) == digest(expected)
    assert original["subject"] == canonical



def test_catalogue_and_lookup_are_read_only_bounded_and_recommend_public_recipes(api, prepared):
    _, _, calls = prepared
    response = api.get("/api/learning-assets/catalogue")
    assert response.status_code == 200
    catalogue = response.json()
    assert set(catalogue["subjects"]) == set(map(canonical_profile, PROFILES))
    assert catalogue["subject_definitions"] and catalogue["foundations"]
    assert len(catalogue["topics"]) <= 100 and catalogue["pagination"]["page_size"] == 100
    assert all("general.source_relation.phases" in topic["recommended_recipe_ids"] for topic in catalogue["topics"])
    assert all(topic["subject"] in PROFILES for topic in catalogue["topics"])
    assert api.get("/api/learning-assets/lookup", params={key: value for key, value in spec().items() if key not in ("locale", "foundation_ids")}).json()["status"] == "missing"
    with DB() as db:
        assert db.query(Job).count() == db.query(Usage).count() == db.query(LearningAssetInstance).count() == 0
    assert calls == []


INVALID_SELECTORS = [
    {"text": "private source"}, {"unit_id": "a" * 32}, {"subject": "Eigener Fachalias"},
    {"level_band": "invented"}, {"locale": "xx"}, {"recipe_id": "triangle.invalid"},
    {"recipe_version": True}, {"foundation_ids": ["unknown"]}, {"foundation_ids": [], "catalog_topic_id": None},
    {"catalog_topic_id": "private-material-id"}, {"subject": "Deutsch", "catalog_topic_id": "artificial-mathematik"}
]

def test_private_free_text_and_untrusted_ids_cannot_enter_global_key_or_start_provider(api, prepared):
    _, child, calls = prepared
    for change in INVALID_SELECTORS:
        result = start(api, child["id"], {**spec(), **change})
        assert result.status_code == 422, result.text
    with DB() as db:
        assert db.query(Job).count() == db.query(Usage).count() == db.query(LearningAssetBuild).count() == 0
    assert not calls


def test_foundation_keys_are_canonical_and_include_real_public_version_and_digest(api, prepared):
    _, _, _ = prepared
    body = {**spec(), "foundation_ids": ["math.fractions.components", "math.fractions.meaning"], "catalog_topic_id": None}
    with DB() as db:
        first = public_spec(db, body)
        second = public_spec(db, {**body, "foundation_ids": list(reversed(body["foundation_ids"]))})
        assert first == second
        assert first["foundations"][0]["version"] == "competencies-1"
        assert all(len(row["digest"]) == 64 for row in first["foundations"])
        assert first["builder_version"] == BUILDER_VERSION
        assert digest(first) != digest({**first, "renderer_version": "future"})


def test_parallel_same_build_creates_one_paid_job_and_private_request_receipts(api, prepared):
    parent, child, _ = prepared
    sibling = create_child(api, parent, "shared-sibling")
    token, account = api.headers["Authorization"], parent["id"]
    body = spec()
    def concurrent(cid):
        with TestClient(app, headers={**HEADERS, "Authorization": token, "X-Schulpilot-Account": account, "X-Schulpilot-Capabilities": "visual-v1"}) as client:
            return client.post(f"/api/children/{cid}/learning-assets/prepare", json=body, headers={"Idempotency-Key": uuid4().hex})
    with ThreadPoolExecutor(max_workers=2) as executor:
        responses = list(executor.map(concurrent, [child["id"], sibling["id"]]))
    assert [r.status_code for r in responses] == [202, 202], [r.text for r in responses]
    assert len({r.json()["build"]["build_key"] for r in responses}) == 1
    assert len({r.json()["id"] for r in responses}) == 2
    with DB() as db:
        assert db.query(Job).count() == db.query(Usage).count() == db.query(LearningAssetBuild).count() == 1
        assert db.query(LearningAssetInstance).count() == 2


def test_idempotency_is_actor_private_and_conflicting_child_or_spec_is_rejected(api, prepared):
    parent, child, _ = prepared
    key = uuid4().hex
    assert start(api, child["id"], key=key).status_code == 202
    assert start(api, child["id"], {**spec(), "level_band": "primary"}, key=key).status_code == 409
    sibling = create_child(api, parent, "idem-sibling")
    assert start(api, sibling["id"], key=key).status_code == 409
    with DB() as db:
        assert db.query(Usage).count() == 1


def test_cross_family_follower_gets_no_other_job_usage_or_error_and_pays_nothing(api, prepared, mailbox):
    _, child, _ = prepared
    first = start(api, child["id"]).json()
    other = register(api, mailbox, "other@example.org")
    # A successful account switch updates both the bearer token and the
    # optional client assertion before issuing the next authenticated request.
    api.headers["X-Schulpilot-Account"] = other["id"]
    other_child = create_child(api, other, "other-test-child")
    second = start(api, other_child["id"]).json()
    assert first["build"] == second["build"]
    assert api.get("/api/learning-asset-instances/" + first["id"]).status_code == 404
    forbidden = {"job_id", "error", "error_code", "session_id", "user_id", "family_id", "usage", "cost", "model"}
    assert not forbidden.intersection(second["build"])
    with DB() as db:
        assert db.query(Job).count() == db.query(Usage).count() == 1
        job = db.scalar(select(Job))
        job.status = "failed"
        job.error = "private diagnostic"
        db.commit()
    assert read(api, second)["build"]["status"] == "failed"
    assert "private diagnostic" not in json.dumps(read(api, second))
    assert start(api, other_child["id"]).json()["build"]["status"] == "failed"
    with DB() as db:
        assert db.query(Usage).count() == 1


@pytest.mark.parametrize("change", ["session", "user", "membership", "family", "recipe", "topic", "config"])
def test_late_results_require_same_authority_public_versions_and_provider_revision(api, prepared, monkeypatch, change):
    parent, child, calls = prepared
    created = start(api, child["id"]).json()
    original = providers.request_provider
    def stale(*args, **kwargs):
        result = original(*args, **kwargs)
        with DB.begin() as db:
            build = db.get(LearningAssetBuild, created["build"]["build_key"])
            job = db.get(Job, build.job_id)
            if change == "session":
                db.get(Session, job.payload["session_id"]).revoked = True
            elif change == "user":
                db.get(User, parent["id"]).disabled = True
            elif change == "membership":
                db.scalar(select(Membership).where(Membership.user_id == parent["id"])).permission = "view"
            elif change == "family":
                db.get(Family, job.payload["family_id"]).expires = int(now()) - 1
            elif change == "recipe":
                db.get(VisualReference, ("general.source_relation.phases", 1)).digest = "0" * 64
            elif change == "topic":
                db.get(CatalogTopic, spec()["catalog_topic_id"]).title = "Andere öffentliche Fassung"
            else:
                db.get(ProviderConfig, 1).revision += 1
        return result
    monkeypatch.setattr(providers, "request_provider", stale)
    job_id = run(created)
    with DB() as db:
        assert db.get(Job, job_id).status == "failed"
        assert db.get(LearningAssetBuild, created["build"]["build_key"]).status == "failed"
        assert db.query(VisualReference).filter(VisualReference.id.like("generated.%")).count() == 0
        assert db.query(Attempt).count() == db.query(Activity).count() == 0
    assert len(calls) == 1


@pytest.mark.parametrize("change", ["answer", "subject", "label", "phase", "disclosure", "too_many"])
def test_unvalidated_outputs_never_publish_or_become_answer_keys(api, prepared, monkeypatch, change):
    _, child, _ = prepared
    bad = output()
    if change == "answer":
        bad["answer"] = "safe key"
    elif change == "subject":
        bad["subject"] = "Deutsch"
    elif change == "label":
        bad["presentation"]["blocks"][0]["scene"]["objects"][0]["label"] = "Unbelegte Beschriftung"
    elif change == "phase":
        bad["presentation"]["blocks"][0]["scene"]["steps"][1] = copy.deepcopy(bad["presentation"]["blocks"][0]["scene"]["steps"][0])
    elif change == "disclosure":
        bad["presentation"]["blocks"][0]["disclosure"] = "solution"
    else:
        bad["presentation"]["blocks"] *= 2
    monkeypatch.setattr(providers, "request_provider", lambda *args, **kwargs: Result(bad, 1, 1, 1))
    created = start(api, child["id"]).json()
    run(created)
    assert read(api, created)["build"]["status"] == "failed"
    with DB() as db:
        assert db.query(VisualReference).filter(VisualReference.id.like("generated.%")).count() == 0


def test_existing_job_quota_bad_actor_and_view_parent_remain_fail_closed(api, prepared):
    parent, child, _ = prepared
    assert start(api, child["id"], key="bad").status_code == 422
    api.headers["X-Schulpilot-Account"] = "f" * 32
    assert start(api, child["id"]).status_code == 409
    api.headers["X-Schulpilot-Account"] = parent["id"]
    with DB.begin() as db:
        db.add(Job(child_id=child["id"], kind="unit", payload={}, idempotency=uuid4().hex))
    assert start(api, child["id"]).status_code == 409
    with DB.begin() as db:
        db.scalar(select(Membership).where(Membership.user_id == parent["id"])).permission = "view"
    assert start(api, child["id"]).status_code == 403
    with DB() as db:
        assert db.query(Usage).count() == db.query(LearningAssetBuild).count() == 0


def test_no_forced_route_or_unknown_legacy_provider_and_economy_still_uses_regular_sol(api, prepared):
    _, child, _ = prepared
    assert choose_tier("unit", {}, economy=True)[0] == "sol"
    with DB.begin() as db:
        config = db.get(ProviderConfig, 1)
        config.routing_policy = {**config.routing_policy, "enabled": False}
    assert start(api, child["id"]).status_code == 503
    with DB() as db:
        assert db.query(Usage).count() == db.query(Job).count() == 0


def test_instances_export_expire_and_cascade_without_deleting_shared_public_reference(api, prepared):
    parent, child, _ = prepared
    created = start(api, child["id"]).json()
    run(created)
    with DB.begin() as db:
        exported = export_user(db, parent["id"], [child["id"]])
        assert len(exported) == 1 and "request_key" not in exported[0]
        db.get(LearningAssetInstance, created["id"]).created = int(now()) - 366 * 86400
        purge_expired(db)
        assert db.query(LearningAssetInstance).count() == 0
        assert db.query(VisualReference).filter(VisualReference.id.like("generated.%")).count() == 1
    again = start(api, child["id"]).json()
    with DB.begin() as db:
        db.delete(db.get(Child, child["id"]))
        db.flush()
        assert db.get(LearningAssetInstance, again["id"]) is None
        assert db.query(LearningAssetBuild).count() == 1


def test_missing_or_erased_worker_job_projects_terminal_failure_without_retry(api, prepared):
    _, child, calls = prepared
    created = start(api, child["id"]).json()
    with DB.begin() as db:
        build = db.get(LearningAssetBuild, created["build"]["build_key"])
        build.job_id = None
    assert read(api, created)["build"]["status"] == "failed"
    assert not calls


@pytest.mark.parametrize("finish", ["stop", "length"])
@pytest.mark.parametrize("content_contract", [False, True])
def test_real_adapter_contract_is_compact_private_free_and_truncation_cannot_publish(api, prepared, monkeypatch, finish, content_contract):
    from package_output_helpers import PackageOutputCapture
    _, child, _ = prepared
    body = spec()
    if content_contract:
        with DB.begin() as db:
            db.add(CatalogState(provider="test", snapshot_id="public-artificial-v1"))
            db.add(CatalogContent(id="artificial:adapter:1", title="Öffentliches Unterthema",
                url="https://example.org/video", content_type="video", title_verified=True,
                data={}, snapshot_id="public-artificial-v1"))
            db.add(CatalogMembership(topic_id=body["catalog_topic_id"], content_id="artificial:adapter:1",
                url="https://example.org/video", curated=True, data={}, snapshot_id="public-artificial-v1"))
        body["catalog_content_id"] = "artificial:adapter:1"
    created = start(api, child["id"], body=body).json()
    with DB() as db:
        build = db.get(LearningAssetBuild, created["build"]["build_key"])
        job = db.get(Job, build.job_id)
        config = job_config(db, job, "unit")
        public = copy.deepcopy(build.specification)
    bodies = []
    capture = PackageOutputCapture(monkeypatch)
    class Client:
        def __init__(self, **kwargs):
            pass
        def __enter__(self):
            return self
        def __exit__(self, *args):
            pass
        def post(self, url, headers, json):
            bodies.append(json)
            from schulpilot.learning_asset_schemas import LearningAssetOutput
            canonical = LearningAssetOutput.model_validate(output()).model_dump(mode="json")
            return httpx.Response(200, json={"choices": [{"finish_reason": finish, "message": {"content": __import__("json").dumps(capture.binding.encode(canonical))}}],
                "usage": {"prompt_tokens": 20, "completion_tokens": 30}})
    monkeypatch.setattr(providers.httpx, "Client", Client)
    # Restore the actual adapter; the HTTP boundary above is synthetic.
    original = REAL_ADAPTER
    payload = {"public_spec": public, "required_subject": public["subject"]}
    if finish == "length":
        with pytest.raises(ProviderError, match="Ausgabelänge"):
            original(config, "learning_asset", payload)
    else:
        result = original(config, "learning_asset", payload)
        assert result.data["subject"] == public["subject"]
    assert len(bodies) == 1 and bodies[0]["max_tokens"] == config.max_output_tokens <= 4000
    assert bodies[0]["provider"]["allow_fallbacks"] is False
    text = json.dumps(bodies, ensure_ascii=False)
    assert child["id"] not in text and "questions" not in capture.binding.canonical_schema["properties"]
    if content_contract:
        assert "Öffentliches Unterthema" in text and "catalog_content" in text
    assert len(text.encode()) < 24000


@pytest.mark.parametrize("provider_failure", [False, True])
def test_terminal_job_changed_while_waiting_for_child_lock_is_never_published_or_resettled(api, prepared, monkeypatch, provider_failure):
    from sqlalchemy.orm import Session as SQLSession
    from sqlalchemy.sql.dml import Update

    _, child, _ = prepared
    created = start(api, child["id"]).json()
    with DB.begin() as db:
        build = db.get(LearningAssetBuild, created["build"]["build_key"])
        job_id = build.job_id
        db.get(Job, job_id).status = "running"
    if provider_failure:
        def fail(*args, **kwargs):
            raise ProviderError("Synthetic interrupted request")
        monkeypatch.setattr(providers, "request_provider", fail)
    original_execute = SQLSession.execute
    intercepted = []
    def execute(self, statement, *args, **kwargs):
        if isinstance(statement, Update) and statement.table.name == "children" and not intercepted:
            intercepted.append(True)
            # This interposition models a maintenance decision committed while
            # the result worker was waiting to acquire the Child lock.
            with DB.begin() as other:
                other.get(Job, job_id).status = "failed"
                usage = other.scalar(select(Usage).where(Usage.job_id == job_id))
                usage.status, usage.settlement_version = "failed_unknown", 1
        return original_execute(self, statement, *args, **kwargs)
    monkeypatch.setattr(SQLSession, "execute", execute)
    process(job_id)
    with DB() as db:
        assert db.get(Job, job_id).status == "failed"
        usage = db.scalar(select(Usage).where(Usage.job_id == job_id))
        assert usage.status == "failed_unknown" and usage.settlement_version == 1
        assert db.query(VisualReference).filter(VisualReference.id.like("generated.%")).count() == 0
    assert intercepted == [True]


def test_same_public_key_in_two_families_parallel_is_one_global_claim(api, prepared, mailbox):
    first_parent, first_child, _ = prepared
    first_auth = api.headers["Authorization"]
    # A separate browser is required: logging in as another parent in the
    # original browser correctly revokes that browser's previous session.
    with TestClient(app, headers=HEADERS) as second_api:
        second_parent = register(second_api, mailbox, "parallel-public-parent@example.org")
        second_child = create_child(second_api, second_parent, "parallel-public-child")
        second_auth = second_api.headers["Authorization"]
    body = spec()
    entries = [(first_parent["id"], first_auth, first_child["id"]),
               (second_parent["id"], second_auth, second_child["id"])]
    def request(entry):
        account, authorization, child = entry
        with TestClient(app, headers={**HEADERS, "Authorization": authorization,
                "X-Schulpilot-Account": account, "X-Schulpilot-Capabilities": "visual-v1"}) as client:
            return client.post(f"/api/children/{child}/learning-assets/prepare", json=body, headers={"Idempotency-Key": uuid4().hex})
    with ThreadPoolExecutor(max_workers=2) as executor:
        responses = list(executor.map(request, entries))
    assert [r.status_code for r in responses] == [202, 202], [r.text for r in responses]
    assert responses[0].json()["build"] == responses[1].json()["build"]
    with DB() as db:
        assert db.query(Job).count() == db.query(Usage).count() == db.query(LearningAssetBuild).count() == 1
        assert db.query(LearningAssetInstance).count() == 2


def test_legacy_client_and_demo_miss_cannot_start_but_demo_may_reuse_a_public_hit(api, prepared):
    parent, child, calls = prepared
    api.headers["X-Schulpilot-Capabilities"] = ""
    assert start(api, child["id"]).status_code == 426
    api.headers["X-Schulpilot-Capabilities"] = "visual-v1"
    with DB.begin() as db:
        db.get(Family, parent["families"][0]["id"]).synthetic = True
    assert start(api, child["id"]).status_code == 409
    with DB.begin() as db:
        db.get(Family, parent["families"][0]["id"]).synthetic = False
    created = start(api, child["id"]).json()
    run(created)
    with DB.begin() as db:
        db.get(Family, parent["families"][0]["id"]).synthetic = True
    assert start(api, child["id"]).json()["build"]["status"] == "ready"
    assert len(calls) == 1


def test_actual_adapter_rejects_injected_private_payload_before_http(api, prepared, monkeypatch):
    _, _, _ = prepared
    from schulpilot.model_routing import select_route

    with DB() as db:
        public = public_spec(db, spec())
        config = select_route(db.get(ProviderConfig, 1), "unit", {})
    requests = []
    class ForbiddenClient:
        def __init__(self, *args, **kwargs):
            requests.append(True)
            raise AssertionError("No HTTP client may be opened")
    monkeypatch.setattr(providers.httpx, "Client", ForbiddenClient)
    with pytest.raises(ProviderError, match="nicht freigegebene Daten"):
        REAL_ADAPTER(config, "learning_asset", {"public_spec": public,
            "required_subject": public["subject"], "private_unit_text": "must never be sent"})
    assert not requests


def test_private_lesson_recipes_never_enter_the_public_asset_catalogue(api, prepared):
    _, child, calls = prepared
    with DB.begin() as db:
        biology = list(db.scalars(select(VisualReference).where(
            VisualReference.recipe["scope"].as_string() == "longer_biology_only")))
        assert len(biology) == 4
        protected = {row.id: "Biologie" for row in biology}
        existing = db.get(VisualReference, ("general.source_relation.phases", 1))
        body = {**existing.recipe, "subjects": ["Physik"], "scope": "future_lesson_only"}
        db.add(VisualReference(id="physics.artificial.protected_scene", version=1, recipe=body, digest=digest(body)))
        protected["physics.artificial.protected_scene"] = "Physik"
        unregistered = {"kind": "scene"}
        db.add(VisualReference(id="physics.artificial.incomplete_scene", version=1,
                               recipe=unregistered, digest=digest(unregistered)))
        protected["physics.artificial.incomplete_scene"] = "Physik"
        db.flush()
        generic = {row["id"] for row in candidates(db, "Physik", "Stromkreis", package_prepared=True)}
        assert not {"physics.artificial.protected_scene", "physics.artificial.incomplete_scene"} & generic
    catalogue = api.get("/api/learning-assets/catalogue")
    assert catalogue.status_code == 200, catalogue.text
    listed = {row["id"] for row in catalogue.json()["recipes"]}
    assert "general.source_relation.phases" in listed
    for recipe_id, subject in protected.items():
        assert recipe_id not in listed
        selector = {**spec(subject), "recipe_id": recipe_id}
        rejected = start(api, child["id"], selector)
        assert rejected.status_code == 422, rejected.text
        looked_up = api.get("/api/learning-assets/lookup", params={
            key: selector[key] for key in ("subject", "recipe_id", "recipe_version", "level_band", "catalog_topic_id")
        })
        assert looked_up.status_code == 422, looked_up.text
    assert calls == []
    with DB() as db:
        assert not db.scalar(select(LearningAssetBuild.build_key))
        assert not db.scalar(select(Usage.id))
