"""Complete-day exclusion is computed before the bounded provider context."""

from schulpilot.db import DB, LearningUnit
from schulpilot.study_path import day_fraction_history
from test_study_fraction_integer import payload

pytest_plugins = ["test_study_path"]


def test_old_latex_problem_is_kept_when_provider_context_is_truncated(study):
    with DB.begin() as db:
        for stage in range(2):
            questions = [{"id": f"q{i}", "prompt": f"Künstliche frühere Frage {stage}-{i}?"} for i in range(66)]
            if stage == 0:
                questions[0]["prompt"] = r"Berechne 4\times\tfrac{3}{8}."
            db.add(LearningUnit(child_id=study["child"]["id"], school_day_id=study["day_id"],
                subject="Mathematik", topic=f"Frühere Etappe {stage}", explanation="Künstlicher Test.",
                questions=questions, status="completed", synthetic=False, provider="fixture"))
    with DB() as db:
        data = payload()
        recent = day_fraction_history(db, study["day_id"], data)
    assert len(recent) == 120
    assert all(r"\tfrac" not in prompt for prompt in recent)
    assert [3, 8, 4] in data["_fraction_integer_history"]
