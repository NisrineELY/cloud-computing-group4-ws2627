# Part C – Capture Program

**Goal:** A Python program on the Raspberry Pi 5 continuously captures images from all three cameras (2× Logitech MX Brio via USB, 1× Raspberry Pi AI Camera via CSI) and saves each image with a timestamp and the camera name.

**Status:** Done (10.12.2026). Code in `sensor-node/` on branch `task1-sensor-node`.

---

## 1. Preparation

### 1.1 Internet connection and system clock

The Pi gets its internet connection from the Windows laptop via Ethernet (Windows Internet Connection Sharing, see Part A). At the start of Part C, the system clock was wrong (it still showed the date of the last shutdown), and `timedatectl` showed `System clock synchronized: no`.

The real cause was **no internet connection**: Windows had turned off connection sharing, so the Pi had no IPv4 address (`ip -4 addr show eth0` was empty, `ping -4 8.8.8.8` → `Network is unreachable`).

**Fix:**
1. On the laptop: `ncpa.cpl` → Wi-Fi adapter → Properties → Sharing → turn sharing off and on again, select "Ethernet 5".
2. Restart the Pi: `sudo reboot`.
3. Check: `ip -4 addr show eth0` now shows `192.168.137.x`, and `timedatectl` shows `System clock synchronized: yes`.

The Pi 5 has a real-time clock but no battery, so it loses the time when it is switched off. It needs internet after every start to set the correct time. We also set the German national time servers (PTB) as NTP servers:

```bash
sudo mkdir -p /etc/systemd/timesyncd.conf.d
printf '[Time]\nNTP=ptbtime1.ptb.de ptbtime2.ptb.de\n' | sudo tee /etc/systemd/timesyncd.conf.d/ptb.conf
sudo systemctl restart systemd-timesyncd
```

### 1.2 apt over IPv4 only

Only IPv4 works in our network. To avoid adding `-o Acquire::ForceIPv4=true` to every apt command, we set it permanently:

```bash
echo 'Acquire::ForceIPv4 "true";' | sudo tee /etc/apt/apt.conf.d/99force-ipv4
```

### 1.3 Python libraries

```bash
sudo apt update
sudo apt install -y python3-opencv python3-picamera2
python3 -c "import cv2; import picamera2; print('OpenCV', cv2.__version__); print('Picamera2 ok')"
```

| Library | Version | Used for |
|---|---|---|
| OpenCV (`python3-opencv`) | 4.10.0 | USB webcams (MX Brio) |
| Picamera2 (`python3-picamera2`) | from Raspberry Pi OS | AI Camera (IMX500) |

### 1.4 Camera memory (CMA)

With both webcams running, the AI Camera failed to start (`Failed to queue buffer for CFE Image`, see section 6). The reason was the small default memory area for camera buffers (CMA, 64 MB). We increased it to 256 MB:

```bash
echo "dtoverlay=cma,cma-256" | sudo tee -a /boot/firmware/config.txt
sudo reboot
grep -i cma /proc/meminfo   # CmaTotal: 262144 kB
```

---

## 2. Files

All files are in the folder `sensor-node/` of the repository.

| File | Purpose |
|---|---|
| `test_one_camera.py` | Test: 5 images from one USB webcam (OpenCV) |
| `test_ai_camera.py` | Test: 5 images from the AI Camera (Picamera2) |
| `capture.py` | Capture program for all cameras |
| `config.json` | Settings (resolution, frame rate, interval, …) |

Images are **not** stored in Git (team guideline: no large files in Git). They are saved on the Pi in `~/captures/`.

---

## 3. Configuration (`config.json`)

```json
{
  "output_dir": "~/captures",
  "interval_s": 1.0,
  "jpeg_quality": 90,
  "stats_interval_s": 10,
  "cameras": [
    {"name": "mxbrio1", "type": "usb", "device": "/dev/v4l/by-path/*xhci-hcd.1-usb-*index0",
     "width": 1920, "height": 1080, "fps": 30, "enabled": true},
    {"name": "mxbrio2", "type": "usb", "device": "/dev/v4l/by-path/*xhci-hcd.0-usb-*index0",
     "width": 1920, "height": 1080, "fps": 30, "enabled": true},
    {"name": "aicam", "type": "picamera", "model": "imx500",
     "width": 2028, "height": 1520, "fps": 30, "enabled": true}
  ]
}
```

