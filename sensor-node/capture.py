#!/usr/bin/env python3
"""Sensor node capture program (Task 1).

Captures images from all cameras in config.json at the same time:
- USB webcams (Logitech MX Brio) via OpenCV
- Raspberry Pi AI Camera (IMX500) via Picamera2

Images are stored in <output_dir>/<camera>/<YYYY-MM-DD>/<camera>_<timestamp>.jpg
(one folder per camera and day). Every event (camera started, image saved,
camera error, images deleted) is appended as one JSON line to
<events_dir>/<YYYY-MM-DD>.jsonl.
A cleanup thread deletes the oldest images when free space drops below
min_free_gb (until target_free_gb is free again) and deletes event files
older than keep_events_days.
If "stream" is enabled in config.json, the live images are also offered to other
programs on this Pi (e.g. the drone detection, Task 2) as an MJPEG stream:
http://<host>:<port>/<camera>, for example http://127.0.0.1:8090/mxbrio1
If "metrics" is enabled in config.json, the camera values (fps, saved images,
errors) are also written to a small text file for the Prometheus Node Exporter,
so they can be shown in the monitoring dashboard (Task 4).
A status line with the real frame rate is printed regularly. Stop with Ctrl+C.
"""
import argparse
import glob
import json
import logging
import os
import shutil
import signal
import socket
import threading
import time
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

os.environ.setdefault("LIBCAMERA_LOG_LEVELS", "*:ERROR")  # less log output

import cv2

stop_event = threading.Event()
events_lock = threading.Lock()  # all camera threads write to the same event file


def timestamp(now=None):
    now = now or datetime.now()
    return now.strftime("%Y-%m-%d_%H-%M-%S-%f")[:-3]


def write_event(events_dir, event_type, camera, now=None, **data):
    """Append one event as a JSON line to <events_dir>/<YYYY-MM-DD>.jsonl."""
    now = now or datetime.now()
    event = {"time": now.isoformat(timespec="milliseconds"),
             "type": event_type,
             "camera": camera}
    event.update(data)
    path = os.path.join(events_dir, f"{now:%Y-%m-%d}.jsonl")
    with events_lock:
        os.makedirs(events_dir, exist_ok=True)
        with open(path, "a") as f:
            f.write(json.dumps(event) + "\n")


class CameraWorker(threading.Thread):
    """Base class: one thread per camera."""

    WARMUP_S = 2.0  # do not save images while auto exposure settles

    def __init__(self, cam, settings):
        super().__init__(daemon=True)
        self.cam = cam
        self.cam_name = cam["name"]
        self.interval = float(settings["interval_s"])
        self.quality = int(settings["jpeg_quality"])
        base_dir = os.path.expanduser(settings["output_dir"])
        self.root_dir = os.path.dirname(base_dir)  # image paths in events are relative to this
        self.out_dir = os.path.join(base_dir, self.cam_name)
        self.events_dir = os.path.expanduser(settings["events_dir"])
        self.lock = threading.Lock()
        self.frames = 0   # frames since last status line
        self.saved = 0    # images saved in total
        self.errors = 0   # errors in total

        stream = settings.get("stream", {})
        self.stream_interval = 1.0 / float(stream.get("fps", 10))
        self.stream_quality = int(stream.get("jpeg_quality", 90))
        self.stream_cond = threading.Condition()  # protects the 3 values below
        self.stream_clients = 0
        self.stream_jpeg = None
        self.stream_seq = 0

    def log(self, text):
        print(f"[{self.cam_name}] {text}", flush=True)

    def event(self, event_type, now=None, **data):
        try:
            write_event(self.events_dir, event_type, self.cam_name, now, **data)
        except OSError as exc:
            self.log(f"could not write event: {exc}")
            self.count_error()

    def count_frame(self):
        with self.lock:
            self.frames += 1

    def count_error(self):
        with self.lock:
            self.errors += 1

    def save(self, frame):
        now = datetime.now()
        stamp = timestamp(now)
        day_dir = os.path.join(self.out_dir, stamp[:10])
        os.makedirs(day_dir, exist_ok=True)
        path = os.path.join(day_dir, f"{self.cam_name}_{stamp}.jpg")
        ok = cv2.imwrite(path, frame, [cv2.IMWRITE_JPEG_QUALITY, self.quality])
        with self.lock:
            if ok:
                self.saved += 1
            else:
                self.errors += 1
        if ok:
            self.event("image_saved", now,
                       image=os.path.relpath(path, self.root_dir),
                       width=int(frame.shape[1]),
                       height=int(frame.shape[0]),
                       bytes=os.path.getsize(path))
        else:
            self.event("camera_error", now, error=f"could not save {path}")

    def publish(self, frame):
        """Hand the newest image to the connected stream clients."""
        ok, jpeg = cv2.imencode(".jpg", frame,
                                [cv2.IMWRITE_JPEG_QUALITY, self.stream_quality])
        if not ok:
            self.count_error()
            return
        with self.stream_cond:
            self.stream_jpeg = jpeg.tobytes()
            self.stream_seq += 1
            self.stream_cond.notify_all()

    def take_stats(self):
        with self.lock:
            frames, self.frames = self.frames, 0
            return frames, self.saved, self.errors

    def run(self):
        os.makedirs(self.out_dir, exist_ok=True)
        try:
            self.capture_loop()
        except Exception as exc:
            self.log(f"ERROR: {exc}")
            self.event("camera_error", error=str(exc))

    def capture_loop(self):
        raise NotImplementedError

    def loop(self, read_frame, get_frame):
        """Read frames continuously, save one every interval_s seconds and
        hand images to the stream (only while a client is connected)."""
        next_save = next_stream = time.monotonic() + self.WARMUP_S
        while not stop_event.is_set():
            if not read_frame():
                self.count_error()
                time.sleep(0.1)
                continue
            self.count_frame()
            now = time.monotonic()
            save_now = now >= next_save
            stream_now = self.stream_clients > 0 and now >= next_stream
            if not (save_now or stream_now):
                continue
            frame = get_frame()
            if stream_now:
                if frame is not None:
                    self.publish(frame)
                next_stream += self.stream_interval
                if next_stream < now:
                    next_stream = now + self.stream_interval
            if save_now:
                if frame is not None:
                    self.save(frame)
                next_save += self.interval
                if next_save < now:
                    next_save = now + self.interval


