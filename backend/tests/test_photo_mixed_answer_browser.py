"""Opt-in mobile entry and feedback for the actual source-bound mixed exercise."""
import os

import pytest
from test_photo_local_browser import _exercise_browser_upload


@pytest.mark.skipif(os.getenv('PHOTO_BROWSER_MIXED_SOLVE') != '1', reason='Requires isolated mixed-number answer opt-in')
def test_browser_mixed_notation_value_feedback_and_saved_graphic(api, household, monkeypatch, tmp_path):
    _exercise_browser_upload(household, monkeypatch, tmp_path, ['brueche-gemischt.jpg'],
                             prepare=True, process_photo=True, parent_api=api, solve_mixed=True)
