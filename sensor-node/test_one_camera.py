#!/usr/bin/env python3
"""Test: capture a few images from one USB webcam (MX Brio 1) with OpenCV."""
import glob
import os
import time
from datetime import datetime

import cv2

CAMERA_NAME = "mxbrio1"
DEVICE_PATTERN = "/dev/v4l/by-path/*xhci-hcd.1-usb-*index0"  # fixed USB port
WIDTH, HEIGHT, FPS = 1920, 1080, 30
NUM_IMAGES = 5
INTERVAL_S = 1.0
OUTPUT_DIR = os.path.expanduser("~/captures")


def main():
    matches = glob.glob(DEVICE_PATTERN)
    if not matches:
        raise SystemExit(f"{CAMERA_NAME} not found ({DEVICE_PATTERN})")
    device = os.path.realpath(matches[0])
    print(f"{CAMERA_NAME}: using {device}")

    cap = cv2.VideoCapture(device, cv2.CAP_V4L2)
    if not cap.isOpened():
        raise SystemExit(f"Could not open {device}")
    cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, WIDTH)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, HEIGHT)
    cap.set(cv2.CAP_PROP_FPS, FPS)
    cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)

    w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    print(f"Resolution: {w}x{h}, FPS: {cap.get(cv2.CAP_PROP_FPS):.0f}")

    for _ in range(10):  # warm-up: let auto exposure settle
        cap.read()

    os.makedirs(OUTPUT_DIR, exist_ok=True)
    for _ in range(NUM_IMAGES):
        ok, frame = cap.read()
        if not ok:
            print("Could not read frame")
            continue
        ts = datetime.now().strftime("%Y-%m-%d_%H-%M-%S-%f")[:-3]
        path = os.path.join(OUTPUT_DIR, f"{CAMERA_NAME}_{ts}.jpg")
        cv2.imwrite(path, frame)
        print(f"Saved {path}")
        time.sleep(INTERVAL_S)

    cap.release()


if __name__ == "__main__":
    main()
