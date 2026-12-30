# 60 — Track A: External CV assistant (Windows 11 design)

Scope: PLAN.md §4 + ROADMAP Phase 8. Target iPhone 8 Ball Pool via mirroring/capture, PC-only CV + overlay. Verified 2026-12-31 against cloned repos in
`C:\Users\naira\AppData\Local\Temp\opencode\repos\` (never the workspace). Tags: VERIFIED / LIKELY / CLAIM.

## 1. Reference repos — what they actually contain

- **`abdulmanan69/cueline`** — 1 commit (`e6b8cbb`, 2026-11-14), **no LICENSE file**. `main.cpp` 54,647 B → `CueLine.exe` 90,112 B (unsigned), built by `build.bat` with MSVC `cl /O1 /Os /MT` + user32/gdi32/shell32. Win32 + GDI, **no OpenCV, no model, no runtime**. VERIFIED.
  - Capture: `BitBlt` from the desktop over a user-dragged play-surface rect (`Ctrl+Alt+T`); windowed/borderless games only. Not a video-device capture path.
  - Felt: most frequent 4-bit-quantised RGB bucket in the centre 60% box. Mask: `Σ|RGB−felt| > 105 && lum > 8`; two 3×3 erosions strip the 1–2 px guideline/shadows; flood fill; filters area `40..n/120+60`, aspect `0.6..1.65`, fill `≥0.55`, radius `h/70..h/8`. Separate white pass (`r,g,b>168`, 2 erosions, area≥60, aspect `0.35..2.8`, largest blob) = cue ball. Classification: hue buckets red/orange/yellow/green/blue/purple/maroon → number heuristic, `whiteFrac>0.16` = stripe, `lum<55` = 8-ball. Timer 120 ms (~8 Hz).
  - Table: **no homography**; pockets derived from the calibrated rect (4 corners + mid-point of the long rails, portrait-aware). Banks: mirror pocket across 1–2 rails, `ghost = obj − dir·2r`, cut ≤ 80°, score `cue→ghost + object path + 0.6·cut`. Cue tangent: 3 px ray-march with rail bounce, budget × 0.62.
  - Overlay: full virtual-screen popup `WS_EX_LAYERED|TRANSPARENT|TOPMOST|TOOLWINDOW|NOACTIVATE`, `LWA_COLORKEY` black, GDI DIB, `RegisterHotKey`; auto-detect default ON. **Ships `auto_shoot` (SetCursorPos/mouse_event drag) and an auto-play loop** — emulator/PC only, do **not** port to Track A.
  - README accuracy claim: cue ball 2 px from label on Cheto dataset frames; misses some object balls. CLAIM (no dataset shipped).
- **`kaigiii/8-Ball-Pool-Aim-Assist-for-macOS`** — Python 3.9+/PySide6, **macOS-only** (`mss` + `objc`, `setIgnoresMouseEvents_`). README claims CC BY-NC-SA 4.0, **no LICENSE file**. Guideline extraction only, no ball detection/table calibration/physics. VERIFIED.
  - `vision_core.py`: gray → `bilateralFilter(20,200,1)` → `Canny(500,350)` → dual `HoughLinesP` (long thr 20/minLen 20/gap 1; short thr 5/minLen 1/gap 1). `verifier.py`: keep Hough segments with >20 edge points within 1.5 px, top 3. `line_tracker.py`: alpha fade (default 20, step 8). `utils.py`: extend line to canvas bounds. 30 ms QTimer. `config.py`: hardcoded capture rect `{top:133,left:143,width:383,height:188}`.
- **`Prince508/ChetoAI-8-ball-pool`** — C++17, VS2022 v143, Win32 + DirectX 11 overlay + **DXGI Desktop Duplication** (`AcquireNextFrame`, named-window crop) + ONNX Runtime 1.21 + OpenCV 4.11. **No LICENSE file**. `KOJORICH01/ChetoAI-8-ball-pool` → GitHub 404 (VERIFIED).
  - Model verified here with onnxruntime 1.32 CPU: `yolov11m-seg.onnx`/`yolov11mseg.onnx` ≈ 89.6 MB each; metadata: Ultralytics **YOLO11m-seg**, task=segment, imgsz `[640,640]`, author Ultralytics 8.3.40, date 2025-05-04, license field **AGPL-3.0**, names `{0 Ball, 1 Force, 2 Guideline, 3 Hole, 4 Play_Area, 5 Spin, 6 White}`. Input `images [batch,3,H,W]`; `output0 [1,43,8400]` (4 box + 7 cls + 32 mask coeffs), `output1 [1,32,160,160]` proto. **CPU fp32 640×640 = 160.7 ms/inf on this box** (measured).
  - Code is a buggy prototype: `Enums.h` has Guideline=2/White=6 but `onnx_inference.cpp` calls class 6 "Guideline" and only dumps masks to jpg; `main.cpp` takes the first `Ball` box as target, ignores masks, draws cue→target→all-pockets lines, hardcoded `D:/AimBotAI/...` model path, writes `debug_frame.jpg` every loop. Trust the model file, not the code. Overlay: `WS_EX_LAYERED|TRANSPARENT|TOPMOST`, `LWA_COLORKEY` black, D3D11 swap chain.
- **`FDH2/UxPlay`** (AirPlay Unix mirroring server; also Windows) — **GPL-3.0**, HEAD 2026-12-20 (`026f9ba`), README "UxPlay 1.74 (Experimental)". Windows build = MSYS2/MinGW-64 UCRT64, needs Apple Bonjour SDK v3 (or BLE beacon alternative) + GStreamer plugins. Since 1.64 default is GStreamer timestamp sync (`sync=true`); `-vsync no` = live mode, never drops late frames; `-fps 60` advisory to client (asks for 30 by default); `-nohold`, `-avdec`, `-vs` sink options. VERIFIED from README.
- **`franciscogfsm/mirlow`** (the "Mirlow" AirPlay receiver, Windows: `Mirlow-Setup-x64.exe`) — tag v1.17.5; GitHub license `NOASSERTION`; root `LICENSE` is a **proprietary "Mirlow Licence", all rights reserved**; README: versions ≤ 1.16.2 were GPL-3.0 and remain available. Rust + Tauri app; `engine/uxplay` is a git submodule of `FDH2/UxPlay` pinned `ec20312`; 15 patches in `engine/patches/` incl. `0005-live-picture-timed-sound.patch` (picture never waits for audio; audio is held and played time-aligned) and `0006-windows-ack-every-video-segment.patch`. VERIFIED from clone.
  - Latency, **self-measured by the Mirlow project** (`scripts/latency-lab/lab.py`; iPhone 16 Pro Max, AirPlay 960, Win11 3440×1440, same Wi-Fi, **to desktop capture**, excludes monitor scan-out/input): Mirlow 1.14 **28 ms median** (middle 80% 20–36 ms); UxPlay default **254 ms**; UxPlay `-vsync no -fps 60` **137 ms** (124–151); UxPlay tuned + H.265 at screen size **30 ms** (23–36) but sound 76 ms early. CLAIM (vendor bench, not independently verified).
  - Other Windows AirPlay options seen on GitHub: `Recluse/Popyachsa-AirPlay` (GPL-3, Rust wrapper around patched UxPlay core), `leapbtw/uxplay-windows` (no license), `jorjanion/uxplay-desktop` (GPL-3, UxPlay + WPF). All unverified.
- **`8bp-dumper` (already in temp, from Track B)** — reusable pure-C++11 headers: `AimGeometry.h` (342 lines, standard headers only, full `Status` enum + clearances), `TableAnalysis.h` (`BallSample/Snapshot/TableGeometry/Track/Analysis` + validation), `TrajectoryPrediction.h`, `EngineeredGuidelines.h` (rollout: launch speed `663.06*(1−sqrt(1−power))`, slide 193, roll 10.9, restitution 0.97, cushion 0.79/0.166/0.09, pocket radius 8.5, 15 s horizon, 1/2400 s step). No ObjC/UIKit/IO in any of them. VERIFIED by include scan.

## 2. Capture design (Windows 11)

| Source | Hardware / path | Capture in code | Latency |
|---|---|---|---|
| `uvc` (primary) | iPhone 15 Pro / 16 Pro / 17 Pro (**USB-C DP Alt Mode; base models have none**) → USB-C→HDMI adapter → **MS2130/MS2131** UVC dongle → USB3 | `cv2.VideoCapture(idx, CAP_DSHOW)` (fallback `CAP_MSMF`), `CAP_PROP_FOURCC=MJPG`, 1920×1080@60, `BUFFERSIZE=1`; reader thread; our own preview window | card ~20–60 ms CLAIM (PLAN; measure) |
| `airplay` (all iPhones) | Stock Screen Mirroring → Mirlow (proprietary, free) **or** UxPlay `-vsync no -fps 60 -nohold` **or** self-built patched UxPlay from Mirlow v1.16.2 (GPL) | capture receiver window: Windows Graphics Capture via `windows-capture` 2.0.1 (preferred; abi3 wheel exists), BitBlt client-rect fallback | 28 ms Mirlow 1.14 / 137 ms UxPlay-tuned CLAIM + window grab ~5–15 ms est. |
| `file` | recorded clips / frame folders | OpenCV VideoCapture on file, deterministic replay | n/a (tests, corpus, CI) |

- Airplay path rule: receiver window must stay windowed (not exclusive fullscreen); overlay is marked `WDA_EXCLUDEFROMCAPTURE` so our own capture never includes it. UVC path never touches the desktop, so no feedback at all.
- All sources expose `read_latest() -> Frame(bgr, seq, monotonic_ns)`; capture thread keeps one slot, never queues. `gap > 250 ms` ⇒ hide overlay (staleness gate).
- Before choosing hardware: run `tools/latency_probe.py` — mirror a ms-clock page, capture PC screen + phone together with a second camera, read displayed time vs true time. Gate 8 limits below.

## 3. Software stack and module layout

Verified on this box: Windows 11 26200, Python 3.13.17, `cv2 5.1.0`, numpy, scipy, PIL, `onnxruntime 1.32.0` (providers: Azure, CPU only), `CAP_DSHOW`/`CAP_MSMF` available, no cameras except ACER FHD + ACER IR. Pip works. PyPI check: `onnxruntime-directml 1.24.4` (cp313 win_amd64 wheel), `windows-capture 2.0.1`, `PySide6 6.12.1`, `pybind11 3.1.0` all installable. GPU: RTX 5070 Ti Laptop + Intel iGPU; CPU: Core Ultra 9 275HX (24 threads).

Dependencies: `numpy`, `opencv-python` (present), `scipy` (present), `onnxruntime-directml` (only for YOLO v2), `windows-capture` (AirPlay window grab), optional `PySide6` (control panel only), optional `pybind11` + MSVC BuildTools (C++ core). Win32 overlay/hotkeys/DPI via `ctypes` — no pywin32, no Qt for drawing.

```
tracka/
  __main__.py            # python -m tracka run --source uvc:0|airplay:"Mirlow"|file:clip.mp4
  config.py              # dataclasses + JSON; world 254x127, R_BALL=3.800475, POCKET_AIM_INSET, thresholds
  pipeline.py            # capture slot -> detect -> track/settle -> guidelines -> world -> solve -> draw
  sources/{base,uvc,window,file}.py
  calibration.py         # felt mode, 4-corner click, homography, pockets, calib JSON, debug grid
  vision/
    felt.py              # per-frame felt colour (centre-box mode), HSV/mask helpers
    blobs.py             # v1 classical detector (CueLine algorithm ported to cv2)
    yolo.py              # v2 YOLOv11-seg ONNX (letterbox 640, DirectML EP, NMS, top-k masks)
    guideline.py         # white HSV -> Canny -> dual Hough -> inlier verify -> RANSAC anchored at cue
    widgets.py           # optional: Force bar fill %, Spin dot position (YOLO or heuristic)
    tracker.py           # Hungarian (scipy) + constant-velocity filter; settle detector
  geometry/
    table.py             # TableState, Ball, world<->pixel via homography
    aim.py               # direct-pot port of AimGeometry.h (ghost, cut, clearance, Status)
    banks.py             # 1–2 rail mirror banks
    bestshot.py          # legal targets x 6 pockets, scoring, top-3
    rollout.py           # optional: EngineeredGuidelines constants, capped at first contact + 1 rail
  overlay/
    layered.py           # Win32 WS_EX_LAYERED click-through window (UpdateLayeredWindow)
    preview.py           # UVC preview window (GDI StretchDIBits) + overlay sibling
    draw.py              # T1 visuals, palette, readout, confidence labels
    hotkeys.py           # RegisterHotKey + single-instance mutex
  tools/{record_clips,replay_eval,latency_probe,list_cameras}.py
  tests/                 # test_aim, test_banks, test_calibration, test_tracker, golden-frame eval
  calib/                 # saved JSON per source+resolution
  native/                # optional pybind11 wrapper -> _core.pyd (AimGeometry.h + EngineeredGuidelines.h)
