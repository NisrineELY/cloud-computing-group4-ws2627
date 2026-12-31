"""Task 2 drone detector, used by the sensor node capture program (Task 1).

One DroneDetector per camera. The capture program hands over frames with
submit(); the detector processes the newest frame in its own thread, so the
capture loop is never slowed down. Several detectors can share one YOLO model
(load_model() + a shared lock).

Pipeline per frame:
    motion detection -> 640x640 window at native resolution -> YOLO
    -> confirmation (3 of the last 5 frames) -> class per track (track voting)
    -> event to the backend (POST /events) + local callback + CSV log

The API key is read from the environment variable DRONE_API_KEY.
It must never be written into a file in Git.
"""

import csv
import os
import threading
import time
import uuid
from collections import Counter, deque
from datetime import datetime, timezone

import cv2
import numpy as np
import requests

# Default settings (can be overridden per detector)
DEFAULTS = {
    "conf": 0.25,           # YOLO confidence threshold
    "window": 640,          # window around a moving object, no resizing
    "min_area": 1500,       # ignore smaller motion regions (half-size frame)
    "confirm_last": 5,      # an object is confirmed if found in ...
    "confirm_hits": 3,      # ... 3 of the last 5 processed frames
    "class_window": 15,     # an event needs ...
    "class_hits": 10,       # ... 10 hits in the last 15 processed frames
    "cooldown_s": 5,        # at most one event per 5 seconds and camera
}


def load_model(path):
    """Load the YOLO model once; share it between detectors with a lock."""
    from ultralytics import YOLO
    return YOLO(path)


