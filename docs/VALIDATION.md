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
