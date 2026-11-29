"""Parent-configured task counts, with synthetic accounts and no AI calls."""
import pytest
from pydantic import ValidationError
from schulpilot import schemas
from schulpilot.db import DB, Child, Job, Subject, Usage
from sqlalchemy import func, select

pytest_plugins = ['test_notebook_practice', 'test_material_auto_review']


def test_counts_are_strict_and_bounded():
    key = 'a' * 32
    assert schemas.Preferences(subject_question_counts={key: 5}).subject_question_counts == {key: 5}
    for value in (1, 6, True, '5', 2.5):
        with pytest.raises(ValidationError):
            schemas.Preferences(subject_question_counts={key: value})
    with pytest.raises(ValidationError):
        schemas.Preferences(subject_question_counts={'not-a-subject': 3})


def test_parent_counts_are_revision_bound_and_old_client_keeps_them(api, household):
    _, child = household
    with DB() as db:
        subjects = list(db.scalars(select(Subject).where(Subject.owner_family_id.is_(None)).limit(2)))
        first, second = (item.id for item in subjects)
        before = (db.scalar(select(func.count()).select_from(Job)), db.scalar(select(func.count()).select_from(Usage)))
    url = f"/api/children/{child['id']}/preferences"
    response = api.put(url, json={'subject_question_counts': {first: 5, second: 2}}, headers={'If-Match': '1'})
    assert response.status_code == 200, response.text
    assert response.json()['subject_question_counts'] == {first: 5, second: 2}
    assert api.put(url, json={'subject_question_counts': {first: 3}}, headers={'If-Match': '1'}).status_code == 409
    old_client = api.put(url, json={'daily_minutes': 30}, headers={'If-Match': '2'})
    assert old_client.status_code == 200, old_client.text
    assert old_client.json()['subject_question_counts'] == {first: 5, second: 2}
    assert api.put(url, json={'subject_question_counts': {'f' * 32: 3}}, headers={'If-Match': '3'}).status_code == 422
    with DB() as db:
        assert db.get(Child, child['id']).preferences['subject_question_counts'] == {first: 5, second: 2}
        assert (db.scalar(select(func.count()).select_from(Job)), db.scalar(select(func.count()).select_from(Usage))) == before


def test_family_private_subject_cannot_be_used_by_another_family(api, household, mailbox):
    from conftest import HEADERS, register
    from fastapi.testclient import TestClient
    from schulpilot.main import app

    _, child = household
    with TestClient(app, headers=HEADERS) as other_client:
        other = register(other_client, mailbox, email='other-parent@example.org')
    foreign_family = other['families'][0]['id']
    # Subject ownership is server controlled; an unrelated family's UUID is
    # not accepted even when the identifier is known.
    sid = 'e' * 32
    with DB.begin() as db:
        db.add(Subject(id=sid, key='synthetic-private-other', title='Anderes Fach',
                       cover_key='other', owner_family_id=foreign_family))
    result = api.put(f"/api/children/{child['id']}/preferences",
                     json={'subject_question_counts': {sid: 5}}, headers={'If-Match': '1'})
    assert result.status_code == 422
    with DB() as db:
        assert sid not in db.get(Child, child['id']).preferences.get('subject_question_counts', {})


def test_package_parts_bind_and_validate_configured_count():
    from schulpilot.package_partitions import _checked_output
    from test_package_partitions import group, output, plan, source

    pages = [source(0)]
    selected = group(pages) | {'round_question_count': 5}
    part = plan(pages, [selected])['parts'][0]
    assert part['question_count'] == 5
    data = output(part)
    with pytest.raises(ValueError):
        _checked_output(part, data)
    template = data['units'][0]['questions'][0]
    data['units'][0]['questions'] = [{**template, 'id': f'q{i}'} for i in range(1, 6)]
    assert len(_checked_output(part, data)['units'][0]['questions']) == 5


def test_two_subject_package_parts_keep_distinct_sizes():
    from test_package_partitions import group, plan, source

    math = [source(0, subject='Mathematik')]
    biology = [source(1, subject='Biologie')]
    groups = [group(math) | {'round_question_count': 5}, group(biology, 'g2') | {'round_question_count': 2}]
    parts = plan(math + biology, groups)['parts']
    assert [(part['group']['subject'], part['question_count']) for part in parts] == [('Mathematik', 5), ('Biologie', 2)]


def test_package_plan_binds_current_subject_and_parent_revision(household):
    from schulpilot.db import Material, SchoolDay
    from schulpilot.package_partitions import build_plan, check_plan
    from schulpilot.subject_registry import identity
    from test_package_partitions import group

    _, data = household
    with DB.begin() as db:
        child = db.get(Child, data['id'])
        math = identity('mathematik')
        child.preferences = {**child.preferences, 'subject_question_counts': {math: 5}}
        day = SchoolDay(child_id=child.id, school_date='2026-10-25', stage='review', revision=1)
        db.add(day)
        db.flush()
        page = Material(child_id=child.id, school_day_id=day.id, page_number=1, subject='Mathematik',
                        subject_id=math, title='Künstliches Heft', topic='Zahlen', content='Zahlen 2 und 3.',
                        confirmed=True, status='confirmed', purpose='notebook')
        db.add(page)
        db.flush()
        day_id, child_id, page_id = day.id, child.id, page.id
    with DB() as db:
        child, day = db.get(Child, child_id), db.get(SchoolDay, day_id)
        source = {'id': page_id, 'subject': 'Mathematik', 'topic': 'Zahlen'}
        forged = group([source]) | {'round_question_count': 2}
        value = build_plan(db, day, child, [forged])
        assert value['parts'][0]['question_count'] == 5
        standard = build_plan(db, day, child)
        assert check_plan(db, day, child, standard)
        # Parent setting changes invalidate a package snapshot before/after an
        # external call; no job or usage is created by this read-only plan.
        child.preferences = {**child.preferences, 'subject_question_counts': {math: 2}}
        db.flush()
        assert not check_plan(db, day, child, standard)
        db.rollback()


