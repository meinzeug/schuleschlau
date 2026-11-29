"""Synthetic examples for the build43 desktop practice report; no child data."""

from schulpilot import language_evaluation
from schulpilot.answer_evaluation import evaluate
from schulpilot.db import DB, Activity, LearningUnit, VocabularyImport, VocabularyItem
from schulpilot.language_tasks import EvaluationPolicy, LanguageTask
from schulpilot.learning_hints import next_hint
from schulpilot.library import group_learning_items
from schulpilot.subject_content import legacy_presentation, public_presentation
from sqlalchemy import func, select
from test_learning import child_client, prepared


def word_question(word="swimming pool", *, locale="en-GB", optional=None, variants=()):
    task = LanguageTask(target_locale=locale if locale != "de-DE" else "en-GB", answer_locale=locale,
        task_kind="spelling", skill="spelling", direction="target_to_de" if locale == "de-DE" else "de_to_target",
        vocabulary_item_id="a" * 32, vocabulary_revision=1,
        evaluation_policy=EvaluationPolicy(criterion="spelling", case_sensitive=True,
            sentence_initial_optional=optional, apostrophe_equivalent=True))
    return {"id":"word", "type":"short", "prompt":"Schreibe das Wort auf Englisch.", "answer":word,
        "accepted":list(variants), "hints":["Prüfe die Bedeutung.", "Prüfe den ersten Buchstaben."],
        "explanation":"Künstliches Wortpaar.", "language":task.model_dump()}


def test_target_specific_case_unicode_and_variants_without_fuzzy_success():
    for answer in ("swimming pool", "Swimming pool", "  swimming\u00a0 pool  "):
        assert language_evaluation.evaluate(word_question(), answer)["outcome"] == "correct"
    for expected, answer, locale in (("swimming pool", "swimming Pool", "en-GB"),
        ("London", "london", "en-GB"), ("Schwimmbad", "schwimmbad", "de-DE"),
        ("Straße", "Strasse", "de-DE"), ("école", "ecole", "fr-FR"),
        ("were", "where", "en-GB"), ("your", "you're", "en-GB"),
        ("He goes to school", "He go to school", "en-GB")):
        assert language_evaluation.evaluate(word_question(expected, locale=locale), answer)["outcome"] == "incorrect"
    assert language_evaluation.evaluate(word_question("école", locale="fr-FR"), "e\u0301cole")["outcome"] == "correct"
    q = word_question("I don't like tea", variants=["I do not like tea"])
    assert language_evaluation.evaluate(q, "I don’t like tea")["outcome"] == "correct"
    assert language_evaluation.evaluate(q, "I do not like tea")["outcome"] == "correct"
    q = word_question(optional=False)
    verdict = language_evaluation.evaluate(q, "Swimming pool")
    assert verdict["outcome"] == "incorrect"
    assert verdict["dimensions"]["capitalization"] == "incorrect"
    assert "kleinem s" in verdict["reason"]
    assert next_hint(q, "Swimming pool", []) == verdict["reason"]
    q = word_question(optional=True)
    q["prompt"] = "Schreibe das Wort ausdrücklich mit kleinem Anfangsbuchstaben."
    assert language_evaluation.evaluate(q, "Swimming pool")["outcome"] == "incorrect"
    q["prompt"] = "Schreibe das Wort auf Englisch (Großbritannien)."
    assert language_evaluation.evaluate(q, "Swimming pool")["outcome"] == "correct"
    assert "capitalization" not in language_evaluation.evaluate(word_question("Straße", locale="de-DE"), "Strasse")["dimensions"]


