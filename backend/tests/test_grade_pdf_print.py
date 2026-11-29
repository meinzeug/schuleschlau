"""Synthetic per-term Fuxnoten print layouts, never real pupil data."""

import io

import pytest
from pdf_fixture import pdf as old_pdf
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject
from schulpilot.db import DB, SchoolGrade, Usage
from schulpilot.grade_pdf import isolated_extract
from sqlalchemy import func, select
from test_grade_pdf_imports import confirm, today_year, upload
from test_grades import mark


def print_pdf(year, *, term=1, empty_second=True, duplicate=False, malformed=None, extra=False, changed=False,
              swapped=False, more_columns=False):
    writer = PdfWriter()
    for page_index in range(2 if empty_second or duplicate else 1):
        page = writer.add_blank_page(width=900, height=640)
        page[NameObject('/Resources')] = DictionaryObject({NameObject('/Font'): DictionaryObject({
            NameObject('/F1'): DictionaryObject({NameObject('/Type'): NameObject('/Font'),
                NameObject('/Subtype'): NameObject('/Type1'), NameObject('/BaseFont'): NameObject('/Helvetica'),
                NameObject('/Encoding'): NameObject('/WinAnsiEncoding')})})})
        commands = []
        def text(value, x, y):
            encoded = value.encode('cp1252').hex()
            commands.append(f'BT /F1 10 Tf 1 0 0 1 {x} {y} Tm <{encoded}> Tj ET')
        current_year = year + (1 if malformed == 'other_year' and page_index else 0)
        current_term = (2 if term == 1 else 1) if page_index and empty_second else term
        if malformed == 'conflicting_empty':
            current_term = term
        text(f'Beispiel | Noten | {current_term}. Halbjahr | Datum', 30, 590)
        text(f'Schuljahr {current_year}/{(current_year + 1) % 100:02d}', 730, 575)
        text('Unterrichtseinheit', 30, 500)
        subjects = ('Mathematik', 'Mathematik') if malformed == 'duplicate_subject' else ('Mathematik', 'Englisch')
        for i, subject in enumerate(subjects):
            text(subject, 30, 475 - 14 * i)
        if page_index and empty_second:
            text('unbekannte Fortsetzung' if malformed == 'unknown_empty' else 'keine Noten vorhanden.', 132, 468)
        else:
            text('Kl', 120, 500)
            text('sonstige Leistungen', 200, 500)
            other_count = 8 if more_columns else 7
            columns = [110] + [154 + 22 * i for i in range(other_count)]
            labels = ['1'] + [str(i) for i in range(1, other_count + 1)]
            for idx, (label, x) in enumerate(zip(labels, columns, strict=True)):
                text('8' if malformed == 'bad_heading' and idx == 7 else label,
                     x + (8 if malformed == 'shifted_column' and idx == 4 else 0), 487)
            text('3' if swapped else ('5' if changed else '4'), columns[1], 475)
            text('4' if swapped else '3', columns[2], 475)
            if extra:
                # Same value as another slot: position, not numeric value,
                # identifies an individual piece of work.
                text('4', columns[3], 475)
            if not (page_index and malformed == 'partial_repeat'):
                text('2' if not (page_index and malformed == 'conflicting_repeat') else '5', columns[0], 461)
            if malformed == 'duplicate_field':
                text('4', columns[1], 475)
            # Plausible grade values in both averages must never be imported.
            text('2,5', 132, 461)
            if more_columns:
                text('2', columns[-1], 461)
            text('3,5', columns[-1] + 22, 475)
            if malformed == 'unassigned_value':
                text('5', columns[3], 454)
            if malformed == 'unassigned_above':
                text('5', columns[3], 480)
        stream = DecodedStreamObject()
        stream.set_data('\n'.join(commands).encode())
        page[NameObject('/Contents')] = writer._add_object(stream)
    result = io.BytesIO()
    writer.write(result)
    return result.getvalue()


def test_print_format_skips_averages_and_empty_other_term():
    result = isolated_extract(print_pdf(2026))
    assert result == {'school_year_start': 2026, 'entries': [
        {'subject': 'Mathematik', 'semester': 1, 'kind': 'other', 'slot': 1, 'value': '4'},
        {'subject': 'Mathematik', 'semester': 1, 'kind': 'other', 'slot': 2, 'value': '3'},
        {'subject': 'Englisch', 'semester': 1, 'kind': 'classwork', 'slot': 1, 'value': '2'}]}


def test_repeated_identical_page_does_not_duplicate_positions():
    assert isolated_extract(print_pdf(2026, empty_second=False, duplicate=True)) == isolated_extract(
        print_pdf(2026, empty_second=False))


