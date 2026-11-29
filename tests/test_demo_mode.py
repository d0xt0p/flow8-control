import asyncio
import json

import pytest
from aiohttp.test_utils import TestClient, TestServer

from backend.app import make_app, options_from


def test_ha_demo_option_never_constructs_hardware(monkeypatch, tmp_path):
    def fail(*args, **kwargs):
        raise AssertionError("DEMO must never construct a hardware transport")
    monkeypatch.setattr("backend.transport.Hardware", fail)
    path = tmp_path / "options.json"
    path.write_text(json.dumps({"demo_mode": True}), encoding="utf-8")
    async def scenario():
        async with TestClient(TestServer(make_app(options=options_from(path)))) as client:
            assert (await (await client.get("/health")).json())["mode"] == "demo"
            state = await (await client.get("/api/state")).json()
            assert state["fresh"] and not any(state["connection"].values())
            assert (await client.post("/api/command", json={
                "op": "phantom", "target": "ch1", "value": True})).status == 200
    asyncio.run(scenario())


def test_ha_demo_option_is_explicit_boolean(tmp_path):
    path = tmp_path / "options.json"
    path.write_text('{"demo_mode":"false"}', encoding="utf-8")
    with pytest.raises(ValueError, match="boolean"):
        options_from(path)
