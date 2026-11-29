from pathlib import Path

import pytest

from backend import transport
from backend.model import State


@pytest.mark.parametrize("product", ["050c", "050d"])
def test_usb_detection_uses_observed_flow_id_and_rejects_ambiguity(tmp_path, monkeypatch, product):
    midi = tmp_path / "snd"
    sysfs = tmp_path / "sysfs"
    midi.mkdir()
    monkeypatch.setattr(transport, "MIDI_ROOT", midi)
    monkeypatch.setattr(transport, "SOUND_SYSFS", sysfs)
    hardware = transport.Hardware(State(), {"midi_device": "auto"}, tmp_path)

    def port(name, vendor, product):
        (midi / name).touch()
        parent = sysfs / name
        (parent / "device").mkdir(parents=True)
        (parent / "idVendor").write_text(vendor)
        (parent / "idProduct").write_text(product)

    # An arbitrary raw-MIDI device must never be selected as fallback.
    port("midiC0D0", "1234", "050d")
    assert hardware.find_midi() is None
    port("midiC1D0", "1397", product)
    assert hardware.find_midi() == str(midi / "midiC1D0")
    port("midiC2D0", "1397", "050d")
    with pytest.raises(RuntimeError, match="Multiple"):
        hardware.find_midi()


def test_explicit_midi_device_bypasses_auto_detection(tmp_path):
    device = "/dev/snd/midiC1D0"
    hardware = transport.Hardware(State(), {"midi_device": device}, tmp_path)
    assert hardware.find_midi() == device