def test_later_additional_numbered_column_is_recognized_as_its_own_slot():
    rows = isolated_extract(print_pdf(2026, more_columns=True))['entries']
    assert {'subject': 'Englisch', 'semester': 1, 'kind': 'other', 'slot': 8, 'value': '2'} in rows
    assert len(rows) == 4


@pytest.mark.parametrize('malformed', ['bad_heading', 'shifted_column', 'unassigned_value', 'unassigned_above', 'duplicate_field',
                                        'unknown_empty', 'other_year', 'duplicate_subject', 'partial_repeat', 'conflicting_empty',
                                        'conflicting_repeat'])
def test_ambiguous_print_layout_is_rejected_without_partial_import(malformed):
    duplicate = malformed in ('conflicting_repeat', 'partial_repeat')
    with pytest.raises(ValueError):
        isolated_extract(print_pdf(2026, empty_second=not duplicate, duplicate=duplicate, malformed=malformed))


def test_old_and_print_layout_share_confirmed_source_positions(api, household):
    _, child = household
    year = today_year(child['id'])
    old = old_pdf(year, [('Mathematik', 1, 'other', 1, '4'), ('Mathematik', 1, 'other', 2, '3'),
                         ('Englisch', 1, 'classwork', 1, '2')])
    preview = upload(api, child, raw=old, key='synthetic-old-grid-key').json()
    assert confirm(api, child, preview).status_code == 200
    new = upload(api, child, raw=print_pdf(year), key='synthetic-new-print-key')
    assert new.status_code == 201, new.text
    assert new.json()['counts']['existing'] == 3 and new.json()['counts']['new'] == 0
    assert upload(api, child, raw=print_pdf(year), key='synthetic-new-print-key').json()['id'] == new.json()['id']
    with DB() as db:
        assert db.scalar(select(func.count()).select_from(SchoolGrade)) == 3
        assert db.scalar(select(func.count()).select_from(Usage)) == 0


def test_new_print_reimport_only_offers_new_slot_and_flags_changed_value(api, household):
    _, child = household
    year = today_year(child['id'])
    first = upload(api, child, raw=print_pdf(year), key='synthetic-first-print-key').json()
    assert confirm(api, child, first).status_code == 200
    repeated = upload(api, child, raw=print_pdf(year, extra=True), key='synthetic-next-print-key')
    assert repeated.status_code == 201, repeated.text
    preview = repeated.json()
    assert preview['counts']['existing'] == 3 and preview['counts']['new'] == 1
    assert confirm(api, child, preview).status_code == 200
    final = upload(api, child, raw=print_pdf(year, extra=True), key='synthetic-repeat-print-key').json()
    assert final['counts']['existing'] == 4 and final['counts']['new'] == 0
    changed = upload(api, child, raw=print_pdf(year, extra=True, changed=True),
                     key='synthetic-changed-print-key').json()
    assert changed['counts']['existing'] == 3 and changed['counts']['changed'] == 1
    with DB() as db:
        assert db.scalar(select(func.count()).select_from(SchoolGrade)) == 4
        assert db.scalar(select(func.count()).select_from(Usage)) == 0


def test_print_preview_detects_concurrent_manual_grade_and_requires_new_choice(api, household):
    _, child = household
    raw = print_pdf(today_year(child['id']))
    preview = upload(api, child, raw=raw, key='synthetic-print-cas-key').json()
    manual = api.post(f"/api/children/{child['id']}/grades", json=mark(child['id'], value=4, topic=''))
    assert manual.status_code == 201, manual.text
    assert confirm(api, child, preview).status_code == 409
    fresh = api.get(f"/api/children/{child['id']}/grade-imports/{preview['id']}").json()
    assert fresh['counts']['possible_match'] == 1
    with DB() as db:
        assert db.scalar(select(func.count()).select_from(SchoolGrade)) == 1
        assert db.scalar(select(func.count()).select_from(Usage)) == 0


def test_reordered_values_are_presented_as_changes_without_automatic_overwrite(api, household):
    _, child = household
    year = today_year(child['id'])
    first = upload(api, child, raw=print_pdf(year), key='synthetic-order-before-key').json()
    assert confirm(api, child, first).status_code == 200
    changed = upload(api, child, raw=print_pdf(year, swapped=True), key='synthetic-order-after-key').json()
    assert changed['counts']['changed'] == 2 and changed['counts']['existing'] == 1
    assert 'gleiche Werte können nicht sicher unterschieden werden' in changed['notice']
    with DB() as db:
        assert sorted(float(value) for value in db.scalars(select(SchoolGrade.value))) == [2, 3, 4]