def test_denominator_feedback_and_progressive_help_preserve_equivalence():
    q = {"id":"sum", "type":"short", "prompt":"Berechne 1/3 + 1/6.", "answer":"1/2", "accepted":[],
        "hints":["Teile beide Ganzen gleich ein."], "explanation":"1/3 = 2/6. 2/6 + 1/6 = 3/6 = 1/2."}
    assert "Nenner" in evaluate(q, "3/9")["reason"]
    first = next_hint(q, "3/9", [])
    second = next_hint(q, "3/9", [first])
    assert first != second and "Nenner 6" in second
    assert evaluate(q, "6/12")["outcome"] == "correct"
    q.update(prompt="Berechne 1/4 + 1/8.", answer="3/8")
    assert evaluate(q, "6/16")["outcome"] == "correct"
    q["prompt"] += " Kürze das Ergebnis vollständig."
    assert evaluate(q, "6/16")["dimensions"] == {"content":"correct", "form":"incorrect"}


def test_equal_denominator_feedback_does_not_ask_to_expand_already_equal_parts():
    from schulpilot.answer_evaluation import fraction_addition_hint

    q = {"id": "sum", "type": "short", "prompt": "Berechne 1/4 + 2/4.",
         "answer": "3/4", "accepted": [], "hints": [], "explanation": ""}
    hints = fraction_addition_hint(q, "3/8")
    assert len(hints) == 3
    assert "schon" in hints[0] and "Nenner" in hints[0]
    assert "Nenner 4 bleibt" in hints[1] and "Zähler" in hints[1]
    assert all("Erweitere" not in hint and "3/4" not in hint for hint in hints)
    assert evaluate(q, "3/8")["reason"] == hints[0]
    assert next_hint(q, "3/8", []) == hints[0]
    assert next_hint(q, "3/8", [hints[0]]) == hints[1]
    assert evaluate(q, "3/4")["outcome"] == "correct"


def test_unequal_denominator_hint_expands_only_where_needed():
    from schulpilot.answer_evaluation import fraction_addition_hint

    q = {"id": "sum", "type": "short", "prompt": "Berechne 1/2 + 1/4.",
         "answer": "3/4", "accepted": [], "hints": [], "explanation": ""}
    hints = fraction_addition_hint(q, "2/6")
    assert "Nenner 4" in hints[1]
    assert "wo es nötig ist" in hints[2]
    assert "jeden Bruch" not in hints[2]


def test_composite_fraction_expression_is_not_evaluated_using_its_partial_sum():
    from schulpilot.answer_evaluation import fraction_addition_hint

    for prompt in ("Berechne 1/4 + 2/4 × 2.", "Berechne 2 × (1/4 + 2/4).",
                   "Berechne 1/4 + 2/4 + 1/4.", "Berechne (1/4 + 2/4."):
        for kind in ("short", "choice"):
            q = {"id": "sum", "type": kind, "prompt": prompt, "answer": "3/4", "accepted": [],
                 "options": ["3/4", "3/8"] if kind == "choice" else [], "hints": [], "explanation": ""}
            assert fraction_addition_hint(q, "3/8") == []
            assert evaluate(q, "3/8")["outcome"] == "uncertain"
            assert evaluate(q, "3/4")["outcome"] == "uncertain"
            assert "Nenner 4 bleibt" not in next_hint(q, "3/8", [])


def test_parenthesized_simple_fraction_sum_remains_supported():
    from schulpilot.answer_evaluation import fraction_addition_hint

    q = {"id": "sum", "type": "short", "prompt": "Berechne (1/4 + 2/4).", "answer": "3/4",
         "accepted": [], "options": [], "hints": [], "explanation": ""}
    assert fraction_addition_hint(q, "3/8")
    assert evaluate(q, "3/8")["outcome"] == "incorrect"
    assert evaluate(q, "3/4")["outcome"] == "correct"


def test_generated_fraction_sum_with_rechne_aus_is_evaluated():
    q = {"id": "sum", "type": "short", "prompt": "Rechne aus: 2/12 + 2/12 = ?",
         "answer": "4/12", "accepted": [], "options": [], "hints": [], "explanation": ""}
    assert evaluate(q, "4/12")["outcome"] == "correct"
    assert evaluate(q, "4/24")["outcome"] == "incorrect"


