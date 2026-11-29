"""Local Fuxnoten grid reader. No OCR, network, PDF execution or personal headers."""

import io
import re
from decimal import Decimal

from pypdf import PdfReader


class GradePDFError(ValueError):
    """Only our fixed messages may leave the isolated reader."""


def extract(raw):
    reader = PdfReader(io.BytesIO(raw), strict=True)
    if reader.is_encrypted or not 1 <= len(reader.pages) <= 6:
        raise GradePDFError("Bitte eine unverschlüsselte Fuxnoten-Notenübersicht verwenden.")
    # The modern print view has a per-page term heading and a different grid.
    # Never apply its coordinates to the older two-term export.
    pages = [page.extract_text() for page in reader.pages]
    if any(len(text) > 180000 for text in pages):
        raise GradePDFError("Diese PDF enthält keine unterstützte Fuxnoten-Tabelle.")
    is_print = [bool(re.search(r"\bNoten\s*\|\s*[12]\s*\.\s*Halbjahr\b", text, re.I)) for text in pages]
    if any(is_print):
        if not all(is_print):
            raise GradePDFError("Die Seiten gehören nicht eindeutig zu einer Notenübersicht.")
        return _extract_print(reader, pages)
    return _extract_grid(reader)


def _extract_grid(reader):
    result, years = [], set()
    for page in reader.pages:
        fragments = []

        def visit(text, cm, tm, font, size):
            text = text.strip()
            if text:
                fragments.append((text, tm[4] * cm[0] + tm[5] * cm[2] + cm[4], tm[4] * cm[1] + tm[5] * cm[3] + cm[5]))

        text = page.extract_text(visitor_text=visit)
        if len(text) > 180000 or "Schuljahr:" not in text or "Klassenarbeiten" not in text:
            raise GradePDFError("Diese PDF enthält keine unterstützte Fuxnoten-Tabelle.")
        for match in re.finditer(r"Schuljahr:\s*(20\d{2})(?:\s*/\s*((?:20)?\d{2}))?", text):
            start, end = int(match[1]), match[2]
            if end and int(end) not in (start + 1, (start + 1) % 100):
                raise GradePDFError("Das Schuljahr ist nicht eindeutig.")
            years.add(start)
        candidates = [f for f in fragments if f[0] == "15"]
        if not candidates:
            raise GradePDFError("Die Notenspalten wurden nicht sicher erkannt.")
        header_y = max(f[2] for f in candidates)
        header = sorted((f for f in fragments if abs(f[2] - header_y) < 2), key=lambda f: f[1])
        numeric = [f for f in header if re.fullmatch(r"[1-9]|1[0-5]", f[0])]
        expected = [str(n) for _ in range(2) for group in (range(1, 3), range(1, 16)) for n in group]
        if [f[0] for f in numeric] != expected:
            raise GradePDFError("Die Spaltenanordnung ist unbekannt. Es wurden keine Noten übernommen.")
        step = min(b[1] - a[1] for a, b in zip(numeric, numeric[1:]))
        tolerance = step * 0.30
        rows = sorted(
            (
                f
                for f in fragments
                if f[2] < header_y - 5 and f[1] < numeric[0][1] - step and f[0] and not f[0][0].isdigit()
            ),
            key=lambda f: -f[2],
        )
        # Footer/header/controls are never subjects. A subject row must be inside
        # the grid and precede the first footer label.
        footer = max((f[2] for f in fragments if "Schuljahr:" in f[0]), default=-1)
        rows = [
            f for f in rows if f[2] > footer + 20 and re.fullmatch(r"[A-Za-zÄÖÜäöüß][A-Za-zÄÖÜäöüß .()/-]{0,79}", f[0])
        ]
        if not rows:
            raise GradePDFError("Keine Fächer erkannt.")
        for value, x, y in fragments:
            if not footer + 20 < y < header_y - 5:
                continue
            if min(abs(f[1] - x) for f in numeric) <= tolerance and not any(abs(f[2] - y) <= 3 for f in rows):
                raise GradePDFError("Eine Notenzeile konnte keinem Fach zugeordnet werden. Bitte die PDF prüfen.")
        for subject, _, y in rows:
            used = set()
            for value, x, cy in fragments:
                if abs(cy - y) > 3:
                    continue
                nearest = min(range(len(numeric)), key=lambda i: abs(numeric[i][1] - x))
                if abs(numeric[nearest][1] - x) > tolerance:
                    continue  # Averages have their own nonnumeric columns.
                if (
                    not re.fullmatch(r"[1-6](?:[,.][0-9]{1,2})?", value)
                    or not 1 <= Decimal(value.replace(",", ".")) <= 6
                ):
                    raise GradePDFError("Ein Notenfeld ist nicht eindeutig. Bitte die Tabelle prüfen.")
                if nearest in used:
                    raise GradePDFError("Mehrere Werte in einem Notenfeld.")
                used.add(nearest)
                half, pos = divmod(nearest, 17)
                result.append(
                    {
                        "subject": subject,
                        "semester": half + 1,
                        "kind": "classwork" if pos < 2 else "other",
                        "slot": pos + 1 if pos < 2 else pos - 1,
                        "value": format(Decimal(value.replace(",", ".")).normalize(), "f"),
                    }
                )
    if len(years) != 1 or len(result) > 1200:
        raise GradePDFError("Schuljahr oder Umfang sind nicht eindeutig.")
    return {"school_year_start": years.pop(), "entries": result}


