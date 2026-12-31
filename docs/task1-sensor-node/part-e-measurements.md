# Part E – Measurements

**Task 1 – Sensor node & cameras** · Author: Nisrine El Youncha · Date: 30–31 December 2026

## Goal

The course requires us to investigate *"the effects of image resolution, frame rate, field of view, exposure settings, USB bandwidth, power consumption, and processing load"*.
In this part, each of these points is measured on our sensor node. The results are used to choose the settings for the drone observation.

## 1. Summary

| Topic | Result | Consequence |
|---|---|---|
| Processing load | 3 cameras: 7.9 % CPU, 814 MB RAM, 60.8 °C on average | A lot of computing power is still free |
| Resolution | More details, but much larger files | MX Brio: 1920×1080. AI Camera: 2028×1520 or 4056×3040 (see section 3.4) |
| Frame rate | 30 fps in daylight, 10 fps at the full resolution of the AI Camera | 30 fps is the normal setting |
| USB bandwidth | No loss of frames, even with both webcams on one USB controller | USB 2.0 is enough for our two webcams |
| Exposure | Automatic exposure works well in daylight; at night the images are almost black | Keep automatic exposure, observe in daylight |
| Field of view | MX Brio about 74° × 46° (measured), AI Camera 66° × 52.3° (data sheet) | Input for the observation area in Part F |
| Power consumption | Not measured yet | Needs an external power meter (section 8) |

## 2. Processing load

**Question:** How much does each additional camera load the Raspberry Pi 5?

**Method:** `measure_load.py` starts the capture program with 0, 1, 2 and 3 cameras. Each run has 30 s of warm-up and 90 s of measuring, with a break of 60 s between two runs. CPU values are the share of all four cores.

| Cameras | CPU average | CPU maximum | RAM | Temperature average | Temperature maximum | Real fps |
|---|---|---|---|---|---|---|
| 0 | 0.4 % | 0.7 % | 551 MB | 54.4 °C | 55.6 °C | – |
| 1 (mxbrio1) | 1.4 % | 9.8 % | 637 MB | 55.4 °C | 57.3 °C | 29.0 |
| 2 (+ mxbrio2) | 2.6 % | 9.2 % | 671 MB | 57.8 °C | 59.5 °C | 29.0 / 29.0 |
| 3 (+ aicam) | 7.9 % | 23.2 % | 814 MB | 60.8 °C | 63.9 °C | 29.0 / 29.0 / 30.0 |

![Processing load with 0 to 3 cameras](images/teil-e-chart-processing-load.png)

**Result:**
- With all three cameras, about 92 % of the CPU is still free on average.
- The AI Camera needs more CPU (about 5 %) than one webcam (about 1 %). A likely reason: the webcams already send compressed images (MJPG), and the capture program only decodes the images that it saves.
- `vcgencmd get_throttled` returned `0x0`: no slowdown because of heat or low voltage.

**Limits:** Only the capture program was running, without drone detection. After 2 minutes, the temperature may not have reached its final value.

## 3. Image resolution

**Question:** How many more details do we get with a higher resolution, and what does it cost?

**Method:** `measure_resolution.py` tests one camera and one setting at a time (6 s of warm-up, 15 s of measuring) in daylight. JPEG quality is 90. `mxbrio2` is the same model as `mxbrio1` and was not tested separately.

### 3.1 Results

| Camera | Setting | Real fps | CPU | JPEG size |
|---|---|---|---|---|
| MX Brio | 640×360 @ 30 fps | 30.0 | 0.3 % | 50 KB |
| MX Brio | 1280×720 @ 30 fps | 30.0 | 0.7 % | 208 KB |
| MX Brio | 1280×720 @ 60 fps | 30.0 | 0.9 % | 217 KB |
| MX Brio | 1920×1080 @ 30 fps | 30.0 | 1.1 % | 509 KB |
| AI Camera | 1014×760 @ 30 fps | 30.0 | 2.4 % | 233 KB |
| AI Camera | 2028×1520 @ 30 fps | 30.0 | 5.0 % | 690 KB |
| AI Camera | 4056×3040 @ 10 fps | 10.0 | 6.0 % | 2917 KB |

![File size for each resolution](images/teil-e-chart-resolution.png)

### 3.2 Image quality

The images show the same small part of the scene (the centre) for each resolution, enlarged to the same size.

![MX Brio in three resolutions](images/teil-e-resolution-mxbrio1.jpg)

*MX Brio: at 640×360 the tree is blurred, at 1920×1080 single twigs are visible.*

![AI Camera in three resolutions](images/teil-e-resolution-aicam.jpg)

*AI Camera: 4056×3040 is clearly the sharpest.*

### 3.3 Storage

With one image per second and camera, the images of all three cameras need:

