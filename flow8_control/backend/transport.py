import asyncio
import json
import logging
import os
import time
from .feedback import parse_meter_packet
from pathlib import Path

from .protocol import AUTH, SERVICE_UUID, SysExReader, parse_dump
from .ble_protocol import (BleFrames, control_payload, decode_full_state,
                           decode_presence, decode_snapshot_names, encode_frames)

LOG = logging.getLogger(__name__)
MIDI_ROOT = Path("/dev/snd")
SOUND_SYSFS = Path("/sys/class/sound")
# Confirmed from the FLOW 8's USB descriptors on the target HA OS host.
FLOW_USB_IDS = {("1397", "050c"), ("1397", "050d")}

class Hardware:
    def __init__(self, state, options, data_dir):
        self.state, self.options = state, options
        self.data_dir = Path(data_dir)
        self.refresh = asyncio.Event()
        self.stop = asyncio.Event()
        self.fd = None
        self.write_lock = asyncio.Lock()
        self.ble_lock = asyncio.Lock()
        self.ble = None
        self.ble_pending = None
        self.full_revision = 0
        self.ble_timeout = 8

    def find_midi(self):
        configured = self.options.get("midi_access") or self.options.get("midi_device", "auto")
        if configured != "auto":
            return configured
        matches = []
        for path in MIDI_ROOT.glob("midiC*D*"):
            link = SOUND_SYSFS / path.name / "device"
            resolved = link.resolve()
            for parent in (resolved, *resolved.parents):
                try:
                    if ((parent / "idVendor").read_text().strip().lower(),
                            (parent / "idProduct").read_text().strip().lower()) in FLOW_USB_IDS:
                        matches.append(str(path))
                        break
                except OSError:
                    continue
        if len(matches) > 1:
            raise RuntimeError("Multiple FLOW 8 MIDI ports: set midi_device explicitly")
        return matches[0] if matches else None

    async def usb_loop(self):
        while not self.stop.is_set():
            try:
                path = self.find_midi()
                if not path:
                    raise OSError("FLOW 8 MIDI port not found")
                fd = os.open(path, os.O_RDWR | os.O_NONBLOCK)
                self.fd = fd
                self.state.connected("usb", True)
                LOG.info("USB MIDI connected: %s", path)
                reader = SysExReader()
                try:
                    while not self.stop.is_set():
                        try:
                            chunk = os.read(fd, 4096)
                        except BlockingIOError:
                            await asyncio.sleep(0.04)
                            continue
                        if not chunk:
                            raise OSError("MIDI port disconnected")
                        for message in reader.feed(chunk):
                            try:
                                levels = parse_dump(message)
                            except ValueError as error:
                                LOG.warning("Dump ignored: %s", error)
                                continue
                            self.state.apply_dump(message)
                            if self.options.get("diagnostics_enabled", False):
                                self.data_dir.mkdir(parents=True, exist_ok=True)
                                (self.data_dir / "last_dump.bin").write_bytes(message)
                            LOG.debug("Confirmed %d levels from USB dump", len(levels))
                finally:
                    self.fd = None
                    os.close(fd)
            except OSError as error:
                self.state.error = str(error)
                self.state.connected("usb", False)
                LOG.warning("USB: %s", error)
            except RuntimeError as error:
                self.state.error = str(error)
                self.state.connected("usb", False)
                LOG.warning("USB: %s", error)
            if not self.stop.is_set():
                await asyncio.sleep(3)

    async def send(self, data):
        async with self.write_lock:
            if self.fd is None:
                raise OSError("USB MIDI is disconnected")
            # Raw MIDI preserves message ordering. No MIDI reset is sent on close.
            if os.write(self.fd, data) != len(data):
                raise OSError("Incomplete MIDI write; hardware state must be re-read")

    def remembered_address(self):
        configured = self.options.get("bluetooth_address", "").strip()
        if configured:
            return configured.upper()
        try:
            return json.loads((self.data_dir / "bluetooth.json").read_text())["address"]
        except (OSError, ValueError, KeyError, TypeError):
            return None

    async def cached_device(self, address):
        # Import Linux-only modules only when the hardware worker runs.
        from bleak.backends.device import BLEDevice
        from dbus_fast import Message
        from dbus_fast.aio import MessageBus
        from dbus_fast.constants import BusType, MessageType

        bus = await asyncio.wait_for(MessageBus(bus_type=BusType.SYSTEM).connect(), 10)
        try:
            reply = await asyncio.wait_for(bus.call(Message(
                destination="org.bluez", path="/",
                interface="org.freedesktop.DBus.ObjectManager", member="GetManagedObjects")), 10)
            if reply.message_type == MessageType.ERROR:
                raise RuntimeError(f"BlueZ: {reply.error_name}")
            candidates = []
            for path, interfaces in reply.body[0].items():
                variants = interfaces.get("org.bluez.Device1")
                if variants is None:
                    continue
                props = {key: value.value for key, value in variants.items()}
                current = props.get("Address", "").upper()
                services = [uuid.lower() for uuid in props.get("UUIDs", [])]
                matches = current == address if address else (
                    props.get("Name", "").upper() == "FLOW 8 LE" or SERVICE_UUID in services)
                if matches:
                    candidates.append(BLEDevice(current, props.get("Name"),
                                                {"path": path, "props": props}))
            if len(candidates) > 1:
                raise RuntimeError("Multiple cached FLOW 8 devices: set bluetooth_address")
            return candidates[0] if candidates else None
        finally:
            bus.disconnect()

    async def discover(self, address):
        from bleak import BleakScanner
        LOG.info("BLE fallback discovery")
        if address:
            return await BleakScanner.find_device_by_address(address, timeout=20)
        def matches(device, advertisement):
            return ((advertisement.local_name or device.name or "").upper() == "FLOW 8 LE"
                    or SERVICE_UUID in [s.lower() for s in advertisement.service_uuids])
        return await BleakScanner.find_device_by_filter(matches, timeout=20)

    async def send_ble(self, command):
        """Exactly one parameter transaction, acknowledged by matching wire data."""
        async with self.ble_lock:
            connection = self.ble
            if not connection or not connection.connected or not self.state.ble_fresh:
                raise OSError("Fresh FLOW 8 BLE state is required")
            kind, payload = control_payload(command)
            future = asyncio.get_running_loop().create_future()
            self.ble_pending = (kind, payload, future)
            try:
                await connection.write(kind, payload)
                await asyncio.wait_for(future, self.ble_timeout)
                if command["op"] == "phones":
                    revision = self.full_revision
                    await connection.write(0x37)
                    async with asyncio.timeout(self.ble_timeout):
                        while not (self.full_revision > revision and self.state.ble_fresh
                                   and self.state.phones["raw"] == command["value"]):
                            if self.ble is not connection or not connection.connected:
                                raise OSError("BLE disconnected before PHONES readback")
                            await asyncio.sleep(.05)
                else:
                    await connection.write(7)  # Refresh actual names after the acknowledged edit.
                self.refresh.set()
            except TimeoutError as error:
                self.refresh.set()
                raise OSError("Mixer acknowledgement timed out; result unknown. Read state before retrying.") from error
            finally:
                self.ble_pending = None
                if not future.done():
                    future.cancel()
                elif not future.cancelled():
                    # A disconnect can arrive while WriteValue is still pending.
                    # Consume its exception even if that write failed first.
                    future.exception()

    def receive_ble(self, kind, payload):
        if kind == 0x38:
            self.state.apply_ble_state(decode_full_state(payload))
            self.full_revision += 1
            self.state.set_ble_status("ready", "Свежие данные микшера получены")
        elif kind == 0x33:
            self.state.update_presence(*decode_presence(payload))
        elif kind == 6 and len(payload) == 3 and payload[:2] == b"\x09\x09":
            self.state.update_phones(payload[2])
        elif kind == 0x27:
            self.state.snapshot_names = decode_snapshot_names(payload)
            self.state.snapshot_names_known = True
            self.state.touch()
        elif kind == 0x22:
            self.state.update_meters(parse_meter_packet(encode_frames(kind, payload)[0]))
        elif kind in (0x19, 0x32, 0x12):
            if not payload or payload[0] >= 15:
                raise ValueError("Invalid snapshot acknowledgement slot")
            if kind == 0x12:
                if len(payload) != 1:
                    raise ValueError("Invalid snapshot deletion acknowledgement")
                name = None
            else:
                if len(payload) < 2 or payload[1] > 20 or len(payload) != payload[1] + 2:
                    raise ValueError("Invalid snapshot acknowledgement name")
                name = payload[2:].decode("utf-8")
                if any(not c.isprintable() for c in name):
                    raise ValueError("Invalid snapshot acknowledgement characters")
            self.state.snapshot_names[payload[0]] = name
            self.state.touch()
        pending = self.ble_pending
        if pending and pending[:2] == (kind, payload) and not pending[2].done():
            pending[2].set_result(True)

    async def session(self, device):
        from .bluez import BluezConnection
        authenticated = asyncio.Event()
        disconnected = asyncio.Event()
        reader = BleFrames()
        started = time.monotonic()
        def lost():
            disconnected.set()
            self.state.connected("ble", False)
            if self.ble_pending and not self.ble_pending[2].done():
                self.ble_pending[2].set_exception(OSError("FLOW 8 disconnected; command result unknown"))
        def receive(packet):
            try:
                message = reader.feed(packet)
                if message is None:
                    return
                kind, payload = message
                if kind == 0x36 and not payload:
                    authenticated.set()
                else:
                    self.receive_ble(kind, payload)
            except (ValueError, UnicodeError) as error:
                if packet and packet[0] == 0x38:
                    self.state.ble_clock = None
                    self.state.set_ble_status("limited", "Формат состояния не поддерживается; PHONES и разъёмы недоступны")
                LOG.debug("Ignored BLE message: %s", error)
        try:
            self.state.set_ble_status("connecting", "Подключение к FLOW 8")
            async with BluezConnection(device, receive, lost) as connection:
                self.ble = connection
                self.state.set_ble_status("authenticating", "Подтверждение соединения с микшером")
                for attempt in range(2):
                    await connection.write_packets([AUTH])
                    try:
                        await asyncio.wait_for(authenticated.wait(), 6)
                        break
                    except TimeoutError:
                        if attempt:
                            raise OSError("PAIR REMOTE: FLOW 8 did not acknowledge the application session")
                await connection.write(0x37)
                await connection.write(7)
                self.state.connected("ble", True)
                self.data_dir.mkdir(parents=True, exist_ok=True)
                path = self.data_dir / "bluetooth.json"
                temporary = path.with_suffix(".tmp")
                temporary.write_text(json.dumps({"address": device.address.upper()}))
                temporary.replace(path)
                if self.options.get("meter_context"):
                    context = bytes.fromhex(self.options["meter_context"])
                    if len(context) != 19 or context[:2] != b"\x21\x01" or sum(context[:-1]) % 256 != context[-1]:
                        raise ValueError("Invalid read-only meter subscription context")
                    await connection.write_packets([context])
                LOG.info("BLE session authenticated; waiting for mixer state")
                while connection.connected and not self.stop.is_set() and not disconnected.is_set():
                    if (time.monotonic() - started > self.state.timeout and not self.state.ble_fresh
                            and self.state.ble_status["state"] != "limited"):
                        raise OSError("FLOW 8 BLE state response expired; reconnecting")
                    self.refresh.clear()
                    await connection.write(0x4B)
                    await connection.write(0x37)
                    if self.state.ble_fresh:
                        self.state.set_ble_status("ready", "Свежие данные микшера получены")
                    tasks = [asyncio.create_task(event.wait())
                             for event in (self.refresh, disconnected, self.stop)]
                    try:
                        await asyncio.wait(tasks, timeout=self.options["poll_interval"],
                                           return_when=asyncio.FIRST_COMPLETED)
                        if self.refresh.is_set():
                            await asyncio.sleep(.25)
                    finally:
                        for task in tasks:
                            task.cancel()
                        await asyncio.gather(*tasks, return_exceptions=True)
        finally:
            self.ble = None
            reader.clear()
            lost()

    async def ble_loop(self):
        failures = 0
        while not self.stop.is_set():
            try:
                address = self.remembered_address()
                cached = await self.cached_device(address)
                if cached:
                    try:
                        LOG.info("BLE reconnect using BlueZ cache, without discovery")
                        await self.session(cached)
                        failures = 0
                        if not self.stop.is_set():
                            await asyncio.sleep(3)
                        continue
                    except Exception as error:
                        LOG.warning("BLE cached connection: %s", error)
                    finally:
                        self.state.connected("ble", False)
                device = await self.discover(address)
                if device is None:
                    raise RuntimeError("FLOW 8 LE not found; PAIR APP may be needed for first connection")
                await self.session(device)
                failures = 0
            except Exception as error:
                failures += 1
                pairing = failures >= 3 or "PAIR" in str(error)
                self.state.set_ble_status("pairing_required" if pairing else "reconnecting",
                    "Закройте FLOW Mix. При необходимости включите MENU → BT PAIRING → PAIR REMOTE на микшере. Повторяем подключение."
                    if pairing else "Повторное подключение к FLOW 8")
                LOG.warning("BLE: %s", error)
            finally:
                self.state.connected("ble", False)
            if not self.stop.is_set():
                try:
                    await asyncio.wait_for(self.stop.wait(), min(30, 3 * 2**min(failures, 4)))
                except TimeoutError:
                    pass

