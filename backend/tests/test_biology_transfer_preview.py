"""Artificial DB fixture from the real longer-Biology generation path."""
from dataclasses import replace

import pytest
from schulpilot import study_path
from schulpilot.biology_transfer_preview import preview
from schulpilot.config import settings
from schulpilot.db import DB, Attempt, AttemptAssessment, Job, LearningUnit, Material
from schulpilot.visual_reference_models import UnitVisualSnapshot
from test_study_path import _photosynthesis_stage, finish, generate
from test_study_path import stage_transport as stage_transport
from test_study_path import study as study


@pytest.fixture
def prepared(study, stage_transport, monkeypatch):
    monkeypatch.setattr(study_path, "settings", replace(settings, extended_biology_study_enabled=True))
    block, _ = _photosynthesis_stage(study, 5)
    assert generate(study, block).status_code == 202
    identifier = finish()
    assert stage_transport["calls"] == []
    with DB() as db:
        job = db.get(Job, identifier)
        assert job.status == "completed", job.error
        uid = job.result["unit_id"]
    return study["client"], uid


@pytest.fixture
def ready(prepared):
    _, uid = prepared
    with DB.begin() as db:
        unit = db.get(LearningUnit, uid)
        unit.status = "completed"
        q = unit.questions[3]
        row = Attempt(unit_id=unit.id, question_id=q["id"], outcome="correct", assisted=True,
                      answer=q["answer"], created=100.0, evaluation={"support_reasons": ["hint"]})
        db.add(row)
        db.flush()
        return unit.child_id, unit.id, unit.material_id, row.id


def test_preview_only_exposes_question_and_keeps_db_untouched(ready):
    cid, uid, _, _ = ready
    with DB() as db:
        proposed = preview(db, cid, uid)
        assert set(proposed) == {"prompt", "options", "preview_token"}
        assert "völliger Dunkelheit" in proposed["prompt"]
        assert len(proposed["options"]) == 3
        assert preview(db, cid, uid) == proposed
        assert not db.new and not db.dirty and not db.deleted


@pytest.mark.parametrize("damage", (
    "child", "source_revision", "source_content", "source_unconfirmed", "snapshot", "question",
    "new_wrong", "ambiguous_order", "corrected", "unassisted", "no_hint", "still_active",
))
def test_preview_rejects_stale_or_unverifiable_current_evidence(ready, damage):
    cid, uid, mid, aid = ready
    with DB.begin() as db:
        if damage == "child":
            cid = "not-allowed"
        elif damage == "source_revision":
            db.get(Material, mid).revision += 1
        elif damage == "source_content":
            db.get(Material, mid).content += "\nNachtrag."
        elif damage == "source_unconfirmed":
            db.get(Material, mid).confirmed = False
        elif damage == "snapshot":
            db.get(UnitVisualSnapshot, uid).source_signature = "changed"
        elif damage == "question":
            unit = db.get(LearningUnit, uid)
            unit.questions = [{**q, "prompt": "Andere Frage."} if q["id"] == "q4" else q
                              for q in unit.questions]
        elif damage in ("new_wrong", "ambiguous_order"):
            db.add(Attempt(unit_id=uid, question_id="q4", outcome="incorrect", answer="Andere Antwort.",
                           created=101.0 if damage == "new_wrong" else 100.0))
        elif damage == "corrected":
            db.add(AttemptAssessment(attempt_id=aid, rules_version="synthetic", previous_outcome="correct",
                                     outcome="incorrect", evaluation={}))
        elif damage == "unassisted":
            db.get(Attempt, aid).assisted = False
        elif damage == "no_hint":
            db.get(Attempt, aid).evaluation = {"support_reasons": ["another_attempt"]}
        elif damage == "still_active":
            db.get(LearningUnit, uid).status = "active"
    with DB() as db:
        assert preview(db, cid, uid) is None

def test_preview_after_really_tipped_completed_child_api_round(prepared):
    client, uid = prepared
    with DB() as db:
        unit = db.get(LearningUnit, uid)
        cid, questions = unit.child_id, unit.questions
    route = f"/api/units/{uid}"
    assert client.post(f"{route}/start").status_code == 200
    for q in questions:
        path = f"{route}/questions/{q['id']}"
        if q["id"] == "q4":
            wrong = next(option for option in q["options"] if option != q["answer"])
            wrong_response = client.post(f"{path}/answer", json={"answer": wrong})
            assert wrong_response.status_code == 200 and wrong_response.json()["outcome"] == "incorrect"
            assert client.post(f"{path}/hint").status_code == 200
        result = client.post(f"{path}/answer", json={"answer": q["answer"]})
        assert result.status_code == 200 and result.json()["outcome"] == "correct", result.text
        if q["id"] == "q4":
            assert result.json()["assisted"] is True
            assert "hint" in result.json()["evaluation"]["support_reasons"]
    with DB() as db:
        assert db.get(LearningUnit, uid).status == "completed"
        assert set(preview(db, cid, uid)) == {"prompt", "options", "preview_token"}