| Setting | Meaning |
|---|---|
| `output_dir` | Folder for the images (one subfolder per camera) |
| `interval_s` | Save one image every N seconds per camera |
| `jpeg_quality` | JPEG quality 0–100 |
| `stats_interval_s` | Print a status line every N seconds |
| `cameras[].name` | Camera name, used in folder and file names |
| `cameras[].type` | `usb` (OpenCV) or `picamera` (Picamera2) |
| `cameras[].device` | USB webcams: fixed USB path (pattern) |
| `cameras[].model` | CSI camera: sensor model (`imx500` = AI Camera) |
| `cameras[].width/height/fps` | Requested resolution and frame rate |
| `cameras[].enabled` | `false` = camera is skipped |

Resolution and frame rate can be changed here without touching the code (needed for the measurements in Part E).

---

## 4. How the program works

- **One thread per camera:** all cameras run in parallel.
- **Finding the cameras:**
  - USB webcams are found by their **fixed USB path** (`/dev/v4l/by-path/...`), not by `/dev/videoN`. The `videoN` numbers change after a reboot or when the AI Camera is connected (we saw video8/video10 before and video0/video2 after a reboot).
  - The AI Camera is found by its sensor model (`imx500`).
- **Continuous reading:** each camera reads frames all the time. This lets the program measure the **real frame rate**. Only one frame per `interval_s` is saved.
- **Webcams:** MJPG format; frames are only decoded (`grab`/`retrieve`) when they are saved, which saves CPU.
- **AI Camera:** video configuration with `RGB888` frames.
- **Warm-up:** no images are saved during the first 2 seconds, so the auto exposure can settle.
- **File names:** `<camera>_<YYYY-MM-DD_HH-MM-SS-mmm>.jpg`, e.g. `aicam_2026-12-10_09-34-30-286.jpg`.
- **Status line:** every 10 seconds the real fps, saved images and errors per camera.
- **Fault tolerance:** if one camera is missing or fails, it is marked `STOPPED` and the other cameras continue.
- **Stop:** `Ctrl+C` (or `SIGTERM`) stops all cameras cleanly.

---

## 5. Running the program

```bash
cd ~/cloud-computing-group4-ws2627
python3 sensor-node/capture.py
# optional: python3 sensor-node/capture.py --config /path/to/config.json
```

Example output (all 3 cameras):

```
Capture running. Stop with Ctrl+C.
[mxbrio1] /dev/video2: 1920x1080 @ 30 fps
[aicam] camera 0 (imx500): 2028x1520 @ 30 fps
[mxbrio2] /dev/video0: 1920x1080 @ 30 fps
09:34:02 | mxbrio1: 25.9 fps, 8 saved, 0 err | mxbrio2: 25.6 fps, 8 saved, 0 err | aicam: 27.3 fps, 8 saved, 0 err
09:34:12 | mxbrio1: 29.5 fps, 18 saved, 0 err | mxbrio2: 29.1 fps, 18 saved, 0 err | aicam: 30.1 fps, 18 saved, 0 err
09:34:22 | mxbrio1: 29.5 fps, 28 saved, 0 err | mxbrio2: 29.0 fps, 28 saved, 0 err | aicam: 30.0 fps, 28 saved, 0 err
09:34:32 | mxbrio1: 29.6 fps, 38 saved, 0 err | mxbrio2: 29.1 fps, 38 saved, 0 err | aicam: 30.0 fps, 38 saved, 0 err
^CCapture stopped.
```

![Capture program running](images/teil-c-capture-running.png)

Saved images (one folder per camera, one image per second):

![Captures folder](images/teil-c-captures-folder.png)

