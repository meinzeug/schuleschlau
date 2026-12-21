"""Two synthetic, confirmed math pages through package and stage generation with HTTP mocked."""

import json
import re
import socket

import httpx
import pytest
from package_output_helpers import PackageOutputCapture
from schulpilot import providers, school_preparation, worker
from schulpilot.db import DB, Attempt, Child, Job, LearningUnit, Material, SchoolDay, UnitSource, Usage
from schulpilot.subject_content import Graphic
from schulpilot.subject_registry import identity
from sqlalchemy import select
from test_guided_feedback import submit
from test_package_fraction_plan_groundwork import EXPAND, OCR_EXPAND
from test_package_fraction_provider import model_output
from test_package_parts_worker import preparation
from test_school_preparation_parts import make_day
from test_unconfirmed_deletion import child_client

EXPANSION = re.compile(r"Erweitere den Bruch (\d+)/(\d+) mit dem Faktor (\d+)")


def learning_client():
    kid = child_client()
    kid.headers["X-Schulpilot-Capabilities"] = "visual-v1,learning-entry-v1"
    return kid


def followup(payload):
    source = payload["visual_context"]["sources"][0]
    content = source["content"]

    def step(who, text, n, d):
        block = Graphic.model_validate(
            {
                "kind": "fraction",
                "title": "Gleich große Teile",
                "source_excerpt": content,
                "disclosure": who,
                "numbers": [n, d],
                "labels": [],
                "connections": [],
                "unit": "",
                "variant": "",
            }
        ).model_dump(mode="json")
        return {
            "id": "fraction",
            "text": text,
            "competence_id": None,
            "disclosure": who,
            "reference": {"id": "math.fraction.part_whole", "version": 1},
            "source_refs": [source["ref"]],
            "presentation": {"version": 1, "evidence_kind": "knowledge", "blocks": [block]},
        }

    pair = re.search(r"(\d+)/(\d+)", content)
    intro = step(
        "given", f"Teile das Ganze in {pair[2]} gleiche Teile. Markiere {pair[1]} davon.", int(pair[1]), int(pair[2])
    )
    questions = []
    for task in payload["math_tasks"]:
        n, d, f = map(int, EXPANSION.match(task["prompt"]).groups())
        assert task["answer"] == f"{n * f}/{d * f}"
        note = f"Der Bruch zeigt {n} von {d} gleich großen Teilen. Teile jedes Stück in {f} gleich große Teile."
        core = {key: task[key] for key in ("id", "prompt", "type", "answer", "accepted", "options")}
        questions.append(
            {
                **core,
                "hints": ["Multipliziere oben und unten mit derselben Zahl."],
                "explanation": note + f" Das ergibt {n * f}/{d * f}.",
                "explanation_steps": [step("solution", note, n, d)],
                "presentation": None,
                "field_group": None,
            }
        )
    return {
        "subject": payload["required_subject"],
        "topic": payload["required_topic"],
        "explanation": content,
        "explanation_steps": [intro],
        "questions": questions,
    }


def exercises(unit):
    return {match.groups() for q in unit.questions if (match := EXPANSION.match(q["prompt"]))}


def install_math_transport(monkeypatch, count, fault=None, *, read_photo=None):
    capture = PackageOutputCapture(monkeypatch)
    calls, entries = [], []
    real_client, original = httpx.Client, worker.request_provider

    def request_provider(config, function, payload, *args, **kwargs):
        if function == "package":
            entries.append(model_output(payload))
        else:
            assert function == "extract" and read_photo is not None
        return original(config, function, payload, *args, **kwargs)

    def serve(request):
        assert request.method == "POST" and request.url.host == "openrouter.ai"
        body = json.loads(request.content)
        content = body["messages"][1]["content"]
        payload = json.loads(content[0]["text"])
        if len(content) == 2:
            assert read_photo and not calls
            result = read_photo(content[1]["image_url"]["url"])
        else:
            assert len(content) == 1
            calls.append("study_block" if "study_block" in payload else "package")
            result = generate(body, payload)
        return reply(result)

    def generate(body, payload):
        if calls == ["package"]:
            [result] = entries
        else:
            assert calls == ["package", "study_block"]
            items = body["response_format"]["json_schema"]["schema"]["properties"]["questions"]
            assert items["minItems"] == items["maxItems"] == payload["study_block"]["question_count"] == count
            assert len(payload["math_tasks"]) == count
            result = followup(payload)
            if fault == "short":
                result["questions"].pop()
            elif fault == "equivalent":
                question = result["questions"][0]
                n, d = map(int, question["answer"].split("/"))
                question["answer"] = f"{2 * n}/{2 * d}"
        return result

    def reply(result):
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {"content": json.dumps(capture.wire(result), ensure_ascii=False)},
                    }
                ],
                "usage": {"prompt_tokens": 100, "completion_tokens": 500, "cost": 0.000123},
            },
        )

    monkeypatch.setattr(worker, "request_provider", request_provider)
    monkeypatch.setattr(providers.httpx, "Client", lambda **kw: real_client(transport=httpx.MockTransport(serve)))
    return calls


