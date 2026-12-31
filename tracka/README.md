# Track A — PC-side pool assistant

Display-only overlay for 8-ball pool. It reads frames from a video file or a UVC capture
card, finds the table, detects balls, solves the best direct/bank shot, and draws the aim
line, ghost ball, object path, pocket ring and a solver label on the PC. It never touches
the phone or the game: no input automation, no AutoPlay, read-only overlay by default.

Requirements: Python 3.13, `numpy`, `opencv-python` (`cv2`), `scipy`. Windows 11 is the
primary target; the Win32 overlay uses `ctypes` only (no PyQt, no pywin32).

## Real capture (Windows 11)

Hardware: iPhone 8 Ball Pool -> USB-C/Lightning HDMI adapter -> USB HDMI capture card
(MS2109/MS2130/MS2131-class UVC dongle) -> PC. Or mirror the phone to OBS and use OBS
Virtual Camera (see below).

### 1. Find the device

```powershell
python -m tracka.main --list-devices
```

Example output:

```text
  dshow:0  ACER FHD User Facing
  dshow:1  MS210x USB3.0 Capture
```

The index is what `dshow:<idx>` / `msmf:<idx>` uses. A name substring also works and is
resolved against the DirectShow friendly names in index order:

```powershell
python -m tracka.main --source "dshow:MS210x"
python -m tracka.main --source "dshow:OBS Virtual Camera"
```

### 2. Run live

```powershell
# Capture card by index: open DirectShow, request MJPG 1080p60, show click-through overlay
python -m tracka.main --source dshow:0 --width 1920 --height 1080 --fps 60

# Capture card by name
python -m tracka.main --source "dshow:MS210x" --width 1920 --height 1080 --fps 60

# Bare index = backend auto (DirectShow first, then Media Foundation)
python -m tracka.main --source 0 --width 1920 --height 1080 --fps 60

# Force Media Foundation instead of DirectShow
python -m tracka.main --source dshow:0 --backend msmf --width 1920 --height 1080 --fps 60

# No window, bounded run, write stats JSON
python -m tracka.main --source dshow:0 --headless --max-frames 300 --stats out\live_stats.json

# Phone/card mounted rotated (clockwise degrees)
python -m tracka.main --source dshow:0 --rotate 90

# Place the Win32 overlay at a screen pixel position (multi-monitor coordinates allowed)
python -m tracka.main --source dshow:0 --overlay-pos 120,80

# cv2.imshow fallback window (ESC/q/Ctrl+C closes); Win32 overlay closes with Ctrl+C
python -m tracka.main --source dshow:0 --no-win32
```

Live options:

| Flag | Default | Meaning |
|---|---|---|
| `--source SPEC` | required | `file:<path>`, bare path, `dshow:<idx\|name>`, `msmf:<idx\|name>`, bare index |
| `--width` / `--height` | `1920` / `1080` | requested capture format (driver may negotiate nearest) |
| `--fps` | `60` | requested capture frame rate |
| `--backend` | `auto` | `auto` = DirectShow then MSMF; or force `dshow` / `msmf` |
| `--rotate` | `0` | clockwise frame rotation: `0`, `90`, `180`, `270` |
| `--read-timeout-ms` | `2000` | live read deadline; a stalled device errors out instead of hanging |
| `--overlay-pos X,Y` | centered | top-left of the Win32 layered window in screen pixels |
| `--headless` / `--no-win32` | off | disable overlay / disable only the Win32 layered window |
| `--max-frames N` | `0` (unlimited) | stop after N frames |
| `--stats OUT.json` | off | per-stage timing + last shot + negotiated capture info |
| `--quad "..."` | auto | manual table corners in image pixels, TL,TR,BR,BL |
| `--debug` | off | pass `debug=True` to the detector |

The negotiated format is read back from the driver and printed in the stats `capture`
block. When it differs from the request, a one-line `note:` goes to stderr, for example
a webcam that only offers 1280x720@30.

### OBS Virtual Camera / phone-to-PC mirroring

1. Mirror the iPhone to the PC (AirPlay receiver or a capture-card preview inside OBS).
2. In OBS: set canvas/output resolution and FPS to what you will request on the CLI.
3. Start Virtual Camera (`Start Virtual Camera` in OBS).
4. `python -m tracka.main --list-devices` -> the camera shows as `OBS Virtual Camera`; run
   `python -m tracka.main --source "dshow:OBS Virtual Camera" --width 1920 --height 1080 --fps 60`
   (match `--width/--height/--fps` to the OBS output; OBS Virtual Camera otherwise picks
   its own format and prints a negotiated-format note).

### Calibration

Auto calibration looks for the green felt and its largest 4-corner contour on frame 0,
then refreshes every 60 frames (keeps the old calibration if a refresh fails). That works
for the standard green table under even lighting. When it fails (odd lighting/color
profile, heavy keystone, HUD over felt), give the four felt corners in image pixels in
the order **top-left, top-right, bottom-right, bottom-left**:

```powershell
python -m tracka.main --source dshow:0 --quad "412,96;1508,104;1532,612;388,604"
```