def test_child_api_preview_defaults_off_then_returns_only_display_fields(prepared, ready, api, monkeypatch):
    from schulpilot import config
    from schulpilot.db import Activity, Usage
    from sqlalchemy import func, select

    client, uid = prepared
    assert ready[1] == uid
    route = f"/api/units/{uid}/biology-transfer-preview"

    def counts():
        with DB() as db:
            return tuple(db.scalar(select(func.count()).select_from(table))
                         for table in (LearningUnit, Attempt, Activity, Usage))

    before = counts()
    monkeypatch.setattr(config, "settings", replace(settings, biology_transfer_preview_enabled=False))
    assert client.get(route).status_code == 404
    monkeypatch.setattr(config, "settings", replace(settings, biology_transfer_preview_enabled=True))
    for _ in range(2):
        result = client.get(route)
        assert result.status_code == 200 and "no-store" in result.headers["cache-control"], result.text
        assert set(result.json()) == {"prompt", "options", "preview_token"}
        assert "völliger Dunkelheit" in result.json()["prompt"]
    assert api.get(route).status_code == 403
    assert client.get("/api/units/not-present/biology-transfer-preview").status_code == 404
    assert counts() == before
    with DB.begin() as db:
        db.get(Material, ready[2]).revision += 1
    assert client.get(route).status_code == 404
    assert counts() == before


@pytest.mark.parametrize("option,correct", ((0, False), (1, True)))
def test_answer_saves_once_reopens_and_does_not_change_source_round(prepared, ready, api, monkeypatch, option, correct):
    from schulpilot import config
    from schulpilot.db import Activity, Mastery, Usage
    from sqlalchemy import func, select

    client, uid = prepared
    assert ready[1] == uid
    route = f"/api/units/{uid}/biology-transfer"

    def counts():
        with DB() as db:
            return tuple(db.scalar(select(func.count()).select_from(table))
                         for table in (LearningUnit, Attempt, Activity, Usage, Mastery))

    before = counts()
    monkeypatch.setattr(config, "settings", replace(settings, biology_transfer_preview_enabled=True))
    shown = client.get(route + "-preview").json()
    assert set(shown) == {"prompt", "options", "preview_token"}
    assert counts() == before
    token = shown["preview_token"]
    request = {"preview_token": token, "option": option}
    assert api.post(route + "-answer", json=request).status_code == 403
    assert client.post(route + "-answer", json={**request, "option": True}).status_code == 422
    assert client.post(route + "-answer", json={**request, "preview_token": "0"*64}).status_code == 409
    assert counts() == before
    response = client.post(route + "-answer", json=request)
    expected = {"option": option, "correct": correct, "explanation": "Ohne Licht läuft die Fotosynthese nicht ab."}
    assert response.status_code == 200 and response.json() == expected, response.text
    assert client.post(route + "-answer", json=request).json() == expected
    assert client.post(route + "-answer", json={**request, "option": 2}).status_code == 409
    assert client.get(route + "-preview").json() == {**shown, "response": expected}
    assert counts() == (*before[:2], before[2] + 1, *before[3:])
    with DB.begin() as db:
        db.get(Material, ready[2]).revision += 1
    assert client.get(route + "-preview").status_code == 404
    assert client.post(route + "-answer", json=request).status_code == 409
    assert counts() == (*before[:2], before[2] + 1, *before[3:])


def test_two_simultaneous_transfer_answers_have_one_stored_winner(prepared, ready, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from fastapi.testclient import TestClient
    from schulpilot import config
    from schulpilot.db import Activity
    from schulpilot.main import app
    from sqlalchemy import select

    client, uid = prepared
    assert ready[1] == uid
    monkeypatch.setattr(config, "settings", replace(settings, biology_transfer_preview_enabled=True))
    route = f"/api/units/{uid}/biology-transfer"
    token = client.get(route + "-preview").json()["preview_token"]
    start = Barrier(2, timeout=5)

    def send(option):
        with TestClient(app, headers=dict(client.headers)) as other:
            start.wait()
            response = other.post(route + "-answer", json={"preview_token": token, "option": option})
            return option, response.status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(send, (0, 1)))
    assert sorted(status for _, status in results) == [200, 409]
    winner = next(option for option, status in results if status == 200)
    with DB() as db:
        events = list(db.scalars(select(Activity).where(
            Activity.unit_id == uid, Activity.kind == "biology_transfer_answer")))
        assert [event.detail["option"] for event in events] == [winner]
    assert client.get(route + "-preview").json()["response"]["option"] == winner
