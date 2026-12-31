#!/usr/bin/env python3
"""Reads the live streams of capture.py like the drone detection (Task 2) will do.

Start capture.py first, then: python3 sensor-node/test_stream.py
Prints the images per second for each camera (all cameras at the same time).
"""
import sys
import threading
import time

import cv2

BASE = "http://127.0.0.1:8090/"
CAMERAS = sys.argv[1:] or ["mxbrio1", "mxbrio2", "aicam"]
SECONDS = 20
results = {}


def read(name):
    cap = cv2.VideoCapture(BASE + name)
    if not cap.isOpened():
        results[name] = "ERROR: could not open the stream"
        return
    ok, frame = cap.read()  # the first image can take a moment
    count, start = 0, time.monotonic()
    while ok and time.monotonic() - start < SECONDS:
        ok, frame = cap.read()
        count += ok
    elapsed = time.monotonic() - start
    if frame is None or not ok:
        results[name] = f"ERROR: stream stopped after {count} images"
    else:
        h, w = frame.shape[:2]
        results[name] = f"{count / elapsed:.1f} images/s, {w}x{h}"
    cap.release()


threads = [threading.Thread(target=read, args=(n,)) for n in CAMERAS]
for t in threads:
    t.start()
for t in threads:
    t.join()
for name in CAMERAS:
    print(f"{name}: {results[name]}")
