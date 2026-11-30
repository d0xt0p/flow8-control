import asyncio
import json

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from backend.app import make_app, STATE_KEY
from backend.model import State
from backend.controller import Controller
from backend.mqtt_bridge import MqttBridge


def test_ingress_prefix_and_websocket_updates():
    async def scenario():
        app = web.Application()
        service = make_app(demo=True)
        prefix = "/api/hassio_ingress/flow8-test"
        app.add_subapp(prefix, service)
        async with TestClient(TestServer(app)) as client:
            page = await client.get(prefix + "/")
            html = await page.text()
            assert page.status == 200
            assert 'href="assets/style.css"' in html
            assert 'src="assets/app.js"' in html
            for asset in ("style.css", "app.js"):
                assert (await client.get(prefix + "/assets/" + asset)).status == 200
            ws = await client.ws_connect(prefix + "/api/ws")
            assert (await ws.receive_json(timeout=2))["catalog"]
            response = await client.post(prefix + "/api/command", json={
                "op": "level", "target": "ch3", "value": 127})
            assert response.status == 200
            view = await ws.receive_json(timeout=2)
            assert "catalog" not in view
            assert view["levels"]["ch3"]["cc"] == 127
            service[STATE_KEY].update_meters(dict(raw=[1, 2], calibrated=False))
            meter_view = await ws.receive_json(timeout=2)
            assert meter_view["type"] == "meters" and "parameters" not in meter_view
            assert len(json.dumps(meter_view)) < 400
            service[STATE_KEY].sync_clock -= 41
            assert not (await ws.receive_json(timeout=2))["fresh"]
            service[STATE_KEY].update({"ch3": {"cc": 80, "db": -19.84}})
            view = await ws.receive_json(timeout=2)
            assert view["fresh"] and view["levels"]["ch3"]["cc"] == 80
            await ws.close()
            # A new browser socket receives the current state immediately.
            ws = await client.ws_connect(prefix + "/api/ws")
            assert (await ws.receive_json(timeout=2))["levels"]["ch3"]["cc"] == 80
            await ws.close()
    asyncio.run(scenario())


def test_mqtt_ble_commands_reject_invalid_input_without_stopping_worker(tmp_path):
    async def scenario():
        state = State(demo=True)
        state.init_demo()
        bridge = MqttBridge(state, Controller(state), tmp_path)
        task = asyncio.create_task(bridge.consume())
        try:
            for topic, payload in (("/phones/set", b"nan"), ("/phones/set", b"101"),
                                   ("/snapshot/15/name/set", b"x"*21),
                                   ("/phones/set", b"50"),
                                   ("/snapshot/15/name/set", "Тест".encode())):
                bridge.enqueue(bridge.base+topic, payload)
            await asyncio.wait_for(bridge.commands.join(), 2)
            assert not task.done()
            assert state.phones["raw"] == 128
            assert state.snapshot_names[14] == "Тест"
            assert len(state.commands) == 2
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
    asyncio.run(scenario())


def test_mqtt_discovery_commands_and_state_republication(tmp_path):
    async def scenario():
        class Client:
            def __init__(self): self.messages = []
            def is_connected(self): return True
            def publish(self, topic, payload, **options):
                self.messages.append((topic, payload, options))

        state = State()
        state.update({"main": {"cc": 99, "db": -7.78}})
        controller = Controller(state)
        bridge = MqttBridge(state, controller, tmp_path)
        bridge.client = Client()
        # Restart preserves entity IDs and the namespace of this installation.
        assert MqttBridge(state, controller, tmp_path).instance == bridge.instance
        bridge.on_connected()
        configs = [(topic, json.loads(payload), opts)
                   for topic, payload, opts in bridge.client.messages
                   if topic.startswith("homeassistant/")]
        assert len(configs) >= 309  # Established entities remain alongside new BLE controls.
        assert len({config["unique_id"] for _, config, _ in configs}) == len(configs)
        for topic, config, opts in configs:
            assert opts["retain"] and opts["qos"] == 1
            if "/button/" in topic:
                assert not config["retain"]
                from backend.model import validate
                validate(json.loads(config["payload_press"]))
            if "/number/" in topic:
                assert not config["optimistic"]
                assert len(config["availability"]) >= 2
        by_id = {config["unique_id"]: config for _, config, _ in configs}
        assert by_id[bridge.instance+"_phones_level"]["device"]["child_device"]["name"] == "PHONES"
        assert by_id[bridge.instance+"_phones_level"]["max"] == 100
        assert by_id[bridge.instance+"_snapshot_15_snapshot_delete"]["enabled_by_default"] is False
        assert by_id[bridge.instance+"_snapshot_15_name"]["command_topic"].endswith("/snapshot/15/name/set")
        assert by_id[bridge.instance+"_ch5_left_connected"]["availability"][-1]["topic"].endswith("/ble_feedback")
        root_id = "flow8_control_" + bridge.instance
        assert by_id[bridge.instance+"_ch1_level"]["device"]["identifiers"] == [root_id]
        assert by_id[bridge.instance+"_ch1_level"]["device"]["child_device"]["identifiers"] == [root_id+"_ch1"]
        assert by_id[bridge.instance+"_ch1_phantom"]["device"]["child_device"]["identifiers"] == [root_id+"_ch1"]
        assert by_id[bridge.instance+"_usb_level"]["device"]["child_device"]["name"] == "USB / BT"
        assert "child_device" not in by_id[bridge.instance+"_usb_connection"]["device"]
        assert by_id[bridge.instance+"_snapshot_1"]["device"]["child_device"]["name"] == "Snapshots"
        worker = asyncio.create_task(bridge.publish_states())
        try:
            async def wait_for(topic, payload, count=1):
                async with asyncio.timeout(3):
                    while sum(t == topic and p == payload for t, p, _ in bridge.client.messages) < count:
                        await asyncio.sleep(.01)
            topic = bridge.base + "/level/main/state"
            await wait_for(topic, "99")
            revision = state.revision
            bridge.on_connected()  # HA birth / MQTT reconnect, no mixer changes.
            assert state.revision == revision
            await wait_for(topic, "99", count=2)
            state.sync_clock -= 41
            await wait_for(bridge.base + "/feedback", "offline")
            state.update({"main": {"cc": 80, "db": -19.84}})
            await wait_for(topic, "80")
            assert state.fresh
        finally:
            worker.cancel()
            await asyncio.gather(worker, return_exceptions=True)
    asyncio.run(scenario())
