# Part D – Local Buffering of Images and Events

**Task 1 – Sensor node & cameras** · Author: Nisrine El Youncha · Date: December 2026

## Goal

The course requires the sensor node to provide *"local buffering of images and events"*.
The sensor node must keep working on its own, even when the backend is not reachable.
In this part, the capture program from Part C was extended so that it:

1. stores all images on the 128 GB flash drive instead of the SD card,
2. sorts the images into one folder per camera and day,
3. writes every event (camera started, image saved, camera error, images deleted) to a small log file,
4. deletes the oldest images automatically when the flash drive is almost full,
5. starts automatically when the Raspberry Pi boots.

At the end, a reboot test shows that everything comes back without any manual step.

## Overview

| Item | Value |
|---|---|
| Storage device | Raspberry Pi Flash Drive USB 3.0, 128 GB (black USB 2.0 port of the Pi 5) |
| File system | ext4, label `sensordata` |
| Mount point | `/mnt/sensordata` (mounted at boot via `/etc/fstab`) |
| Images | `/mnt/sensordata/captures/<camera>/<YYYY-MM-DD>/<camera>_<timestamp>.jpg` |
| Events | `/mnt/sensordata/events/<YYYY-MM-DD>.jsonl` (one JSON line per event) |
| Cleanup | below 10 GB free → delete oldest images until 15 GB are free |
| Autostart | systemd service `sensor-node` |
| Code | `sensor-node/capture.py`, `sensor-node/config.json`, `sensor-node/sensor-node.service` |

## 1. Flash drive

### 1.1 Which port?

The flash drive has a USB-A plug. The two blue USB 3.0 ports are already used by the two webcams.
The webcams must stay in these ports because `capture.py` finds them by their fixed USB path (see Part C).
The flash drive is therefore connected to one of the **black USB 2.0 ports**.
USB 2.0 is fast enough: all three cameras together write only about 0.9 MB/s (see section 2.3).

### 1.2 Check that the Pi detects the drive

```bash
lsblk -o NAME,SIZE,FSTYPE,LABEL,MOUNTPOINT
```

The flash drive appears as `sda` with one partition `sda1` (119.6 GB). From the factory it was formatted with **exFAT**.

### 1.3 Format with ext4

The drive was empty (only the Windows folder `System Volume Information`), so it was reformatted with ext4:

```bash
sudo umount /media/group4/4A21-0000      # the desktop had mounted it automatically
sudo mkfs.ext4 -L sensordata /dev/sda1    # answer "y" to "Proceed anyway?"
```

> ⚠️ Make sure to use `/dev/sda1`. `mmcblk0` is the SD card with the operating system.

**Why ext4 instead of exFAT?**

- ext4 is the native Linux file system and can be mounted reliably at every boot.
- ext4 has a journal, so a sudden power loss damages fewer files. This matters for a buffer that writes all the time.
- Disadvantage: Windows cannot read the drive directly. This is not needed, because images are copied from the Pi over the network (`scp` or browser).

### 1.4 Mount at every boot

A fixed mount point is created and the drive is added to `/etc/fstab`. The drive is identified by its **UUID**, because the name `sda1` can change when devices are plugged in a different order.

```bash
sudo mkdir -p /mnt/sensordata
sudo cp /etc/fstab /etc/fstab.bak          # backup
echo 'UUID=<uuid-of-sda1>  /mnt/sensordata  ext4  defaults,nofail,noatime  0  2' | sudo tee -a /etc/fstab
sudo systemctl daemon-reload
sudo mount -a                               # no output = fstab line is correct
df -h /mnt/sensordata
```

The UUID is shown by `mkfs.ext4` or by `lsblk -o NAME,UUID`.

| Option | Meaning |
|---|---|
| `nofail` | The Pi still boots normally if the flash drive is missing. |
| `noatime` | The drive does not store the last access time of every file → fewer writes, longer life. |

![fstab entry and mounted flash drive](images/teil-d-flashdrive-mounted.png)

