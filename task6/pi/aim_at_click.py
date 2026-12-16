#!/usr/bin/env python3
"""
aim_at_click.py - click on the live camera image, the laser points there.

Needs a calibrated camera (calibrate_camera.py creates config/camera_<name>.json).
This is the core step of Task 6 in its simplest form: an image position becomes a
mount direction. Later the click is replaced by Task 2's detections.

Usage:
  python aim_at_click.py --port COM5 --camera 0 --name mxbrio1
  python aim_at_click.py --port COM5 --camera 0 --name mxbrio1 --distance 3.0
      (--distance: target distance in metres, corrects the camera-mount offset for close
       targets such as a wall; leave it out for far targets)

Keys in the window:
  left click  aim there (laser on if laser mode is on)
  l           laser mode on/off
  m           measure: find the laser dot and show the error to the last target
  p           park      r  relax servos      q / Esc  quit (parks)
"""
import argparse
import pathlib

import cv2

import camera_model as cm
from camera import Camera, SimCamera, measure_dot, pixel_error_deg
from pantilt import OutOfReach, PanTilt

ROOT = pathlib.Path(__file__).resolve().parent.parent
VIEW_WIDTH = 1280                            # window width; clicks are scaled back


def aim_at_pixel(pt, model, u, v, distance_m=None):
    """Point the mount at what pixel (u, v) shows. Returns (az, el) or raises OutOfReach."""
    az, el = model.pixel_to_azel(u, v, distance_m)
    if el < 0:
        raise OutOfReach(f"below the horizon (el={el:.1f}): the mount only points up to horizontal")
    return pt.aim(az, el, strict=True)


def main():
    ap = argparse.ArgumentParser(description="task6 click-to-aim")
    ap.add_argument("--port")
    ap.add_argument("--sim", action="store_true")
    ap.add_argument("--camera", default="0")
    ap.add_argument("--name", default="mxbrio1")
    ap.add_argument("--width", type=int, default=1920)
    ap.add_argument("--height", type=int, default=1080)
    ap.add_argument("--distance", type=float, default=None, help="target distance in metres")
    args = ap.parse_args()
    if not (args.sim or args.port):
        ap.error("give --port PORT or --sim")

    cfg = ROOT / "config" / f"camera_{args.name}{'_sim' if args.sim else ''}.json"
    if not cfg.exists():
        raise SystemExit(f"{cfg} not found: run calibrate_camera.py first")
    model = cm.CameraModel.load(cfg)

    state = {"target": None, "msg": "click to aim", "laser": False, "err": None, "dot": None}

    with PanTilt(port=args.port, sim=args.sim) as pt:
        cam = SimCamera(pt.dev, model) if args.sim else Camera(args.camera, args.width, args.height)
        if (cam.width, cam.height) != (model.width, model.height):
            raise SystemExit(f"camera delivers {cam.width}x{cam.height}, calibration is "
                             f"{model.width}x{model.height}: use the same resolution")
        scale = VIEW_WIDTH / cam.width

        def on_mouse(event, x, y, *_):
            if event != cv2.EVENT_LBUTTONDOWN:
                return
            u, v = x / scale, y / scale
            state["target"], state["dot"], state["err"] = (u, v), None, None
            try:
                az, el = aim_at_pixel(pt, model, u, v, args.distance)
                pt.laser(state["laser"])
                state["msg"] = f"aimed at az={az:.1f} el={el:.1f}"
            except OutOfReach as e:
                state["msg"] = f"out of reach: {e}"

        win = "task6 aim at click"
        cv2.namedWindow(win)
        cv2.setMouseCallback(win, on_mouse)
        while True:
            frame = cam.fresh(flush=1)
            view = cv2.resize(frame, None, fx=scale, fy=scale)
            h, w = view.shape[:2]
            cv2.drawMarker(view, (w // 2, h // 2), (200, 200, 200), cv2.MARKER_CROSS, 20, 1)
            if state["target"]:
                tu, tv = (int(c * scale) for c in state["target"])
                cv2.drawMarker(view, (tu, tv), (0, 255, 0), cv2.MARKER_TILTED_CROSS, 24, 2)
            if state["dot"]:
                du, dv = (int(c * scale) for c in state["dot"])
                cv2.circle(view, (du, dv), 12, (0, 255, 255), 2)
            text = state["msg"] + (f" | error {state['err']:.2f} deg" if state["err"] is not None else "")
            text += f" | laser {'ON' if state['laser'] else 'off'} (l)"
            cv2.rectangle(view, (0, 0), (w, 40), (30, 30, 30), -1)
            cv2.putText(view, text, (10, 27), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 1, cv2.LINE_AA)
            cv2.imshow(win, view)

            key = cv2.waitKey(30) & 0xFF
            if key in (ord("q"), 27):
                break
            if key == ord("l"):
                state["laser"] = not state["laser"]
                pt.laser(state["laser"] and state["target"] is not None)
            elif key == ord("p"):
                pt.park(); state.update(target=None, dot=None, err=None, msg="parked")
            elif key == ord("r"):
                pt.relax(); state.update(target=None, dot=None, err=None, msg="relaxed")
            elif key == ord("m") and state["target"]:
                dot = measure_dot(pt, cam)
                pt.laser(state["laser"])
                if dot:
                    state["dot"] = dot[:2]
                    state["err"] = pixel_error_deg(model, state["target"], dot[:2])
                else:
                    state["msg"] = "dot not found"
        cv2.destroyAllWindows()
        cam.release()


if __name__ == "__main__":
    main()
