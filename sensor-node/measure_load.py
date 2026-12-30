#!/usr/bin/env python3
"""Part E - processing load: CPU, RAM and temperature with 0, 1, 2 and 3 cameras.

Starts capture.py once per run with a temporary config (different cameras enabled)
and samples the system load while it is running.

Results (folder sensor-node/measurements/):
  load_summary.csv  one line per run (average values)
  load_samples.csv  all single samples (for diagrams)
"""
import argparse
import csv
import json
import os
import re
import signal
import statistics
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(HERE, "measurements")
RUNS = [
    [],
    ["mxbrio1"],
    ["mxbrio1", "mxbrio2"],
    ["mxbrio1", "mxbrio2", "aicam"],
]
FPS_PATTERN = re.compile(r"(\w+):\s+([\d.]+) fps")


def cpu_times():
    """Return (busy, total) CPU time since boot, summed over all cores."""
    with open("/proc/stat") as f:
        values = [int(v) for v in f.readline().split()[1:9]]
    idle = values[3] + values[4]  # idle + iowait
    return sum(values) - idle, sum(values)


def ram_used_mb():
    info = {}
    with open("/proc/meminfo") as f:
        for line in f:
            key, value = line.split(":")
            info[key] = int(value.split()[0])
    return (info["MemTotal"] - info["MemAvailable"]) / 1024


def temperature_c():
    with open("/sys/class/thermal/thermal_zone0/temp") as f:
        return int(f.read()) / 1000


def throttled():
    result = subprocess.run(["vcgencmd", "get_throttled"], capture_output=True, text=True)
    return result.stdout.strip().replace("throttled=", "")


def stop(process):
    if process is None or process.poll() is not None:
        return
    process.send_signal(signal.SIGINT)
    try:
        process.wait(timeout=20)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()


def measure(cameras, settings, args, tmp_dir):
    """Run capture.py with the given cameras; return (samples, fps per camera)."""
    process = None
    log_path = os.path.join(tmp_dir, f"capture_{len(cameras)}.log")
    try:
        if cameras:
            for cam in settings["cameras"]:
                cam["enabled"] = cam["name"] in cameras
            config_path = os.path.join(tmp_dir, "config.json")
            with open(config_path, "w") as f:
                json.dump(settings, f)
            with open(log_path, "w") as log:
                process = subprocess.Popen(
                    [sys.executable, os.path.join(HERE, "capture.py"), "--config", config_path],
                    stdout=log, stderr=subprocess.STDOUT)

        time.sleep(args.warmup)
        log_start = os.path.getsize(log_path) if cameras else 0

        samples = []
        busy, total = cpu_times()
        start = time.monotonic()
        while time.monotonic() - start < args.duration:
            time.sleep(args.step)
            if process is not None and process.poll() is not None:
                with open(log_path) as f:
                    sys.exit("capture.py stopped unexpectedly:\n" + f.read()[-2000:])
            new_busy, new_total = cpu_times()
            samples.append({
                "cameras": len(cameras),
                "time_s": round(time.monotonic() - start, 1),
                "cpu_percent": round(100 * (new_busy - busy) / (new_total - total), 1),
                "ram_mb": round(ram_used_mb()),
                "temp_c": round(temperature_c(), 1),
            })
            busy, total = new_busy, new_total
    finally:
        stop(process)

    fps = {}
    if cameras:
        with open(log_path) as f:
            f.seek(log_start)
            for line in f:
                if "saved" in line:
                    for name, value in FPS_PATTERN.findall(line):
                        fps.setdefault(name, []).append(float(value))
    return samples, {name: round(statistics.mean(v), 1) for name, v in fps.items()}


def write_csv(name, rows):
    with open(os.path.join(OUT_DIR, name), "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)


def main():
    parser = argparse.ArgumentParser(description="Measure CPU, RAM and temperature")
    parser.add_argument("--warmup", type=float, default=30, help="seconds before measuring")
    parser.add_argument("--duration", type=float, default=90, help="seconds of measuring")
    parser.add_argument("--pause", type=float, default=60, help="seconds between two runs")
    parser.add_argument("--step", type=float, default=2, help="seconds between two samples")
    args = parser.parse_args()

    # The cameras can only be used by one program at a time.
    if subprocess.run(["pgrep", "-f", "capture.py"], capture_output=True).returncode == 0:
        sys.exit("capture.py is already running. Stop it first.")

    with open(os.path.join(HERE, "config.json")) as f:
        settings = json.load(f)
    os.makedirs(OUT_DIR, exist_ok=True)

    minutes = (len(RUNS) * (args.warmup + args.duration) + (len(RUNS) - 1) * args.pause) / 60
    print(f"Measurement running, about {minutes:.0f} minutes. Please do not touch the Pi.", flush=True)

    summary, all_samples, warnings = [], [], []
    with tempfile.TemporaryDirectory() as tmp_dir:
        for number, cameras in enumerate(RUNS, start=1):
            if number > 1:
                time.sleep(args.pause)
            print(f"Run {number}/{len(RUNS)}: {', '.join(cameras) or 'no camera'} ...", flush=True)
            samples, fps = measure(cameras, settings, args, tmp_dir)
            all_samples += samples
            row = {
                "cameras": len(cameras),
                "cpu_avg_percent": round(statistics.mean(s["cpu_percent"] for s in samples), 1),
                "cpu_max_percent": max(s["cpu_percent"] for s in samples),
                "ram_avg_mb": round(statistics.mean(s["ram_mb"] for s in samples)),
                "temp_avg_c": round(statistics.mean(s["temp_c"] for s in samples), 1),
                "temp_max_c": max(s["temp_c"] for s in samples),
            }
            for name in RUNS[-1]:
                row[f"fps_{name}"] = fps.get(name, "")
                if name in cameras and not fps.get(name):
                    warnings.append(f"Run {number}: {name} delivered no images, run is not valid!")
            row["throttled"] = throttled()
            summary.append(row)
            # Save after every run, so nothing is lost if a later run fails.
            write_csv("load_summary.csv", summary)
            write_csv("load_samples.csv", all_samples)

    print("\ncameras | CPU avg | CPU max | RAM     | temp avg | temp max | fps")
    for r in summary:
        fps = " / ".join(str(r[f"fps_{n}"]) for n in RUNS[-1] if r[f"fps_{n}"] != "") or "-"
        print(f"{r['cameras']:7} | {r['cpu_avg_percent']:5.1f} % | {r['cpu_max_percent']:5.1f} % | "
              f"{r['ram_avg_mb']:4} MB | {r['temp_avg_c']:5.1f} C  | {r['temp_max_c']:5.1f} C  | {fps}")
    print(f"throttled: {summary[-1]['throttled']}  (0x0 = no power or heat problem)")
    for warning in warnings:
        print("WARNING:", warning)
    print(f"Saved in {OUT_DIR}")


if __name__ == "__main__":
    main()