@pytest.mark.parametrize("count,fault", [(2, None), (3, None), (4, None), (5, None), (5, "short"), (5, "equivalent")])
def test_parent_count_controls_package_and_automatic_math_stage(api, household, monkeypatch, count, fault):
    def offline(*args, **kwargs):
        raise AssertionError("Unexpected network connection")

    monkeypatch.setattr(socket.socket, "connect", offline)
    # A single short page only warrants an entry round. Two different pages
    # cover the same rule and leave enough work for one further block.
    day_id = make_day(household, count=2)
    math = identity("mathematik")
    with DB.begin() as db:
        child = db.get(Child, household[1]["id"])
        prefs, rev = dict(child.preferences), child.preferences_revision
        pages = list(
            db.scalars(select(Material).where(Material.school_day_id == day_id).order_by(Material.page_number))
        )
        for page, content in zip(pages, [EXPAND, OCR_EXPAND], strict=True):
            page.subject, page.subject_id, page.topic = "Mathematik", math, "Brüche"
            page.content = content
        revisions = {page.id: page.revision for page in pages}
    saved = api.put(
        f"/api/children/{household[1]['id']}/preferences",
        json={**prefs, "subject_question_counts": {math: count}},
        headers={"If-Match": str(rev)},
    )
    assert saved.status_code == 200 and saved.json()["subject_question_counts"] == {math: count}

    calls = install_math_transport(monkeypatch, count, fault)
    with learning_client() as kid:
        preparation(kid, day_id, "subject-count-fraction-pair")
    # Keep ticking after both replies. The worker must not retry a rejected stage.
    for _ in range(5):
        school_preparation.advance_one()
        with DB() as db:
            job_id = worker.claim(db)
        if job_id:
            worker.process(job_id)

    assert calls == ["package", "study_block"]
    with DB() as db:
        day = db.get(SchoolDay, day_id)
        intro, stage = day.learning_plan["blocks"]
        assert intro["question_count"] == stage["question_count"] == count
        all_jobs = list(db.scalars(select(Job)))
        assert len(all_jobs) == 2
        jobs = {j.kind: j for j in all_jobs}
        assert jobs["package"].status == "completed"
        assert jobs["study_block"].payload["automatic_study_stage"] is True
        rows = list(db.scalars(select(Usage)))
        assert len(rows) == 2
        usage = {u.job_id: (u.status, u.cost_micros) for u in rows}
        assert usage == {
            jobs["package"].id: ("completed", 123),
            jobs["study_block"].id: ("failed_billed" if fault else "completed", 123),
        }
        assert db.scalars(select(Attempt)).first() is None
        first, second = intro["unit_id"], stage["unit_id"]
        entry = db.get(LearningUnit, first)
        assert len(entry.questions) == count and entry.status == "not_started" and not entry.active_seconds

        def links(uid):
            return {r.material_id: r.revision for r in db.scalars(select(UnitSource).where(UnitSource.unit_id == uid))}

        assert links(first) == revisions
        if fault:
            assert jobs["study_block"].status == "failed" and second is None
            assert day.preparation["auto_rounds"]["status"] == "blocked"
            assert db.scalars(select(LearningUnit.id)).one() == first
            return
        assert jobs["study_block"].status == "completed"
        assert day.preparation["auto_rounds"]["status"] == "complete"
        assert first and second and first != second
        assert second == jobs["study_block"].result["unit_id"]
        assert set(db.scalars(select(LearningUnit.id))) == {first, second}
        follow = db.get(LearningUnit, second)
        assert len(follow.questions) == count and follow.status == "not_started" and not follow.active_seconds
        assert len(stage["material_ids"]) == 1
        assert links(second) == {mid: revisions[mid] for mid in stage["material_ids"]}
        assert exercises(entry) and len(exercises(follow)) == count
        assert exercises(entry).isdisjoint(exercises(follow))
        question = entry.questions[0]
    with learning_client() as kid:
        url = f"/api/units/{first}"
        path = f"/api/school-days/{day_id}/study-path"
        before = kid.get(path).json()
        assert [b["unit_id"] for b in before["blocks"]] == [first, second]
        assert before["ready_questions"] == before["total_questions"] == 2 * count
        assert before["completed_questions"] == 0
        assert kid.post(url + "/start").status_code == 200
        result = submit(kid, first, question, question["answer"])
        assert result.status_code == 200
        receipt = result.json()["unit"]["pending_feedback"]
        assert receipt["outcome"] == "correct"
    with learning_client() as kid:
        reopened = kid.get(url).json()
        assert len(reopened["questions"]) == count and reopened["pending_feedback"] == receipt
        remaining = kid.get(f"/api/units/{second}").json()
        assert remaining["status"] == "not_started" and len(remaining["questions"]) == count
        assert remaining["practice_evidence_may_have_changed"] is True
        assert all(not q["attempts"] and "answer" not in q for q in remaining["questions"])
        assert kid.get(path).json()["completed_questions"] == 1
    with DB() as db:
        saved = db.scalars(select(Attempt)).one()
        assert (saved.unit_id, saved.question_id, saved.id) == (first, question["id"], receipt["attempt_id"])
        assert set(db.scalars(select(Job.id))) == set(usage)
        assert {u.job_id: (u.status, u.cost_micros) for u in db.scalars(select(Usage))} == usage
        assert db.get(LearningUnit, second).status == "not_started"
    assert calls == ["package", "study_block"]