class UsbCamera(CameraWorker):
    """USB webcam, found by its fixed USB path (not /dev/videoN)."""

    def capture_loop(self):
        matches = glob.glob(self.cam["device"])
        if not matches:
            raise RuntimeError(f"camera not found ({self.cam['device']})")
        device = os.path.realpath(matches[0])

        cap = cv2.VideoCapture(device, cv2.CAP_V4L2)
        if not cap.isOpened():
            raise RuntimeError(f"could not open {device}")
        cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, self.cam["width"])
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self.cam["height"])
        cap.set(cv2.CAP_PROP_FPS, self.cam["fps"])
        cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        focus = self.cam.get("focus")
        if focus is not None:  # fixed focus instead of autofocus (0 = far away)
            cap.set(cv2.CAP_PROP_AUTOFOCUS, 0)
            cap.set(cv2.CAP_PROP_FOCUS, focus)

        w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        fps = cap.get(cv2.CAP_PROP_FPS)
        self.log(f"{device}: {w}x{h} @ {fps:.0f} fps")
        self.event("camera_started", device=device, width=w, height=h, fps=round(fps))

        def get_frame():
            ok, frame = cap.retrieve()  # decode only frames we save
            return frame if ok else None

        try:
            self.loop(cap.grab, get_frame)
        finally:
            cap.release()


class PiCamera(CameraWorker):
    """Raspberry Pi camera (CSI), found by its sensor model."""

    def capture_loop(self):
        from picamera2 import Picamera2
        Picamera2.set_logging(logging.ERROR)

        model = self.cam.get("model", "imx500").lower()
        index = None
        for i, info in enumerate(Picamera2.global_camera_info()):
            if model in info.get("Model", "").lower():
                index = i
                break
        if index is None:
            raise RuntimeError(f"camera not found (model {model})")

        picam2 = Picamera2(index)
        config = picam2.create_video_configuration(
            main={"size": (self.cam["width"], self.cam["height"]), "format": "RGB888"},
            controls={"FrameRate": self.cam["fps"]},
        )
        picam2.configure(config)
        picam2.start()
        self.log(f"camera {index} ({model}): "
                 f"{self.cam['width']}x{self.cam['height']} @ {self.cam['fps']} fps")
        self.event("camera_started", device=f"camera {index} ({model})",
                   width=self.cam["width"], height=self.cam["height"], fps=self.cam["fps"])

        latest = {}

        def read_frame():
            latest["frame"] = picam2.capture_array()
            return latest["frame"] is not None

        try:
            self.loop(read_frame, lambda: latest.get("frame"))
        finally:
            picam2.stop()
            picam2.close()


