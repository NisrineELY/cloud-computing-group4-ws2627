# Task 2 – Drone Detection and Classification

**Owner:** Wiame Jiber · **Backup:** Nisrine

## Goal

Detect objects in the sky from the stationary cameras and classify them as
**drone**, **bird**, **airplane** or **helicopter**. Each detection reports the
class, a confidence value and a bounding box. These are sent as events to the
backend (Task 3) and the pan-tilt camera (Task 6).

## Planned pipeline

```
Camera frame (Task 1)
  → motion detection / background subtraction
  → region of interest (crop moving area)
  → YOLO object detection
  → temporal confirmation (e.g. 3 of 5 frames)
  → detection event → backend (Task 3) + pan-tilt (Task 6)
```

## Dataset

The dataset is managed in Roboflow (workspace `jiber-wiam`, project
`drone-bird-plane-heli`). **It is not stored in Git** (team rule 6).

| Source | Images | Classes | License |
|---|---|---|---|
| Drone Detection (Rohit Gopalan, Roboflow Universe) | 5,382 | drone | CC BY 4.0 |
| Airplane+heli+bird (Mirkos Workspace, Roboflow Universe) | 5,660 | airplane, helicopter, bird | CC BY 4.0 |
| Own recordings with project webcams | *planned* | negatives (sky, birds, airplanes) | – |

Both public datasets were merged in Roboflow. The Italian class names of the
second dataset were renamed (aereo → airplane, elicottero → helicopter,
uccello → bird).

**Dataset version v1 (`v1-baseline`):**

| | Value |
|---|---|
| Images | 11,042 |
| Annotations | 13,011 |
| Background images (no object) | 291 |
| Split | 8,225 train / 1,847 valid / 970 test |
| Preprocessing | Auto-Orient |
| Augmentation (Roboflow) | none |

Boxes per class:

| Class | Boxes |
|---|---|
| drone | 6,334 |
| helicopter | 2,328 |
| airplane | 2,239 |
| bird | 2,110 |

The label overview (training set) shows the class counts, where the boxes are
in the image and how big they are:

![Label distribution v1](images/v1_labels.jpg)

**Known limitations of v1:**

- Drones are about 3× more frequent than the other classes.
- Birds, airplanes and helicopters are mostly large/close-up, while our cameras
  will see small, distant objects.
- Many drone images are frames from the same videos, so test results may be
  optimistic.
- No images from our own hardware yet (required by the task, planned for v2).

## Training

Training runs in Google Colab (Tesla T4 GPU) with Ultralytics YOLO.

| Parameter | Value |
|---|---|
| Base model | YOLOv8n (pretrained on COCO) |
| Epochs | 20 (early stopping, patience 10) |
| Image size | 640 |
| Batch size | 16 |
| Optimizer | AdamW (auto) |

```python
from ultralytics import YOLO

model = YOLO("yolov8n.pt")
model.train(
    data="drone-bird-plane-heli-1/data.yaml",
    epochs=20, imgsz=640, batch=16, patience=10,
    name="v1-baseline",
)
```

Model weights (`.pt`) are stored in Google Drive, **not in Git**.

## Results (v1-baseline)

Training finished after 20 epochs in 51 minutes on a Tesla T4. The best
weights are stored in Google Drive (`drone_runs/v1-baseline/weights/best.pt`,
6.5 MB).

The training curves show the losses going down and precision, recall and mAP
going up over the 20 epochs. The curves are still rising slightly at the end,
so more epochs could improve the model a little.

![Training curves v1](images/v1_results.png)

### Test set (970 images, not used for training)

| Class | Precision | Recall | F1 | mAP50 | mAP50-95 |
|---|---|---|---|---|---|
| **all** | 0.925 | 0.877 | **0.900** | **0.923** | 0.636 |
| drone | 0.958 | 0.936 | 0.947 | 0.966 | 0.556 |
| airplane | 0.911 | 0.910 | 0.910 | 0.937 | 0.740 |
| bird | 0.922 | 0.820 | 0.868 | 0.899 | 0.613 |
| helicopter | 0.909 | 0.842 | 0.874 | 0.891 | 0.635 |

