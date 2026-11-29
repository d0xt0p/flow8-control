# FLOW 8 Control

Independent Home Assistant OS app for **Behringer FLOW 8 only**. USB MIDI sends commands; Bluetooth requests state dumps received over USB. A mixer-shaped Ingress panel and native MQTT Discovery entities share the same validated command path.

**0.9.0-beta.2 — community beta. Extended parameter feedback is experimental.**

## Features

- Six input strips, USB/BT, MAIN/MON outputs and MAIN/MON1/MON2/FX1/FX2 fader layers.
- Input Mute, Solo, pan, gain, low cut, compressor, four-band EQ and bus sends where supported by FLOW 8.
- Separate CH1/CH2 phantom-power controls. Power changes first request Mute, require a new Mute acknowledgement, then change power and wait for feedback. The channel stays muted.
- MAIN/MON processing, nine-band EQ, FX returns, presets, effect parameters and TAP.
- Recall slots 1–15 and read stored snapshot names. The last requested slot is history, not a confirmed active snapshot. No snapshot overwrite, reset or firmware operations.
- MQTT Discovery: 309 entities grouped into channel/bus/snapshot child devices including existing level IDs, advanced controls, physical-value sensors and connection diagnostics. HA automations use these entities without opening the web panel.
- Cache-first BLE reconnect, raw-MIDI reconnect, feedback expiry, queued-command expiry, MQTT birth/reconnect republishing and explicit DEMO mode.

## Beta 2 fixes

Both USB identities observed on FLOW 8 are accepted, preventing a false MIDI-not-found state after re-enumeration. Configuration options have Russian and English names/help. The sidebar uses a supported icon. CH1/CH2 have visible, separate Mute and phantom buttons above the mixer. PHONES opens an honest unsupported-feature explanation.

The chassis MUTE button uses short press for FX Mute and long press for input-group Mute. Short FX presses alternate ON/OFF requests; a separate OFF action is available. FX Mute feedback is unmapped, so the UI labels requests explicitly. Long press stores the current seven input Mute states, mutes inputs, then restores those previous states on the next long press. FX is controlled separately. A snapshot or service restart clears this session-only restore context. Individual Mute or phantom commands take precedence over group restore.

MQTT entities retain their unique IDs and discovery topics, but channel/bus/snapshot entities move to native HA child devices. Check automations that target a device rather than an entity after migration. Child devices require HA support (verified against Core 2026.11.3).

## Current limits

Ten level fields have been read on real hardware. USB level writes via HTTP and native HA MQTT entity were confirmed and restored on hardware. Extended fields use attributed protocol research and still need per-control hardware validation. Invalid or unmapped values remain unknown.

**VU L/R, CLIP and peak hold are not calibrated or implemented as real signal measurements.** The meter panel shows read Solo/+48 V flags; audio bars stay dark in hardware mode until calibrated telemetry is available. Fader position is never used as a signal meter. MON2 processing feedback is unknown because the research offsets overlap; its documented MIDI writes remain available. Phones control, channel renaming, complete routing and snapshot saving are not implemented.

See [validation](docs/VALIDATION.md) and [acceptance checklist](docs/ACCEPTANCE_RU.md). A beta is not a claim that every control has been validated on every firmware.

## Install

Add `https://github.com/d0xt0p/flow8-control` to Home Assistant's app store repositories, install **FLOW 8 Control** and open its web UI. Source builds support amd64 and aarch64; architecture build results are recorded in CI.

Detailed [Russian installation guide](docs/INSTALL_RU.md). Stop any other FLOW 8 control service and disconnect FLOW Mix before hardware mode. DEMO starts no USB, BLE or MQTT workers and can run alongside an existing controller.

The app controls mixer parameters, not audio playback. HA audio playback remains with your existing player.

## Options

| Option | Default | Purpose |
| --- | --- | --- |
| `midi_device` | `auto` | Find USB ID `1397:050c` / `1397:050d`, or specify a raw-MIDI path |
| `midi_access` | omitted | Optional HA sound-device selector granting access to a specific node |
| `bluetooth_address` | empty | Find one known/advertised FLOW 8; set MAC if several exist |
| `poll_interval` | 15 | State dump interval in seconds |
| `state_timeout` | 40 | Expiry; must exceed poll interval |
| `demo_mode` | false | Explicit simulation; no hardware/MQTT |
| `mqtt_enabled` | true | Publish native HA entities |
| `mqtt_host` | empty | Empty uses Supervisor MQTT service; otherwise manual broker |
| `mqtt_port` / `mqtt_tls` | 1883 / false | Manual broker connection |
| `mqtt_username` / `mqtt_password` | empty | Manual credentials; never returned by the state API |
| `mqtt_discovery_prefix` | homeassistant | HA MQTT discovery prefix |
| `diagnostics_enabled` | false | Save last raw dump privately in app data; contains user labels/settings |
| `meter_context` | empty | Developer-only validated read-only metering context; leave empty |

Concrete MIDI nodes for cards 0–7/device 0 are granted by default; the optional selector handles another raw-MIDI node. BLE uses host D-Bus. No host HTTP port is exposed: use HA Ingress.

## Preview and development

Open [preview.html](preview.html) for an offline simulation. All values and actions there are simulated. The SVG/CSS mixer drawing uses no product photo, external fonts or CDN.

Python 3.13+; Linux is required for hardware, while DEMO also runs on Windows/macOS:

```sh
python -m pip install -r requirements.txt pytest
python tools/check_core.py
python -m pytest tests -q
python tools/build_preview.py
cd flow8_control
python -m backend.app --demo
```

Open `http://127.0.0.1:8099`. For browser checks install Playwright/Chromium and run `node tools/browser_smoke.cjs`. `FLOW8_TEST_URL` selects a running DEMO service; `PLAYWRIGHT_EXECUTABLE_PATH` can select a browser. Package with `python tools/package.py`; local handoffs, dumps and hardware settings are excluded.

License: MIT for this implementation. [Research attribution and dependencies](THIRD_PARTY.md). This project is independent of Behringer / Music Tribe.