| AI Camera setting | Data per second | Data per day | 109 GB are full after |
|---|---|---|---|
| 2028×1520 | 1.7 MB | 148 GB | about 18 hours |
| 4056×3040 | 3.9 MB | 340 GB | about 8 hours |

109 GB is the free space of the flash drive (119 GB) minus the 10 GB that the cleanup always keeps free. After that, the cleanup from Part D deletes the oldest images. The images are larger than in Part D because the outdoor scene has more details.

### 3.4 Choice of resolution

- **MX Brio: 1920×1080.** This is the highest resolution that the webcam offers over USB 2.0.
- **AI Camera: two options.** The final choice depends on what the detection model (Task 2) needs.

| | 2028×1520 @ 30 fps (current setting) | 4056×3040 @ 10 fps |
|---|---|---|
| Advantage | 30 fps, easier to follow a fast drone, smaller files | Sharper, a distant drone has twice as many pixels in width |
| Disadvantage | Fewer details | Only 10 fps, files about 4 times as large |
| Drone of 35 cm at a distance of 50 m (calculated) | about 12 pixels wide | about 25 pixels wide |

## 4. Frame rate

**Question:** Do we really get the frame rate that we request?

- **In daylight:** yes, 30 fps with all tested resolutions, except for the full resolution of the AI Camera (10 fps, which is its limit).
- **60 fps:** the MX Brio accepts 1280×720 @ 60 fps, but delivers only 30 fps in our setup, even with a short exposure time of 10 ms.
- **In low light:** the frame rate of the MX Brio drops, because it exposes each image longer:

| Situation | Exposure time | Real fps |
|---|---|---|
| Daylight, automatic | 2 ms | 30.0 |
| Evening, automatic | 62.5 ms | 20.0 |
| Evening, fixed | 10 ms | 30.0 |

**Why it matters:** a drone that flies at 10 m/s moves about 33 cm between two images at 30 fps, but 1 m at 10 fps.

## 5. USB bandwidth

**Question:** Do the two webcams slow each other down?

**Method:** `measure_usb.py` reads the video data directly from the webcams and counts frames and bytes. The exposure time was fixed to 10 ms, so that low light does not reduce the frame rate. Both webcams run with USB 2.0 (480 Mbit/s).

The Raspberry Pi 5 has two USB controllers. In the normal setup (both blue ports), each webcam has its own controller. For the comparison, one webcam was moved to a black port, so that both webcams share one controller.

| Setup | Format | fps per webcam | Data rate per webcam |
|---|---|---|---|
| 1 webcam | MJPG 1920×1080 | 30.1 | 10 Mbit/s |
| 2 webcams, own controllers | MJPG 1920×1080 | 30.0 / 30.0 | 10 / 10 Mbit/s |
| 2 webcams, one shared controller | MJPG 1920×1080 | 30.0 / 30.1 | 10 / 10 Mbit/s |
| 1 webcam | uncompressed 848×480 | 29.3 | 191 Mbit/s |
| 2 webcams, own controllers | uncompressed 848×480 | 29.2 / 29.3 | 190 / 191 Mbit/s |
| 2 webcams, one shared controller | uncompressed 848×480 | 29.3 / 29.3 | 191 / 191 Mbit/s |

![Data rate on one USB controller](images/teil-e-chart-usb.png)

**Result:**
- The frame rate stays the same with one or two webcams, also on a shared controller.
- Compression is important: uncompressed 1920×1080 at 30 fps would need about 995 Mbit/s (calculated), which is more than twice the USB 2.0 limit.
- We keep both webcams in the blue ports, so each one has its own controller.

**Limits:** The MJPG data rate depends on the scene. 10 Mbit/s was measured with a dark image. With a brighter indoor scene it was about 40 Mbit/s (at 24 fps), which is still far below the limit.

## 6. Exposure settings

**Question:** Which exposure time is best to see a drone in the sky?

**Method:** `measure_exposure.py` takes images with automatic exposure and with fixed times from 0.5 ms to 100 ms, without additional amplification for the fixed times. *Overexposed* is the share of pixels that are almost white (brightness 250 or more).

### 6.1 Daylight (cloudy)

| Setting | MX Brio: brightness / overexposed / fps | AI Camera: brightness / overexposed / fps |
|---|---|---|
| automatic | 108 / 0.7 % / 30.0 (2.0 ms) | 103 / 2.3 % / 30.0 (5.3 ms) |
| 0.5 ms | 61 / 0.0 % / 30.0 | 20 / 0.0 % / 30.0 |
| 2 ms | 99 / 0.3 % / 30.0 | 58 / 0.0 % / 30.0 |
| 10 ms | 144 / 0.8 % / 30.0 | 134 / 14.7 % / 30.0 |
| 30 ms | 174 / 12.6 % / 24.0 | 189 / 32.6 % / 30.0 |
| 100 ms | 184 / 30.0 % / 17.1 | 236 / 60.7 % / 9.9 |