**Viewing the images from the laptop:** start a simple web server on the Pi and open it in the browser:

```bash
cd ~/captures && python3 -m http.server 8000
# Browser on the laptop: http://g4-sensor-node.local:8000  (stop with Ctrl+C)
```

---

## 6. Results

### 6.1 Frame rates (all 3 cameras at the same time)

| Camera | Requested | Measured | Saved | Errors |
|---|---|---|---|---|
| MX Brio 1 (USB 2.0, MJPG) | 1920×1080 @ 30 fps | ≈ 29.5 fps | 1 image/s | 0 |
| MX Brio 2 (USB 2.0, MJPG) | 1920×1080 @ 30 fps | ≈ 29.0 fps | 1 image/s | 0 |
| AI Camera (CSI) | 2028×1520 @ 30 fps | ≈ 30.0 fps | 1 image/s | 0 |

The first status line is slightly lower (25–27 fps) because the cameras are still starting. In Part B (separate tools) the two webcams reached 31 and 24 fps together; with this program both reach about 29 fps. Detailed measurements (CPU load, temperature, USB bandwidth) follow in Part E.

### 6.2 Test images

| MX Brio 1 | AI Camera |
|---|---|
| ![MX Brio 1 test image](images/teil-c-mxbrio1-test.jpg) | ![AI Camera test image](images/teil-c-aicam-test.jpg) |

- **MX Brio:** good exposure, but the autofocus focuses on the insect net in front of the window, so the sky and trees are blurred.
- **AI Camera:** fixed focus at a distance, so trees and buildings are sharp and the net is barely visible. The image is tilted because the AI Camera has no mount yet.
- A dark spot (dirt or an insect on the window/net) is visible in the sky. Such spots could cause false alarms in drone detection (Task 2).
- Test images were taken through a window. The final sensor node should not look through glass (reflections, see Part F).

---

## 7. Problems and solutions

| Problem | Cause | Solution |
|---|---|---|
| Wrong system clock, `System clock synchronized: no` | Pi had no internet (Windows connection sharing was off) | Turn connection sharing off/on on the laptop, reboot the Pi |
| `apt update`: `Could not resolve 'deb.debian.org'` | Same: no internet connection | Same as above |
| AI Camera: `Failed to queue buffer for CFE Image` / `Remote I/O error`, 0 fps, but only when **both** webcams run | Camera memory (CMA) of 64 MB too small for 2 webcams + AI Camera | `dtoverlay=cma,cma-256` in `/boot/firmware/config.txt` |
| A start delay between the cameras did not help | Not a timing problem (see above) | Start delay removed again |
| `ERROR is deprecated` warning from Picamera2 | Old logging constant | Use `logging.ERROR` |
| `git commit`: `Author identity unknown` | No Git user on the Pi | `git config user.name` / `user.email` (only for this repository, because the Pi is shared hardware) |

---

## 8. Limitations and next steps

- **Storage:** images are saved on the SD card. With 3 cameras × 1 image/s, many files are created quickly. Part D moves them to the USB flash drive, adds a folder structure and deletes old images automatically.
- **No autostart yet:** the program must be started manually (Part D).
- **Focus of the MX Brio:** check whether the focus can be fixed at infinity (Part E).
- **Exposure:** bright sky may be overexposed; test in Part E.
- **Internet:** at the time of Part C, the Pi was only online when the laptop shared its connection. Connecting the Pi directly to Wi-Fi did not work at that point (unstable scan results). Wi-Fi was set up later in Part D.

---

## 9. Side note: remote access with Tailscale

For the encrypted connection between the sensor node and the backend (Task 3), Tailscale was installed on the Pi:

```bash
curl -4 -fsSL https://tailscale.com/install.sh | sh
sudo tailscale up --hostname=g4-sensor-node
```

The Pi appears as `g4-sensor-node` in the Tailscale network and is shared with the backend Pi (`backendgroup4`, Task 3). Tailscale device sharing works one way: a shared device cannot start connections to the network it is shared with, so both Pis were shared with each other.
