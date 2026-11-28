"""Probe whether removed membership leaks previously stored position metadata."""
import io
import json
import zipfile

from conftest import HEADERS, create_child, register
from fastapi.testclient import TestClient
from schulpilot.db import DB, Child, LearningUnit, Membership, now
from schulpilot.main import app
from schulpilot.visual_reference_models import UnitVisualPosition
from test_visual_positions import value
from test_visual_positions import visual as visual


def test_revoked_parent_family_export_does_not_include_old_other_family_position(api, visual, household, mailbox):
    owner, _ = household
    uid, _, _ = visual
    family_id = owner['families'][0]['id']
    body = value(api, uid)
    with TestClient(app, headers=HEADERS) as reader:
        other = register(reader, mailbox, 'synthetic-old-position@example.org')
        own_family_id = other['families'][0]['id']
        with DB.begin() as db:
            member = Membership(user_id=other['id'], family_id=family_id, permission='view')
            db.add(member)
            db.flush()
            member_id = member.id
        reader.headers['X-Schulpilot-Account'] = other['id']
        assert reader.put(f'/api/units/{uid}/visual-position', json=body).status_code == 200
        while_member = reader.get(f'/api/families/{family_id}/export')
        assert while_member.status_code == 200
        with zipfile.ZipFile(io.BytesIO(while_member.content)) as archive:
            assert [row['unit_id'] for row in json.loads(archive.read('family.json'))['visual_positions']] == [uid]
        own_while_member = reader.get(f'/api/families/{own_family_id}/export')
        assert own_while_member.status_code == 200
        with zipfile.ZipFile(io.BytesIO(own_while_member.content)) as archive:
            assert not json.loads(archive.read('family.json'))['visual_positions']
        assert api.delete(f'/api/families/{family_id}/members/{member_id}').status_code == 200
        login = reader.post('/api/auth/login', json={
            'username': 'synthetic-old-position@example.org', 'password': 'secure-parent-pass-123'})
        assert login.status_code == 200
        reader.headers['Authorization'] = 'Bearer ' + login.json()['token']
        assert reader.get(f'/api/units/{uid}').status_code == 404
        response = reader.get(f'/api/families/{own_family_id}/export')
        assert response.status_code == 200, response.text
        with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
            exported = json.loads(archive.read('family.json'))
        assert all(row['unit_id'] != uid for row in exported['visual_positions'])
        # A new membership never reactivates the previous membership's state.
        with DB.begin() as db:
            db.add(Membership(user_id=other['id'], family_id=family_id, permission='view'))
        position = reader.get(f'/api/units/{uid}/visual-position').json()
        assert position['revision'] == 0 and position['position'] is None
        target = reader.get(f'/api/families/{family_id}/export')
        assert target.status_code == 200
        with zipfile.ZipFile(io.BytesIO(target.content)) as archive:
            assert all(row['unit_id'] != uid for row in json.loads(archive.read('family.json'))['visual_positions'])
        new = reader.put(f'/api/units/{uid}/visual-position', json=body)
        assert new.status_code == 200 and new.json()['revision'] == 1


def test_child_export_rejects_position_of_another_child_even_if_user_id_matches(api, visual, household):
    owner, child = household
    uid, _, _ = visual
    sibling = create_child(api, owner, 'synthetic-position-sibling')
    with DB.begin() as db:
        other_unit = LearningUnit(child_id=sibling['id'], subject='Mathematik', topic='Synthetisch',
            explanation='Synthetisch', questions=[], status='paused', provider='synthetic')
        db.add(other_unit)
        db.flush()
        user_id = db.get(Child, child['id']).user_id
        for unit_id in (uid, other_unit.id):
            db.add(UnitVisualPosition(unit_id=unit_id, user_id=user_id, source_signature='a' * 64,
                                      revision=1, position={'synthetic': True}, updated=int(now())))
        foreign_unit = other_unit.id
    response = api.get(f'/api/children/{child["id"]}/export?include_photos=false')
    assert response.status_code == 200
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        positions = json.loads(archive.read('child.json'))['visual_positions']
    assert [row['unit_id'] for row in positions] == [uid]
    assert foreign_unit not in json.dumps(positions)


def test_legacy_parent_position_stays_hidden_until_explicit_new_save(api, visual, household):
    owner, _ = household
    uid, _, _ = visual
    request = value(api, uid)
    with DB.begin() as db:
        db.add(UnitVisualPosition(unit_id=uid, user_id=owner['id'], membership_id=None,
            source_signature=request['source_signature'], revision=9, position=request['position'], updated=int(now())))
    old = api.get(f'/api/units/{uid}/visual-position').json()
    assert old['position'] is None and old['revision'] == 0
    family_export = api.get(f'/api/families/{owner["families"][0]["id"]}/export')
    with zipfile.ZipFile(io.BytesIO(family_export.content)) as archive:
        assert not json.loads(archive.read('family.json'))['visual_positions']
    saved = api.put(f'/api/units/{uid}/visual-position', json=request)
    assert saved.status_code == 200 and saved.json()['revision'] == 1


def test_legacy_child_position_remains_visible_for_its_child(api, visual, household):
    uid, _, _ = visual
    old = value(api, uid)
    login = api.post('/api/auth/login', json={'username': 'test-child', 'password': 'secure-child-pass-123'})
    assert login.status_code == 200
    actor = login.json()['user']['id']
    api.headers['Authorization'] = 'Bearer ' + login.json()['token']
    api.headers['X-Schulpilot-Account'] = actor
    assert api.post(f'/api/units/{uid}/explanation').status_code == 200
    with DB.begin() as db:
        db.add(UnitVisualPosition(unit_id=uid, user_id=actor, membership_id=None,
            source_signature=old['source_signature'], revision=3, position=old['position'], updated=int(now())))
    result = api.get(f'/api/units/{uid}/visual-position')
    assert result.status_code == 200 and result.json()['revision'] == 3
    assert result.json()['position'] == old['position']


def test_restore_membership_erasure_does_not_reactivate_position_after_reinvite(api, visual, household, mailbox):
    from schulpilot.erasure import reconcile

    owner, _ = household
    uid, _, _ = visual
    family_id = owner['families'][0]['id']
    body = value(api, uid)
    with TestClient(app, headers=HEADERS) as reader:
        other = register(reader, mailbox, 'synthetic-restored-position@example.org')
        reader.headers['X-Schulpilot-Account'] = other['id']
        with DB.begin() as db:
            member = Membership(user_id=other['id'], family_id=family_id, permission='view')
            db.add(member)
            db.flush()
            member_id = member.id
        assert reader.put(f'/api/units/{uid}/visual-position', json=body).status_code == 200
        with DB.begin() as db:
            reconcile(db, [{'scope': 'membership', 'target': member_id}])
        with DB.begin() as db:
            assert db.get(UnitVisualPosition, (uid, other['id'])).membership_id is None
            db.add(Membership(user_id=other['id'], family_id=family_id, permission='view'))
        result = reader.get(f'/api/units/{uid}/visual-position')
        assert result.status_code == 200
        assert result.json()['position'] is None and result.json()['revision'] == 0