def test_composite_fraction_question_keeps_real_interaction_uncertain(api):
    demo, unit_id = prepared(api)
    with DB.begin() as db:
        unit = db.get(LearningUnit, unit_id)
        unit.questions = [{"id": "q1", "type": "short", "prompt": "Berechne 1/4 + 2/4 × 2.",
                           "answer": "3/4", "accepted": [], "options": [],
                           "hints": ["Schau auf die Rechenzeichen."], "explanation": ""}]
    with child_client(demo) as kid:
        assert kid.post(f"/api/units/{unit_id}/start").status_code == 200
        hint = kid.post(f"/api/units/{unit_id}/questions/q1/hint",
                        headers={"Idempotency-Key": "synthetic-composite-hint-001"})
        assert hint.status_code == 200, hint.text
        assert hint.json()["hint"] == "Schau auf die Rechenzeichen."
        answer = kid.post(f"/api/units/{unit_id}/questions/q1/answer",
                          json={"answer": "3/8", "request_id": "synthetic-composite-sum-001"})
        assert answer.status_code == 200, answer.text
        assert answer.json()["outcome"] == "uncertain"
        assert answer.json()["assisted"] is True


def test_biology_solution_graphics_are_private_until_deliberate_help_or_feedback():
    for text, kind in (("Die Wurzel nimmt Wasser auf und gibt der Pflanze Halt.", "plant"),
        ("Bei der Bestäubung gelangt Pollen auf die Narbe. Bei der Befruchtung verschmilzt eine männliche Keimzelle mit der Eizelle.", "forms")):
        q = {"prompt":"Erkläre den Vorgang.", "explanation":text}
        assert legacy_presentation(q) is None
        private = legacy_presentation(q, [text])
        assert private["blocks"][0]["kind"] == kind
        assert public_presentation(private)["blocks"] == []
        assert public_presentation(private, hints=3)["blocks"] == []
        public = public_presentation(private, closed=True)
        assert len(public["blocks"]) == 1 and "source_excerpt" not in public["blocks"][0]
    assert legacy_presentation({"prompt":"Wozu dient die Wurzel?", "explanation":"Sie gibt Halt."},
        ["Die Wurzel nimmt Wasser auf und gibt Halt."])["blocks"][0]["kind"] == "plant"
    assert legacy_presentation({"prompt":"Was ist Bestäubung?", "explanation":"Pollen gelangt auf die Narbe."},
        ["Bestäubung: Pollen auf Narbe. Befruchtung: männliche Keimzelle und Eizelle."])["blocks"][0]["kind"] == "forms"
    assert legacy_presentation({"prompt":"Pflanzen", "explanation":"Unbekannter Stoff."}) is None


def test_question_explanation_has_matching_values_and_support_does_not_spread(api):
    demo, unit_id = prepared(api)
    with DB.begin() as db:
        unit = db.get(LearningUnit, unit_id)
        unit.explanation = "Anderes Beispiel: 1/2 + 1/4 = 3/4."
        unit.questions = [{"id":f"q{i}", "type":"short", "prompt":"Berechne 1/3 + 1/6.",
            "answer":"1/2", "accepted":[], "options":[], "hints":["Gleich einteilen."],
            "explanation":"1/3 = 2/6. Zusammen sind es 3/6 = 1/2."} for i in (1,2)]
    with child_client(demo) as kid:
        assert kid.post(f"/api/units/{unit_id}/start").status_code == 200
        response = kid.post(f"/api/units/{unit_id}/explanation", json={"question_id":"q1"})
        assert response.status_code == 200, response.text
        assert "1/3" in response.json()["explanation"] and "1/4" not in response.json()["explanation"]
        first = kid.post(f"/api/units/{unit_id}/questions/q1/answer", json={"answer":"1/2", "request_id":"audit-answer-first-001"})
        assert first.json()["evaluation"]["support_reasons"] == ["explanation"]
        second = kid.post(f"/api/units/{unit_id}/questions/q2/answer", json={"answer":"1/2", "request_id":"audit-answer-second-001"})
        assert second.json()["outcome"] == "correct"
        assert second.json()["assisted"] is True
        assert second.json()["evaluation"]["independence_uncertain"] is True
        assert second.json()["evaluation"]["support_reasons"] == ["possible_prior_solution"]
        progress = kid.get(f"/api/children/{demo['child_id']}/learning-progress").json()["totals"]
        assert progress["uncertain_tasks"] == 1 and progress["assisted_tasks"] == 1
        assert progress["independent_tasks"] == 0
        repeated = kid.post(f"/api/units/{unit_id}/questions/q2/answer", json={"answer":"1/2", "request_id":"audit-answer-second-001"})
        assert repeated.json()["attempt_id"] == second.json()["attempt_id"]
        for kind in ("answer_seems_right", "solution_seems_wrong", "display_unclear"):
            assert kid.post(f"/api/units/{unit_id}/feedback", json={"kind":kind,"question_id":"q2"}).status_code == 200
        assert kid.post(f"/api/units/{unit_id}/feedback", json={"kind":"display_unclear","question_id":"foreign"}).status_code == 404
    with DB() as db:
        before = db.scalar(select(func.count()).select_from(Activity))
    for _ in range(2):
        assert api.get(f"/api/units/{unit_id}").status_code == 200
    with DB() as db:
        assert db.scalar(select(func.count()).select_from(Activity)) == before


