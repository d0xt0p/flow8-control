import asyncio
import pytest
from aiohttp.test_utils import TestClient, TestServer

from backend.app import make_app, options_from
from backend.controller import Controller
from backend.model import State

def test_demo_http_commands_and_websocket():
    async def scenario():
        async with TestClient(TestServer(make_app(demo=True))) as client:
            response = await client.get("/api/state")
            state = await response.json()
            assert state["mode"] == "demo"
            assert state["fresh"]
            assert not any(state["connection"].values())
            ws = await client.ws_connect("/api/ws")
            assert (await ws.receive_json())["mode"] == "demo"
            response = await client.post("/api/command", json={"op": "level", "target": "mon1", "value": 85})
            assert response.status == 200
            state = await (await client.get("/api/state")).json()
            assert state["levels"]["mon1"]["cc"] == 85
            for command in ({"op": "snapshot", "slot": 16}, {"op": "level", "target": "bogus", "value": 1}):
                assert (await client.post("/api/command", json=command)).status == 400
            assert (await client.post("/api/command", json={"op":"sync"},
                                      headers={"Origin":"https://unrelated.example"})).status == 403
            assert (await client.get("/")).status == 200
            assert (await client.get("/assets/app.js")).status == 200
            await ws.close()
    asyncio.run(scenario())

def test_phantom_mutes_before_power_and_never_unmutes():
    async def scenario():
        class Hardware:
            def __init__(self):
                self.messages = []
                self.refresh = asyncio.Event()
            async def send(self, message):
                self.messages.append(message)
                async def feedback():
                    await asyncio.sleep(.01)
                    key = "mute" if message[1] == 5 else "phantom"
                    state.parameters["ch1"][key] = {"value": bool(message[2]), "midi": bool(message[2])}
                    state.update({})
                asyncio.create_task(feedback())
        hardware = Hardware()
        state = State()
        state.update({})
        controller = Controller(state, hardware)
        await controller.command({"op":"phantom", "target":"ch1", "value":True})
        assert hardware.messages == [bytes.fromhex("b0 05 7f"), bytes.fromhex("b0 0c 7f")]
        assert hardware.refresh.is_set()
        assert state.levels["ch1"]["cc"] is None
    asyncio.run(scenario())

def test_all_mute_covers_all_inputs_and_effects():
    async def scenario():
        class Hardware:
            refresh = asyncio.Event()
            data = None
            async def send(self, data): self.data = data
        hardware = Hardware()
        await Controller(State(), hardware).command({"op":"all_mute"})
        assert len(hardware.data) == 24
        assert hardware.data[-3:] == bytes.fromhex("bf 01 7f")
    asyncio.run(scenario())

def test_bad_options_are_rejected(tmp_path):
    path = tmp_path / "options.json"
    path.write_text('{"poll_interval": 15, "state_timeout": 10}')
    with pytest.raises(ValueError):
        options_from(path)


def test_private_dump_download_requires_explicit_opt_in(tmp_path):
    async def scenario():
        dump = tmp_path / "last_dump.bin"
        dump.write_bytes(b"private mixer settings")
        async with TestClient(TestServer(make_app(demo=True, data_dir=tmp_path))) as client:
            assert (await client.get("/api/diagnostics/dump")).status == 404
        options = options_from(None)
        options["diagnostics_enabled"] = True
        async with TestClient(TestServer(make_app(demo=True, options=options, data_dir=tmp_path))) as client:
            response = await client.get("/api/diagnostics/dump")
            assert response.status == 200
            assert await response.read() == b"private mixer settings"
            assert response.headers["Cache-Control"] == "no-store"
    asyncio.run(scenario())
