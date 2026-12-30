#!/usr/bin/env python3
"""Part E - image resolution and frame rate.

Tests one camera and one setting at a time and measures the real frame rate,
the CPU load and the JPEG file size. One image per setting is kept.

Results:
  sensor-node/measurements/resolution_summary.csv
  /mnt/sensordata/measurements/resolution/   (images + comparison images)
"""
import argparse
import csv
import glob
import json
import os
import statistics
import subprocess
import sys
import time

import cv2

from measure_load import OUT_DIR, cpu_times

HERE = os.path.dirname(os.path.abspath(__file__))
# (camera, width, height, requested fps). mxbrio2 is the same model as mxbrio1.
SETTINGS = [
    ("mxbrio1", 640, 360, 30),
    ("mxbrio1", 1280, 720, 30),
    ("mxbrio1", 1280, 720, 60),
    ("mxbrio1", 1920, 1080, 30),
    ("aicam", 1014, 760, 30),
    ("aicam", 2028, 1520, 30),
    ("aicam", 4056, 3040, 10),
]


class Webcam:
    def __init__(self, cam, width, height, fps):
        paths = glob.glob(cam["device"])
        if not paths:
            raise RuntimeError("camera not found")
        self.cap = cv2.VideoCapture(os.path.realpath(paths[0]), cv2.CAP_V4L2)
        self.cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
        self.cap.set(cv2.CAP_PROP_FRAME_WIDTH, width)
        self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, height)
        self.cap.set(cv2.CAP_PROP_FPS, fps)
        if not self.cap.isOpened():
            raise RuntimeError("camera could not be opened")

    def next(self):
        if not self.cap.grab():
            raise RuntimeError("no frame received")

    def image(self):
        ok, frame = self.cap.retrieve()
        if not ok:
            raise RuntimeError("frame could not be decoded")
        return frame

    def close(self):
        self.cap.release()


class AiCamera:
    def __init__(self, cam, width, height, fps):
        from picamera2 import Picamera2
        model = cam.get("model", "imx500")
        index = next((i for i, info in enumerate(Picamera2.global_camera_info())
                      if model in info.get("Model", "").lower()), None)
        if index is None:
            raise RuntimeError("camera not found")
        self.cam = Picamera2(index)
        try:
            # Few buffers, because full resolution images need a lot of camera memory.
            self.cam.configure(self.cam.create_video_configuration(
                main={"size": (width, height), "format": "RGB888"},
                controls={"FrameRate": fps}, buffer_count=3))
            self.cam.start()
        except Exception:
            self.cam.close()
            raise

    def next(self):
        self.frame = self.cam.capture_array()

    def image(self):
        return self.frame

    def close(self):
        self.cam.stop()
        self.cam.close()


def measure(cam, width, height, fps, args, quality):
    camera = (Webcam if cam["type"] == "usb" else AiCamera)(cam, width, height, fps)
    try:
        # Warm-up: exposure and focus can settle.
        end = time.monotonic() + args.warmup
        while time.monotonic() < end:
            camera.next()

        frames, sizes = 0, []
        busy, total = cpu_times()
        start = last_save = time.monotonic()
        while time.monotonic() - start < args.duration:
            camera.next()
            frames += 1
            if time.monotonic() - last_save >= 1:  # one image per second, like capture.py
                last_save = time.monotonic()
                image = camera.image()
                jpeg = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, quality])[1]
                sizes.append(len(jpeg))
        elapsed = time.monotonic() - start
        new_busy, new_total = cpu_times()
    finally:
        camera.close()
    return image, jpeg, {
        "real_width": image.shape[1], "real_height": image.shape[0],
        "real_fps": round(frames / elapsed, 1),
        "cpu_percent": round(100 * (new_busy - busy) / (new_total - total), 1),
        "jpeg_kb": round(statistics.mean(sizes) / 1000),
    }


def comparison(images, path):
    """Same small part of the scene (image centre) from every resolution, side by side."""
    tiles = []
    for image in images:
        h, w = image.shape[:2]
        crop = image[h * 3 // 8:h * 5 // 8, w * 3 // 8:w * 5 // 8]
        tile = cv2.resize(crop, (640, 640 * h // w), interpolation=cv2.INTER_NEAREST)
        cv2.rectangle(tile, (0, 0), (230, 40), (0, 0, 0), -1)
        cv2.putText(tile, f"{w}x{h}", (10, 29), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (255, 255, 255), 2)
        tiles.append(tile)
    height = min(t.shape[0] for t in tiles)
    cv2.imwrite(path, cv2.hconcat([t[:height] for t in tiles]))


def main():
    parser = argparse.ArgumentParser(description="Measure resolution and frame rate")
    parser.add_argument("--warmup", type=float, default=6)
    parser.add_argument("--duration", type=float, default=15)
    parser.add_argument("--images", default="/mnt/sensordata/measurements/resolution")
    args = parser.parse_args()

    if subprocess.run(["pgrep", "-f", "capture.py"], capture_output=True).returncode == 0:
        sys.exit("capture.py is already running. Stop it first.")
    with open(os.path.join(HERE, "config.json")) as f:
        settings = json.load(f)
    cams = {c["name"]: c for c in settings["cameras"]}
    os.makedirs(OUT_DIR, exist_ok=True)
    os.makedirs(args.images, exist_ok=True)

    print("Measurement running, about 3 minutes. Please do not move the cameras.", flush=True)
    rows, images = [], {}
    for number, (name, width, height, fps) in enumerate(SETTINGS, start=1):
        print(f"{number}/{len(SETTINGS)}: {name} {width}x{height} @ {fps} fps ...", flush=True)
        row = {"camera": name, "width": width, "height": height, "requested_fps": fps,
               "real_width": "", "real_height": "", "real_fps": "", "cpu_percent": "",
               "jpeg_kb": "", "error": ""}
        try:
            image, jpeg, result = measure(cams[name], width, height, fps, args,
                                          settings.get("jpeg_quality", 90))
            row.update(result)
            with open(os.path.join(args.images, f"{name}_{width}x{height}_{fps}fps.jpg"), "wb") as f:
                f.write(jpeg.tobytes())
            images.setdefault(name, {})[(width, height)] = image
        except Exception as error:  # one failed setting must not stop the others
            row["error"] = str(error)
        rows.append(row)
        time.sleep(1)

    with open(os.path.join(OUT_DIR, "resolution_summary.csv"), "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)
    for name, by_size in images.items():
        comparison(list(by_size.values()), os.path.join(args.images, f"comparison_{name}.jpg"))

    print("\ncamera  | setting            | real size | real fps | CPU    | JPEG")
    for r in rows:
        setting = f"{r['width']}x{r['height']} @ {r['requested_fps']}"
        if r["error"]:
            print(f"{r['camera']:7} | {setting:18} | ERROR: {r['error']}")
        else:
            size = f"{r['real_width']}x{r['real_height']}"
            print(f"{r['camera']:7} | {setting:18} | {size:9} | {r['real_fps']:8} | "
                  f"{r['cpu_percent']:4} % | {r['jpeg_kb']} KB")
    print(f"Images saved in {args.images}")


if __name__ == "__main__":
    main()