class DroneDetector:
    def __init__(self, camera_id, model, model_lock=None, api_url=None,
                 send=True, log_path="events_log.csv", on_event=None,
                 detect_fps=5, **settings):
        self.camera_id = camera_id
        self.model = model
        self.model_lock = model_lock or threading.Lock()
        self.api_url = api_url
        self.send = send and bool(api_url)
        self.api_key = os.environ.get("DRONE_API_KEY") if self.send else None
        if self.send and not self.api_key:
            raise RuntimeError("DRONE_API_KEY is not set")
        self.log_path = log_path
        self.on_event = on_event        # callback(event_dict, crop_jpg_bytes)
        self.detect_fps = detect_fps
        self.s = {**DEFAULTS, **settings}

        self.backsub = cv2.createBackgroundSubtractorMOG2(history=100, varThreshold=40)
        self.history = deque(maxlen=self.s["class_window"])
        self.track_votes = Counter()
        self.tracking_id = None
        self.next_event_at = 0.0
        self.stats = Counter()          # confirmed frames by class
        self.frames = 0
        self.events = 0

        self._latest = None
        self._cond = threading.Condition()
        self._thread = None
        self._stop = threading.Event()

    # ---- live use (capture program) -------------------------------------

    def start(self):
        self._thread = threading.Thread(target=self._run, daemon=True,
                                        name=f"detector-{self.camera_id}")
        self._thread.start()

    def stop(self):
        self._stop.set()
        with self._cond:
            self._cond.notify()
        if self._thread:
            self._thread.join(timeout=5)

    def submit(self, frame):
        """Hand over a new frame (non-blocking). Older unprocessed frames are dropped."""
        with self._cond:
            self._latest = frame
            self._cond.notify()

    def _run(self):
        while not self._stop.is_set():
            with self._cond:
                while self._latest is None and not self._stop.is_set():
                    self._cond.wait(timeout=1)
                frame, self._latest = self._latest, None
            if frame is not None:
                try:
                    self.process(frame, time.monotonic())
                except Exception as exc:  # never stop the detector thread
                    print(f"[detector {self.camera_id}] ERROR: {exc}", flush=True)

    # ---- processing ------------------------------------------------------

    def process(self, frame, now):
        """Process one frame. `now` is in seconds (monotonic or video time).
        Returns the event dict if an event was created, else None."""
        self.frames += 1
        found = self._detect(frame, self._motion_boxes(frame))
        self.history.append(found)
        if found:
            self.track_votes[found[0]] += 1

        s = self.s
        recent = [x for x in list(self.history)[-s["confirm_last"]:] if x]
        all_hits = [x for x in self.history if x]

        if len(recent) >= s["confirm_hits"] and self.track_votes:
            top_class = self.track_votes.most_common(1)[0][0]
            self.stats[top_class] += 1
            if self.tracking_id is None:
                self.tracking_id = f"{self.camera_id}-{uuid.uuid4().hex[:8]}"
            if len(all_hits) >= s["class_hits"] and now >= self.next_event_at:
                candidates = [x for x in all_hits if x[0] == top_class] or all_hits
                best = max(candidates, key=lambda x: x[1])
                self.next_event_at = now + s["cooldown_s"]
                self.events += 1
                return self._emit(frame, top_class, best[1], best[2])
        elif not all_hits:
            self.tracking_id = None   # object gone -> next one gets a new track
            self.track_votes = Counter()
        return None

    def _motion_boxes(self, frame):
        small = cv2.resize(frame, None, fx=0.5, fy=0.5)
        mask = self.backsub.apply(small)
        mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
        mask = cv2.dilate(mask, np.ones((25, 25), np.uint8))
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        return [[v * 2 for v in cv2.boundingRect(c)]
                for c in contours if cv2.contourArea(c) >= self.s["min_area"]]

    def _window(self, frame, box):
        x, y, w, h = box
        H, W = frame.shape[:2]
        size_x, size_y = min(self.s["window"], W), min(self.s["window"], H)
        cx, cy = x + w // 2, y + h // 2
        x0 = min(max(0, cx - size_x // 2), W - size_x)
        y0 = min(max(0, cy - size_y // 2), H - size_y)
        return frame[y0:y0 + size_y, x0:x0 + size_x], x0, y0

    def _detect(self, frame, boxes):
        """Return (class, confidence, bbox in full-frame pixels) or None."""
        for box in boxes:
            crop, x0, y0 = self._window(frame, box)
            with self.model_lock:
                r = self.model(crop, conf=self.s["conf"], verbose=False)[0]
            if len(r.boxes) > 0:
                i = int(r.boxes.conf.argmax())
                bx1, by1, bx2, by2 = [int(v) for v in r.boxes.xyxy[i]]
                bbox = [x0 + bx1, y0 + by1, bx2 - bx1, by2 - by1]
                return self.model.names[int(r.boxes.cls[i])], float(r.boxes.conf[i]), bbox
        return None

    # ---- events ----------------------------------------------------------

    def _emit(self, frame, obj_class, conf, bbox):
        x, y, w, h = bbox
        pad = 20
        H, W = frame.shape[:2]
        crop = frame[max(0, y - pad):min(H, y + h + pad), max(0, x - pad):min(W, x + w + pad)]
        ok, jpg = cv2.imencode(".jpg", crop)
        jpg = jpg.tobytes() if ok else None

        event = {
            "camera_id": self.camera_id,
            "object_type": obj_class,
            "confidence": round(conf, 3),
            "event_id": str(uuid.uuid4()),
            "detected_at": datetime.now(timezone.utc).isoformat(),
            "tracking_id": self.tracking_id,
            "bbox": bbox,
        }
        print(f"[detector {self.camera_id}] EVENT: {obj_class} conf={event['confidence']} "
              f"bbox={bbox}", flush=True)
        self._log(event)
        if self.on_event:
            try:
                self.on_event(event, jpg)
            except Exception as exc:
                print(f"[detector {self.camera_id}] on_event failed: {exc}", flush=True)
        if self.send:
            self._send(event, jpg)
        return event

    def _log(self, e):
        if not self.log_path:
            return
        new_file = not os.path.exists(self.log_path)
        with open(self.log_path, "a", newline="") as f:
            w = csv.writer(f)
            if new_file:
                w.writerow(["detected_at", "camera_id", "object_type", "confidence",
                            "tracking_id", "bbox_x", "bbox_y", "bbox_w", "bbox_h"])
            w.writerow([e["detected_at"], e["camera_id"], e["object_type"],
                        e["confidence"], e["tracking_id"], *e["bbox"]])

    def _send(self, e, jpg):
        data = {k: e[k] for k in ("camera_id", "object_type", "confidence",
                                  "event_id", "detected_at", "tracking_id")}
        files = {"media": ("detection.jpg", jpg, "image/jpeg")} if jpg else None
        try:
            r = requests.post(self.api_url, headers={"X-API-Key": self.api_key},
                              data=data, files=files, timeout=10)
            print(f"[detector {self.camera_id}]   -> backend: {r.status_code} {r.text}",
                  flush=True)
        except requests.RequestException as exc:
            print(f"[detector {self.camera_id}]   -> backend not reachable: {exc}", flush=True)
