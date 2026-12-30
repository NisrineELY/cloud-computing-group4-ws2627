#!/usr/bin/env python3
"""Part E - exposure settings.

Usage:
  python3 measure_exposure.py dark     view out of the window in the evening
  python3 measure_exposure.py bright   same view in daylight

Takes one image per exposure time with mxbrio1 and the AI Camera and measures
the brightness, the overexposed part of the image and the real frame rate.
Results:
  sensor-node/measurements/exposure_<light>.csv
  /mnt/sensordata/measurements/exposure/<light>/   (images + comparison images)
"""
import argparse
import csv
import glob
import json
import os
import re
import signal
import subprocess
import sys
import time

import cv2

from measure_load import OUT_DIR
from measure_resolution import HERE, AiCamera, Webcam

EXPOSURES_MS = [None, 0.5, 2, 10, 30, 100]  # None = automatic
CAMERAS = [("mxbrio1", 1920, 1080), ("aicam", 2028, 1520)]
FPS = 30


def v4l2(device, option):
    return subprocess.run(["v4l2-ctl", "-d", device, option], capture_output=True, text=True).stdout


def set_webcam(device, exposure_ms):
    if exposure_ms is None:
        v4l2(device, "--set-ctrl=auto_exposure=3")
    else:
        v4l2(device, "--set-ctrl=auto_exposure=1")
        v4l2(device, f"--set-ctrl=exposure_time_absolute={round(exposure_ms * 10)}")


def set_ai_camera(cam, exposure_ms):
    frame_us = 1_000_000 // FPS
    if exposure_ms is None:
        cam.set_controls({"AeEnable": True, "FrameDurationLimits": (frame_us, frame_us)})
    else:
        exposure_us = round(exposure_ms * 1000)
        frame_us = max(frame_us, exposure_us + 1000)
        cam.set_controls({"AeEnable": False, "ExposureTime": exposure_us, "AnalogueGain": 1.0,
                          "FrameDurationLimits": (frame_us, frame_us)})


def measure(camera, args):
    end = time.monotonic() + args.warmup
    while time.monotonic() < end:
        camera.next()
    frames, start = 0, time.monotonic()
    while time.monotonic() - start < args.duration:
        camera.next()
        frames += 1
    fps = frames / (time.monotonic() - start)
    image = camera.image().copy()
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    return image, {"real_fps": round(fps, 1), "brightness": round(float(gray.mean())),
                   "overexposed_percent": round(100 * float((gray >= 250).mean()), 1)}


def comparison(images, path):
    tiles = []
    for label, image in images:
        h, w = image.shape[:2]
        tile = cv2.resize(image, (640, 640 * h // w), interpolation=cv2.INTER_AREA)
        cv2.rectangle(tile, (0, 0), (190, 40), (0, 0, 0), -1)
        cv2.putText(tile, label, (10, 29), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (255, 255, 255), 2)
        tiles.append(tile)
    while len(tiles) % 3:
        tiles.append(tiles[0] * 0)
    cv2.imwrite(path, cv2.vconcat([cv2.hconcat(tiles[i:i + 3]) for i in range(0, len(tiles), 3)]))


def timeout(*_):
    raise RuntimeError("camera delivered no images")


def main():
    parser = argparse.ArgumentParser(description="Measure exposure settings")
    parser.add_argument("light", choices=["dark", "bright"])
    parser.add_argument("--warmup", type=float, default=5)
    parser.add_argument("--duration", type=float, default=4)
    parser.add_argument("--images", default="/mnt/sensordata/measurements/exposure")
    args = parser.parse_args()

    if subprocess.run(["pgrep", "-f", "capture.py"], capture_output=True).returncode == 0:
        sys.exit("capture.py is already running. Stop it first.")
    with open(os.path.join(HERE, "config.json")) as f:
        cams = {c["name"]: c for c in json.load(f)["cameras"]}
    image_dir = os.path.join(args.images, args.light)
    os.makedirs(image_dir, exist_ok=True)
    os.makedirs(OUT_DIR, exist_ok=True)
    signal.signal(signal.SIGALRM, timeout)

    print("Measurement running, about 2 minutes. Please do not move the cameras.", flush=True)
    rows = []
    for name, width, height in CAMERAS:
        cam, images, camera, device = cams[name], [], None, None
        try:
            signal.alarm(30)
            if cam["type"] == "usb":
                camera = Webcam(cam, width, height, FPS)
                device = os.path.realpath(glob.glob(cam["device"])[0])
                v4l2(device, "--set-ctrl=focus_automatic_continuous=0")
                v4l2(device, "--set-ctrl=focus_absolute=0")      # far away
                v4l2(device, "--set-ctrl=power_line_frequency=2")  # 60 Hz (default)
            else:
                camera = AiCamera(cam, width, height, FPS)
            for exposure in EXPOSURES_MS:
                label = "auto" if exposure is None else f"{exposure} ms"
                print(f"{name}: {label} ...", flush=True)
                signal.alarm(int(args.warmup + args.duration) + 30)
                if device:
                    set_webcam(device, exposure)
                else:
                    set_ai_camera(camera.cam, exposure)
                image, result = measure(camera, args)
                if device:
                    match = re.search(r": (\d+)", v4l2(device, "--get-ctrl=exposure_time_absolute"))
                    used, gain = (int(match.group(1)) / 10 if match else ""), ""
                else:
                    metadata = camera.cam.capture_metadata()
                    used = round(metadata["ExposureTime"] / 1000, 1)
                    gain = round(metadata["AnalogueGain"], 1)
                rows.append({"light": args.light, "camera": name, "setting": label,
                             "used_exposure_ms": used, "gain": gain, **result})
                images.append((label, image))
                file_name = f"{name}_{label.replace(' ', '')}.jpg"
                cv2.imwrite(os.path.join(image_dir, file_name), image)
        except Exception as error:  # a problem with one camera must not stop the other
            print(f"ERROR {name}: {error}")
        finally:
            signal.alarm(0)
            if device:
                set_webcam(device, None)
            if camera:
                camera.close()
        if images:
            comparison(images, os.path.join(image_dir, f"comparison_{name}.jpg"))
    if not rows:
        sys.exit("No results.")

    out_file = os.path.join(OUT_DIR, f"exposure_{args.light}.csv")
    with open(out_file, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)

    print("\ncamera  | setting | used ms | gain | fps  | brightness | overexposed")
    for r in rows:
        print(f"{r['camera']:7} | {r['setting']:7} | {r['used_exposure_ms']:7} | {r['gain']:4} | "
              f"{r['real_fps']:4} | {r['brightness']:10} | {r['overexposed_percent']} %")
    print(f"Images saved in {image_dir}")


if __name__ == "__main__":
    main()
