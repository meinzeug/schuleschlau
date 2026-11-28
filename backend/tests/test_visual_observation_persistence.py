"""Artificial image observations are private provisional data, never lesson text."""
from types import SimpleNamespace

import pytest
from schulpilot.db import DB, Child, Material
from schulpilot.families import export_child
from schulpilot.material_review import _protected_readings, request
from schulpilot.source_lineage import learning_source, save_snapshot, source_snapshot
from schulpilot.source_lineage_models import SourceRevision
from sqlalchemy import select


def obs(description):
    return {"description": description, "image_region": None, "uncertainty": "vorläufig"}


@pytest.mark.parametrize('change', ['session', 'user'])
def test_visual_review_serializes_account_change_on_artificial_drawing(api, household, monkeypatch, change):
    """A logout cannot commit while a parent confirms a provisional drawing."""
    import hashlib
    import io
    import threading
    from concurrent.futures import ThreadPoolExecutor

    from fastapi.testclient import TestClient
    from PIL import Image, ImageDraw
    from schulpilot import source_lineage
    from schulpilot.config import settings
    from schulpilot.db import Session, User, engine
    from schulpilot.main import app
    from schulpilot.security import digest as token_digest
    from schulpilot.source_lineage_models import VisualObservationReview
    from sqlalchemy import text, update
    from sqlalchemy.exc import OperationalError

    if engine.dialect.name != 'postgresql':
        pytest.skip('Requires independent PostgreSQL row locks')
    _, child = household
    drawing = Image.new('RGB', (600, 180), 'white')
    draw = ImageDraw.Draw(drawing)
    for index in range(8):
        draw.rectangle((20 + 60 * index, 50, 80 + 60 * index, 110),
                       fill='blue' if index < 3 else 'white', outline='black', width=2)
    output = io.BytesIO()
    drawing.save(output, format='JPEG')
    content = output.getvalue()
    image_hash = hashlib.sha256(content).hexdigest()
    uploads = settings.data_dir / 'uploads'
    uploads.mkdir(exist_ok=True)
    (uploads / 'synthetic-drawing.jpg').write_bytes(content)
    observations = [obs('Ein Balken mit mehreren Feldern; einige sind blau.')]
    observations_hash = source_lineage.digest(observations)
    with DB.begin() as db:
        material = Material(child_id=child['id'], title='Künstliche Zeichnung', content='Künstliche Übung',
                            status='confirmed', confirmed=True, path='synthetic-drawing.jpg',
                            image_digest=image_hash, visual_observations=observations)
        db.add(material)
        db.flush()
        mid, revision = material.id, material.revision
        session_id = db.scalar(select(Session.id).where(Session.token_hash ==
            token_digest(api.headers['Authorization'][7:])))
    entered, release = threading.Event(), threading.Event()
    original_digest = source_lineage.digest

    def pause(value):
        result = original_digest(value)
        if value == observations:
            entered.set()
            assert release.wait(timeout=15), 'test did not release the review'
        return result

    monkeypatch.setattr(source_lineage, 'digest', pause)
    headers = dict(api.headers)
    body = {'revision': revision, 'image_digest': image_hash, 'observations_digest': observations_hash,
            'review_version': 0, 'decision': 'confirmed', 'observation': observations[0]}

    def review():
        with TestClient(app, headers=headers) as client:
            return client.put(f'/api/materials/{mid}/visual-observations/0/review', json=body)

    blocked = False
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(review)
        try:
            assert entered.wait(timeout=15)
            try:
                with DB.begin() as revoker:
                    revoker.execute(text("SET LOCAL lock_timeout = '500ms'"))
                    if change == 'session':
                        revoker.execute(update(Session).where(Session.id == session_id).values(revoked=True))
                    else:
                        user_id = revoker.scalar(select(Session.user_id).where(Session.id == session_id))
                        revoker.execute(update(User).where(User.id == user_id).values(disabled=True))
            except OperationalError as error:
                assert getattr(error.orig, 'sqlstate', None) == '55P03'
                blocked = True
        finally:
            release.set()
        response = future.result(timeout=30)
    assert blocked, f'{change} change committed while the drawing was reviewed'
    assert response.status_code == 200, response.text
    with DB() as db:
        material = db.get(Material, mid)
        assert material.visual_observations == observations
        assert 'Balken' not in learning_source(db, material)['content']
        assert len(list(db.scalars(select(VisualObservationReview).where(
            VisualObservationReview.material_id == mid)))) == 1


