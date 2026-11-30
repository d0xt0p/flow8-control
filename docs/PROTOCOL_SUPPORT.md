# BLE support and evidence

This is an independent implementation for FLOW 8 only. No application binaries, extracted code, assets, user dumps or client identifiers are distributed.

| Feature | Implemented feedback | Validation |
| --- | --- | --- |
| PHONES | 8-bit level, matching type-6 reply, subsequent full-state readback | Isolated real-device 192 → 190 → 192; full state restored |
| Snapshot save/rename/clear | Matched kind, zero-based slot and UTF-8 name; refresh name list | Real disposable slot 15; cleared afterwards; slots 1–4 untouched |
| Line insertion | Full-state input flag bits 4/5 and type-0x33 changes | 5L inserted → removed → inserted while source off |
| Other line sockets | Same protocol flag mapping, UI ports 5–8 | Physical unplug test pending for 6R/7L/8R |
| XLR / combo sockets | No presence indicator exposed | Unverified |
| Signal VU / CLIP | Raw telemetry only; no calibrated bars in hardware mode | Calibration pending |

Frames carry a byte checksum. Multipart messages are bounded by size, count and lifetime; conflicting fragments invalidate the message. Metadata parsing validates record identifiers, variable UTF-8 lengths and the verified complete layout before publishing any new full state. Unknown layouts disable new BLE controls rather than guessing offsets.

Snapshot names permit at most 20 UTF-8 bytes. A slot editor saves the current mixer configuration, renames or clears a slot; it cannot modify individual parameters inside an unloaded snapshot. A last-loaded slot is history only. Write acknowledgements are separate from the snapshot-name list and cannot be satisfied by unrelated replies. No automatic retry follows a timed-out destructive command.

PHONES position is 0–255 on the wire and 0–100% in MQTT; this percentage is control position, not linear loudness. Displayed dB uses the observed piecewise mixer taper, including its unity detent. Zero means OFF.

USB parameter maps retain their existing confidence markers. An unverified processing field is not promoted to hardware-validated merely because the message parser accepts it.