*The last fstab line mounts the flash drive at `/mnt/sensordata`. `mount -a` shows no error, and `df -h` shows `/dev/sda1` with 118G (112G free).*

> Note: `df -h` shows 112G free, while Python reports about 119 GB. `df -h` uses 1 GiB = 1,073,741,824 bytes, the program uses 1 GB = 1,000,000,000 bytes.

### 1.5 Write permission

After formatting, the drive belongs to `root`. The capture program runs as user `group4`, so the owner is changed:

```bash
sudo chown group4:group4 /mnt/sensordata
touch /mnt/sensordata/test.txt     # test without sudo
ls -l /mnt/sensordata
rm /mnt/sensordata/test.txt
```

![Write test on the flash drive](images/teil-d-flashdrive-write-test.png)

*`test.txt` belongs to `group4`, so the program can write to the drive. `lost+found` is created by ext4 and stays owned by root.*

## 2. Folder structure

### 2.1 Structure

```
/mnt/sensordata/
├── captures/
│   ├── mxbrio1/
│   │   └── 2026-12-10/
│   │       └── mxbrio1_2026-12-10_20-43-55-371.jpg
│   ├── mxbrio2/
│   │   └── 2026-12-10/ ...
│   └── aicam/
│       └── 2026-12-10/ ...
└── events/
    └── 2026-12-10.jsonl
```

### 2.2 Why one folder per camera and day?

- **Clear:** an image is easy to find, e.g. "camera 1 on 10 December" → `captures/mxbrio1/2026-12-10/`.
- **Fast:** with 1 image per second, each camera produces about 86,400 images per day. One folder per day keeps the number of files per folder limited.
- **Easy cleanup:** the oldest images are always in the oldest day folder.
- **Per camera first:** in Part E the cameras are compared with each other, so it is practical to have all images of one camera together.

### 2.3 Storage needed

Measured file sizes (JPEG quality 90): about **380 KB** per AI Camera image (2028×1520) and about **260 KB** per MX Brio image (1920×1080).

| | All 3 cameras together |
|---|---|
| per second | ≈ 0.9 MB |
| per hour | ≈ 3.3 GB |
| per day | ≈ 78 GB |

The flash drive (about 119 GB free) would be **full after about 1.5 days**. This is why automatic cleanup is needed (section 4).

### 2.4 Changes in the code

`config.json`:

```json
"output_dir": "/mnt/sensordata/captures",
"events_dir": "/mnt/sensordata/events",
```

`capture.py`, function `save()`: the day folder is taken from the timestamp of the image and created if it does not exist yet. At midnight a new folder is created automatically.

```python
now = datetime.now()
stamp = timestamp(now)                                  # e.g. 2026-12-10_20-43-55-371
day_dir = os.path.join(self.out_dir, stamp[:10])        # e.g. .../aicam/2026-12-10
os.makedirs(day_dir, exist_ok=True)
path = os.path.join(day_dir, f"{self.cam_name}_{stamp}.jpg")
```

![Folder structure on the flash drive](images/teil-d-folder-structure.png)

*Each camera has its own folder with a day folder inside. The images are saved exactly one second apart.*

## 3. Events

### 3.1 Format

Events are stored as **JSON Lines** (`.jsonl`): one line per event, one file per day.

```json
{"time": "2026-12-10T21:02:44.953", "type": "camera_started", "camera": "aicam", "device": "camera 0 (imx500)", "width": 2028, "height": 1520, "fps": 30}
{"time": "2026-12-10T21:02:46.956", "type": "image_saved", "camera": "aicam", "image": "captures/aicam/2026-12-10/aicam_2026-12-10_21-02-46-956.jpg", "width": 2028, "height": 1520, "bytes": 381364}
```

