"""The operator record parser is not an entitlement or a public endpoint."""
import json
from dataclasses import asdict

import pytest
from schulpilot.private_pilot_decision import decode_operator_record
from test_private_pilot_decision import APPROVAL, grant


def record(**values):
    return json.dumps({"version": 1, **asdict(APPROVAL), **values}).encode()


def test_exact_operator_record_requires_an_existing_matching_live_grant():
    assert decode_operator_record(record(), grant()) == APPROVAL
    assert decode_operator_record(record(), None) is None
    assert decode_operator_record(record(), grant(stopped_at=125)) is None
    assert decode_operator_record(record(), grant(child_id="a"*32)) is None


@pytest.mark.parametrize("value", [
    b"", b"\xff", b"[]" , b"null", b" "*1025, record().decode(), record(version=True),
    record(version=2), record(call_limit=True), record(starts="123"),
    record(evidence_digest="0"*64), record(unexpected="extra"),
    record()[:-1]+b', "version": 1}', b"["*500+b"]"*500,
])
def test_malformed_wrong_or_ambiguous_record_is_not_used(value):
    assert decode_operator_record(value, grant()) is None
