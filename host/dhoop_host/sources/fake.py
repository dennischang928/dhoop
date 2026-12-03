"""Simulated Dhoop band, producing text lines in exactly the firmware's format
(boot text and ESP-IDF log lines included), so the whole path is exercised.

A 120 s scenario repeats: off skin on the table -> on the wrist sitting
(heart rate locks after ~10 s) -> walking -> running -> resting.
"""
from __future__ import annotations

import math
import random
import time

from ..protocol import NORMAL_RATE_HZ, RAW_RATE_HZ
from .base import Source

BOOT_LINES = [
    "ESP-ROM:esp32s3-20210327",
    "Build:Mar 27 2021",
    "rst:0x15 (USB_UART_CHIP_RESET),boot:0x8 (SPI_FAST_FLASH_BOOT)",
    "I (276) main_task: Started on CPU0",
    "I (296) main: IMU @0x68 WHO_AM_I=0x70",
    "I (300) main: Calibrating gyro, keep the IMU still...",
    "I (2310) main: Gyro bias (dps): 3.31 -2.58 0.79 (calibrated, saved)",
    "I (2320) main: MAX30102 @0x57 PART_ID=0x15",
    "I (2330) main: Streaming: yaw,pitch,roll,bpm,pulse,ir_k,q,mot,steps,act,spm",
]

SCENARIO = [  # (start s, phase)
    (0, "table"), (15, "sitting"), (55, "walking"), (85, "running"), (100, "resting"),
]
CYCLE = 120.0


def phase_at(t: float) -> tuple[str, float]:
    """(phase name, seconds into that phase)."""
    tc = t % CYCLE
    name, start = SCENARIO[0][1], 0.0
    for s, n in SCENARIO:
        if tc >= s:
            name, start = n, s
    return name, tc - start


def ppg(phase: float) -> float:
    """One heartbeat of a finger/wrist PPG, roughly -1..1 (systolic peak + dicrotic notch)."""
    p = phase % 1.0
    v = math.exp(-((p - 0.18) / 0.07) ** 2) + 0.35 * math.exp(-((p - 0.47) / 0.09) ** 2)
    return 2.0 * v - 0.6


