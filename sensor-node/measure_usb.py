#!/usr/bin/env python3
"""Part E - USB bandwidth of the two webcams.

Usage:
  python3 measure_usb.py blue    both webcams in the blue USB ports
  python3 measure_usb.py black   one webcam moved to the free black USB port

The video data is read directly from the webcam (v4l2-ctl), so the measured
data rate is the video data that really arrives over USB.
  MJPG = images compressed by the webcam, YUYV = uncompressed images
Result: sensor-node/measurements/usb_<setup>.csv
"""
import argparse
import csv
import glob
import os
import re
import subprocess
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(HERE, "measurements")
BY_PATH = "/dev/v4l/by-path/platform-xhci-hcd.*-usb-*-video-index0"
FORMATS = [("MJPG", 1920, 1080), ("YUYV", 848, 480)]
FPS = 30
CONTROLS = {"auto_exposure": 1, "exposure_time_absolute": 100}  # 1 = manual
JPEG_START = b"\xff\xd8\xff"


def find_webcams():
    """Return the webcams with USB controller, port and speed."""
    webcams = []
    for path in sorted(glob.glob(BY_PATH), reverse=True):
        controller, port = re.search(r"xhci-hcd\.(\d+)-usb-\d+:([\d.]+):", path).groups()
        device = os.path.realpath(path)
        try:
            with open(f"/sys/class/video4linux/{os.path.basename(device)}/device/../speed") as f:
                speed = f.read().strip()
        except OSError:
            speed = "?"
        webcams.append({"device": device, "controller": controller, "port": port, "speed": speed})
    return webcams


def v4l2(device, *options):
    return subprocess.run(["v4l2-ctl", "-d", device, *options], capture_output=True, text=True)


def get_controls(device):
    output = v4l2(device, "--get-ctrl=" + ",".join(CONTROLS)).stdout
    return {name: int(value) for name, value in re.findall(r"(\w+): (\d+)", output)}


class Stream(threading.Thread):
    """Reads the video data of one webcam and counts bytes and frames."""

    def __init__(self, webcam, fmt, width, height):
        super().__init__(daemon=True)
        self.fmt, self.frame_size = fmt, width * height * 2
        self.bytes = self.jpegs = 0
        self.stderr = tempfile.TemporaryFile()
        self.process = subprocess.Popen(
            ["v4l2-ctl", "-d", webcam["device"],
             f"--set-fmt-video=width={width},height={height},pixelformat={fmt}",
             f"--set-parm={FPS}", "--stream-mmap", "--stream-to=-"],
            stdout=subprocess.PIPE, stderr=self.stderr)

    def run(self):
        tail = b""
        while chunk := os.read(self.process.stdout.fileno(), 1 << 20):
            self.bytes += len(chunk)
            if self.fmt == "MJPG":
                data = tail + chunk
                self.jpegs += data.count(JPEG_START)
                tail = data[-2:]

    def counters(self):
        return self.bytes, self.jpegs if self.fmt == "MJPG" else self.bytes / self.frame_size

    def stop(self):
        self.process.terminate()
        self.process.wait()
        self.join(timeout=5)
        self.stderr.seek(0)
        return self.stderr.read().decode(errors="replace")


def measure(webcams, fmt, width, height, args):
    streams = [Stream(w, fmt, width, height) for w in webcams]
    for s in streams:
        s.start()
    time.sleep(args.warmup)
    before = [s.counters() for s in streams]
    start = time.monotonic()
    time.sleep(args.duration)
    after = [s.counters() for s in streams]
    elapsed = time.monotonic() - start
    results = []
    for s, (b0, f0), (b1, f1) in zip(streams, before, after):
        messages = s.stop()
        error = ""
        if b1 == b0:
            error = "not enough USB bandwidth" if "No space left" in messages else (
                messages.strip().splitlines() or ["no data"])[-1]
        results.append({"fps": round((f1 - f0) / elapsed, 1),
                        "mbit_s": round((b1 - b0) * 8 / elapsed / 1e6), "error": error})
    return results


def main():
    parser = argparse.ArgumentParser(description="Measure the USB bandwidth of the webcams")
    parser.add_argument("setup", choices=["blue", "black"])
    parser.add_argument("--warmup", type=float, default=5)
    parser.add_argument("--duration", type=float, default=15)
    args = parser.parse_args()

    if subprocess.run(["pgrep", "-f", "capture.py"], capture_output=True).returncode == 0:
        sys.exit("capture.py is already running. Stop it first.")
    webcams = find_webcams()
    for number, w in enumerate(webcams, start=1):
        print(f"webcam {number}: USB controller {w['controller']}, port {w['port']}, "
              f"{w['speed']} Mbit/s")
    if len(webcams) != 2:
        sys.exit(f"Found {len(webcams)} webcam(s), but 2 are needed. Check the cables.")
    same = webcams[0]["controller"] == webcams[1]["controller"]
    print("Both webcams share ONE USB controller." if same
          else "Each webcam has its OWN USB controller.")
    if args.setup == "black" and not same:
        sys.exit("Please put this webcam back into its blue port and move the OTHER webcam "
                 "to the black port. Then start again.")

    # In low light the webcams expose longer and reduce the frame rate (e.g. to 20 fps).
    # A fixed exposure time of 10 ms (unit: 0.1 ms) allows 30 fps and keeps the test comparable.
    old = {w["device"]: get_controls(w["device"]) for w in webcams}
    for w in webcams:
        for name, value in CONTROLS.items():
            v4l2(w["device"], f"--set-ctrl={name}={value}")
        now = get_controls(w["device"])
        print(f"{w['device']}: {now}")
        if any(now.get(name) != value for name, value in CONTROLS.items()):
            print("WARNING: fixed exposure could not be set, frame rate depends on the light.")

    rows = []
    try:
        for fmt, width, height in FORMATS:
            for group in ([webcams[:1], webcams] if args.setup == "blue" else [webcams]):
                print(f"Test: {len(group)} webcam(s), {fmt} {width}x{height} ...", flush=True)
                for number, result in enumerate(measure(group, fmt, width, height, args), start=1):
                    rows.append({"setup": args.setup, "same_controller": same, "format": fmt,
                                 "width": width, "height": height, "webcams_active": len(group),
                                 "webcam": number, **result})
                time.sleep(1)
    finally:
        # Restore in reverse order: exposure time first, then the automatic mode.
        for device, controls in old.items():
            for name in reversed(controls):
                v4l2(device, f"--set-ctrl={name}={controls[name]}")

    os.makedirs(OUT_DIR, exist_ok=True)
    out_file = os.path.join(OUT_DIR, f"usb_{args.setup}.csv")
    with open(out_file, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)

    print("\nformat         | active | webcam | fps  | data rate")
    for r in rows:
        name = f"{r['format']} {r['width']}x{r['height']}"
        print(f"{name:14} | {r['webcams_active']:6} | {r['webcam']:6} | {r['fps']:4} | "
              f"{r['mbit_s']} Mbit/s  {r['error']}")
    print(f"Saved in {out_file}")


if __name__ == "__main__":
    main()
