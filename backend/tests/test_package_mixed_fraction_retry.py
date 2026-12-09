"""Finite migration of the exact old two-attempt format failure."""

import json
from types import SimpleNamespace

import httpx
import pytest
from schulpilot import learning_entry
from schulpilot.package_mixed_fraction_retry import KEY, distinguish
from schulpilot.package_partitions import _checked_plan
from test_package_mixed_fraction_evidence import DAY, MID, OCR_EXAMPLES
from test_package_partitions import group, plan, source


def fixture(monkeypatch, fault=None):
    value = source(0, subject="Mathematik") | {"id": MID, "topic": "Gemischte Zahlen",
        "content": OCR_EXAMPLES.replace("Unechte Brüche als gemischte Zahlen", "GEMISCHTE ZAHLEN")}
    if fault == "bad_math":
        value["content"] = value["content"].replace("3 VIERTEL", "2 VIERTEL")
    old = plan([value], [group([value]) | {"round_question_count": 5}],
               school_day_id=DAY, day_revision=2)
    child = SimpleNamespace(id=old["child_id"])
    day = SimpleNamespace(id=DAY, revision=2)
    page = SimpleNamespace(confirmed=fault != "unconfirmed", synthetic=fault == "synthetic")
    job = SimpleNamespace(id="01", status="completed" if fault == "finished" else "failed",
        error_code="provider_timeout" if fault == "network" else "invalid_output",
        payload={"school_day_id": DAY, "package_partition": 0, "learning_entry_enabled": True,
                 "sources": [{"id": MID, "revision": 2 if fault == "wrong_revision" else 1}]})
    usage = SimpleNamespace(child_id=child.id, provider="codex" if fault == "other_provider" else "openrouter",
        config_revision=old["config_revision"], function="package",
        status="failed_billed", cost_source="reported", settlement_version=1)

    class FakeDb:
        def execute(self, stmt):
            assert old["digest"] in stmt.compile().params.values()
            one = [(job, usage)]
            return one if fault == "one_attempt" else one + [(SimpleNamespace(
                **{**vars(job), "id": "01" if fault == "duplicate_charge" else "02"}), usage)]

        def get(self, *_):
            return SimpleNamespace(revision=old["config_revision"], provider="openrouter")

    mode = "prerequisite_probe" if fault == "fixed_probe" else "source_probe"
    monkeypatch.setattr(learning_entry, "with_learning_entry",
                        lambda *_, **kw: {"learning_entry": {"units": [{"entry_mode": mode, "probes": []}]}})
    return FakeDb(), day, child, old, [value], [page]


def test_exact_old_two_failed_calls_select_one_deterministic_new_contract(monkeypatch):
    args = fixture(monkeypatch)
    old = args[3]
    new = distinguish(*args)
    assert new[KEY]["legacy_plan"] == old["digest"]
    assert new["digest"] != old["digest"]
    assert new["parts"] == old["parts"]
    assert new["source_signature"] == old["source_signature"]
    assert distinguish(*args) == new and KEY not in old
    _checked_plan(new)


@pytest.mark.parametrize("fault", ["bad_math", "unconfirmed", "synthetic", "network", "finished",
                                  "wrong_revision", "other_provider", "one_attempt", "fixed_probe", "duplicate_charge"])
def test_other_sources_and_failures_keep_their_actual_old_plan(monkeypatch, fault):
    args = fixture(monkeypatch, fault)
    assert distinguish(*args) == args[3]


