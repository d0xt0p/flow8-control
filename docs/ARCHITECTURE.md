# Architecture

- `protocol.py`: pure packet constructors, validation, fragmented SysEx decoder.
- `model.py`: confirmed mixer levels, freshness and a separate command history.
- `transport.py`: one raw-MIDI owner, serialized writes, USB reconnect, one BLE
  session with cache-first reconnect and refresh events.
- `controller.py`: one validated command path for UI and MQTT; no optimistic
  hardware-level changes. Phantom changes mute the channel first and never
  automatically unmute it.
- `mqtt_bridge.py`: bounded incoming queue from Paho's network thread into the
  asyncio loop. Discovery and real-state publications. Credentials stay in memory.
- `app.py`: aiohttp HTTP/WS, Ingress-compatible relative frontend URLs and tasks.
- `web/`: no build framework, remote fonts or photograph dependencies. All socket
  data passes through `textContent`; user data is not injected into HTML.

The Rust FLOW 8 MIDI Controller is a research reference, not an embedded runtime.
The web frontend never directly connects to Bluetooth: refreshing a browser tab
must not tear down the mixer connection. A background service owns the hardware.

Feedback is a periodic snapshot of state, not a continuous audio/VU meter. The
encoder ring depicts the selected output's confirmed fader level, not audio signal.
Physical faders are not motorized; the panel depicts stored mixer state, not the
mechanical position of a fader cap after a remotely loaded snapshot.

