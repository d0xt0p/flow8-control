import asyncio
import json
import logging
import os
from .feedback import parse_snapshot_names, parse_meter_packet
from pathlib import Path

from .protocol import (AUTH, AUTH_ACK, CHAR_UUID, DUMP_REQUEST, SERVICE_UUID,
                       SESSION_START, SysExReader, parse_dump)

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

    async def session(self, device):
        from bleak import BleakClient
        authenticated = asyncio.Event()
        disconnected = asyncio.Event()
        loop = asyncio.get_running_loop()
        def lost(client):
            loop.call_soon_threadsafe(disconnected.set)
        def receive(characteristic, payload):
            if bytes(payload) == AUTH_ACK:
                authenticated.set()
            elif payload and payload[0] == 0x27:
                try:
                    self.state.snapshot_names = parse_snapshot_names(bytes(payload))
                    self.state.touch()
                except (ValueError, UnicodeError) as error:
                    LOG.warning("Snapshot names ignored: %s", error)
            elif payload and payload[0] == 0x22:
                try:
                    self.state.update_meters(parse_meter_packet(bytes(payload)))
                except ValueError:
                    pass

        async with BleakClient(device, disconnected_callback=lost, timeout=20) as client:
            characteristic = client.services.get_characteristic(CHAR_UUID)
            if characteristic is None:
                raise RuntimeError("FLOW control characteristic not found")
            await client.start_notify(characteristic, receive)
            response = "write" in characteristic.properties
            # One retry handles the first-session timing seen on the test mixer.
            for attempt in range(2):
                await asyncio.sleep(0.6)
                await client.write_gatt_char(characteristic, AUTH, response=response)
                try:
                    await asyncio.wait_for(authenticated.wait(), 8)
                    break
                except TimeoutError:
                    if attempt == 1:
                        raise RuntimeError("FLOW application handshake not acknowledged")
            self.state.connected("ble", True)
            self.data_dir.mkdir(parents=True, exist_ok=True)
            path = self.data_dir / "bluetooth.json"
            temporary = path.with_suffix(".tmp")
            temporary.write_text(json.dumps({"address": device.address.upper()}))
            temporary.replace(path)
            await client.write_gatt_char(characteristic, SESSION_START, response=response)
            await asyncio.sleep(0.6)
            await client.write_gatt_char(characteristic, bytes.fromhex("07 01 08"), response=response)
            if self.options.get("meter_context"):
                context = bytes.fromhex(self.options["meter_context"])
                if len(context) != 19 or context[:2] != b"\x21\x01" or sum(context[:-1]) % 256 != context[-1]:
                    raise ValueError("Invalid read-only meter subscription context")
                await client.write_gatt_char(characteristic, context, response=response)
            LOG.info("BLE session authenticated; state feedback active")
            while client.is_connected and not self.stop.is_set() and not disconnected.is_set():
                self.refresh.clear()
                await client.write_gatt_char(characteristic, DUMP_REQUEST, response=response)
                tasks = [asyncio.create_task(event.wait())
                         for event in (self.refresh, disconnected, self.stop)]
                try:
                    await asyncio.wait(tasks, timeout=self.options["poll_interval"],
                                       return_when=asyncio.FIRST_COMPLETED)
                    if self.refresh.is_set():
                        await asyncio.sleep(0.25)
                finally:
                    for task in tasks:
                        task.cancel()
                    await asyncio.gather(*tasks, return_exceptions=True)

    async def ble_loop(self):
        while not self.stop.is_set():
            try:
                address = self.remembered_address()
                cached = await self.cached_device(address)
                if cached:
                    try:
                        LOG.info("BLE reconnect using BlueZ cache, without discovery")
                        await self.session(cached)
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
            except Exception as error:
                LOG.warning("BLE: %s", error)
            finally:
                self.state.connected("ble", False)
            if not self.stop.is_set():
                await asyncio.sleep(10)

