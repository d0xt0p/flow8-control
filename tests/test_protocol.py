import math
import struct
import pytest

from backend.protocol import (HEADER, LEVEL_LAYOUT, SysExReader, cc, snapshot,
                              parse_dump, db_to_cc, cc_to_db)
from backend.model import State, validate

def fixture_dump(values=None):
    data = bytearray(3068)
    data[:len(HEADER)] = HEADER
    data[-1] = 0xF7
    for key, (msb, positions, bits) in LEVEL_LAYOUT.items():
        value = (values or {}).get(key, -12.5)
        for byte, pos, bit in zip(struct.pack("<f", value), positions, bits):
            data[pos] = byte & 127
            data[msb] |= ((byte >> 7) & 1) << bit
    return bytes(data)

def test_monitors_have_independent_offsets():
    result = parse_dump(fixture_dump({"mon1": -6.92, "mon2": -11.76, "main": -7.64, "usb": -144}))
    assert result["mon1"]["db"] == -6.92
    assert result["mon2"]["db"] == -11.76
    assert result["main"]["db"] == -7.64
    assert result["usb"]["cc"] == 0

@pytest.mark.parametrize("key", list(LEVEL_LAYOUT))
def test_all_float_layouts_and_boundaries(key):
    for expected in (-144, -70, -29.55, -0.35, 0, 10):
        result = parse_dump(fixture_dump({key: expected}))
        assert abs(result[key]["db"] - expected) < .011

def test_realtime_and_fragmented_midi_stream():
    dump = fixture_dump()
    reader = SysExReader()
    assert reader.feed(b"\xb0\x07\x01" + dump[:50]) == []
    assert reader.feed(b"\xf8\xfe" + dump[50:100]) == []
    assert reader.feed(dump[100:]) == [dump]
    assert reader.feed(dump + dump) == [dump, dump]

def test_broken_sysex_is_discarded():
    reader = SysExReader()
    assert reader.feed(b"\xf0\x01\x02\xb0\x03\xf7") == []
    assert reader.feed(fixture_dump()) == [fixture_dump()]

@pytest.mark.parametrize("bad", [b"", fixture_dump()[:-1], fixture_dump()[:-1] + b"\x00"])
def test_reject_invalid_dump(bad):
    with pytest.raises(ValueError):
        parse_dump(bad)

def test_nan_is_not_hardware_state():
    with pytest.raises(ValueError):
        parse_dump(fixture_dump({"main": math.nan}))

def test_reset_and_invalid_commands_are_rejected():
    for slot in (0, 16, True, -1, 1.5):
        with pytest.raises(ValueError):
            snapshot(slot)
    for cmd in ({"op": "reset"}, {"op": "level", "target": "main", "value": math.nan},
                {"op": "phantom", "target": "ch3", "value": True},
                {"op": "mute", "target": "main", "value": True},
                {"op": "mute", "target": "ch1", "value": "false"}):
        with pytest.raises(ValueError):
            validate(cmd)

def test_midi_wire_channels():
    assert cc(9, 7, 50) == bytes.fromhex("b8 07 32")
    assert cc(10, 7, 50) == bytes.fromhex("b9 07 32")
    assert snapshot(1) == bytes.fromhex("cf 01")

def test_state_freshness_and_commands_do_not_fake_feedback(monkeypatch):
    state = State(timeout=40)
    assert not state.fresh
    state.update({"main": {"db": -10, "cc": 95}})
    state.record({"op": "level", "target": "main", "value": 110})
    assert state.levels["main"]["cc"] == 95
    assert state.fresh
    monkeypatch.setattr("backend.model.time.monotonic", lambda: state.sync_clock + 41)
    assert not state.fresh

def test_level_conversion_roundtrip():
    for value in range(128):
        assert db_to_cc(cc_to_db(value)) == value

