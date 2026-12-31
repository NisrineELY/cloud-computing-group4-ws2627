"""Record training videos with a project webcam (Task 2 dataset).

Examples:
    python record_video.py --name sky_cloudy_01
    python record_video.py --name birds_01 --minutes 5 --camera 0

The video is saved as recordings/<name>.mp4. Stop early with Ctrl+C.
Videos are NOT committed to Git; upload them to Roboflow instead.
"""

import argparse
import os
import time

import cv2

p = argparse.ArgumentParser()
p.add_argument("--name", required=True, help="file name, e.g. sky_cloudy_01")
p.add_argument("--camera", type=int, default=0)
p.add_argument("--width", type=int, default=1920)
p.add_argument("--height", type=int, default=1080)
p.add_argument("--fps", type=int, default=15)
p.add_argument("--minutes", type=float, default=3)
args = p.parse_args()

cap = cv2.VideoCapture(args.camera)
cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
cap.set(cv2.CAP_PROP_FRAME_WIDTH, args.width)
cap.set(cv2.CAP_PROP_FRAME_HEIGHT, args.height)
cap.set(cv2.CAP_PROP_FPS, args.fps)
if not cap.isOpened():
    raise SystemExit(f"Cannot open camera {args.camera}")

w, h = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
os.makedirs("recordings", exist_ok=True)
path = f"recordings/{args.name}.mp4"
out = cv2.VideoWriter(path, cv2.VideoWriter_fourcc(*"mp4v"), args.fps, (w, h))
print(f"Recording {w}x{h} @ {args.fps} fps to {path} for {args.minutes} min ...")

frames, t0 = 0, time.time()
try:
    while time.time() - t0 < args.minutes * 60:
        ok, frame = cap.read()
        if not ok:
            print("Camera stopped delivering frames.")
            break
        out.write(frame)
        frames += 1
except KeyboardInterrupt:
    print("Stopped by user.")
finally:
    cap.release()
    out.release()

print(f"Saved {frames} frames ({frames / max(time.time() - t0, 1e-6):.1f} fps) to {path}")
