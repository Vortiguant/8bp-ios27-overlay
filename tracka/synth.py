"""Synthetic pool frames rendered from table-unit ball positions.

Table space: 254 x 127 units, origin top-left, +x right, +y down.
Image space: 1920 x 1080 BGR by default; the felt quad is mapped by homography.
"""
from __future__ import annotations

import cv2
import numpy as np

try:
    from .geometry import BALL_R, POCKET_R, POCKETS, TABLE_H, TABLE_W
except ImportError:  # geometry.py not present yet: contract constants
    TABLE_W, TABLE_H, BALL_R, POCKET_R = 254.0, 127.0, 3.800475, 8.0
    POCKETS = {
        "TL": (0.0, 0.0), "TM": (127.0, 0.0), "TR": (254.0, 0.0),
        "BL": (0.0, 127.0), "BM": (127.0, 127.0), "BR": (254.0, 127.0),
    }

SYNTH_QUAD = np.array(
    [[300.0, 200.0], [1620.0, 200.0], [1780.0, 900.0], [140.0, 900.0]],
    dtype=np.float32,
)

_TABLE_CORNERS = np.array(
    [[0.0, 0.0], [TABLE_W, 0.0], [TABLE_W, TABLE_H], [0.0, TABLE_H]], dtype=np.float32
)

# --- palette (BGR) -----------------------------------------------------------
WOOD_BGR = (28, 50, 84)
CUSHION_BGR = (22, 74, 34)
FELT_CENTER_BGR = (48, 142, 60)
FELT_EDGE_BGR = (34, 110, 44)
POCKET_RIM_BGR = (58, 56, 54)
POCKET_BGR = (14, 14, 16)
GUIDELINE_BGR = (246, 246, 246)

CUE_BGR = (242, 243, 240)
NUM_BGR = {
    1: (0, 200, 240),   # yellow
    2: (210, 70, 20),   # blue
    3: (25, 30, 205),   # red
    4: (160, 40, 115),  # purple
    5: (0, 120, 250),   # orange
    6: (20, 95, 20),    # green (kept darker than the cloth)
    7: (35, 45, 115),   # maroon
    8: (24, 24, 24),    # black
}
for _n in range(9, 16):
    NUM_BGR[_n] = NUM_BGR[_n - 8]

# Pockets sit just outside the playing rect so the felt corners survive.
_POCKET_CENTERS_T = {
    "TL": (-3.0, -3.0), "TM": (TABLE_W / 2, -3.0), "TR": (TABLE_W + 3.0, -3.0),
    "BL": (-3.0, TABLE_H + 3.0), "BM": (TABLE_W / 2, TABLE_H + 3.0),
    "BR": (TABLE_W + 3.0, TABLE_H + 3.0),
}
_POCKET_RIM_R = 9.8
_POCKET_INNER_R = 8.3
_CUSHION_MARGIN = 9.0

_LIGHT = np.array([-0.50, -0.60, 0.62], dtype=np.float32)
_LIGHT /= np.linalg.norm(_LIGHT)
_HALF = _LIGHT + np.array([0.0, 0.0, 1.0], dtype=np.float32)
_HALF /= np.linalg.norm(_HALF)


def table_to_image(quad, pts) -> np.ndarray:
    """(N,2) table units -> (N,2) image px for the given quad (TL,TR,BR,BL)."""
    q = np.asarray(quad, dtype=np.float32).reshape(4, 2)
    M = cv2.getPerspectiveTransform(_TABLE_CORNERS, q).astype(np.float64)
    p = np.asarray(pts, dtype=np.float64).reshape(-1, 2)
    if p.shape[0] == 0:
        return np.empty((0, 2), dtype=np.float64)
    ph = np.concatenate([p, np.ones((p.shape[0], 1), dtype=np.float64)], axis=1)
    out = ph @ M.T
    return out[:, :2] / out[:, 2:3]


def _image_to_table(H: np.ndarray, pts) -> np.ndarray:
    p = np.asarray(pts, dtype=np.float64).reshape(-1, 2)
    ph = np.concatenate([p, np.ones((p.shape[0], 1), dtype=np.float64)], axis=1)
    out = ph @ H.T
    return out[:, :2] / out[:, 2:3]


def _circle_poly_t(cx: float, cy: float, radius: float, n: int = 32) -> np.ndarray:
    a = np.linspace(0.0, 2.0 * np.pi, n, endpoint=False)
    return np.stack([cx + radius * np.cos(a), cy + radius * np.sin(a)], axis=1)


def _ball_radius_px(quad, x: float, y: float) -> tuple[float, float]:
    """Return ((cx, cy), radius_px) for a ball centre in table units."""
    pts = np.array([[x, y], [x + BALL_R, y], [x, y + BALL_R]], dtype=np.float64)
    img = table_to_image(quad, pts)
    c = img[0]
    rx = float(np.hypot(*(img[1] - c)))
    ry = float(np.hypot(*(img[2] - c)))
    return c, 0.5 * (rx + ry)


