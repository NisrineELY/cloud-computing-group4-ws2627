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

## Model v2 (in progress)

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

Training: YOLOv8n, 25 epochs, image size 640, Tesla T4 (Colab).
*Results and comparison with v1 will be added after training.*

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

The API key is sent in the `X-API-Key` header. It is set on the server as an
environment variable and is not stored in Git. In `backend/compose.yaml` the
API listens on port 8000, bound to `127.0.0.1` on the Pi 4, so it is only
reachable from the Pi 4 itself (for tests: SSH tunnel).

The pipeline prototype already creates events with these fields, plus a `bbox`
field (`[x, y, width, height]` in pixels of the full frame).

**Open points:**

- The backend event has no bounding box yet. Task 6 (pan-tilt) needs the box
  position to compute pan/tilt angles. To be agreed with Harsh (Task 3) and
  Tomer (Task 6).
- How the Pi 5 sensor node reaches the API in the final setup (port binding).

## Next steps

- [x] Train v1 baseline (YOLOv8n, public data)
- [x] Evaluate v1 on the test set (metrics + confusion matrix)
- [x] Pipeline prototype in Colab: motion detection, crop, 3-of-5 confirmation,
      events
- [ ] Train v2 (v1 data + Anti-UAV) and compare with v1 (test set + test video)
- [ ] Decide the event class over a longer window
- [ ] Record own images with the MX Brio cameras (settings from Task 1)
- [ ] Train v3 with own images
- [ ] Deploy to Raspberry Pi 5 + AI HAT+ (Hailo-8)
- [ ] Measure false alarms per observation hour and FPS on the Pi
- [ ] Send events to the backend (API key, network access, bbox field)