def test_partition_provider_schema_binds_exact_parent_count():
    from schulpilot import providers

    schema = providers.strict_schema(schemas.PackageOutput, preserve_limits=True)
    payload = {'selected_groups': [{'id': 'g1', 'subject': 'Mathematik', 'estimated_minutes': 8,
                                     'round_question_count': 5}], 'materials': []}
    prepared, targets = providers.prepare_package_schema(schema, payload, partition=True)
    assert targets == {'g1': 5}
    assert prepared['selected_groups'][0]['question_count'] == 5
    branch = schema['properties']['units']['items']['anyOf'][0]
    assert branch['properties']['questions']['minItems'] == branch['properties']['questions']['maxItems'] == 5


@pytest.mark.parametrize('count', [3, 4, 5])
def test_fraction_integer_planner_generates_exact_distinct_correct_tasks(count):
    from schulpilot.answer_evaluation import evaluate
    from schulpilot.study_fraction_integer import plan
    from test_study_fraction_integer import payload

    value = payload()
    value['study_block']['question_count'] = count
    tasks = plan(value)
    assert len(tasks) == count
    assert len({item['prompt'] for item in tasks}) == count
    assert all(evaluate(item, item['answer'])['outcome'] == 'correct' for item in tasks)


@pytest.mark.parametrize('count', [3, 4, 5])
def test_biology_entry_schema_binds_configured_count(count):
    from schulpilot import learning_entry, providers, visual_references
    from schulpilot.biology_entry_plan import with_first_entry
    from schulpilot.subject_content import bind_graphic_schema
    from test_biology_first_entry_plan import payload

    source = payload()
    source['selected_groups'][0]['round_question_count'] = count
    planned = with_first_entry(source, set())
    schema = providers.strict_schema(schemas.PackageOutput, preserve_limits=True)
    planned, targets = providers.prepare_package_schema(schema, planned, partition=True)
    bind_graphic_schema(schema, ['Biologie'])
    visual_references.bind_schema(schema, planned)
    learning_entry.bind_entry_schema(schema, planned)
    assert targets == {'g1': count}
    branch = schema['properties']['units']['items']['anyOf'][0]
    assert branch['properties']['questions']['minItems'] == branch['properties']['questions']['maxItems'] == count


def test_notebook_preference_rebinds_pending_and_preserves_existing_count(notebook):
    from schulpilot import notebook_auto
    from schulpilot.notebook_auto_models import NotebookAutoIntent
    from test_notebook_auto import prepare

    intent_id, _ = prepare(notebook)
    with DB.begin() as db:
        child = db.get(Child, notebook.child['id'])
        intent = db.get(NotebookAutoIntent, intent_id)
        source_id = intent.selection['notebook_practice']['subject_id']
        child.preferences = {**child.preferences, 'subject_question_counts': {source_id: 5}}
    notebook_auto.advance_one()
    with DB() as db:
        intent = db.get(NotebookAutoIntent, intent_id)
        assert intent.selection['notebook_practice']['question_count'] == 5
        job = db.get(Job, intent.job_id)
        assert job.payload['notebook_practice']['question_count'] == 5
        assert intent.status == 'queued'


def test_notebook_count_change_conflict_and_idempotent_replay(notebook):
    from schulpilot.db import Material
    from test_notebook_practice import body, inventory, post

    with DB.begin() as db:
        child = db.get(Child, notebook.child['id'])
        subject_id = db.get(Material, notebook.refs[0]['id']).subject_id
        child.preferences = {**child.preferences, 'subject_question_counts': {subject_id: 5}}
    assert notebook.client.get(f"/api/materials/{notebook.refs[0]['id']}").json()['round_question_count'] == 5
    before = inventory()
    outdated = body(notebook, count=2) | {'expected_round_question_count': None}
    conflict = post(notebook, outdated)
    assert conflict.status_code == 409
    assert inventory() == before
    current = body(notebook, count=5) | {'expected_round_question_count': 5}
    created = post(notebook, current)
    assert created.status_code == 202, created.text
    with DB.begin() as db:
        child = db.get(Child, notebook.child['id'])
        child.preferences = {**child.preferences, 'subject_question_counts': {subject_id: 2}}
    retried = post(notebook, current)
    assert retried.status_code == 202, retried.text
    assert retried.json()['id'] == created.json()['id']
    changed = post(notebook, body(notebook, count=2) | {'expected_round_question_count': 2})
    assert changed.status_code == 409


def test_notebook_source_guard_rechecks_changed_parent_count(notebook):
    from fastapi import HTTPException
    from schulpilot import notebook_practice

    with DB.begin() as db:
        child = db.get(Child, notebook.child['id'])
        value = notebook_practice.selection(db, child, notebook.refs[0]['id'], notebook.refs[:2], 2)
        payload = {'material_id': notebook.refs[0]['id'], 'assignment_id': None, 'review_of': None, **value}
        assert notebook_practice.guard(db, child, payload)
        sid = value['notebook_practice']['subject_id']
        child.preferences = {**child.preferences, 'subject_question_counts': {sid: 5}}
        with pytest.raises(HTTPException) as error:
            notebook_practice.guard(db, child, payload)
        assert error.value.status_code == 409