def test_visual_review_account_lock_returns_without_waiting(api, household):
    from concurrent.futures import ThreadPoolExecutor

    from fastapi.testclient import TestClient
    from schulpilot.db import Session, User, engine
    from schulpilot.main import app
    from schulpilot.security import digest as token_digest
    from schulpilot.source_lineage import digest
    from schulpilot.source_lineage_models import VisualObservationReview
    from sqlalchemy import update

    if engine.dialect.name != 'postgresql':
        pytest.skip('Requires independent PostgreSQL row locks')
    _, child = household
    observations = [obs('Ein künstlicher Balken')]
    with DB.begin() as db:
        material = Material(child_id=child['id'], title='Künstliche Zeichnung', content='Übung',
                            status='review', image_digest='a' * 64, visual_observations=observations)
        db.add(material)
        db.flush()
        mid, revision = material.id, material.revision
        user_id = db.scalar(select(Session.user_id).where(Session.token_hash ==
            token_digest(api.headers['Authorization'][7:])))
    body = {'revision': revision, 'image_digest': 'a' * 64, 'observations_digest': digest(observations),
            'review_version': 0, 'decision': 'confirmed', 'observation': observations[0]}
    headers = dict(api.headers)

    def review():
        with TestClient(app, headers=headers) as client:
            return client.put(f'/api/materials/{mid}/visual-observations/0/review', json=body)

    with ThreadPoolExecutor(max_workers=1) as pool:
        with DB.begin() as blocker:
            blocker.execute(update(User).where(User.id == user_id).values(disabled=User.disabled))
            response = pool.submit(review).result(timeout=15)
            assert response.status_code == 409, response.text
    with DB() as db:
        assert not db.scalars(select(VisualObservationReview).where(
            VisualObservationReview.material_id == mid)).all()


def test_parallel_visual_corrections_have_one_revision_winner(api, household):
    import threading
    from concurrent.futures import ThreadPoolExecutor

    from fastapi.testclient import TestClient
    from schulpilot.db import engine
    from schulpilot.main import app
    from schulpilot.source_lineage import digest
    from schulpilot.source_lineage_models import VisualObservationReview

    if engine.dialect.name != 'postgresql':
        pytest.skip('Requires independent PostgreSQL row locks')
    _, child = household
    observations = [obs('Künstliche unbeschriftete Felder')]
    with DB.begin() as db:
        material = Material(child_id=child['id'], title='Künstliche Zeichnung', content='Übung',
                            status='review', image_digest='a' * 64, visual_observations=observations)
        db.add(material)
        db.flush()
        mid, revision = material.id, material.revision
    headers = dict(api.headers)
    barrier = threading.Barrier(2)

    def submit(description):
        body = {'revision': revision, 'image_digest': 'a' * 64, 'observations_digest': digest(observations),
                'review_version': 0, 'decision': 'corrected', 'observation': obs(description)}
        with TestClient(app, headers=headers) as client:
            barrier.wait(timeout=15)
            return client.put(f'/api/materials/{mid}/visual-observations/0/review', json=body)

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(submit, ['Drei blaue Felder', 'Vier blaue Felder']))
    assert sorted(response.status_code for response in results) == [200, 409]
    with DB() as db:
        reviews = list(db.scalars(select(VisualObservationReview).where(VisualObservationReview.material_id == mid)))
        assert len(reviews) == 1 and reviews[0].version == 1
        assert reviews[0].observation['description'] in ('Drei blaue Felder', 'Vier blaue Felder')


