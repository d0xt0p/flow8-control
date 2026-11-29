# Validation — 0.9.0-beta.1

Date: 2026-11-29. This document distinguishes executed tests from implemented but unverified features.

## Executed

- HA OS 18.4 / Supervisor 2026.11.0 / Core 2026.11.3, amd64: local source build and installation succeeded. Service health reports 0.9.0-beta.1.
- DEMO: workers do not open USB, BLE or MQTT. Ingress, HTTP commands, WebSocket state and browser reconnection work.
- Hardware: USB 1397:050d raw MIDI, cached BLE authentication and MQTT connected. Ten fader levels read successfully.
- Read-only snapshot-name request returned four stored names and unknown/empty remaining slots. No snapshot was recalled or overwritten during beta testing.
- Hardware HTTP USB input level: MIDI 100 → 98, confirmed by a newer dump, restored to 100 and read back.
- Native HA MQTT number entity: USB MIDI 100 → 99 → 100; both states confirmed by the application dump. All other level CCs matched their initial values afterward.
- Advanced Discovery entities appeared on the real HA device page with version 0.9.0-beta.1, read values and unavailable MON2 processing sensors.
- Unit/integration suite covers MIDI bounds, invalid payloads, phantom interlock, partial decoding, unknown feedback, DEMO isolation, Ingress URLs, MQTT discovery/republication and stale feedback.
- Browser smoke checks cover 1440/600/390-pixel viewports, parameter dialogs, fader layers, FX presets, snapshot history and cancelling queued writes on disconnect.

## Still pending

- aarch64 container build in CI and hardware verification on an ARM host.
- Each extended parameter must be compared against FLOW Mix or the mixer. A plausible decoded value alone does not validate an offset.
- Physical Mute/Solo/phantom testing, snapshot recall/recovery, cable/BLE/MQTT outage tests and host reboot.
- Calibrated signal-meter subscription, routing, dB scale, CLIP and peak hold. Hardware signal bars remain off.
- MON2 processing feedback, Phones control, full routing, renaming and snapshot saving.
- Physical phone usability.

Raw dumps, user channel/snapshot names, addresses and credentials are private test evidence and are excluded from the public source bundle. No microphone power or microphone channel level was changed during the beta tests.
