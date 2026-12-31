"""Track A pipeline entry point: python -m tracka.main --source ..."""
from __future__ import annotations

import json
import os
import sys
import time
from dataclasses import asdict, is_dataclass
from types import SimpleNamespace
from typing import Any, Sequence

import cv2
import numpy as np

from .capture import enumerate_devices, format_devices, open_source
from .config import Config, STAGES, StageTimer, format_summary, from_args, parse_quad

CALIB_INTERVAL = 60
CUE_WHITENESS_THRESHOLD = 80.0


def whiteness(frame_bgr: np.ndarray, cx: float, cy: float, r: float) -> float:
    """Mean HSV whiteness score (0..255) of a small patch at an image-px ball centre."""
    if frame_bgr is None or frame_bgr.ndim != 3 or frame_bgr.shape[2] < 3:
        return 0.0
    h, w = frame_bgr.shape[:2]
    rad = 3
    try:
        if r is not None and float(r) > 0:
            rad = int(max(2, min(8, round(float(r) * 0.6))))
    except Exception:
        rad = 3
    x = int(round(float(cx)))
    y = int(round(float(cy)))
    x0, x1 = max(0, x - rad), min(w, x + rad + 1)
    y0, y1 = max(0, y - rad), min(h, y + rad + 1)
    if x1 <= x0 or y1 <= y0:
        return 0.0
    patch = frame_bgr[y0:y1, x0:x1]
    hsv = cv2.cvtColor(patch, cv2.COLOR_BGR2HSV)
    v = float(hsv[..., 2].mean())
    s = float(hsv[..., 1].mean())
    return v * (1.0 - s / 255.0)


def select_cue_index(frame_bgr: np.ndarray, detections: Sequence[Any], valid_indices: Sequence[int]) -> int | None:
    """Pick the cue ball: number 0 if the detector labelled one, else the whitest unknown blob."""
    for i in valid_indices:
        if int(getattr(detections[i], "number", -1)) == 0:
            return int(i)
    best_i: int | None = None
    best_w = -1.0
    for i in valid_indices:
        d = detections[i]
        if int(getattr(d, "number", -1)) not in (0, -1):
            continue
        w = whiteness(frame_bgr, d.cx, d.cy, getattr(d, "r", 0.0))
        if w > best_w:
            best_w = w
            best_i = int(i)
    if best_i is not None and best_w >= CUE_WHITENESS_THRESHOLD:
        return best_i
    return None


def valid_table_indices(
    detections: Sequence[Any],
    table_pts: np.ndarray | None,
    table_w: float,
    table_h: float,
    ball_r: float,
) -> list[int]:
    """Indices of detections whose image centre maps to a finite point on (or just off) the table."""
    if table_pts is None:
        return []
    pts = np.asarray(table_pts, dtype=np.float64).reshape(-1, 2)
    out: list[int] = []
    count = min(len(detections), pts.shape[0])
    for i in range(count):
        x = float(pts[i, 0])
        y = float(pts[i, 1])
        if not (np.isfinite(x) and np.isfinite(y)):
            continue
        if -ball_r <= x <= table_w + ball_r and -ball_r <= y <= table_h + ball_r:
            out.append(i)
    return out


def refusal_shot(shot_cls: Any, reason: str) -> Any:
    """Build a 'none' Shot carrying a refusal reason for display and stats."""
    return shot_cls(
        kind="none",
        target=0,
        pocket="",
        heading_deg=0.0,
        cut_deg=0.0,
        power_hint=0.0,
        ghost=None,
        cue_path=(),
        object_path=(),
        score=0.0,
        reason=str(reason),
    )


def shot_to_json(shot: Any) -> Any:
    if shot is None:
        return None
    if is_dataclass(shot):
        try:
            return asdict(shot)
        except Exception:
            pass
    keys = (
        "kind", "target", "pocket", "heading_deg", "cut_deg", "power_hint",
        "ghost", "cue_path", "object_path", "score", "reason",
    )
    if hasattr(shot, "__dict__"):
        return {k: getattr(shot, k) for k in keys if hasattr(shot, k)}
    return {"repr": repr(shot)}


