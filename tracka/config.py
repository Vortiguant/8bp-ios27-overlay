"""CLI configuration and small shared timing helpers for Track A."""
from __future__ import annotations

import argparse
import math
from dataclasses import dataclass, field
from typing import Sequence

import numpy as np

STAGES = ("capture", "calibrate", "detect", "solve", "draw")
DEFAULT_WIDTH = 1920
DEFAULT_HEIGHT = 1080
DEFAULT_FPS = 60.0
DEFAULT_READ_TIMEOUT_MS = 2000


@dataclass
class Config:
    source: str
    show: bool = True
    win32: bool = True
    max_frames: int = 0
    stats_json: str = ""
    calib_quad: str = ""
    debug: bool = False
    save: str = ""
    width: int = DEFAULT_WIDTH
    height: int = DEFAULT_HEIGHT
    fps: float = DEFAULT_FPS
    backend: str = "auto"
    rotate: int = 0
    read_timeout_ms: int = DEFAULT_READ_TIMEOUT_MS
    overlay_x: int | None = None
    overlay_y: int | None = None
    list_devices: bool = False


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m tracka.main",
        description="Track A pool assistant: capture -> calibrate -> detect -> solve -> overlay.",
    )
    parser.add_argument(
        "--source",
        default="",
        metavar="SPEC",
        help=(
            "video source: 'file:<path>', bare file path, 'dshow:<idx|name>', "
            "'msmf:<idx|name>', or a bare device index like '0'"
        ),
    )
    parser.add_argument(
        "--list-devices",
        action="store_true",
        help="list capture devices visible to OpenCV/DirectShow/MSMF and exit",
    )
    parser.add_argument("--headless", action="store_true", help="run the pipeline without any window")
    parser.add_argument(
        "--no-win32",
        action="store_true",
        help="do not use the Win32 layered overlay; use the cv2.imshow window instead",
    )
    parser.add_argument(
        "--width",
        type=int,
        default=DEFAULT_WIDTH,
        metavar="PX",
        help=f"requested capture width for device sources (default {DEFAULT_WIDTH})",
    )
    parser.add_argument(
        "--height",
        type=int,
        default=DEFAULT_HEIGHT,
        metavar="PX",
        help=f"requested capture height for device sources (default {DEFAULT_HEIGHT})",
    )
    parser.add_argument(
        "--fps",
        type=float,
        default=DEFAULT_FPS,
        metavar="RATE",
        help=f"requested capture frame rate for device sources (default {DEFAULT_FPS:g})",
    )
    parser.add_argument(
        "--backend",
        choices=("auto", "dshow", "msmf"),
        default="auto",
        help="capture backend override for device sources (default: auto = DirectShow then MSMF)",
    )
    parser.add_argument(
        "--rotate",
        type=int,
        choices=(0, 90, 180, 270),
        default=0,
        help="rotate captured frames clockwise by this many degrees (default 0)",
    )
    parser.add_argument(
        "--read-timeout-ms",
        type=int,
        default=DEFAULT_READ_TIMEOUT_MS,
        metavar="MS",
        help=f"live source read timeout in milliseconds (default {DEFAULT_READ_TIMEOUT_MS})",
    )
    parser.add_argument(
        "--overlay-pos",
        default="",
        metavar="X,Y",
        help="top-left position of the Win32 overlay window in screen pixels (default: centered)",
    )
    parser.add_argument(
        "--max-frames",
        type=int,
        default=0,
        metavar="N",
        help="stop after N frames (0 = run until source ends or Ctrl+C)",
    )
    parser.add_argument(
        "--stats",
        default="",
        metavar="OUT.json",
        help="write per-stage timing stats and the last shot as JSON",
    )
    parser.add_argument(
        "--save",
        default="",
        metavar="OUT.mp4",
        help="write the annotated video stream to this file",
    )
    parser.add_argument(
        "--quad",
        default="",
        metavar='"x1,y1;x2,y2;x3,y3;x4,y4"',
        help="manual calibration quad (image px, order TL,TR,BR,BL); overrides auto calibration",
    )
    parser.add_argument("--debug", action="store_true", help="pass debug=True to the detector")
    return parser


