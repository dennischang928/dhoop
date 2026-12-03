"""BLE source (bleak) running its own asyncio loop in a worker thread.

A dedicated loop thread (rather than qasync on the Qt thread) keeps the data
path off the GUI thread and avoids the Windows STA/COM issue bleak's WinRT
backend has with GUI threads. Works the same on macOS (CoreBluetooth) and
Windows (WinRT).

Notifications may split a line or carry several; LineAssembler rejoins them.
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass

from ..protocol import BLE_NAME, HRS_MEASUREMENT, NUS_RX, NUS_SERVICE, NUS_TX, LineAssembler, parse_hrs
from .base import Source


def _bleak():
    """Imported lazily (and patched by the tests)."""
    from bleak import BleakClient, BleakScanner

    return BleakScanner, BleakClient


@dataclass
class BleDevice:
    name: str
    address: str
    rssi: int | None

    @property
    def label(self) -> str:
        rssi = f", {self.rssi} dBm" if self.rssi is not None else ""
        return f"{self.name} ({self.address}{rssi})"


def scan_devices(timeout: float = 5.0, name: str = BLE_NAME) -> list[BleDevice]:
    """Blocking scan (run it in a worker thread). Returns Dhoop-like devices."""
    scanner_cls, _ = _bleak()

    async def go():
        found = await scanner_cls.discover(timeout=timeout, return_adv=True)
        out = []
        for dev, adv in found.values():
            dev_name = adv.local_name or dev.name or ""
            uuids = [u.lower() for u in (adv.service_uuids or [])]
            if name.lower() in dev_name.lower() or NUS_SERVICE in uuids:
                out.append(BleDevice(dev_name or "?", dev.address, adv.rssi))
        out.sort(key=lambda d: -(d.rssi if d.rssi is not None else -999))
        return out

    return asyncio.run(go())


class BleSource(Source):
    name = "BLE"
    can_zero_yaw = True

    def __init__(self, hub, address: str | None = None, device_name: str = BLE_NAME,
                 auto_reconnect: bool = True, scan_timeout: float = 8.0, retry_delay: float = 1.0):
        super().__init__(hub, auto_reconnect)
        self.address = address
        self.device_name = device_name
        self.scan_timeout = scan_timeout
        self.retry_delay = retry_delay
        self._loop: asyncio.AbstractEventLoop | None = None
        self._stop_async: asyncio.Event | None = None
        self._client = None
        self.assembler = LineAssembler()
        self.connections = 0

    # called from the GUI thread
    def _wake(self) -> None:
        loop, ev = self._loop, self._stop_async
        if loop and ev and not loop.is_closed():
            try:
                loop.call_soon_threadsafe(ev.set)
            except RuntimeError:
                pass

    def zero_yaw(self) -> bool:
        loop, client = self._loop, self._client
        if not (loop and client):
            return False
        fut = asyncio.run_coroutine_threadsafe(client.write_gatt_char(NUS_RX, b"z", response=False), loop)
        fut.add_done_callback(lambda f: f.exception() and self.hub.console(f"zero yaw failed: {f.exception()}"))
        return True

    # notification handlers (run in the BLE loop thread)
    def on_tx(self, _sender, data: bytearray) -> None:
        for line in self.assembler.feed(bytes(data)):
            self.hub.feed_line(line, self.name)

    def on_hrs(self, _sender, data: bytearray) -> None:
        self.hub.hrs_bpm = parse_hrs(bytes(data))

    def run(self) -> None:
        asyncio.run(self._main())

    async def _sleep(self, seconds: float) -> bool:
        """Interruptible sleep; True if stop was requested."""
        try:
            await asyncio.wait_for(self._stop_async.wait(), seconds)
        except asyncio.TimeoutError:
            pass
        return self._stop.is_set()

    async def _main(self) -> None:
        scanner_cls, client_cls = _bleak()
        self._loop = asyncio.get_running_loop()
        self._stop_async = asyncio.Event()
        if self._stop.is_set():
            return
        while not self._stop.is_set():
            target = self.address or self.device_name
            self.hub.set_status(f"BLE: scanning for {target}...", connected=False)
            try:
                if self.address:
                    dev = await scanner_cls.find_device_by_address(self.address, timeout=self.scan_timeout)
                else:
                    dev = await scanner_cls.find_device_by_name(self.device_name, timeout=self.scan_timeout)
            except Exception as exc:
                self.hub.console(f"BLE scan failed: {exc}")
                dev = None
            if self._stop.is_set():
                break
            if dev is None:
                self.hub.set_status(f"BLE: {target} not found", connected=False)
                if not self.auto_reconnect or await self._sleep(self.retry_delay):
                    break
                continue

            disconnected = asyncio.Event()
            client = client_cls(dev, disconnected_callback=lambda _c: disconnected.set())
            try:
                self.hub.set_status(f"BLE: connecting to {target}...", connected=False)
                await client.connect()
                self.assembler.reset()
                self._client = client
                self.connections += 1
                self.hub.connection_started()
                await client.start_notify(NUS_TX, self.on_tx)
                try:
                    await client.start_notify(HRS_MEASUREMENT, self.on_hrs)
                except Exception:
                    pass  # heart-rate service is optional for this tool
                self.hub.set_status(f"BLE: connected to {getattr(dev, 'name', None) or target}", connected=True)
                self.hub.console(f"BLE connected ({getattr(dev, 'address', target)})")
                waits = [asyncio.ensure_future(disconnected.wait()), asyncio.ensure_future(self._stop_async.wait())]
                await asyncio.wait(waits, return_when=asyncio.FIRST_COMPLETED)
                for w in waits:
                    w.cancel()
            except Exception as exc:
                self.hub.console(f"BLE error: {exc}")
            finally:
                self._client = None
                try:
                    if client.is_connected:
                        await client.disconnect()
                except Exception:
                    pass
            if self._stop.is_set():
                break
            self.hub.set_status("BLE: link lost, reconnecting..." if self.auto_reconnect
                                else "BLE: disconnected", connected=False)
            if not self.auto_reconnect or await self._sleep(self.retry_delay):
                break
        self.hub.set_status("BLE: disconnected", connected=False)