def _extract_print(reader, texts):
    """Read the fixed per-term print grid, excluding its average columns."""
    entries, term_pages, school_year, previous_subjects = {}, {}, None, None
    for page, text in zip(reader.pages, texts, strict=True):
        years = set(re.findall(r"\bSchuljahr\s*:?\s*(20\d{2})\s*/\s*((?:20)?\d{2})\b", text, re.I))
        terms = set(re.findall(r"\bNoten\s*\|\s*([12])\s*\.\s*Halbjahr\b", text, re.I))
        if len(years) != 1 or len(terms) != 1:
            raise GradePDFError("Schuljahr oder Halbjahr sind nicht eindeutig.")
        year, end = next(iter(years))
        year, term = int(year), int(next(iter(terms)))
        if int(end) not in (year + 1, (year + 1) % 100):
            raise GradePDFError("Das Schuljahr ist nicht eindeutig.")
        if school_year is not None and school_year != year:
            raise GradePDFError("Das Schuljahr stimmt auf den Seiten nicht überein.")
        school_year = year
        fragments = []

        def visit(value, cm, tm, _font, _size):
            value = value.strip()
            if value:
                fragments.append((value, tm[4] * cm[0] + tm[5] * cm[2] + cm[4],
                                  tm[4] * cm[1] + tm[5] * cm[3] + cm[5]))

        page.extract_text(visitor_text=visit)
        headings = [f for f in fragments if f[0].casefold() == "unterrichtseinheit"]
        if len(headings) != 1:
            raise GradePDFError("Die Notentabelle wurde nicht eindeutig erkannt.")
        _, subject_x, heading_y = headings[0]
        groups = sorted((f for f in fragments if abs(f[2] - heading_y) < 2
                         and f[0].casefold() in ("kl", "sonstige leistungen")), key=lambda f: f[1])
        rows = [(value, y) for value, x, y in fragments if abs(x - subject_x) < 2 and y < heading_y - 15
                and re.fullmatch(r"[A-Za-zÄÖÜäöüß][A-Za-zÄÖÜäöüß .()/-]{0,79}", value)]
        rows.sort(key=lambda row: -row[1])
        if (not rows or len({round(y, 1) for _, y in rows}) != len(rows)
                or len({subject.casefold() for subject, _ in rows}) != len(rows)):
            raise GradePDFError("Die Fächer sind nicht eindeutig zugeordnet.")
        # Some print views add a second, otherwise empty page containing the
        # repeated subject list and a literal absence notice. Never ignore a
        # page with an unknown table, value or different list.
        if not groups:
            others = [(value, x, y) for value, x, y in fragments if y < heading_y - 5 and abs(x - subject_x) >= 2]
            if (previous_subjects != [s for s, _ in rows] or len(others) != 1
                    or others[0][0].casefold() != "keine noten vorhanden."):
                raise GradePDFError("Eine Folgeseite enthält eine unbekannte Notentabelle.")
            empty_signature = ([s for s, _ in rows], {})
            if term in term_pages and term_pages[term] != empty_signature:
                raise GradePDFError("Mehrere Seiten desselben Halbjahrs sind nicht eindeutig zugeordnet.")
            term_pages[term] = empty_signature
            continue
        if ([g[0].casefold() for g in groups] != ["kl", "sonstige leistungen"]
                or not subject_x < groups[0][1] < groups[1][1]):
            raise GradePDFError("Die Notengruppen wurden nicht eindeutig erkannt.")
        candidates = [(value, x, y) for value, x, y in fragments
                      if heading_y - 16 < y < heading_y - 7 and re.fullmatch(r"\d+", value)]
        candidates.sort(key=lambda f: f[1])
        if not 3 <= len(candidates) <= 30:
            raise GradePDFError("Die Spaltenanordnung ist unbekannt. Es wurden keine Noten übernommen.")
        columns = [f[1] for f in candidates]
        gaps = [b - a for a, b in zip(columns, columns[1:])]
        step = min(gaps)
        separators = [i + 1 for i, gap in enumerate(gaps) if abs(gap - 2 * step) <= step * .15]
        if (step < 5 or len(separators) != 1
                or any(min(abs(gap - step), abs(gap - 2 * step)) > step * .15 for gap in gaps)):
            raise GradePDFError("Die Spaltenanordnung ist unbekannt. Es wurden keine Noten übernommen.")
        split = separators[0]
        labels = [f[0] for f in candidates]
        if (split > 15 or len(columns) - split > 15
                or labels[:split] != [str(i) for i in range(1, split + 1)]
                or labels[split:] != [str(i) for i in range(1, len(columns) - split + 1)]
                or not columns[0] - step * .3 <= groups[0][1] <= columns[split - 1] + step
                or not columns[split] - step * .3 <= groups[1][1] <= columns[-1] + step):
            raise GradePDFError("Die Spaltenanordnung ist unbekannt. Es wurden keine Noten übernommen.")
        # These two spaces belong to the classwork and other-grade averages.
        # They are never turned into individual performance records.
        averages = (columns[split - 1] + step, columns[-1] + step)
        page_entries = {}
        for value, x, y in fragments:
            if not 30 <= y < heading_y - 16 or x < columns[0] - step * .3:
                continue
            if min(abs(x - avg) for avg in averages) <= step * .3:
                continue
            nearest = min(range(len(columns)), key=lambda i: abs(columns[i] - x))
            if abs(columns[nearest] - x) > step * .3:
                raise GradePDFError("Ein Notenfeld konnte nicht zugeordnet werden.")
            matching = [(subject, row_y) for subject, row_y in rows if abs(y - row_y) <= 3]
            if len(matching) != 1 or not re.fullmatch(r"[1-6](?:[,.][0-9]{1,2})?", value):
                raise GradePDFError("Ein Notenfeld ist nicht eindeutig. Bitte die Tabelle prüfen.")
            number = Decimal(value.replace(",", "."))
            if not 1 <= number <= 6:
                raise GradePDFError("Ein Notenfeld ist nicht eindeutig. Bitte die Tabelle prüfen.")
            subject = matching[0][0]
            kind, slot = ("classwork", nearest + 1) if nearest < split else ("other", nearest - split + 1)
            key = (subject.casefold(), term, kind, slot)
            if key in page_entries:
                raise GradePDFError("Mehrere Werte in einem Notenfeld.")
            entry = {"subject": subject, "semester": term, "kind": kind, "slot": slot,
                     "value": format(number.normalize(), "f")}
            page_entries[key] = entry
        signature = ([s for s, _ in rows], page_entries)
        if term in term_pages and term_pages[term] != signature:
            raise GradePDFError("Mehrere Seiten desselben Halbjahrs sind nicht eindeutig zugeordnet.")
        term_pages[term] = signature
        entries.update(page_entries)
        previous_subjects = [s for s, _ in rows]
    if school_year is None or len(entries) > 1200:
        raise GradePDFError("Schuljahr oder Umfang sind nicht eindeutig.")
    return {"school_year_start": school_year, "entries": list(entries.values())}


