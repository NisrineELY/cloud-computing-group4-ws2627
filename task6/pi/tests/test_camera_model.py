"""Unit tests for the camera model and laser-dot detection. Run from task6/pi:
    python -m unittest discover tests
"""
import math
import random
import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import camera_model as cm                                  # noqa: E402
from calibrate_camera import check_directions, grid        # noqa: E402
from camera import find_laser_dot                          # noqa: E402


class TestCameraModel(unittest.TestCase):
    def setUp(self):
        self.m = cm.CameraModel.nominal("t", 1920, 1080, 82.0, yaw=10, pitch=20, roll=2)
        self.m.k1 = -0.05

    def test_centre_pixel_is_optical_axis(self):
        m = cm.CameraModel.nominal("t", 1920, 1080, 82.0, yaw=10, pitch=20)
        az, el = m.pixel_to_azel(960, 540)
        self.assertAlmostEqual(az, 10, places=6)
        self.assertAlmostEqual(el, 20, places=6)

    def test_pixel_azel_round_trip(self):
        for u, v in [(0, 0), (1919, 1079), (300, 800), (1500, 200), (960, 540)]:
            az, el = self.m.pixel_to_azel(u, v)
            uu, vv = self.m.azel_to_pixel(az, el)
            self.assertAlmostEqual(uu, u, delta=0.01)
            self.assertAlmostEqual(vv, v, delta=0.01)

    def test_right_and_up(self):
        m = cm.CameraModel.nominal("t", 1920, 1080, 82.0)
        self.assertGreater(m.pixel_to_azel(1500, 540)[0], 0)   # right in image = positive az
        self.assertGreater(m.pixel_to_azel(960, 100)[1], 0)    # top of image = positive el

    def test_hfov(self):
        self.assertAlmostEqual(cm.CameraModel.nominal("t", 1920, 1080, 82.0).hfov, 82.0, places=6)

    def test_behind_camera(self):
        self.assertIsNone(self.m.azel_to_pixel(self.m.yaw + 180, 0))

    def test_parallax_correction(self):
        m = cm.CameraModel.nominal("t", 1920, 1080, 82.0)
        m.mount_offset_m = [0.10, 0.0, 0.0]          # mount 10 cm right of the camera
        az_far, _ = m.pixel_to_azel(960, 540)
        az_near, _ = m.pixel_to_azel(960, 540, distance_m=2.0)
        self.assertAlmostEqual(az_far, 0.0, places=6)
        self.assertAlmostEqual(az_near, -math.degrees(math.atan2(0.10, 2.0)), places=4)

    def test_fit_recovers_truth(self):
        rnd = random.Random(0)
        samples = []
        for az, el in grid(10, 20, 30, 15, 7.5):
            uv = self.m.azel_to_pixel(az, el)
            if self.m.in_image(uv):
                samples.append((az, el, uv[0] + rnd.gauss(0, 0.3), uv[1] + rnd.gauss(0, 0.3)))
        init = cm.CameraModel.nominal("fit", 1920, 1080, 70.0, yaw=5, pitch=15)
        fitted, err = cm.fit(samples, init)
        self.assertAlmostEqual(fitted.hfov, 82.0, delta=0.3)
        self.assertAlmostEqual(fitted.yaw, 10, delta=0.1)
        self.assertAlmostEqual(fitted.pitch, 20, delta=0.1)
        self.assertAlmostEqual(fitted.roll, 2, delta=0.1)
        self.assertAlmostEqual(fitted.k1, -0.05, delta=0.01)
        self.assertLess(err.mean(), 1.0)

    def test_far_off_axis_is_not_visible(self):
        # with barrel distortion, a direction 70 deg off-axis must not fold back into the image
        for off in (50, 70, 85):
            self.assertFalse(self.m.in_image(self.m.azel_to_pixel(self.m.yaw + off, self.m.pitch)))

    def test_save_load(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "c.json"
            self.m.save(p)
            m2 = cm.CameraModel.load(p)
        self.assertEqual(m2.pixel_to_azel(100, 100), self.m.pixel_to_azel(100, 100))


class TestChecks(unittest.TestCase):
    def test_direction_ok(self):
        s = [(az, el, 960 + 20 * az, 540 - 20 * el) for az in (-10, 0, 10) for el in (5, 15)]
        self.assertEqual(check_directions(s), [])

    def test_mirrored_pan_detected(self):
        s = [(az, el, 960 - 20 * az, 540 - 20 * el) for az in (-10, 0, 10) for el in (5, 15)]
        self.assertTrue(any("PAN_DIR" in m for m in check_directions(s)))

    def test_upside_down_detected(self):
        s = [(az, el, 960 + 20 * az, 540 + 20 * el) for az in (-10, 0, 10) for el in (5, 15)]
        self.assertTrue(any("upside down" in m for m in check_directions(s)))

    def test_grid_keeps_elevation_valid(self):
        pts = grid(0, 5, 10, 20, 5)
        self.assertTrue(all(0 <= el <= 90 for _, el in pts))


class TestLaserDot(unittest.TestCase):
    def _frames(self):
        import cv2
        rng = np.random.default_rng(0)
        off = rng.integers(80, 180, (540, 960, 3), dtype=np.uint8)
        on = off.copy()
        cv2.circle(on, (700, 120), 4, (60, 60, 255), -1)
        return off, on

    def test_finds_dot(self):
        off, on = self._frames()
        u, v, _ = find_laser_dot(off, on)
        self.assertAlmostEqual(u, 700, delta=1.0)
        self.assertAlmostEqual(v, 120, delta=1.0)

    def test_no_dot(self):
        off, _ = self._frames()
        self.assertIsNone(find_laser_dot(off, off.copy()))

    def test_lighting_change_is_rejected(self):
        off, _ = self._frames()
        brighter = np.clip(off.astype(int) + 60, 0, 255).astype(np.uint8)
        self.assertIsNone(find_laser_dot(off, brighter))


if __name__ == "__main__":
    unittest.main()
