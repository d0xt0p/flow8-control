import asyncio
import math
import struct

import pytest

from backend.parameters import CATALOG, parameter_packet
from backend.model import State, validate
from backend.controller import Controller
from backend.feedback import decode_parameters, parse_meter_packet, parse_snapshot_names, MAP
from test_protocol import fixture_dump


@pytest.mark.parametrize("target,parameter,value,expected", [
    ("ch1", "gain", 64, "b0 08 40"), ("usb", "eq_low", 80, "b6 01 50"),
    ("ch6", "send_mon2", 23, "b5 0f 17"), ("main", "eq_16000", 90, "b7 13 5a"),
    ("mon2", "limiter", 12, "b9 08 0c"), ("fx1", "level", 80, "ba 07 50"),
    ("fx2", "preset", 16, "ce 10"), ("fx1", "param2", True, "bd 02 7f")])
def test_parameter_wire_commands(target, parameter, value, expected):
    command = validate(dict(op="parameter", target=target, parameter=parameter, value=value))
    assert parameter_packet(command) == bytes.fromhex(expected)


@pytest.mark.parametrize("command", [
    dict(op="parameter", target="usb", parameter="gain", value=20),
    dict(op="parameter", target="main", parameter="phantom", value=True),
    dict(op="parameter", target="ch1", parameter="compressor", value=101),
    dict(op="parameter", target="fx1", parameter="preset", value=17),
    dict(op="parameter", target="ch1", parameter="gain", value=math.nan),
    dict(op="parameter", target="ch1", parameter="phantom", value=1),
])
def test_invalid_or_unsupported_parameter_rejected(command):
    with pytest.raises(ValueError): validate(command)


def test_phantom_generic_path_cannot_bypass_interlock():
    assert validate(dict(op="parameter", target="ch1", parameter="phantom", value=True)) == dict(op="phantom", target="ch1", value=True)


def test_stale_feedback_blocks_gain_increase_but_allows_emergency_mute():
    async def scenario():
        class Hardware:
            refresh = asyncio.Event()
            messages = []
            async def send(self, data): self.messages.append(data)
        hw = Hardware()
        controller = Controller(State(), hw)
        with pytest.raises(OSError): await controller.command(dict(op="level", target="usb", value=99))
        await controller.command(dict(op="mute", target="usb", value=True))
        assert hw.messages == [bytes.fromhex("b6 05 7f")]
    asyncio.run(scenario())


def test_phantom_never_sends_power_without_a_new_mute_confirmation():
    async def scenario():
        class Hardware:
            refresh = asyncio.Event()
            messages = []
            async def send(self, data): self.messages.append(data)
        state = State();state.update({})
        state.parameters["ch1"]["mute"] = {"value":True,"midi":True}  # Old feedback is insufficient.
        hw = Hardware();controller = Controller(state, hw);controller.feedback_timeout = .03
        with pytest.raises(TimeoutError):
            await controller.command(dict(op="phantom",target="ch1",value=True))
        assert hw.messages == [bytes.fromhex("b0 05 7f")]
    asyncio.run(scenario())


def test_parameters_decode_independently_and_unknown_mon2_not_aliased():
    data = bytearray(fixture_dump())
    data[MAP["CHANNEL_MUTES"][0]] = 1
    data[MAP["CHANNEL_PHANTOMS"][0]] = 0
    data[MAP["CHANNEL_SOLOS"][0]] = 99  # Invalid is unknown, not true.
    result = decode_parameters(bytes(data))
    assert result["ch1"]["mute"]["value"] is True
    assert result["ch1"]["phantom"]["value"] is False
    assert result["ch1"]["solo"] is None
    assert result["mon2"]["eq_1000"] is None
    assert result["main"]["level"]["value"] == -12.5


def test_packet_checksums_and_no_invented_meter_scale():
    raw = bytes([0x22,1]+[0]*17)
    packet = raw+bytes([sum(raw)%256])
    result = parse_meter_packet(packet)
    assert not result["calibrated"] and result["left_db"] is None and result["clip_left"] is None
    with pytest.raises(ValueError): parse_meter_packet(packet[:-1]+b"\xff")
    raw = b"\x27\x01\x03One\x00\x03Two"
    names = parse_snapshot_names(raw+bytes([sum(raw)%256]))
    assert names[:3] == ["One",None,"Two"] and len(names) == 15
    raw = b"\x27\x01\x04x"
    with pytest.raises(ValueError): parse_snapshot_names(raw+bytes([sum(raw)%256]))


def test_demo_parameters_never_claim_hardware_feedback():
    state = State(True);state.init_demo()
    assert all(entry["source"] == "demo" for values in state.parameters.values() for entry in values.values())
