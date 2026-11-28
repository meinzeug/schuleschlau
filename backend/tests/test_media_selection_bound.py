"""Synthetic, isolated checks for bounded public-media selection."""

import pytest
from schulpilot import media_explorer_policy as policy
from schulpilot.curriculum import fingerprint
from schulpilot.curriculum_models import CurriculumDocument, CurriculumTopic
from schulpilot.db import Base, Subject, User
from schulpilot.media_explorer_models import MediaCurriculumLink, MediaEditorialReview, MediaResource
from sqlalchemy import create_engine
from sqlalchemy.orm import Session


@pytest.fixture(autouse=True)
def clean_database():
    # This suite uses a fresh in-memory database, not the server or global test DB.
    yield


def test_stale_reviews_cannot_hide_a_later_recommendation(monkeypatch):
    monkeypatch.setattr(policy, 'now', lambda: 1001)
    engine = create_engine('sqlite:///:memory:')
    Base.metadata.create_all(engine)
    doc = {'id': 'source', 'school_form_id': 'de-st.sekundarschule'}
    data = {'id': 'topic', 'document_id': 'source', 'title': 'Brüche', 'subject_key': 'math',
            'grade_kind': 'exact', 'grades': [6]}
    with Session(engine) as db, db.begin():
        db.add_all([Subject(id='subject', key='math', title='Mathe', cover_key='math'),
            User(id='editor', username='synthetic', display_name='Test', role='admin', verified=True,
                 disabled=False, password_hash='test'),
            CurriculumDocument(id='source', state_code='DE-ST', digest=fingerprint(doc), data=doc),
            CurriculumTopic(id='topic', document_id='source', subject_id='subject', state_code='DE-ST',
                            school_form_id='de-st.sekundarschule', title='Brüche', digest=fingerprint(data), data=data)])
        db.flush()
        for n in range(101):
            media_id, video_id = f'{n:032x}', f'{n:011d}'
            db.add(MediaResource(id=media_id, provider='youtube', provider_id=video_id, title='Test', channel='Test',
                url='https://www.youtube.com/watch?v=' + video_id, available=True, checked_region='DE',
                checked_at=1000, revision=2 if n < 100 else 1, created=1000))
            db.add(MediaCurriculumLink(resource_id=media_id, topic_id='topic', topic_digest=fingerprint(data),
                                       level_kind='klasse', min_level=6, max_level=6))
            db.add(MediaEditorialReview(id=f'{n+1000:032x}', resource_id=media_id, resource_revision=1,
                review_number=1, reviewer_id='editor', decision='approved', evidence_scope='content',
                content_kind='general', min_age=10, context='', counterpoint='', reviewed_at=1000))
    args = dict(topic_id='topic', subject_id='subject', state_code='DE-ST', school_form_id='de-st.sekundarschule',
                level_kind='klasse', level_number=6, age=12)
    with Session(engine) as db:
        assert [row['id'] for row in policy.select_for_topic(db, **args)] == [f'{100:032x}']
    # These candidates pass SQL scope checks, but fail the canonical URL
    # policy. An empty page must expose an explicit continuation.
    with Session(engine) as db, db.begin():
        for n in range(100):
            resource = db.get(MediaResource, f'{n:032x}')
            resource.revision = 1
            resource.url = 'https://example.invalid/'
    with Session(engine) as db:
        page = policy.select_for_topic_page(db, **args)
        assert page == {'items': [], 'next': f'{99:032x}'}
        following = policy.select_for_topic_page(db, **args, after=page['next'])
        assert [row['id'] for row in following['items']] == [f'{100:032x}']
        assert following['next'] is None
        assert [row['id'] for row in policy.select_for_topic(db, **args)] == [f'{100:032x}']
        for cursor in (None, 123, 'a' * 33):
            with pytest.raises(ValueError):
                policy.select_for_topic_page(db, **args, after=cursor)
    with Session(engine) as db, db.begin():
        for n in (0, 1):
            db.get(MediaResource, f'{n:032x}').url = f'https://www.youtube.com/watch?v={n:011d}'
    with Session(engine) as db:
        first = policy.select_for_topic_page(db, **args, limit=1)
        second = policy.select_for_topic_page(db, **args, limit=1, after=first['next'])
        assert [row['id'] for row in first['items']] == [f'{0:032x}']
        assert [row['id'] for row in second['items']] == [f'{1:032x}']
    with Session(engine) as db, db.begin():
        db.get(User, 'editor').disabled = True
    with Session(engine) as db:
        assert policy.select_for_topic_page(db, **args, after=second['next'])['items'] == []
    with Session(engine) as db, db.begin():
        db.get(User, 'editor').disabled = False
        for n in (0, 1):
            db.get(MediaResource, f'{n:032x}').url = 'https://example.invalid/'
    # The coarse SQL filter never replaces the source, URL or editorial checks.
    with Session(engine) as db, db.begin():
        db.get(MediaResource, f'{100:032x}').url = 'https://example.invalid/'
    with Session(engine) as db:
        assert policy.select_for_topic(db, **args) == []
    # The compatibility method stops after two pages; the page API can
    # continue explicitly without ever accepting malformed URLs.
    with Session(engine) as db, db.begin():
        for n in range(101, 201):
            media_id, video_id = f'{n:032x}', f'{n:011d}'
            db.add(MediaResource(id=media_id, provider='youtube', provider_id=video_id, title='Test', channel='Test',
                url=('https://www.youtube.com/watch?v=' + video_id) if n == 200 else 'https://example.invalid/',
                available=True, checked_region='DE', checked_at=1000, revision=1, created=1000))
            db.add(MediaCurriculumLink(resource_id=media_id, topic_id='topic', topic_digest=fingerprint(data),
                                       level_kind='klasse', min_level=6, max_level=6))
            db.add(MediaEditorialReview(id=f'{n+1000:032x}', resource_id=media_id, resource_revision=1,
                review_number=1, reviewer_id='editor', decision='approved', evidence_scope='content',
                content_kind='general', min_age=10, context='', counterpoint='', reviewed_at=1000))
    with Session(engine) as db:
        assert policy.select_for_topic(db, **args) == []
        first = policy.select_for_topic_page(db, **args)
        second = policy.select_for_topic_page(db, **args, after=first['next'])
        third = policy.select_for_topic_page(db, **args, after=second['next'])
        assert first == {'items': [], 'next': f'{99:032x}'}
        assert second == {'items': [], 'next': f'{199:032x}'}
        assert [row['id'] for row in third['items']] == [f'{200:032x}']
        assert third['next'] is None
    with Session(engine) as db, db.begin():
        topic = db.get(CurriculumTopic, 'topic')
        topic.data = {**topic.data, 'title': 'Nicht geprüfte Änderung'}
    with Session(engine) as db:
        assert policy.select_for_topic_page(db, **args, after=second['next'])['items'] == []
    engine.dispose()
