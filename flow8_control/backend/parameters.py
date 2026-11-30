"""FLOW 8 parameter catalogue. MIDI channels are one-based throughout.

Wire addresses come from the official MIDI chart and the protocol research
credited in THIRD_PARTY.md. This module is an independent implementation.
"""
import math
from .protocol import integer, cc, midi_channel

INPUTS = tuple([f"ch{i}" for i in range(1, 7)] + ["usb"])
BUSES = ("main", "mon1", "mon2", "fx1", "fx2")
TARGET_NAMES = dict(zip(INPUTS + BUSES, ("MIC 1", "MIC 2", "INPUT 3", "INPUT 4", "5 / 6", "7 / 8", "USB / BT", "MAIN", "MON 1", "MON 2", "FX 1", "FX 2")))
CATALOG = {target: {} for target in TARGET_NAMES}


def add(target, key, label, group, controller, low=0, high=127, unit="", physical=None, kind="number", channel=None):
    CATALOG[target][key] = dict(label=label, group=group, controller=controller,
        min=low, max=high, unit=unit, physical=physical, kind=kind,
        channel=channel or (midi_channel(target) if target not in ("fx1", "fx2") else 11 + (target == "fx2")))


for target in INPUTS:
    add(target, "level", "Уровень", "Уровень", 7, physical=[-70, 10], unit="dB")
    add(target, "mute", "Mute", "Звук", 5, kind="switch")
    add(target, "solo", "Solo", "Звук", 6, kind="switch")
    add(target, "pan", "Pan / Balance", "Звук", 10, physical=[-1, 1])
    if target != "usb":
        add(target, "gain", "Gain", "Обработка", 8, physical=[-20, 60], unit="dB")
        add(target, "low_cut", "Low Cut", "Обработка", 9, physical=[20, 600], unit="Hz")
        add(target, "compressor", "Компрессор", "Обработка", 11, high=100, physical=[0, 100], unit="%")
    if target in ("ch1", "ch2"):
        add(target, "phantom", "Питание +48 V", "Питание", 12, kind="switch")
    for index, (key, label) in enumerate((("eq_low", "Low"), ("eq_low_mid", "Low Mid"), ("eq_high_mid", "High Mid"), ("eq_high", "High")), 1):
        add(target, key, label, "EQ", index, physical=[-15, 15], unit="dB")
    for controller, bus in enumerate(("mon1", "mon2", "fx1", "fx2"), 14):
        add(target, "send_" + bus, "Посыл " + TARGET_NAMES[bus], "Посылы", controller, physical=[-70, 10], unit="dB")

for target in BUSES:
    add(target, "level", "Уровень", "Уровень", 7, physical=[-70, 10], unit="dB")
    if target in ("main", "mon1", "mon2"):
        add(target, "limiter", "Limiter", "Обработка", 8, physical=[-30, 0], unit="dB")
        for index, band in enumerate(("62", "125", "250", "500", "1000", "2000", "4000", "8000", "16000"), 11):
            add(target, "eq_" + band, band + " Hz", "EQ", index, physical=[-15, 15], unit="dB")
    if target == "main":
        add(target, "pan", "Balance", "Звук", 10, physical=[-1, 1])
    if target in ("fx1", "fx2"):
        slot_channel = 14 + (target == "fx2")
        add(target, "preset", "Пресет", "Эффект", None, low=1, high=16, kind="select", channel=slot_channel)
        add(target, "param1", "Параметр 1", "Эффект", 1, high=100, physical=[0, 100], unit="%", channel=slot_channel)
        add(target, "param2", "Параметр 2 · A/B", "Эффект", 2, kind="switch", channel=slot_channel)


def spec(target, parameter):
    if not isinstance(target, str) or not isinstance(parameter, str):
        raise ValueError("Expected a target and parameter name")
    try:
        return CATALOG[target][parameter]
    except KeyError:
        raise ValueError("Parameter is not supported on this FLOW 8 channel") from None


def validate_parameter(command):
    target, parameter = command.get("target"), command.get("parameter")
    item = spec(target, parameter)
    value = command.get("value")
    if item["kind"] == "switch":
        if not isinstance(value, bool):
            raise ValueError("Expected a boolean")
    else:
        value = integer(value, item["min"], item["max"])
    # There is only one phantom path, including the mute/feedback interlock.
    if parameter in ("mute", "solo", "phantom"):
        return {"op": parameter, "target": target, "value": value}
    if parameter == "level" and target not in ("fx1", "fx2"):
        return {"op": "level", "target": target, "value": value}
    return dict(op="parameter", target=target, parameter=parameter, value=value)


def parameter_packet(command):
    item = spec(command["target"], command["parameter"])
    value = command["value"]
    if item["controller"] is None:
        return bytes([0xC0 + item["channel"] - 1, value])
    if item["kind"] == "switch":
        value = 127 if value else 0
    return cc(item["channel"], item["controller"], value)


def physical_to_midi(item, value, level=False):
    if not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError("Invalid physical value")
    if level:
        from .protocol import db_to_cc
        return db_to_cc(value)
    low, high = item["physical"]
    if not low - .02 <= value <= high + .02:
        raise ValueError("Physical value outside supported range")
    return max(item["min"], min(item["max"], round((value-low)/(high-low)*item["max"])))


def midi_to_physical(item, value, level=False):
    if item["kind"] == "switch":
        return value
    if level:
        from .protocol import cc_to_db
        return round(cc_to_db(value), 2)
    if not item["physical"]:
        return value
    low, high = item["physical"]
    return round(low+(high-low)*value/item["max"], 2)

