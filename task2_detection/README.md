# Task 2 – Detection code

Code for drone detection on the sensor node. Documentation and results:
[`docs/task2/README.md`](../docs/task2/README.md).

| File | Purpose |
|---|---|
| `drone_pipeline.py` | Detection pipeline: motion detection → 640×640 window → YOLO → confirmation → event to the backend |
| `record_video.py` | Records training videos with a project webcam (for the own dataset) |

**Not in Git:** the model (`v2_best.pt`, Google Drive `drone_runs/v2-antiuav/weights/best.pt`),
videos, recordings and the API key.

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
v4l2-ctl --list-devices                            # find the MX Brio, e.g. /dev/video0
```

The number after `/dev/video` is the camera index for `--source`.

### 4. Run the pipeline

```bash
source ~/drone-env/bin/activate
cd ~/task2

# a) test video, no backend (checks that everything is installed, shows FPS)
python drone_pipeline.py --source test_drone.mp4 --no-send

# b) webcam, no backend
python drone_pipeline.py --source 0 --camera-id cam1 --no-send

# c) webcam, with backend
export DRONE_API_KEY="<api key from Task 3>"
python drone_pipeline.py --source 0 --camera-id cam1
```

Stop with **Ctrl+C**. The summary shows frames, FPS, events and events per hour.
Every event is also written to `events_log.csv`.

Camera options: `--width 1920 --height 1080 --fps 30` (default). Use the same
values as Task 1.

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
python drone_pipeline.py --source 0 --camera-id cam1 --no-send
```

Every event in this run is a false alarm. The summary prints **events per hour**;
`events_log.csv` lists each one with time, class and confidence.
