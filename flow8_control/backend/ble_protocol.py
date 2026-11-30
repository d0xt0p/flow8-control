"""Bounded FLOW 8 BLE framing and verified control/feedback formats.

Own implementation from observed wire facts; no mobile application code/assets.
See docs/PROTOCOL_SUPPORT.md and THIRD_PARTY.md for provenance and limitations.
"""
import math
import time

from .protocol import integer

INPUT_IDS = ("ch1", "ch2", "ch3", "ch4", "ch5", "ch6", "usb")
PHONES_ID = 9
SNAPSHOT_KINDS = {"snapshot_save": 0x19, "snapshot_rename": 0x32,
                  "snapshot_delete": 0x12}


def level_db(raw):
    """The normalized four-segment mixer fader curve, with zero meaning OFF."""
    raw = integer(raw, 0, 255)
    if raw == 0:
        return -144.0
    if raw == 191:
        return 0.0  # Observed unity detent in the wire scale.
    position = raw / 255
    if position >= .5:
        return position * 40 - 30
    if position >= .25:
        return position * 80 - 50
    if position >= .0625:
        return position * 160 - 70
    return position * 480 - 90


def level_raw(db):
    if isinstance(db, bool) or not isinstance(db, (int, float)) or not math.isfinite(db):
        raise ValueError("Expected finite PHONES dB value")
    if db == -144:
        return 0
    if not level_db(1) <= db <= 10:
        raise ValueError("PHONES level is outside the supported range")
    return min(range(1, 256), key=lambda raw: abs(level_db(raw) - db))


def snapshot_name(value):
    if not isinstance(value, str):
        raise ValueError("Expected snapshot name")
    value = value.strip()
    if not value or any(not char.isprintable() for char in value):
        raise ValueError("Snapshot name must contain printable characters")
    try:
        encoded = value.encode("utf-8")
    except UnicodeError as error:
        raise ValueError("Invalid snapshot name") from error
    if len(encoded) > 20:
        raise ValueError("Snapshot name must fit in 20 UTF-8 bytes")
    return value


def control_payload(command):
    op = command["op"]
    if op == "phones":
        return 6, bytes((PHONES_ID, PHONES_ID, integer(command["value"], 0, 255)))
    if op not in SNAPSHOT_KINDS:
        raise ValueError("Unsupported BLE control")
    payload = bytes((integer(command["slot"], 1, 15) - 1,))
    if op != "snapshot_delete":
        encoded = snapshot_name(command["name"]).encode("utf-8")
        payload += bytes((len(encoded),)) + encoded
    return SNAPSHOT_KINDS[op], payload


def encode_frames(kind, payload=b"", *, size=20, tag=0):
    """Frame for the ATT payload limit; checksum includes every header byte."""
    kind, tag = integer(kind, 0, 127), integer(tag, 0, 255)
    size = integer(size, 6, 512)
    payload = bytes(payload)
    if len(payload) > 4096:
        raise ValueError("BLE message exceeds the supported size")
    if len(payload) + 3 <= size:
        body = bytes((kind, 1)) + payload
        return [body + bytes((sum(body) % 256,))]
    width = size - 5
    count = math.ceil(len(payload) / width)
    if count > 32:
        raise ValueError("BLE message has too many fragments")
    result = []
    for index in range(count):
        body = bytes((kind, count, tag, index)) + payload[index*width:(index+1)*width]
        result.append(body + bytes((sum(body) % 256,)))
    return result