def test_earlier_solution_showing_later_answer_counts_as_support(api):
    demo, unit_id = prepared(api)
    with DB.begin() as db:
        unit = db.get(LearningUnit, unit_id)
        unit.questions = [
            {"id": "q1", "type": "short", "prompt": "Was bilden Pflanzen?", "answer": "Zucker",
             "accepted": [], "options": [], "hints": [],
             "explanation": "Pflanzen bilden mit Licht Zucker und geben Sauerstoff ab."},
            {"id": "q2", "type": "short", "prompt": "Was brauchen Pflanzen zusätzlich?", "answer": "Licht",
             "accepted": [], "options": [], "hints": [], "explanation": "Sie brauchen Licht."},
        ]
    with child_client(demo) as kid:
        assert kid.post(f"/api/units/{unit_id}/start").status_code == 200
        first = kid.post(f"/api/units/{unit_id}/questions/q1/answer", json={"answer": "Zucker", "request_id": "exposure-first-answer-01"})
        assert first.status_code == 200 and first.json()["assisted"] is False
        assert kid.post(f"/api/units/{unit_id}/explanation", json={"question_id": "q1"}).status_code == 200
        second = kid.post(f"/api/units/{unit_id}/questions/q2/answer", json={"answer": "Licht", "request_id": "exposure-second-answer-01"})
        assert second.status_code == 200 and second.json()["assisted"] is True
        assert second.json()["evaluation"]["support_reasons"] == ["recent_solution"]
        assert second.json()["evaluation"]["independence_uncertain"] is False
        assert kid.post(f"/api/units/{unit_id}/questions/q2/answer", json={"answer": "Licht", "request_id": "exposure-second-answer-01"}).json()["attempt_id"] == second.json()["attempt_id"]


