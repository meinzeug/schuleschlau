"""Opt-in synthetic month. Never run this against a deployed API or a real account."""

import json
import os
import secrets
from datetime import datetime, timezone
from pathlib import Path

import pytest
from schulpilot import providers, security
from schulpilot.config import settings
from schulpilot.db import (
    DB,
    Activity,
    Attempt,
    Child,
    Family,
    Job,
    LearningUnit,
    Material,
    PushDelivery,
    SchoolDay,
    Session,
    UnitCoaching,
    UnitSource,
    Usage,
    User,
)
from schulpilot.school_preparation import _advance
from sqlalchemy import select
from sqlalchemy.engine import make_url
from test_material_auto_review import pipeline as pipeline
from test_seven_day_browser import browser_step, local_web
from test_thirty_school_days import (
    CASES,
    image_for,
    install_month_clock,
    install_month_transports,
    run_one,
    school_dates,
)


def records(db, model):
    return list(db.scalars(select(model)))


@pytest.mark.skipif(os.getenv('SYNTHETIC_PHOTO_MONTH') != '1', reason='Requires the isolated browser month runner')
def test_month_of_child_photo_rounds_in_mobile_chrome(pipeline, monkeypatch, tmp_path, request):
    assert settings.environment == 'test' and not os.getenv('TEST_DATABASE_URL')
    assert make_url(settings.database_url).get_backend_name() == 'sqlite'
    assert settings.web_dir and (Path(settings.web_dir) / 'main.dart.js').is_file()
    child = pipeline['child']['id']
    parent = pipeline['parent']['id']
    dates = school_dates()
    clock = {'date': dates[0], 'case': CASES[0]}
    install_month_clock(clock, monkeypatch, request, order_answers=True)
    calls, coaches = install_month_transports(clock, monkeypatch)

    def unexpected(*args, **kwargs):
        pytest.fail('Unexpected provider transport')

    monkeypatch.setattr(providers, 'request_provider', unexpected)
    first, second = secrets.token_hex(12), secrets.token_hex(12)
    with DB.begin() as db:
        profile = db.get(Child, child)
        revision = profile.preferences_revision
        learner = profile.user_id
        for user, value in ((parent, first), (learner, second)):
            db.get(User, user).password_hash = security.password_hash(value)
        # Match the existing artificial month fixture in this disposable database only.
        family = db.get(Family, profile.family_id)
        family.call_limit, family.budget_micros = 500, 50_000_000

    def sessions(db, user):
        return set(db.scalars(select(Session.id).where(Session.user_id == user)))

    receipts = []
    saved_ids = set()
    daily = {}
    followups = {}
    with local_web(monkeypatch) as base:
        assert browser_step(base, tmp_path, child=child, password=first, setup=True) == {'saved': True}
        with DB() as db:
            profile = db.get(Child, child)
            assert profile.preferences_revision == revision + 1
            prefs = profile.preferences
            assert sorted(prefs['weekdays']) == list(range(7))
            assert (prefs['daily_minutes'], prefs['weekly_minutes'], prefs['session_minutes']) == (5, 35, 5)
            assert not prefs['reminders'] and not prefs['push_consent']
            adult = sessions(db, parent)
            initial = sessions(db, learner)
        for number, day in enumerate(dates, 1):
            print(f'Photo day {number:02} of 30', flush=True)
            clock['date'], clock['case'] = day, CASES[(number - 1) % 2]
            (tmp_path / 'artificial-day.jpg').write_bytes(image_for(number, clock['case']))
            stage = browser_step(base, tmp_path, child=child, password=second, offset=number, photoDay='upload')
            # The entire first Chrome process has exited. No polling can advance the worker.
            with DB() as db:
                assert db.get(SchoolDay, stage['day']).school_date == day.isoformat()
                assert db.get(Material, stage['page']).school_day_id == stage['day']
                assert db.get(Job, stage['first']).status == 'queued'
                assert len(records(db, Job)) == (number - 1) * 4 + 1
            jobs = [run_one(), run_one(), run_one()]
            assert jobs[0] == stage['first']
            with DB.begin() as db:
                _advance(db, db.get(SchoolDay, stage['day']))
            hint, uncertain = number % 2 == 0, number % 5 == 0
            with DB() as db:
                page = db.get(Material, stage['page'])
                assert page.subject == clock['case']['subject']
                parts = len(db.get(SchoolDay, stage['day']).preparation['package_plan']['parts'])
                assert parts == 1
                unit = db.scalars(select(LearningUnit).where(LearningUnit.school_day_id == stage['day'])).one()
                assert unit.status == 'not_started' and unit.active_seconds == 0 and page.confirmed
                assert db.get(UnitSource, (unit.id, page.id)).revision == page.revision
                assert len(unit.questions) == 2 and all(q['type'] == 'short' for q in unit.questions)
                questions = [{k: q[k] for k in ('id', 'answer')} for q in unit.questions]
                if uncertain:
                    questions[1]['answer'] = 'Das weiß ich noch nicht.'
                unit_id, page_revision = unit.id, page.revision
            solved = browser_step(base, tmp_path, child=child, password=second, offset=number, photoDay='solve',
                                  day=stage['day'], unit=unit_id, questions=questions, hint=hint, uncertain=uncertain)
            jobs.append(run_one())
            with DB() as db:
                assert db.get(Child, child).preferences_revision == revision + 1
                assert sessions(db, parent) == adult and len(sessions(db, learner) - initial) == number * 2
                assert not records(db, PushDelivery)
                daily[stage['day']] = unit_id
                assert len(records(db, SchoolDay)) == len(records(db, Material)) == len(daily) == number
                rounds = records(db, LearningUnit)
                assert {r.school_day_id: r.id for r in rounds if r.followup_of is None} == daily
                for extra in (r for r in rounds if r.followup_of is not None):
                    assert extra.followup_of in daily.values() and extra.round_kind == 'repair'
                    assert extra.status == 'not_started' and extra.active_seconds == 0
                    assert db.get(UnitCoaching, extra.followup_of).next_unit_id == extra.id
                    assert followups.setdefault(extra.followup_of, extra.id) == extra.id
                assert {r.id for r in rounds} == set(daily.values()) | set(followups.values())
                assert len({m.image_digest for m in records(db, Material)}) == number
                assert len(records(db, Job)) == len(records(db, Usage)) == 4 * number
                assert {r.id for r in rounds if r.status == 'completed'} == set(daily.values())
                assert db.get(UnitSource, (unit_id, stage['page'])).revision == page_revision
                a, b = [db.get(Attempt, ident) for ident in solved['attempts']]
                assert a.unit_id == b.unit_id == unit_id and a.question_id != b.question_id
                assert a.assisted == hint and a.outcome == 'correct'
                assert all(datetime.fromtimestamp(row.created, timezone.utc).date() == day for row in (a, b))
                assert b.outcome == ('uncertain' if uncertain else 'correct')
                saved_ids.update(solved['attempts'])
                rows = records(db, Attempt)
                assert {row.id for row in rows} == saved_ids and len(saved_ids) == 2 * number
                assert len({row.request_key for row in rows if row.request_key}) == len(saved_ids)
                for marker in ('feedback_pending', 'feedback_seen'):
                    marks = db.scalars(select(Activity).where(Activity.kind == marker))
                    assert sorted(m.detail['attempt_id'] for m in marks) == sorted(saved_ids)
                details = []
                for identifier, kind in zip(jobs, ('extract', 'extract', 'package', 'coach'), strict=True):
                    job = db.get(Job, identifier)
                    usage = db.scalars(select(Usage).where(Usage.job_id == identifier)).one()
                    assert job.status == usage.status == 'completed' and job.kind == kind and job.attempts == 1
                    assert not job.error_code
                    assert all(datetime.fromtimestamp(row.created, timezone.utc).date() == day for row in (job, usage))
                    assert (usage.cost_micros is None) == (kind == 'coach' and number == 7)
                    details.append([kind, usage.cost_micros, usage.cost_source])
                receipts.append({'day': day.isoformat(), 'subject': clock['case']['subject'], 'jobs': details,
                                 'revision': page_revision, 'planned_parts': parts, 'first_assisted': a.assisted,
                                 'second_outcome': b.outcome, 'followup': unit_id in followups})
    assert calls == ['extract', 'extract', 'package'] * 30 and coaches == ['coach'] * 30
    assert len(receipts) == len(dates) == 30
    (tmp_path / 'browser-month.json').write_text(json.dumps(receipts))
