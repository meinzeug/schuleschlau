"""Two artificial photos through the local Flutter app. Only the HTTP model replies are scripted."""

import base64
import hashlib
import os
import secrets
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import pytest
from schulpilot import school_preparation, security, worker
from schulpilot.config import settings
from schulpilot.db import (
    DB,
    Activity,
    Attempt,
    Child,
    Job,
    LearningUnit,
    Material,
    SchoolDay,
    Session,
    UnitSource,
    Usage,
    User,
)
from schulpilot.subject_registry import identity
from sqlalchemy import select
from sqlalchemy.engine import make_url
from test_extraction import transcription
from test_material_auto_review import mode
from test_math_automatic_counts import install_math_transport
from test_model_routing import setup_policy
from test_package_fraction_plan_groundwork import EXPAND, OCR_EXPAND
from test_seven_day_browser import browser_step, local_web
from test_thirty_school_days import image_for, install_month_clock


def billed_jobs(db):
    jobs = list(db.scalars(select(Job)))
    assert Counter(j.kind for j in jobs) == {"extract": 4, "package": 1, "study_block": 1}
    assert all(j.status == "completed" for j in jobs)
    assert next(j for j in jobs if j.kind == "study_block").payload["automatic_study_stage"] is True
    usage = list(db.scalars(select(Usage)))
    assert len(usage) == 6 and {u.job_id for u in usage} == {j.id for j in jobs}
    assert all((u.status, u.cost_micros, u.cost_source) == ("completed", 123, "reported") for u in usage)
    return {(u.id, u.job_id, u.settlement_version) for u in usage}


@pytest.mark.skipif(os.getenv("NOTEBOOK_LOCAL_BROWSER") != "1", reason="Requires the isolated web runner")
def test_two_math_photos_prepare_both_rounds_in_flutter_web(household, monkeypatch, tmp_path, request):
    assert settings.environment == "test" and not os.getenv("TEST_DATABASE_URL")
    assert make_url(settings.database_url).get_backend_name() == "sqlite"
    assert settings.web_dir and (Path(settings.web_dir) / "main.dart.js").is_file()
    install_month_clock({"date": datetime.now(timezone.utc).date()}, monkeypatch, request)
    parent, kid = household
    child = kid["id"]
    setup_policy(parent["families"][0]["id"])
    mode()
    parent_login, child_login = secrets.token_hex(12), secrets.token_hex(12)
    with DB.begin() as db:
        profile = db.get(Child, child)
        revision = profile.preferences_revision
        db.get(User, parent["id"]).password_hash = security.password_hash(parent_login)
        db.get(User, profile.user_id).password_hash = security.password_hash(child_login)
    (tmp_path / "artificial-day.jpg").write_bytes(image_for(1, {"source": EXPAND}))
    (tmp_path / "second-page.jpg").write_bytes(image_for(2, {"source": OCR_EXPAND}))

    with local_web(monkeypatch) as base:
        assert browser_step(base, tmp_path, child=child, password=parent_login, setup=True, mathPhotos=True) == {
            "saved": True
        }
        with DB() as db:
            profile = db.get(Child, child)
            assert profile.preferences_revision == revision + 1
            assert profile.preferences["subject_question_counts"] == {identity("mathematik"): 4}
            sessions = set(db.scalars(select(Session.id)))
            learner = profile.user_id
        uploaded = browser_step(base, tmp_path, child=child, password=child_login, photoDay="upload", mathPhotos=True)
        with DB() as db:
            assert db.scalars(select(SchoolDay.id)).one() == uploaded["day"]
            pages = list(db.scalars(select(Material).order_by(Material.page_number)))
            assert len(pages) == 2 and pages[0].id == uploaded["page"]
            assert len({p.image_digest for p in pages}) == 2
            job = db.scalars(select(Job)).one()
            assert job.id == uploaded["first"] and job.status == "queued"
            pages_by_hash = {p.image_digest: text for p, text in zip(pages, (EXPAND, OCR_EXPAND), strict=True)}

        # All Flutter windows are closed. Both readings must see the exact stored photo.
        reads = Counter()

        def read_photo(url):
            image = base64.b64decode(url.split(",", 1)[1], validate=True)
            digest = hashlib.sha256(image).hexdigest()
            reads[digest] += 1
            return transcription(blocks=[{"kind": "paragraph", "text": pages_by_hash[digest]}], topic="Brüche")

        calls = install_math_transport(monkeypatch, 4, read_photo=read_photo)
        for _ in range(10):
            school_preparation.advance_one()
            with DB() as db:
                claimed = worker.claim(db)
            if claimed:
                worker.process(claimed)

        with DB() as db:
            day = db.get(SchoolDay, uploaded["day"])
            assert day.preparation["status"] == "ready"
            receipts = billed_jobs(db)
            assert day.preparation["auto_rounds"]["status"] == "complete"
            assert db.scalars(select(Activity).where(Activity.kind == "unit_started")).first() is None
            assert db.scalars(select(Attempt)).first() is None
            first, second = [block["unit_id"] for block in day.learning_plan["blocks"]]
            assert first != second and {first, second} == set(db.scalars(select(LearningUnit.id)))
            revisions = {}
            for page in db.scalars(select(Material)):
                assert page.confirmed and page.content == pages_by_hash[page.image_digest]
                revisions[page.id] = page.revision
            assert len(revisions) == 2
            for uid in (first, second):
                unit = db.get(LearningUnit, uid)
                assert unit.status == "not_started" and len(unit.questions) == 4 and not unit.active_seconds
                links = {
                    s.material_id: s.revision for s in db.scalars(select(UnitSource).where(UnitSource.unit_id == uid))
                }
                assert len(links) == (2 if uid == first else 1)
                assert links.items() <= revisions.items()
            question = db.get(LearningUnit, first).questions[0]
            assert question["type"] == "short" and "/" in question["answer"]
        result = browser_step(
            base,
            tmp_path,
            child=child,
            password=child_login,
            photoDay="math",
            unit=first,
            nextUnit=second,
            day=uploaded["day"],
            question={key: question[key] for key in ("id", "answer")},
        )
        for _ in range(2):
            school_preparation.advance_one()
            with DB() as db:
                assert worker.claim(db) is None
        assert reads == {key: 2 for key in pages_by_hash}
        assert calls == ["package", "study_block"]
        with DB() as db:
            assert billed_jobs(db) == receipts
            assert db.get(Child, child).preferences_revision == revision + 1
            assert list(db.scalars(select(Session.user_id).where(Session.id.not_in(sessions)))) == [learner] * 3
            assert db.scalars(select(SchoolDay.id)).one() == uploaded["day"]
            assert {p.id: p.revision for p in db.scalars(select(Material))} == revisions
            assert {u.id: u.status for u in db.scalars(select(LearningUnit))} == {
                first: "active",
                second: "not_started",
            }
            assert db.get(LearningUnit, second).active_seconds == 0
            db.scalars(select(Activity).where(Activity.kind == "unit_started")).one()
            saved = db.scalars(select(Attempt)).one()
            assert (saved.id, saved.unit_id, saved.question_id) == (result["attempt"], first, question["id"])
            assert saved.outcome == "correct" and not saved.assisted
