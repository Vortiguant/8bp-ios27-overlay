"""Table calibration: felt mask -> largest 4-gon -> homography (image px <-> table units)."""
from __future__ import annotations

from dataclasses import dataclass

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

TABLE_CORNERS = np.array(
    [[0.0, 0.0], [TABLE_W, 0.0], [TABLE_W, TABLE_H], [0.0, TABLE_H]], dtype=np.float32
)

# Felt HSV window (OpenCV H 0..179). Green cloth only: wood frame and dark cushions stay out.
FELT_HSV_LO = np.array((40, 70, 85), dtype=np.uint8)
FELT_HSV_HI = np.array((78, 255, 245), dtype=np.uint8)
MIN_FELT_AREA_FRAC = 0.01

_REFINE_SCHEDULE = ((0.05, 0.10), (0.012, 0.06), (0.004, 0.05), (0.0035, 0.05))


@dataclass
class Calibration:
    quad: np.ndarray    # (4,2) float32 image px, order TL, TR, BR, BL
    H: np.ndarray       # (3,3) float64 image px -> table units
    inv_H: np.ndarray   # (3,3) float64 table units -> image px
    width: int
    height: int


def order_quad(pts) -> np.ndarray:
    """Order 4 points as TL, TR, BR, BL (image coordinates, y down)."""
    p = np.asarray(pts, dtype=np.float32).reshape(4, 2)
    s = p.sum(axis=1)
    d = p[:, 1] - p[:, 0]
    idx = [int(np.argmin(s)), int(np.argmin(d)), int(np.argmax(s)), int(np.argmax(d))]
    if len(set(idx)) == 4:
        return p[idx].astype(np.float32)
    # Degenerate projections (e.g. diamond): fall back to centroid-angle sort.
    c = p.mean(axis=0)
    ang = np.arctan2(p[:, 1] - c[1], p[:, 0] - c[0])
    return p[np.argsort(ang)].astype(np.float32)


def manual_calibration(quad, width: int, height: int) -> Calibration:
    q = order_quad(quad)
    inv_H = cv2.getPerspectiveTransform(TABLE_CORNERS, q).astype(np.float64)
    H = np.linalg.inv(inv_H)
    return Calibration(quad=q, H=H, inv_H=inv_H, width=int(width), height=int(height))


def _apply_h(H: np.ndarray, pts) -> np.ndarray:
    p = np.asarray(pts, dtype=np.float64).reshape(-1, 2)
    if p.shape[0] == 0:
        return np.empty((0, 2), dtype=np.float64)
    ph = np.concatenate([p, np.ones((p.shape[0], 1), dtype=np.float64)], axis=1)
    q = ph @ H.T
    w = q[:, 2:3]
    w = np.where(np.abs(w) < 1e-12, 1e-12, w)
    return q[:, :2] / w


def image_to_table(cal: Calibration, pts) -> np.ndarray:
    """(N,2) image px -> (N,2) table units."""
    return _apply_h(cal.H, pts)


def table_to_image(cal: Calibration, pts) -> np.ndarray:
    """(N,2) table units -> (N,2) image px."""
    return _apply_h(cal.inv_H, pts)


def felt_mask_hsv(hsv_bgr: np.ndarray) -> np.ndarray:
    """Raw felt mask from an HSV image."""
    return cv2.inRange(hsv_bgr, FELT_HSV_LO, FELT_HSV_HI)


def _line_intersect(p1, d1, p2, d2):
    den = d1[0] * d2[1] - d1[1] * d2[0]
    if abs(den) < 1e-9:
        return None
    t = ((p2[0] - p1[0]) * d2[1] - (p2[1] - p1[1]) * d2[0]) / den
    return p1 + t * d1