![Effect of the exposure time in daylight](images/teil-e-chart-exposure.png)

![MX Brio in daylight](images/teil-e-exposure-bright-mxbrio1.jpg)

![AI Camera in daylight](images/teil-e-exposure-bright-aicam.jpg)

*With 100 ms the sky is white and thin branches disappear. A small drone would disappear as well.*

### 6.2 Evening

| Setting | MX Brio: brightness / fps | AI Camera: brightness / fps |
|---|---|---|
| automatic | 30 / 20.0 (62.5 ms) | 7 / 30.0 (33 ms, 16× amplification) |
| 0.5 ms | 16 / 30.0 | 0 / 30.0 |
| 2 ms | 16 / 30.0 | 0 / 30.0 |
| 10 ms | 16 / 30.0 | 0 / 30.0 |
| 30 ms | 16 / 24.0 | 0 / 30.0 |
| 100 ms | 16 / 17.1 | 1 / 9.9 |

*For the MX Brio, a brightness of 16 is a completely black image.*

![MX Brio in the evening](images/teil-e-exposure-dark-mxbrio1.jpg)

![AI Camera in the evening](images/teil-e-exposure-dark-aicam.jpg)

**Result:**
- **Daylight:** automatic exposure is the best choice. It selects short times, the sky is not overexposed, and we keep 30 fps. Short times also reduce motion blur: a drone at 10 m/s moves only 2 cm in 2 ms, but 1 m in 100 ms.
- **Evening:** only automatic exposure shows anything at all. Reliable drone detection is realistic only in daylight.

**Limits:** The cameras were aligned again between the evening and the daylight measurement, so the two scenes are not exactly the same.

## 7. Field of view

**Question:** How wide is the area that each camera sees?

| Camera | Horizontal | Vertical | Source |
|---|---|---|---|
| MX Brio | about 74° | about 46° | own measurement |
| AI Camera | 66° ± 3° | 52.3° ± 3° | [data sheet values](https://www.waveshare.com/raspberry-pi-ai-camera.htm) |

**Method for the MX Brio:** The manufacturer lists [three possible values](https://www.logitech.com/en-ph/shop/p/mx-brio-4k-webcam) (90°, 78° or 65° diagonal), so the active value had to be measured. An A4 sheet (21.0 × 29.7 cm) was placed on a wall at a distance of 1 m. In the image, the sheet takes up about 14 % of the width, so the whole image shows about 1.51 m of the wall:

```
horizontal field of view = 2 · arctan((1.51 m / 2) / 1 m) ≈ 74°
```

This is closest to the 78° setting (about 70° horizontal). A difference of a few degrees is normal for this simple method.

## 8. Power consumption

*To be added.* The power consumption will be measured with an external power meter between the power supply and the Raspberry Pi, with 0, 1, 2 and 3 active cameras.

## 9. Problems and solutions

| Problem | Reason | Solution |
|---|---|---|
| Distant objects were blurred in the MX Brio images | The autofocus focused on the net in front of the window | Fixed focus at a far distance: `"focus": 0` in `config.json`, set by `capture.py` at every start |
| MX Brio delivered only 20 fps in the evening | Automatic exposure uses long times in low light | Fixed exposure time (10 ms) for the USB measurement; normal operation in daylight |
| MX Brio delivered 25 instead of 30 fps | Anti-flicker setting had been changed to 50 Hz | Keep the default setting of 60 Hz |

## 10. Chosen settings

| Setting | MX Brio (2×) | AI Camera |
|---|---|---|
| Resolution | 1920×1080 | 2028×1520 (to be confirmed with Task 2) |
| Frame rate | 30 fps | 30 fps |
| Exposure | automatic | automatic |
| Focus | fixed, far distance | set mechanically at the lens |
| Connection | one blue USB port each | camera connector (CSI) |

## 11. Repeat the measurements

Stop the capture program first, because each camera can only be used by one program at a time.

```bash
cd ~/cloud-computing-group4-ws2627
python3 sensor-node/measure_load.py             # about 11 minutes
python3 sensor-node/measure_resolution.py       # about 3 minutes
python3 sensor-node/measure_usb.py blue         # both webcams in the blue ports
python3 sensor-node/measure_usb.py black        # one webcam in the free black port
python3 sensor-node/measure_exposure.py bright  # or: dark
```

| File | Content |
|---|---|
| `sensor-node/measure_*.py` | measuring programs |
| `sensor-node/measurements/*.csv` | measured values |
| `sensor-node/live_view.py` | live view of all cameras in the browser, to align the cameras |
