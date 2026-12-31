# Part G – Integration with Task 2, 3 and 4

**Task 1 – Sensor node & cameras** · Author: Nisrine El Youncha · Date: 31 December 2026

## 1. Goal

In Parts A to F the sensor node was built as a stand-alone system. This part connects it with the other tasks:

| Task | What the sensor node provides |
|---|---|
| Task 2 – Drone detection (Wiame) | live images of all three cameras |
| Task 3 – Backend (Harsh) | detection events with an image, sent over REST |
| Task 4 – Monitoring (Sanita) | state of the Raspberry Pi and of each camera |

The course requires that the sensor node processes images locally and sends only relevant data to the backend, not permanent video streams.

## 2. Overview

```
3 cameras ──> capture.py (Task 1) ──> images + events on the flash drive
                   │        │
                   │        └──> values per camera ──> Node Exporter ──> Prometheus (Task 4)
                   │
                   └──> live images (only on this Pi)
                              │
                              v
                   run_detection.py + detector.py (Task 2)
                              │
                              v
                   outbox on the flash drive ──> POST /events ──> backend (Task 3)
```

| File | Purpose |
|---|---|
| `sensor-node/capture.py` | owns the cameras, saves images, offers the live images and the camera values |
| `sensor-node/run_detection.py` | reads the live images, runs the detection of Task 2, sends the events |
| `sensor-node/test_stream.py` | test program for the live images |
| `sensor-node/config.json` | settings, new sections `stream` and `metrics` |
| `task2_detection/detector.py` | detection code of Task 2, used without changes (branch `feature/task2-drone-detection`) |

## 3. Live images for the drone detection (Task 2)

### 3.1 Problem

A camera can be used by only one program at a time. `capture.py` already uses all three cameras, so the detection cannot open them as well. The saved images are not enough for the detection, because only one image per second is stored and the detection has to recognize motion.

### 3.2 Solution

`capture.py` stays the only program that opens the cameras. It offers the newest images as an MJPEG stream (a series of JPEG images over HTTP):

| Camera | Address |
|---|---|
| `mxbrio1` | `http://127.0.0.1:8090/mxbrio1` |
| `mxbrio2` | `http://127.0.0.1:8090/mxbrio2` |
| `aicam` | `http://127.0.0.1:8090/aicam` |

- The address `127.0.0.1` can be reached only from programs on this Raspberry Pi, not from the network.
- The stream has 10 images per second. The value can be changed in `config.json`.
- Images are prepared for the stream only while a program is connected.
- A slow program skips images. It does not slow down the capture.

```json
"stream": { "enabled": true, "host": "127.0.0.1", "port": 8090, "fps": 10, "jpeg_quality": 90 }
```

### 3.3 Why two separate programs?

We compared two options:

| | Two programs (chosen) | Detection inside `capture.py` |
|---|---|---|
| Detection crashes | cameras keep recording | recording can stop as well |
| Python packages | separate environments | all packages in one environment |
| Computing effort | slightly higher (images are compressed for the stream) | slightly lower |

We chose two programs, because the main job of the sensor node is to record reliably.

### 3.4 Test of the stream

`test_stream.py` reads all three streams for 20 seconds, in the same way as the detection does.

| Camera | Images received | Resolution |
|---|---|---|
| `mxbrio1` | 10.0 per second | 1920×1080 |
| `mxbrio2` | 10.0 per second | 1920×1080 |
| `aicam` | 10.0 per second | 2028×1520 |

During the test, `capture.py` kept running with 30 fps per camera, one saved image per second and 0 errors.

![Test of the live streams](images/teil-g-stream-test.png)

*Left: result of `test_stream.py`. Right: `capture.py` at the same time.*

## 4. Drone detection on the Raspberry Pi 5

### 4.1 Installation

The detection needs PyTorch and Ultralytics. They are installed in their own environment, so that the packages of the capture program are not changed:

```bash
python3 -m venv ~/drone-env
source ~/drone-env/bin/activate
pip install torch torchvision --index-url https://download.pytorch.org/whl/cpu
pip install ultralytics requests
```

`detector.py` and the trained model `v2_best.pt` of Task 2 are placed in `~/task2`. The model is not stored in Git.

```bash
mkdir -p ~/task2
git show origin/feature/task2-drone-detection:task2_detection/detector.py > ~/task2/detector.py
```

### 4.2 Start

Terminal 1, **without** `(drone-env)`:

```bash
python3 sensor-node/capture.py
```

Terminal 2, **with** `(drone-env)`:

```bash
source ~/drone-env/bin/activate
python sensor-node/run_detection.py           # test, nothing is sent
python sensor-node/run_detection.py --send    # events are sent to the backend
```

If `capture.py` is restarted, `run_detection.py` connects again automatically.

### 4.3 Result

Test in the evening of 31 December 2026 with all three cameras, about 1.5 minutes:

| Value | Result |
|---|---|
| Images received | about 10 per second and camera |
| Images checked by the detection | mostly 5 per second and camera (planned value) |
| Lowest value during strong motion | 0.2 per second (`mxbrio2`) |
| False detections | 0 |
| Errors in `capture.py` | 0 |

![Capture and detection running at the same time](images/teil-g-detection-test.png)