def test_earlier_opened_graphic_step_can_show_a_multiword_answer(api, monkeypatch):
    from schulpilot import visual_references

    demo, unit_id = prepared(api)
    with DB.begin() as db:
        unit = db.get(LearningUnit, unit_id)
        unit.questions = [
            {"id": "q1", "type": "short", "prompt": "Was bilden Pflanzen?", "answer": "Zucker",
             "accepted": [], "options": [], "hints": [], "explanation": "Pflanzen bilden Zucker mit Licht."},
            {"id": "q2", "type": "short", "prompt": "Welche Stoffe nehmen Pflanzen auf?",
             "answer": "Wasser und Kohlenstoffdioxid", "accepted": [], "options": [], "hints": [],
             "explanation": "Pflanzen nehmen Wasser und Kohlenstoffdioxid auf."},
        ]
    monkeypatch.setattr(visual_references, "question_projection", lambda _db, _unit, q, **_kw:
        [{"text": "Pflanzen nehmen Wasser und Kohlenstoffdioxid auf."}] if q["id"] == "q1" else [])
    with child_client(demo) as kid:
        assert kid.post(f"/api/units/{unit_id}/start").status_code == 200
        first = kid.post(f"/api/units/{unit_id}/questions/q1/answer", json={"answer": "Zucker", "request_id": "step-exposure-answer-one"})
        assert first.status_code == 200 and first.json()["assisted"] is False
        assert kid.post(f"/api/units/{unit_id}/explanation", json={"question_id": "q1"}).status_code == 200
        second = kid.post(f"/api/units/{unit_id}/questions/q2/answer", json={"answer": "Wasser und Kohlenstoffdioxid", "request_id": "step-exposure-answer-two"})
        assert second.status_code == 200 and second.json()["assisted"] is True
        assert second.json()["evaluation"]["support_reasons"] == ["recent_solution"]


def test_opened_photosynthesis_graphic_marks_the_disclosed_choice_as_help(api, monkeypatch):
    from schulpilot import visual_references

    demo, unit_id = prepared(api)
    correct = "Pflanzen nehmen Kohlenstoffdioxid auf und geben Sauerstoff ab."
    with DB.begin() as db:
        unit = db.get(LearningUnit, unit_id)
        unit.questions = [
            {"id": "q1", "type": "short", "prompt": "Was bilden Pflanzen?", "answer": "Zucker",
             "accepted": [], "options": [], "hints": [], "explanation": "Pflanzen bilden Zucker."},
            {"id": "q2", "type": "choice", "prompt": "Was nehmen Pflanzen auf und geben sie ab?",
             "answer": correct, "options": [correct, "Pflanzen geben Kohlenstoffdioxid ab."],
             "accepted": [], "hints": [], "explanation": "Kohlenstoffdioxid wird aufgenommen."},
        ]
    monkeypatch.setattr(visual_references, "question_projection", lambda _db, _unit, q, **_kw:
        [{"text": "Pflanzen nehmen Wasser und Kohlenstoffdioxid auf. Mit Licht bilden sie Zucker und geben Sauerstoff ab."}]
        if q["id"] == "q1" else [])
    with child_client(demo) as kid:
        assert kid.post(f"/api/units/{unit_id}/start").status_code == 200
        first = kid.post(f"/api/units/{unit_id}/questions/q1/answer", json={"answer": "Zucker", "request_id": "choice-exposure-first-01"})
        assert first.status_code == 200 and first.json()["assisted"] is False
        assert kid.post(f"/api/units/{unit_id}/explanation", json={"question_id": "q1"}).status_code == 200
        second = kid.post(f"/api/units/{unit_id}/questions/q2/answer", json={"answer": correct, "request_id": "choice-exposure-second-01"})
        assert second.status_code == 200 and second.json()["assisted"] is True
        assert second.json()["evaluation"]["support_reasons"] == ["recent_solution"]


def test_choice_shared_topic_words_do_not_prove_solution_exposure(monkeypatch):
    from types import SimpleNamespace

    from schulpilot import visual_references
    from schulpilot.learning import prior_explanation_reveals_answer

    monkeypatch.setattr(visual_references, 'question_projection', lambda *args, **kwargs: [])

    prior = {"id": "q1", "type": "short"}
    choice = {"id": "q2", "type": "choice", "answer": "Pflanzen geben Sauerstoff ab.",
              "options": ["Pflanzen geben Sauerstoff ab.", "Pflanzen nehmen Sauerstoff auf."]}
    event = SimpleNamespace(detail={"question_id": "q1", "text": "Pflanzen brauchen Sauerstoff."})
    assert not prior_explanation_reveals_answer(None, SimpleNamespace(questions=[prior, choice]), choice, [event])