def test_snapshot_projection_export_and_delete(api, household):
    _, child = household
    with DB.begin() as db:
        material = Material(child_id=child['id'], title='Test', content='Wörtlicher Text', confirmed=True,
                            visual_observations=[obs('Zwei blaue Felder')])
        db.add(material)
        db.flush()
        mid = material.id
        snapshot = save_snapshot(db, material, 'test')
        assert snapshot.snapshot['visual_observations'] == [obs('Zwei blaue Felder')]
        assert 'Zwei blaue Felder' not in learning_source(db, material)['content']
        exported = export_child(db, db.get(Child, child['id']))
        assert next(row for row in exported['materials'] if row['id'] == mid)['visual_observations'] == [obs('Zwei blaue Felder')]
    response = api.get('/api/materials/' + mid)
    assert response.status_code == 200
    assert response.json()['visual_observations_status'] == 'unverified'
    assert response.json()['visual_observations'] == [obs('Zwei blaue Felder')]
    with DB.begin() as db:
        db.delete(db.get(Material, mid))
    with DB() as db:
        assert not db.scalars(select(SourceRevision).where(SourceRevision.material_id == mid)).all()


def test_contradictory_readings_remain_separate_and_bounded():
    first = obs('Zwei Felder sind blau')
    second = obs('Drei Felder sind blau')
    snapshot = SimpleNamespace(snapshot={'source_blocks': [], 'visual_observations': [first]})
    data = {'source_blocks': [], 'content': '', 'legibility': 'readable', 'uncertainties': [],
            'visual_observations': [second]}
    merged = _protected_readings(data, snapshot)
    assert merged['visual_observations'] == [first, second]
    assert merged['content'] == ''
    snapshot.snapshot['visual_observations'] = [obs(str(n)) for n in range(20)]
    assert len(_protected_readings(data, snapshot)["visual_observations"]) == 20


def test_historical_snapshot_without_visual_field_can_be_checked():
    old = SimpleNamespace(snapshot={'subject': 'Mathematik', 'topic': 'Brüche', 'content': 'Text',
        'source_blocks': [], 'uncertainties': [], 'homework': [], 'legibility': 'readable'})
    assert request(old)['transcription_check']['first_reading'].get('visual_observations', []) == []


def test_empty_field_does_not_change_legacy_source_snapshot_digest(api, household):
    _, child = household
    with DB.begin() as db:
        material = Material(child_id=child['id'], title='Altseite', content='Text', confirmed=True)
        db.add(material)
        db.flush()
        original = source_snapshot(material)
        assert 'visual_observations' not in original
        saved = save_snapshot(db, material, 'legacy')
        material.visual_observations = []
        assert source_snapshot(material) == original
        assert save_snapshot(db, material, 'legacy').id == saved.id


def test_journal_replay_erases_visual_observation_and_snapshot(api, household):
    from schulpilot.erasure import reconcile

    _, child = household
    with DB.begin() as db:
        material = Material(child_id=child['id'], title='Wiederherstellung', content='Text', confirmed=True,
                            visual_observations=[obs('Privater Bildbefund')])
        db.add(material)
        db.flush()
        mid = material.id
        save_snapshot(db, material, 'test')
    with DB.begin() as db:
        reconcile(db, [{'scope': 'material', 'target': mid}])
        assert db.get(Material, mid) is None
        assert not db.scalars(select(SourceRevision).where(SourceRevision.material_id == mid)).all()


def test_visual_observation_cannot_be_read_by_other_family(api, household, mailbox):
    from conftest import register

    _, child = household
    with DB.begin() as db:
        material = Material(child_id=child['id'], title='Privat', content='Text',
                            visual_observations=[obs('Privater Bildbefund')])
        db.add(material)
        db.flush()
        mid = material.id
    register(api, mailbox, email='other-family@example.org')
    response = api.get('/api/materials/' + mid)
    assert response.status_code in (403, 404)
    assert 'Privater Bildbefund' not in response.text


