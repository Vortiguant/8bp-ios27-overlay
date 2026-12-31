"""Classical pool-ball detector: felt model -> non-felt blobs -> EDT cores -> classify."""
from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

try:
    from .calibrate import (
        calibration_from_felt_mask,
        felt_mask_hsv,
        table_to_image,
    )
except ImportError:  # pragma: no cover - direct script import fallback
    from calibrate import (  # type: ignore
        calibration_from_felt_mask,
        felt_mask_hsv,
        table_to_image,
    )

try:
    from .geometry import BALL_R, POCKET_R, POCKETS, TABLE_W
except ImportError:  # geometry.py not present yet: contract constants
    TABLE_W, BALL_R, POCKET_R = 254.0, 3.800475, 8.0
    POCKETS = {
        "TL": (0.0, 0.0), "TM": (127.0, 0.0), "TR": (254.0, 0.0),
        "BL": (0.0, 127.0), "BM": (127.0, 127.0), "BR": (254.0, 127.0),
    }

# --- tunables ----------------------------------------------------------------
BALL_DIFF_THRESH = 58       # L1 BGR distance from mean felt colour
SAMPLE_R_FRAC = 0.80        # classify inside this fraction of the ball radius
WHITE_S_MAX = 82            # low saturation ...
WHITE_V_MIN = 110           # ... and bright enough = white
STRIPE_WHITE_FRAC = 0.20    # white fraction above this = stripe (solids ~0.09-0.14, stripes ~0.27+)
CUE_WHITE_FRAC = 0.62       # cue ball is mostly white
CUE_V_MIN = 140
CUE_S_MAX = 70
EIGHT_V_MAX = 62            # mean V below this (and not cue) = 8-ball
POCKET_EXCL_FACTOR = 1.16   # pocket exclusion radius in POCKET_R units

_K5 = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
_K7 = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7))

# Reference ball colours (BGR, same nominal palette as synth) for hue/value voting.
_PALETTE_BGR = {
    1: (0, 200, 240),    # yellow
    2: (210, 70, 20),    # blue
    3: (25, 30, 205),    # red
    4: (160, 40, 115),   # purple
    5: (0, 120, 250),    # orange
    6: (20, 95, 20),     # green
    7: (35, 45, 115),    # maroon
}
_SHADE_V = 0.70             # mean V of saturated ball pixels / palette V (shaded sphere)


def _bgr_to_hv(bgr):
    px = np.array([[bgr]], dtype=np.uint8)
    hsv = cv2.cvtColor(px, cv2.COLOR_BGR2HSV)[0, 0]
    return float(hsv[0]), float(hsv[2])


_PALETTE_ITEMS = tuple(
    (n, _bgr_to_hv(c)[0], _bgr_to_hv(c)[1] * _SHADE_V)
    for n, c in sorted(_PALETTE_BGR.items())
)


@dataclass
class DetectedBall:
    cx: float
    cy: float
    r: float
    number: int
    solid: bool | None
    conf: float


