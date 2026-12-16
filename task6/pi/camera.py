#!/usr/bin/env python3
"""
camera.py - open a webcam (or a simulated one) and find the laser dot in its image.

Laser dot detection compares two frames: laser OFF and laser ON. Everything that is
the same in both (room, lamps, windows) cancels out, so the dot is found reliably
even in a bright room. Keep people and objects still while measuring.
"""
import glob
import os
import time

import cv2
import numpy as np


# --------------------------------------------------------------------------- #
class Camera:
    """Thin wrapper around cv2.VideoCapture that always returns a fresh frame."""

    def __init__(self, device=0, width=1920, height=1080):
        if isinstance(device, str) and device.isdigit():
            device = int(device)
        if isinstance(device, str) and any(c in device for c in "*?["):
            matches = sorted(glob.glob(device))          # Task 1 by-path patterns
            if not matches:
                raise RuntimeError(f"no camera matches {device}")
            device = os.path.realpath(matches[0])
        backend = cv2.CAP_DSHOW if (os.name == "nt" and isinstance(device, int)) else cv2.CAP_ANY
        self.cap = cv2.VideoCapture(device, backend)
        if not self.cap.isOpened():
            raise RuntimeError(f"cannot open camera {device!r} (busy? Task 1's capture "
                               "service holds the webcams while it runs)")
        # MJPG is needed for 1080p over USB 2.0 (MX Brio on the Pi 5)
        self.cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
        self.cap.set(cv2.CAP_PROP_FRAME_WIDTH, width)
        self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, height)
        self.cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        ok, frame = self.read()
        if not ok:
            raise RuntimeError("camera opened but delivers no frames")
        self.height, self.width = frame.shape[:2]

    def read(self):
        return self.cap.read()

    def fresh(self, flush=4):
        """Drop buffered frames so the image shows the scene as it is now."""
        for _ in range(flush):
            self.cap.grab()
        ok, frame = self.cap.read()
        if not ok:
            raise RuntimeError("camera stopped delivering frames")
        return frame

    def release(self):
        self.cap.release()


# --------------------------------------------------------------------------- #
class SimCamera:
    """Renders what a camera with a known (hidden) model would see of the laser dot.
    Used to test calibration end to end without hardware."""

    def __init__(self, sim_device, truth, pointing_noise_deg=0.15, seed=1):
        self.dev = sim_device               # pantilt.SimDevice: has pan, tilt, laser
        self.truth = truth                  # camera_model.CameraModel (the "real" camera)
        self.width, self.height = truth.width, truth.height
        self.rng = np.random.default_rng(seed)
        self.noise = pointing_noise_deg
        self._err = {}                      # repeatable servo error per pose
        bg = self.rng.integers(60, 200, (self.height // 8, self.width // 8, 3), dtype=np.uint8)
        self.background = cv2.resize(bg, (self.width, self.height), interpolation=cv2.INTER_CUBIC)

    def _laser_azel(self):
        d = self.dev
        az = (d.pan - d.PAN_AHEAD) / d.PAN_DIR
        el = (d.tilt - d.TILT_HORIZON) / (d.TILT_ZENITH - d.TILT_HORIZON) * 90
        key = (round(d.pan, 1), round(d.tilt, 1))
        if key not in self._err:
            self._err[key] = self.rng.normal(0, self.noise, 2)
        return az + self._err[key][0], el + self._err[key][1]

    def fresh(self, flush=0):
        frame = self.background.copy()
        noise = self.rng.normal(0, 2, frame.shape).astype(np.int16)
        frame = np.clip(frame.astype(np.int16) + noise, 0, 255).astype(np.uint8)
        if self.dev.laser:
            uv = self.truth.azel_to_pixel(*self._laser_azel())
            if self.truth.in_image(uv):
                c = (int(round(uv[0])), int(round(uv[1])))
                cv2.circle(frame, c, 6, (40, 40, 255), -1, cv2.LINE_AA)    # red halo
                cv2.circle(frame, c, 3, (230, 230, 255), -1, cv2.LINE_AA)  # bright core
        return frame

    def read(self):
        return True, self.fresh()

    def release(self):
        pass


# --------------------------------------------------------------------------- #
def find_laser_dot(frame_off, frame_on, min_peak=35, max_area_frac=0.002):
    """Return (u, v, strength) of the laser dot, or None.
    Uses the brightness increase between the laser-off and laser-on frames,
    weighted towards red."""
    diff = cv2.subtract(frame_on, frame_off)                 # only what got brighter
    b, g, r = cv2.split(diff)
    score = cv2.addWeighted(r, 0.6, cv2.max(g, b), 0.4, 0)
    score = cv2.GaussianBlur(score, (5, 5), 0)
    _, peak, _, loc = cv2.minMaxLoc(score)
    if peak < min_peak:
        return None
    _, mask = cv2.threshold(score, peak * 0.5, 255, cv2.THRESH_BINARY)
    n, labels, stats, _ = cv2.connectedComponentsWithStats(mask)
    lab = labels[loc[1], loc[0]]
    area = stats[lab, cv2.CC_STAT_AREA]
    if area > max_area_frac * score.size:
        return None                         # a large change: lighting or movement, not a dot
    blob = np.where(labels == lab, score, 0).astype(np.float64)
    m = cv2.moments(blob)
    if m["m00"] == 0:
        return None
    return m["m10"] / m["m00"], m["m01"] / m["m00"], float(peak)


def measure_dot(pantilt, cam, on_settle=0.15):
    """Laser off -> frame, laser on -> frame, laser off. Returns find_laser_dot()."""
    pantilt.laser(False)
    off = cam.fresh()
    pantilt.laser(True)
    if not pantilt.is_sim:
        time.sleep(on_settle)
    on = cam.fresh()
    pantilt.laser(False)
    return find_laser_dot(off, on)


def pixel_error_deg(model, uv_a, uv_b):
    """Angular distance between two pixels as seen by the camera."""
    from camera_model import angle_between
    return angle_between(model.pixel_to_vec(*uv_a), model.pixel_to_vec(*uv_b))
