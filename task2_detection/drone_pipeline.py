"""Task 2 drone detection, standalone (video file or one webcam).

Uses the same DroneDetector as the sensor node (detector.py).
In the final system the detector runs inside the Task 1 capture program
(see README.md); this script is for tests and evaluation.

The API key is read from the environment variable DRONE_API_KEY.

Examples:
    python drone_pipeline.py                                   # test video
    python drone_pipeline.py --no-send                         # test video, no backend
    python drone_pipeline.py --source 0 --camera-id cam1       # webcam 0
    python drone_pipeline.py --source "/dev/v4l/by-path/*xhci-hcd.1-usb-*index0" \
                             --camera-id mxbrio1 --no-send     # webcam by USB port (Pi 5)
Stop a live run with Ctrl+C; the summary is printed anyway.
Every event is written to events_log.csv (for false alarms per hour).
"""

import argparse
import glob
import os
import sys
import time

import cv2

from detector import DroneDetector, load_model


def parse_args():
    p = argparse.ArgumentParser(description="Task 2 drone detection (standalone)")
    p.add_argument("--source", default="test_drone.mp4",
                   help="video file, camera index (0) or device path (/dev/v4l/by-path/...)")
    p.add_argument("--camera-id", default="test-video")
    p.add_argument("--model", default="v2_best.pt")
    p.add_argument("--api-url", default="http://100.113.207.91:8000/events")
    p.add_argument("--no-send", action="store_true", help="only print and log events")
    p.add_argument("--width", type=int, default=1920, help="camera width (live only)")
    p.add_argument("--height", type=int, default=1080, help="camera height (live only)")
    p.add_argument("--fps", type=int, default=30, help="camera fps (live only)")
    p.add_argument("--focus", type=int, default=0,
                   help="fixed focus, 0 = far away (live only); -1 = keep autofocus")
    p.add_argument("--log", default="events_log.csv")
    return p.parse_args()


def open_source(args):
    src = args.source
    live = src.isdigit() or src.startswith("/dev/")
    if not live:
        cap = cv2.VideoCapture(src)
    else:
        if src.isdigit():
            cap = cv2.VideoCapture(int(src))
        else:
            matches = glob.glob(src)
            if not matches:
                sys.exit(f"Camera not found: {src}")
            cap = cv2.VideoCapture(os.path.realpath(matches[0]), cv2.CAP_V4L2)
        cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))  # needed for 1080p over USB 2.0
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, args.width)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, args.height)
        cap.set(cv2.CAP_PROP_FPS, args.fps)
        cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        if args.focus >= 0:  # fixed focus, like the Task 1 capture program
            cap.set(cv2.CAP_PROP_AUTOFOCUS, 0)
            cap.set(cv2.CAP_PROP_FOCUS, args.focus)
    if not cap.isOpened():
        sys.exit(f"Cannot open {src} (is the sensor-node service using the camera?)")
    return cap, live


def main():
    args = parse_args()
    send = not args.no_send
    if send and "DRONE_API_KEY" not in os.environ:
        sys.exit("Set the API key first (or use --no-send).")

    cap, live = open_source(args)
    video_fps = cap.get(cv2.CAP_PROP_FPS) or 30
    w, h = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    print(f"Source: {args.source} ({w}x{h}), camera_id={args.camera_id}, send={send}")

    det = DroneDetector(args.camera_id, load_model(args.model),
                        api_url=args.api_url, send=send, log_path=args.log)
    frame_nr = 0
    t_start = time.time()
    try:
        while True:
            ok, frame = cap.read()
            if not ok:
                break
            frame_nr += 1
            now = time.time() - t_start if live else frame_nr / video_fps
            det.process(frame, now)
            if live and frame_nr % 100 == 0:
                print(f"[{frame_nr} frames, {frame_nr / (time.time() - t_start):.1f} FPS, "
                      f"{det.events} events]")
    except KeyboardInterrupt:
        print("\nStopped by user.")
    finally:
        cap.release()

    elapsed = time.time() - t_start
    print(f"\nFrames: {frame_nr} in {elapsed:.0f} s ({frame_nr / max(elapsed, 1e-6):.1f} FPS)")
    print(f"Confirmed frames by class: {dict(det.stats)}")
    print(f"Events: {det.events} (logged to {args.log})")
    if live and elapsed > 0:
        print(f"Events per hour: {det.events / (elapsed / 3600):.1f}")


if __name__ == "__main__":
    main()