def _json_default(o: Any) -> Any:
    if isinstance(o, np.generic):
        return o.item()
    if isinstance(o, np.ndarray):
        return o.tolist()
    if isinstance(o, (set, frozenset)):
        return sorted(o, key=str)
    if isinstance(o, (tuple, list)):
        return list(o)
    return str(o)


def write_json(path: str, payload: Any) -> None:
    parent = os.path.dirname(os.path.abspath(path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, indent=2, default=_json_default)
        fh.write("\n")


def open_writer(path: str, fps: float, width: int, height: int) -> cv2.VideoWriter | None:
    """Open a video writer, trying mp4v first and XVID as fallback."""
    parent = os.path.dirname(os.path.abspath(path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    rate = float(fps) if np.isfinite(fps) and fps > 0 else 30.0
    for codec in ("mp4v", "XVID"):
        fourcc = cv2.VideoWriter_fourcc(*codec)
        writer = cv2.VideoWriter(path, fourcc, rate, (int(width), int(height)))
        if writer.isOpened():
            return writer
        try:
            writer.release()
        except Exception:
            pass
    return None


def _import_deps() -> SimpleNamespace:
    """Import the concurrently-developed vision/geometry modules with a clear error on failure."""
    try:
        from .geometry import (
            BALL_R,
            TABLE_H,
            TABLE_W,
            Ball,
            Shot,
            aim_ray,
            solve_best,
        )
        from .detect import detect_balls
        from .calibrate import calibrate_table, image_to_table, manual_calibration
    except Exception as exc:
        print(
            f"error: tracka pipeline modules are not available: {type(exc).__name__}: {exc}",
            file=sys.stderr,
        )
        print(
            "       required next to main.py: geometry.py, detect.py, calibrate.py (owners: geometry, vision)",
            file=sys.stderr,
        )
        raise SystemExit(2)
    try:
        from .overlay import Overlay, draw_overlay
    except Exception as exc:
        print(
            f"error: tracka.overlay failed to import: {type(exc).__name__}: {exc}",
            file=sys.stderr,
        )
        raise SystemExit(2)
    return SimpleNamespace(
        ball_r=float(BALL_R),
        table_w=float(TABLE_W),
        table_h=float(TABLE_H),
        Ball=Ball,
        Shot=Shot,
        aim_ray=aim_ray,
        solve_best=solve_best,
        detect_balls=detect_balls,
        calibrate_table=calibrate_table,
        image_to_table=image_to_table,
        manual_calibration=manual_calibration,
        Overlay=Overlay,
        draw_overlay=draw_overlay,
    )


def _describe_shot(shot: Any) -> str:
    if shot is None:
        return "none"
    reason = getattr(shot, "reason", "") or ""
    kind = getattr(shot, "kind", "none") or "none"
    if reason or kind == "none":
        return f"none ({reason or 'no_solution'})"
    return (
        f"{kind} T{getattr(shot, 'target', 0)} -> {getattr(shot, 'pocket', '')} "
        f"cut {float(getattr(shot, 'cut_deg', 0.0)):.1f} deg "
        f"score {float(getattr(shot, 'score', 0.0)):.2f}"
    )


def run(cfg: Config) -> int:
    deps = _import_deps()

    manual_quad = None
    if cfg.calib_quad:
        try:
            manual_quad = parse_quad(cfg.calib_quad)
        except ValueError as exc:
            print(f"error: invalid --quad: {exc}", file=sys.stderr)
            return 2

    try:
        source = open_source(
            cfg.source,
            backend=cfg.backend,
            width=cfg.width,
            height=cfg.height,
            fps=cfg.fps,
            rotate=cfg.rotate,
            read_timeout_ms=cfg.read_timeout_ms,
        )
        source.open()
    except Exception as exc:
        print(f"error: cannot open source {cfg.source!r}: {exc}", file=sys.stderr)
        return 1

    req_w = getattr(source, "requested_width", None)
    req_h = getattr(source, "requested_height", None)
    req_fps = getattr(source, "requested_fps", None)
    if req_w is not None and (source.width != req_w or source.height != req_h
                              or (req_fps is not None and abs(float(source.fps) - float(req_fps)) > 0.5)):
        print(
            f"note: {source.name} negotiated {source.width}x{source.height} @ {float(source.fps):.1f} fps "
            f"(requested {req_w}x{req_h} @ {float(req_fps):.1f} fps)",
            file=sys.stderr,
        )

    overlay = None
    if cfg.show:
        try:
            overlay = deps.Overlay(
                title="Pool Assistant", width=1280, height=720, win32=cfg.win32,
                x=cfg.overlay_x, y=cfg.overlay_y,
            )
        except Exception as exc:
            print(f"warning: overlay unavailable ({exc}); continuing without a window", file=sys.stderr)
            overlay = None

    timer = StageTimer()
    cal = None
    cal_mode = "manual" if manual_quad is not None else "auto"
    calib_events = 0
    frames = 0
    last_shot = None
    last_detections = 0
    rc = 0

    writer: cv2.VideoWriter | None = None
    writer_initialized = False

    t_loop0 = time.perf_counter()
    try:
        while True:
            if cfg.max_frames > 0 and frames >= cfg.max_frames:
                break

            # Capture
            t0 = time.perf_counter()
            ok, frame = source.read()
            timer.add("capture", (time.perf_counter() - t0) * 1000.0)
            if not ok or frame is None:
                break
            frame = np.ascontiguousarray(frame)

            # Calibrate (manual quad once, or auto every CALIB_INTERVAL frames / until valid)
            t0 = time.perf_counter()
            if manual_quad is not None:
                if cal is None:
                    try:
                        cal = deps.manual_calibration(manual_quad, int(frame.shape[1]), int(frame.shape[0]))
                        calib_events += 1
                    except Exception as exc:
                        timer.add("calibrate", (time.perf_counter() - t0) * 1000.0)
                        print(f"error: manual calibration failed: {exc}", file=sys.stderr)
                        rc = 2
                        break
            elif cal is None or frames % CALIB_INTERVAL == 0:
                try:
                    new_cal = deps.calibrate_table(frame)
                except Exception as exc:
                    new_cal = None
                    if cfg.debug:
                        print(f"debug: calibrate_table raised: {type(exc).__name__}: {exc}", file=sys.stderr)
                if new_cal is not None:
                    cal = new_cal
                    calib_events += 1
            timer.add("calibrate", (time.perf_counter() - t0) * 1000.0)

            # Detect + image->table conversion
            t0 = time.perf_counter()
            detections = deps.detect_balls(frame, debug=cfg.debug, cal=cal)
            last_detections = len(detections)
            table_pts = None
            if cal is not None and detections:
                try:
                    src_pts = np.array([[d.cx, d.cy] for d in detections], dtype=np.float32).reshape(-1, 2)
                    table_pts = np.asarray(deps.image_to_table(cal, src_pts), dtype=np.float64).reshape(-1, 2)
                    if table_pts.shape[0] != len(detections):
                        table_pts = None
                except Exception as exc:
                    table_pts = None
                    if cfg.debug:
                        print(f"debug: image_to_table raised: {type(exc).__name__}: {exc}", file=sys.stderr)
            timer.add("detect", (time.perf_counter() - t0) * 1000.0)

            # Cue selection + solve + aim ray
            t0 = time.perf_counter()
            valid_indices = valid_table_indices(
                detections, table_pts, deps.table_w, deps.table_h, deps.ball_r
            )
            cue_idx = select_cue_index(frame, detections, valid_indices)
            cue_xy: tuple[float, float] | None = None
            balls_for_solver: list[Any] = []
            if cue_idx is not None and table_pts is not None:
                cue_xy = (float(table_pts[cue_idx, 0]), float(table_pts[cue_idx, 1]))
                for i in valid_indices:
                    number = 0 if i == cue_idx else int(getattr(detections[i], "number", -1))
                    balls_for_solver.append(
                        deps.Ball(
                            number=number,
                            x=float(table_pts[i, 0]),
                            y=float(table_pts[i, 1]),
                        )
                    )
            shot = None
            if cal is None:
                shot = refusal_shot(deps.Shot, "no_calibration")
            elif cue_xy is None:
                shot = refusal_shot(deps.Shot, "cue_not_found")
            elif len(balls_for_solver) < 2:
                shot = refusal_shot(deps.Shot, "target_not_found")
            else:
                solved = deps.solve_best(cue_xy, balls_for_solver, legal=None)
                shot = solved if solved is not None else refusal_shot(deps.Shot, "no_solution")

            ray: list[Any] = []
            if cue_xy is not None:
                try:
                    ray = list(deps.aim_ray(cue_xy, balls_for_solver, max_rails=2))
                except Exception as exc:
                    ray = []
                    if cfg.debug:
                        print(f"debug: aim_ray raised: {type(exc).__name__}: {exc}", file=sys.stderr)
            timer.add("solve", (time.perf_counter() - t0) * 1000.0)

            # Draw overlay
            t0 = time.perf_counter()
            annotated = deps.draw_overlay(frame, cal, detections, shot, ray)
            timer.add("draw", (time.perf_counter() - t0) * 1000.0)

            # Save annotated stream
            if cfg.save and not writer_initialized:
                writer_initialized = True
                fps_hint = float(source.fps) if np.isfinite(source.fps) and source.fps > 0 else 30.0
                writer = open_writer(cfg.save, fps_hint, annotated.shape[1], annotated.shape[0])
                if writer is None:
                    print(f"error: cannot open video writer for: {cfg.save}", file=sys.stderr)
                    rc = 1
            if writer is not None:
                writer.write(annotated)

            # Display
            if overlay is not None:
                overlay.show(annotated)
                if overlay.closed:
                    break

            last_shot = shot
            frames += 1
    except KeyboardInterrupt:
        pass
    finally:
        try:
            source.close()
        except Exception:
            pass
        if writer is not None:
            try:
                writer.release()
            except Exception:
                pass
        if overlay is not None:
            try:
                overlay.close()
            except Exception:
                pass

    wall = max(1e-9, time.perf_counter() - t_loop0)
    fps = frames / wall
    summary = timer.summary()
    if frames == 0 and rc == 0:
        reason = getattr(source, "last_error", "") or "source delivered no frames"
        print(f"error: no frames captured from {cfg.source!r} ({reason})", file=sys.stderr)
        rc = 1

    print(f"source: {cfg.source}   frames: {frames}   fps: {fps:.1f}")
    stage_text = format_summary(summary, STAGES)
    if stage_text:
        print(stage_text)
    print(f"last shot: {_describe_shot(last_shot)}")

    if cfg.stats_json:
        payload = {
            "source": cfg.source,
            "frames": frames,
            "fps": round(float(fps), 3),
            "wall_s": round(float(wall), 4),
            "stages_ms": summary,
            "capture": {
                "name": getattr(source, "name", cfg.source),
                "width": int(getattr(source, "width", 0) or 0),
                "height": int(getattr(source, "height", 0) or 0),
                "fps": float(getattr(source, "fps", 0.0) or 0.0),
                "backend": str(getattr(source, "backend_used", "") or ""),
                "rotate": int(cfg.rotate),
            },
            "calibration": {
                "mode": cal_mode,
                "valid": cal is not None,
                "events": calib_events,
            },
            "last_detections": last_detections,
            "last_shot": shot_to_json(last_shot),
        }
        try:
            write_json(cfg.stats_json, payload)
        except Exception as exc:
            print(f"error: cannot write stats {cfg.stats_json!r}: {exc}", file=sys.stderr)
            rc = 1
    return rc


def main(argv: Sequence[str] | None = None) -> int:
    cfg = from_args(argv)
    if cfg.list_devices:
        print(format_devices(enumerate_devices(cfg.backend)))
        if not cfg.source:
            return 0
    return run(cfg)


if __name__ == "__main__":
    raise SystemExit(main())
