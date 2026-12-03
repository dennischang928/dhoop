"""USB serial source (pyserial, reader thread).

Opening the port resets the XIAO (it then calibrates the gyro for ~2 s and
starts streaming after ~5 s). The port is opened with DTR/RTS low like the
firmware's own scripts. The firmware doesn't read serial input, so zero-yaw
is BLE only.
"""
from __future__ import annotations

import time
from dataclasses import dataclass

from ..protocol import BAUD, ESPRESSIF_VID, LineAssembler
from .base import Source


@dataclass
class PortInfo:
    device: str
    description: str
    espressif: bool

    @property
    def label(self) -> str:
        tag = "  [Espressif]" if self.espressif else ""
        return f"{self.device} - {self.description}{tag}"


def list_ports() -> list[PortInfo]:
    from serial.tools import list_ports as lp

    ports = []
    for p in lp.comports():
        ports.append(PortInfo(p.device, p.description or "", p.vid == ESPRESSIF_VID))
    # Espressif first, then usbmodem/COM ports, then the rest; macOS cu.* before tty.*
    ports.sort(key=lambda p: (not p.espressif, "Bluetooth" in p.device or "debug" in p.device,
                              p.device.startswith("/dev/tty."), p.device))
    return ports


def auto_port() -> str | None:
    ports = list_ports()
    for p in ports:
        if p.espressif and not p.device.startswith("/dev/tty."):
            return p.device
    for p in ports:
        if "usbmodem" in p.device:
            return p.device
    return None


class SerialSource(Source):
    name = "serial"

    def __init__(self, hub, port: str | None = None, auto_reconnect: bool = True):
        super().__init__(hub, auto_reconnect)
        self.port = port  # None = auto-pick the Espressif port
        self._ser = None
        self.opened_count = 0

    def _wake(self) -> None:
        ser = self._ser
        if ser is not None:
            try:
                ser.cancel_read()
            except Exception:
                pass

    def run(self) -> None:
        import serial

        while not self._stop.is_set():
            port = self.port or auto_port()
            if not port:
                self.hub.set_status("serial: no Espressif port found, waiting...", connected=False)
                if not self.auto_reconnect or self._stop.wait(1.0):
                    break
                continue
            ser = serial.serial_for_url(port, do_not_open=True)  # also accepts test URLs
            ser.baudrate, ser.timeout = BAUD, 0.2
            ser.dtr, ser.rts = False, False  # same as the firmware's scripts
            try:
                ser.open()
            except (serial.SerialException, OSError) as exc:
                self.hub.set_status(f"serial: can't open {port}: {exc}", connected=False)
                if not self.auto_reconnect or self._stop.wait(1.0):
                    break
                continue
            self._ser = ser
            self.opened_count += 1
            self.hub.connection_started()
            self.hub.set_status(f"serial: {port} open (board resets, data in ~5 s)", connected=True)
            self.hub.console(f"opened {port} @ {BAUD} (board resets on open)")
            assembler = LineAssembler()
            streaming = False
            try:
                while not self._stop.is_set():
                    chunk = ser.read(ser.in_waiting or 1)
                    for line in assembler.feed(chunk) if chunk else ():
                        kind = self.hub.feed_line(line, self.name)
                        if not streaming and kind in ("normal", "raw"):
                            streaming = True
                            self.hub.set_status(f"serial: streaming from {port}", connected=True)
            except (serial.SerialException, OSError, TypeError) as exc:
                if not self._stop.is_set():
                    self.hub.console(f"serial link lost: {exc}")
            finally:
                self._ser = None
                try:
                    ser.close()
                except Exception:
                    pass
            if self._stop.is_set():
                break
            self.hub.set_status(f"serial: {port} lost, reconnecting..." if self.auto_reconnect
                                else f"serial: {port} closed", connected=False)
            if not self.auto_reconnect or self._stop.wait(1.0):
                break
        self.hub.set_status("serial: disconnected", connected=False)