*Left: `capture.py`. Right: `run_detection.py` with the number of received and checked images.*

**Limit:** The detection checks every moving area of an image separately. If there is motion in large parts of the image, it becomes much slower. In a later test the rate fell to 0.1 to 0.5 images per second. An event needs 10 hits within the last 15 checked images, so an object can be missed in this situation. The model runs on the CPU at the moment. The AI HAT+ is not used yet.

**Still open:** The detection of a real drone or of the drone test video on the Raspberry Pi has not been shown yet. A first attempt with a drone video on a computer screen did not lead to a drone detection.

## 5. Events for the backend (Task 3)

### 5.1 Data format

The backend accepts events over REST (`POST /events`, form data). The API key is sent in the header `X-API-Key`.

| Field | Example | Meaning |
|---|---|---|
| `camera_id` | `mxbrio1` | camera name from `config.json` |
| `object_type` | `drone` | `drone`, `bird`, `airplane` or `helicopter` |
| `confidence` | `0.82` | how sure the model is (0 to 1) |
| `event_id` | UUID | unique ID of the event |
| `detected_at` | `2026-12-31T18:41:07+00:00` | time of the detection with time zone |
| `tracking_id` | `mxbrio1-10534426` | ID of the tracked object |
| `media` | JPEG file | image section with the object |

The sensor node reaches the backend over Tailscale. The API key is stored only in an environment variable and never in Git:

```bash
read -rsp "API key: " DRONE_API_KEY; export DRONE_API_KEY
```

### 5.2 No event gets lost: the outbox

If the backend is not reachable, an event must not get lost. `run_detection.py` therefore stores every event on the flash drive first (`/mnt/sensordata/outbox`):

1. The event and its image are saved in the outbox.
2. The program sends the oldest event first.
3. The event is deleted from the outbox only after the backend has accepted it.
4. If the backend does not answer, the program tries again every 10 seconds, also after a restart.
5. Events that the backend rejects because of wrong data are moved to `outbox/rejected`, so that they do not block the others.

Every event has a fixed `event_id`. The backend ignores an ID that it already knows, so sending an event again does not create a duplicate.

### 5.3 Tests

**Way to the database:** A test event with `object_type=test` was sent from the sensor node. The backend answered with `HTTP 202`, and the event was found in the database. About 0.2 seconds passed between receiving and storing it.

**Backend not reachable:** With `--test-event` the program sends one test event without cameras and detection. For the first run a wrong port was used, so that nobody answered:

```
$ python sensor-node/run_detection.py --test-event --api-url http://100.113.207.91:9/events
[outbox] backend not reachable (ConnectionError), 1 event(s) waiting, trying again every 10 s
Sent: 0, still waiting in the outbox: 1

$ python sensor-node/run_detection.py --test-event
[outbox] 1 event(s) from before are still waiting
[outbox] sent: test from mxbrio1, detected at 2026-12-31T18:41:07.108602+00:00
[outbox] sent: test from mxbrio1, detected at 2026-12-31T18:42:14.007653+00:00
Sent: 2, still waiting in the outbox: 0
```

The first event waited in the outbox, was found again by the second run and was sent with its original time.

## 6. Monitoring (Task 4)

The Prometheus **Node Exporter** runs on the sensor node (port 9100) and provides values such as CPU, memory and temperature. It does not know whether the cameras work. `capture.py` therefore writes the camera values to a small text file every 10 seconds, and the Node Exporter adds them to its own values.

| Metric | Meaning |
|---|---|
| `sensor_node_capture_running` | 1 = the capture program is running |
| `sensor_node_camera_up` | 1 = the camera delivers images |
| `sensor_node_camera_fps` | images per second |
| `sensor_node_images_saved_total` | saved images since the program start |
| `sensor_node_camera_errors_total` | errors since the program start |
| `sensor_node_last_update_timestamp_seconds` | time of the last update |

The program needs permission to write into the folder of the Node Exporter:

```bash
sudo chgrp group4 /var/lib/prometheus/node-exporter
sudo chmod g+w /var/lib/prometheus/node-exporter
```

**Test:** `curl -s localhost:9100/metrics | grep "^sensor_node_"`

| Metric | Capture running | After `Ctrl+C` |
|---|---|---|
| `sensor_node_capture_running` | 1 | 0 |
| `sensor_node_camera_up` (all three cameras) | 1 | 0 |
| `sensor_node_camera_fps` | 20.1 / 20.1 / 30.1 (`mxbrio1` / `mxbrio2` / `aicam`) | – |

The webcams deliver only 20 fps in the dark, because they need a longer exposure time (see Part E).

If the program crashes completely, the last values stay in the file. This can be recognized by `sensor_node_last_update_timestamp_seconds`, which then no longer changes.

## 7. Open points

- [ ] Test the detection on the Raspberry Pi with the drone test video (with Task 2)
- [ ] Send a real detection event from the camera to the dashboard and the Telegram bot (with Task 2, 3 and 4)
- [ ] Make the detection faster during strong motion (Task 2)
- [ ] Switch from the HTTP test address to HTTPS (port 8443)
- [ ] Connect the sensor node to the cluster switch with a network cable
