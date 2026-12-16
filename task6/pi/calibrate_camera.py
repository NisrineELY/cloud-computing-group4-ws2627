#!/usr/bin/env python3
"""
calibrate_camera.py - calibrate a camera against the pan-tilt mount using the laser.

The mount aims the laser at a grid of known directions. For every direction the camera
takes one frame with the laser off and one with it on, and finds the dot. From these
(direction -> pixel) pairs the camera model is fitted: field of view, which way the
camera looks (yaw, pitch, roll) and lens distortion.

Then a validation run aims at random NEW pixels using the fitted model and measures
where the dot really lands. That error, in degrees, is the pointing accuracy of the
whole chain (camera model + mount).

Setup: camera and mount side by side (ideally < 10 cm apart), both facing a plain wall
at least 2-3 m away. Room lights may stay on. Nobody walks through the view.

Usage:
  python calibrate_camera.py --port COM5 --camera 0 --name mxbrio1
  python calibrate_camera.py --port /dev/ttyACM0 --camera "/dev/v4l/by-path/*xhci-hcd.1-usb-*index0" --name mxbrio1
  python calibrate_camera.py --sim                  # full run without hardware

Results:
  config/camera_<name>.json                  camera model, used by aim_at_click.py and the tracker
  docs/measurements/calibration_<name>_<time>.csv / .md   raw data and summary
"""
import argparse
import csv
import datetime
import math
import pathlib
import random
import sys

import numpy as np

import camera_model as cm
from camera import Camera, SimCamera, measure_dot, pixel_error_deg
from pantilt import OutOfReach, PanTilt

ROOT = pathlib.Path(__file__).resolve().parent.parent


def grid(az0, el0, span_az, span_el, step):
    """Serpentine grid of directions around (az0, el0), elevation kept in 0..90."""
    els = np.arange(max(0.0, el0 - span_el), min(90.0, el0 + span_el) + 1e-6, step)
    azs = np.arange(az0 - span_az, az0 + span_az + 1e-6, step)
    pts = []
    for i, el in enumerate(els):
        row = azs if i % 2 == 0 else azs[::-1]
        pts += [(float(a), float(el)) for a in row]
    return pts


def check_directions(samples):
    """The fit cannot mirror an image. Catch a reversed pan or tilt direction early."""
    a = np.array(samples)
    msgs = []
    if np.ptp(a[:, 0]) > 1 and np.polyfit(a[:, 0], a[:, 2], 1)[0] < 0:
        msgs.append("Turning RIGHT moves the dot LEFT in the image. Either the camera image is "
                    "mirrored, or the firmware's PAN_DIR is wrong (set PAN_DIR = -1.0). Check with "
                    "'AIM 30 10': the laser must move to the right.")
    if np.ptp(a[:, 1]) > 1 and np.polyfit(a[:, 1], a[:, 3], 1)[0] > 0:
        msgs.append("Aiming HIGHER moves the dot DOWN in the image. Is the camera upside down? "
                    "Then pass --roll 180.")
    return msgs