def test_explicit_child_retry_keeps_old_jobs_and_publishes_the_repaired_contract(api, household, monkeypatch):
    from schulpilot import providers, school_preparation, worker
    from schulpilot.answer_evaluation import evaluate
    from schulpilot.db import DB, Child, Job, LearningUnit, Material, SchoolDay, Usage
    from schulpilot.package_mixed_fraction_wire import schema
    from schulpilot.subject_registry import identity
    from sqlalchemy import select
    from test_package_parts_worker import preparation
    from test_school_preparation_parts import make_day

    day_id = make_day(household, count=1)
    child_id = household[1]["id"]
    with DB.begin() as db:
        child = db.get(Child, child_id)
        math = identity("mathematik")
        child.preferences = {**child.preferences, "subject_question_counts": {math: 5}}
        page = db.scalar(select(Material).where(Material.school_day_id == day_id))
        page.subject, page.subject_id, page.topic = "Mathematik", math, "Gemischte Zahlen"
        page.content = OCR_EXAMPLES.replace("Unechte Brüche als gemischte Zahlen", "GEMISCHTE ZAHLEN")

    old_ids = []
    for i in range(2):
        preparation(api, day_id, f"old-mixed-format-case-{i}")
        with DB() as db:
            job_id = worker.claim(db)
        assert job_id and job_id not in old_ids
        old_ids.append(job_id)
        with DB.begin() as db:
            job = db.get(Job, job_id)
            spent = db.scalar(select(Usage).where(Usage.job_id == job_id))
            assert job.kind == "package" and job.payload["learning_entry_enabled"]
            job.status, job.error_code, job.error = "failed", "invalid_output", "Künstlicher alter Formatfehler."
            spent.status, spent.cost_source, spent.cost_micros = "failed_billed", "reported", 1200
            spent.settlement_version = 1
        school_preparation.advance_one()

    with DB() as db:
        jobs = list(db.scalars(select(Job).where(Job.child_id == child_id)))
        assert {job.id for job in jobs} == set(old_ids)
        day = db.get(SchoolDay, day_id)
        info = school_preparation.preparation_data(db, day, db.get(Child, child_id))
        assert info["can_retry"] is True
        old_digest = jobs[0].payload["package_plan_digest"]
        assert {job.payload["package_plan_digest"] for job in jobs} == {old_digest}

    login = api.post("/api/auth/login", json={"username": "test-child", "password": "secure-child-pass-123"})
    assert login.status_code == 200 and login.json()["user"]["role"] == "child"
    api.headers["Authorization"] = "Bearer " + login.json()["token"]
    preparation(api, day_id, "corrected-mixed-format-after-two-old-attempts")
    with DB() as db:
        day = db.get(SchoolDay, day_id)
        new = day.preparation["package_plan"]
        assert new[KEY]["legacy_plan"] == old_digest
        job = db.get(Job, day.preparation["job_id"])
        assert job.status == "queued" and job.payload["package_plan_digest"] == new["digest"]
        assert all(db.get(Job, old).status == "failed" for old in old_ids)
        assert all(db.scalar(select(Usage.cost_micros).where(Usage.job_id == old)) == 1200 for old in old_ids)

        recovered_id = job.id
    calls = []
    real_client = httpx.Client

    def handle(request):
        body = json.loads(request.content)
        assert body["response_format"]["json_schema"]["schema"] == schema()
        calls.append(body)
        return httpx.Response(200, json={
            "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(
                {"introduction": "Bündele die Teile zu Ganzen. Was übrig bleibt, schreibst du als Bruch."})}}],
            "usage": {"prompt_tokens": 112, "completion_tokens": 20, "cost": 0.000123},
        })

    monkeypatch.setattr(providers.httpx, "Client", lambda **kw: real_client(transport=httpx.MockTransport(handle)))
    monkeypatch.setattr(providers, "external_allowed", lambda *a, **kw: None)
    monkeypatch.setattr(providers, "decrypt", lambda _: "synthetic-no-network-key")
    with DB() as db:
        assert worker.claim(db) == recovered_id
    worker.process(recovered_id)
    assert len(calls) == 1
    school_preparation.advance_one()
    with DB() as db:
        recovered = db.get(Job, recovered_id)
        unit = db.scalar(select(LearningUnit).where(LearningUnit.school_day_id == day_id))
        assert recovered.status == "completed", (recovered.error_code, recovered.error)
        assert unit is not None and len(unit.questions) == 5 and unit.provider == "openrouter"
        third = unit.questions[2]
        result = evaluate(third, "9/4")
        assert result["outcome"] == "incorrect"
        assert result["dimensions"] == {"content": "correct", "form": "incorrect"}
        assert evaluate(third, "2 1/4")["outcome"] == "correct"
        assert all(db.scalar(select(Usage.cost_micros).where(Usage.job_id == old)) == 1200 for old in old_ids)