def test_opened_explanation_exact_choice_is_detected_across_subjects(monkeypatch):
    from types import SimpleNamespace

    from schulpilot import visual_references
    from schulpilot.learning import prior_explanation_reveals_answer

    monkeypatch.setattr(visual_references, 'question_projection', lambda *args, **kwargs: [])
    prior = {'id': 'q1', 'type': 'short'}
    for answer, other, shown in [
        ('Das Subjekt ist der Hund.', 'Das Subjekt ist der Ball.', 'Hier gilt: Das Subjekt ist der Hund.'),
        ('3/4', '1/4', 'Das Ergebnis ist 3/4.'),
        ('Wasser verdunstet', 'Wasser gefriert', 'Dabei kann Wasser verdunstet sein.'),
    ]:
        choice = {'id': 'q2', 'type': 'choice', 'answer': answer, 'options': [answer, other]}
        unit = SimpleNamespace(questions=[prior, choice])
        event = SimpleNamespace(detail={'question_id': 'q1', 'text': shown})
        assert prior_explanation_reveals_answer(None, unit, choice, [event])
        assert not prior_explanation_reveals_answer(None, unit, choice, [])
    # An option only embedded in a longer word or duplicated with different
    # casing cannot be treated as an unambiguous revealed choice.
    choice = {'id': 'q2', 'type': 'choice', 'answer': 'rot', 'options': ['rot', 'blau']}
    unit = SimpleNamespace(questions=[prior, choice])
    assert not prior_explanation_reveals_answer(None, unit, choice,
        [SimpleNamespace(detail={'question_id': 'q1', 'text': 'Brot ist ein Lebensmittel.'})])
    choice['options'] = ['rot', 'ROT']
    assert not prior_explanation_reveals_answer(None, unit, choice,
        [SimpleNamespace(detail={'question_id': 'q1', 'text': 'Die Farbe ist rot.'})])


def test_later_exact_choice_from_opened_explanation_counts_as_supported_in_api(api, monkeypatch):
    from schulpilot import visual_references

    demo, unit_id = prepared(api)
    correct = 'Das Subjekt ist der Hund.'
    with DB.begin() as db:
        unit = db.get(LearningUnit, unit_id)
        unit.questions = [
            {'id': 'q1', 'type': 'short', 'prompt': 'Wer rennt?', 'answer': 'Hund',
             'accepted': [], 'options': [], 'hints': [], 'explanation': correct},
            {'id': 'q2', 'type': 'choice', 'prompt': 'Was ist das Subjekt?', 'answer': correct,
             'accepted': [], 'options': [correct, 'Das Subjekt ist der Ball.'],
             'hints': [], 'explanation': correct},
        ]
    monkeypatch.setattr(visual_references, 'question_projection', lambda *args, **kwargs: [])
    with child_client(demo) as kid:
        assert kid.post(f'/api/units/{unit_id}/start').status_code == 200
        assert kid.post(f'/api/units/{unit_id}/questions/q1/answer',
            json={'answer': 'Hund', 'request_id': 'choice-subject-first-001'}).status_code == 200
        assert kid.post(f'/api/units/{unit_id}/explanation', json={'question_id': 'q1'}).status_code == 200
        result = kid.post(f'/api/units/{unit_id}/questions/q2/answer',
            json={'answer': correct, 'request_id': 'choice-subject-second-001'})
        assert result.status_code == 200 and result.json()['assisted'] is True
        assert result.json()['evaluation']['support_reasons'] == ['recent_solution']


