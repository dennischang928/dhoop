"""Live plot of the XIAO's "name:value,name:value" stream, over USB or BLE.

Run from the firmware folder:
    USB:  uv run --with pyserial --with matplotlib tools/plot.py [PORT]
    BLE:  uv run --with bleak --with matplotlib tools/plot.py --ble

PORT defaults to the first /dev/cu.usbmodem* device (close any serial
monitor first). BLE connects to the device named "Dhoop"; run it
from Terminal so macOS can ask for Bluetooth permission.
"""
import asyncio
import collections
import glob
import sys
import threading

import matplotlib.animation as animation
import matplotlib.pyplot as plt

BLE_NAME = "Dhoop"
NUS_TX = "6e400003-b5a3-f393-e0a9-e50e24dcca9e"

WINDOW = 250  # points shown (10 s at 25 Hz)
PANELS = [
    ("Orientation (deg)", ["yaw", "pitch", "roll"], (-180, 180)),
    ("Pulse waveform", ["pulse"], (-60, 60)),
    ("Heart rate (BPM) and signal quality (0-100)", ["bpm", "q"], (0, 160)),
]

data = collections.defaultdict(lambda: collections.deque([0.0] * WINDOW, maxlen=WINDOW))


def parse(line):
    """'yaw:1.0,bpm:72' -> {'yaw': 1.0, 'bpm': 72.0}; ignores log lines."""
    out = {}
    for part in line.strip().split(","):
        name, sep, value = part.partition(":")
        if not sep:
            return {}
        try:
            out[name] = float(value)
        except ValueError:
            return {}
    return out


def store(line):
    for name, value in parse(line).items():
        data[name].append(value)


def serial_reader(port):
    import serial

    with serial.Serial(port, 115200, timeout=1) as ser:
        while True:
            store(ser.readline().decode(errors="replace"))


def ble_reader():
    from bleak import BleakClient, BleakScanner

    async def run():
        buf = bytearray()

        def on_data(_, chunk):
            buf.extend(chunk)          # lines may arrive split across packets
            while b"\n" in buf:
                i = buf.index(b"\n")
                store(buf[:i].decode(errors="replace"))
                del buf[: i + 1]

        while True:
            print(f"Scanning for {BLE_NAME} ...")
            dev = await BleakScanner.find_device_by_name(BLE_NAME, timeout=10)
            if dev is None:
                continue
            try:
                async with BleakClient(dev) as client:
                    print("Connected over BLE")
                    await client.start_notify(NUS_TX, on_data)
                    while client.is_connected:
                        await asyncio.sleep(0.5)
            except Exception as exc:  # dropped link: rescan
                print("BLE error:", exc)

    asyncio.run(run())


def main():
    args = sys.argv[1:]
    if "--ble" in args:
        source = f"BLE: {BLE_NAME}"
        threading.Thread(target=ble_reader, daemon=True).start()
    else:
        ports = args or sorted(glob.glob("/dev/cu.usbmodem*"))
        if not ports:
            sys.exit("No /dev/cu.usbmodem* port found; pass the port or use --ble.")
        source = ports[0]
        threading.Thread(target=serial_reader, args=(source,), daemon=True).start()

    fig, axes = plt.subplots(len(PANELS), 1, figsize=(9, 8), sharex=True)
    lines = {}
    for ax, (title, names, ylim) in zip(axes, PANELS):
        ax.set_title(title, loc="left", fontsize=10)
        ax.set_ylim(*ylim)
        ax.grid(alpha=0.3)
        for name in names:
            (lines[name],) = ax.plot(range(WINDOW), data[name], label=name)
        ax.legend(loc="upper left", fontsize=8)
    bpm_text = axes[2].text(0.99, 0.85, "", transform=axes[2].transAxes, ha="right", fontsize=14)
    fig.suptitle(f"XIAO ESP32S3 sensors ({source})")
    fig.tight_layout()

    def update(_):
        for name, line in lines.items():
            line.set_ydata(data[name])
        bpm = data["bpm"][-1]
        bpm_text.set_text(f"{bpm:.0f} BPM" if bpm else "no finger / no lock")
        return [*lines.values(), bpm_text]

    _anim = animation.FuncAnimation(fig, update, interval=50, blit=False, cache_frame_data=False)
    plt.show()


if __name__ == "__main__":
    main()
