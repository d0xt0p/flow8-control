import asyncio
import logging
from .model import validate
from .protocol import cc, snapshot, midi_channel, cc_to_db
from .parameters import parameter_packet
from .parameters import INPUTS
from .ble_protocol import SNAPSHOT_KINDS

LOG = logging.getLogger(__name__)

class Controller:
    def __init__(self, state, hardware=None):
        self.state, self.hardware = state, hardware
        self.lock = asyncio.Lock()
        self.feedback_timeout = 8

    async def command(self, raw):
        command = validate(raw)
        async with self.lock:
            if command["op"] == "snapshot_save" and command["name"] is None:
                command["name"] = self.state.snapshot_names[command["slot"]-1] or f"Snapshot {command['slot']}"
            if command["op"] == "snapshot_rename" and self.state.snapshot_names_known and not self.state.snapshot_names[command["slot"]-1]:
                raise ValueError("Empty snapshot slot: save current settings before renaming")
            if command["op"] == "snapshot" and self.state.snapshot_names_known and not self.state.snapshot_names[command["slot"]-1]:
                raise ValueError("Cannot load an empty snapshot slot")
            if command["op"] == "phantom" and self.state.input_mute_restore is not None:
                self.state.input_mute_restore[command["target"]] = True
            if command["op"] == "input_mute_group":
                await self.input_mute_group(command["value"])
                self.state.record(command)
                return {"accepted": True, "command": command}
            if self.state.demo:
                self.demo_command(command)
            else:
                await self.hardware_command(command)
            if command["op"] == "fx_mute":
                self.state.fx_mute_requested = command["value"]
            if command["op"] in ("snapshot", "all_mute"):
                self.state.input_mute_restore = None
            if command["op"] == "all_mute":
                self.state.fx_mute_requested = True
            if self.state.input_mute_restore is not None and command["op"] in ("mute", "phantom"):
                # Explicit per-channel intent takes precedence over group restore.
                self.state.input_mute_restore[command["target"]] = True if command["op"] == "phantom" else command["value"]
            self.state.record(command)
        return {"accepted": True, "command": command,
                "confirmed": not self.state.demo and (command["op"] == "phones" or command["op"] in SNAPSHOT_KINDS),
                "simulated": self.state.demo,
                "note": "DEMO simulation" if self.state.demo else "Mixer confirmed BLE operation"
                        if command["op"] == "phones" or command["op"] in SNAPSHOT_KINDS
                        else "Command accepted; state is confirmed only by a hardware dump"}

    async def input_mute_group(self, enabled):
        if not self.state.fresh:
            raise OSError("Fresh mixer feedback is required for group Mute")
        if any(self.state.parameters[t].get("mute") is None for t in INPUTS):
            raise OSError("All input Mute states must be known before group Mute")
        if enabled:
            if self.state.input_mute_restore is not None:
                return  # Repeated ON must not overwrite the original mute states.
            entries = {t: self.state.parameters[t].get("mute") for t in INPUTS}
            if any(e is None or type(e.get("value")) is not bool for e in entries.values()):
                raise OSError("All input Mute states must be known before group Mute")
            self.state.input_mute_restore = {t: e["value"] for t, e in entries.items()}
            desired = {t: True for t in INPUTS}
        else:
            if self.state.input_mute_restore is None:
                raise ValueError("No saved group Mute state in this session; use individual Mute controls")
            desired = dict(self.state.input_mute_restore)
        self.state.touch()  # Keep recovery available if a MIDI write fails part-way.
        if self.state.demo:
            for target, value in desired.items():
                self.state.set_parameter(target, "mute", value)
        else:
            await self.hardware.send(b"".join(cc(midi_channel(t), 5, 127 if v else 0) for t, v in desired.items()))
            self.hardware.refresh.set()
        if not enabled:
            self.state.input_mute_restore = None
        self.state.touch()

    async def hardware_command(self, command):
        op = command["op"]
        if op == "sync":
            self.hardware.refresh.set()
            return
        if op == "phones" or op in SNAPSHOT_KINDS:
            if not self.state.ble_fresh:
                raise OSError("Fresh BLE feedback is required for this command")
            try:
                async with asyncio.timeout(12):
                    await self.hardware.send_ble(command)
            except TimeoutError as error:
                self.hardware.refresh.set()
                raise OSError("BLE operation timed out; result unknown. Read state before retrying.") from error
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
        if command["op"] == "phones":
            self.state.update_phones(command["value"])
        elif command["op"] in SNAPSHOT_KINDS:
            self.state.snapshot_names[command["slot"]-1] = None if command["op"] == "snapshot_delete" else command["name"]
            self.state.touch()
        elif command["op"] == "parameter":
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
            self.state.last_loaded_slot = slot
            self.state.update({key: {"cc": max(0, 108 - slot * 3 - i * 4),
                                    "db": round(cc_to_db(max(0, 108 - slot * 3 - i * 4)), 2)}
                               for i, key in enumerate(self.state.levels)})


