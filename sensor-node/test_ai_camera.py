#!/usr/bin/env python3
"""Test: capture a few images from the Raspberry Pi AI Camera (IMX500) with Picamera2."""
import os
import time
from datetime import datetime

from picamera2 import Picamera2

CAMERA_NAME = "aicam"
WIDTH, HEIGHT, FPS = 2028, 1520, 30
NUM_IMAGES = 5
INTERVAL_S = 1.0
OUTPUT_DIR = os.path.expanduser("~/captures")


def find_imx500():
    for index, info in enumerate(Picamera2.global_camera_info()):
        if "imx500" in info.get("Model", "").lower():
            return index
    raise SystemExit("AI Camera (imx500) not found")


def main():
    index = find_imx500()
    print(f"{CAMERA_NAME}: using camera index {index}")

    picam2 = Picamera2(index)
    config = picam2.create_video_configuration(
        main={"size": (WIDTH, HEIGHT), "format": "RGB888"},
        controls={"FrameRate": FPS},
    )
    picam2.configure(config)
    picam2.start()
    time.sleep(2)  # warm-up: let auto exposure settle
    print(f"Resolution: {WIDTH}x{HEIGHT}, FPS: {FPS}")

    os.makedirs(OUTPUT_DIR, exist_ok=True)
    for _ in range(NUM_IMAGES):
        ts = datetime.now().strftime("%Y-%m-%d_%H-%M-%S-%f")[:-3]
        path = os.path.join(OUTPUT_DIR, f"{CAMERA_NAME}_{ts}.jpg")
        picam2.capture_file(path)
        print(f"Saved {path}")
        time.sleep(INTERVAL_S)

    picam2.stop()


if __name__ == "__main__":
    main()