Quote the string in PowerShell. To read pixel coordinates: save one annotated frame with
`--headless --max-frames 1 --save out\frame.mp4` (or take a snapshot in OBS/VLC) and read
the felt corners off the image. With `--quad`, detection uses the manual geometry instead
of re-running felt auto-calibration, and falls back to a median-felt color model if the
felt hue is outside the default green window. Stats show `calibration.mode = "manual"`.

### Troubleshooting

| Symptom | Fix |
|---|---|
| `cannot open capture device dshow:N ...` | Wrong index, device busy in another app, or blocked by Windows camera privacy settings. Run `--list-devices`, close OBS/camera apps, or retry with `--backend msmf`. |
| `no capture device matches ...` | Names come from DirectShow friendly names; run `--list-devices` and use a shorter substring or the numeric index. Multiple matches report the candidates. |
| `opened but produced no usable frame within ... ms` | Driver opened but delivered no frame (another app holds the format, HDCP/black source, or too-short timeout). Check the card's HDMI signal, close other apps, or raise `--read-timeout-ms`. |
| `no frame within ... ms` / stats show 0 frames | Stream stalled or unplugged; the read timeout ended the run instead of hanging. Check USB/card, restart run. |
| `note: dshow:0 negotiated 640x480 @ 30 fps ...` | The device rejected the requested format. Request a mode the card advertises (e.g. 1920x1080@30 or 1280x720@60) or match OBS output. |
| Image is sideways/upside down | Add `--rotate 90` (or 180/270). Rotation also swaps the reported width/height. |
| Overlay not visible | Win32 overlay is topmost and click-through. Try `--overlay-pos X,Y` to move it, `--no-win32` for a normal window, or `--headless` to confirm the pipeline with `--stats`. |
| Auto calibration misses / wrong aim line | Pass `--quad "x1,y1;x2,y2;x3,y3;x4,y4"` (TL,TR,BR,BL). |
| Card picture has wrong colors / washed-out felt | Check the card's color range/format (MJPG is requested by default); a manual `--quad` also bypasses green-hue calibration. |

## Quick start (file replay)

Record/replay first, on a file:

```powershell
python -m tracka.main --source file:clips\demo.mp4 --headless --max-frames 60 --stats out\stats.json
```

Annotated video:

```powershell
python -m tracka.main --source file:clips\demo.mp4 --headless --max-frames 300 --save out\annotated.mp4 --stats out\stats.json
```

Live preview on the PC (click-through Win32 layered window; Ctrl+C closes):

```powershell
python -m tracka.main --source file:clips\demo.mp4
python -m tracka.main --source file:clips\demo.mp4 --no-win32   # cv2.imshow fallback, ESC/q closes
```

`file:<path>` loops by default; use `--max-frames N` or Ctrl+C to stop. A bare path is
treated like `file:<path>`.

## Stats and latency

`--stats out.json` writes per-stage mean/p95/max milliseconds (`capture`, `calibrate`,
`detect`, `solve`, `draw`), overall FPS, negotiated capture info (`name`, `width`,
`height`, `fps`, `backend`, `rotate`), calibration mode/events and the last `Shot`
(kind, target, pocket, cut, score, ghost, paths, refusal reason). The same summary is
printed to stdout.

Latency probe (same modules, no window, no video writer; accepts the same live flags):

```powershell
python -m tracka.tools.latency_probe --source file:clips\demo.mp4 --frames 120
python -m tracka.tools.latency_probe --source dshow:0 --width 1920 --height 1080 --fps 60 --frames 300
```

## Tests

```powershell
python -m unittest discover -s tracka/tests -t .
```

`tracka/tests/test_capture.py` covers source-spec parsing, DirectShow/MSMF fallback with
a mocked `cv2.VideoCapture`, read timeouts, rotation, device-name resolution, CLI flags
and manual-quad detection on hue-shifted frames; no physical camera is needed.

## Hardware note

- **Capture card (UVC)**: HDMI-out phone adapter into a USB 3.x UVC HDMI capture card
  (MS2109/MS2130/MS2131-class) running MJPG 1080p60. UVC never captures the PC desktop,
  so the overlay can never feed back into the source. Capture latency: budget ~30-100 ms
  for the adapter + driver + USB pipeline.
- **File replay**: zero hardware dependency; use for tuning and regression checks.
- **Preview/overlay**: Win32 layered window is topmost, click-through
  (`WS_EX_TRANSPARENT`) and never activates; letterbox bars are transparent. It is
  DPI-aware per-monitor. If Win32 creation/blit fails, it falls back to a normal
  `cv2.imshow` window.
- **Capture threading**: `UvcSource` runs `VideoCapture.read()` on a daemon worker
  thread and hands frames to `read()` through a one-slot latest-frame queue. A slow PC
  drops stale frames instead of buffering latency, and `read_timeout_ms` bounds any wait
  so a dead driver cannot hang the CLI. `close()` stops the thread and releases the
  device; the CLI releases the source in `finally`.
- **Latency budget**: keep capture + calibrate (amortized) + detect + solve + draw well
  under 16 ms/frame on the desktop CPU for 60 fps headroom.
