#!/usr/bin/env python3
"""Per-stage latency probe for Track A: capture / calibrate / detect / solve / draw.

Usage:
    python -m tracka.tools.latency_probe --source file:clip.mp4 --frames 120
    python tracka/tools/latency_probe.py --source dshow:0 --frames 300
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

# Allow direct script execution: python tracka/tools/latency_probe.py ...
if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import numpy as np  # noqa: E402

from tracka.capture import open_source  # noqa: E402
from tracka.config import STAGES, StageTimer, format_summary, parse_quad  # noqa: E402

CALIB_INTERVAL = 60


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="latency_probe",
        description="Print mean/p95 ms per stage and FPS for a Track A frame source.",
    )
    parser.add_argument(
        "--source",
        required=True,
        metavar="SPEC",
        help="'file:<path>', 'dshow:<idx>', or a bare file path",
    )
    parser.add_argument(
        "--frames",
        type=int,
        default=120,
        metavar="N",
        help="number of frames to process (0 = until source ends / Ctrl+C; default 120)",
    )
    parser.add_argument("--quad", default="", metavar='"x1,y1;x2,y2;x3,y3;x4,y4"',
                        help="optional manual calibration quad override")
    parser.add_argument("--width", type=int, default=1920, help="requested capture width (device sources)")
    parser.add_argument("--height", type=int, default=1080, help="requested capture height (device sources)")
    parser.add_argument("--fps", type=float, default=60.0, help="requested capture fps (device sources)")
    parser.add_argument("--backend", choices=("auto", "dshow", "msmf"), default="auto",
                        help="capture backend override (device sources)")
    parser.add_argument("--rotate", type=int, choices=(0, 90, 180, 270), default=0,
                        help="rotate captured frames clockwise (device sources)")
    parser.add_argument("--read-timeout-ms", type=int, default=2000,
                        help="live source read timeout in ms")
    parser.add_argument("--debug", action="store_true", help="pass debug=True to the detector")
    return parser


def _load_deps():
    try:
        from tracka.geometry import BALL_R, TABLE_H, TABLE_W, Ball, Shot, aim_ray, solve_best
        from tracka.detect import detect_balls
        from tracka.calibrate import calibrate_table, image_to_table, manual_calibration
    except Exception as exc:
        print(
            f"error: tracka pipeline modules are not available: {type(exc).__name__}: {exc}",
            file=sys.stderr,
        )
        print("       required: tracka.geometry, tracka.detect, tracka.calibrate", file=sys.stderr)
        raise SystemExit(2)
    try:
        from tracka.overlay import draw_overlay
        from tracka.main import refusal_shot, select_cue_index, valid_table_indices
    except Exception as exc:
        print(f"error: tracka.overlay/main failed to import: {type(exc).__name__}: {exc}", file=sys.stderr)
        raise SystemExit(2)
    return {
        "ball_r": float(BALL_R),
        "table_w": float(TABLE_W),
        "table_h": float(TABLE_H),
        "Ball": Ball,
        "Shot": Shot,
        "aim_ray": aim_ray,
        "solve_best": solve_best,
        "detect_balls": detect_balls,
        "calibrate_table": calibrate_table,
        "image_to_table": image_to_table,
        "manual_calibration": manual_calibration,
        "draw_overlay": draw_overlay,
        "refusal_shot": refusal_shot,
        "select_cue_index": select_cue_index,
        "valid_table_indices": valid_table_indices,
    }


def main(argv=None) -> int:
    parser = _build_parser()
    ns = parser.parse_args(argv)
    if ns.frames < 0:
        parser.error("--frames must be >= 0")
    if ns.width <= 0 or ns.height <= 0:
        parser.error("--width and --height must be > 0")
    if not (ns.fps > 0.0):
        parser.error("--fps must be > 0")
    if ns.read_timeout_ms <= 0:
        parser.error("--read-timeout-ms must be > 0")

    deps = _load_deps()

    manual_quad = None
    if ns.quad:
        try:
            manual_quad = parse_quad(ns.quad)
        except ValueError as exc:
            print(f"error: invalid --quad: {exc}", file=sys.stderr)
            return 2

    try:
        source = open_source(
            ns.source,
            backend=ns.backend,
            width=ns.width,
            height=ns.height,
            fps=ns.fps,
            rotate=ns.rotate,
            read_timeout_ms=ns.read_timeout_ms,
        )
        source.open()
    except Exception as exc:
        print(f"error: cannot open source {ns.source!r}: {exc}", file=sys.stderr)
        return 1

    timer = StageTimer()
    cal = None
    frames = 0
    t_loop0 = time.perf_counter()
    try:
        while ns.frames == 0 or frames < ns.frames:
            t0 = time.perf_counter()
            ok, frame = source.read()
            timer.add("capture", (time.perf_counter() - t0) * 1000.0)
            if not ok or frame is None:
                break
            frame = np.ascontiguousarray(frame)

            t0 = time.perf_counter()
            if manual_quad is not None:
                if cal is None:
                    try:
                        cal = deps["manual_calibration"](manual_quad, int(frame.shape[1]), int(frame.shape[0]))
                    except Exception as exc:
                        print(f"error: manual calibration failed: {exc}", file=sys.stderr)
                        return 2
            elif cal is None or frames % CALIB_INTERVAL == 0:
                try:
                    new_cal = deps["calibrate_table"](frame)
                except Exception:
                    new_cal = None
                if new_cal is not None:
                    cal = new_cal
            timer.add("calibrate", (time.perf_counter() - t0) * 1000.0)

            t0 = time.perf_counter()
            detections = deps["detect_balls"](frame, debug=ns.debug, cal=cal)
            table_pts = None
            if cal is not None and detections:
                try:
                    src_pts = np.array([[d.cx, d.cy] for d in detections], dtype=np.float32).reshape(-1, 2)
                    table_pts = np.asarray(deps["image_to_table"](cal, src_pts), dtype=np.float64).reshape(-1, 2)
                    if table_pts.shape[0] != len(detections):
                        table_pts = None
                except Exception:
                    table_pts = None
            timer.add("detect", (time.perf_counter() - t0) * 1000.0)

            t0 = time.perf_counter()
            valid_indices = deps["valid_table_indices"](
                detections, table_pts, deps["table_w"], deps["table_h"], deps["ball_r"]
            )
            cue_idx = deps["select_cue_index"](frame, detections, valid_indices)
            cue_xy = None
            balls = []
            if cue_idx is not None and table_pts is not None:
                cue_xy = (float(table_pts[cue_idx, 0]), float(table_pts[cue_idx, 1]))
                for i in valid_indices:
                    number = 0 if i == cue_idx else int(getattr(detections[i], "number", -1))
                    balls.append(deps["Ball"](number=number, x=float(table_pts[i, 0]), y=float(table_pts[i, 1])))
            shot = None
            if cal is None:
                shot = deps["refusal_shot"](deps["Shot"], "no_calibration")
            elif cue_xy is None:
                shot = deps["refusal_shot"](deps["Shot"], "cue_not_found")
            elif len(balls) < 2:
                shot = deps["refusal_shot"](deps["Shot"], "target_not_found")
            else:
                solved = deps["solve_best"](cue_xy, balls, legal=None)
                shot = solved if solved is not None else deps["refusal_shot"](deps["Shot"], "no_solution")
            ray = []
            if cue_xy is not None:
                try:
                    ray = list(deps["aim_ray"](cue_xy, balls, max_rails=2))
                except Exception:
                    ray = []
            timer.add("solve", (time.perf_counter() - t0) * 1000.0)

            t0 = time.perf_counter()
            deps["draw_overlay"](frame, cal, detections, shot, ray)
            timer.add("draw", (time.perf_counter() - t0) * 1000.0)
            frames += 1
    except KeyboardInterrupt:
        pass
    finally:
        try:
            source.close()
        except Exception:
            pass

    wall = max(1e-9, time.perf_counter() - t_loop0)
    fps = frames / wall
    summary = timer.summary()
    print(f"source: {ns.source}   frames: {frames}   fps: {fps:.1f}")
    stage_text = format_summary(summary, STAGES)
    if stage_text:
        print(stage_text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
