import argparse
import asyncio
import json
import logging
import os
from pathlib import Path

from aiohttp import web

from .controller import Controller
from .model import State
from .protocol import cc_to_db
from . import __version__

LOG = logging.getLogger(__name__)
ROOT = Path(__file__).resolve().parent.parent
STATE_KEY = web.AppKey("state", State)
CONTROLLER_KEY = web.AppKey("controller", Controller)

def options_from(path):
    result = {"midi_device": "auto", "bluetooth_address": "", "poll_interval": 15,
              "state_timeout": 40, "mqtt_enabled": True, "demo_mode": False, "mqtt_host": "", "mqtt_port": 1883,
              "mqtt_username": "", "mqtt_password": "", "mqtt_tls": False,
              "mqtt_discovery_prefix": "homeassistant", "meter_context": "", "diagnostics_enabled": False}
    if path:
        result.update(json.loads(Path(path).read_text(encoding="utf-8")))
    if not 5 <= result["poll_interval"] <= 300:
        raise ValueError("poll_interval must be between 5 and 300 seconds")
    if result["state_timeout"] <= result["poll_interval"]:
        raise ValueError("state_timeout must be greater than poll_interval")
    if not isinstance(result["demo_mode"], bool):
        raise ValueError("demo_mode must be a boolean")
    for key in ("mqtt_tls", "mqtt_enabled", "diagnostics_enabled"):
        if not isinstance(result[key], bool):
            raise ValueError(key + " must be boolean")
    if isinstance(result["mqtt_port"], bool) or not isinstance(result["mqtt_port"], int) or not 1 <= result["mqtt_port"] <= 65535:
        raise ValueError("Invalid MQTT port")
    prefix = result["mqtt_discovery_prefix"]
    if not isinstance(prefix, str) or not prefix or any(c in prefix for c in "#+\x00"):
        raise ValueError("Invalid discovery prefix")
    if result["meter_context"]:
        data = bytes.fromhex(result["meter_context"])
        if len(data) != 19 or data[:2] != b"\x21\x01" or sum(data[:-1]) % 256 != data[-1]:
            raise ValueError("Invalid meter subscription context")
    return result

@web.middleware
async def errors(request, handler):
    if request.method == "POST":
        # Browser writes must be same-origin. Ingress uses forwarded host headers.
        from urllib.parse import urlsplit
        origin = request.headers.get("Origin")
        allowed = {request.host, request.headers.get("X-Forwarded-Host", "")}
        if origin and urlsplit(origin).netloc not in allowed:
            raise web.HTTPForbidden(text="Cross-origin command rejected")
    try:
        return await handler(request)
    except (ValueError, TypeError) as error:
        return web.json_response({"error": str(error)}, status=400)
    except TimeoutError:
        return web.json_response({"error": "Нет подтверждения от микшера. Канал остаётся заглушённым; прочитайте состояние перед повтором."}, status=504)
    except OSError as error:
        return web.json_response({"error": str(error)}, status=503)

def make_app(demo=False, options=None, data_dir=".data"):
    options = options or options_from(None)
    demo = demo or options.get("demo_mode", False)
    state = State(demo, timeout=options["state_timeout"])
    if demo:
        state.update({key: {"cc": value, "db": round(cc_to_db(value), 2)}
                      for key, value in zip(state.levels, (103, 0, 88, 84, 96, 92, 100, 107, 99, 86))})
        state.init_demo()
    hardware = None
    if not demo:
        from .transport import Hardware
        hardware = Hardware(state, options, data_dir)
    controller = Controller(state, hardware)
    app = web.Application(middlewares=[errors], client_max_size=4096)
    app[STATE_KEY], app[CONTROLLER_KEY] = state, controller

    async def index(request):
        return web.FileResponse(ROOT / "web" / "index.html", headers={"Cache-Control": "no-cache"})
    async def get_state(request):
        return web.json_response(state.view(), headers={"Cache-Control": "no-store"})
    async def command(request):
        if request.content_type != "application/json":
            raise web.HTTPUnsupportedMediaType()
        return web.json_response(await controller.command(await request.json()))
    async def websocket(request):
        ws = web.WebSocketResponse(heartbeat=20)
        await ws.prepare(request)
        async def push():
            previous = None
            previous_meter = None
            while not ws.closed:
                view = state.view()
                signature = (view["control_revision"], view["fresh"], view["ble_fresh"])
                meter_signature = (view["meters"]["at"], view["meters"]["fresh"])
                if signature != previous:
                    if previous is not None:
                        view.pop("catalog")  # Immutable bootstrap data is sent once per socket.
                    await ws.send_json(view)
                    previous = signature
                    previous_meter = meter_signature
                elif meter_signature != previous_meter:
                    await ws.send_json({"type": "meters", "meters": view["meters"], "revision": view["revision"]})
                    previous_meter = meter_signature
                await asyncio.sleep(0.25)
        task = asyncio.create_task(push())
        try:
            async for message in ws:
                pass  # Commands use validated POST, never unauthenticated socket messages.
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        return ws
    async def dump_download(request):
        path = Path(data_dir) / "last_dump.bin"
        if not options.get("diagnostics_enabled") or not path.is_file():
            raise web.HTTPNotFound()
        return web.FileResponse(path, headers={"Cache-Control":"no-store", "Content-Disposition":"attachment; filename=flow8-dump.bin"})
    async def health(request):
        return web.json_response({"service": "flow8-control", "version": __version__,
                                  "mode": "demo" if demo else "hardware"})
    app.router.add_get("/", index)
    app.router.add_get("/api/state", get_state)
    app.router.add_post("/api/command", command)
    app.router.add_get("/api/ws", websocket)
    app.router.add_get("/health", health)
    app.router.add_get("/api/diagnostics/dump", dump_download)
    app.router.add_static("/assets", ROOT / "web")

    async def workers(app):
        tasks = []
        if hardware:
            tasks += [asyncio.create_task(hardware.usb_loop()),
                      asyncio.create_task(hardware.ble_loop())]
            if options.get("mqtt_enabled"):
                from .mqtt_bridge import MqttBridge
                bridge = MqttBridge(state, controller, data_dir, options)
                tasks.append(asyncio.create_task(bridge.run()))
        else:
            async def maintain_demo():
                while True:
                    state.update({})
                    await asyncio.sleep(15)
            tasks.append(asyncio.create_task(maintain_demo()))
        yield
        if hardware:
            hardware.stop.set()
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
    app.cleanup_ctx.append(workers)
    return app

def main():
    parser = argparse.ArgumentParser(description="FLOW 8 Control")
    parser.add_argument("--demo", action="store_true")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8099)
    parser.add_argument("--options")
    parser.add_argument("--data-dir", default=".data")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    web.run_app(make_app(args.demo, options_from(args.options), args.data_dir),
                host=args.host, port=args.port)

if __name__ == "__main__":
    main()