def _classify(hsv: np.ndarray, cx: float, cy: float, r: float):
    """Return (number, solid, conf) from pixels inside the ball disc."""
    rad = SAMPLE_R_FRAC * r
    h, w = hsv.shape[:2]
    x0 = max(0, int(np.floor(cx - rad)))
    x1 = min(w, int(np.ceil(cx + rad)) + 1)
    y0 = max(0, int(np.floor(cy - rad)))
    y1 = min(h, int(np.ceil(cy + rad)) + 1)
    if x1 - x0 < 2 or y1 - y0 < 2:
        return -1, None, 0.0
    sub = hsv[y0:y1, x0:x1]
    yy = np.arange(y0, y1, dtype=np.float32)[:, None] + 0.5
    xx = np.arange(x0, x1, dtype=np.float32)[None, :] + 0.5
    inside = ((xx - cx) ** 2 + (yy - cy) ** 2) <= rad * rad
    pix = sub[inside]
    if pix.shape[0] < 4:
        return -1, None, 0.0
    H = pix[:, 0].astype(np.float32)
    S = pix[:, 1].astype(np.float32)
    V = pix[:, 2].astype(np.float32)

    white = (S < WHITE_S_MAX) & (V > WHITE_V_MIN)
    white_frac = float(white.mean())
    mean_v = float(V.mean())
    mean_s = float(S.mean())

    # cue: mostly white, bright, unsaturated
    if white_frac >= CUE_WHITE_FRAC and mean_v >= CUE_V_MIN and mean_s <= CUE_S_MAX:
        conf = float(np.clip(0.75 + 0.24 * (white_frac - CUE_WHITE_FRAC) / (1.0 - CUE_WHITE_FRAC), 0.75, 0.99))
        return 0, True, conf
    # eight: darkest ball on the table
    if mean_v <= EIGHT_V_MAX and white_frac < 0.40:
        conf = float(np.clip(0.70 + 0.29 * (EIGHT_V_MAX - mean_v) / EIGHT_V_MAX, 0.70, 0.99))
        return 8, True, conf

    coloured = (S >= 80) & (V >= 55)
    ncol = int(coloured.sum())
    stripe = white_frac > STRIPE_WHITE_FRAC
    if ncol < 6:
        solid = None if white_frac < 0.05 else (not stripe)
        return -1, solid, 0.2

    hcol = H[coloured]
    vcol = V[coloured]
    ang = hcol * (np.pi / 90.0)  # OpenCV hue period 180 -> 2*pi
    mean_h = float((np.arctan2(float(np.sin(ang).mean()), float(np.cos(ang).mean())) * 90.0 / np.pi) % 180.0)
    mean_vc = float(vcol.mean())

    best_n = -1
    c1 = 1e18
    c2 = 1e18
    for n, href, vref in _PALETTE_ITEMS:
        dh = abs(mean_h - href)
        dh = min(dh, 180.0 - dh)
        dv = abs(mean_vc - vref)
        cost = (dh / 7.0) ** 2 + (dv / 55.0) ** 2
        if cost < c1:
            c2 = c1
            c1 = cost
            best_n = n
        elif cost < c2:
            c2 = cost
    margin = (c2 - c1) / (c2 + c1 + 1e-6)
    wf_dist = abs(white_frac - STRIPE_WHITE_FRAC)
    conf = 0.45 + 0.35 * float(np.clip(margin, 0.0, 1.0)) + 0.2 * float(np.clip(wf_dist / 0.12, 0.0, 1.0))
    conf = float(np.clip(conf, 0.3, 0.97))
    if c1 > 14.0:
        return -1, (not stripe), float(min(conf, 0.3))
    number = best_n + (8 if stripe else 0)
    return number, (not stripe), conf


