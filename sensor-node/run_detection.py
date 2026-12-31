#!/usr/bin/env python3
"""Connects the camera streams (Task 1) with the drone detection (Task 2).

capture.py owns the cameras and offers the live images on this Pi
(http://127.0.0.1:8090/<camera>). This program reads them and hands them to
Wiame's DroneDetector (detector.py, used unchanged). It is a separate program,
so the cameras keep running if the detection crashes.

Start capture.py first, then for example:
    python run_detection.py                      # test, nothing is sent
    python run_detection.py --cameras mxbrio1    # only one camera
    python run_detection.py --send               # send events to the backend
--send needs the API key in the environment variable DRONE_API_KEY (never in Git).
Stop with Ctrl+C.
"""
import argparse
import os
import signal
import sys
import threading
import time
from datetime import datetime

import cv2

stop_event = threading.Event()


class StreamReader(threading.Thread):
    """Reads one camera stream and hands images to the detector.

    Reads all images (so there is no delay), but passes on only `fps` per second.
    Connects again if capture.py was restarted.
    """

    RETRY_S = 3

    def __init__(self, name, url, detector, fps):
        super().__init__(daemon=True)
        self.cam_name = name
        self.url = url
        self.detector = detector
        self.interval = 1.0 / fps
        self.received = 0
        self.connected = False

    def log(self, text):
        print(f"[{self.cam_name}] {text}", flush=True)

    def run(self):
        waiting = False
        while not stop_event.is_set():
            cap = cv2.VideoCapture(self.url)
            if cap.isOpened():
                self.log("connected")
                waiting = False
                self.connected = True
                self.read_images(cap)
                self.connected = False
                if not stop_event.is_set():
                    self.log("connection lost")
            elif not waiting:
                self.log("no stream, waiting (is capture.py running?)")
                waiting = True
            cap.release()
            stop_event.wait(self.RETRY_S)

    def read_images(self, cap):
        next_frame = time.monotonic()
        while not stop_event.is_set():
            ok, frame = cap.read()
            if not ok:
                return
            self.received += 1
            now = time.monotonic()
            # half an image interval of tolerance, so small delays do not skip images
            if now >= next_frame - 0.05:
                self.detector.submit(frame)
                next_frame = max(next_frame + self.interval, now)


def parse_args():
    p = argparse.ArgumentParser(description="Drone detection on the live camera streams")
    p.add_argument("--cameras", nargs="+", default=["mxbrio1", "mxbrio2", "aicam"])
    p.add_argument("--task2-dir", default=os.path.expanduser("~/task2"),
                   help="folder with detector.py and the model")
    p.add_argument("--model", default="v2_best.pt")
    p.add_argument("--stream", default="http://127.0.0.1:8090")
    p.add_argument("--fps", type=float, default=5, help="images per second and camera to check")
    p.add_argument("--send", action="store_true", help="send events to the backend")
    p.add_argument("--api-url", default="http://100.113.207.91:8000/events")
    p.add_argument("--log", default="/mnt/sensordata/events/detections.csv")
    return p.parse_args()


def main():
    args = parse_args()
    if args.send and not os.environ.get("DRONE_API_KEY"):
        sys.exit("Set DRONE_API_KEY first (or start without --send).")
    model_path = os.path.join(args.task2_dir, args.model)
    for path in (os.path.join(args.task2_dir, "detector.py"), model_path):
        if not os.path.exists(path):
            sys.exit(f"File not found: {path}")

    sys.path.insert(0, args.task2_dir)
    from detector import DroneDetector, load_model

    os.makedirs(os.path.dirname(os.path.abspath(args.log)), exist_ok=True)
    print("Loading model ...", flush=True)
    model, model_lock = load_model(model_path), threading.Lock()

    readers = []
    for name in args.cameras:
        detector = DroneDetector(name, model, model_lock, api_url=args.api_url,
                                 send=args.send, log_path=args.log)
        detector.start()
        reader = StreamReader(name, f"{args.stream}/{name}", detector, args.fps)
        reader.start()
        readers.append(reader)

    signal.signal(signal.SIGTERM, lambda *_: stop_event.set())
    print(f"Detection running (events are {'sent to the backend' if args.send else 'NOT sent'}). "
          "Stop with Ctrl+C.", flush=True)

    last = time.monotonic()
    before = {r.cam_name: (0, 0) for r in readers}
    try:
        while not stop_event.wait(10):
            now = time.monotonic()
            elapsed, last = now - last, now
            parts = []
            for r in readers:
                received, checked = r.received, r.detector.frames
                old_received, old_checked = before[r.cam_name]
                before[r.cam_name] = (received, checked)
                state = "" if r.connected else " NO STREAM"
                parts.append(f"{r.cam_name}: {(received - old_received) / elapsed:.1f} received/s, "
                             f"{(checked - old_checked) / elapsed:.1f} checked/s, "
                             f"{r.detector.events} events{state}")
            print(f"{datetime.now():%H:%M:%S} | " + " | ".join(parts), flush=True)
    except KeyboardInterrupt:
        pass

    stop_event.set()
    for r in readers:
        r.detector.stop()
    print("Detection stopped.")
    sys.stdout.flush()
    os._exit(0)  # do not wait for a stream that is still blocking


if __name__ == "__main__":
    main()
