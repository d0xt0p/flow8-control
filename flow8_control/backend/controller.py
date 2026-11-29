import asyncio
import logging
from .model import validate
from .protocol import cc, snapshot, midi_channel, cc_to_db
from .parameters import parameter_packet

LOG = logging.getLogger(__name__)

class Controller:
    def __init__(self, state, hardware=None):
        self.state, self.hardware = state, hardware
        self.lock = asyncio.Lock()
        self.feedback_timeout = 8

    async def command(self, raw):
        command = validate(raw)
        async with self.lock:
            if self.state.demo:
                self.demo_command(command)
            else:
                await self.hardware_command(command)
            self.state.record(command)
        return {"accepted": True, "command": command,
                "note": "Command accepted; state is confirmed only by a hardware dump"}

    async def hardware_command(self, command):
        op = command["op"]
        if op == "sync":
            self.hardware.refresh.set()
            return
        if not self.state.fresh and not (op == "all_mute" or op == "mute" and command["value"]):
            raise OSError("Fresh mixer feedback is required for this command")
        if op == "level":
            data = cc(midi_channel(command["target"]), 7, command["value"])
        elif op == "parameter":
            data = parameter_packet(command)
        elif op == "tap":
            data = bytes.fromhex("9f 00 7f")
        elif op == "fx_mute":
            data = cc(16, 1, 127 if command["value"] else 0)
        elif op in ("mute", "solo", "phantom"):
            channel = midi_channel(command["target"])
            if op == "phantom":
                if not self.state.fresh:
                    raise OSError("48 V requires fresh mixer feedback")
                requested_at = self.state.last_sync
                await self.hardware.send(cc(channel, 5, 127))
                self.hardware.refresh.set()
                async with asyncio.timeout(self.feedback_timeout):
                    while not (self.state.fresh and self.state.last_sync > requested_at and
                               self.state.parameters[command["target"]].get("mute") is not None and
                               self.state.parameters[command["target"]]["mute"]["value"] is True):
                        await asyncio.sleep(.05)
                await asyncio.sleep(.3)
            data = cc(channel, {"mute": 5, "solo": 6, "phantom": 12}[op],
                      127 if command["value"] else 0)
        elif op == "snapshot":
            data = snapshot(command["slot"])
        elif op == "all_mute":
            data = b"".join(cc(channel, 5, 127) for channel in range(1, 8)) + cc(16, 1, 127)
        elif op == "clear_solo":
            data = b"".join(cc(channel, 6, 0) for channel in range(1, 8))
        else:
            raise ValueError("Unsupported command")
        await self.hardware.send(data)
        self.hardware.refresh.set()
        if op == "phantom":
            requested_at = self.state.last_sync
            async with asyncio.timeout(self.feedback_timeout):
                while not (self.state.fresh and self.state.last_sync > requested_at and
                           self.state.parameters[command["target"]].get("phantom") is not None and
                           self.state.parameters[command["target"]]["phantom"]["value"] == command["value"]):
                    await asyncio.sleep(.05)
        LOG.info("Command sent: %s", command)

    def demo_command(self, command):
        # Simulated state is always labeled DEMO, never hardware feedback.
        if command["op"] == "parameter":
            self.state.set_parameter(command["target"], command["parameter"], command["value"])
        elif command["op"] in ("mute", "solo", "phantom"):
            if command["op"] == "phantom":
                self.state.set_parameter(command["target"], "mute", True)
            self.state.set_parameter(command["target"], command["op"], command["value"])
        elif command["op"] == "all_mute":
            for target in [f"ch{i}" for i in range(1, 7)] + ["usb"]:
                self.state.set_parameter(target, "mute", True)
        elif command["op"] == "clear_solo":
            for target in [f"ch{i}" for i in range(1, 7)] + ["usb"]:
                self.state.set_parameter(target, "solo", False)
        elif command["op"] == "level":
            value = command["value"]
            self.state.update({command["target"]: {"cc": value, "db": round(cc_to_db(value), 2)}})
        elif command["op"] == "snapshot":
            slot = command["slot"]
            self.state.update({key: {"cc": max(0, 108 - slot * 3 - i * 4),
                                    "db": round(cc_to_db(max(0, 108 - slot * 3 - i * 4)), 2)}
                               for i, key in enumerate(self.state.levels)})

