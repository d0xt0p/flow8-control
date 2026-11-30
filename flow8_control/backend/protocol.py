"""FLOW 8 wire format. Own implementation of documented/researched formats.

See THIRD_PARTY.md. All MIDI channel arguments here are ONE-based.
No reset command and no unsolicited MIDI initialization messages are sent.
"""
import math
import struct

SERVICE_UUID = "14839ad4-8d7e-415c-9a42-167340cf2339"
CHAR_UUID = "0034594a-a8e7-4b1a-a6b1-cd5243059a57"
AUTH = bytes.fromhex("39 01 fd 06 2b 06 39 f1 7f e7 b7 27 8b 8f 35 5a 49 5c 2a")
AUTH_ACK = bytes.fromhex("36 01 37")
SESSION_START = bytes.fromhex("37 01 38")
DUMP_REQUEST = bytes.fromhex("4b 01 4c")
HEADER = bytes.fromhex("f0 00 20 32 21 00 46 4c 4f 57 1a 58")
OUTPUT_CHANNELS = {"main": 8, "mon1": 9, "mon2": 10}
# msb offset, four payload positions, corresponding bit positions.
LEVEL_LAYOUT = {
    "ch1": (0x067, (0x068, 0x069, 0x06A, 0x06B), (0, 1, 2, 3)),
    "ch2": (0x0B4, (0x0B2, 0x0B3, 0x0B5, 0x0B6), (3, 2, 0, 1)),
    "ch3": (0x0FA, (0x0FD, 0x0FE, 0x0FF, 0x100), (2, 3, 4, 5)),
    "ch4": (0x147, (0x148, 0x149, 0x14A, 0x14B), (0, 1, 2, 3)),
    "ch5": (0x194, (0x192, 0x193, 0x195, 0x196), (3, 2, 0, 1)),
    "ch6": (0x1DA, (0x1DD, 0x1DE, 0x1DF, 0x1E0), (2, 3, 4, 5)),
    "usb": (0x227, (0x228, 0x229, 0x22A, 0x22B), (0, 1, 2, 3)),
    "mon1": (0x338, (0x33B, 0x33C, 0x33D, 0x33E), (2, 3, 4, 5)),
    "mon2": (0x38C, (0x38A, 0x38B, 0x38D, 0x38E), (3, 2, 0, 1)),
    "main": (0x4C7, (0x4C8, 0x4C9, 0x4CA, 0x4CB), (0, 1, 2, 3)),
}

def integer(value, low, high):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("Expected a number")
    if not math.isfinite(value) or int(value) != value or not low <= value <= high:
        raise ValueError(f"Expected an integer in {low}..{high}")
    return int(value)

def cc(channel, controller, value):
    return bytes([0xB0 + integer(channel, 1, 16) - 1,
                  integer(controller, 0, 127), integer(value, 0, 127)])

def snapshot(slot):
    return bytes([0xCF, integer(slot, 1, 15)])

def midi_channel(target):
    if target in OUTPUT_CHANNELS:
        return OUTPUT_CHANNELS[target]
    if target == "usb":
        return 7
    if target in {f"ch{i}" for i in range(1, 7)}:
        return int(target[2:])
    raise ValueError("Unknown channel")

def db_to_cc(db):
    if isinstance(db, bool) or not isinstance(db, (int, float)) or not math.isfinite(db):
        raise ValueError("Invalid dB value")
    return 0 if db < -70 else max(1, min(127, 1 + round((db + 70) * 126 / 80)))

def cc_to_db(value):
    value = integer(value, 0, 127)
    return -144.0 if value == 0 else -70 + (value - 1) * 80 / 126

def parse_dump(data):
    if len(data) != 3068 or not data.startswith(HEADER) or data[-1] != 0xF7:
        raise ValueError("Unsupported FLOW 8 dump format")
    if any(byte > 127 for byte in data[1:-1]):
        raise ValueError("Invalid SysEx data byte")
    result = {}
    for name, (msb, positions, bits) in LEVEL_LAYOUT.items():
        raw = bytes(data[pos] | (((data[msb] >> bit) & 1) << 7)
                    for pos, bit in zip(positions, bits))
        db = struct.unpack("<f", raw)[0]
        if not math.isfinite(db) or not -150 <= db <= 10.1:
            raise ValueError(f"Invalid level in dump: {name}")
        result[name] = {"db": round(db, 2), "cc": db_to_cc(db)}
    return result

class SysExReader:
    """Reassembles fragmented raw MIDI, tolerating real-time bytes."""
    def __init__(self):
        self.pending = bytearray()

    def feed(self, chunk):
        messages = []
        for byte in chunk:
            if byte >= 0xF8:
                continue
            if byte == 0xF0:
                self.pending = bytearray([byte])
            elif self.pending:
                if byte == 0xF7:
                    self.pending.append(byte)
                    messages.append(bytes(self.pending))
                    self.pending.clear()
                elif byte & 0x80:
                    self.pending.clear()
                else:
                    self.pending.append(byte)
                    if len(self.pending) > 65536:
                        self.pending.clear()
        return messages


