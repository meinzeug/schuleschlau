"""Opt-in real provider tests, only fixed artificial school pages.

Uses the existing isolated six-call/budget test harness; never production DB,
never child material, no automatic provider fallback or retry.
"""
import json
import os

import pytest
from schulpilot.db import DB, Child, Usage
from schulpilot.subject_registry import identity
from sqlalchemy import select
from test_auto_followup_biology_real_ai_optin import artificial_biology_page
from test_auto_followup_real_ai_optin import artificial_page, run_real_followup

pytestmark = pytest.mark.skipif(os.getenv('SCHOOLSCHLAU_ISOLATED_SUBJECT_COUNTS_REAL_AI') != '1',
                                reason='Explicit opt-in required for isolated artificial real-provider test')


@pytest.fixture(autouse=True)
def usage_summary():
    yield
    with DB() as db:
        rows = list(db.scalars(select(Usage)))
        print(json.dumps({"dispatch_usage": [{"model": row.model, "status": row.status,
            "cost_micros_usd": row.cost_micros, "reserved_micros_usd": row.reserved_micros}
            for row in rows]}))


@pytest.mark.parametrize(('subject', 'count', 'photo', 'digest'), [
    ('Mathematik', 5, artificial_page, '8e1a2fd20996e8c9b3ba41f10bf7e6f1067c1659a3be8b045ad3795d74541f43'),
    ('Biologie', 2, artificial_biology_page, '498c8a83a295782a70e399d41fa21e838be3e1e4ad07d9d1518c5ed2dbcd3fc1'),
])
def test_fixed_artificial_subject_round(api, household, subject, count, photo, digest):
    _, child_data = household
    with DB.begin() as db:
        child = db.get(Child, child_data['id'])
        child.subjects = [subject]
        child.preferences = {**child.preferences, 'subject_question_counts': {identity(subject.lower()): count}}

    def check(followup):
        assert len(followup.questions) == count

    run_real_followup(api, household, photo=photo(), expected_sha=digest, subject=subject,
                      assert_followup=check, assert_all=check, require_followup=False)