class BleFrames:
    """Small, expiring fragment groups; bad input never reaches the model."""
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.pending = {}

    def clear(self):
        self.pending.clear()

    def feed(self, packet):
        packet = bytes(packet)
        now = self.clock()
        self.pending = {key: group for key, group in self.pending.items()
                        if now - group[0] < 3}
        if not 3 <= len(packet) <= 512 or sum(packet[:-1]) % 256 != packet[-1]:
            raise ValueError("Invalid BLE frame checksum or length")
        kind, count = packet[:2]
        if kind > 127 or not 1 <= count <= 32:
            raise ValueError("Unsupported BLE frame header")
        if count == 1:
            return kind, packet[2:-1]
        if len(packet) < 6:
            raise ValueError("Truncated BLE fragment")
        tag, index = packet[2:4]
        if index >= count:
            raise ValueError("Invalid BLE fragment index")
        key = kind, tag
        if key not in self.pending:
            if len(self.pending) >= 8:
                raise ValueError("Too many pending BLE messages")
            self.pending[key] = (now, count, {})
        _, expected, parts = self.pending[key]
        if count != expected:
            del self.pending[key]
            raise ValueError("Inconsistent BLE fragment count")
        body = packet[4:-1]
        if index in parts and parts[index] != body:
            del self.pending[key]
            raise ValueError("Conflicting BLE fragment")
        parts[index] = body
        if sum(map(len, parts.values())) > 4096:
            del self.pending[key]
            raise ValueError("BLE message too large")
        if len(parts) == count:
            del self.pending[key]
            return kind, b"".join(parts[i] for i in range(count))
        return None


def decode_full_state(payload):
    """Verified state layout, including variable-length UTF-8 channel labels.

    Unknown firmware layouts are rejected, rather than reading a guessed offset.
    Presence flags are protocol observations; physical support varies by socket.
    """
    payload = bytes(payload)
    cursor, ports, names = 0, {}, {}
    for channel, target in enumerate(INPUT_IDS):
        if len(payload) < cursor + 27 or payload[cursor] != channel:
            raise ValueError("Unsupported BLE input layout")
        flags = payload[cursor + 1]
        cursor += 23
        if payload[cursor] != channel:
            raise ValueError("Invalid BLE input label address")
        length = payload[cursor + 3]
        cursor += 4
        if length > 20 or cursor + length > len(payload):
            raise ValueError("Invalid BLE input label length")
        try:
            name = payload[cursor:cursor+length].decode("utf-8")
        except UnicodeError as error:
            raise ValueError("Invalid BLE input label") from error
        if any(not char.isprintable() for char in name):
            raise ValueError("Invalid BLE input label characters")
        cursor += length
        ports[target] = {"left": bool(flags & 16), "right": bool(flags & 32)}
        names[target] = name
    if len(payload) != cursor + 3*52 + 2*17 + 9:
        raise ValueError("Unsupported BLE full-state format")
    for index, channel in enumerate((15, 10, 11)):
        if payload[cursor+index*52] != channel:
            raise ValueError("Unsupported BLE output layout")
    for index, channel in enumerate((12, 13)):
        if payload[cursor+156+index*17] != channel:
            raise ValueError("Unsupported BLE FX layout")
    phones = payload[-9]
    # Last-loaded slot is not necessarily an unchanged or currently selected scene.
    slot = payload[-3]
    return {"phones": {"raw": phones, "db": round(level_db(phones), 3)},
            "ports": ports, "names": names,
            "last_loaded_slot": slot + 1 if slot < 15 else None}


def decode_presence(payload):
    if len(payload) != 3:
        raise ValueError("Invalid BLE connection-state message")
    channel, side, connected = payload
    if channel >= len(INPUT_IDS) or side not in (0, 1, 2) or connected not in (0, 1):
        raise ValueError("Unsupported BLE connection-state value")
    return INPUT_IDS[channel], "right" if side == 1 else "left", bool(connected)


def decode_snapshot_names(payload):
    names, cursor = [], 0
    for _ in range(15):
        if cursor >= len(payload):
            raise ValueError("Truncated snapshot name list")
        length = payload[cursor]
        cursor += 1
        if length > 20 or cursor + length > len(payload):
            raise ValueError("Invalid snapshot name length")
        try:
            name = payload[cursor:cursor+length].decode("utf-8")
        except UnicodeError as error:
            raise ValueError("Invalid snapshot name encoding") from error
        if any(not char.isprintable() for char in name):
            raise ValueError("Invalid snapshot name characters")
        names.append(name or None)
        cursor += length
    if cursor != len(payload):
        raise ValueError("Unexpected data after snapshot names")
    return names
