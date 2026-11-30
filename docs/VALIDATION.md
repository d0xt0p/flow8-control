# Validation — 1.0.0

Date: 2026-11-30. Integrated HA validation and the first native CI run passed. A final CI run covers the release version and silent-link watchdog. Results distinguish automated tests from physical checks.

## Current candidate, local

- 75 pytest checks: PASS, no warnings. Covers strict BLE frames/layout/names, all 256 PHONES values, matching replies, actual readback vs echo, timeout/cancellation, BlueZ ownership/cleanup and MQTT invalid-command recovery.
- 12 standard-library core checks: PASS.
- Standalone browser smoke: PASS; live Ingress-prefix HTTP/WebSocket run also PASS.
- Browser scenarios: short/long press suppression, MUTE restore and colours, PHONES, snapshot save/rename/clear confirmations, reconnect guards and widths 1440/600/390.
- CUA visual review: PHONES and snapshot editor dialogs verified.
- WebSocket test: catalogue sent only on bootstrap; meter-only update stays below 400 bytes and omits parameter data.
- No hardware/options/private captures are included in the public source allowlist.

## Prior real-device protocol verification

- PHONES 192 → 190 → 192, actual full-state readback and restoration.
- Snapshot slot 15 save, rename, clear; occupied 1–4 untouched.
- Physical 5L unplug/replug while source powered off; insertion message independent of ACTIVE/HIDDEN and sound.
- Candidate reuses those independently implemented wire facts; earlier isolated tests do not substitute for integrated candidate validation.

## Integrated hardware candidate, HA OS amd64

- Rebuilt and ran the whole batch in hardware mode; USB, BLE and MQTT connected and state fresh.
- PHONES through the application's HTTP command path: 192 → 190 → 192, both operations confirmed by full readback.
- Snapshot slot 15 save → rename → clear through the application, matching replies. Slot 15 restored empty; slots 1–4 unchanged.
- Compared complete levels and decoded parameters before/after: unchanged; PHONES restored.
- Restarted the app: USB/BLE/MQTT and fresh state recovered without another pairing action.
- New MQTT discovery/command semantics are covered by tests; no new native HA-entity write is claimed from this integrated session.
- CI run 46385062597: Python 3.13/3.14, browser and native amd64/aarch64 container build/start all PASS. The ARM run is a build/start test, not an ARM hardware test.

## Remaining limits

VU/CLIP calibration, MON2 processing feedback, XLR presence, per-control processing validation and physical tests of line inputs 6R/7L/8R remain incomplete. The application does not infer device models. Do not test phantom power on an unprepared microphone connection.

## Previous release record

# Validation — 0.9.0-beta.2

Date:2026-11-29. Beta1 baseline is documented in the previous release.

## Executed locally

- 56 pytest checks, including native child-device Discovery, both USB IDs, ambiguous MIDI rejection, reversible FX requests and restoring previous channel mutes: PASS.
- 12 core protocol/controller checks: PASS.
- Browser smoke against standalone preview and real DEMO HTTP/WebSocket with an Ingress prefix: PASS. Includes short MUTE ON/OFF, long group mute/restore, visible phantom control, PHONES explanation, fader layers, snapshot requests, reconnect and viewport1440/600/390.
- All15schema options have both Russian and English labels/descriptions.
- Public bundle excludes handoffs, raw hardware dumps and installation options; privacy scan passed.

## Hardware diagnosis

The host still exposed a FLOW8 raw-MIDI port while beta1 reported it missing. Its current USB identity was1397:050c; beta1 accepted only the previously observed1397:050d. An explicit MIDI device option restored fresh USB/BLE/MQTT feedback. Beta2 accepts both identities and still rejects unrelated or ambiguous ports. The cause of identity switching has not been established.

## Pending acceptance at source preparation

- Exact beta2 HA build, automatic USB selection and native child-device migration.
- CI Python/browser/native amd64+aarch64 jobs.
- Physical Mute/phantom and snapshot recall are not exercised by automated hardware tests. DEMO/unit tests do not replace per-control hardware verification.
- Real VU/CLIP/peak hold, MON2 processing feedback and PHONES control remain pending.
- Physical insertion detection is under investigation. ACTIVE/HIDDEN and presence of audio are not treated mps({"op": op, "slot": slot, "confirm": True})}, ble=True)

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