| Type | When | Extra fields |
|---|---|---|
| `camera_started` | a camera was opened successfully | `device`, `width`, `height`, `fps` |
| `image_saved` | an image was saved | `image` (path relative to `/mnt/sensordata`), `width`, `height`, `bytes` |
| `camera_error` | a camera could not be opened or an image could not be saved | `error` |
| `images_deleted` | the cleanup deleted old images (camera = `sensor-node`) | `count`, `free_gb` |

### 3.2 Why JSON Lines?

- New events are simply appended at the end of the file.
- If the power fails, at most the last line is damaged, not the whole file.
- Each line is a complete JSON object and can later be sent to the backend (Task 3) as one message, or used for monitoring (Task 4).

All camera threads write to the same file, so writing is protected by a lock (`events_lock`).

### 3.3 Test

```bash
python3 capture.py                 # run ~30 s, stop with Ctrl+C
head -n 5 /mnt/sensordata/events/2026-12-10.jsonl
grep -c image_saved /mnt/sensordata/events/2026-12-10.jsonl
```

![Example of the event file](images/teil-d-events-example.png)

*First the three `camera_started` events, then `image_saved` events. 96 `image_saved` lines = 3 cameras × 32 images, so every saved image has exactly one event.*

## 4. Automatic cleanup

### 4.1 Rule

A separate cleanup thread (`Cleaner` in `capture.py`) checks the free space **every 60 seconds**:

- More than **10 GB** free → nothing happens.
- Less than **10 GB** free → the **oldest images are deleted first** until **15 GB** are free again. Empty day folders are removed. An `images_deleted` event is written.
- Event files older than **30 days** are deleted.

Two limits (10 GB and 15 GB) are used so that the program does not delete a few images every minute, but cleans up a larger block less often. The newest images are always kept, like a dashcam.

All limits are in `config.json` and can be changed without touching the code:

```json
"min_free_gb": 10,
"target_free_gb": 15,
"keep_events_days": 30,
"cleanup_interval_s": 60,
```

### 4.2 Test

The flash drive had about 119 GB free, so normally the cleanup would only start after about 1.5 days.
For the test, a **copy of the configuration** was created with limits just above the current free space.
The real `config.json` was not changed.

```bash
python3 -c "import json,shutil; c=json.load(open('config.json')); free=shutil.disk_usage('/mnt/sensordata').free/1e9; c['min_free_gb']=round(free+0.005,3); c['target_free_gb']=round(free+0.015,3); json.dump(c,open('/tmp/test-config.json','w'),indent=2)"
find /mnt/sensordata/captures -name "*.jpg" | wc -l       # before
python3 capture.py --config /tmp/test-config.json
find /mnt/sensordata/captures -name "*.jpg" | wc -l       # after
```

![Cleanup test](images/teil-d-cleanup-test.png)

*Before the test there were 171 images. The cleanup deleted only the 80 oldest images and stopped when the target (119.308 GB free) was reached. The cameras kept running at 30 fps with 0 errors. 199 at the end = 91 remaining + 108 new images.*

A first test with a larger margin (60 MB) deleted **all** images, because the images on the drive were smaller in total than the space to be freed. This is the expected behaviour when the target cannot be reached.

## 5. Autostart with systemd

### 5.1 Why?

A sensor node must work without anyone sitting next to it. After a power cut or a crash, the capture program must start again by itself. This is also needed for the failure scenarios of Task 4.

### 5.2 Service file

`sensor-node/sensor-node.service`:

```ini
[Unit]
Description=Sensor node capture program (Task 1, group 4)
# Start only when the flash drive is mounted, so images never go to the SD card
RequiresMountsFor=/mnt/sensordata

[Service]
Type=simple
User=group4
WorkingDirectory=/home/group4/cloud-computing-group4-ws2627/sensor-node
ExecStart=/usr/bin/python3 -u /home/group4/cloud-computing-group4-ws2627/sensor-node/capture.py
# Restart the program 10 s after it stopped or crashed
Restart=always
RestartSec=10

[Install]
WantedBy=multi-user.target
```

