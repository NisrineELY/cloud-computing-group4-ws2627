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
    python run_detection.py --test-event         # only send one test event, no detection

Events are stored in a folder on the flash drive first (outbox) and deleted there
only after the backend has accepted them. If the backend is not reachable, they
stay in the outbox and are sent later, also after a restart of this program.
--send and --test-event need the API key in the environment variable DRONE_API_KEY (never in Git).
Stop with Ctrl+C.
"""
import argparse
import json
import os
import signal
import sys
import threading
import time
import uuid
from datetime import datetime, timezone

import cv2
import requests

stop_event = threading.Event()


class Outbox(threading.Thread):
    """Stores events on disk and sends them to the backend, oldest first."""

    FIELDS = ("camera_id", "object_type", "confidence", "event_id",
              "detected_at", "tracking_id")
    RETRY_S = 10

    def __init__(self, folder, api_url, api_key):
        super().__init__(daemon=True)
        self.folder = folder
        self.rejected = os.path.join(folder, "rejected")
        self.api_url = api_url
        self.api_key = api_key
        self.new_event = threading.Event()
        self.sent = 0
        self.problem = None  # last problem, so it is printed only once
        os.makedirs(self.rejected, exist_ok=True)

    def log(self, text):
        print(f"[outbox] {text}", flush=True)

    def add(self, event, jpg=None):
        name = datetime.now().strftime("%Y%m%d_%H%M%S_%f_") + event["event_id"]
        path = os.path.join(self.folder, name)
        if jpg:
            with open(path + ".jpg", "wb") as f:
                f.write(jpg)
        with open(path + ".tmp", "w") as f:
            json.dump(event, f)
        os.replace(path + ".tmp", path + ".json")  # complete from here on
        self.new_event.set()

    def waiting(self):
        return sorted(f[:-5] for f in os.listdir(self.folder) if f.endswith(".json"))

    def send(self, name):
        """Returns True if the next event can be sent, False if we have to wait."""
        path = os.path.join(self.folder, name)
        with open(path + ".json") as f:
            event = json.load(f)
        data = {k: event[k] for k in self.FIELDS if event.get(k) is not None}
        files = None
        if os.path.exists(path + ".jpg"):
            with open(path + ".jpg", "rb") as f:
                files = {"media": ("detection.jpg", f.read(), "image/jpeg")}
        try:
            r = requests.post(self.api_url, headers={"X-API-Key": self.api_key},
                              data=data, files=files, timeout=10)
            code = r.status_code
        except requests.RequestException as exc:
            return self.wait_for(f"backend not reachable ({type(exc).__name__})")
        if 200 <= code < 300:
            self.remove(path)
            self.sent += 1
            self.problem = None
            self.log(f"sent: {event['object_type']} from {event['camera_id']}, "
                     f"detected at {event.get('detected_at')}")
            return True
        if code in (400, 413, 415, 422):  # the event itself is wrong, do not block the others
            for end in (".json", ".jpg"):
                if os.path.exists(path + end):
                    os.replace(path + end, os.path.join(self.rejected, name + end))
            self.log(f"backend rejected an event (HTTP {code}), moved to {self.rejected}")
            return True
        return self.wait_for("API key is wrong (HTTP 401)" if code == 401
                             else f"backend problem (HTTP {code})")

    def wait_for(self, problem):
        if problem != self.problem:
            self.log(f"{problem}, {len(self.waiting())} event(s) waiting, "
                     f"trying again every {self.RETRY_S} s")
        self.problem = problem
        return False

    def remove(self, path):
        os.remove(path + ".json")
        if os.path.exists(path + ".jpg"):
            os.remove(path + ".jpg")

    def run(self):
        while not stop_event.is_set():
            self.new_event.clear()
            ready = True
            try:
                for name in self.waiting():
                    ready = self.send(name)
                    if not ready or stop_event.is_set():
                        break
            except Exception as exc:  # never stop sending because of one problem
                self.log(f"ERROR: {exc}")
                ready = False
            if ready:
                self.new_event.wait(self.RETRY_S)
            else:
                stop_event.wait(self.RETRY_S)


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
    p.add_argument("--test-event", action="store_true",
                   help="send one event of the type 'test' and stop")
    p.add_argument("--outbox", default="/mnt/sensordata/outbox",
                   help="events that still have to be sent")
    p.add_argument("--log", default="/mnt/sensordata/events/detections.csv")
    return p.parse_args()


def send_test_event(outbox):
    """Checks the way to the backend without cameras and detection."""
    outbox.add({"camera_id": "mxbrio1", "object_type": "test", "confidence": 0.0,
                "event_id": str(uuid.uuid4()), "tracking_id": "task1-outbox-test",
                "detected_at": datetime.now(timezone.utc).isoformat()})
    outbox.start()
    end = time.monotonic() + 15
    while outbox.waiting() and time.monotonic() < end:
        time.sleep(0.5)
    print(f"Sent: {outbox.sent}, still waiting in the outbox: {len(outbox.waiting())}")


def main():
    args = parse_args()
    outbox = None
    if args.send or args.test_event:
        if not os.environ.get("DRONE_API_KEY"):
            sys.exit("Set DRONE_API_KEY first (or start without --send).")
        outbox = Outbox(args.outbox, args.api_url, os.environ["DRONE_API_KEY"])
        old = len(outbox.waiting())
        if old:
            print(f"[outbox] {old} event(s) from before are still waiting", flush=True)
    if args.test_event:
        return send_test_event(outbox)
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
        # the detector itself does not send, the outbox does (with retry)
        detector = DroneDetector(name, model, model_lock, send=False, log_path=args.log,
                                 on_event=outbox.add if outbox else None)
        detector.start()
        reader = StreamReader(name, f"{args.stream}/{name}", detector, args.fps)
        reader.start()
        readers.append(reader)

    if outbox:
        outbox.start()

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
            if outbox:
                parts.append(f"outbox: {outbox.sent} sent, {len(outbox.waiting())} waiting")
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