```

### Data flow and latency budget

`capture thread → single FrameSlot → process loop (skip if no new seq) → [crop via H] → detect → track/settle → guideline angle → world state → solver → overlay canvas → UpdateLayeredWindow → DWM → monitor`

| Stage | Wired UVC | AirPlay | Basis |
|---|---|---|---|
| phone glass → PC frame | 20–60 ms | 28 ms Mirlow / 137 ms UxPlay-tuned + 5–15 ms window grab | CLAIM / EST |
| frame unpack (MJPG decode or BGRA copy) | 3–8 ms | 5–12 ms | EST |
| classical detect (felt, mask, erode, CC, classify) | 9.5 ms at 540×960 (synthetic, this box, measured); 38.6 ms at 1920×1080 → downscale table crop to long side ≈700 px, budget 10–15 ms | same | MEASURED model + EST |
| guideline extraction | 3–6 ms | 3–6 ms | EST |
| tracker + solver (≤16 balls, 6 pockets) | <1–2 ms | <1–2 ms | EST |
| overlay draw + compositor + scan-out | 6–15 ms | 6–15 ms | EST |
| **total** | **~45–100 ms** | **~50–160 ms** | Gate 8: <100 wired / <150 AirPlay |
| YOLO v2 (640 fp32) | 160.7 ms CPU (measured) — unacceptable; needs DirectML (target 8–20 ms, unmeasured) or smaller n/s-seg weights | — | MEASURED/EST |

## 4. Calibration, detection, guideline extraction

**Calibration (once per source + resolution, re-checked every session).**
1. Grab one frame; felt = mode colour in centre box (reuse per-frame for masking). Optional auto-propose: largest felt-coloured quad / cushion line fits → 4 candidate corners. v1 ships manual.
2. Four clicks on inner cushion corners; assign world `(0,0),(254,0),(254,127),(0,127)` so world +X runs along the **long** cushion (portrait phone: vertical on screen). `cv2.getPerspectiveTransform` → H (world→pixel), inverse for pixels→world. Letterbox/pillarbox and receiver scaling are absorbed by H.
3. Pockets: world centres = 4 corners + midpoint of each long rail `(127,0),(127,127)`; aim points = centre moved toward table centre by `POCKET_AIM_INSET` (≈4.0 world units, tune on observed pots). Physical layout dependency worked around: game's own `pocketAimPoints` are not visible in pixels; inset is the calibration knob. Ball radius = 3.800475 world units; pixel radius measured from blobs and mapped through H.
4. Persist `calib/<source>_<w>x<h>.json`; sanity check draws the world grid and 6 pocket rings. Recalibrate when frame size changes or corners drift > 2 px. VERIFIED conceptually against PLAN §1.1 / §3.4 world constants.

**Ball detection.**
- v1 classical (ship first): table crop via H, downscale, per-frame felt, colour-distance mask, 2 erosions (kills 1–2 px guideline), `connectedComponentsWithStats`, CueLine filters, whitest blob = cue; separate white pass for cue fallback (guideline is glued to it). Classification: whiteness/hue/lum heuristics with a confidence score; group is **unreliable in CV** → default "any group legal, 8-ball last", hotkey to force solids/stripes/8 like CueLine. Track objects by world position, not pixel.
- Settle gate: aim overlay is drawn only when calibrated ∧ fresh frame ∧ ≥2 balls detected ∧ all tracked centres moved < 1.5 px over 3 consecutive frames (≈50 ms) ∧ no ball count change for 4 frames; otherwise show detections only or hide. `state ∈ {IDLE, SETTLED, SOLVING}`.
- v2 (only if v1 recall fails Gate): YOLO11m-seg ONNX via DirectML EP. Preprocess letterbox 640 RGB /255, NCHW; decode `output0` (`cx,cy,w,h` + 7 class scores + 32 mask coeffs) with class-aware NMS; `output1` proto optional for Ball/White/Guideline masks. Use 7 classes for Ball/White/Hole/Play_Area and optionally Force/Spin; **model is AGPL-3.0-flagged** → local experiments only, or retrain own n/s-seg model. Do not adopt unless it beats classical on the 20-shot corpus.

**Guideline extraction (game's own white aim line).**
- In SETTLED state: HSV mask `H 0..180, S ≤ 30, V ≥ 200` inside play area; zero disks around white balls, pockets, HUD widgets (mask excludes everything outside table quad); `Canny`; dual `HoughLinesP` with kaigiii's long/short params (tune via replay harness) → keep segments whose infinite line passes within `1.5 × r_cue_px` of cue centre and is inside the table; merge collinear segments / RANSAC fit; direction from cue centre outward; angle = direction mapped through H⁻¹ to world. Analytical extension: ray from cue centre along aim → first ball contact (ghost) or first cushion (mirror), not just pixel extrapolation.
- Fallback when no line is detected (guidelines hidden, line occluded, opponent's turn): solver's best shot; label it "suggested". If shot-in-flight (balls moving) → draw nothing predictive.
- Optional widgets (v2): Force bar fill fraction → power 0..1; Spin dot offset → english. Needed only for rollout; never for v1 geometry.

## 5. Geometry reuse from the C++ solver

- **Direct pot**: port `AimGeometry.h` `Solve()` to `geometry/aim.py` 1:1 — ghost `g = o − u·(rCue+rTarget)`, `u` from target→pocket aim point, refuse `cut_not_forward`, `ghost_outside`, cue/object path blockers with exact point-segment clearance, return the same `Status` names. Unit tests mirror the C++ refusal cases.
- **Banks / best shot**: mirror pocket across 1–2 rails (CueLine `mirror_point`/`trace_path` logic, cut ≤ 80°, CueLine score + optional leave heuristic); evaluate legal targets × 6 pockets, show top solution + up to 2 alternates. Geometry runs in world units, only render through H⁻¹.
- **C++ reuse without porting (preferred once baseline is green)**: `native/binding.cpp` with pybind11 exposing `AimGeometry::Solve`, and `EngineeredGuidelines`/`TrajectoryPrediction` by filling an `eightball_r4::Analysis` snapshot from CV (`state=1`, world positions, tracker velocities, spin=0, cue power from Force widget). All four headers are pure C++11, standard-library only (VERIFIED). Build with MSVC 2022 BuildTools + pybind11.
- **Rollout honesty**: only valid if power and spin are known and the fitted constants match the live game/table; the repo itself admits bank/multi-cushion error (PLAN §3.5). Until validated on recorded shots, cap forecast at first ball contact + 1 rail and mark it approximate. Ghost ball, direct pocket line, and 1-rail reflections are exact geometry and are what ships.

## 6. Overlay (Win32 layered, click-through)

- Popup `WS_POPUP` sized to the preview/video rect on the chosen monitor, ex-style `WS_EX_LAYERED|WS_EX_TRANSPARENT|WS_EX_TOPMOST|WS_EX_TOOLWINDOW|WS_EX_NOACTIVATE`, show with `SW_SHOWNOACTIVATE`. Per-monitor-v2 DPI awareness set before any window (`SetProcessDpiAwarenessContext`), coordinates physical pixels (CueLine does the same).
- Draw with `cv2` into a premultiplied BGRA DIB and present via `UpdateLayeredWindow` (per-pixel alpha, clean edges). Fallback: `LWA_COLORKEY` black like CueLine/ChetoAI (no alpha, cheap). Call `SetWindowDisplayAffinity(hwnd, WDA_EXCLUDEFROMCAPTURE)` so screen/window capture and OBS display capture skip it. `WS_EX_TRANSPARENT` lets every click through; optionally toggle for panel interaction.
- Hotkeys (`RegisterHotKey` with `MOD_CONTROL|MOD_ALT`, no low-level hooks): calibrate, detection on/off, hide all drawing, banks 0/1/2 cycle, group auto/solids/stripes/8, quit. Single-instance named mutex. Config in `tracka.ini`/JSON next to app.
- UVC path: own preview window (borderless, aspect-correct letterbox) blits frames with GDI `StretchDIBits`; overlay is a sibling layered window above it. AirPlay path: overlay tracks the Mirlow/UxPlay window rect (query on move/resize).
- Draw set (T1): extended aim ray with 1–2 rail bounces; ghost-ball ring at first contact; object-ball line to pocket aim point with green (legal) / red (scratch/illegal) pocket ring; cue tangent after contact (dim); bank path; small readout (cut°, suggested power %, blocker reason). Never draw full 15 s rollout in v1.
- State gating: paint only when fresh ∧ SETTLED ∧ calibrated ∧ detection enabled; hotkey hide always wins. Nothing persists to disk by default (no telemetry).

## 7. Detection surface and what stays human

- **On the phone: nothing.** No app, cert, profile, MDM, hook, or touch injection. Phone uses stock AirPlay Screen Mirroring or stock DisplayPort Alt Mode. No synthetic mouse/Bluetooth HID, no auto-shoot, no auto-play loop (CueLine's auto-shoot is intentionally not ported). The human aims, sets power/spin, and drags.
- **PC side only**: standalone process reads captured frames, draws a normal topmost window on the PC. No game process is touched (the game is not on the PC).
- **Server view**: only the human's shot inputs and outcomes, plus the usual behavioral statistics (PLAN §5.2). Keep win rate human: occasional worse shots, variable think time, no AFK, no streaming the overlay. Track A cannot write aim/power/spin at all.
- **Mirroring observability (uncertainty section)**: byte scan of the extracted `pool` binary (82,954,064 B) found **zero** occurrences of `isCaptured`, `sceneCaptureState`, `isSceneCaptured`, `UIScreenCapturedDidChangeNotification`, `UISceneCaptureState`, `RPScreenRecorder`, `ReplayKit`; `captured` appears once in an unrelated Unity Ads line; `AirPlay` appears 8×, the sampled contexts being Unity Ads `setAllowsAirPlayForMediaPlayback`; `UIScreen` appears 14×, `screens` 12× (not attributed). VERIFIED byte scan — strong evidence 8BP does not query iOS capture-state selectors, not proof (private/dynamic selectors possible). AirPlay and DP both present the phone as an external display; whether iOS 27 exposes any capture state to this app under either path is unverified, and no evidence was found that Miniclip penalizes mirroring. Mirroring can letterbox/downscale or drop frames (wi-fi jitter); DP/UVC avoids that. In practice kaigiii's tool operates under iPhone Screen Mirroring and CueLine's README lists mirrored phone screens as a target (LIKELY works; not live-tested here). Test on a spare account and compare behaviour mirrored vs unmirrored.
- Do not add features that need phone-side state (memory reads, aim writes) — that is Track B.

## 8. Phase order + 20-shot acceptance test

| Phase | Days | Deliverable | Gate |
|---|---|---|---|
| P0 capture harness | 0.5–1 | `sources/` uvc+window+file, `record_clips.py`, `latency_probe.py` | 30 s 1080p60 clip recorded with <2% dropped frames; phone→PC latency measured |
| P1 calibration | 1 | felt + 4-click H + pockets + calib JSON + debug grid | corner reprojection <3 px, grid visually aligned on 1080p capture |
| P2 detector + tracker | 1–2 | classical blobs, Hungarian/Kalman tracker, settle gate, replay eval | on 20-shot corpus: ball recall ≥90%, cue-ball centre error <5 px; else add DirectML YOLO fusion |
| P3 guideline | 1 | HSV/Canny/dual-Hough/inlier verify/RANSAC → world angle | ≤1.0° error on ≥18/20 guideline frames |
| P4 geometry | 1 | aim.py port, banks, best shot, unit tests; optional pybind `_core` | all refusal-status tests pass; 20/20 direct/cut cases produce sane ghost/direction |
| P5 overlay + live run | 1–2 | layered window, hotkeys, preview, state gating; full acceptance run | 20-shot test passes; latency <100 ms wired / <150 ms AirPlay |
| P6 optional | — | Force/Spin widgets, YOLO v2 DirectML, capped rollout, packaging | only if P2/P4 leave headroom |

Total 5–8 days on paper (matches Phase 8's 5–10 d).

**20-shot acceptance test (Gate 8).** Record 20 pre-shot states at 1080p60 through the real capture path, plus a ground-truth sheet per shot (cue centre px, target centre(s) px, intended pocket, game guideline angle from two annotated points). Mix: 8 straight/direct pots, 5 cuts ≥30°, 3 blocked-object/pocket cases (expect refusal/flag, no bogus line), 2 one-rail banks, 2 cue-ball scratch warnings. Run the same 20 frames through `tools/replay_eval.py` and then live on the mirror.
- Pass: 20/20 frames processed without crash; ball recall ≥90% (≥18/20) with cue centre error <5 px on 20/20; guideline angle error ≤1.0° on ≥18/20 frames where the game line is visible; ghost-ball error ≤5 px on every direct/cut frame the solver marks `ok`; blocked cases correctly refused (3/3); bank path correct (2/2); scratch warning correct (2/2); overlay click-through verified (click lands on the window underneath) and hide-hotkey works; end-to-end phone→screen latency <100 ms wired / <150 ms AirPlay via the ms-clock probe; 30 min live idle/play run with no crash, no stale lines, overlay hidden when no fresh frame. Repeat on two geometries (portrait AirPlay letterbox + 1920×1080 UVC/MJPG crop).

## 9. What can be built here today on Windows

- **Software: everything in P0–P5**, using the `file` source + synthetic/recorded clips; the classical detector and geometry have no hardware dependency. Present tooling: Python 3.13.17, cv2 5.1.0, numpy, scipy, onnxruntime CPU. Installable now: `onnxruntime-directml 1.24.4`, `windows-capture 2.0.1`, `PySide6 6.12.1`, `pybind11 3.1.0`.
- **Benchmarks measured this run**: classical mask+erode+CC scan 9.5 ms at 540×960, 38.6 ms at 1920×1080 (synthetic); YOLO11m-seg 160.7 ms at 640 CPU — YOLO v2 without DirectML is dead on arrival.
- **Hardware missing here (blocks live Gate 8)**: no MS2130/MS2131 UVC device on this PC (PnP cameras are only ACER FHD User Facing + ACER IR User Facing); no iPhone attached; no recorded 20-shot corpus in the workspace. Needed: USB-C→HDMI + MS2130/MS2131 dongle (and an iPhone 15 Pro+ for DP), or an iPhone + Mirlow/UxPlay on this PC, plus a 20-shot clip or the phone to record one.
- **Usable today as baseline**: the cloned unsigned `CueLine.exe` (90,112 B) works over any windowed PC view of the game (emulator / MS Store PC build / captured mirror preview) and gives a reference for felt/blob detection, banks, click-through and hotkeys; **no LICENSE file → read as reference, do not copy code into the product**. `kaigiii` is CC BY-NC-SA per README (no LICENSE file) → same caution; `UxPlay` is GPL-3.0; Prince508 model is AGPL-flagged; Mirlow ≥1.17 is proprietary (use the installed freeware binary or the ≤1.16.2 GPL source/patches for a self-built receiver).
