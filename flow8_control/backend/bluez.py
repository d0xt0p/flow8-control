"""FLOW8-only BlueZ connection with bounded calls and session-owned discovery.

The HA application is Linux-only. Scanner selection remains in transport.py;
this connection uses BlueZ directly to avoid cached Bleak service races.
"""
import asyncio

from .ble_protocol import encode_frames
from .protocol import CHAR_UUID, SERVICE_UUID


class BluezConnection:
    def __init__(self, device, receive, lost):
        self.device, self.receive, self.lost = device, receive, lost
        self.path = device.details["path"]
        self.adapter = self.path.rsplit("/dev_", 1)[0]
        self.bus = None
        self.characteristic = None
        self.notifying = False
        self.discovering = False
        self.connected = False
        self.closing = False
        self.lock = asyncio.Lock()
        self.frame_size = 20
        self.tag = 0

    async def call(self, path, interface, member, signature="", body=None,
                   destination="org.bluez", timeout=12):
        from dbus_fast import Message
        from dbus_fast.constants import MessageType
        reply = await asyncio.wait_for(self.bus.call(Message(
            destination=destination, path=path, interface=interface,
            member=member, signature=signature, body=body or [])), timeout)
        if reply.message_type == MessageType.ERROR:
            # Do not expose arbitrary BlueZ device metadata in API/log messages.
            raise OSError(f"BlueZ {member}: {reply.error_name}")
        return reply.body

    async def property(self, path, interface, name):
        result = await self.call(path, "org.freedesktop.DBus.Properties", "Get",
                                 "ss", [interface, name])
        return result[0].value

    def signal(self, message):
        if message.interface != "org.freedesktop.DBus.Properties" or message.member != "PropertiesChanged":
            return
        if not message.body or len(message.body) < 2:
            return
        interface, values = message.body[:2]
        if message.path == self.path and interface == "org.bluez.Device1":
            value = values.get("Connected")
            if value is not None and not value.value:
                self.connected = False
                if not self.closing:
                    self.lost()
        if message.path == self.characteristic and interface == "org.bluez.GattCharacteristic1":
            value = values.get("Value")
            if value is not None:
                self.receive(bytes(value.value))

    async def __aenter__(self):
        from dbus_fast.aio import MessageBus
        from dbus_fast.constants import BusType
        from dbus_fast import Variant
        try:
            self.bus = await asyncio.wait_for(MessageBus(bus_type=BusType.SYSTEM).connect(), 10)
            self.bus.add_message_handler(self.signal)
            device_rule = ("type='signal',sender='org.bluez',interface='org.freedesktop.DBus.Properties',"
                           f"member='PropertiesChanged',path='{self.path}'")
            await self.call("/org/freedesktop/DBus", "org.freedesktop.DBus", "AddMatch", "s",
                            [device_rule], destination="org.freedesktop.DBus")
            if not await self.property(self.path, "org.bluez.Device1", "Connected"):
                # A targeted scan refreshes the radio's address information before
                # connecting. The filter and discovery lease belong to this bus.
                await self.call(self.adapter, "org.bluez.Adapter1", "SetDiscoveryFilter", "a{sv}",
                                [{"Transport": Variant("s", "le"),
                                  "Pattern": Variant("s", self.device.address)}])
                await self.call(self.adapter, "org.bluez.Adapter1", "StartDiscovery")
                self.discovering = True
                await asyncio.sleep(.5)
                await self.call(self.path, "org.bluez.Device1", "Connect", timeout=20)
            self.connected = True
            async with asyncio.timeout(10):
                while not await self.property(self.path, "org.bluez.Device1", "ServicesResolved"):
                    if not await self.property(self.path, "org.bluez.Device1", "Connected"):
                        raise OSError("FLOW 8 disconnected during service discovery")
                    await asyncio.sleep(.1)
            # Standard ObjectManager enumeration is required by BlueZ GATT. Keep
            # only this selected peripheral's service UUIDs; never retain others.
            objects = (await self.call("/", "org.freedesktop.DBus.ObjectManager", "GetManagedObjects"))[0]
            services = {path for path, interfaces in objects.items()
                        if path.startswith(self.path + "/")
                        and "org.bluez.GattService1" in interfaces
                        and interfaces["org.bluez.GattService1"].get("UUID") is not None
                        and interfaces["org.bluez.GattService1"]["UUID"].value.lower() == SERVICE_UUID}
            candidates = []
            for path, interfaces in objects.items():
                if not path.startswith(self.path + "/"):
                    continue
                props = interfaces.get("org.bluez.GattCharacteristic1", {})
                if (props.get("UUID") is not None and props["UUID"].value.lower() == CHAR_UUID
                        and props.get("Service") is not None and props["Service"].value in services):
                    candidates.append((path, props))
            del objects
            if len(candidates) != 1:
                raise OSError("FLOW 8 control characteristic is unavailable")
            self.characteristic, props = candidates[0]
            if "write" not in props.get("Flags", Variant("as", [])).value:
                raise OSError("FLOW 8 control characteristic is not writable")
            mtu = props.get("MTU")
            if mtu is not None:
                self.frame_size = max(20, min(512, mtu.value - 3))
            char_rule = ("type='signal',sender='org.bluez',interface='org.freedesktop.DBus.Properties',"
                         f"member='PropertiesChanged',path='{self.characteristic}'")
            await self.call("/org/freedesktop/DBus", "org.freedesktop.DBus", "AddMatch", "s",
                            [char_rule], destination="org.freedesktop.DBus")
            await self.call(self.characteristic, "org.bluez.GattCharacteristic1", "StartNotify")
            self.notifying = True
            self.connected = True
            if self.discovering:
                await self.call(self.adapter, "org.bluez.Adapter1", "StopDiscovery")
                self.discovering = False
            return self
        except BaseException:
            await self.close()
            raise

    async def write_packets(self, packets):
        from dbus_fast import Variant
        async with self.lock:
            if not self.connected or self.closing:
                raise OSError("FLOW 8 BLE is disconnected")
            for packet in packets:
                await self.call(self.characteristic, "org.bluez.GattCharacteristic1", "WriteValue",
                                "aya{sv}", [packet, {"type": Variant("s", "request")}], timeout=8)

    async def write(self, kind, payload=b""):
        self.tag = (self.tag + 1) % 256
        await self.write_packets(encode_frames(kind, payload, size=self.frame_size, tag=self.tag))

    async def close(self):
        self.closing = True
        if self.bus is None:
            return
        try:
            if self.notifying:
                try:
                    await self.call(self.characteristic, "org.bluez.GattCharacteristic1", "StopNotify", timeout=3)
                except Exception:
                    pass
            if self.discovering:
                try:
                    await self.call(self.adapter, "org.bluez.Adapter1", "StopDiscovery", timeout=3)
                except Exception:
                    pass
            if self.connected:
                try:
                    await self.call(self.path, "org.bluez.Device1", "Disconnect", timeout=3)
                except Exception:
                    pass
        finally:
            self.connected = False
            self.bus.remove_message_handler(self.signal)
            self.bus.disconnect()
            self.bus = None

    async def __aexit__(self, *_):
        await self.close()
