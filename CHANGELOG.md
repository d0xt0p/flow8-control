# 0.9.0-beta.1 — 2026-11-29

- Added the FLOW 8 parameter catalogue, layered sends, channel processing, bus EQ and FX controls to both Ingress and MQTT Discovery.
- Added bounded experimental parameter decoding, channel names and snapshot-name reads; unknown and invalid fields remain unknown.
- Added separate Mute/phantom controls with fresh Mute acknowledgement before power and no automatic unmute.
- Added meter status/flags and a raw-telemetry parser. Calibrated VU/CLIP is still pending, not simulated in hardware mode.
- Added manual MQTT settings, configurable discovery prefix, expired-command rejection and connection diagnostics.
- Added optional raw-MIDI device selection and private opt-in dump diagnostics.
- Preserved existing level entity IDs, corrected pending fader acknowledgement, and expanded browser and protocol tests.

# 0.8.3-alpha.1 — 2026-11-29

- Integrated the 0.8.3 handoff panel into the application's canonical HTML,
  CSS and JavaScript. The standalone preview is generated from these files.
- Preserved all six readouts, full fader travel and revised combo sockets 3/4.
- Disabled level commands when USB is unavailable; disabled an already-open
  channel dialog when the server disconnects. Cancelled queued writes and
  prevented pointer completion from sending a command after disconnect.
- Labelled DEMO output feedback as simulation and unknown output levels as
  unknown, rather than confirmed state.
- Republished MQTT discovery and current levels on Home Assistant's default
  `homeassistant/status` birth message, even when mixer state did not change.
- Added `demo_mode` to HA options. This mode never starts USB, BLE or MQTT
  workers, so the panel can be tested alongside FLOW 8 MIDI 0.7.1.
- Unified the add-on, health API and MQTT software version.
- Corrected USB auto detection to the observed FLOW 8 ID `1397:050d` and
  replaced the ineffective `/dev/snd` directory permission with concrete
  raw-MIDI node permissions for cards 0 through 7, device 0.

This is an integrated alpha, not a hardware-accepted stable release. See
`docs/VALIDATION.md` for performed checks and remaining acceptance work.
