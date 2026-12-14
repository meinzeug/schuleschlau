import pytest
from photo_mixed_semantic_oracle import verified_mixed_pair


def material(content, blocks=None, *, legibility='readable'):
    return {'legibility': legibility, 'content': content, 'source_blocks': blocks or []}


@pytest.mark.parametrize('other', [
    material('9/4 = 2 Ganze und 1 Viertel\n7/4 = 1 Ganzes und 3 Viertel'),
    material('9/4 = 2¼; 7/4 = 1¾'),
    material(r'\(\frac{9}{4}=2\frac{1}{4}\) \(\frac{7}{4}=1+\frac{3}{4}\)'),
    material('', [{'text': '9/4 = zwei Ganze und ein Viertel'}, {'latex': '7/4=1 3/4'}]),
])
def test_known_synthetic_facts_are_representation_independent(other):
    known = material('9/4 = 2 Ganze und 1 Viertel\n7/4 = 1 Ganzes und 3 Viertel')
    assert verified_mixed_pair(known, other)


@pytest.mark.parametrize('bad', [
    material('9/4, 2, 1/4, 7/4, 1, 3/4'),
    material('9/4=21/4; 7/4=13/4'),
    material('9/4 = 2 Ganze und 1 Viertel'),
    material('9/4 = 2 Ganze und 1 Viertel\n7/4 = 1 Ganzes und 2 Viertel'),
    material('9/4 = 2 Ganze und 1 Viertel\n7/4 = 1 Ganzes und 3 Viertel\n9/4 = 2 Ganze und 2 Viertel'),
    material('9/4 = 2 Ganze und 1 Viertel\n7/4 = 1 Ganzes und 3 Viertel', legibility='unreadable'),
])
def test_missing_or_conflicting_content_never_counts_as_verified(bad):
    assert not verified_mixed_pair(bad, bad)


def test_real_adapter_schema_and_literal_facts_must_both_pass():
    from photo_mixed_semantic_oracle import verified_adapter_pair

    fields = dict(subject='Mathematik', topic='Gemischte Zahlen', uncertainties=[], homework=[])
    first = material('9/4 = 2 Ganze und 1 Viertel\n7/4 = 1 Ganzes und 3 Viertel') | fields
    second = material(r'\(\frac{9}{4}=2\frac{1}{4}\) und \(\frac{7}{4}=1+\frac{3}{4}\)') | fields
    assert verified_adapter_pair(first, second)
    assert not verified_adapter_pair(first, second | {'unexpected': 'extra'})
    assert not verified_adapter_pair(first, second | {'topic': ''})
    assert not verified_adapter_pair(first, second | {'content': '9/4 = 2 Ganze und 1 Viertel'})
