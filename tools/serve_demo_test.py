"""Local-only DEMO server with a simulated Ingress prefix for browser tests."""
from pathlib import Path
import sys
from aiohttp import web

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "flow8_control"))
from backend.app import make_app

if __name__ == "__main__":
    app = make_app(demo=True)
    app.add_subapp("/api/hassio_ingress/flow8-test", make_app(demo=True))
    web.run_app(app, host="127.0.0.1", port=4189)
