# Task 6 – Automatic Camera Control and Object Tracking

Part of the Group 4 drone-detection edge computing project (Cloud Computing WS2627, Frankfurt UAS).

## Purpose

Task 6 points a pan-tilt mount at drones detected by the stationary overview cameras (Task 1/2).
The first stage uses a **low-power laser pointer** on the mount instead of a camera, so pointing
accuracy can be measured by detecting the laser dot on a wall. Later stages add the tracking
camera and, optionally, the table-tennis-ball countermeasure demonstrator.

## Architecture (planned)

```
Overview webcams ──> Detection (Task 2, Pi 5) ──> task6 controller (Python, Pi 5)
                                                        │ USB serial
                                                        v
                                           Pico 2 W firmware ──> pan/tilt servos + laser
                                                        │
                        MQTT (status/commands) <────────┘  (via the Task 3 backend)
```

## Folder layout

| Folder      | Contents                                              |
|-------------|-------------------------------------------------------|
| `firmware/` | Raspberry Pi Pico 2 W code (servos, laser, serial protocol) |
| `pi/`       | Python controller running on the Raspberry Pi 5 (see below) |
| `config/`   | Example configuration (copy and adapt locally)        |
| `docs/`     | Design notes, experiments, measurements, results      |

## Hardware (laser stage)

- Raspberry Pi Pico 2 W microcontroller (from the team case)
- 2x Miuzei MS18 micro servo 9g (from the team case)
- Adafruit mini pan-tilt kit
- Laser module, Class 1/2 (≤ 1 mW)
- 5 V for the servos: USB VBUS for first tests, separate supply (shared ground) later

## Safety

- The laser (Class 2, ≤ 1 mW) is used **indoors only** and never switched on outdoors or aimed at people.
- The firmware hard-limits tilt to ≥ 78° (servo angle); below that the servos collide and overheat.
- If the controller stops sending commands, a watchdog switches the laser off and parks the mount.

## Setup

- Firmware: `firmware/task6_pan_tilt/` (Arduino IDE 2, Pico core by Earle Philhower, board *Raspberry Pi Pico 2W*)
- Controller: `pip install -r pi/requirements.txt`
- Wiring: pan servo GP14, tilt servo GP15, laser GP16 (via transistor), servos on VBUS/GND
- Mount calibration (servo limits): [docs/calibration.md](docs/calibration.md)
- Camera calibration with the laser: [docs/camera-calibration.md](docs/camera-calibration.md)
- Protocol: [docs/serial-protocol.md](docs/serial-protocol.md)

### Python modules (`pi/`)

| File | Purpose |
|---|---|
| `pantilt.py` | Library: serial link, simulator, `PanTilt.aim(az, el)`, laser, park |
| `camera_model.py` | Pixel ↔ direction conversion (pinhole + distortion) and calibration fit |
| `camera.py` | Webcam access, simulated camera, laser dot detection |
| `task6_cli.py` | Console, self-test, aim patterns |
| `calibrate_camera.py` | Automatic camera calibration + pointing-accuracy measurement |
| `aim_at_click.py` | Click in the live image, the laser points there |
| `tests/` | Unit tests: `python -m unittest discover tests` (in `pi/`) |

## How to run

```bash
python pi/task6_cli.py --sim --selftest          # no hardware: simulator self-test
python pi/task6_cli.py --list                    # list serial ports
python pi/task6_cli.py --port COM5               # interactive console
python pi/task6_cli.py --port COM5 --selftest    # hardware self-test, log in docs/test-logs/
python pi/task6_cli.py --port COM5 --pattern     # aim the laser at a set of directions
python pi/task6_cli.py --port COM5 --pattern config/pattern-example.csv --dwell 3

python pi/calibrate_camera.py --sim                                  # calibration demo, no hardware
python pi/calibrate_camera.py --port COM5 --camera 0 --name mxbrio1  # real calibration
python pi/aim_at_click.py --port COM5 --camera 0 --name mxbrio1      # click to aim
```

## Status

- [x] Hardware: Pico 2 W, MS18 servos, Adafruit pan-tilt kit, laser
- [x] Firmware: servo control, laser, tilt limits, park, watchdog (tested on hardware); AIM in real directions (to confirm on hardware)
- [x] Mount calibration: park 103/78, tilt 78–165 (horizontal), pan 5–175
- [x] Controller console with simulator, self-test, aim patterns
- [x] Camera model + automatic laser calibration + click-to-aim (tested in simulation)
- [ ] Camera calibration on the real MX Brio + accuracy measurement
- [ ] Run on the Pi 5 sensor node
- [ ] Interface with Task 2 (live detections) and tracker
- [ ] Tracking camera on the mount
