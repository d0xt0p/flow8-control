import time
from .protocol import midi_channel, integer
from .parameters import CATALOG, midi_to_physical, validate_parameter

NAMES = {"ch1": "MIC 1", "ch2": "MIC 2", "ch3": "INPUT 3", "ch4": "INPUT 4",
         "ch5": "5 / 6", "ch6": "7 / 8", "usb": "USB / BT",
         "main": "MAIN", "mon1": "MON 1", "mon2": "MON 2"}

class State:
    def __init__(self, demo=False, timeout=40):
        self.demo = demo
        self.timeout = timeout
        self.levels = {key: {"name": name, "db": None, "cc": None}
                       for key, name in NAMES.items()}
        self.connection = {"usb": False, "ble": False, "mqtt": False}
        self.last_sync = None
        self.sync_clock = None
        self.commands = []
        self.fx_mute_requested = None
        self.input_mute_restore = None
        self.error = None
        self.revision = 0
        self.parameters = {target: {key: None for key in items} for target, items in CATALOG.items()}
        self.snapshot_names = [None] * 15
        self.meters = dict(raw=None, calibrated=False, left_db=None, right_db=None, clip_left=None, clip_right=None)
        self.meter_clock = None
        self.meter_timestamp = None

    def touch(self):
        self.revision += 1

    def connected(self, kind, value):
        if self.connection[kind] != value:
            self.connection[kind] = value
            self.touch()

    def update(self, levels):
        for key, value in levels.items():
            self.levels[key].update(value)
            self.parameters[key]["level"] = dict(value=self.levels[key]["db"], midi=self.levels[key]["cc"], source="demo" if self.demo else "dump", confidence="demo" if self.demo else "validated")
        self.last_sync = time.time()
        self.sync_clock = time.monotonic()
        self.error = None
        self.touch()

    @property
    def fresh(self):
        return self.sync_clock is not None and time.monotonic() - self.sync_clock < self.timeout

    def apply_dump(self, data):
        from .protocol import parse_dump
        from .feedback import decode_parameters, decode_channel_names
        parameters = decode_parameters(data)
        names = decode_channel_names(data)
        self.update(parse_dump(data))
        self.parameters = parameters
        for key, name in names.items():
            self.levels[key]["name"] = name

    def set_parameter(self, target, parameter, value):
        item = CATALOG[target][parameter]
        physical = midi_to_physical(item, value, parameter == "level" or parameter.startswith("send_"))
        self.parameters[target][parameter] = dict(value=physical, midi=value, source="demo", confidence="demo")
        if parameter == "level" and target in self.levels:
            self.update({target: dict(cc=value, db=physical)})
        else:
            self.update({})

    def init_demo(self):
        for target, items in CATALOG.items():
            for key, item in items.items():
                value = False if item["kind"] == "switch" else item["min"] if key == "preset" else 0 if key.startswith("send_") else 64
                if key == "level" and target in self.levels:
                    value = self.levels[target]["cc"] or 0
                self.set_parameter(target, key, min(value, item["max"]) if type(value) is int else value)
        self.snapshot_names = [f"DEMO {i}" for i in range(1, 16)]

    def update_meters(self, values):
        self.meters = values
        self.meter_clock = time.monotonic()
        self.meter_timestamp = time.time()
        self.touch()

    def record(self, command):
        # This is a command history, never a substitute for hardware state.
        self.commands.insert(0, {**command, "at": time.time()})
        self.commands = self.commands[:12]
        self.touch()

    def view(self):
        return {"mode": "demo" if self.demo else "hardware",
                "connection": self.connection, "fresh": self.fresh,
                "last_sync": self.last_sync, "levels": self.levels,
                "commands": self.commands, "error": self.error,
                "mute_groups": {"fx_requested": self.fx_mute_requested,
                                "inputs_restore_available": self.input_mute_restore is not None},
                "parameters": self.parameters, "catalog": CATALOG,
                "snapshot_names": self.snapshot_names,
                "meters": {**self.meters, "at": self.meter_timestamp, "fresh": self.meter_clock is not None and time.monotonic()-self.meter_clock < 2 and self.connection["ble"]},
                "capabilities": {"level_feedback": True,
                                 "mute_feedback": any(p.get("mute") is not None for p in self.parameters.values()),
                                 "phantom_feedback": any(p.get("phantom") is not None for p in self.parameters.values()),
                                 "send_feedback": any(p.get("send_mon1") is not None for p in self.parameters.values()),
                                 "phones_control": False},
                "revision": self.revision}

def validate(command):
    if not isinstance(command, dict):
        raise ValueError("Expected an object")
    op = command.get("op")
    if op == "parameter":
        return validate_parameter(command)
    if op == "level":
        target = command.get("target")
        if not isinstance(target, str):
            raise ValueError("Expected a channel name")
        midi_channel(target)
        return {"op": op, "target": target, "value": integer(command.get("value"), 0, 127)}
    if op in ("mute", "solo", "phantom"):
        target = command.get("target")
        if not isinstance(target, str):
            raise ValueError("Expected a channel name")
        channel = midi_channel(target)
        if op == "phantom" and channel not in (1, 2):
            raise ValueError("48 V is available only on CH1 and CH2")
        if op != "phantom" and channel > 7:
            raise ValueError("Mute/Solo only supported on input channels")
        value = command.get("value")
        if not isinstance(value, bool):
            raise ValueError("Expected a boolean")
        return {"op": op, "target": target, "value": value}
    if op == "snapshot":
        return {"op": op, "slot": integer(command.get("slot"), 1, 15)}
    if op in ("fx_mute", "input_mute_group"):
        if not isinstance(command.get("value"), bool):
            raise ValueError("Expected a boolean")
        return {"op": op, "value": command["value"]}
    if op in ("all_mute", "clear_solo", "sync", "tap"):
        return {"op": op}
    raise ValueError("Unsupported command")