def main():
    ap = argparse.ArgumentParser(description="task6 camera calibration with the laser")
    ap.add_argument("--port", help="serial port of the Pico (COM5, /dev/ttyACM0)")
    ap.add_argument("--sim", action="store_true", help="simulated mount and camera")
    ap.add_argument("--camera", default="0", help="camera index or device path/pattern")
    ap.add_argument("--name", default="mxbrio1", help="camera name (file config/camera_<name>.json)")
    ap.add_argument("--width", type=int, default=1920)
    ap.add_argument("--height", type=int, default=1080)
    ap.add_argument("--hfov", type=float, default=82.0, help="starting guess of the horizontal FOV")
    ap.add_argument("--approx-az", type=float, default=0.0, help="roughly where the camera looks")
    ap.add_argument("--approx-el", type=float, default=15.0)
    ap.add_argument("--roll", type=float, default=0.0, help="starting guess of camera roll")
    ap.add_argument("--span-az", type=float, default=30.0, help="grid half-width in azimuth")
    ap.add_argument("--span-el", type=float, default=15.0, help="grid half-height in elevation")
    ap.add_argument("--step", type=float, default=7.5, help="grid spacing in degrees")
    ap.add_argument("--validate", type=int, default=15, help="random validation points")
    ap.add_argument("--no-distortion", action="store_true", help="do not fit lens distortion")
    ap.add_argument("--seed", type=int, default=None)
    args = ap.parse_args()
    if not (args.sim or args.port):
        ap.error("give --port PORT or --sim")
    rng = random.Random(args.seed)

    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    mode = "sim" if args.sim else "hw"
    out_dir = ROOT / "docs" / "measurements"
    out_dir.mkdir(parents=True, exist_ok=True)
    base = out_dir / f"calibration_{args.name}_{mode}_{stamp}"

    with PanTilt(port=args.port, sim=args.sim) as pt:
        if args.sim:
            truth = cm.CameraModel.nominal("truth", 960, 540, 78.0, yaw=4.0, pitch=13.0, roll=1.5)
            truth.k1 = -0.06
            cam = SimCamera(pt.dev, truth, seed=args.seed or 1)
        else:
            cam = Camera(args.camera, args.width, args.height)
        w, h = cam.width, cam.height
        print(f"camera {args.name}: {w}x{h}")

        # ---- 1. grid ------------------------------------------------------- #
        pts = grid(args.approx_az, args.approx_el, args.span_az, args.span_el, args.step)
        print(f"\n[1/3] calibration grid: {len(pts)} directions")
        samples, rows = [], []
        for i, (az, el) in enumerate(pts, 1):
            r_az, r_el = pt.aim(az, el)
            dot = measure_dot(pt, cam)
            status = "ok" if dot else "not seen"
            print(f"  {i:>2}/{len(pts)}  az={r_az:6.1f} el={r_el:5.1f}  "
                  + (f"-> pixel ({dot[0]:7.1f}, {dot[1]:7.1f})" if dot else "-> dot not seen"))
            rows.append(["grid", r_az, r_el, *(dot[:2] if dot else ("", "")), status])
            if dot:
                samples.append((r_az, r_el, dot[0], dot[1]))

        if len(samples) < 8:
            print(f"\nOnly {len(samples)} dots seen, at least 8 are needed.\n"
                  "Is the camera looking at the same wall as the laser? Adjust --approx-az / "
                  "--approx-el to where the camera looks, or reduce --span-az / --span-el.")
            sys.exit(1)
        problems = check_directions(samples)
        if problems:
            print("\nSTOP: " + "\n      ".join(problems))
            sys.exit(1)

        # ---- 2. fit -------------------------------------------------------- #
        print(f"\n[2/3] fitting the camera model to {len(samples)} points")
        centre = min(samples, key=lambda s: (s[2] - w / 2) ** 2 + (s[3] - h / 2) ** 2)
        init = cm.CameraModel.nominal(args.name, w, h, args.hfov, yaw=centre[0], pitch=centre[1],
                                      roll=args.roll)
        model, err = cm.fit(samples, init, fit_k1=not args.no_distortion)
        err_deg = err / model.f * 180 / math.pi
        print(f"  field of view  {model.hfov:.1f} x {model.vfov:.1f} deg")
        print(f"  camera looks   az={model.yaw:.1f}  el={model.pitch:.1f}  roll={model.roll:.1f}")
        print(f"  distortion k1  {model.k1:+.3f}")
        print(f"  fit error      mean {err_deg.mean():.2f} deg, max {err_deg.max():.2f} deg "
              f"({err.mean():.1f} px)")

        # ---- 3. validation ------------------------------------------------- #
        print(f"\n[3/3] validation: aiming at {args.validate} new random pixels")
        az_lo, az_hi = min(s[0] for s in samples), max(s[0] for s in samples)
        el_lo, el_hi = min(s[1] for s in samples), max(s[1] for s in samples)
        val_deg, val_px, tries = [], [], 0
        while len(val_deg) + sum(1 for r in rows if r[0] == "val-miss") < args.validate and tries < 50 * args.validate:
            tries += 1
            u, v = rng.uniform(0.1 * w, 0.9 * w), rng.uniform(0.1 * h, 0.9 * h)
            az, el = model.pixel_to_azel(u, v)
            if not (az_lo <= az <= az_hi and el_lo <= el <= el_hi):
                continue                    # stay inside the calibrated area
            try:
                pt.aim(az, el, strict=True)
            except OutOfReach:
                continue
            dot = measure_dot(pt, cam)
            if not dot:
                rows.append(["val-miss", az, el, "", "", "not seen", u, v])
                print(f"  target ({u:7.1f}, {v:7.1f})  dot not seen")
                continue
            e_px = math.hypot(dot[0] - u, dot[1] - v)
            e_deg = pixel_error_deg(model, (u, v), dot[:2])
            val_px.append(e_px)
            val_deg.append(e_deg)
            rows.append(["validation", az, el, dot[0], dot[1], "ok", u, v, e_px, e_deg])
            print(f"  target ({u:7.1f}, {v:7.1f})  hit ({dot[0]:7.1f}, {dot[1]:7.1f})  "
                  f"error {e_deg:.2f} deg")
        pt.park()

    # ---- results ----------------------------------------------------------- #
    vd = np.array(val_deg) if val_deg else np.array([np.nan])
    model.info = {
        "calibrated": stamp, "mode": mode, "grid_points": len(pts), "points_used": len(samples),
        "fit_error_deg_mean": round(float(err_deg.mean()), 3),
        "fit_error_deg_max": round(float(err_deg.max()), 3),
        "validation_points": len(val_deg),
        "validation_error_deg_mean": round(float(np.nanmean(vd)), 3),
        "validation_error_deg_p95": round(float(np.nanpercentile(vd, 95)), 3),
        "validation_error_deg_max": round(float(np.nanmax(vd)), 3),
    }
    cfg = ROOT / "config" / f"camera_{args.name}{'_sim' if args.sim else ''}.json"
    model.save(cfg)

    with open(base.with_suffix(".csv"), "w", newline="") as fh:
        wr = csv.writer(fh)
        wr.writerow(["phase", "az_deg", "el_deg", "dot_u", "dot_v", "status",
                     "target_u", "target_v", "error_px", "error_deg"])
        wr.writerows(rows)
    i = model.info
    base.with_suffix(".md").write_text(f"""# Camera calibration: {args.name} ({mode}, {stamp})

| | |
|---|---|
| Image size | {w} x {h} |
| Grid points / dots seen | {len(pts)} / {len(samples)} |
| Field of view (h x v) | {model.hfov:.1f} x {model.vfov:.1f} deg |
| Camera direction | az {model.yaw:.1f}, el {model.pitch:.1f}, roll {model.roll:.1f} deg |
| Lens distortion k1 | {model.k1:+.3f} |
| Fit error (mean / max) | {i['fit_error_deg_mean']:.2f} / {i['fit_error_deg_max']:.2f} deg |
| **Validation error (mean / 95 % / max)** | **{i['validation_error_deg_mean']:.2f} / {i['validation_error_deg_p95']:.2f} / {i['validation_error_deg_max']:.2f} deg** ({len(val_deg)} points) |

Validation = the mount aimed at new pixels using the fitted model; the error is the angle
between the target pixel and where the laser dot really landed (camera model + mount
together). Raw data: `{base.with_suffix('.csv').name}`. Model: `config/{cfg.name}`.
""")
    print(f"\nPOINTING ACCURACY: mean {i['validation_error_deg_mean']:.2f} deg, "
          f"95 % below {i['validation_error_deg_p95']:.2f} deg, max {i['validation_error_deg_max']:.2f} deg")
    print(f"Saved {cfg.relative_to(ROOT)}\n      {base.with_suffix('.csv').relative_to(ROOT)}\n"
          f"      {base.with_suffix('.md').relative_to(ROOT)}")
    if args.sim:
        t = truth
        print(f"\n(sim) true camera: hfov {t.hfov:.1f}, az {t.yaw:.1f}, el {t.pitch:.1f}, "
              f"roll {t.roll:.1f}, k1 {t.k1:+.3f}")


if __name__ == "__main__":
    main()