class FakeBand:
    """Deterministic (seeded) simulated band state; advance with step()."""

    def __init__(self, raw: bool = False, seed: int = 1, glitches: bool = True, start: float = 0.0):
        self.raw = raw
        self.rng = random.Random(seed)
        self.glitches = glitches
        self.t = start  # seconds into the 120 s scenario
        self.beat_phase = 0.0
        self.step_phase = 0.0
        self.steps = 0
        self.bpm_shown = 0.0
        self.hr = 66.0
        self.yaw = 0.0
        self.yaw_offset = 0.0
        self.act = 0
        self.lock_t = None
        if start > 0 and phase_at(start)[0] != "table":
            self.lock_t = start - 10.0  # started mid-scenario: already locked on
            self.bpm_shown = round(self.hr)

    @property
    def period(self) -> float:
        return 1.0 / (RAW_RATE_HZ if self.raw else NORMAL_RATE_HZ)

    def zero_yaw(self) -> None:
        self.yaw_offset = self.yaw

    def step(self) -> list[str]:
        """Advance one sample period; return the line(s) the board prints."""
        dt = self.period
        self.t += dt
        t, rng = self.t, self.rng
        phase, into = phase_at(t)
        target_hr = {"table": 66, "sitting": 64, "walking": 92, "running": 128, "resting": 78}[phase]
        target_hr += 3 * math.sin(t / 7.0)
        self.hr += (target_hr - self.hr) * dt / 8.0
        self.beat_phase += self.hr / 60.0 * dt

        on_skin = phase != "table"
        moving = phase in ("walking", "running")
        spm = {"walking": 108, "running": 164}.get(phase, 0)
        if moving:
            self.step_phase += spm / 60.0 * dt
            if self.step_phase >= 1.0 and into > 3.0:  # rhythm confirmed after a few steps
                self.step_phase -= 1.0
                self.steps += 1
        act = {"table": 0, "sitting": 0, "resting": 0, "walking": 2, "running": 3}[phase]
        if phase == "sitting" and 30 < into < 34:
            act = 1  # a short gesture
        self.act = act

        # orientation (deg)
        swing = {"walking": 25, "running": 40}.get(phase, 0) * math.sin(2 * math.pi * spm / 120.0 * t)
        self.yaw += (8.0 * math.sin(t / 11.0) + (6.0 if moving else 0.0)) * dt
        yaw = (self.yaw - self.yaw_offset + 180.0) % 360.0 - 180.0
        pitch = (0 if phase == "table" else -12) + 6 * math.sin(t / 5.0) + swing
        roll = (0 if phase == "table" else 35) + 4 * math.sin(t / 3.3) + 0.4 * swing
        pitch += rng.gauss(0, 0.3)
        roll += rng.gauss(0, 0.3)

        # optical signal
        amp = {"table": 0.0, "sitting": 38.0, "resting": 42.0, "walking": 22.0, "running": 16.0}[phase]
        noise = {"walking": 9.0, "running": 14.0}.get(phase, 2.0)
        pulse = amp * ppg(self.beat_phase) + rng.gauss(0, noise)
        ir_k = (125.0 + 4 * math.sin(t / 4.0) + rng.gauss(0, 0.3)) if on_skin else 2.5 + rng.gauss(0, 0.2)
        if on_skin and self.lock_t is None:
            self.lock_t = t
        if not on_skin:
            self.lock_t = None
        locked = self.lock_t is not None and t - self.lock_t > 10.0
        q = 0
        if on_skin:
            q = {"sitting": 82, "resting": 76, "walking": 48, "running": 38}[phase] + rng.gauss(0, 5)
            q = int(max(0, min(100, q)))
        if locked and q >= 35:
            self.bpm_shown = round(self.hr + rng.gauss(0, 1.0))
        elif not locked:
            self.bpm_shown = 0
        mot = 1 if moving and abs(swing) > 10 else 0

        lines = []
        if self.raw:
            g = 1.0 + (0.25 * math.sin(2 * math.pi * spm / 60.0 * t) if moving else 0.0)
            ax = -math.sin(math.radians(pitch)) * g + rng.gauss(0, 0.01)
            ay = math.sin(math.radians(roll)) * g + rng.gauss(0, 0.01)
            az = math.cos(math.radians(roll)) * math.cos(math.radians(pitch)) * g + rng.gauss(0, 0.01)
            ir = int(ir_k * 1000 + pulse * 3)
            lines.append(f"r:{ir},{1 if moving else 0},36,{ax:.3f},{ay:.3f},{az:.3f},{spm}")
        else:
            lines.append(
                f"yaw:{yaw:.1f},pitch:{pitch:.1f},roll:{roll:.1f},bpm:{self.bpm_shown:.0f},"
                f"pulse:{pulse:.1f},ir_k:{ir_k:.1f},q:{q},mot:{mot},steps:{self.steps},"
                f"act:{act},spm:{spm if moving else 0}"
            )
        if self.glitches:
            n = int(round(t / dt))
            if n % int(30 / dt) == 0:
                lines.append(f"I ({int(t * 1000) + 2330}) main: Gyro bias refined to 3.30 -2.60 0.80 (saved)")
            if n % int(47 / dt) == 0:
                lines.append(lines[0][: len(lines[0]) // 2])  # a cut-off line, as after a USB hiccup
        return lines


class FakeSource(Source):
    name = "fake"
    can_zero_yaw = True

    def __init__(self, hub, raw: bool = False, speed: float = 1.0, seed: int = 1,
                 boot: bool = True, glitches: bool = True, duration: float | None = None,
                 start: float = 0.0):
        super().__init__(hub)
        self.band = FakeBand(raw=raw, seed=seed, glitches=glitches, start=start)
        self.speed = speed
        self.boot = boot
        self.duration = duration
        self.name = "fake-raw" if raw else "fake"

    def zero_yaw(self) -> bool:
        self.band.zero_yaw()
        return True

    def run(self) -> None:
        self.hub.connection_started()
        self.hub.set_status(f"{self.name}: simulated band streaming", connected=True)
        if self.boot:
            for line in BOOT_LINES:
                self.hub.feed_line(line, self.name)
        self._t_start = self.band.t
        start = time.monotonic()
        while not self._stop.is_set():
            if self.duration is not None and self.band.t - self._t_start >= self.duration:
                break
            due = self._t_start + (time.monotonic() - start) * self.speed
            while self.band.t < due and not self._stop.is_set():
                for line in self.band.step():
                    self.hub.feed_line(line, self.name)
            self._stop.wait(0.005)
        self.hub.set_status(f"{self.name}: stopped", connected=False)
