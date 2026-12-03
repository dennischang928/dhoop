"""BLE logic against a fake bleak (the real radio can't be used from CI/this shell)."""
import asyncio
import time

from dhoop_host.hub import DataHub
from dhoop_host.protocol import HRS_MEASUREMENT, NUS_RX, NUS_TX
from dhoop_host.sources import ble_src

NORMAL = "yaw:12.3,pitch:-4.5,roll:1.2,bpm:72,pulse:31.4,ir_k:118.2,q:64,mot:0,steps:1234,act:2,spm:108"


def wait_for(cond, timeout=5.0):
    t0 = time.monotonic()
    while not cond():
        if time.monotonic() - t0 > timeout:
            return False
        time.sleep(0.01)
    return True


class Dev:
    name = "Dhoop"
    address = "AA:BB:CC:DD:EE:FF"


class FakeScanner:
    calls = 0
    visible = True

    @classmethod
    async def find_device_by_name(cls, name, timeout=10):
        cls.calls += 1
        await asyncio.sleep(0.01)
        return Dev() if cls.visible and name == "Dhoop" else None

    @classmethod
    async def find_device_by_address(cls, addr, timeout=10):
        await asyncio.sleep(0.01)
        return Dev() if addr == Dev.address else None


class FakeClient:
    instances = []

    def __init__(self, dev, disconnected_callback=None):
        self.dev = dev
        self.cb = disconnected_callback
        self.is_connected = False
        self.notify = {}
        self.writes = []
        self.loop = None
        FakeClient.instances.append(self)

    async def connect(self):
        self.loop = asyncio.get_running_loop()
        self.is_connected = True

    async def start_notify(self, uuid, cb):
        self.notify[uuid] = cb

    async def write_gatt_char(self, uuid, data, response=False):
        self.writes.append((uuid, bytes(data)))

    async def disconnect(self):
        self.is_connected = False

    def drop_link(self):  # the band walks out of range
        def go():
            self.is_connected = False
            self.cb(self)

        self.loop.call_soon_threadsafe(go)

    def push(self, uuid, data: bytes):  # deliver a notification on the BLE loop thread
        self.loop.call_soon_threadsafe(self.notify[uuid], None, bytearray(data))


def patch(monkeypatch):
    FakeClient.instances = []
    FakeScanner.calls = 0
    FakeScanner.visible = True
    monkeypatch.setattr(ble_src, "_bleak", lambda: (FakeScanner, FakeClient))


def test_ble_connect_reassemble_zero_reconnect(monkeypatch):
    patch(monkeypatch)
    hub = DataHub()
    src = ble_src.BleSource(hub, retry_delay=0.05)
    src.start()
    try:
        assert wait_for(lambda: FakeClient.instances and NUS_TX in FakeClient.instances[0].notify)
        c = FakeClient.instances[0]
        assert wait_for(lambda: hub.connected)
        assert HRS_MEASUREMENT in c.notify
        data = (NORMAL + "\n" + NORMAL + "\n").encode()
        for i in range(0, len(data), 20):  # 20-byte notifications split the lines
            c.push(NUS_TX, data[i:i + 20])
        c.push(HRS_MEASUREMENT, bytes([0x06, 71]))
        assert wait_for(lambda: hub.data_lines == 2)
        assert hub.malformed == 0
        assert wait_for(lambda: hub.hrs_bpm == 71)

        assert src.zero_yaw()
        assert wait_for(lambda: c.writes == [(NUS_RX, b"z")])

        c.push(NUS_TX, NORMAL[:30].encode())  # half a line, then the link drops
        c.drop_link()
        assert wait_for(lambda: len(FakeClient.instances) == 2 and hub.connected)
        c2 = FakeClient.instances[1]
        assert wait_for(lambda: NUS_TX in c2.notify)
        c2.push(NUS_TX, (NORMAL + "\n").encode())
        assert wait_for(lambda: hub.data_lines == 3)
        assert hub.malformed == 0  # the stale half line was discarded on reconnect
        assert src.connections == 2
    finally:
        src.stop()
    assert not src.running
    assert hub.status_text == "BLE: disconnected" and not hub.connected


def test_ble_keeps_scanning_until_found(monkeypatch):
    patch(monkeypatch)
    FakeScanner.visible = False
    hub = DataHub()
    src = ble_src.BleSource(hub, retry_delay=0.02)
    src.start()
    try:
        assert wait_for(lambda: FakeScanner.calls >= 3)
        assert "not found" in hub.status_text or "scanning" in hub.status_text
        FakeScanner.visible = True
        assert wait_for(lambda: hub.connected)
    finally:
        src.stop()
    assert not src.running


def test_ble_by_address_and_no_auto_reconnect(monkeypatch):
    patch(monkeypatch)
    hub = DataHub()
    src = ble_src.BleSource(hub, address=Dev.address, auto_reconnect=False)
    src.start()
    assert wait_for(lambda: hub.connected)
    FakeClient.instances[0].drop_link()
    assert wait_for(lambda: not src.running)
    assert len(FakeClient.instances) == 1


def test_zero_yaw_without_link_is_refused():
    assert ble_src.BleSource(DataHub()).zero_yaw() is False
