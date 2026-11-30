import asyncio
import json
import logging
from pathlib import Path
import uuid
import os
import time
import math
from .parameters import CATALOG, TARGET_NAMES

from aiohttp import ClientSession
from . import __version__

LOG = logging.getLogger(__name__)

class MqttBridge:
    def __init__(self, state, controller, data_dir, options=None):
        self.state, self.controller = state, controller
        self.options = options or {}
        self.discovery_prefix = self.options.get("mqtt_discovery_prefix", "homeassistant")
        self.availability_signature = None
        path = Path(data_dir) / "instance_id"
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            path.write_text(uuid.uuid4().hex[:12])
        self.instance = path.read_text().strip()
        self.base = "flow8_control/" + self.instance
        self.client = None
        self.loop = None
        self.commands = asyncio.Queue(maxsize=100)
        self.publish_revision = 0

    async def settings(self):
        if self.options.get("mqtt_host"):
            return dict(host=self.options["mqtt_host"], port=self.options.get("mqtt_port", 1883),
                        username=self.options.get("mqtt_username", ""),
                        password=os.environ.get("FLOW8_MQTT_PASSWORD", self.options.get("mqtt_password", "")),
                        ssl=self.options.get("mqtt_tls", False))
        token = os.environ.get("SUPERVISOR_TOKEN")
        if not token:
            return None
        async with ClientSession() as session:
            async with session.get("http://supervisor/services/mqtt",
                                   headers={"Authorization": "Bearer " + token},
                                   timeout=10) as response:
                response.raise_for_status()
                result = await response.json()
                if result.get("result") != "ok":
                    raise RuntimeError("MQTT service unavailable")
                return result["data"]

    def publish_discovery(self):
        device = {"identifiers": ["flow8_control_" + self.instance], "name": "FLOW 8 Control",
                  "manufacturer": "Behringer", "model": "FLOW 8", "sw_version": __version__}
        def publish(domain, key, config, feedback=False, control=False, known=None, ble=False):
            entity_device = dict(device)
            target = next((t for t in CATALOG if key.startswith(t + "_")), None)
            if key.endswith("_connection"):
                target = None
            if key.startswith("snapshot_"):
                target = "snapshots"
            if key.startswith("phones_"):
                target = "phones"
            if target:
                entity_device["child_device"] = {
                    "identifiers": ["flow8_control_" + self.instance + "_" + target],
                    "name": (target.upper() + " · " + TARGET_NAMES[target]) if target.startswith("ch") else TARGET_NAMES.get(target, {"phones":"PHONES", "snapshots":"Snapshots"}.get(target, target))}
            availability = [{"topic": self.base + "/bridge"}]
            if feedback:
                availability.append({"topic": self.base + "/feedback"})
            if control:
                availability.append({"topic": self.base + "/control"})
            if known:
                availability.append({"topic": self.base + "/known/" + known})
            if ble:
                availability.append({"topic": self.base + "/ble_feedback"})
            config.update({"unique_id": self.instance + "_" + key, "device": entity_device,
                           "availability": availability, "availability_mode": "all"})
            self.client.publish(f"{self.discovery_prefix}/{domain}/{self.instance}/{key}/config",
                                json.dumps(config, ensure_ascii=False), qos=1, retain=True)
        for key, level in self.state.levels.items():
            publish("number", key + "_level", {
                "name": level["name"] + ": MIDI level", "min": 0, "max": 127, "step": 1,
                "mode": "slider", "optimistic": False,
                "command_topic": f"{self.base}/level/{key}/set",
                "state_topic": f"{self.base}/level/{key}/state", "retain": False}, True, True)
            publish("sensor", key + "_db", {
                "name": level["name"] + ": dB", "unit_of_measurement": "dB",
                "state_topic": f"{self.base}/level/{key}/db"}, True)
        buttons = [(f"snapshot_{i}", f"Snapshot {i}", {"op": "snapshot", "slot": i})
                   for i in range(1, 16)]
        buttons += [("all_mute", "Mute all", {"op": "all_mute"}),
                    ("clear_solo", "Clear all Solo", {"op": "clear_solo"}),
                    ("sync", "Read state", {"op": "sync"}),
                    ("inputs_mute_on", "Mute inputs (save previous)", {"op":"input_mute_group", "value":True}),
                    ("inputs_mute_restore", "Restore previous input Mute", {"op":"input_mute_group", "value":False})]
        for key in ("ch1", "ch2", "usb"):
            for value in (True, False):
                suffix = "on" if value else "off"
                buttons.append((key + "_mute_" + suffix, f"{key.upper()} Mute {suffix}",
                                {"op": "mute", "target": key, "value": value}))
                if key != "usb":
                    buttons.append((key + "_48v_" + suffix, f"{key.upper()} +48V {suffix}",
                                    {"op": "phantom", "target": key, "value": value}))
        for key, name, command in buttons:
            publish("button", key, {"name": name, "command_topic": self.base + "/command",
                                   "payload_press": json.dumps(command), "retain": False})

        publish("number", "phones_level", {"name": "PHONES · положение", "min": 0,
            "max": 100, "step": .1, "unit_of_measurement": "%", "mode": "slider",
            "icon": "mdi:headphones", "optimistic": False, "retain": False,
            "command_topic": self.base + "/phones/set", "state_topic": self.base + "/phones/state"}, ble=True)
        publish("sensor", "phones_db", {"name": "PHONES · уровень", "unit_of_measurement": "dB",
            "icon": "mdi:headphones", "state_topic": self.base + "/phones/db"}, ble=True)
        for target in ("ch5", "ch6"):
            for side in ("left", "right"):
                publish("binary_sensor", target + "_" + side + "_connected", {
                    "name": TARGET_NAMES[target] + ": разъём " + ("L" if side == "left" else "R"),
                    "icon": "mdi:audio-input-stereo-minijack", "payload_on": "ON", "payload_off": "OFF",
                    "state_topic": f"{self.base}/ports/{target}/{side}"}, ble=True)
        for slot in range(1, 16):
            base = f"{self.base}/snapshot/{slot}"
            publish("text", f"snapshot_{slot}_name", {"name": f"Snapshot {slot} · имя",
                "command_topic": base + "/name/set", "state_topic": base + "/name/state",
                "min": 1, "max": 20, "optimistic": False, "retain": False}, ble=True)
            for op, label in (("snapshot_save", "сохранить текущие настройки"),
                              ("snapshot_delete", "очистить")):
                publish("button", f"snapshot_{slot}_{op}", {
                    "name": f"Snapshot {slot} · {label}", "enabled_by_default": False,
                    "command_topic": self.base + "/command", "retain": False,
                    "payload_press": json.dumps({"op": op, "slot": slot, "confirm": True})}, ble=True)

        # Advanced parameters use the same validated command path as the UI.
        for target, items in CATALOG.items():
            for parameter, item in items.items():
                if parameter == "level" and target in self.state.levels:
                    continue  # Keep the established entity IDs of 0.8 installations.
                base = f"{self.base}/parameter/{target}/{parameter}"
                key = target + "_" + parameter
                config = {"name": TARGET_NAMES[target] + ": " + item["label"],
                          "command_topic": base + "/set", "state_topic": base + "/state",
                          "optimistic": False, "retain": False}
                if item["kind"] == "switch":
                    config.update(payload_on="ON", payload_off="OFF", state_on="ON", state_off="OFF")
                    publish("switch", key, config, True, True, target + "/" + parameter)
                elif item["kind"] == "select":
                    config["options"] = [str(n) for n in range(item["min"], item["max"] + 1)]
                    publish("select", key, config, True, True)
                else:
                    config.update(min=item["min"], max=item["max"], step=1, mode="box")
                    config["name"] += " · MIDI" if item["max"] == 127 else ""
                    publish("number", key, config, True, True)
                if item["physical"]:
                    sensor = {"name": TARGET_NAMES[target] + ": " + item["label"] + " · value",
                              "state_topic": base + "/value"}
                    if item["unit"]:
                        sensor["unit_of_measurement"] = item["unit"]
                    publish("sensor", key + "_value", sensor, True, known=target + "/" + parameter)
        for kind in ("usb", "ble", "mqtt", "feedback"):
            publish("binary_sensor", kind + "_connection", {
                "name": kind.upper() + " connection", "entity_category": "diagnostic",
                "device_class": "connectivity", "state_topic": self.base + "/connection/" + kind,
                "payload_on": "ON", "payload_off": "OFF"})
        for name, command in (("tap", {"op":"tap"}), ("fx_mute_on", {"op":"fx_mute","value":True}),
                              ("fx_mute_off", {"op":"fx_mute","value":False})):
            publish("button", name, {"name": name.replace("_", " "),
                    "command_topic": self.base + "/command", "payload_press": json.dumps(command), "retain": False}, control=True)

    def enqueue(self, topic, payload):
        try:
            self.commands.put_nowait((topic, payload, time.monotonic()))
        except asyncio.QueueFull:
            LOG.warning("MQTT command queue full; command dropped")

    async def run(self):
        import paho.mqtt.client as mqtt
        self.loop = asyncio.get_running_loop()
        while True:
            try:
                settings = await self.settings()
                if settings is None:
                    LOG.info("No Supervisor MQTT service; web control remains available")
                    return
                break
            except Exception as error:
                LOG.warning("Waiting for MQTT service: %s", type(error).__name__)
                await asyncio.sleep(10)
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,
                             client_id="flow8-control-" + self.instance)
        self.client = client
        client.username_pw_set(settings["username"], settings["password"])
        if settings.get("ssl"):
            client.tls_set()
        client.will_set(self.base + "/bridge", "offline", qos=1, retain=True)

        def connected(client, userdata, flags, code, properties):
            if code.is_failure:
                return
            client.subscribe(self.base + "/command", qos=0)
            client.subscribe(self.base + "/level/+/set", qos=0)
            client.subscribe(self.base + "/parameter/+/+/set", qos=0)
            client.subscribe(self.base + "/phones/set", qos=0)
            client.subscribe(self.base + "/snapshot/+/name/set", qos=0)
            client.subscribe(self.discovery_prefix + "/status", qos=0)
            self.loop.call_soon_threadsafe(self.on_connected)
        def disconnected(client, userdata, flags, code, properties):
            self.loop.call_soon_threadsafe(self.state.connected, "mqtt", False)
        def message(client, userdata, message):
            if message.topic == self.discovery_prefix + "/status":
                if message.payload == b"online":
                    self.loop.call_soon_threadsafe(self.on_connected)
                return
            if message.retain:
                LOG.warning("Retained MQTT command ignored")
                return
            if len(message.payload) <= 2048:
                self.loop.call_soon_threadsafe(self.enqueue, message.topic, bytes(message.payload))
        client.on_connect, client.on_disconnect, client.on_message = connected, disconnected, message
        client.reconnect_delay_set(1, 30)
        client.connect_async(settings["host"], settings["port"], keepalive=30)
        client.loop_start()
        workers = [asyncio.create_task(self.consume()), asyncio.create_task(self.publish_states())]
        try:
            await asyncio.gather(*workers)
        finally:
            for worker in workers:
                worker.cancel()
            await asyncio.gather(*workers, return_exceptions=True)
            if client.is_connected():
                client.publish(self.base + "/bridge", "offline", retain=True)
            client.disconnect()
            await asyncio.to_thread(client.loop_stop)

    def on_connected(self):
        self.state.connected("mqtt", True)
        self.publish_revision += 1
        self.publish_discovery()
        self.client.publish(self.base + "/bridge", "online", retain=True)
        LOG.info("MQTT discovery published")

    async def consume(self):
        while True:
            topic, payload, received = await self.commands.get()
            try:
                if time.monotonic() - received > 3:
                    raise ValueError("Expired MQTT command discarded")
                if topic == self.base + "/phones/set":
                    value = float(payload)
                    if not math.isfinite(value) or not 0 <= value <= 100:
                        raise ValueError("PHONES position must be 0..100 percent")
                    command = {"op": "phones", "value": round(value * 255 / 100)}
                elif topic.startswith(self.base + "/snapshot/"):
                    _, slot, _, _ = topic[len(self.base)+1:].split("/")
                    command = {"op": "snapshot_rename", "slot": int(slot), "name": payload.decode("utf-8")}
                elif topic.startswith(self.base + "/parameter/"):
                    _, target, parameter, suffix = topic[len(self.base)+1:].split("/")
                    item = CATALOG[target][parameter]
                    text = payload.decode("utf-8")
                    value = (text == "ON") if item["kind"] == "switch" and text in ("ON", "OFF") else float(text)
                    command = dict(op="parameter", target=target, parameter=parameter, value=value)
                elif topic == self.base + "/command":
                    command = json.loads(payload)
                else:
                    key = topic[len(self.base + "/level/"):].split("/")[0]
                    command = {"op": "level", "target": key, "value": float(payload)}
                await self.controller.command(command)
            except (ValueError, OSError, TypeError, KeyError) as error:
                LOG.warning("MQTT command rejected: %s", error)
            finally:
                self.commands.task_done()

    async def publish_states(self):
        previous = None
        while True:
            if self.client.is_connected():
                fresh = self.state.fresh
                known = tuple((t, p, v is not None) for t, values in self.state.parameters.items() for p, v in values.items())
                availability = (fresh, self.state.connection["usb"], self.state.ble_fresh, known, self.publish_revision)
                if availability != self.availability_signature:
                    self.client.publish(self.base + "/feedback", "online" if fresh else "offline", retain=True)
                    self.client.publish(self.base + "/control", "online" if self.state.connection["usb"] else "offline", retain=True)
                    self.client.publish(self.base + "/ble_feedback", "online" if self.state.ble_fresh else "offline", retain=True)
                    for target, parameter, present in known:
                        self.client.publish(f"{self.base}/known/{target}/{parameter}", "online" if present else "offline", retain=True)
                    self.availability_signature = availability
                for kind in ("usb", "ble", "mqtt", "feedback"):
                    connected = fresh if kind == "feedback" else self.state.connection[kind]
                    self.client.publish(self.base + "/connection/" + kind, "ON" if connected else "OFF")
                ble_signature = (self.state.phones["raw"], tuple(self.state.snapshot_names),
                                 tuple((t, tuple(p.items())) for t, p in self.state.ports.items()), self.publish_revision)
                if self.state.ble_fresh and ble_signature != getattr(self, "ble_signature", None):
                    raw = self.state.phones["raw"]
                    if raw is not None:
                        self.client.publish(self.base + "/phones/state", str(round(raw * 100 / 255, 1)))
                        self.client.publish(self.base + "/phones/db", str(self.state.phones["db"]))
                    for target in ("ch5", "ch6"):
                        for side, connected in self.state.ports[target].items():
                            if connected is not None:
                                self.client.publish(f"{self.base}/ports/{target}/{side}", "ON" if connected else "OFF")
                    if self.state.snapshot_names_known:
                        for slot, name in enumerate(self.state.snapshot_names, 1):
                            self.client.publish(f"{self.base}/snapshot/{slot}/name/state", name or "")
                    self.ble_signature = ble_signature
                # Meter packets and command history do not republish hundreds of parameters.
                signature = (self.state.last_sync, self.publish_revision)
                if signature != previous:
                    for key, level in self.state.levels.items():
                        if level["cc"] is not None:
                            self.client.publish(f"{self.base}/level/{key}/state", str(level["cc"]))
                            self.client.publish(f"{self.base}/level/{key}/db", str(level["db"]))
                    for target, values in self.state.parameters.items():
                        for parameter, entry in values.items():
                            if entry is None:
                                continue
                            base = f"{self.base}/parameter/{target}/{parameter}"
                            value = entry["midi"]
                            payload = ("ON" if value else "OFF") if isinstance(value, bool) else str(value)
                            self.client.publish(base + "/state", payload)
                            self.client.publish(base + "/value", str(entry["value"]))
                    previous = signature
            await asyncio.sleep(1)