| Setting | Meaning |
|---|---|
| `RequiresMountsFor=/mnt/sensordata` | The program only starts when the flash drive is mounted. Without the drive it does not start, so images never fill the SD card. |
| `User=group4` | The program runs as a normal user, not as root. |
| `Restart=always`, `RestartSec=10` | If the program stops or crashes, systemd starts it again after 10 seconds. |
| `WantedBy=multi-user.target` | Start during normal boot. |

### 5.3 Install and use

```bash
sudo cp ~/cloud-computing-group4-ws2627/sensor-node/sensor-node.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now sensor-node      # enable autostart and start now
systemctl status sensor-node --no-pager
```

| Command | Effect |
|---|---|
| `sudo systemctl enable --now sensor-node` | enable autostart and start now |
| `sudo systemctl start sensor-node` | start once, without autostart |
| `sudo systemctl stop sensor-node` | stop |
| `sudo systemctl disable --now sensor-node` | disable autostart and stop |
| `journalctl -u sensor-node -b --no-pager -o cat \| tail -n 20` | show the output of the program |

> During development the autostart is **disabled**, because manual tests (e.g. in Part E) need the cameras and would fail if the service already uses them. For the demo and real operation it is enabled again.

## 6. Reboot test

The Pi was restarted with `sudo reboot`. After the restart, **nothing was typed** on the Pi. Only these checks were made:

```bash
date; df -h /mnt/sensordata; systemctl is-active sensor-node
journalctl -u sensor-node -b --no-pager -o cat | tail -n 6
```

![Reboot test](images/teil-d-reboot-test.png)

*After the reboot: the time is correct, the flash drive is mounted again at `/mnt/sensordata`, the service is `active`, and all three cameras run at 30 fps with 0 errors.*

**Result:** flash drive, capture program and all cameras come back automatically after a reboot. ✅

> The Pi 5 has no battery for its real-time clock. It needs internet (NTP) after every start to get the correct time. The correct time is important for the timestamps and the day folders.

## 7. Network: Wi-Fi as second connection

So far the Pi was only online through a network cable to the laptop (Windows internet sharing). To make the sensor node more independent, the Pi was additionally connected to the Wi-Fi of the building (signal at the Pi about −64 to −67 dBm, medium).

```bash
sudo nmcli --ask device wifi connect '<SSID>'     # --ask: password is not stored in the shell history
```

- The cable has priority (route metric 100), Wi-Fi is the backup (metric 600).
- Test without cable (run in the background, then cable unplugged): `ip -4 route get 8.8.8.8` → `dev wlan0`, ping 5/5, HTTP 200.

## 8. Problems and solutions

| Problem | Cause | Solution |
|---|---|---|
| Two lines merged into one when pasting code into `nano` | Copy & paste in the terminal lost a line break | Fixed with `sed`, checked with `python3 -m py_compile capture.py` |
| AI Camera delivered 0 fps when started as a service (`Remote I/O error`, `Failed to queue buffer for CFE Image`) | After many starts and stops in one evening, the camera was in a hanging state | A reboot fixed it; after the reboot all three cameras worked. Idea for later: a watchdog that restarts the program if a camera delivers no images for 30 s |
| Wi-Fi did not reconnect after a short drop (`no-secrets`) | Weak signal; after one failed attempt NetworkManager gave up | `sudo nmcli connection modify '<SSID>' connection.autoconnect-retries 0 connection.auth-retries 10` (never give up, more authentication attempts) |
| Pi sometimes offline when the network cable is unplugged | Wi-Fi signal at the Pi is only medium | Still open. For now the Pi stays connected to the laptop by cable. Later: better position or cable to the cluster switch |

## 9. Files in the repository

| File | Content |
|---|---|
| `sensor-node/capture.py` | capture program with day folders, events and cleanup thread |
| `sensor-node/config.json` | settings (cameras, storage paths, cleanup limits) |
| `sensor-node/sensor-node.service` | systemd service for autostart |
