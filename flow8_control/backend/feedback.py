"""Bounded decoding of additional FLOW 8 dump fields.

Invalid or unmapped values are None, never the previous successful value.
The factual research map is versioned in parameter_layout.json; uncertain
Mon2 processing offsets are excluded instead of aliasing Mon1.
"""
import json
import math
from pathlib import Path
import struct

from .parameters import CATALOG, INPUTS, BUSES, physical_to_midi
from .protocol import parse_dump, LEVEL_LAYOUT

MAP = json.loads(Path(__file__).with_name("parameter_layout.json").read_text(encoding="utf-8"))
GROUPS = dict(gain="CHANNEL_GAINS", pan="CHANNEL_PANS", compressor="CHANNEL_COMPRESSORS",
    eq_low="CHANNEL_EQ_LOW", eq_low_mid="CHANNEL_EQ_LOW_MID", eq_high_mid="CHANNEL_EQ_HI_MID",
    eq_high="CHANNEL_EQ_HI", send_mon1="CHANNEL_SEND_MON1", send_mon2="CHANNEL_SEND_MON2",
    send_fx1="CHANNEL_SEND_FX1", send_fx2="CHANNEL_SEND_FX2")
BANDS = ("62HZ", "125HZ", "250HZ", "500HZ", "1KHZ", "2KHZ", "4KHZ", "8KHZ", "16KHZ")


def floating(data, layout):
    msb, positions, bits = layout
    raw = bytes(data[pos] | (((data[msb] >> bit) & 1) << 7) for pos, bit in zip(positions, bits))
    value = struct.unpack("<f", raw)[0]
    if not math.isfinite(value):
        raise ValueError("Non-finite dump parameter")
    return value


def cell(value, midi, confidence="research"):
    return dict(value=round(value, 2) if type(value) is float else value, midi=midi, source="dump", confidence=confidence)


def decode_parameters(data):
    levels = parse_dump(data)  # Validate framing and known level fields first.
    result = {target: {key: None for key in items} for target, items in CATALOG.items()}
    for target, items in CATALOG.items():
        for key, item in items.items():
            try:
                if key == "level" and target in levels:
                    value = levels[target]
                    result[target][key] = cell(value["db"], value["cc"], "validated")
                    continue
                if target in INPUTS:
                    index = INPUTS.index(target)
                    if key in ("mute", "solo", "phantom"):
                        address = MAP[{"mute":"CHANNEL_MUTES", "solo":"CHANNEL_SOLOS", "phantom":"CHANNEL_PHANTOMS"}[key]][index]
                        value = data[address]
                        if value not in (0, 1):
                            raise ValueError("Unknown boolean encoding")
                        result[target][key] = cell(bool(value), bool(value))
                        continue
                    if key == "low_cut":
                        low, high = MAP["CHANNEL_LOW_CUTS"][index]
                        value = data[low] | (data[high] << 7)
                    elif key in GROUPS:
                        value = floating(data, MAP[GROUPS[key]][index])
                        if key == "compressor":
                            value *= 100
                    else:
                        continue
                else:
                    index = BUSES.index(target)
                    if key in ("preset", "param1", "param2"):
                        address = MAP["FX_SYSEX"][index-3][{"param1":0, "param2":1, "preset":2}[key]]
                        value = data[address]
                        if key == "param2":
                            if value not in (0, 1, 100, 127):
                                raise ValueError("Unknown FX A/B encoding")
                            result[target][key] = cell(bool(value), bool(value))
                            continue
                        if not item["min"] <= value <= item["max"]:
                            raise ValueError("Invalid FX parameter")
                        result[target][key] = cell(value, value)
                        continue
                    if key == "level":
                        value = floating(data, MAP["BUS_LEVELS"][index])
                    elif target == "mon2":
                        continue  # Upstream aliases/overlaps are not accepted as feedback.
                    elif key == "pan":
                        value = floating(data, MAP["BUS_BALANCES"][index])
                    elif key == "limiter":
                        value = floating(data, MAP["BUS_LIMITERS"][index])
                    elif key.startswith("eq_"):
                        band = list(k for k in items if k.startswith("eq_")).index(key)
                        value = floating(data, MAP["NINE_BAND_"+BANDS[band]][index])
                    else:
                        continue
                is_level = key == "level" or key.startswith("send_")
                if is_level and not -150 <= value <= 10.1:
                    raise ValueError("Invalid fader/send level")
                midi = physical_to_midi(item, value, is_level)
                result[target][key] = cell(value, midi)
            except (ValueError, IndexError, struct.error):
                # Do not let one experimental field invalidate the known levels.
                continue
    return result


def decode_channel_names(data):
    names = {}
    for index, target in enumerate(INPUTS):
        start = 0x554 + index * 0x1E
        raw = bytearray()
        for position in range(start, start + 14):
            offset = (position + 2) % 7
            if offset:
                raw.append(data[position] | (((data[position-offset] >> (offset-1)) & 1) << 7))
        raw = raw.lstrip(bytes(range(32))).split(b"\x00", 1)[0]
        name = raw.decode("utf-8", errors="replace").strip()
        if name and "\ufffd" not in name and all(c.isprintable() for c in name):
            names[target] = name[:32]
    return names


def parse_snapshot_names(packet):
    if len(packet) < 3 or packet[:2] != b"\x27\x01" or sum(packet[:-1]) % 256 != packet[-1]:
        raise ValueError("Invalid snapshot names response")
    names, offset = [], 2
    while offset < len(packet)-1 and len(names) < 15:
        length = packet[offset]
        offset += 1
        if offset+length > len(packet)-1:
            raise ValueError("Truncated snapshot name")
        name = packet[offset:offset+length].decode("utf-8").strip()
        names.append(name or None)
        offset += length
    return names + [None] * (15-len(names))


def parse_meter_packet(packet):
    if len(packet) != 20 or packet[:2] != b"\x22\x01" or sum(packet[:-1]) % 256 != packet[-1]:
        raise ValueError("Invalid metering packet")
    # Routing and dB transfer function are not proven. Retain raw telemetry;
    # no guessed L/R, clip or dB values are published as measurements.
    return dict(raw=list(packet[2:-1]), calibrated=False, left_db=None, right_db=None, clip_left=None, clip_right=None)

