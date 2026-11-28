"""Synthetic clarification tests; no network, provider call or production data."""
from types import SimpleNamespace

import pytest
from schulpilot import homework
from schulpilot.db import Material, TutorTurn
from schulpilot.providers import ProviderError
from schulpilot.tutor_schemas import HomeworkRequest


@pytest.fixture(autouse=True)
def clean_database():
    yield


class FakeDB:
    def __init__(self, material, previous):
        self.material, self.previous = material, previous

    def get(self, model, key):
        return {Material: self.material, TutorTurn: self.previous}.get(model)

    def scalar(self, statement):
        return self.previous


def test_clarify_retains_the_confirmed_source_and_requires_literal_tasks():
    text = 'Berechne den Umfang des Rechtecks.'
    material = SimpleNamespace(id='page', child_id='child', purpose='homework', confirmed=True, revision=1, content=text)
    previous = SimpleNamespace(id='old', child_id='child', material_id='page', status='ready',
        homework_context={'action': 'analyze'}, source_revisions=[{'id': 'page', 'revision': 1}],
        reply={'phase': 'clarify', 'tasks': [], 'answer': 'Welche Aufgabe?', 'next_step': 'Zeige sie.',
               'next_question': 'Welche Zeile?'})
    turn = SimpleNamespace(material_id='page', question='Die erste Zeile', reply_to=None,
        homework_context={'action': 'clarify', 'analysis_id': 'old', 'task_id': None, 'draft': ''})
    assert HomeworkRequest(action='clarify', analysis_id='old').action == 'clarify'
    payload = homework.enrich_context(FakeDB(material, previous), SimpleNamespace(id='child'), turn,
                                      {'sources': [{'content': text}]})
    assert payload['sources'][0]['content'] == text
    assert payload['homework']['previous_clarification']['next_question'] == 'Welche Zeile?'
    schema = homework.HomeworkOutput.model_json_schema()
    _, candidates = homework.bind_sources(schema, payload)
    assert schema['properties']['phase']['enum'] == ['analyzed', 'clarify']
    assert text in candidates
    out = {'phase': 'analyzed', 'tasks': [{'title': 'Umfang', 'source_quote': text, 'instruction_quote': ''}],
           'more_tasks': False, 'explanation': 'Wir sehen uns die Aufgabe an.', 'next_step': 'Lies die Aufgabe.',
           'understanding_question': None, 'steps': [], 'source_quote': '', 'example': None}
    checked = homework.checked_reply(out, payload, [{'id': 'page', 'label': 'Künstlich'}])
    assert checked['kind'] == 'homework_analysis' and checked['tasks'][0]['source_quote'] == text
    out['tasks'][0]['source_quote'] = 'Berechne die Fläche.'
    with pytest.raises(ProviderError):
        homework.checked_reply(out, payload, [{'id': 'page', 'label': 'Künstlich'}])
