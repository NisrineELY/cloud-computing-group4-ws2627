#!/usr/bin/env python3
"""
detections.py - live detection stream from Task 2 to Task 6 (see docs/interface-task2-task6.md).

Task 2 sends one small JSON message per processed frame as a UDP datagram to
127.0.0.1:5600 on the Pi 5. Task 6 receives them here. UDP means neither side
depends on the other: if Task 6 is not running, Task 2's sends simply go nowhere.

  python detections.py --listen                 # print what arrives
  python detections.py --fake                   # send a fake drone flying a circle (for tests)
"""
import argparse
import datetime
import json
import math
import socket
import time

PORT = 5600
VERSION = 1


def make_message(camera_id, seq, image_size, tracks, frame_time=None):
    """Build a message. tracks: list of dicts with tracking_id, object_type,
    confidence, bbox [x, y, w, h] (pixels of the full frame), confirmed."""
    ft = frame_time or datetime.datetime.now().astimezone()
    return {"v": VERSION, "camera_id": camera_id, "seq": seq,
            "frame_time": ft.isoformat(timespec="milliseconds"),
            "image_size": list(image_size), "tracks": tracks}


class Sender:
    """What Task 2 would use (or copy: it is just a UDP socket)."""

    def __init__(self, host="127.0.0.1", port=PORT):
        self.addr = (host, port)
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

    def send(self, msg):
        self.sock.sendto(json.dumps(msg).encode(), self.addr)


class Receiver:
    """Task 6 side. recv() returns the next valid message or None on timeout."""

    def __init__(self, host="127.0.0.1", port=PORT, timeout=0.5):
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind((host, port))
        self.sock.settimeout(timeout)

    def recv(self):
        try:
            data, _ = self.sock.recvfrom(65535)
        except socket.timeout:
            return None
        try:
            msg = json.loads(data)
        except ValueError:
            return None
        if msg.get("v") != VERSION or "tracks" not in msg:
            return None
        msg["received_at"] = time.time()
        return msg

    def close(self):
        self.sock.close()


def fake_flight(rate_hz=15, seconds=30, camera_id="mxbrio1", size=(1920, 1080)):
    """Send a 'drone' flying a slow circle, with a short gap where it is lost."""
    s, w, h = Sender(), *size
    n = int(rate_hz * seconds)
    for seq in range(n):
        t = seq / rate_hz
        tracks = []
        if not 12 <= t < 14:                                  # lost for 2 s
            cx = w / 2 + 0.3 * w * math.cos(2 * math.pi * t / 10)
            cy = h / 2 + 0.25 * h * math.sin(2 * math.pi * t / 10)
            tracks.append({"tracking_id": "fake-1", "object_type": "drone", "confidence": 0.8,
                           "bbox": [round(cx - 20), round(cy - 12), 40, 24], "confirmed": True})
        s.send(make_message(camera_id, seq, size, tracks))
        time.sleep(1 / rate_hz)


def main():
    ap = argparse.ArgumentParser(description="task6 detection stream tools")
    ap.add_argument("--listen", action="store_true")
    ap.add_argument("--fake", action="store_true")
    ap.add_argument("--seconds", type=float, default=30)
    args = ap.parse_args()
    if args.fake:
        fake_flight(seconds=args.seconds)
    elif args.listen:
        r = Receiver()
        print(f"listening on udp://127.0.0.1:{PORT} (Ctrl+C to stop)")
        try:
            while True:
                m = r.recv()
                if m:
                    print(f"{m['frame_time']} {m['camera_id']} #{m['seq']}: "
                          + (", ".join(f"{t['tracking_id']} {t['object_type']} {t['confidence']:.2f} "
                                       f"bbox={t['bbox']}" for t in m["tracks"]) or "nothing"))
        except KeyboardInterrupt:
            pass
    else:
        ap.error("--listen or --fake")


if __name__ == "__main__":
    main()
