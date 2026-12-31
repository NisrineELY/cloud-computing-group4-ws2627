"""Task 2 drone detection pipeline (prototype).

Motion detection -> 640x640 window at native resolution -> YOLO (v2)
-> confirmation over several frames -> event to the backend (POST /events).

The API key is read from the environment variable DRONE_API_KEY.
It must never be written into this file or committed to Git.
"""

import os
import sys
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
CLASS_WINDOW, CLASS_HITS = 15, 10        # class decided over the last 15 frames
COOLDOWN_S = 5                   # at most one event per 5 seconds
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

    if not SEND_EVENTS:
        return
    headers = {"X-API-Key": os.environ["DRONE_API_KEY"]}
    files = {"media": ("detection.jpg", jpg.tobytes(), "image/jpeg")}
    try:
        r = requests.post(API_URL, headers=headers, data=data, files=files, timeout=10)
        print(f"  -> backend: {r.status_code} {r.text}")
    except requests.RequestException as e:
        print(f"  -> backend not reachable: {e}")


def main():
    if SEND_EVENTS and "DRONE_API_KEY" not in os.environ:
        sys.exit("Set the API key first: $env:DRONE_API_KEY = \"...\"")

    model = YOLO(MODEL_PATH)
    cap = cv2.VideoCapture(SOURCE)
    if not cap.isOpened():
        sys.exit(f"Cannot open {SOURCE}")
    fps = cap.get(cv2.CAP_PROP_FPS) or 30

    backsub = cv2.createBackgroundSubtractorMOG2(history=100, varThreshold=40)
    history = deque(maxlen=CLASS_WINDOW)
    cooldown_until = -1
    tracking_id = None
    frame_nr = events = 0
    stats = Counter()
    track_votes = Counter()

    while True:
        ok, frame = cap.read()
        if not ok:
            break
        frame_nr += 1

        found = detect(model, frame, find_motion_boxes(frame, backsub))
        history.append(found)

        recent = [h for h in list(history)[-CONFIRM_LAST:] if h]
        all_hits = [h for h in history if h]

        if len(recent) >= CONFIRM_HITS:
            if found:
                track_votes[found[0]] += 1
            top_class = track_votes.most_common(1)[0][0]
            stats[top_class] += 1
            if tracking_id is None:
                tracking_id = f"wiam-{uuid.uuid4().hex[:8]}"
            if len(all_hits) >= CLASS_HITS and frame_nr > cooldown_until:
                best = max((h for h in all_hits if h[0] == top_class), key=lambda h: h[1])
                send_event(frame, top_class, best[1], best[2], tracking_id)
                events += 1
                cooldown_until = frame_nr + int(COOLDOWN_S * fps)
        elif not all_hits:
            tracking_id = None
            track_votes = Counter()  # object gone -> next one gets a new track

    cap.release()
    print(f"\nFrames: {frame_nr}")
    print(f"Confirmed frames by class: {dict(stats)}")
    print(f"Events sent: {events}")


if __name__ == "__main__":
    main()