def test_explicit_review_is_separate_revision_bound_exported_and_deleted(api, household):
    from schulpilot.source_lineage import digest
    from schulpilot.source_lineage_models import VisualObservationReview

    _, child = household
    observations = [obs('Zwei blaue Felder'), obs('Drei graue Felder')]
    with DB.begin() as db:
        material = Material(child_id=child['id'], title='Test', content='Wortlaut', confirmed=True,
            status='confirmed', image_digest='a' * 64, visual_observations=observations)
        db.add(material)
        db.flush()
        mid = material.id
        snapshot = source_snapshot(material)
        revision = material.revision
    path = f'/api/materials/{mid}/visual-observations/0/review'
    body = {'revision': revision, 'image_digest': 'a' * 64, 'observations_digest': digest(observations),
            'review_version': 0, 'decision': 'corrected', 'observation': obs('Ein blaues Feld')}
    shifted = obs('Ein blaues Feld') | {'image_region': {'left': 10, 'top': 10, 'right': 30, 'bottom': 30}}
    assert api.put(path, json={**body, 'observation': shifted}).status_code == 422
    response = api.put(path, json=body)
    assert response.status_code == 200, response.text
    review = response.json()['visual_observation_reviews']
    assert len(review) == 1 and review[0]['index'] == 0 and review[0]['review_version'] == 1
    assert response.json()['visual_observations'] == observations
    assert api.put(path, json=body).status_code == 200  # lost-response retry
    assert api.put(path, json={**body, 'observation': obs('Andere Angabe')}).status_code == 409
    assert api.put(path, json={**body, 'observations_digest': 'f' * 64}).status_code == 409
    second = api.put(path, json={**body, 'review_version': 1, 'observation': obs('Jetzt zwei Felder')})
    assert second.status_code == 200 and second.json()['visual_observation_reviews'][0]['review_version'] == 2
    with DB() as db:
        material = db.get(Material, mid)
        assert material.revision == revision and source_snapshot(material) == snapshot
        assert 'Ein blaues Feld' not in learning_source(db, material)['content']
        exported = export_child(db, db.get(Child, child['id']))
        assert len(exported['visual_observation_reviews']) == 2
    with DB.begin() as db:
        db.delete(db.get(Material, mid))
    with DB() as db:
        assert not db.scalars(select(VisualObservationReview).where(VisualObservationReview.material_id == mid)).all()


def test_child_cannot_review_visual_observation(api, household):
    from schulpilot.source_lineage import digest
    from schulpilot.source_lineage_models import VisualObservationReview

    _, child = household
    observations = [obs('Künstlicher Bildbefund')]
    with DB.begin() as db:
        material = Material(child_id=child['id'], title='Test', content='Text', status='review',
                            image_digest='a' * 64, visual_observations=observations)
        db.add(material)
        db.flush()
        mid, revision = material.id, material.revision
    login = api.post('/api/auth/login', json={'username': 'test-child', 'password': 'secure-child-pass-123'})
    assert login.status_code == 200
    api.headers['Authorization'] = 'Bearer ' + login.json()['token']
    api.headers['X-Schulpilot-Account'] = login.json()['user']['id']
    body = {'revision': revision, 'image_digest': 'a' * 64, 'observations_digest': digest(observations),
            'review_version': 0, 'decision': 'confirmed', 'observation': observations[0]}
    assert api.put(f'/api/materials/{mid}/visual-observations/0/review', json=body).status_code == 403
    with DB() as db:
        assert not db.scalars(select(VisualObservationReview).where(VisualObservationReview.material_id == mid)).all()