def test_gap_answer_seen_in_previous_opened_graphic_counts_as_help(api, monkeypatch):
    from schulpilot import visual_references

    demo, unit_id = prepared(api)
    with DB.begin() as db:
        unit = db.get(LearningUnit, unit_id)
        unit.questions = [
            {'id': 'q1', 'type': 'choice', 'prompt': 'Was bilden Pflanzen?', 'answer': 'Zucker',
             'accepted': [], 'options': ['Zucker', 'Wasser'], 'hints': [], 'explanation': 'Zucker entsteht.'},
            {'id': 'q2', 'type': 'gap', 'prompt': 'Pflanzen nehmen Wasser und ___ auf.',
             'answer': 'Kohlenstoffdioxid', 'accepted': [], 'options': [], 'hints': [],
             'explanation': 'Sie nehmen Kohlenstoffdioxid auf.'},
        ]
    monkeypatch.setattr(visual_references, 'question_projection', lambda _db, _unit, q, **_kwargs:
        [{'text': 'Pflanzen nehmen Wasser und Kohlenstoffdioxid auf.'}] if q['id'] == 'q1' else [])
    with child_client(demo) as kid:
        assert kid.post(f'/api/units/{unit_id}/start').status_code == 200
        first = kid.post(f'/api/units/{unit_id}/questions/q1/answer',
            json={'answer': 'Zucker', 'request_id': 'gap-exposure-first-001'})
        assert first.status_code == 200 and first.json()['assisted'] is False
        assert kid.post(f'/api/units/{unit_id}/explanation', json={'question_id': 'q1'}).status_code == 200
        second = kid.post(f'/api/units/{unit_id}/questions/q2/answer',
            json={'answer': 'Kohlenstoffdioxid', 'request_id': 'gap-exposure-second-001'})
        assert second.status_code == 200 and second.json()['assisted'] is True
        assert second.json()['evaluation']['support_reasons'] == ['recent_solution']


def test_source_bound_photosynthesis_choice_paraphrases_are_supported_without_negation(monkeypatch):
    from types import SimpleNamespace

    from schulpilot import visual_references
    from schulpilot.learning import prior_explanation_reveals_answer

    prior = {'id': 'q1', 'type': 'short'}
    source = 'Pflanzen nehmen Wasser und Kohlenstoffdioxid auf. Mit Licht bilden sie Zucker und geben Sauerstoff ab.'
    monkeypatch.setattr(visual_references, 'question_projection', lambda *args, **kwargs: [{'text': source}])
    event = SimpleNamespace(detail={'question_id': 'q1', 'text': 'Zucker entsteht.'})
    for answer in ['Bei der Fotosynthese nehmen Pflanzen Kohlenstoffdioxid auf.',
                   'Pflanzen geben Sauerstoff ab.', 'Pflanzen bilden mithilfe von Licht Zucker.']:
        choice = {'id': 'q2', 'type': 'choice', 'answer': answer, 'options': [answer, 'Andere Antwort.']}
        assert prior_explanation_reveals_answer(None, SimpleNamespace(questions=[prior, choice]), choice, [event])
    for answer in ['Bei der Fotosynthese nehmen Pflanzen kein Kohlenstoffdioxid auf.',
                   'Pflanzen geben Kohlenstoffdioxid ab.', 'Pflanzen bilden Sauerstoff statt Zucker.']:
        choice = {'id': 'q2', 'type': 'choice', 'answer': answer, 'options': [answer, 'Andere Antwort.']}
        assert not prior_explanation_reveals_answer(None, SimpleNamespace(questions=[prior, choice]), choice, [event])
    monkeypatch.setattr(visual_references, 'question_projection', lambda *args, **kwargs:
        [{'text': 'Pflanzen brauchen Kohlenstoffdioxid.'}])
    choice = {'id': 'q2', 'type': 'choice', 'answer': 'Bei der Fotosynthese nehmen Pflanzen Kohlenstoffdioxid auf.',
              'options': ['Bei der Fotosynthese nehmen Pflanzen Kohlenstoffdioxid auf.', 'Andere Antwort.']}
    assert not prior_explanation_reveals_answer(None, SimpleNamespace(questions=[prior, choice]), choice, [event])