F1 = 2 · P · R / (P + R). Validation results were almost identical
(mAP50 0.923), so the model does not overfit the training data.

Inference speed on the T4 GPU: about 3 ms per image. Speed on the
Raspberry Pi 5 + Hailo-8 is still to be measured.

### Confusion matrix (test set, confidence ≥ 0.25)

Rows = predicted class, columns = true class.

| Predicted ↓ / True → | airplane | bird | drone | helicopter | background |
|---|---|---|---|---|---|
| **airplane** | **185** | 6 | 3 | 1 | 21 |
| **bird** | 3 | **185** | 0 | 0 | 29 |
| **drone** | 2 | 2 | **592** | 0 | 47 |
| **helicopter** | 1 | 0 | 0 | **105** | 18 |
| **background** (missed) | 12 | 23 | 27 | 14 | – |

![Confusion matrix v1, test set, confidence ≥ 0.25](images/v1_confusion_matrix.png)

**Findings:**

- 592 of 622 drones (95 %) are detected. 27 drones are missed.
- The classes are rarely confused with each other: only 2 birds and 2
  airplanes are predicted as drones.
- Most errors are **false detections on background**: 47 "drone" predictions
  where there is no object, i.e. about 5 % of the test images.
- 23 of 216 birds are missed.

**Why this matters for the pipeline:** at 10 frames per second, a 5 %
false detection rate per frame would cause several false alarms per minute.
Single-frame detections therefore cannot trigger an alarm directly. Motion
detection (only check moving regions) and temporal confirmation (e.g. 3 of 5
frames) are needed to reduce false alarms. False alarms per observation hour
will be measured on the real system.

**Caveat:** test and training images come from the same public datasets (partly
from the same videos). Results on our own cameras with small, distant objects
are expected to be lower. This will be checked with own recordings (v2).

### Example predictions

Predictions of the v1 model on validation images (class and confidence):

![Example predictions v1](images/v1_val_batch0_pred.jpg)

## Pipeline prototype (Colab)

The pipeline was first built and tested in Google Colab (notebook
`drone_pipeline_v1`) with a public drone video from Pexels
(`test_drone.mp4`: 1080×1920, 30 FPS, 256 frames, ~8.5 s). The video shows a
drone from below against a cloudy sky. It was filmed **handheld**, so the
camera moves. This video is **not used for training** and stays an independent
test.

### Steps

1. **Motion detection:** OpenCV background subtraction (`MOG2`, history 100,
   threshold 40) on the frame scaled to 50 %. Small noise is removed (opening
   3×3), then the mask is dilated (25×25) so the parts of the drone merge into
   one region. Regions smaller than 1,500 px are ignored.
2. **Region of interest:** each moving region is cropped from the full-size
   frame with 40 px padding.
3. **Detection:** YOLO (v1 model) runs **only on the crops**, not on the full
   frame.
4. **Temporal confirmation:** an object counts as confirmed if it was found in
   at least **3 of the last 5 frames**. The class is the most frequent class in
   these frames.
5. **Event:** a confirmed object creates one event in the backend format
   (see below), with a crop image. After an event, a **cooldown of 5 seconds**
   prevents one flight from creating hundreds of events.

### Results on the test video

| Setup | Frames with "drone" | Frames with any object |
|---|---|---|
| v1 on the full frame | **0** of 256 | 256 (as bird / helicopter / airplane) |
| Motion + crop + v1 + 3-of-5 confirmation | **124** of 254 confirmed | **254** of 256 |

Classes of the confirmed frames: drone 124, bird 96, helicopter 29,
airplane 5.

**Findings:**