def _quad_from_contour(contour, frame_shape) -> np.ndarray:
    hull = cv2.convexHull(contour)
    peri = cv2.arcLength(hull, True)
    hull_area = cv2.contourArea(hull)
    cand = None
    if peri > 0 and hull_area > 0:
        for frac in (0.02, 0.03, 0.015, 0.04, 0.05, 0.012, 0.06, 0.08):
            approx = cv2.approxPolyDP(hull, frac * peri, True)
            if len(approx) == 4 and cv2.isContourConvex(approx):
                if cv2.contourArea(approx) >= 0.5 * hull_area:
                    cand = approx.reshape(4, 2).astype(np.float32)
                    break
    if cand is None:
        cand = cv2.boxPoints(cv2.minAreaRect(hull)).astype(np.float32)
    rough = order_quad(cand)

    # Refine each side with a robust line fit over contour points close to it
    # (pocket notches and corner chamfers are outliers), then intersect lines.
    pts_all = contour.reshape(-1, 2).astype(np.float32)
    if pts_all.shape[0] < 20:
        return rough
    if pts_all.shape[0] > 4000:
        pts_all = pts_all[:: (pts_all.shape[0] // 4000) + 1]
    lines = []
    for i in range(4):
        a = rough[i].astype(np.float64)
        b = rough[(i + 1) % 4].astype(np.float64)
        ab = b - a
        L = float(np.hypot(ab[0], ab[1]))
        if L < 1e-6:
            return rough
        u0 = ab / L
        p0 = a.copy()
        d = u0.copy()
        # Iteratively re-fit: wide tolerance first (absorbs chamfered/truncated rough
        # corners and pocket notches), then tighten onto the true edge points.
        for tol_frac, margin in _REFINE_SCHEDULE:
            n = np.array([-d[1], d[0]], dtype=np.float64)
            rel = pts_all.astype(np.float64) - p0
            dist = np.abs(rel @ n)
            s = rel @ d
            sa = float((a - p0) @ d)
            sb = float((b - p0) @ d)
            lo, hi = (sa, sb) if sa <= sb else (sb, sa)
            span = hi - lo
            if span < 1e-6:
                break
            tol = max(2.2, tol_frac * L)
            sel = pts_all[(dist <= tol) & (s >= lo + margin * span) & (s <= hi - margin * span)]
            if sel.shape[0] < 10:
                break
            vx, vy, x0, y0 = cv2.fitLine(sel, cv2.DIST_HUBER, 0, 0.01, 0.01).ravel()
            dn = np.array([float(vx), float(vy)], dtype=np.float64)
            nd = float(np.hypot(dn[0], dn[1]))
            if nd < 1e-9:
                break
            dn /= nd
            if float(dn @ d) < 0.0:
                dn = -dn
            d = dn
            p0 = np.array([float(x0), float(y0)], dtype=np.float64)
        lines.append((p0, d))

    out = []
    for i in range(4):
        p1, d1 = lines[(i - 1) % 4]
        p2, d2 = lines[i]
        x = _line_intersect(p1, d1, p2, d2)
        out.append(x if x is not None else rough[i].astype(np.float64))
    out = np.array(out, dtype=np.float32)

    # Sanity: refinement must stay near the rough quad, else keep rough.
    minx, miny = rough.min(axis=0)
    maxx, maxy = rough.max(axis=0)
    diag = float(np.hypot(maxx - minx, maxy - miny))
    if diag <= 0 or float(np.max(np.abs(out - rough))) > 0.10 * diag:
        return rough
    return out


def calibration_from_felt_mask(raw_mask: np.ndarray, width: int, height: int):
    """Raw HSV felt mask -> Calibration | None."""
    w, h = int(width), int(height)
    if w < 32 or h < 32:
        return None
    # Holes (balls, pockets) do not matter for RETR_EXTERNAL, so no morphology here.
    # NONE keeps every edge pixel: straight felt edges must be dense for line fitting.
    contours, _ = cv2.findContours(raw_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    if not contours:
        return None
    contour = max(contours, key=cv2.contourArea)
    area = float(cv2.contourArea(contour))
    frame_area = float(w * h)
    if area < MIN_FELT_AREA_FRAC * frame_area or area > 0.98 * frame_area:
        return None
    quad = _quad_from_contour(contour, (h, w))
    if not np.all(np.isfinite(quad)):
        return None
    # Reject quads that are tiny or wildly non-convex.
    q_area = float(cv2.contourArea(quad.reshape(-1, 1, 2)))
    if q_area < 0.5 * MIN_FELT_AREA_FRAC * frame_area:
        return None
    if not cv2.isContourConvex(quad.reshape(-1, 1, 2).astype(np.float32)):
        return None
    return manual_calibration(quad, w, h)


def calibrate_table(frame_bgr) -> Calibration | None:
    """Detect the felt playing area and return its homography calibration, or None."""
    if frame_bgr is None or not hasattr(frame_bgr, "shape"):
        return None
    if getattr(frame_bgr, "ndim", 0) != 3 or frame_bgr.shape[2] != 3:
        return None
    h, w = int(frame_bgr.shape[0]), int(frame_bgr.shape[1])
    if h < 32 or w < 32:
        return None
    hsv = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2HSV)
    raw = felt_mask_hsv(hsv)
    return calibration_from_felt_mask(raw, w, h)
