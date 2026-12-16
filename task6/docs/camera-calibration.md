# task6 – Camera calibration with the laser

To point at something a camera sees, Task 6 must convert an **image position (pixel)** into a
**mount direction (azimuth, elevation)**. This needs to know the camera's field of view, which
way it looks, and its lens distortion. Instead of measuring these by hand, the mount measures
them itself with the laser.

## Idea

1. The mount aims the laser at a grid of known directions (default 45 points, 7.5° apart).
2. For each direction the camera takes one frame with the laser **off** and one with it **on**.
   The difference between the two shows only the laser dot, so room light does not matter.
3. This gives pairs *direction → pixel*. A camera model is fitted to them
   (Levenberg–Marquardt least squares).
4. **Validation:** the mount then aims at *new random pixels* using only the fitted model,
   and the camera measures where the dot really lands. The difference is the
   **pointing accuracy of the whole chain** (camera model + mount), in degrees.

## Camera model

Pinhole camera with one radial distortion term:

| Parameter | Meaning |
|---|---|
| `f` | focal length in pixels; gives the field of view (`hfov = 2·atan(width / 2f)`) |
| `yaw`, `pitch` | direction of the camera's optical axis in mount coordinates |
| `roll` | rotation of the image around the optical axis |
| `k1` | radial lens distortion (negative = barrel, typical for wide webcams) |
| `mount_offset_m` | position of the mount relative to the camera (metres), for parallax |

Mount coordinates, the same as the firmware's `AIM` command: azimuth 0 = straight ahead,
positive = right; elevation 0 = horizontal, 90 = straight up.

Code: `pi/camera_model.py` (model and fit), `pi/camera.py` (webcam access, laser dot detection),
unit tests in `pi/tests/`.

## Procedure

**Setup**
- Camera and mount side by side, **as close together as possible** (< 10 cm), both facing a
  plain wall **at least 2–3 m away**. Measure and note the distance.
- Lock the camera's field-of-view setting (the MX Brio's FOV is adjustable). The calibration
  is only valid for the setting and resolution it was made with.
- Stop Task 1's capture service while calibrating; it holds the webcams:
  `sudo systemctl stop sensor-node` (start it again afterwards).
- Nobody walks through the picture during the run (about 1–2 minutes).

**Run**
```bash
python pi/calibrate_camera.py --port COM5 --camera 0 --name mxbrio1
# on the Pi 5, with Task 1's stable device path:
python pi/calibrate_camera.py --port /dev/ttyACM0 \
    --camera "/dev/v4l/by-path/*xhci-hcd.1-usb-*index0" --name mxbrio1
```
If the camera does not look straight ahead, tell the script roughly where it looks:
`--approx-az 20 --approx-el 10`. If many dots are "not seen", reduce `--span-az` / `--span-el`.

**Results**
- `config/camera_<name>.json`: the camera model (used by `aim_at_click.py` and later the tracker)
- `docs/measurements/calibration_<name>_hw_<time>.csv`: all raw points
- `docs/measurements/calibration_<name>_hw_<time>.md`: summary table for the documentation

**Try it:** `python pi/aim_at_click.py --port COM5 --camera 0 --name mxbrio1 --distance 3`,
then click anywhere in the picture.

## Checks built in

- Fewer than 8 dots seen: stops and explains how to adjust the grid.
- Dot moves left when the mount turns right: stops, because the firmware's `PAN_DIR` or the
  camera image is mirrored.
- Dot moves down when the mount aims higher: stops, because the camera is upside down
  (`--roll 180`).
- Large brightness changes between the two frames (lights, people) are rejected, not
  taken as a dot.

## Simulation results (no hardware)

`python pi/calibrate_camera.py --sim` runs everything against a simulated camera with known
parameters and 0.15° random servo error:

| | True | Fitted |
|---|---|---|
| Horizontal FOV | 78.0° | 78.2° |
| Camera direction (az / el / roll) | 4.0° / 13.0° / 1.5° | 4.0° / 12.9° / 1.5° |
| Distortion k1 | −0.060 | −0.052 |
| Validation error (mean / max) | – | 0.20° / 0.34° |

The method recovers the camera correctly; the remaining error is the simulated servo error.

## Limitations

- **Parallax:** the laser starts at the mount, the camera sees from its own position. On a wall
  at distance D, an offset d between them causes an error of about atan(d / D)
  (5 cm at 3 m ≈ 1°). Keep them close together. For aiming at close targets, set
  `mount_offset_m` in the JSON and pass `--distance`. For drones (far away) it does not matter.
- The model is only validated inside the calibrated grid; near the image corners the error
  grows (lens distortion is modelled with one term only).
- Servo resolution and backlash of the micro servos (about 0.1–0.5°) limit what any
  calibration can achieve.
