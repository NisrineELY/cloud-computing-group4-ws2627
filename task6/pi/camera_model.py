#!/usr/bin/env python3
"""
camera_model.py - convert between camera pixels and pan-tilt directions (az, el).

Coordinate frame ("mount frame"), shared with the firmware's AIM command:
  az = azimuth in degrees, 0 = straight ahead, positive = right
  el = elevation in degrees, 0 = horizontal, 90 = straight up
  as a vector: x = right, y = up, z = ahead

Camera: pinhole model with one radial distortion term (k1).
  - f       focal length in pixels (from the horizontal field of view)
  - cx, cy  image centre in pixels
  - yaw     azimuth of the optical axis (deg, + = camera looks right)
  - pitch   elevation of the optical axis (deg, + = camera looks up)
  - roll    rotation of the image around the optical axis (deg)
  - k1      radial distortion (negative = barrel, typical for wide webcams)

The camera sits at the origin. `mount_offset_m` is the position of the pan-tilt
mount relative to the camera (metres, x right, y up, z ahead). It only matters for
close targets (parallax): give a distance to pixel_to_azel() to correct for it.
"""
import json
import math
import pathlib
from dataclasses import asdict, dataclass, field

import numpy as np


def azel_to_vec(az, el):
    az, el = math.radians(az), math.radians(el)
    return np.array([math.cos(el) * math.sin(az), math.sin(el), math.cos(el) * math.cos(az)])


def vec_to_azel(v):
    x, y, z = v
    return math.degrees(math.atan2(x, z)), math.degrees(math.atan2(y, math.hypot(x, z)))


def angle_between(v1, v2):
    """Angle in degrees between two direction vectors."""
    c = float(np.dot(v1, v2) / (np.linalg.norm(v1) * np.linalg.norm(v2)))
    return math.degrees(math.acos(max(-1.0, min(1.0, c))))


def _rotation(yaw, pitch, roll):
    """Camera-to-mount rotation: roll about the optical axis, then pitch up, then yaw right."""
    y, p, r = (math.radians(a) for a in (yaw, pitch, roll))
    ry = np.array([[math.cos(y), 0, math.sin(y)], [0, 1, 0], [-math.sin(y), 0, math.cos(y)]])
    rx = np.array([[1, 0, 0], [0, math.cos(p), math.sin(p)], [0, -math.sin(p), math.cos(p)]])
    rz = np.array([[math.cos(r), -math.sin(r), 0], [math.sin(r), math.cos(r), 0], [0, 0, 1]])
    return ry @ rx @ rz


