"""The board's text protocol: line parsing, newline reassembly, BLE constants.

Normal firmware, 25 lines/s:
    yaw:12.3,pitch:-4.5,roll:1.2,bpm:72,pulse:31.4,ir_k:118.2,q:64,mot:0,steps:1234,act:2,spm:108
Raw debug firmware (pio run -e raw), 100 lines/s:
    r:<ir>,<moving>,<led>,<ax>,<ay>,<az>,<cadence>
Everything else on USB (ESP-IDF log lines, boot ROM text) is text, never data.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

NORMAL_FIELDS = ("yaw", "pitch", "roll", "bpm", "pulse", "ir_k", "q", "mot", "steps", "act", "spm")
RAW_FIELDS = ("ir", "moving", "led", "ax", "ay", "az", "cadence")
NORMAL_RATE_HZ = 25.0
RAW_RATE_HZ = 100.0

ACTIVITY_NAMES = {0: "still", 1: "moving", 2: "walking", 3: "running"}
QUALITY_MIN = 35  # firmware ignores readings below this quality
SKIN_IR_K = 20.0  # ir_k above this = sensor touching skin

# BLE (Nordic UART Service + standard Heart Rate Service)
BLE_NAME = "Dhoop"
NUS_SERVICE = "6e400001-b5a3-f393-e0a9-e50e24dcca9e"
NUS_RX = "6e400002-b5a3-f393-e0a9-e50e24dcca9e"  # write "z" = zero yaw
NUS_TX = "6e400003-b5a3-f393-e0a9-e50e24dcca9e"  # notify: text lines
HRS_SERVICE = "0000180d-0000-1000-8000-00805f9b34fb"
HRS_MEASUREMENT = "00002a37-0000-1000-8000-00805f9b34fb"

# USB: Espressif's native USB (USB-Serial-JTAG on the ESP32-S3)
ESPRESSIF_VID = 0x303A
ESPRESSIF_PID = 0x1001
BAUD = 115200

_ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
_IDF_LOG = re.compile(r"^[EWIDV] \(\d+\) ")
_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_KNOWN_PIECE = re.compile(r"^(?:%s):-?[\d.]+$" % "|".join(NORMAL_FIELDS))


@dataclass
class Sample:
    """One data line. kind is "normal" or "raw"; t is seconds on the session clock."""

    kind: str
    values: dict[str, float]
    tokens: dict[str, str] = field(default_factory=dict)  # original text of each value
    extra: dict[str, str] = field(default_factory=dict)  # unknown name:value fields
    t: float = 0.0

    def get(self, name: str, default: float = float("nan")) -> float:
        return self.values.get(name, default)


@dataclass
class Parsed:
    """Result of parse_line. kind: normal | raw | log | text | malformed | empty."""

    kind: str
    text: str
    sample: Sample | None = None


def _number(token: str) -> float | None:
    token = token.strip()
    if not token:
        return None
    try:
        value = float(token)
    except ValueError:
        return None
    if value != value or value in (float("inf"), float("-inf")):
        return None
    return value


def parse_line(line: str) -> Parsed:
    """Classify and parse one line (with or without its newline)."""
    text = _ANSI.sub("", line).strip().strip("\x00")
    if not text:
        return Parsed("empty", text)
    if _IDF_LOG.match(text):
        return Parsed("log", text)

    if text.startswith("r:"):
        parts = text[2:].split(",")
        nums = [_number(p) for p in parts]
        if len(parts) != len(RAW_FIELDS) or any(n is None for n in nums):
            return Parsed("malformed", text)
        values = dict(zip(RAW_FIELDS, nums))  # type: ignore[arg-type]
        tokens = dict(zip(RAW_FIELDS, (p.strip() for p in parts)))
        return Parsed("raw", text, Sample("raw", values, tokens))

    parts = text.split(",")
    values: dict[str, float] = {}
    tokens: dict[str, str] = {}
    extra: dict[str, str] = {}
    ok = True
    for part in parts:
        name, sep, token = part.partition(":")
        name = name.strip()
        num = _number(token) if sep else None
        if num is None or not _NAME.match(name) or name in values or name in extra:
            ok = False
            break
        if name in NORMAL_FIELDS:
            values[name] = num
            tokens[name] = token.strip()
        else:
            extra[name] = token.strip()
    if ok and all(f in values for f in NORMAL_FIELDS):
        return Parsed("normal", text, Sample("normal", values, tokens, extra))
    if ok or any(_KNOWN_PIECE.match(p.strip()) for p in parts):
        return Parsed("malformed", text)  # data, but cut off or garbled
    return Parsed("text", text)  # boot ROM text ("load:0x3fce3818,len:0x508"), prompts, etc.


class LineAssembler:
    """Reassemble newline-terminated lines from arbitrary byte chunks.

    Used for BLE notifications (a line may be split across packets, or one
    packet may hold several lines) and for USB reads.
    """

    def __init__(self, max_len: int = 4096):
        self._buf = bytearray()
        self._max_len = max_len
        self.overflows = 0

    def feed(self, chunk: bytes | bytearray) -> list[str]:
        self._buf.extend(chunk)
        lines = []
        while True:
            i = self._buf.find(b"\n")
            if i < 0:
                break
            lines.append(self._buf[:i].decode("utf-8", errors="replace").rstrip("\r"))
            del self._buf[: i + 1]
        if len(self._buf) > self._max_len:  # no newline for far too long: drop it
            self._buf.clear()
            self.overflows += 1
        return lines

    def reset(self) -> None:
        self._buf.clear()


def parse_hrs(data: bytes | bytearray) -> int | None:
    """Heart Rate Measurement (0x2A37) -> BPM."""
    if len(data) < 2:
        return None
    if data[0] & 0x01:
        if len(data) < 3:
            return None
        return data[1] | (data[2] << 8)
    return data[1]


def format_value(value: float) -> str:
    """Compact text for a value that has no original token (replay, fake)."""
    if value != value:
        return ""
    if float(value).is_integer():
        return str(int(value))
    return f"{value:.6g}"