def parse_quad(spec: str) -> np.ndarray:
    """Parse 'x1,y1;x2,y2;x3,y3;x4,y4' into a (4,2) float32 array (TL,TR,BR,BL)."""
    text = str(spec or "").strip()
    if not text:
        raise ValueError("empty quad")
    groups = [g.strip() for g in text.split(";") if g.strip() != ""]
    if len(groups) != 4:
        raise ValueError(f"expected 4 'x,y' corner pairs separated by ';', got {len(groups)}")
    pts: list[tuple[float, float]] = []
    for i, group in enumerate(groups):
        parts = group.split(",")
        if len(parts) != 2:
            raise ValueError(f"corner {i + 1} is not 'x,y': {group!r}")
        try:
            x = float(parts[0].strip())
            y = float(parts[1].strip())
        except ValueError as exc:
            raise ValueError(f"corner {i + 1} has non-numeric coordinates: {group!r}") from exc
        if not (math.isfinite(x) and math.isfinite(y)):
            raise ValueError(f"corner {i + 1} has non-finite coordinates: {group!r}")
        pts.append((x, y))
    arr = np.asarray(pts, dtype=np.float32)
    x = arr[:, 0].astype(np.float64)
    y = arr[:, 1].astype(np.float64)
    area = 0.5 * abs(float(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1))))
    if area < 1e-3:
        raise ValueError("quad is degenerate (zero area)")
    return arr


def parse_overlay_pos(spec: str) -> tuple[int, int] | None:
    """Parse 'x,y' into (x, y) screen pixels; empty string -> None."""
    text = str(spec or "").strip()
    if not text:
        return None
    parts = [p.strip() for p in text.split(",")]
    if len(parts) != 2:
        raise ValueError(f"expected 'x,y', got {spec!r}")
    try:
        x, y = int(parts[0]), int(parts[1])
    except ValueError as exc:
        raise ValueError(f"non-integer overlay position: {spec!r}") from exc
    if x < 0 or y < 0:
        raise ValueError("overlay position must be >= 0")
    return x, y


def from_args(argv: Sequence[str] | None = None) -> Config:
    parser = build_parser()
    ns = parser.parse_args(list(argv) if argv is not None else None)
    source = (ns.source or "").strip()
    if not source and not ns.list_devices:
        parser.error("--source is required (unless --list-devices is given)")
    if ns.max_frames < 0:
        parser.error("--max-frames must be >= 0")
    if ns.width <= 0 or ns.height <= 0:
        parser.error("--width and --height must be > 0")
    if not (math.isfinite(ns.fps) and ns.fps > 0.0):
        parser.error("--fps must be > 0")
    if ns.read_timeout_ms <= 0:
        parser.error("--read-timeout-ms must be > 0")
    quad = (ns.quad or "").strip()
    if quad:
        try:
            parse_quad(quad)
        except ValueError as exc:
            parser.error(f"--quad: {exc}")
    overlay_pos = None
    if (ns.overlay_pos or "").strip():
        try:
            overlay_pos = parse_overlay_pos(ns.overlay_pos)
        except ValueError as exc:
            parser.error(f"--overlay-pos: {exc}")
    return Config(
        source=source,
        show=not ns.headless,
        win32=not ns.no_win32,
        max_frames=int(ns.max_frames),
        stats_json=ns.stats or "",
        calib_quad=quad,
        debug=bool(ns.debug),
        save=ns.save or "",
        width=int(ns.width),
        height=int(ns.height),
        fps=float(ns.fps),
        backend=str(ns.backend),
        rotate=int(ns.rotate),
        read_timeout_ms=int(ns.read_timeout_ms),
        overlay_x=overlay_pos[0] if overlay_pos is not None else None,
        overlay_y=overlay_pos[1] if overlay_pos is not None else None,
        list_devices=bool(ns.list_devices),
    )


@dataclass
class StageTimer:
    """Collects per-stage millisecond samples and summarizes mean/p95/max."""

    samples: dict[str, list[float]] = field(default_factory=dict)

    def add(self, stage: str, ms: float) -> None:
        self.samples.setdefault(stage, []).append(float(ms))

    def summary(self) -> dict[str, dict[str, float | int]]:
        out: dict[str, dict[str, float | int]] = {}
        for stage, values in self.samples.items():
            arr = np.asarray(values, dtype=np.float64)
            if arr.size == 0:
                out[stage] = {"mean": 0.0, "p95": 0.0, "max": 0.0, "n": 0}
                continue
            out[stage] = {
                "mean": float(arr.mean()),
                "p95": float(np.percentile(arr, 95)),
                "max": float(arr.max()),
                "n": int(arr.size),
            }
        return out


def format_summary(summary: dict[str, dict[str, float | int]], order: Sequence[str] = STAGES) -> str:
    lines: list[str] = []
    for name in order:
        stats = summary.get(name)
        if stats is None:
            continue
        lines.append(
            f"{name:<9} mean {float(stats['mean']):7.2f} ms   "
            f"p95 {float(stats['p95']):7.2f} ms   "
            f"max {float(stats['max']):7.2f} ms   n={int(stats['n'])}"
        )
    return "\n".join(lines)
