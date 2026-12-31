# Part F – Observation Area

Task 1 (sensor node and cameras), Group 4. Date of the setup: 31 December 2026.

## 1. Goal

The system does not have to monitor the entire sky. The task is to define and document a realistic horizontal and vertical observation area. This part describes which area our three cameras cover, how we chose it, and what limits it.

## 2. Result

| Direction | Observation area | Limited by |
|---|---|---|
| Horizontal | about **60°** | window frame (left), house wall (right) |
| Vertical | about **10° to 70°** above the horizon | buildings (bottom), top edge of the window (top) |

0° means horizontal, 90° means straight up. The angles are estimates (see section 6).

![Sketch of the observation area](images/teil-f-skizze.png)

## 3. Test location

The sensor node stands indoors on a window sill and looks through a closed window with an insect screen. This is our test location. At another location the fields of view of the cameras stay the same, but the alignment and the obstacles have to be checked again.

![Position of the cameras at the window](images/teil-f-kameraposition.jpg)

## 4. Fields of view of the cameras

| Camera | Horizontal | Vertical | Source |
|---|---|---|---|
| 2 × Logitech MX Brio (`mxbrio1`, `mxbrio2`) | about 74° | about 46° | measured in Part E |
| Raspberry Pi AI Camera (`aicam`) | 66° ± 3° | 52.3° ± 3° | data sheet |

## 5. Alignment

At the beginning, all three cameras looked in almost the same direction. Together they covered hardly more than one camera, and the house wall filled a large part of the images.

![Camera images before the alignment](images/teil-f-ausrichtung-vorher.png)

Our first idea was to place the two webcams side by side to get a wider area. A test showed that this does not help here: one webcam already covers the whole free width between the window frame and the wall. We therefore stacked the cameras vertically:

| Camera | Role | Tilt above the horizon (estimated) |
|---|---|---|
| `aicam` | bottom: buildings and trees | about 0° |
| `mxbrio2` | middle: tree tops and sky | about 29° |
| `mxbrio1` | top: open sky | about 55° to 60° |

`mxbrio1` was moved further away from the left window frame and closer to the glass, because next to the frame a large part of its image was blocked.

![Camera images after the alignment](images/teil-f-ausrichtung-nachher.png)

The highest branches of the tree are visible in both webcam images. This shows that the two areas overlap by roughly 20° and that there is no gap between them.

## 6. How the angles were determined

The tilt was not measured with an instrument. It was calculated from the camera images:

1. Vertical edges, such as the window frame and the house wall, appear slanted when a camera is tilted upwards. The tilt follows from the point where these lines meet and from the known field of view.
2. As a check, we compared points that are visible in two cameras (the roof of the tall building and the tree top).

| Camera | From the vertical edges | From the common points |
|---|---|---|
| `mxbrio2` | about 31° | about 26° |
| `mxbrio1` | about 62° | about 53° |

The uncertainty is about ±5°, and slightly more for `mxbrio1`. Lens distortion was not corrected.

## 7. Limitations

- **Trees:** branches cover part of the sky up to about 40°. Between about 40° and 70° the view is mostly free. In summer, leaves will probably cover more.
- **Window:** the frame and the top edge of the window (with the roller blind) limit the area. The insect screen and its folds are visible in the images.
- **Reflections:** a ceiling lamp was reflected in the glass. The room light should be off during operation.
- **Light:** the exposure measurements in Part E showed that detection is realistic only in daylight.
- **Distance:** the maximum distance at which a drone can be detected was not tested. It depends on the image resolution and on the detection model (Task 2).

## 8. How to repeat the alignment at another location

1. Stop the recording service if it is running, because it blocks the cameras: `sudo systemctl stop sensor-node`
2. Start the live view in the repository folder: `python3 sensor-node/live_view.py`
3. Open `http://g4-sensor-node.local:8000` in a browser.
4. Find the obstacles on the left, right, top and bottom.
5. If there is enough free width, place the webcams side by side. If not, stack them vertically as described here.
6. Check that one object is visible in both webcam images, so that there is no gap.
7. Stop the live view with `Ctrl+C`.
