import asyncio
from types import ModuleType, SimpleNamespace
import sys

import pytest

from backend.bluez import BluezConnection
from backend.protocol import CHAR_UUID, SERVICE_UUID

DEVICE = "/org/bluez/hci0/dev_00_11_22_33_44_55"
SERVICE = DEVICE + "/service0009"
CHAR = SERVICE + "/char000a"


class Variant:
    def __init__(self, signature, value):
        self.value = value


class Bus:
    def __init__(self, fail=None):
        self.calls, self.handlers = [], []
        self.connected = False
        self.closed = False
        self.fail = fail

    async def connect(self):
        return self

    def add_message_handler(self, handler):
        self.handlers.append(handler)

    def remove_message_handler(self, handler):
        self.handlers.remove(handler)

    def disconnect(self):
        self.closed = True

    async def call(self, message):
        self.calls.append(message)
        await asyncio.sleep(0)
        body = []
        if message.member == self.fail:
            return SimpleNamespace(message_type="error", error_name="org.bluez.Error.Failed", body=[])
        if message.member == "Connect":
            self.connected = True
        elif message.member == "Get":
            body = [Variant("b", self.connected)]
        elif message.member == "Disconnect":
            self.connected = False
        elif message.member == "GetManagedObjects":
            body = [{
                SERVICE: {"org.bluez.GattService1": {"UUID": Variant("s", SERVICE_UUID)}},
                CHAR: {"org.bluez.GattCharacteristic1": {"UUID": Variant("s", CHAR_UUID),
                    "Service": Variant("o", SERVICE), "Flags": Variant("as", ["write", "notify"])}},
                "/other/service/char": {"org.bluez.GattCharacteristic1": {"UUID": Variant("s", CHAR_UUID),
                    "Service": Variant("o", SERVICE), "Flags": Variant("as", ["write", "notify"])}},
            }]
        return SimpleNamespace(message_type="return", body=body)


@pytest.fixture
def bluez_bus(monkeypatch):
    bus = Bus()
    module = ModuleType("dbus_fast")
    module.Message = lambda **kwargs: SimpleNamespace(**kwargs)
    module.Variant = Variant
    constants = ModuleType("dbus_fast.constants")
    constants.MessageType = SimpleNamespace(ERROR="error")
    constants.BusType = SimpleNamespace(SYSTEM=1)
    aio = ModuleType("dbus_fast.aio")
    aio.MessageBus = lambda **kwargs: bus
    for name, value in (("dbus_fast", module), ("dbus_fast.constants", constants), ("dbus_fast.aio", aio)):
        monkeypatch.setitem(sys.modules, name, value)
    return bus


def connection(bus, receive=lambda _: None, lost=lambda: None):
    device = SimpleNamespace(address="00:11:22:33:44:55", details={"path": DEVICE})
    return BluezConnection(device, receive, lost)


def test_target_selection_atomic_fragment_writes_and_cleanup(bluez_bus):
    async def scenario():
        received, disconnected = [], []
        async with connection(bluez_bus, received.append, lambda: disconnected.append(True)) as client:
            assert client.characteristic == CHAR and client.connected
            await asyncio.gather(client.write(0x19, b"A" * 22), client.write(0x32, b"B" * 22))
            packets = [m.body[0] for m in bluez_bus.calls if m.member == "WriteValue"]
            assert [p[0] for p in packets] == [0x19, 0x19, 0x32, 0x32]
            assert packets[0][2] == packets[1][2] != packets[2][2]
            client.signal(SimpleNamespace(path="/other/service/char", interface="org.freedesktop.DBus.Properties",
                member="PropertiesChanged", body=["org.bluez.GattCharacteristic1", {"Value": Variant("ay", b"other")}]))
            assert received == []
            client.signal(SimpleNamespace(path=CHAR, interface="org.freedesktop.DBus.Properties",
                member="PropertiesChanged", body=["org.bluez.GattCharacteristic1", {"Value": Variant("ay", b"target")}]))
            assert received == [b"target"]
        assert bluez_bus.closed and not bluez_bus.handlers and not bluez_bus.connected
        members = [m.member for m in bluez_bus.calls]
        assert "StopNotify" in members and "StopDiscovery" in members and "Disconnect" in members
        filters = next(m.body[0] for m in bluez_bus.calls if m.member == "SetDiscoveryFilter")
        assert filters["Pattern"].value == "00:11:22:33:44:55"
    asyncio.run(scenario())


def test_failed_subscription_releases_connection_and_discovery(bluez_bus):
    async def scenario():
        bluez_bus.fail = "StartNotify"
        with pytest.raises(OSError):
            async with connection(bluez_bus):
                pytest.fail("Failed subscription must not enter a live session")
        assert bluez_bus.closed and not bluez_bus.connected
        members = [m.member for m in bluez_bus.calls]
        assert "Disconnect" in members and "StopDiscovery" in members
    asyncio.run(scenario())


def test_target_disconnect_invalidates_live_connection(bluez_bus):
    async def scenario():
        lost = []
        async with connection(bluez_bus, lost=lambda: lost.append(True)) as client:
            client.signal(SimpleNamespace(path=DEVICE, interface="org.freedesktop.DBus.Properties",
                member="PropertiesChanged", body=["org.bluez.Device1", {"Connected": Variant("b", False)}]))
            assert lost == [True] and not client.connected
            with pytest.raises(OSError, match="disconnected"):
                await client.write(6, bytes((9, 9, 190)))
    asyncio.run(scenario())
