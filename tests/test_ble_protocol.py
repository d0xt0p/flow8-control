import pytest

from backend.ble_protocol import (BleFrames, control_payload, decode_full_state,
    decode_presence, decode_snapshot_names, encode_frames, level_db, level_raw, snapshot_name)


def state_payload(name=""):
    data = bytearray()
    for channel in range(7):
        record = bytearray(23)
        record[0] = channel
        record[1] = 0x30 if channel == 4 else 0
        data += record
        label = name.encode("utf-8") if channel == 0 else b""
        data += bytes((channel, 0, 0, len(label))) + label
    for channel in (15, 10, 11):
        data += bytes((channel,)) + bytes(51)
    for channel in (12, 13):
        data += bytes((channel,)) + bytes(16)
    return bytes(data) + bytes((192, 0, 0, 0, 86, 15, 0, 0, 31))


def test_phones_curve_is_monotonic_and_roundtrips_every_wire_value():
    values = [level_db(raw) for raw in range(256)]
    assert values == sorted(values)
    assert values[0] == -144
    assert values[-1] == 10
    assert values[191] == 0
    assert values[16] == pytest.approx(-59.9607843137)
    assert values[192] == pytest.approx(0.1176470588)
    assert all(level_raw(db) == raw for raw, db in enumerate(values))
    for invalid in (float("nan"), float("inf"), True, -100, 11):
        with pytest.raises(ValueError):
            level_raw(invalid)


def test_observed_phones_and_snapshot_commands():
    for command, packet in (
        ({"op": "phones", "value": 190}, "06010909bed7"),
        ({"op": "phones", "value": 192}, "06010909c0d9"),
        ({"op": "snapshot_save", "slot": 15, "name": "FLOW8 TEST"}, "19010e0a464c4f5738205445535402"),
        ({"op": "snapshot_rename", "slot": 15, "name": "FLOW8 RENAMED"}, "32010e0d464c4f57382052454e414d4544da"),
        ({"op": "snapshot_delete", "slot": 15}, "12010e21"),
    ):
        kind, payload = control_payload(command)
        assert encode_frames(kind, payload) == [bytes.fromhex(packet)]


def test_names_are_bounded_by_utf8_bytes_and_long_names_fragment_safely():
    assert snapshot_name("  Проверка  ") == "Проверка"
    for name in ("", "\n", "x\0", "a" * 21, "я" * 11, "\ud800"):
        with pytest.raises(ValueError):
            snapshot_name(name)
    kind, payload = control_payload({"op": "snapshot_save", "slot": 5, "name": "я" * 10})
    frames = encode_frames(kind, payload, size=20, tag=42)
    assert len(frames) == 2 and all(len(frame) <= 20 for frame in frames)
    reader = BleFrames()
    assert reader.feed(frames[1]) is None
    assert reader.feed(frames[0]) == (kind, payload)


def test_fragment_checksum_expiry_and_conflicts_do_not_leak_partial_state():
    now = [0]
    reader = BleFrames(lambda: now[0])
    frames = encode_frames(0x38, state_payload(), size=128, tag=2)
    assert reader.feed(frames[0]) is None
    now[0] = 4
    for frame in frames[1:]:
        assert reader.feed(frame) is None
    assert reader.feed(frames[0]) == (0x38, state_payload())
    broken = frames[0][:-1] + bytes((frames[0][-1] ^ 1,))
    with pytest.raises(ValueError, match="checksum"):
        reader.feed(broken)
    reader.feed(frames[0])
    modified = bytearray(frames[0])
    modified[4] ^= 1
    modified[-1] = sum(modified[:-1]) % 256
    with pytest.raises(ValueError, match="Conflicting"):
        reader.feed(modified)
    assert not reader.pending


def test_full_state_uses_variable_labels_and_rejects_unknown_layout():
    payload = state_payload("Микрофон")
    state = decode_full_state(payload)
    assert state["names"]["ch1"] == "Микрофон"
    assert state["phones"]["raw"] == 192
    assert state["ports"]["ch5"] == {"left": True, "right": True}
    assert state["last_loaded_slot"] == 1
    for invalid in (payload[:-1], payload + b"\0", b"", b"\xff" + payload[1:]):
        with pytest.raises(ValueError):
            decode_full_state(invalid)


def test_observed_presence_is_independent_from_active_hidden_or_audio():
    assert decode_presence(bytes((4, 0, 0))) == ("ch5", "left", False)
    assert decode_presence(bytes((4, 0, 1))) == ("ch5", "left", True)
    assert decode_presence(bytes((4, 1, 1))) == ("ch5", "right", True)
    for invalid in (b"", bytes((7, 0, 0)), bytes((4, 3, 1)), bytes((4, 0, 2))):
        with pytest.raises(ValueError):
            decode_presence(invalid)


def test_snapshot_name_list_is_atomic_and_strict():
    name = "Проверка".encode("utf-8")
    payload = bytes((len(name),)) + name + bytes(14)
    assert decode_snapshot_names(payload) == ["Проверка"] + [None] * 14
    for invalid in (payload[:-1], payload+b"\0", b"\x15"+b"a"*21+bytes(14),
                    b"\x01\xff"+bytes(14), b"\x01\n"+bytes(14)):
        with pytest.raises((ValueError, UnicodeError)):
            decode_snapshot_names(invalid)