def detect_balls(frame_bgr, debug: bool = False, cal=None) -> list[DetectedBall]:
    """Detect balls on a BGR frame. Best-effort: returns [] when no table is found.

    ``cal`` is an optional Calibration (e.g. a manual 4-corner quad) that replaces
    felt auto-calibration for the table geometry. Real camera frames whose felt
    hue falls outside the default green window still work when ``cal`` is given.
    """
    if frame_bgr is None or not hasattr(frame_bgr, "shape"):
        return []
    if getattr(frame_bgr, "ndim", 0) != 3 or frame_bgr.shape[2] != 3:
        return []
    h, w = int(frame_bgr.shape[0]), int(frame_bgr.shape[1])
    if h < 48 or w < 48:
        return []

    hsv = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2HSV)
    raw = felt_mask_hsv(hsv)
    if cal is None:
        cal = calibration_from_felt_mask(raw, w, h)
    if cal is None:
        return []
    quad = cal.quad

    # perspective radius band from the quad
    st = float(np.linalg.norm(quad[1] - quad[0])) / TABLE_W
    sb = float(np.linalg.norm(quad[2] - quad[3])) / TABLE_W
    r_min_exp = BALL_R * min(st, sb)
    r_max_exp = BALL_R * max(st, sb)
    if r_min_exp < 2.0:
        return []

    # table bounding-box crop: heavy stages run on ~55% of a 1080p frame
    bx0 = max(0, int(np.floor(float(quad[:, 0].min()))) - 2)
    by0 = max(0, int(np.floor(float(quad[:, 1].min()))) - 2)
    bx1 = min(w, int(np.ceil(float(quad[:, 0].max()))) + 3)
    by1 = min(h, int(np.ceil(float(quad[:, 1].max()))) + 3)
    cw, ch = bx1 - bx0, by1 - by0
    if cw < 16 or ch < 16:
        return []
    off = np.array([bx0, by0], dtype=np.float32)

    # table interior ROI: quad minus edge pixels, minus pockets
    roi = np.zeros((ch, cw), dtype=np.uint8)
    cv2.fillPoly(roi, [np.round(quad - off).astype(np.int32)], 255)
    roi = cv2.erode(roi, _K7)
    pk_t = np.array(list(POCKETS.values()), dtype=np.float64)
    pk_img = table_to_image(cal, pk_t)
    pk_dx = table_to_image(cal, pk_t + np.array([POCKET_R, 0.0]))
    pk_dy = table_to_image(cal, pk_t + np.array([0.0, POCKET_R]))
    pk_r = 0.5 * (np.hypot(pk_dx[:, 0] - pk_img[:, 0], pk_dx[:, 1] - pk_img[:, 1])
                  + np.hypot(pk_dy[:, 0] - pk_img[:, 0], pk_dy[:, 1] - pk_img[:, 1]))
    for (px, py), pr in zip(pk_img, pk_r):
        cv2.circle(roi, (int(round(px)) - bx0, int(round(py)) - by0),
                   max(3, int(round(POCKET_EXCL_FACTOR * pr))), 0, -1)

    # felt colour model: mean BGR over felt pixels inside the ROI; with a manual
    # calibration under odd lighting the green-hue mask can be empty, so fall back
    # to the per-channel median of the playing area (felt dominates that area).
    crop = frame_bgr[by0:by1, bx0:bx1]
    felt_sel = cv2.bitwise_and(raw[by0:by1, bx0:bx1], roi)
    mean = None
    roi_nz = cv2.countNonZero(roi)
    # The green-hue mask must cover a meaningful share of the playing area; a few
    # hundred stray pixels (e.g. blue balls under a hue shift) are not felt.
    if cv2.countNonZero(felt_sel) >= max(200, int(0.05 * roi_nz)):
        mean = cv2.mean(crop, mask=felt_sel)
    elif roi_nz >= 200:
        pix = crop[roi > 0]
        if pix.shape[0] >= 200:
            med = np.median(pix.reshape(-1, 3), axis=0)
            mean = (float(med[0]), float(med[1]), float(med[2]), 0.0)
    if mean is None:
        return []
    fb, fg, fr = int(round(mean[0])), int(round(mean[1])), int(round(mean[2]))

    # non-felt mask: L1 colour distance from felt
    b, g, r = cv2.split(crop)
    mad = cv2.add(cv2.add(cv2.absdiff(b, fb), cv2.absdiff(g, fg)), cv2.absdiff(r, fr))
    mask = cv2.threshold(mad, BALL_DIFF_THRESH, 255, cv2.THRESH_BINARY)[1]
    cv2.bitwise_and(mask, roi, dst=mask)
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, _K5)   # kills 3 px guideline + specks

    # Fill small enclosed holes (specular highlights on green balls match felt colour).
    # Inter-ball gaps are rejected by size so touching balls stay separate.
    inv = cv2.bitwise_not(mask)
    cv2.floodFill(inv, None, (0, 0), 0)
    nz = cv2.findNonZero(inv)
    if nz is not None:
        hx, hy, hw_, hh_ = cv2.boundingRect(nz)
        inv_c = inv[hy:hy + hh_, hx:hx + hw_]
        nh, hlab, hstats, _ = cv2.connectedComponentsWithStats(inv_c, connectivity=4)
        hole_area = 0.4 * np.pi * r_min_exp * r_min_exp
        hole_side = 1.0 * r_min_exp
        for i in range(1, nh):
            a = int(hstats[i, cv2.CC_STAT_AREA])
            bw_ = int(hstats[i, cv2.CC_STAT_WIDTH])
            bh_ = int(hstats[i, cv2.CC_STAT_HEIGHT])
            if a <= hole_area and bw_ <= hole_side and bh_ <= hole_side:
                x0_ = int(hstats[i, cv2.CC_STAT_LEFT])
                y0_ = int(hstats[i, cv2.CC_STAT_TOP])
                sel_h = hlab[y0_:y0_ + bh_, x0_:x0_ + bw_] == i
                mask[hy + y0_:hy + y0_ + bh_, hx + x0_:hx + x0_ + bw_][sel_h] = 255

    # distance transform: every ball is a separate EDT core, even when touching
    edt = cv2.distanceTransform(mask, cv2.DIST_L2, 3)
    core_thr = max(2.5, 0.5 * r_min_exp)
    core = (edt > core_thr).astype(np.uint8)
    nlab, labels, stats, _ = cv2.connectedComponentsWithStats(core, connectivity=8)
    peaks = []
    for i in range(1, nlab):
        if int(stats[i, cv2.CC_STAT_AREA]) < 2:
            continue
        x0 = int(stats[i, cv2.CC_STAT_LEFT])
        y0 = int(stats[i, cv2.CC_STAT_TOP])
        bw_ = int(stats[i, cv2.CC_STAT_WIDTH])
        bh_ = int(stats[i, cv2.CC_STAT_HEIGHT])
        sub_l = labels[y0:y0 + bh_, x0:x0 + bw_]
        sub_e = edt[y0:y0 + bh_, x0:x0 + bw_]
        sel = sub_l == i
        wts = sub_e[sel].astype(np.float64)
        sw = float(wts.sum())
        if sw <= 0.0:
            continue
        ys, xs = np.nonzero(sel)
        cx = float(((xs + 0.5 + x0) * wts).sum() / sw)
        cy = float(((ys + 0.5 + y0) * wts).sum() / sw)
        r0 = float(wts.max())
        if r0 < 0.6 * r_min_exp or r0 > 1.5 * r_max_exp:
            continue
        peaks.append((cx, cy, r0))
    if not peaks:
        return []

    # refine centre/radius from full mask pixels (nearest peak wins -> touching split)
    pks = np.array(peaks, dtype=np.float64)
    refined = []
    for pi in range(pks.shape[0]):
        cx, cy, r0 = float(pks[pi, 0]), float(pks[pi, 1]), float(pks[pi, 2])
        rad = 1.30 * r0
        x0 = max(0, int(np.floor(cx - rad)))
        x1 = min(cw, int(np.ceil(cx + rad)) + 1)
        y0 = max(0, int(np.floor(cy - rad)))
        y1 = min(ch, int(np.ceil(cy + rad)) + 1)
        if x1 <= x0 or y1 <= y0:
            refined.append((cx, cy, r0))
            continue
        ys, xs = np.nonzero(mask[y0:y1, x0:x1])
        if ys.size == 0:
            refined.append((cx, cy, r0))
            continue
        gx = xs.astype(np.float64) + x0 + 0.5
        gy = ys.astype(np.float64) + y0 + 0.5
        d2 = (gx - cx) ** 2 + (gy - cy) ** 2
        keep = d2 <= rad * rad
        if not np.any(keep):
            refined.append((cx, cy, r0))
            continue
        gx, gy, d2k = gx[keep], gy[keep], d2[keep]
        if pks.shape[0] > 1:
            own = np.ones(gx.shape[0], dtype=bool)
            for pj in range(pks.shape[0]):
                if pj == pi:
                    continue
                qx, qy = float(pks[pj, 0]), float(pks[pj, 1])
                if abs(qx - cx) > 3.5 * r_max_exp or abs(qy - cy) > 3.5 * r_max_exp:
                    continue
                dj = (gx - qx) ** 2 + (gy - qy) ** 2
                own &= d2k <= dj
                if not np.any(own):
                    break
            gx, gy = gx[own], gy[own]
        cnt = gx.size
        if cnt < 0.35 * np.pi * r0 * r0:
            refined.append((cx, cy, r0))
            continue
        ncx = float(gx.mean())
        ncy = float(gy.mean())
        nr = float(np.sqrt(cnt / np.pi))
        if nr < 0.6 * r_min_exp or nr > 1.5 * r_max_exp:
            refined.append((cx, cy, r0))
        else:
            refined.append((ncx, ncy, nr))

    balls: list[DetectedBall] = []
    for cx, cy, rr in refined:
        gx_, gy_ = cx + bx0, cy + by0
        number, solid, conf = _classify(hsv, gx_, gy_, rr)
        balls.append(DetectedBall(cx=float(gx_), cy=float(gy_), r=float(rr),
                                  number=int(number), solid=solid, conf=float(conf)))
    balls.sort(key=lambda b_: (round(b_.cy, 1), round(b_.cx, 1)))
    return balls