def _render_ball_patch(number: int, r: float, off_x: float, off_y: float):
    """Supersampled shaded ball patch. Returns (bgr uint8 patch, alpha float32)."""
    ss = 3
    half = int(np.ceil(r)) + 2
    n = 2 * half * ss
    coords = (np.arange(n, dtype=np.float32) + 0.5) / ss - half
    dx = coords[None, :] + np.float32(off_x)
    dy = coords[:, None] + np.float32(off_y)
    rr = np.sqrt(dx * dx + dy * dy)
    inside = rr <= r

    base = np.empty((n, n, 3), dtype=np.float32)
    if number == 0:
        base[:] = CUE_BGR
    elif 9 <= number <= 15:
        base[:] = (240, 240, 238)
        band = np.abs(dy) <= 0.55 * r      # band height = 55% of diameter
        base[np.broadcast_to(band, (n, n))] = NUM_BGR[number]
    else:
        base[:] = NUM_BGR.get(number, (200, 200, 200))

    # sphere shading
    inv = 1.0 / max(r, 1e-3)
    rn = np.clip(rr * inv, 0.0, 1.0)
    nz = np.sqrt(np.maximum(0.0, 1.0 - rn * rn))
    nx = dx * inv
    ny = dy * inv
    diff = np.maximum(0.0, nx * _LIGHT[0] + ny * _LIGHT[1] + nz * _LIGHT[2])
    shade = (0.60 + 0.48 * diff) * (0.86 + 0.14 * nz)
    hdot = np.maximum(0.0, nx * _HALF[0] + ny * _HALF[1] + nz * _HALF[2])
    spec = 78.0 * np.power(hdot, 46.0)

    # number patch (white disc in the middle)
    rp = 0.33 * r
    if number != 0:
        patch = (dx * dx + (dy - 0.02 * r) ** 2) <= rp * rp
        base[patch] = (238, 238, 236)

    rgb = base * shade[..., None] + spec[..., None]
    img = np.clip(rgb, 0.0, 255.0).astype(np.uint8)

    if number != 0:
        txt = str(int(number))
        fscale = (0.64 * r * ss) / 26.0
        if len(txt) > 1:
            fscale *= 0.80
        thick = max(1, int(round(fscale * 1.7)))
        max_w = 1.65 * rp * ss
        for _ in range(6):
            (tw, th), _ = cv2.getTextSize(txt, cv2.FONT_HERSHEY_SIMPLEX, fscale, thick)
            if tw <= max_w:
                break
            fscale *= 0.86
        (tw, th), _ = cv2.getTextSize(txt, cv2.FONT_HERSHEY_SIMPLEX, fscale, thick)
        cx = int(round(half * ss - off_x * ss))
        cy = int(round(half * ss + 0.02 * r * ss - off_y * ss))
        org = (cx - tw // 2, cy + th // 2)
        if r * ss > 9:
            cv2.putText(img, txt, org, cv2.FONT_HERSHEY_SIMPLEX, fscale,
                        (18, 18, 18), thick, cv2.LINE_AA)

    out_sz = 2 * half
    alpha = cv2.resize(inside.astype(np.float32), (out_sz, out_sz),
                       interpolation=cv2.INTER_AREA)
    patch_u8 = cv2.resize(img, (out_sz, out_sz), interpolation=cv2.INTER_AREA)
    return patch_u8, alpha


def render_frame(balls=(), size=(1920, 1080), quad=None, seed: int = 0,
                 with_guideline: bool = False) -> np.ndarray:
    """Render a synthetic pool frame (BGR uint8) from (number, x, y) table-unit tuples."""
    w, h = int(size[0]), int(size[1])
    q = SYNTH_QUAD.copy() if quad is None else np.asarray(quad, dtype=np.float32).reshape(4, 2).copy()
    rng = np.random.default_rng(int(seed))

    inv_H = cv2.getPerspectiveTransform(_TABLE_CORNERS, q).astype(np.float64)  # table -> image
    H = np.linalg.inv(inv_H)                                                   # image -> table

    # --- wood background -----------------------------------------------------
    frame = np.empty((h, w, 3), dtype=np.float32)
    frame[:] = WOOD_BGR
    frame += rng.normal(0.0, 2.2, (h, w, 1)).astype(np.float32)
    yy = np.linspace(-1.0, 1.0, h, dtype=np.float32)[:, None]
    xx = np.linspace(-1.0, 1.0, w, dtype=np.float32)[None, :]
    vig = 1.0 - 0.09 * (xx * xx + yy * yy)
    frame *= vig[..., None]

    # --- cushion body (table-space rect expanded outward) ---------------------
    m = _CUSHION_MARGIN
    outer_t = np.array([[-m, -m], [TABLE_W + m, -m], [TABLE_W + m, TABLE_H + m], [-m, TABLE_H + m]],
                       dtype=np.float64)
    outer_i = table_to_image(q, outer_t)
    cv2.fillPoly(frame, [np.round(outer_i).astype(np.int32)], CUSHION_BGR, lineType=cv2.LINE_AA)

    # --- felt: table-space radial texture warped into the quad -----------------
    tw, th = 512, 256
    u = np.linspace(-1.0, 1.0, tw, dtype=np.float32)[None, :]
    v = np.linspace(-1.0, 1.0, th, dtype=np.float32)[:, None]
    rad = np.clip(np.sqrt(u * u + v * v) * 0.78, 0.0, 1.0)
    fall = (rad * rad)[..., None]
    tex = (np.array(FELT_CENTER_BGR, dtype=np.float32) * (1.0 - fall)
           + np.array(FELT_EDGE_BGR, dtype=np.float32) * fall)
    tex = np.broadcast_to(tex, (th, tw, 3)).astype(np.float32).copy()
    tex += rng.normal(0.0, 2.0, (th, tw, 1)).astype(np.float32)
    S = np.array([[TABLE_W / tw, 0.0, 0.0], [0.0, TABLE_H / th, 0.0], [0.0, 0.0, 1.0]], dtype=np.float64)
    felt = cv2.warpPerspective(np.clip(tex, 0, 255).astype(np.uint8), inv_H @ S, (w, h),
                               flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    felt_sel = np.zeros((h, w), dtype=np.uint8)
    cv2.fillPoly(felt_sel, [np.round(q).astype(np.int32)], 255)
    sel = felt_sel > 0
    frame[sel] = felt[sel]

    # --- pockets ----------------------------------------------------------------
    for key, (px_t, py_t) in _POCKET_CENTERS_T.items():
        rim = table_to_image(q, _circle_poly_t(px_t, py_t, _POCKET_RIM_R))
        cv2.fillPoly(frame, [np.round(rim).astype(np.int32)], POCKET_RIM_BGR, lineType=cv2.LINE_AA)
        inner = table_to_image(q, _circle_poly_t(px_t, py_t, _POCKET_INNER_R))
        cv2.fillPoly(frame, [np.round(inner).astype(np.int32)], POCKET_BGR, lineType=cv2.LINE_AA)

    # --- guideline (before balls so the cue ball sits on top) -------------------
    if with_guideline:
        for b in balls:
            if int(b[0]) == 0:
                gx, gy = float(b[1]), float(b[2])
                gl = table_to_image(q, [(gx + BALL_R + 0.6, gy), (TABLE_W - 4.0, gy)])
                p0 = (int(round(gl[0, 0])), int(round(gl[0, 1])))
                p1 = (int(round(gl[1, 0])), int(round(gl[1, 1])))
                cv2.line(frame, p0, p1, GUIDELINE_BGR, 3, cv2.LINE_AA)
                break

    out = np.clip(frame, 0.0, 255.0).astype(np.uint8)

    # --- balls --------------------------------------------------------------------
    for (number, x, y) in balls:
        number = int(number)
        (cx, cy), r = _ball_radius_px(q, float(x), float(y))
        if r < 1.0:
            continue
        cx_i = int(round(cx))
        cy_i = int(round(cy))
        patch, alpha = _render_ball_patch(number, r, cx_i - cx, cy_i - cy)
        out_sz = patch.shape[0]
        half = out_sz // 2
        x0 = cx_i - half
        y0 = cy_i - half
        x1 = x0 + out_sz
        y1 = y0 + out_sz
        x0c, y0c = max(0, x0), max(0, y0)
        x1c, y1c = min(w, x1), min(h, y1)
        if x1c <= x0c or y1c <= y0c:
            continue
        sx0, sy0 = x0c - x0, y0c - y0
        sx1, sy1 = sx0 + (x1c - x0c), sy0 + (y1c - y0c)
        a = alpha[sy0:sy1, sx0:sx1, None]
        roi = out[y0c:y1c, x0c:x1c].astype(np.float32)
        pp = patch[sy0:sy1, sx0:sx1].astype(np.float32)
        out[y0c:y1c, x0c:x1c] = np.clip(roi * (1.0 - a) + pp * a, 0.0, 255.0).astype(np.uint8)

    return out


def demo_rack() -> list[tuple[int, float, float]]:
    """Legal-looking 8-ball rack in table units (cue + 15 object balls)."""
    cue = (0, TABLE_W * 0.25, TABLE_H * 0.5)
    apex_x, mid_y = TABLE_W * 0.75, TABLE_H * 0.5
    spacing = 2.0 * BALL_R * 1.07
    dx = spacing * np.sin(np.radians(60.0))
    rows = [
        [1],
        [11, 2],
        [3, 8, 10],
        [9, 4, 14, 5],
        [6, 13, 7, 12, 15],
    ]
    balls = [cue]
    for k, row in enumerate(rows):
        x = apex_x + k * dx
        for j, num in enumerate(row):
            y = mid_y + (j - k / 2.0) * spacing
            balls.append((num, float(x), float(y)))
    return balls
