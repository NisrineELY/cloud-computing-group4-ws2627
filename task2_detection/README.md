# Task 2 – Detection code

Code for drone detection on the sensor node. Documentation and results:
[`docs/task2/README.md`](../docs/task2/README.md).

| File | Purpose |
|---|---|
| `detector.py` | `DroneDetector` class: motion detection → 640×640 window → YOLO → confirmation → event to the backend. Used by the sensor node (Task 1) and by `drone_pipeline.py` |
| `drone_pipeline.py` | Standalone run on a video file or one webcam (tests, false-alarm measurement) |
| `capture_detection.patch` | Change for `sensor-node/capture.py` (Task 1) that runs the detector inside the capture program |
| `record_video.py` | Records training videos with a project webcam (for the own dataset) |

**Not in Git:** the model (`v2_best.pt`, Google Drive `drone_runs/v2-antiuav/weights/best.pt`),
videos, recordings and the API key.

## Integration with the sensor node (Task 1)

Only one program can open a camera. The capture program of Task 1
(`sensor-node/capture.py`, systemd service `sensor-node`) owns all cameras, so the
detection runs **inside** it (team decision, option B):

```
capture.py (Task 1)                         detector.py (Task 2)
  camera thread mxbrio1 ── frame every 0.2 s ──► DroneDetector("mxbrio1") ─┐
  camera thread mxbrio2 ── frame every 0.2 s ──► DroneDetector("mxbrio2") ─┼─► POST /events
  (saves 1 image/s as before)                    one shared YOLO model      ┘   + events/*.jsonl
```

- `submit(frame)` only stores the newest frame; the detector works in its own
  thread, so capture and image saving are not slowed down. If YOLO is slower
  than 5 fps, older frames are skipped.
- One detector per camera (own background model, tracking and cooldown),
  `camera_id` = camera name from `config.json`.
- Detection events are also written to the Task 1 event log (`type: "detection"`,
  with `bbox`) and to `<events_dir>/detections.csv`.
- Without a `detection` section in `config.json` capture works exactly as before.

Steps (with Nisrine, it is her file):

```bash
git apply task2_detection/capture_detection.patch   # changes sensor-node/capture.py
```

Add to `sensor-node/config.json`:

```json
"detection": {
  "enabled": true,
  "cameras": ["mxbrio1", "mxbrio2"],
  "detect_fps": 5,
  "model": "v2_best.pt",
  "task2_dir": "../task2_detection",
  "api_url": "http://100.113.207.91:8000/events",
  "send": true
}
```

The service needs `ultralytics` and `requests`, and the API key as an
environment variable (never in Git), e.g. in the systemd unit:

```
Environment=DRONE_API_KEY=<api key from Task 3>
```

## Run on the Raspberry Pi 5

### 1. Copy the files to the Pi

Put `drone_pipeline.py`, `record_video.py` and `v2_best.pt` into one folder on the
Pi, e.g. `~/task2`. Over Tailscale or the local network, for example:

```bash
scp drone_pipeline.py record_video.py v2_best.pt <user>@<pi5-address>:~/task2/
```

A USB stick works as well.

### 2. Install the Python packages

```bash
cd ~/task2
python3 -m venv ~/drone-env
source ~/drone-env/bin/activate
pip install ultralytics requests
```

This installs PyTorch and OpenCV for ARM64 and takes a while.

### 3. Check the network and the camera

```bash
tailscale status                                   # Pi must be in the team's Tailscale network
curl http://100.113.207.91:8000/health             # → {"status":"running"}
sudo apt install -y v4l-utils
v4l2-ctl --list-devices                            # find the MX Brio
ls /dev/v4l/by-path/                               # fixed USB paths (same as Task 1)
```

`--source` takes a camera index (`0`) or a device path. On the Pi use the same
paths as Task 1, they do not change after a reboot:
mxbrio1 = `/dev/v4l/by-path/*xhci-hcd.1-usb-*index0`,
mxbrio2 = `/dev/v4l/by-path/*xhci-hcd.0-usb-*index0`.

**Stop the capture service first**, otherwise the camera is busy:
`sudo systemctl stop sensor-node` (start again with `sudo systemctl start sensor-node`).

### 4. Run the pipeline

```bash
source ~/drone-env/bin/activate
cd ~/task2

# a) test video, no backend (checks that everything is installed, shows FPS)
python drone_pipeline.py --source test_drone.mp4 --no-send

# b) webcam mxbrio1, no backend
python drone_pipeline.py --source "/dev/v4l/by-path/*xhci-hcd.1-usb-*index0" --camera-id mxbrio1 --no-send

# c) webcam mxbrio2, with backend
export DRONE_API_KEY="<api key from Task 3>"
python drone_pipeline.py --source "/dev/v4l/by-path/*xhci-hcd.0-usb-*index0" --camera-id mxbrio2
```

Stop with **Ctrl+C**. The summary shows frames, FPS, events and events per hour.
Every event is also written to `events_log.csv`.

Camera options: `--width 1920 --height 1080 --fps 30 --focus 0` (default, same as
Task 1: MJPG, fixed focus at infinity, autofocus off; `--focus -1` keeps autofocus).

## Record training videos

```bash
python record_video.py --name sky_clear_01 --minutes 3
```

Videos are saved in `recordings/`. Upload them to Roboflow (1 frame per second),
label birds, airplanes and drones, and leave empty sky without boxes.

Suggested recordings (2–5 minutes each):

| Name | Content |
|---|---|
| `sky_clear_*` | empty blue sky |
| `sky_cloudy_*` | clouds, moving clouds |
| `birds_*` | birds in the sky |
| `planes_*` | airplanes (Frankfurt airport traffic) |
| `edges_*` | trees, roofs, antennas at the image edge |
| `evening_*`, `backlight_*` | evening light, against the sun |

## Measure false alarms per observation hour

Run the pipeline live with the webcam for 30–60 minutes **without a drone** in
the sky:

```bash
python drone_pipeline.py --source "/dev/v4l/by-path/*xhci-hcd.1-usb-*index0" --camera-id mxbrio1 --no-send
```

Or with both cameras inside the capture service (detection `"send": false`).
Every event in this run is a false alarm. The summary prints **events per hour**;
`events_log.csv` lists each one with time, class and confidence.