def test_rephrased_photosynthesis_choice_after_opened_graphic_is_supported_in_api(api, monkeypatch):
    from schulpilot import visual_references

    demo, unit_id = prepared(api)
    correct = 'Bei der Fotosynthese nehmen Pflanzen Kohlenstoffdioxid auf.'
    with DB.begin() as db:
        unit = db.get(LearningUnit, unit_id)
        unit.questions = [
            {'id': 'q1', 'type': 'gap', 'prompt': 'Was bilden Pflanzen?', 'answer': 'Zucker',
             'accepted': [], 'options': [], 'hints': [], 'explanation': 'Sie bilden Zucker.'},
            {'id': 'q2', 'type': 'choice', 'prompt': 'Welche Aussage stimmt?', 'answer': correct,
             'accepted': [], 'options': [correct, 'Pflanzen geben Kohlenstoffdioxid ab.'],
             'hints': [], 'explanation': 'Kohlenstoffdioxid wird aufgenommen.'},
        ]
    monkeypatch.setattr(visual_references, 'question_projection', lambda _db, _unit, q, **_kwargs:
        [{'text': 'Pflanzen nehmen Wasser und Kohlenstoffdioxid auf. Mit Licht bilden sie Zucker und geben Sauerstoff ab.'}]
        if q['id'] == 'q1' else [])
    with child_client(demo) as kid:
        assert kid.post(f'/api/units/{unit_id}/start').status_code == 200
        first = kid.post(f'/api/units/{unit_id}/questions/q1/answer',
            json={'answer': 'Zucker', 'request_id': 'paraphrase-first-answer-1'})
        assert first.status_code == 200 and not first.json()['assisted']
        assert kid.post(f'/api/units/{unit_id}/explanation', json={'question_id': 'q1'}).status_code == 200
        second = kid.post(f'/api/units/{unit_id}/questions/q2/answer',
            json={'answer': correct, 'request_id': 'paraphrase-second-answer-1'})
        assert second.status_code == 200 and second.json()['assisted']
        assert second.json()['evaluation']['support_reasons'] == ['recent_solution']


def test_deferred_words_remain_private_source_bound_and_confirmation_replays(api, household):
    _, child = household
    data = {"target_locale":"en-GB", "title":"Künstliche Prüfliste", "language_confirmed":True,
        "pairs":[{"word":"swimming pool","meaning":"Schwimmbad"},{"word":"exercise","meaning":"Übung"}]}
    draft = api.post(f"/api/children/{child['id']}/vocabulary/imports", json=data,
        headers={"Idempotency-Key":"audit-words-deferred-001"}).json()
    request = {"target_locale":"en-GB", "language_confirmed":True,
        "pairs":[draft["pairs"][0]], "deferred_pairs":[draft["pairs"][1]]}
    route = f"/api/children/{child['id']}/vocabulary/imports/{draft['id']}/confirm"
    assert api.post(route, json=request).status_code == 200
    assert api.post(route, json=request).status_code == 200
    with DB() as db:
        assert db.scalar(select(func.count()).select_from(VocabularyItem)) == 1
        rows = list(db.scalars(select(VocabularyImport).where(VocabularyImport.status == "review")))
        assert len(rows) == 1 and rows[0].pairs[0]["word"] == "exercise"
        pending_id = rows[0].id
    assert api.post(f"/api/children/{child['id']}/vocabulary/imports/{pending_id}/confirm",
        json={"pairs":[draft["pairs"][1]], "target_locale":"en-GB", "language_confirmed":True}).status_code == 200
    assert api.post(route, json=request).status_code == 200


def test_topic_grouping_preserves_all_rounds_and_does_not_hide_mandatory_or_active_work():
    base = {"kind":"review","subject":"Biologie","topic":"Blütenpflanzen","status":"planned","mandatory":False}
    rows = [{**base,"id":str(i),"scheduled_for":"2026-10-20"} for i in range(26)]
    rows += [{**base,"kind":"unit","status":"active","id":"active"}, {**base,"mandatory":True,"id":"parent"}]
    grouped = group_learning_items(rows)
    assert len(grouped) == 3 and len(grouped[0]["entries"]) == 26
    assert {r["id"] for r in grouped[0]["entries"]} == {str(i) for i in range(26)}
    assert grouped[1]["id"] == "active" and grouped[2]["id"] == "parent"
    assert all(row["kind"] == "review" for row in rows[:26])
