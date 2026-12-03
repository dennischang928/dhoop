"""Record the raw 100 Hz IR stream from the "raw" firmware build to a file.

    ~/.platformio/penv/bin/python tools/record_raw.py OUT.txt [SECONDS]

Opening the port resets the board: keep it still for the first ~5 s while
the gyro calibrates. Then replay with tools/hr_replay.c.
"""
import glob
import sys
import time

import serial

out = sys.argv[1]
secs = float(sys.argv[2]) if len(sys.argv) > 2 else 75
port = sorted(glob.glob("/dev/cu.usbmodem*"))[0]

p = serial.Serial()
p.port, p.baudrate, p.timeout, p.dtr, p.rts = port, 115200, 0.5, False, False
p.open()
n = 0
with open(out, "w") as f:
    t0 = time.time()
    while time.time() - t0 < secs:
        line = p.readline().decode(errors="replace")
        f.write(line)
        if line.startswith("r:"):
            n += 1
            if n % 500 == 0:
                print(f"{n / 100:.0f} s recorded, last {line.strip()}", flush=True)
print(f"saved {n} samples ({n / 100:.0f} s) to {out}")