def isolated_extract(raw):
    """Bound untrusted PDF decompression in a secret-free child process."""
    import json
    import os
    import subprocess
    import sys
    from pathlib import Path

    if not raw.startswith(b"%PDF-") or not 0 < len(raw) <= 6 * 1024 * 1024:
        raise ValueError("Bitte eine PDF bis 6 MB auswählen.")
    try:
        result = subprocess.run(
            [sys.executable, "-m", "schulpilot.grade_pdf"],
            input=raw,
            capture_output=True,
            timeout=12,
            check=False,
            env={"PATH": os.defpath, "PYTHONPATH": str(Path(__file__).resolve().parents[1])},
        )
        if result.returncode or len(result.stdout) > 1024 * 1024:
            raise ValueError("PDF nicht lesbar.")
        data = json.loads(result.stdout)
        if "error" in data:
            raise ValueError(data["error"])
        return data
    except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError):
        raise ValueError(
            "Die PDF konnte nicht sicher gelesen werden. Bitte erneut als Fuxnoten-PDF exportieren."
        ) from None


if __name__ == "__main__":
    import json
    import logging
    import resource
    import sys

    resource.setrlimit(resource.RLIMIT_AS, (512 * 1024 * 1024, 512 * 1024 * 1024))
    resource.setrlimit(resource.RLIMIT_CPU, (8, 8))
    logging.disable(logging.CRITICAL)
    try:
        parsed = extract(sys.stdin.buffer.read(6 * 1024 * 1024 + 1))
        sys.stdout.write(json.dumps(parsed, ensure_ascii=False))
    except GradePDFError as error:
        sys.stdout.write(json.dumps({"error": str(error)}))
    except Exception:
        sys.stdout.write(json.dumps({"error": "Diese PDF lässt sich nicht als Fuxnoten-Übersicht lesen."}))
