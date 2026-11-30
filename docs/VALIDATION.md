# Validation — 1.0.0

Date: 2026-11-30. Integrated HA validation and the first native CI run passed. A final CI run covers the release version and silent-link watchdog. Results distinguish automated tests from physical checks.

## Current candidate, local

- 75 pytest checks: PASS, no warnings. Covers strict BLE frames/layout/names, all 256 PHONES values, matching replies, actual readback vs echo, timeout/cancellation, BlueZ ownership/cleanup and MQTT invalid-command recovery.
- 12 standard-library core checks: PASS.
- Standalone browser smoke: PASS; live Ingress-prefix HTTP/WebSocket run also PASS.
- Browser scenarios: short/long press suppression, MUTE restore and colours, PHONES, snapshot save/rename/clear confirmations, reconnect guards and widths 1440/600/390.
- CUA visual review: PHONES and snapshot editor dialogs verified.
- WebSocket test: catalogue sent only on bootstrap; meter-only update stays below 400 bytes and omits parameter data.
- No hardware/options/private captures are included in the public source allowlist.

## Prior real-device protocol verification

- PHONES 192 → 190 → 192, actual full-state readback and restoration.
- Snapshot slot 15 save, rename, clear; occupied 1–4 untouched.
- Physical 5L unplug/replug while source powered off; insertion message independent of ACTIVE/HIDDEN and sound.
- Candidate reuses those independently implemented wire facts; earlier isolated tests do not substitute for integrated candidate validation.

## Integrated hardware candidate, HA OS amd64

- Rebuilt and ran the whole batch in hardware mode; USB, BLE and MQTT connected and state fresh.
- PHONES through the application's HTTP command path: 192 → 190 → 192, both operations confirmed by full readback.
- Snapshot slot 15 save → rename → clear through the application, matching replies. Slot 15 restored empty; slots 1–4 unchanged.
- Compared complete levels and decoded parameters before/after: unchanged; PHONES restored.
- Restarted the app: USB/BLE/MQTT and fresh state recovered without another pairing action.
- New MQTT discovery/command semantics are covered by tests; no new native HA-entity write is claimed from this integrated session.
- CI run 46385062597: Python 3.13/3.14, browser and native amd64/aarch64 container build/start all PASS. The ARM run is a build/start test, not an ARM hardware test.

## Remaining limits

VU/CLIP calibration, MON2 processing feedback, XLR presence, per-control processing validation and physical tests of line inputs 6R/7L/8R remain incomplete. The application does not infer device models. Do not test phantom power on an unprepared microphone connection.

## Previous release record

# Validation — 0.9.0-beta.2

Date:2026-11-29. Beta1 baseline is documented in the previous release.

## Executed locally

- 56 pytest checks, including native child-device Discovery, both USB IDs, ambiguous MIDI rejection, reversible FX requests and restoring previous channel mutes: PASS.
- 12 core protocol/controller checks: PASS.
- Browser smoke against standalone preview and real DEMO HTTP/WebSocket with an Ingress prefix: PASS. Includes short MUTE ON/OFF, long group mute/restore, visible phantom control, PHONES explanation, fader layers, snapshot requests, reconnect and viewport1440/600/390.
- All15schema options have both Russian and English labels/descriptions.
- Public bundle excludes handoffs, raw hardware dumps and installation options; privacy scan passed.

## Hardware diagnosis

The host still exposed a FLOW8 raw-MIDI port while beta1 reported it missing. Its current USB identity was1397:050c; beta1 accepted only the previously observed1397:050d. An explicit MIDI device option restored fresh USB/BLE/MQTT feedback. Beta2 accepts both identities and still rejects unrelated or ambiguous ports. The cause of identity switching has not been established.

## Pending acceptance at source preparation

- Exact beta2 HA build, automatic USB selection and native child-device migration.
- CI Python/browser/native amd64+aarch64 jobs.
- Physical Mute/phantom and snapshot recall are not exercised by automated hardware tests. DEMO/unit tests do not replace per-control hardware verification.
- Real VU/CLIP/peak hold, MON2 processing feedback and PHONES control remain pending.
- Physical insertion detection is under investigation. ACTIVE/HIDDEN and presence of audio are not treated as proof of a plugged jack. The analog connector drawing remains unchanged.

Input-group restore is session-only and is cleared by a successful snapshot request or process restart. Explicit app Mute/phantom commands override stored restore intent; phantom leaves its channel muted even on timeout. FX requests are labeled as requests because global FX Mute readback is unmapped. Device-based HA automations may require selecting a child device after migration; entity unique IDs and discovery topics are preserved.
