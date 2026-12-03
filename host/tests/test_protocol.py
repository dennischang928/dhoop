import math

import pytest

from dhoop_host.protocol import NORMAL_FIELDS, RAW_FIELDS, LineAssembler, parse_hrs, parse_line

NORMAL = "yaw:12.3,pitch:-4.5,roll:1.2,bpm:72,pulse:31.4,ir_k:118.2,q:64,mot:0,steps:1234,act:2,spm:108"


def test_normal_line():
    p = parse_line(NORMAL + "\r\n")
    assert p.kind == "normal"
    s = p.sample
    assert s.values["yaw"] == 12.3 and s.values["pitch"] == -4.5 and s.values["spm"] == 108
    assert set(s.values) == set(NORMAL_FIELDS)
    assert s.tokens["ir_k"] == "118.2" and s.tokens["bpm"] == "72"
    assert s.extra == {}


def test_normal_line_with_unknown_extra_field():
    p = parse_line(NORMAL + ",temp:31.5")
    assert p.kind == "normal"
    assert p.sample.extra == {"temp": "31.5"}


def test_raw_line():
    p = parse_line("r:118234,0,36,0.012,-0.034,0.998,0")
    assert p.kind == "raw"
    assert set(p.sample.values) == set(RAW_FIELDS)
    assert p.sample.values["ir"] == 118234 and p.sample.values["az"] == pytest.approx(0.998)


@pytest.mark.parametrize("line", [
    "I (1234) sensors: something",
    "W (99) main: IMU moved during calibration (std 1.20 dps); using saved bias 3.31 -2.58 0.79",
    "\x1b[0;32mI (2330) main: Streaming: yaw,pitch,roll,bpm,pulse,ir_k,q,mot,steps,act,spm\x1b[0m",
    "E (216) main: IMU not responding at 0x68",
])
def test_idf_log_lines_are_never_data(line):
    p = parse_line(line)
    assert p.kind == "log" and p.sample is None


@pytest.mark.parametrize("line", [
    "ESP-ROM:esp32s3-20210327",
    "Build:Mar 27 2021",
    "rst:0x15 (USB_UART_CHIP_RESET),boot:0x8 (SPI_FAST_FLASH_BOOT)",
    "load:0x3fce3818,len:0x508",
    "entry 0x403c9880",
    "mode:DIO, clock div:1",
])
def test_boot_rom_text(line):
    assert parse_line(line).kind == "text"


@pytest.mark.parametrize("line", [
    NORMAL[:40],  # cut at the end
    NORMAL[25:],  # cut at the start (port opened mid-line)
    "yaw:12.3,pitch:-4.5,roll:1.2",  # too few fields
    NORMAL.replace("bpm:72", "bpm:7x2"),  # garbled number
    NORMAL + ",yaw:1",  # duplicate field
    "r:118234,0,36,0.012",  # raw, too few
    "r:118234,0,36,0.012,-0.034,0.998,0,9",  # raw, too many
    "r:abc,0,36,0.012,-0.034,0.998,0",
    NORMAL.replace("pulse:31.4", "pulse:nan"),
])
def test_malformed(line):
    p = parse_line(line)
    assert p.kind == "malformed" and p.sample is None


def test_empty_and_whitespace():
    assert parse_line("").kind == "empty"
    assert parse_line("\r\n").kind == "empty"
    assert parse_line("\x00\x00").kind == "empty"


def test_assembler_splits_and_joins():
    a = LineAssembler()
    data = (NORMAL + "\n" + NORMAL.replace("72", "73") + "\n").encode()
    out = []
    for i in range(0, len(data), 20):  # BLE-sized pieces, lines split across them
        out += a.feed(data[i:i + 20])
    assert out == [NORMAL, NORMAL.replace("72", "73")]


def test_assembler_many_lines_one_chunk_and_crlf():
    a = LineAssembler()
    assert a.feed(b"a:1\r\nb:2\r\nc:") == ["a:1", "b:2"]
    assert a.feed(b"3\n") == ["c:3"]


def test_assembler_partial_line_kept_until_newline():
    a = LineAssembler()
    assert a.feed(NORMAL[:30].encode()) == []
    assert a.feed(NORMAL[30:].encode()) == []
    assert a.feed(b"\n") == [NORMAL]


def test_assembler_overflow_and_bad_bytes():
    a = LineAssembler(max_len=100)
    a.feed(b"x" * 200)
    assert a.overflows == 1
    assert a.feed(b"\xff\xfeyaw\n") == ["��yaw"]


def test_assembler_reset_drops_partial():
    a = LineAssembler()
    a.feed(b"half a li")
    a.reset()
    assert a.feed(b"ne\n") == ["ne"]


def test_hrs_parse():
    assert parse_hrs(bytes([0x00, 72])) == 72
    assert parse_hrs(bytes([0x06, 58])) == 58  # contact bits set
    assert parse_hrs(bytes([0x01, 0x2C, 0x01])) == 300  # uint16
    assert parse_hrs(b"\x00") is None


def test_values_are_finite():
    p = parse_line(NORMAL)
    assert all(math.isfinite(v) for v in p.sample.values.values())