class StreamHandler(BaseHTTPRequestHandler):
    """Sends the live images of one camera as an MJPEG stream."""

    timeout = 10  # drop a client that does not read any more

    def do_GET(self):
        worker = self.server.workers.get(self.path.strip("/"))
        if worker is None:
            self.send_error(404, "unknown camera")
            return
        # small send buffer: a slow client skips images instead of falling behind
        self.connection.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 256 * 1024)
        with worker.stream_cond:
            worker.stream_clients += 1
            seq = worker.stream_seq
        worker.log("stream client connected")
        try:
            self.send_response(200)
            self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            while not stop_event.is_set() and worker.is_alive():
                with worker.stream_cond:
                    worker.stream_cond.wait_for(lambda: worker.stream_seq != seq, timeout=1)
                    if worker.stream_seq == seq:
                        continue
                    seq, jpeg = worker.stream_seq, worker.stream_jpeg
                self.wfile.write(b"--frame\r\nContent-Type: image/jpeg\r\n"
                                 + f"Content-Length: {len(jpeg)}\r\n\r\n".encode()
                                 + jpeg + b"\r\n")
        except OSError:
            pass  # client closed the connection
        finally:
            with worker.stream_cond:
                worker.stream_clients -= 1
            worker.log("stream client disconnected")

    def log_message(self, *args):
        pass  # no line per request


class StreamServer(ThreadingHTTPServer):
    daemon_threads = True


def start_stream(settings, workers):
    stream = settings.get("stream", {})
    if not stream.get("enabled", False):
        return
    host, port = stream.get("host", "127.0.0.1"), int(stream.get("port", 8090))
    try:
        server = StreamServer((host, port), StreamHandler)
    except OSError as exc:  # saving images must go on without the stream
        print(f"[stream] ERROR: could not start on port {port}: {exc}", flush=True)
        return
    server.workers = {w.cam_name: w for w in workers}
    threading.Thread(target=server.serve_forever, daemon=True).start()
    for name in server.workers:
        print(f"[stream] http://{host}:{port}/{name}", flush=True)


class MetricsFile:
    """Writes the camera values for the Node Exporter (textfile collector)."""

    def __init__(self, settings):
        metrics = settings.get("metrics", {})
        self.path = metrics.get("file") if metrics.get("enabled", False) else None
        self.failed = False

    def write(self, cameras, running=True):
        """cameras: list of (name, up, fps, saved, errors)"""
        if not self.path:
            return
        lines = []

        def metric(name, kind, text, values):
            lines.append(f"# HELP sensor_node_{name} {text}")
            lines.append(f"# TYPE sensor_node_{name} {kind}")
            lines.extend(f"sensor_node_{name}{label} {value}" for label, value in values)

        labels = [f'{{camera="{c[0]}"}}' for c in cameras]
        metric("capture_running", "gauge", "1 if the capture program is running",
               [("", int(running))])
        metric("last_update_timestamp_seconds", "gauge", "Time of the last update",
               [("", int(time.time()))])
        metric("camera_up", "gauge", "1 if the camera delivers images",
               [(l, int(c[1])) for l, c in zip(labels, cameras)])
        metric("camera_fps", "gauge", "Images per second from the camera",
               [(l, round(c[2], 1)) for l, c in zip(labels, cameras)])
        metric("images_saved_total", "counter", "Saved images since the program start",
               [(l, c[3]) for l, c in zip(labels, cameras)])
        metric("camera_errors_total", "counter", "Camera errors since the program start",
               [(l, c[4]) for l, c in zip(labels, cameras)])
        tmp = self.path + ".tmp"
        try:
            with open(tmp, "w") as f:
                f.write("\n".join(lines) + "\n")
            os.chmod(tmp, 0o644)
            os.replace(tmp, self.path)  # the Node Exporter never sees half a file
            self.failed = False
        except OSError as exc:  # capture must go on without the metrics
            if not self.failed:
                print(f"[metrics] ERROR: {exc}", flush=True)
            self.failed = True


CAMERA_TYPES = {"usb": UsbCamera, "picamera": PiCamera}

GB = 1e9  # 1 GB = 1,000,000,000 bytes


