#!/usr/bin/env python3
"""Live view of all cameras in the browser, to align the cameras.

Start:  python3 live_view.py      then open http://g4-sensor-node.local:8000
Stop:   Ctrl+C (the cameras can only be used by one program at a time)
"""
import json
import os
import socket
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

os.environ.setdefault("LIBCAMERA_LOG_LEVELS", "*:ERROR")  # less log output

import cv2

from measure_resolution import HERE, AiCamera, Webcam

PORT = 8000
SIZES = {"usb": (640, 360), "picamera": (1014, 760)}  # small, but full field of view
stop_event = threading.Event()
latest = {}  # camera name -> newest JPEG image


def capture(cam):
    name, camera = cam["name"], None
    try:
        camera = (Webcam if cam["type"] == "usb" else AiCamera)(cam, *SIZES[cam["type"]], 30)
        if cam["type"] == "usb":
            camera.cap.set(cv2.CAP_PROP_AUTOFOCUS, 0)
            camera.cap.set(cv2.CAP_PROP_FOCUS, cam.get("focus", 0))
        print(f"[{name}] running", flush=True)
        next_image = 0
        while not stop_event.is_set():
            camera.next()
            if time.monotonic() >= next_image:  # about 10 images per second
                next_image = time.monotonic() + 0.1
                image = camera.image().copy()
                h, w = image.shape[:2]
                cv2.line(image, (w // 2, 0), (w // 2, h), (0, 255, 255), 1)  # image centre
                cv2.line(image, (0, h // 2), (w, h // 2), (0, 255, 255), 1)
                latest[name] = cv2.imencode(".jpg", image)[1].tobytes()
    except Exception as error:
        print(f"[{name}] ERROR: {error}", flush=True)
    finally:
        latest.pop(name, None)
        if camera:
            camera.close()


class Handler(BaseHTTPRequestHandler):
    names = []

    def do_GET(self):
        name = self.path.strip("/")
        if name in self.names:
            self.stream(name)
        elif name == "":
            page = "".join(f"<div><h2>{n}</h2><img src='/{n}' alt='no image'></div>"
                           for n in self.names)
            page = ("<!DOCTYPE html><title>Live view</title><style>body{background:#222;color:#fff;"
                    "font-family:sans-serif;display:flex;flex-wrap:wrap;gap:16px}img{width:600px}"
                    f"</style>{page}").encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(page)))
            self.end_headers()
            self.wfile.write(page)
        else:
            self.send_error(404)

    def stream(self, name):
        self.send_response(200)
        self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
        self.end_headers()
        try:
            while not stop_event.is_set():
                if jpeg := latest.get(name):
                    self.wfile.write(b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: "
                                     + str(len(jpeg)).encode() + b"\r\n\r\n" + jpeg + b"\r\n")
                time.sleep(0.1)
        except OSError:
            pass  # browser window was closed

    def log_message(self, *_):
        pass


class Server(ThreadingHTTPServer):
    address_family = socket.AF_INET6
    daemon_threads = True

    def server_bind(self):  # accept IPv4 and IPv6
        self.socket.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
        super().server_bind()


def main():
    if subprocess.run(["pgrep", "-f", "capture.py"], capture_output=True).returncode == 0:
        sys.exit("capture.py is already running. Stop it first.")
    with open(os.path.join(HERE, "config.json")) as f:
        cams = [c for c in json.load(f)["cameras"] if c.get("enabled", True)]
    Handler.names = [c["name"] for c in cams]
    server = Server(("::", PORT), Handler)
    threads = [threading.Thread(target=capture, args=(c,), daemon=True) for c in cams]
    for t in threads:
        t.start()
    print(f"Live view: http://g4-sensor-node.local:{PORT}   Stop with Ctrl+C.", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    stop_event.set()
    for t in threads:
        t.join(timeout=5)
    print("Live view stopped.")


if __name__ == "__main__":
    main()
