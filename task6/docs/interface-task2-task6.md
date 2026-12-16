# Interface proposal: Task 2 (detection) → Task 6 (pan-tilt tracking)

**Status:** proposal by Task 6, to be agreed with Task 2 (Wiame) and Task 3 (Harsh).
Answers the open point in `docs/task2/README.md`: *"Task 6 needs the box position to
compute pan/tilt angles."*

## Why a separate live stream, and not the backend events

Task 2 already sends events to the backend (`POST /events`). For tracking these are not enough:

| | Backend event (Task 3) | Tracking needs (Task 6) |
|---|---|---|
| How often | once per confirmed object, then 5 s cooldown | **every processed frame** (≥ 10 per second) |
| Position | no bounding box yet | bounding box in every message |
| Path | Pi 5 → network → API on the Pi 4 | stays on the Pi 5 (both programs run there) |
| Delay | network + API + queue | < 1 ms |

So both are used, for different things: backend events = **records** (dashboard, storage,
Telegram); live stream = **control** (where to point right now).

## Transport

- **UDP datagrams to `127.0.0.1:5600`** on the Pi 5, one JSON message each.
- Fire and forget: if Task 6 is not running, Task 2 is not affected (no connection, no
  blocking, no error). If Task 2 stops, Task 6 notices that messages stop and parks.
- No extra software (no broker) needed; a few lines of Python on the sender side.

## Message (version 1)

One message per processed frame and camera, **also when nothing is detected**
(`tracks: []`), so Task 6 can tell "no object" from "detection not running".

```json
{
  "v": 1,
  "camera_id": "mxbrio1",
  "seq": 1234,
  "frame_time": "2026-12-16T19:30:12.345+01:00",
  "image_size": [1920, 1080],
  "tracks": [
    {
      "tracking_id": "t17",
      "object_type": "drone",
      "confidence": 0.82,
      "bbox": [812, 344, 40, 24],
      "confirmed": true
    }
  ]
}
```

| Field | Meaning |
|---|---|
| `v` | format version, `1` |
| `camera_id` | same names as Task 1's `config.json` (`mxbrio1`, `mxbrio2`, `aicam`) |
| `seq` | frame counter per camera (to notice dropped frames) |
| `frame_time` | **capture** time of the frame (not processing time), ISO 8601 with time zone, like `detected_at` in the backend |
| `image_size` | `[width, height]` of the frame the bbox refers to |
| `tracks[].tracking_id` | stable ID of the track across frames; the same ID as in the backend event |
| `tracks[].object_type` | `drone`, `bird`, `airplane`, `helicopter` |
| `tracks[].confidence` | 0–1 |
| `tracks[].bbox` | `[x, y, width, height]` in pixels of the **full** frame (same as the prototype) |
| `tracks[].confirmed` | `true` once the temporal confirmation passed (3 of 5 frames) |

Task 6 only follows confirmed tracks; unconfirmed ones are useful for logging and debugging.

## Sender code for Task 2

```python
import json, socket
sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

def send_to_task6(msg):                       # msg = dict as above
    sock.sendto(json.dumps(msg).encode(), ("127.0.0.1", 5600))
```

Reference implementation and test tools: `task6/pi/detections.py`
(`--listen` prints the stream, `--fake` sends a simulated drone).

## What Task 6 does with it

bbox centre (pixel) → direction (az, el) with the calibrated camera model
(`docs/camera-calibration.md`) → `AIM` → mount. Plus smoothing and short prediction to
compensate for the delay between `frame_time` and the moment the mount arrives.

## Suggestions for Task 3 (backend)

- Add an optional `bbox` field to `POST /events`, so the stored events also have the
  position (dashboard, later analysis). Same format as above.
- Later: Task 6 can report tracking status (following / lost, current direction) as
  events or metrics for the Task 4 dashboard.

## Open questions

1. Frame rate of the detection pipeline on the Pi 5 + Hailo (Task 2 measures).
2. Does Task 2 process both MX Brio cameras? Then Task 6 needs both calibrated.
3. Camera access: Task 1's capture service holds the webcams. Final setup: one program
   owns each camera (Task 1 + 2 pipeline), Task 6 never opens the overview cameras
   (except during calibration, with the capture service stopped).
