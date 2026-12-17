"""Authorization and safe rejection of an unproven mixed-number lesson."""

import hashlib
from dataclasses import replace
from pathlib import Path

import pytest
from conftest import HEADERS
from fastapi.testclient import TestClient
from photo_browser_processing_fixture import MixedFractionReading
from schulpilot import providers, worker
from schulpilot.db import DB, Attempt, Job, LearningUnit, Material, SchoolDay, UnitSource, Usage
from schulpilot.main import app
from schulpilot.package_mixed_fraction_authority import prepare_current, recheck_current
from schulpilot.package_mixed_fraction_evidence import REVISION
from schulpilot.package_mixed_fraction_receipt import ERROR
from schulpilot.package_mixed_fraction_snapshot import checked_snapshot
from schulpilot.package_prepared_graphics import compile_candidates
from schulpilot.providers import Result
from schulpilot.school_preparation import _state, advance
from schulpilot.source_lineage_models import SourceRevision
from schulpilot.visual_reference_models import UnitVisualSnapshot
from schulpilot.visual_references import projection, question_projection
from sqlalchemy import select
from test_school_day import allow_synthetic_test_transport

FIXTURE = Path(__file__).resolve().parents[2] / "testdata/notebook_synthetic/brueche-gemischt.jpg"
FIXTURE_SHA = "b8ee5024649142a8ab2c8a5fb5408bf537a31b3671beb030ea103c0a4f7158cf"


def package_without_graphics(payload):
    [group] = payload["selected_groups"]
    assert group["subject"] == "Mathematik"
    context = payload["visual_context"]
    assert context["required"]
    assert not compile_candidates(payload)  # Existing generic recipes must not reinterpret a mixed number.
    questions = [
        {
            "id": f"mixed_{numerator}",
            "type": "short",
            "prompt": f"Schreibe {numerator}/4 als gemischte Zahl.",
            "options": [],
            "answer": f"{whole} {remainder}/4",
            "accepted": [f"{whole} + {remainder}/4"],
            "hints": ["Teile den Zähler durch 4. Der Rest bleibt als Bruch."],
            "explanation": f"{numerator} : 4 = {whole} Rest {remainder}.",
        }
        for numerator, whole, remainder in ((9, 2, 1), (7, 1, 3))
    ]
    return Result({"units": [{
        "group_id": group["id"], "subject": group["subject"],
        "topic": "Unechte Brüche als gemischte Zahlen",
        "explanation": "Teile den Zähler durch den Nenner. Der Rest bleibt über dem Nenner stehen.",
        "questions": questions,
    }]}, 10, 20, 0)


