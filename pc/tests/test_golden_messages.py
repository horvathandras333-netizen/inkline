"""Every file in `fixtures/messages/`, read and written."""

from dataclasses import replace

import pytest

import golden
from inkline.protocol import KNOWN_TYPES, ProtocolError, Unknown, decode, encode


@pytest.mark.parametrize("path", golden.files("messages"), ids=golden.name)
def test_message_bytes(path):
    note = golden.load(path)
    data = path.with_suffix(".bin").read_bytes()
    if note["message"] == "MALFORMED":
        with pytest.raises(ProtocolError):
            decode(data)
    elif note["message"] == "UNKNOWN":
        assert decode(data) == Unknown(note["type"], data)
        assert encode(decode(data)) == data
    else:
        expected = golden.message(note)
        assert encode(expected) == data
        assert decode(data) == expected
        assert data[0] == expected.TYPE == note["type"]


def test_every_known_type_has_a_golden_message():
    seen = {golden.load(path).get("type") for path in golden.files("messages")}
    assert seen >= KNOWN_TYPES


def test_messages_that_break_the_rules_are_not_sent():
    good = golden.message(golden.load(golden.FIXTURES / "messages" / "samples_one.json"))
    first = good.samples[0]
    for wrong in (
        (first._replace(x=float("nan")),),
        (first._replace(y=1e300),),
        (first._replace(t_ns=2**63),),
        (first,) * 257,
    ):
        with pytest.raises(ProtocolError):
            encode(type(good)(good.seq, good.stroke_id, good.flags, wrong))
    begin = golden.message(golden.load(golden.FIXTURES / "messages" / "stroke_begin.json"))
    with pytest.raises(ProtocolError):
        encode(replace(begin, pressure_curve=1e-50))
