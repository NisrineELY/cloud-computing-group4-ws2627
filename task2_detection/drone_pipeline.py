"""Task 2 drone detection pipeline (prototype).

Motion detection -> 640x640 window at native resolution -> YOLO (v2)
-> confirmation over several frames -> event to the backend (POST /events).

The API key is read from the environment variable DRONE_API_KEY.
It must never be written into this file or committed to Git.

Examples:
    python drone_pipeline.py                              # test video
    python drone_pipeline.py --source 0 --camera-id cam1  # webcam
    python drone_pipeline.py --source 0 --no-send         # webcam, no backend
Stop a live run with Ctrl+C; the summary is printed anyway.
Every event is also written to events_log.csv (for false alarms per hour).
"""

import argparse
import csv
import os
import sys
import time
import uuid
from collections import Counter, deque
from datetime import datetime, timezone

import cv2
import numpy as np
import requests
from ultralytics import YOLO

# --- Settings -------------------------------------------------------------
MODEL_PATH = "v2_best.pt"
SOURCE = "test_drone.mp4"        # later: 0 for the webcam
CAMERA_ID = "test-video"
API_URL = "http://100.113.207.91:8000/events"
SEND_EVENTS = True               # False = only print, do not send

CONF = 0.25                      # YOLO confidence threshold
WINDOW = 640                     # size of the window around a moving object
MIN_AREA = 1500                  # ignore smaller motion regions (half-size frame)
CONFIRM_LAST, CONFIRM_HITS = 5, 3        # 3 of the last 5 frames
CLASS_WINDOW, CLASS_HITS = 15, 10        # 10 hits in the last 15 frames before an event
COOLDOWN_S = 5                   # at most one event per 5 seconds
LOG_PATH = "events_log.csv"      # local log of all events
# --------------------------------------------------------------------------


def find_motion_boxes(frame, backsub):
    """Return motion boxes (x, y, w, h) in full-frame pixels."""
    small = cv2.resize(frame, None, fx=0.5, fy=0.5)
    mask = backsub.apply(small)
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    mask = cv2.dilate(mask, np.ones((25, 25), np.uint8))
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    boxes = []
    for c in contours:
        if cv2.contourArea(c) >= MIN_AREA:
            boxes.append([v * 2 for v in cv2.boundingRect(c)])
    return boxes


def window_around(frame, box):
    """Cut a WINDOW x WINDOW region around the box centre, without resizing."""
    x, y, w, h = box
    H, W = frame.shape[:2]
    size_x, size_y = min(WINDOW, W), min(WINDOW, H)
    cx, cy = x + w // 2, y + h // 2
    x0 = min(max(0, cx - size_x // 2), W - size_x)
    y0 = min(max(0, cy - size_y // 2), H - size_y)
    return frame[y0:y0 + size_y, x0:x0 + size_x], x0, y0


def detect(model, frame, boxes):
    """Run YOLO on the windows. Return (class, confidence, bbox) or None."""
    for box in boxes:
        crop, x0, y0 = window_around(frame, box)
        r = model(crop, conf=CONF, verbose=False)[0]
        if len(r.boxes) > 0:
            i = int(r.boxes.conf.argmax())
            bx1, by1, bx2, by2 = [int(v) for v in r.boxes.xyxy[i]]
            bbox = [x0 + bx1, y0 + by1, bx2 - bx1, by2 - by1]
            return model.names[int(r.boxes.cls[i])], float(r.boxes.conf[i]), bbox
    return None


def send_event(frame, obj_class, conf, bbox, tracking_id):
    x, y, w, h = bbox
    pad = 20
    H, W = frame.shape[:2]
    crop = frame[max(0, y - pad):min(H, y + h + pad), max(0, x - pad):min(W, x + w + pad)]
    ok, jpg = cv2.imencode(".jpg", crop)

    data = {
        "camera_id": CAMERA_ID,
        "object_type": obj_class,
        "confidence": round(conf, 3),
        "event_id": str(uuid.uuid4()),
        "detected_at": datetime.now(timezone.utc).isoformat(),
        "tracking_id": tracking_id,
    }
    print(f"EVENT: {data['object_type']} conf={data['confidence']} bbox={bbox}")

    new_file = not os.path.exists(LOG_PATH)
    with open(LOG_PATH, "a", newline="") as f:
        w = csv.writer(f)
        if new_file:
            w.writerow(["detected_at", "camera_id", "object_type", "confidence",
                        "tracking_id", "bbox_x", "bbox_y", "bbox_w", "bbox_h"])
        w.writerow([data["detected_at"], CAMERA_ID, obj_class, data["confidence"],
                    tracking_id, *bbox])

    if not SEND_EVENTS:
        return
    headers = {"X-API-Key": os.environ["DRONE_API_KEY"]}
    files = {"media": ("detection.jpg", jpg.tobytes(), "image/jpeg")}
    try:
        r = requests.post(API_URL, headers=headers, data=data, files=files, timeout=10)
        print(f"  -> backend: {r.status_code} {r.text}")
    except requests.RequestException as e:
        print(f"  -> backend not reachable: {e}")


def parse_args():
    p = argparse.ArgumentParser(description="Task 2 drone detection pipeline")
    p.add_argument("--source", default=SOURCE,
                   help="video file or camera index, e.g. 0 (default: %(default)s)")
    p.add_argument("--camera-id", default=CAMERA_ID)
    p.add_argument("--model", default=MODEL_PATH)
    p.add_argument("--api-url", default=API_URL)
    p.add_argument("--no-send", action="store_true", help="only print and log events")
    p.add_argument("--width", type=int, default=1920, help="camera width (webcam only)")
    p.add_argument("--height", type=int, default=1080, help="camera height (webcam only)")
    p.add_argument("--fps", type=int, default=30, help="camera fps (webcam only)")
    return p.parse_args()


def open_source(args):
    live = args.source.isdigit()
    if live:
        cap = cv2.VideoCapture(int(args.source))
        cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))  # needed for 1080p over USB 2.0
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, args.width)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, args.height)
        cap.set(cv2.CAP_PROP_FPS, args.fps)
    else:
        cap = cv2.VideoCapture(args.source)
    if not cap.isOpened():
        sys.exit(f"Cannot open {args.source}")
    return cap, live