@dataclass
class CameraModel:
    name: str
    width: int
    height: int
    f: float
    cx: float
    cy: float
    yaw: float = 0.0
    pitch: float = 0.0
    roll: float = 0.0
    k1: float = 0.0
    mount_offset_m: list = field(default_factory=lambda: [0.0, 0.0, 0.0])
    info: dict = field(default_factory=dict)        # calibration results, free-form

    # -- construction ------------------------------------------------------ #
    @classmethod
    def nominal(cls, name, width, height, hfov_deg, yaw=0.0, pitch=0.0, roll=0.0):
        f = (width / 2) / math.tan(math.radians(hfov_deg) / 2)
        return cls(name, width, height, f, width / 2, height / 2, yaw, pitch, roll)

    @property
    def hfov(self):
        return math.degrees(2 * math.atan((self.width / 2) / self.f))

    @property
    def vfov(self):
        return math.degrees(2 * math.atan((self.height / 2) / self.f))

    def _R(self):
        return _rotation(self.yaw, self.pitch, self.roll)

    # -- distortion -------------------------------------------------------- #
    def _distort(self, x, y):
        s = 1 + self.k1 * (x * x + y * y)
        return x * s, y * s

    def _undistort(self, xd, yd):
        x, y = xd, yd
        for _ in range(20):                 # fixed-point iteration, converges for small k1
            s = 1 + self.k1 * (x * x + y * y)
            x, y = xd / s, yd / s
        return x, y

    # -- projections ------------------------------------------------------- #
    def pixel_to_vec(self, u, v):
        """Unit direction (mount frame) of the ray through pixel (u, v)."""
        x, y = self._undistort((u - self.cx) / self.f, -(v - self.cy) / self.f)
        d = self._R() @ np.array([x, y, 1.0])
        return d / np.linalg.norm(d)

    def pixel_to_azel(self, u, v, distance_m=None):
        """Direction the MOUNT must point to hit what pixel (u, v) shows.
        Without a distance the target is treated as far away (no parallax)."""
        d = self.pixel_to_vec(u, v)
        if distance_m:
            d = d * distance_m - np.asarray(self.mount_offset_m, dtype=float)
        return vec_to_azel(d)

    def vec_to_pixel(self, d):
        c = self._R().T @ np.asarray(d, dtype=float)
        if c[2] <= 1e-6:
            return None                     # behind the camera
        x, y = c[0] / c[2], c[1] / c[2]
        # The distortion polynomial is only valid while it grows with the radius
        # (1 + 3 k1 r^2 > 0). Beyond that it folds back and would map directions far
        # outside the view into the image, so treat those as not visible.
        if self.k1 < 0 and (x * x + y * y) > 0.9 / (-3 * self.k1):
            return None
        x, y = self._distort(x, y)
        return self.cx + self.f * x, self.cy - self.f * y

    def azel_to_pixel(self, az, el):
        """Pixel where a far-away object in direction (az, el) appears, or None."""
        return self.vec_to_pixel(azel_to_vec(az, el))

    def in_image(self, uv, margin=0):
        return uv is not None and margin <= uv[0] < self.width - margin and margin <= uv[1] < self.height - margin

    # -- persistence ------------------------------------------------------- #
    def save(self, path):
        path = pathlib.Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(asdict(self), indent=2) + "\n")

    @classmethod
    def load(cls, path):
        return cls(**json.loads(pathlib.Path(path).read_text()))


# --------------------------------------------------------------------------- #
# Calibration fit: find f, yaw, pitch, roll (and k1) from (az, el) -> pixel pairs
# --------------------------------------------------------------------------- #
PARAMS = ("f", "yaw", "pitch", "roll", "k1")
STEPS = {"f": 0.5, "yaw": 0.01, "pitch": 0.01, "roll": 0.01, "k1": 1e-4}


def _residuals(model, samples):
    r = []
    for az, el, u, v in samples:
        uv = model.azel_to_pixel(az, el)
        if uv is None:
            r += [1e4, 1e4]
        else:
            r += [uv[0] - u, uv[1] - v]
    return np.array(r)


def fit(samples, init, fit_k1=True, iterations=200):
    """Levenberg-Marquardt fit. samples: list of (az, el, u, v). init: CameraModel.
    Returns (model, per-sample pixel errors)."""
    names = [p for p in PARAMS if fit_k1 or p != "k1"]
    m = CameraModel(**asdict(init))
    r = _residuals(m, samples)
    cost, lam = float(r @ r), 1e-3
    for _ in range(iterations):
        J = np.empty((len(r), len(names)))
        for j, n in enumerate(names):
            h, base = STEPS[n], getattr(m, n)
            setattr(m, n, base + h); rp = _residuals(m, samples)
            setattr(m, n, base - h); rm = _residuals(m, samples)
            setattr(m, n, base)
            J[:, j] = (rp - rm) / (2 * h)
        A, g = J.T @ J, J.T @ r
        improved = False
        for _ in range(10):
            try:
                delta = np.linalg.solve(A + lam * np.diag(np.diag(A) + 1e-12), -g)
            except np.linalg.LinAlgError:
                lam *= 10
                continue
            trial = CameraModel(**asdict(m))
            for n, dlt in zip(names, delta):
                setattr(trial, n, getattr(trial, n) + float(dlt))
            rt = _residuals(trial, samples)
            ct = float(rt @ rt)
            if ct < cost:
                m, r, lam, improved = trial, rt, max(lam / 3, 1e-9), True
                rel = (cost - ct) / max(cost, 1e-12)
                cost = ct
                break
            lam *= 10
        if not improved or rel < 1e-10:
            break
    m.roll = (m.roll + 180) % 360 - 180
    err = np.hypot(r[0::2], r[1::2])
    return m, err
