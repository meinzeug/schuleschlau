"""Conservative oracle for the specific, visibly artificial mixed-number page."""
import re
import unicodedata

_FRACTION = re.compile(r"\\(?:dfrac|tfrac|frac)\s*\{\s*(\d+)\s*\}\s*\{\s*(\d+)\s*\}")
_WORDS = {"ein": "1", "eins": "1", "eine": "1", "zwei": "2", "drei": "3", "sieben": "7", "neun": "9"}
_EXPECTED = {(9, 4, 2, 1, 4), (7, 4, 1, 3, 4)}
_EQUATION = re.compile(r"(?<!\d)(\d+)\s*/\s*(\d+)\s*=\s*(\d+)(?:\s*ganze[nrs]?\s*(?:und\s*)?|\s*\+\s*|\s+)(\d+)\s*(?:/\s*(\d+)|viertel\b)")


def mixed_page_facts(material):
    """Recognize verified equalities, never infer them from isolated numerals."""
    values = [material.get('content', '')]
    for block in material.get('source_blocks', ()):
        if isinstance(block, dict):
            values.extend(block.get(key, '') for key in ('text', 'latex'))
    candidates = set()
    for value in values:
        if not isinstance(value, str):
            continue
        text = unicodedata.normalize('NFKC', re.sub(r'(?<=\d)(?=[¼¾])', ' ', value)).lower().replace('⁄', '/').replace('∕', '/')
        text = _FRACTION.sub(r' \1/\2 ', text)
        text = re.sub(r'\\[\[\]()]|\$+|\\[,;! ]', ' ', text)
        text = re.sub(r'\b(?:ein|eins|eine|zwei|drei|sieben|neun)\b', lambda m: _WORDS[m.group()], text)
        for match in _EQUATION.finditer(text):
            num, den, whole, part, rhsden = match.groups()
            candidates.add(tuple(int(v) for v in (num, den, whole, part, rhsden or '4')))
    return candidates


def verified_mixed_pair(first, second):
    if first.get('legibility') != 'readable' or second.get('legibility') != 'readable':
        return False
    return mixed_page_facts(first) == mixed_page_facts(second) == _EXPECTED


def verified_adapter_pair(first, second):
    """Check the exact adapter schema before accepting literal fixture facts."""
    from pydantic import ValidationError
    from schulpilot.schemas import ExtractionOutput

    try:
        readings = [ExtractionOutput.model_validate(reading).model_dump(exclude_none=True)
                    for reading in (first, second)]
    except ValidationError:
        return False
    return verified_mixed_pair(*readings)
