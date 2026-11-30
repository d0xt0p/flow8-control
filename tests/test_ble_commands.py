import asyncio
from functools import wraps
from types import SimpleNamespace

import pytest

from backend.ble_protocol import decode_full_state
from backend.controller import Controller
from backend.model import State, validate
from backend.transport import Hardware
from test_ble_protocol import state_payload


def async_test(function):
    @wraps(function)
    def run(*args, **kwargs):
        return asyncio.run(function(*args, **kwargs))
    return run


class Mixer:
    connected = True

    def __init__(self, hardware, echo=True, apply=True):
        self.hardware, self.echo, self.apply = hardware, echo, apply
        self.raw = 192
        self.writes = []

    async def write(self, kind, payload=b""):
        self.writes.append((kind, payload))
        if kind == 6:
            if self.apply:
                self.raw = payload[2]
            if self.echo:
                self.hardware.receive_ble(kind, payload)
        elif kind == 0x37:
            data = bytearray(state_payload())
            data[-9] = self.raw
            self.hardware.receive_ble(0x38, data)
        elif kind in (0x19, 0x32, 0x12) and self.echo:
            self.hardware.receive_ble(kind, payload)


def setup(tmp_path, **options):
    state = State()
    state.connected("ble", True)
    state.apply_ble_state(decode_full_state(state_payload()))
    hardware = Hardware(state, {}, tmp_path)
    hardware.ble_timeout = .1
    hardware.ble = Mixer(hardware, **options)
    return state, hardware, Controller(state, hardware)


@async_test
async def test_phones_requires_readback_after_echo_and_does_not_need_usb(tmp_path):
    state, hardware, controller = setup(tmp_path)
    assert not state.fresh and not state.connection["usb"]
    result = await controller.command({"op": "phones", "value": 190})
    assert result["confirmed"] and state.phones["raw"] == 190
    assert hardware.ble.writes == [(6, bytes((9, 9, 190))), (0x37, b"")]
    assert hardware.ble_pending is None


@async_test
async def test_acknowledgement_without_applied_level_does_not_report_success(tmp_path):
    state, hardware, controller = setup(tmp_path, apply=False)
    with pytest.raises(OSError, match="result unknown"):
        await controller.command({"op": "phones", "value": 190})
    assert state.phones["raw"] == 192
    assert not state.commands
    assert hardware.ble_pending is None


@async_test
async def test_snapshot_no_echo_does_not_optimistically_change_name(tmp_path):
    state, hardware, controller = setup(tmp_path, echo=False)
    with pytest.raises(OSError, match="result unknown"):
        await controller.command({"op": "snapshot_save", "slot": 15, "name": "Test", "confirm": True})
    assert state.snapshot_names[14] is None and not state.commands


@async_test
async def test_snapshot_save_rename_clear_correlates_responses_and_serializes(tmp_path):
    state, hardware, controller = setup(tmp_path)
    await asyncio.gather(
        controller.command({"op": "snapshot_save", "slot": 15, "name": "One", "confirm": True}),
        controller.command({"op": "snapshot_rename", "slot": 15, "name": "Two"}),
    )
    assert state.snapshot_names[14] == "Two"
    assert [kind for kind, _ in hardware.ble.writes] == [0x19, 7, 0x32, 7]
    assert all(n is None for n in state.snapshot_names[:4])
    await controller.command({"op": "snapshot_delete", "slot": 15, "confirm": True})
    assert state.snapshot_names[14] is None


@async_test
async def test_mismatched_ack_cannot_finish_pending_command(tmp_path):
    state, hardware, _ = setup(tmp_path, echo=False)
    task = asyncio.create_task(hardware.send_ble({"op": "phones", "value": 190}))
    await asyncio.sleep(0)
    hardware.receive_ble(6, bytes((9, 9, 191)))
    assert not task.done()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert hardware.ble_pending is None


def test_write_confirmation_and_stale_ble_guard(tmp_path):
    for op in ("snapshot_save", "snapshot_delete"):
        with pytest.raises(ValueError, match="confirmation"):
            validate({"op": op, "slot": 5, "name": "Test"})
    state, hardware, _ = setup(tmp_path)
    state.connected("ble", False)
    assert not state.view()["phones"]["fresh"] and not state.ble_fresh


@async_test
async def test_demo_ble_controls_are_simulated_without_constructing_hardware():
    state = State(demo=True)
    state.init_demo()
    controller = Controller(state)
    result = await controller.command({"op": "phones", "value": 180})
    assert result["simulated"] and not result["confirmed"]
    assert state.phones["raw"] == 180
    await controller.command({"op": "snapshot_delete", "slot": 15, "confirm": True})
    assert state.snapshot_names[14] is None


@async_test
async def test_authenticated_but_silent_connection_reconnects_and_cleans_up(monkeypatch, tmp_path):
    from backend.ble_protocol import encode_frames
    from backend.protocol import AUTH
    class SilentMixer:
        connected = True
        closed = False
        def __init__(self, device, receive, lost):
            self.receive = receive
        async def __aenter__(self):
            return self
        async def __aexit__(self, *_):
            SilentMixer.closed = True
            self.connected = False
        async def write_packets(self, packets):
            assert packets == [AUTH]
            self.receive(encode_frames(0x36)[0])
        async def write(self, kind, payload=b''):
            pass  # Authentication succeeds; full-state requests never receive replies.
    monkeypatch.setattr('backend.bluez.BluezConnection', SilentMixer)
    state = State(timeout=.02)
    hardware = Hardware(state, {'poll_interval': .01}, tmp_path)
    with pytest.raises(OSError, match='response expired'):
        await asyncio.wait_for(hardware.session(SimpleNamespace(address='00:11:22:33:44:55')), 1)
    assert SilentMixer.closed and hardware.ble is None
    assert not state.connection['ble'] and not state.ble_fresh