def main():
    global CAMERA_ID, API_URL, SEND_EVENTS
    args = parse_args()
    CAMERA_ID, API_URL = args.camera_id, args.api_url
    SEND_EVENTS = not args.no_send
    if SEND_EVENTS and "DRONE_API_KEY" not in os.environ:
        sys.exit("Set the API key first (or use --no-send).")

    model = YOLO(args.model)
    cap, live = open_source(args)
    video_fps = cap.get(cv2.CAP_PROP_FPS) or 30
    w, h = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    print(f"Source: {args.source} ({w}x{h}), camera_id={CAMERA_ID}, send={SEND_EVENTS}")

    backsub = cv2.createBackgroundSubtractorMOG2(history=100, varThreshold=40)
    history = deque(maxlen=CLASS_WINDOW)
    next_event_at = 0.0          # seconds (wall clock for live, video time for files)
    tracking_id = None
    frame_nr = events = 0
    stats = Counter()
    track_votes = Counter()      # class votes since the object appeared
    t_start = time.time()

    try:
        while True:
            ok, frame = cap.read()
            if not ok:
                break
            frame_nr += 1
            now = time.time() - t_start if live else frame_nr / video_fps

            found = detect(model, frame, find_motion_boxes(frame, backsub))
            history.append(found)
            if found:
                track_votes[found[0]] += 1

            recent = [x for x in list(history)[-CONFIRM_LAST:] if x]
            all_hits = [x for x in history if x]

            if len(recent) >= CONFIRM_HITS and track_votes:
                top_class = track_votes.most_common(1)[0][0]
                stats[top_class] += 1
                if tracking_id is None:
                    tracking_id = f"wiam-{uuid.uuid4().hex[:8]}"
                if len(all_hits) >= CLASS_HITS and now >= next_event_at:
                    candidates = [x for x in all_hits if x[0] == top_class] or all_hits
                    best = max(candidates, key=lambda x: x[1])
                    send_event(frame, top_class, best[1], best[2], tracking_id)
                    events += 1
                    next_event_at = now + COOLDOWN_S
            elif not all_hits:
                tracking_id = None   # object gone -> next one gets a new track
                track_votes = Counter()

            if live and frame_nr % 100 == 0:
                print(f"[{frame_nr} frames, {frame_nr / (time.time() - t_start):.1f} FPS, "
                      f"{events} events]")
    except KeyboardInterrupt:
        print("\nStopped by user.")
    finally:
        cap.release()

    elapsed = time.time() - t_start
    print(f"\nFrames: {frame_nr} in {elapsed:.0f} s ({frame_nr / max(elapsed, 1e-6):.1f} FPS)")
    print(f"Confirmed frames by class: {dict(stats)}")
    print(f"Events: {events} (logged to {LOG_PATH})")
    if live and elapsed > 0:
        print(f"Events per hour: {events / (elapsed / 3600):.1f}")


if __name__ == "__main__":
    main()