- **v1 does not recognize this drone on the full frame.** It finds the object
  but classifies it as bird, helicopter or airplane. In the training data, dark
  shapes against the sky are mostly birds, airplanes and helicopters, while most
  drones are close-ups. This confirms that the test-set score (F1 0.95 for
  drones) is too optimistic for real use.
- **Cropping helps a lot (0 % → 49 % drone).** On the full frame, the
  1080×1920 image is scaled down to 640 px and the drone becomes small. The crop
  keeps the drone large for the model.
- **The object itself is found reliably** (254 of 256 frames confirmed). Only
  the first frames are missing, because confirmation needs 3 frames.
- **Moving camera causes extra motion regions** (clouds), so YOLO ran 525 times
  for 256 frames. With the fixed cameras of the sensor node, far fewer
  background regions are expected.
- **Events work technically** (2 events for the 8.5 s video), but both were
  classified as bird, because the class is decided from only 5 frames.

**Planned fixes:** a better model (v2, see below) and deciding the class over a
longer window (e.g. 15 frames) before an event is sent.

## Model v2 (v1 data + Anti-UAV)

To fix the drone-vs-bird confusion, v2 adds drones seen from the ground against
the sky:

| Source | Images used | Classes | License |
|---|---|---|---|
| v1 dataset (see above) | 11,042 | airplane, bird, drone, helicopter | CC BY 4.0 |
| [Anti-UAV](https://universe.roboflow.com/yogith-nams8/anti-uav-s8wri) (Yogith, Roboflow Universe) | 3,000 of ~19,800 (random, seed 42) | UAV → renamed to drone | CC BY 4.0 |

Anti-UAV images were sampled per split (2,400 train / 300 valid / 300 test), so
no Anti-UAV test image is used for training. Only a part of Anti-UAV is used to
keep drones from dominating the dataset. Infrared datasets were not used,
because our cameras are RGB webcams.

| Split | v2 images |
|---|---|
| train | 10,625 |
| valid | 2,147 |
| test | 1,270 |

Training: YOLOv8n (pretrained on COCO), 25 epochs, image size 640, batch 16,
Tesla T4 (Colab), 1.2 hours. Weights in Google Drive
(`drone_runs/v2-antiuav/weights/best.pt`, 6.5 MB), **not in Git**.

### Validation results v2 (2,147 images)

| Class | Precision | Recall | mAP50 | mAP50-95 |
|---|---|---|---|---|
| **all** | 0.904 | 0.861 | **0.913** | 0.616 |
| drone | 0.954 | 0.885 | 0.920 | 0.527 |
| airplane | 0.932 | 0.929 | 0.955 | 0.779 |
| helicopter | 0.909 | 0.910 | 0.942 | 0.628 |
| bird | 0.822 | 0.721 | 0.835 | 0.528 |

These numbers are **not directly comparable with v1**: the v2 validation set
also contains the very small Anti-UAV drones, which are much harder.

### v1 vs v2 on the same test set (1,270 images, confidence ≥ 0.25)

Both models were evaluated on the v2 test set (970 images from the v1 test set +
300 Anti-UAV test images). Neither model saw these images during training.

| Class | P v1 | R v1 | F1 v1 | P v2 | R v2 | **F1 v2** |
|---|---|---|---|---|---|---|
| drone | 0.934 | 0.710 | 0.807 | 0.948 | **0.906** | **0.926** |
| airplane | 0.800 | 0.905 | 0.849 | 0.873 | 0.892 | 0.882 |
| helicopter | 0.848 | 0.833 | 0.841 | 0.903 | 0.855 | 0.878 |
| bird | 0.894 | 0.815 | 0.853 | 0.886 | 0.815 | 0.849 |
| **all** | 0.869 | 0.816 | 0.842 | 0.903 | 0.867 | **0.884** |

**Drone recall rose from 0.71 to 0.91** (v1 missed most of the tiny Anti-UAV
drones) while precision stayed high. Bird did not change, because Anti-UAV
contains no birds; own recordings of birds against the sky are planned for v3.

**Confusion matrix v2 (test set):**

| Predicted ↓ / True → | airplane | bird | drone | helicopter | background |
|---|---|---|---|---|---|
| **airplane** | **181** | 6 | 2 | 3 | 26 |
| **bird** | 3 | **182** | 0 | 0 | 36 |
| **drone** | 1 | 2 | **858** | 0 | 97 |
| **helicopter** | 1 | 0 | 1 | **103** | 16 |
| **background** (missed) | 17 | 26 | 67 | 14 | – |

![Confusion matrix v2, test set](images/v2_confusion_matrix.svg)

- 858 of 928 drones (92 %) are detected, 67 are missed.
- Drones are almost never confused with other classes (2 birds, 1 airplane).
- The main error is again **false detections on background**: 97 "drone"
  predictions without an object (about 7.6 % of the test images, v1: about 5 %).
  v2 learned very small drones, so small spots in the sky are more often taken
  for drones. This is the main reason for motion detection and temporal
  confirmation in the pipeline. False alarms per observation hour still have to
  be measured with the real cameras.

### v1 vs v2 on the test video (full frame, no pipeline)

Most confident detection per frame, 256 frames:

| Model | drone | helicopter | airplane | bird |
|---|---|---|---|---|
| v1 | **0** (0 %) | 173 | 67 | 16 |
| v2 | **109** (43 %) | 129 | 18 | 0 |

Adding drones seen from the ground against the sky (Anti-UAV) is the main
reason the model now recognizes the drone in the video. The remaining confusion
is with **helicopter**: a quadcopter seen from below with its arms and rotors
looks similar to a small helicopter.

### Object size: crop vs. fixed window

| Setup | drone | bird | helicopter | airplane |
|---|---|---|---|---|
| v2 + tight crop (enlarged to 640 px) | 28 % | 71 % | 0 % | 1 % |
| v2 + **640×640 window at native resolution** | **52 %** | 2 % | 33 % | 13 % |

With a tight crop, YOLO enlarges the region to 640 px, so the drone suddenly
looks large. v2 learned drones as small objects, and large dark shapes in the
sky are mostly birds in the training data. A fixed 640×640 window around the
motion centre, without resizing, keeps the object at the same scale as in
training. **Object size at inference time must match the training data.**

## Detection pipeline (`task2_detection/drone_pipeline.py`)

The final pipeline runs as one Python script. It was tested on a Windows laptop
(CPU) with the test video and sends real events to the backend over Tailscale.

### How it works

1. **Motion detection** (MOG2 background subtraction on the half-size frame,
   opening 3×3, dilation 25×25, regions ≥ 1,500 px)
2. **640×640 window** around the centre of each moving region, at native
   resolution (no resizing)
3. **YOLO v2** on the window (confidence ≥ 0.25)
4. **Confirmation:** an object is confirmed if it was found in at least
   **3 of the last 5 frames**
5. **Class per track:** the class is the majority vote over **all frames since
   the object appeared** (track voting), not only over the last few frames
6. **Event:** when at least 10 of the last 15 frames contain the object, an
   event is sent to `POST /events` with a crop of the object as `media` and a
   `tracking_id` for the track. A cooldown of 5 seconds prevents one flight from
   creating hundreds of events.

### Run it

Put `drone_pipeline.py`, the model `v2_best.pt` and the video `test_drone.mp4`
in one folder (model and video are not in Git). Then:

```powershell
$env:DRONE_API_KEY = "<api key from Task 3>"   # never commit the key
python drone_pipeline.py
```

Settings are at the top of the script: `SOURCE` (`"test_drone.mp4"` or `0` for
the webcam), `CAMERA_ID`, `API_URL`, `SEND_EVENTS` (set to `False` to only print
events). Requirements: `ultralytics`, `opencv-python`, `requests`.

### Results on the test video

| Version | Confirmed frames as "drone" | Events with class "drone" |
|---|---|---|
| v1 + crop + 5-frame class | 124 of 254 (49 %) | 0 of 2 (both "bird") |
| v2 + 640 window + 15-frame class | 149 of 254 (59 %) | 1 of 2 (second "helicopter") |
| **v2 + 640 window + track voting** | **254 of 254** | **2 of 2** |

Both events were accepted by the backend (`202 accepted`), stored with their
image in the object storage (`detections/<event_id>.jpg`) and shown on the
backend dashboard.

**Caveats:** this is one handheld video with one drone type. With track voting,
a wrong class at the start of a track can stay for a while. More test videos
and own recordings with the project cameras are needed for reliable numbers.

## Target hardware

From Task 1 (`docs/task1-sensor-node/part-b-cameras.md`, branch `task1-sensor-node`):

| Item | Value |
|---|---|
| Edge device | Raspberry Pi 5 (8 GB) with AI HAT+ (**Hailo-8**) |
| Overview cameras | 2× Logitech MX Brio (USB 2.0), test images at 1920×1080 |
| Additional camera | Raspberry Pi AI Camera (Sony IMX500) |

Own training images must be recorded with the MX Brio cameras at the
resolution Task 1 uses in the final setup. Task 1 notes that the bright sky is
partly overexposed with automatic exposure, so recordings should also cover
manual exposure settings.

## Interface to the backend (Task 3)

The backend (`backend/app/main.py`) accepts detections at `POST /events`
(form data, API key required):

| Field | Type | Filled by Task 2 |
|---|---|---|
| `camera_id` | text | camera that saw the object |
| `object_type` | text | `drone`, `bird`, `airplane` or `helicopter` |
| `confidence` | 0–1 | model confidence |
| `event_id` | UUID (optional) | generated per event |
| `detected_at` | timestamp with timezone (optional) | frame time |
| `tracking_id` | text (optional) | ID of the confirmed track |
| `media` | file (optional) | image of the detection |

The API key is sent in the `X-API-Key` header. It is given out by Task 3
privately and is not stored in Git.

**Network access:** the API runs on the Docker Swarm of the cluster and is
reachable over **Tailscale** (the sensor node / laptop must be in the team's
Tailscale network):

| Use | Address |
|---|---|
| Final setup (HTTPS) | `https://100.113.207.91:8443` (trust the CA certificate `swarm/tls/ca.crt` from the repo) |
| Quick tests (HTTP) | `http://100.113.207.91:8000` |
| Health check | `GET /health` → `{"status":"running"}` |
| Dashboard | `/dashboard` (needs the API key) |

Tested on 31.12.2026: test events with and without an image were accepted
(`202`), and the image was stored under `detections/<event_id>.jpg`.

**Open points:**

- The backend event has no bounding box yet. The pipeline already computes it
  (`[x, y, width, height]` in pixels of the full frame) and prints it. Task 6
  (pan-tilt) needs it to compute pan/tilt angles. To be agreed with Harsh
  (Task 3) and Tomer (Task 6).
- Switch the pipeline from the HTTP test address to HTTPS (port 8443).

## Next steps

- [x] Train v1 baseline (YOLOv8n, public data)
- [x] Evaluate v1 on the test set (metrics + confusion matrix)
- [x] Pipeline prototype in Colab: motion detection, crop, 3-of-5 confirmation,
      events
- [x] Train v2 (v1 data + Anti-UAV) and compare with v1 on the test video
- [x] Fixed 640×640 window and class per track (track voting)
- [x] Pipeline as a script, sending events with images to the backend
- [x] Evaluate v1 and v2 on the same test set (precision, recall, F1, confusion matrix)
- [ ] Record own images with the MX Brio cameras (settings from Task 1)
- [ ] Train v3 with own images
- [ ] Run the pipeline on the Raspberry Pi 5 with the webcam
- [ ] Measure false alarms per observation hour and FPS on the Pi
- [ ] Optional: run the model on the AI HAT+ (Hailo-8)
- [ ] Add the bbox field to the backend event (Task 3 + Task 6), switch to HTTPS
