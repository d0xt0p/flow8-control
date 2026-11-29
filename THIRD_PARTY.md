# Sources and acknowledgements

This repository contains an independently written Python service and web UI.
It does not bundle or copy the Rust application, its UI, images or source code.
The chassis, sockets, faders, buttons and encoder in the UI are drawn with CSS
and SVG; no Behringer product photograph or logo asset is included.

The wire-format information was informed by:

- Behringer FLOW 8 MIDI Implementation / Quick Start Guide:
  https://mediadl.musictribe.com/media/PLM/data/docs/P0DNM/QSG_BE_0603-AEW_FLOW-8_WW.pdf
- abelroes / FLOW 8 MIDI Controller and its protocol research:
  https://github.com/abelroes/flow-8-midi
  https://github.com/abelroes/flow-8-midi/blob/main/docs/flow8-midi-implementation.md
  Upstream application license: GPL-3.0. Its BLE session sequence and SysEx
  layout research made this project possible. If upstream source is later
  incorporated, that contribution must be reviewed for license compatibility;
  this project's MIT label is not permission to relicense upstream code.
  Numeric protocol offsets in `parameter_layout.json` are attributed to research
  at commit `f5e4004094179914a39271deb7f4664e9abc43e4`. The Rust implementation
  is not bundled. Unverified overlapping MON2 processing offsets are excluded.
- JamboPE / Flow8Control (MIDI map reference):
  https://github.com/JamboPE/Flow8Control
- Bleak BlueZ backend documentation, particularly use of a known BLEDevice
  with native BlueZ path and properties to avoid implicit discovery:
  https://bleak.readthedocs.io/en/latest/_modules/bleak/backends/bluezdbus/client.html

Runtime dependencies are installed from PyPI, not vendored: aiohttp (Apache-2.0),
paho-mqtt (EPL-2.0 / EDL-1.0), Bleak (MIT), and their dependencies.

Behringer and FLOW 8 identify the compatible hardware. This independent project
is not affiliated with, sponsored by or approved by Behringer / Music Tribe.