@pytest.mark.parametrize("mode", ["confirmation-only", "unproven-lesson-rejected", "local-lesson-ready", "scoped-qa-allowed", "scoped-other-child-denied", "scoped-invalid-no-provider"])
def test_parent_confirms_exact_saved_fraction_photo_before_child_can_plan(api, household, monkeypatch, mode):
    plan = mode != "confirmation-only"
    local = mode in ("local-lesson-ready", "scoped-qa-allowed")
    child = household[1]["id"]
    if mode.startswith("scoped-"):
        scope = child if mode in ("scoped-qa-allowed", "scoped-invalid-no-provider") else "0" * 32
        monkeypatch.setattr(worker, "settings", replace(worker.settings, mixed_fraction_entry_enabled=False,
                                                      mixed_fraction_entry_qa_child_id=scope))
    elif local:
        monkeypatch.setattr(worker, "settings", replace(worker.settings, mixed_fraction_entry_enabled=True))
    allow_synthetic_test_transport()
    photo = FIXTURE.read_bytes()
    assert hashlib.sha256(photo).hexdigest() == FIXTURE_SHA

    def unexpected_provider(*args, **kwargs):
        raise AssertionError("Unexpected provider dispatch")

    monkeypatch.setattr(providers, "request_provider", unexpected_provider)
    with TestClient(app, headers=HEADERS) as kid:
        login = kid.post("/api/auth/login", json={"username": "test-child", "password": "secure-child-pass-123"})
        assert login.status_code == 200
        kid.headers["Authorization"] = "Bearer " + login.json()["token"]
        opened = kid.post(f"/api/children/{child}/school-day/today")
        assert opened.status_code == 201
        day = opened.json()["id"]
        upload = kid.post(
            f"/api/children/{child}/materials?school_day_id={day}",
            files={"file": (FIXTURE.name, photo, "image/jpeg")},
            headers={"Idempotency-Key": "isolated-parent-review-upload"},
        )
        assert upload.status_code == 201
        material_id, revision = (upload.json()[field] for field in ("id", "revision"))
        prepare = kid.post(f"/api/school-days/{day}/prepare",
                           headers={"Idempotency-Key": "isolated-parent-review-prepare"})
        assert prepare.status_code == 202
        job_id = prepare.json()["preparation"]["job"]["id"]
        with DB() as db:
            page = db.get(Material, material_id)
            digest = page.image_digest
            reading = MixedFractionReading(digest)
            monkeypatch.setattr(worker, "request_provider", reading)
            assert worker.claim(db) == job_id
        worker.process(job_id)
        assert reading.calls == 1
        monkeypatch.setattr(worker, "request_provider", unexpected_provider)
        advance(day)
        value = kid.get(f"/api/school-days/{day}").json()
        assert value["preparation"]["status"] == "needs_review"
        [page] = value["pages"]
        assert page["id"] == material_id and page["revision"] == revision and not page["confirmed"]
        request = {key: page[key] for key in ("subject", "topic", "content", "homework", "revision")}
        request["uncertainties_resolved"] = True
        path = f"/api/materials/{material_id}/confirm"
        assert kid.put(path, json=request).status_code == 403
        assert api.put(path, json={**request, "revision": revision + 1}).status_code == 409
        saved = api.put(path, json=request)
        assert saved.status_code == 200
        assert saved.json()["confirmed"] and saved.json()["revision"] == revision + 1
        replay = api.put(path, json=request)
        assert replay.status_code == 200 and replay.json()["revision"] == revision + 1

        # No new jobs or learning activity from the confirmation, even after a tick.
        advance(day)
        with DB() as db:
            assert list(db.scalars(select(Job.id))) == [job_id]
            assert not list(db.scalars(select(LearningUnit)))
        package_id = None
        if plan:
            calls = 0

            def package(config, function, payload, image_bytes=None, *, synthetic_fixture=False):
                nonlocal calls
                assert calls == 0 and function == "package"
                assert config.model == "synthetic-mock-model" and not synthetic_fixture and image_bytes is None
                calls += 1
                return package_without_graphics(payload)

            monkeypatch.setattr(worker, "request_provider", package)
            next_request = kid.post(f"/api/school-days/{day}/prepare",
                                    headers={"Idempotency-Key": "isolated-source-package-request"})
            assert next_request.status_code == 202
            next_preparation = next_request.json()["preparation"]
            assert next_preparation["phase"] == "package"
            package_id = next_preparation["job"]["id"]
            with DB() as db:
                assert worker.claim(db) == package_id
            with DB() as db:
                job = db.get(Job, package_id)
                private_plan = _state(db.get(SchoolDay, day))["package_plan"]
                output, marker = prepare_current(db, job, private_plan)
                [validated_unit] = output["units"]
                assert len(validated_unit["questions"]) == 2 and marker["source"] == [material_id, revision + 1]
                receipt = {"output": output, "marker": marker}
                assert recheck_current(db, job, private_plan, receipt) == (output, marker)
                with pytest.raises(ValueError, match=ERROR):
                    recheck_current(db, job, private_plan, {**receipt, "marker": {**marker, "source": [material_id, revision]}})
                snapshot = checked_snapshot(db, job, private_plan, receipt)
                # Preview an isolated would-be saved unit, never commit it in this test.
                unit = LearningUnit(child_id=child, school_day_id=day, material_id=material_id,
                                    provider="local", model=REVISION, **{
                                        k: v for k, v in validated_unit.items() if k not in {"group_id", "explanation_steps"}
                                    })
                db.add(unit)
                db.flush()
                db.add(UnitSource(unit_id=unit.id, material_id=material_id, revision=revision + 1))
                db.add(UnitVisualSnapshot(unit_id=unit.id, **snapshot))
                db.flush()
                assert unit.status == "not_started" and unit.active_seconds == 0
                first = unit.questions[0]
                intro = projection(db, unit)
                assert intro["explanation_visual_status"] == "ready"
                assert len(intro["explanation_steps"][0]["presentation"]["blocks"]) == 1
                assert not question_projection(db, unit, first, hints=3)
                [solution] = question_projection(db, unit, first, closed=True)
                assert [block["numbers"] for block in solution["presentation"]["blocks"]] == [[4, 4], [4, 4], [1, 4]]
                assert all("source_excerpt" not in block for block in solution["presentation"]["blocks"])
                db.get(Material, material_id).revision += 1
                db.flush()
                assert projection(db, unit)["explanation_visual_reason"] == "source_changed"
                assert not question_projection(db, unit, first, closed=True)
                db.rollback()
            if mode == "scoped-invalid-no-provider":
                from schulpilot import package_mixed_fraction_authority

                def reject_source(*args, **kwargs):
                    raise ValueError(ERROR)

                monkeypatch.setattr(package_mixed_fraction_authority, "prepare_current", reject_source)
            worker.process(package_id)
            advance(day)
            assert calls == (0 if local or mode == "scoped-invalid-no-provider" else 1)
            reopened = kid.get(f"/api/school-days/{day}").json()
            if local:
                assert reopened["preparation"]["status"] == "ready", reopened["preparation"]
                [ready] = reopened["units"]
                assert ready["status"] == "not_started"
            else:
                assert reopened["preparation"]["status"] == "failed"
                assert reopened["units"] == []
            [page_after_failure] = reopened["pages"]
            assert page_after_failure["id"] == material_id
            assert page_after_failure["confirmed"] and page_after_failure["revision"] == revision + 1

    with DB() as db:
        records = list(db.scalars(select(SourceRevision).where(SourceRevision.material_id == material_id)))
        [first] = [row for row in records if row.cause == "extraction"]
        [confirmed] = [row for row in records if row.cause == "confirmation"]
        assert first.revision == revision and confirmed.revision == revision + 1
        assert first.receipt["image_digest"] == digest
        assert confirmed.receipt["reading_resolution"] == "explicit_user_confirmation"
        assert confirmed.receipt["previous_snapshot_id"] == first.id
        usage = list(db.scalars(select(Usage)))
        assert {row.job_id for row in usage} == ({job_id, package_id} if plan else {job_id})
        assert all(row.cost_micros == 0 for row in usage)
        if local:
            [ready] = list(db.scalars(select(LearningUnit)))
            assert ready.school_day_id == day and ready.child_id == child
            assert ready.active_seconds == 0 and ready.status == "not_started" and ready.model == REVISION
            [source] = list(db.scalars(select(UnitSource)))
            assert (source.unit_id, source.material_id, source.revision) == (ready.id, material_id, revision + 1)
            assert projection(db, ready)["explanation_visual_status"] == "ready"
            [settled] = [row for row in usage if row.job_id == package_id]
            assert settled.cost_source == "local" and settled.input_tokens == settled.output_tokens == 0
        else:
            if plan:
                rejected = db.get(Job, package_id)
                assert rejected.error_code == "invalid_output"
                if mode == "scoped-invalid-no-provider":
                    assert rejected.error == "Die lokale QA-Teilrunde konnte nicht sicher erstellt werden."
                else:
                    assert rejected.error == "Die Grafik der Teilrunde konnte nicht sicher geprüft werden."
            assert not list(db.scalars(select(LearningUnit)))
            assert not list(db.scalars(select(UnitSource)))
        assert not list(db.scalars(select(Attempt)))
