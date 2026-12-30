# Track A — PC-side pool assistant

Display-only overlay for 8-ball pool. It reads frames from a video file or a UVC capture
card, finds the table, detects balls, solves the best direct/bank shot, and draws the aim
line, ghost ball, object path, pocket ring and a solver label on the PC. It never touches
the phone or the game.

Requirements: Python 3.13, `numpy`, `opencv-python` (`cv2`), `scipy`. Windows 11 is the
primary target; the Win32 overlay uses `ctypes` only (no PyQt, no pywin32).

## Quick start

Record/replay first, on a file:

```powershell
python -m tracka.main --source file:clips\demo.mp4 --headless --max-frames 60 --stats out\stats.json
```

Annotated video:

```powershell
python -m tracka.main --source file:clips\demo.mp4 --headless --max-frames 300 --save out\annotated.mp4 --stats out\stats.json
```

Live preview on the PC (click-through Win32 layered window; ESC/q or Ctrl+C closes):

```powershell
python -m tracka.main --source file:clips\demo.mp4
python -m tracka.main --source file:clips\demo.mp4 --no-win32   # cv2.imshow fallback
```

`file:<path>` loops by default; use `--max-frames N` or Ctrl+C to stop. A bare path is
treated like `file:<path>`.

## UVC capture card / camera

```powershell
python -m tracka.main --source dshow:0
```

`dshow:<idx>` opens `cv2.VideoCapture(idx, cv2.CAP_DSHOW)` and requests MJPG
1920x1080 @ 60 fps (actual negotiated size/fps are read back from the driver). Index `0`
is usually the first DirectShow device; try `dshow:1`, `dshow:2` if the wrong camera opens.
Built-in webcams may ignore MJPG/60 fps and deliver 30 fps MJPEG/YUY2 instead.

## Manual calibration override

When felt auto-calibration fails (odd lighting, heavy keystone, HUD over the felt), pass
the four table corners in image pixels, ordered TL, TR, BR, BL:

```powershell
python -m tracka.main --source file:clips\demo.mp4 --quad "412,96;1508,104;1532,612;388,604"
```

The quad overrides auto calibration for the whole run. Quote the string in PowerShell.
Without it, calibration runs on frame 0 and is refreshed every 60 frames (kept if the
refresh returns nothing).

## Stats and latency

`--stats out.json` writes per-stage mean/p95/max milliseconds (`capture`, `calibrate`,
`detect`, `solve`, `draw`), overall FPS, calibration mode/events and the last `Shot`
(kind, target, pocket, cut, score, ghost, paths, refusal reason). The same summary is
printed to stdout.

Latency probe (same modules, no window, no video writer):

```powershell
python -m tracka.tools.latency_probe --source file:clips\demo.mp4 --frames 120
python -m tracka.tools.latency_probe --source dshow:0 --frames 300
```

## Tests

```powershell
python -m unittest discover -s tracka/tests -t .
```

## Hardware note

- **Capture card (UVC)**: HDMI-out phone adapter or mirrored PC/phone feed into a
  USB 3.x UVC HDMI capture card (MS2109/Elgato-class) running MJPG 1080p60. UVC never
  captures the PC desktop, so the overlay can never feed back into the source.
  Capture latency: budget ~30-100 ms for the adapter + driver + USB pipeline.
- **File replay**: zero hardware dependency; use for tuning and regression checks.
- **Preview/overlay**: Win32 layered window is topmost, click-through
  (`WS_EX_TRANSPARENT`) and never activates; black letterbox bars are transparent.
  If Win32 creation/blit fails, it falls back to a normal `cv2.imshow` window.
- **Latency budget**: keep capture + calibrate (amortized) + detect + solve + draw well
  under 16 ms/frame on the desktop CPU for 60 fps headroom. `UvcSource` requests a
  single-frame driver buffer; it does not add a capture thread in this version.