class Cleaner(threading.Thread):
    """Deletes the oldest images when the disk gets full and old event files."""

    CHECK_EVERY = 20  # check free space again after this many deleted images

    def __init__(self, settings):
        super().__init__(daemon=True)
        self.images_dir = os.path.expanduser(settings["output_dir"])
        self.events_dir = os.path.expanduser(settings["events_dir"])
        self.min_free = float(settings.get("min_free_gb", 10)) * GB
        self.target_free = float(settings.get("target_free_gb", 15)) * GB
        self.keep_events_days = int(settings.get("keep_events_days", 30))
        self.interval = float(settings.get("cleanup_interval_s", 60))

    def log(self, text):
        print(f"[cleanup] {text}", flush=True)

    def free_bytes(self):
        return shutil.disk_usage(self.images_dir).free

    def run(self):
        self.log(f"keeps at least {self.min_free / GB:g} GB free "
                 f"(deletes oldest images until {self.target_free / GB:g} GB are free), "
                 f"keeps events for {self.keep_events_days} days")
        while not stop_event.is_set():
            try:
                self.clean_images()
                self.clean_events()
            except Exception as exc:
                self.log(f"ERROR: {exc}")
            stop_event.wait(self.interval)

    def day_folders(self):
        """All image folders as (day, path), e.g. ("2026-12-10", ".../aicam/2026-12-10")."""
        folders = []
        if not os.path.isdir(self.images_dir):
            return folders
        for cam in os.scandir(self.images_dir):
            if cam.is_dir():
                for day in os.scandir(cam.path):
                    if day.is_dir():
                        folders.append((day.name, day.path))
        return folders

    def clean_images(self):
        if self.free_bytes() >= self.min_free:
            return
        deleted = 0
        folders = self.day_folders()
        for day in sorted({d for d, _ in folders}):  # oldest day first
            paths = [p for d, p in folders if d == day]
            files = [e.path for p in paths for e in os.scandir(p) if e.is_file()]
            # file name = <camera>_<timestamp>.jpg -> sort by timestamp, oldest first
            files.sort(key=lambda f: os.path.basename(f).split("_", 1)[-1])
            done = False
            for i, f in enumerate(files):
                if i % self.CHECK_EVERY == 0 and self.free_bytes() >= self.target_free:
                    done = True
                    break
                try:
                    os.remove(f)
                    deleted += 1
                except FileNotFoundError:
                    pass
            for p in paths:  # remove day folders that are now empty
                try:
                    os.rmdir(p)
                except OSError:
                    pass
            if done or self.free_bytes() >= self.target_free:
                break
        free_gb = round(self.free_bytes() / GB, 2)
        self.log(f"deleted {deleted} old images, {free_gb} GB free now")
        write_event(self.events_dir, "images_deleted", "sensor-node",
                    count=deleted, free_gb=free_gb)

    def clean_events(self):
        if not os.path.isdir(self.events_dir):
            return
        cutoff = (datetime.now() - timedelta(days=self.keep_events_days)).strftime("%Y-%m-%d")
        for e in os.scandir(self.events_dir):
            if e.name.endswith(".jsonl") and e.name[:10] < cutoff:
                os.remove(e.path)
                self.log(f"deleted old event file {e.name}")


def main():
    default_config = os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json")
    parser = argparse.ArgumentParser(description="Sensor node capture program")
    parser.add_argument("--config", default=default_config, help="path to config.json")
    args = parser.parse_args()

    with open(args.config) as f:
        settings = json.load(f)

    workers = []
    for cam in settings["cameras"]:
        if not cam.get("enabled", True):
            print(f"[{cam['name']}] disabled in config")
            continue
        worker = CAMERA_TYPES[cam["type"]](cam, settings)
        worker.start()
        workers.append(worker)

    Cleaner(settings).start()
    start_stream(settings, workers)
    metrics = MetricsFile(settings)

    signal.signal(signal.SIGTERM, lambda *_: stop_event.set())
    print("Capture running. Stop with Ctrl+C.", flush=True)

    last = time.monotonic()
    try:
        while not stop_event.is_set() and any(w.is_alive() for w in workers):
            stop_event.wait(settings.get("stats_interval_s", 10))
            now = time.monotonic()
            elapsed, last = now - last, now
            parts, values = [], []
            for w in workers:
                frames, saved, errors = w.take_stats()
                state = "" if w.is_alive() else " STOPPED"
                parts.append(f"{w.cam_name}: {frames / elapsed:4.1f} fps, "
                             f"{saved} saved, {errors} err{state}")
                values.append((w.cam_name, frames > 0, frames / elapsed, saved, errors))
            metrics.write(values)
            print(f"{datetime.now():%H:%M:%S} | " + " | ".join(parts), flush=True)
    except KeyboardInterrupt:
        pass

    stop_event.set()
    for w in workers:
        w.join(timeout=5)
    metrics.write([(w.cam_name, False, 0, w.saved, w.errors) for w in workers], running=False)
    print("Capture stopped.")


if __name__ == "__main__":
    main()
