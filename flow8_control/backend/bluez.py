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
            if value is not Nonesult[name] = {"db": round(db, 2), "cc": db_to_cc(db)}
    return result

class SysExReader:
    """Reassembles fragmented raw MIDI, tolerating real-time bytes."""
    def __init__(self):
        self.pending = bytearray()

    def feed(se== 0xF7:
                    self.pending.append(byte)
                    messages.append(bytes(self.pending))
                    self.pending.clear()
                elif byte & 0x80:
                    self.pending.clear()
                else:
                    self.pending.append(byte)
                    if len(self.pending) > 65536:
                        self.pending.clear()
        return messages