def test_revoked_session_after_wait_cannot_write_review(api, household, monkeypatch):
    from schulpilot import materials
    from schulpilot.source_lineage import digest
    from schulpilot.source_lineage_models import VisualObservationReview

    _, child = household
    observations = [obs('Ein Balken')]
    with DB.begin() as db:
        material = Material(child_id=child['id'], title='Test', content='Text', status='review',
                            image_digest='a' * 64, visual_observations=observations)
        db.add(material)
        db.flush()
        mid, revision = material.id, material.revision
    original = materials.get_material

    def revoke_while_waiting(db, principal, material_id, write=False):
        result = original(db, principal, material_id, write=write)
        principal.session.revoked = True
        db.flush()
        return result

    monkeypatch.setattr(materials, 'get_material', revoke_while_waiting)
    body = {'revision': revision, 'image_digest': 'a' * 64, 'observations_digest': digest(observations),
            'review_version': 0, 'decision': 'confirmed', 'observation': observations[0]}
    response = api.put(f'/api/materials/{mid}/visual-observations/0/review', json=body)
    assert response.status_code == 401
    with DB() as db:
        assert not db.scalars(select(VisualObservationReview).where(VisualObservationReview.material_id == mid)).all()


def test_signed_material_journal_replay_removes_snapshot_and_all_visual_reviews(api, household):
    from schulpilot.config import settings
    from schulpilot.erasure import signed, verify
    from schulpilot.source_lineage import digest
    from schulpilot.source_lineage_models import VisualObservationReview
    from test_vocabulary_erasure_restore import restore, snapshot

    _, child = household
    observation = obs('Künstlicher Balken')
    with DB.begin() as db:
        material = Material(child_id=child['id'], title='Künstlich', content='Text', status='review',
                            image_digest='a' * 64, visual_observations=[observation])
        db.add(material)
        db.flush()
        mid = material.id
        snapshot_id = save_snapshot(db, material, 'extraction').id
        db.add(VisualObservationReview(material_id=mid, child_id=child['id'], source_revision=material.revision,
            image_digest=material.image_digest, observations_digest=digest([observation]), observation_index=0,
            version=1, decision='confirmed', observation=observation))
        db.flush()
        assert len(export_child(db, db.get(Child, child['id']))['visual_observation_reviews']) == 1
    backup = snapshot()
    record = {'id': 'f' * 32, 'scope': 'material', 'target': mid}
    verified = verify(signed(record, settings.master_key), settings.master_key)

    def check(db):
        assert db.get(Material, mid) is None
        assert db.get(SourceRevision, snapshot_id) is None
        assert not db.scalars(select(VisualObservationReview).where(VisualObservationReview.material_id == mid)).all()

    restore(backup, [verified], check)


def test_ocr_observation_without_region_can_be_confirmed(api, household):
    from schulpilot.extraction import TranscriptionOutput
    from schulpilot.source_lineage import digest

    _, child = household
    extracted = TranscriptionOutput.model_validate({
        'blocks': [{'kind': 'paragraph', 'text': 'Wortlaut'}], 'legibility': 'readable',
        'subject': 'Mathematik', 'topic': 'Bild', 'uncertainties': [], 'homework': [],
        'visual_observations': [{'description': 'Blauer Balken', 'image_region': None, 'uncertainty': ''}],
    }).as_material()
    observations = extracted['visual_observations']
    assert 'image_region' not in observations[0]
    with DB.begin() as db:
        material = Material(child_id=child['id'], title='Test', content=extracted['content'], status='review',
                            image_digest='a' * 64, visual_observations=observations)
        db.add(material)
        db.flush()
        mid, revision = material.id, material.revision
    body = {'revision': revision, 'image_digest': 'a' * 64, 'observations_digest': digest(observations),
            'review_version': 0, 'decision': 'confirmed',
            'observation': {'description': 'Blauer Balken', 'image_region': None, 'uncertainty': ''}}
    response = api.put(f'/api/materials/{mid}/visual-observations/0/review', json=body)
    assert response.status_code == 200, response.text
    assert response.json()['visual_observation_reviews'][0]['decision'] == 'confirmed'
