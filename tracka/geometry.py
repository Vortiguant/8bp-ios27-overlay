"""Pure 8-ball geometry for the Track A assistant.

Table playing area is 254 x 127 table units, origin top-left, x right, y down.
Ball centres live in [BALL_R, TABLE_W - BALL_R] x [BALL_R, TABLE_H - BALL_R].
Angles are degrees, 0 = +x, positive toward +y, normalized to (-180, 180].

Scoring (Shot.score, 0..1, higher is better, 0 for invalid shots)
    cut_score   = cos(cut)^2                      (straight = 1, 80 deg ~ 0.03)
    dist_score  = 1 / (1 + total / 150)           (total = cue travel + object travel)
    power_hint  = clamp(0.12 + 0.55 * total / diag
                        + 0.35 * (1 - cos(cut)) + 0.06 * rails, 0.05, 1)
    score       = (0.60 * cut_score + 0.25 * dist_score
                   + 0.15 * (1 - power_hint)) * bank_factor
    bank_factor = 1.0 direct, 0.72 one-rail bank, 0.55 two-rail bank.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace
from typing import Iterable, Sequence

TABLE_W = 254.0
TABLE_H = 127.0
BALL_R = 3.800475
POCKET_R = 8.0
CUSHION_RESTITUTION = 0.79

POCKETS: dict[str, tuple[float, float]] = {
    "TL": (0.0, 0.0),
    "TM": (TABLE_W * 0.5, 0.0),
    "TR": (TABLE_W, 0.0),
    "BL": (0.0, TABLE_H),
    "BM": (TABLE_W * 0.5, TABLE_H),
    "BR": (TABLE_W, TABLE_H),
}

# Centre-space boundaries (ball centre at rest against a cushion).
_MIN_X = BALL_R
_MAX_X = TABLE_W - BALL_R
_MIN_Y = BALL_R
_MAX_Y = TABLE_H - BALL_R

CONTACT_DIST = 2.0 * BALL_R
BLOCK_LIMIT = CONTACT_DIST * 0.98
_EPS = 1e-9
_POS_TOL = 1e-6
_TABLE_DIAG = math.hypot(TABLE_W, TABLE_H)

DEFAULT_MAX_CUT_DEG = 80.0

# Scoring weights (see module docstring).
_W_CUT = 0.60
_W_DIST = 0.25
_W_POWER = 0.15
_DIST_SCALE = 150.0
_BANK_FACTOR = {0: 1.0, 1: 0.72, 2: 0.55}


@dataclass(frozen=True)
class Vec2:
    x: float
    y: float


@dataclass(frozen=True)
class Ball:
    number: int  # 0 = cue, 1..15
    x: float
    y: float


@dataclass(frozen=True)
class Shot:
    kind: str  # "direct" | "bank" | "none"
    target: int  # ball number (0 = unspecified, e.g. solve_direct / solve_bank)
    pocket: str  # key in POCKETS, "" for none
    heading_deg: float  # cue heading
    cut_deg: float  # 0 = straight; 90 = perpendicular
    power_hint: float  # 0..1
    ghost: tuple[float, float] | None
    cue_path: tuple[tuple[float, float], ...]
    object_path: tuple[tuple[float, float], ...]
    score: float  # 0..1, higher better; 0 for invalid
    reason: str  # "" valid, else refusal key


# ---------------------------------------------------------------------------
# Small numeric helpers
# ---------------------------------------------------------------------------

def _unit(dx: float, dy: float) -> tuple[float, float] | None:
    d = math.hypot(dx, dy)
    if d < 1e-12 or not math.isfinite(d):
        return None
    return (dx / d, dy / d)


def _norm_deg(angle: float) -> float:
    a = math.fmod(angle, 360.0)
    if a <= -180.0:
        a += 360.0
    elif a > 180.0:
        a -= 360.0
    return a


def _xy(p) -> tuple[float, float]:
    """Accept Vec2, Ball, (x, y) or anything with .x/.y."""
    if hasattr(p, "x") and hasattr(p, "y"):
        return float(p.x), float(p.y)
    return float(p[0]), float(p[1])


def _in_box(x: float, y: float, tol: float = 1e-7) -> bool:
    return (_MIN_X - tol <= x <= _MAX_X + tol
            and _MIN_Y - tol <= y <= _MAX_Y + tol)


def _clamp_x(x: float) -> float:
    return _MIN_X if x < _MIN_X else (_MAX_X if x > _MAX_X else x)


def _clamp_y(y: float) -> float:
    return _MIN_Y if y < _MIN_Y else (_MAX_Y if y > _MAX_Y else y)


def _pt_seg_dist(p, a, b) -> float:
    abx = b[0] - a[0]
    aby = b[1] - a[1]
    l2 = abx * abx + aby * aby
    if l2 <= 1e-18:
        return math.hypot(p[0] - a[0], p[1] - a[1])
    t = ((p[0] - a[0]) * abx + (p[1] - a[1]) * aby) / l2
    if t < 0.0:
        t = 0.0
    elif t > 1.0:
        t = 1.0
    return math.hypot(p[0] - (a[0] + t * abx), p[1] - (a[1] + t * aby))


def _blocked(a, b, blockers: Sequence[tuple[float, float]]) -> bool:
    for p in blockers:
        if _pt_seg_dist(p, a, b) < BLOCK_LIMIT:
            return True
    return False


def _clean_blockers(blockers: Iterable, cue, target) -> tuple[tuple[float, float], ...]:
    """Drop non-finite entries and any entry sitting on the cue or target."""
    out: list[tuple[float, float]] = []
    if not blockers:
        return ()
    for b in blockers:
        bx, by = _xy(b)
        if not (math.isfinite(bx) and math.isfinite(by)):
            continue
        if math.hypot(bx - cue[0], by - cue[1]) < 1e-6:
            continue
        if math.hypot(bx - target[0], by - target[1]) < 1e-6:
            continue
        out.append((bx, by))
    return tuple(out)


def _heading_cut(cue, ghost, obj_dir) -> tuple[tuple[float, float], float, float]:
    """Return (heading unit, cut_cos, cut_deg) for cue -> ghost vs obj_dir."""
    h = _unit(ghost[0] - cue[0], ghost[1] - cue[1])
    if h is None:
        # Cue is already touching the ghost spot: a dead straight push.
        return obj_dir, 1.0, 0.0
    cut_cos = h[0] * obj_dir[0] + h[1] * obj_dir[1]
    cut_cos = max(-1.0, min(1.0, cut_cos))
    return h, cut_cos, math.degrees(math.acos(cut_cos))


def _heading_deg(h: tuple[float, float]) -> float:
    return _norm_deg(math.degrees(math.atan2(h[1], h[0])))


def _scratch_at(ghost, h, obj_dir) -> bool:
    """True when the cue's post-contact tangent ray passes within POCKET_R
    of any pocket (conservative: straight ray, closest approach, no bounce)."""
    d = h[0] * obj_dir[0] + h[1] * obj_dir[1]
    tangent = _unit(h[0] - d * obj_dir[0], h[1] - d * obj_dir[1])
    if tangent is None:
        return False  # dead straight stop, cue stays at the ghost spot
    gx, gy = ghost
    tx, ty = tangent
    for px, py in POCKETS.values():
        s = (px - gx) * tx + (py - gy) * ty
        if s <= 0.0:
            continue
        cx = gx + tx * s
        cy = gy + ty * s
        if math.hypot(cx - px, cy - py) <= POCKET_R + _EPS:
            return True
    return False


def _score(cut_cos: float, total: float, rails: int) -> tuple[float, float]:
    """Return (score, power_hint); formula documented in the module docstring."""
    c = max(0.0, min(1.0, cut_cos))
    cut_score = c * c
    dist = max(0.0, total)
    dist_score = 1.0 / (1.0 + dist / _DIST_SCALE)
    power = 0.12 + 0.55 * (dist / _TABLE_DIAG) + 0.35 * (1.0 - c) + 0.06 * rails
    power = max(0.05, min(1.0, power))
    raw = _W_CUT * cut_score + _W_DIST * dist_score + _W_POWER * (1.0 - power)
    score = max(0.0, min(1.0, raw * _BANK_FACTOR[rails]))
    return score, power


def _refuse(reason: str, heading: float = 0.0, cut: float = 0.0,
            ghost: tuple[float, float] | None = None,
            cue_path: Sequence[tuple[float, float]] = (),
            object_path: Sequence[tuple[float, float]] = (),
            target: int = 0) -> Shot:
    return Shot(
        kind="none",
        target=target,
        pocket="",
        heading_deg=_norm_deg(heading),
        cut_deg=cut,
        power_hint=0.0,
        ghost=ghost,
        cue_path=tuple(cue_path),
        object_path=tuple(object_path),
        score=0.0,
        reason=reason,
    )


# ---------------------------------------------------------------------------
# Legal targets
# ---------------------------------------------------------------------------

_SOLIDS = frozenset(range(1, 8))
_STRIPES = frozenset(range(9, 16))
_GROUPS = (None, "open", "solids", "stripes", "eight")


def legal_targets(balls: Sequence[Ball], group: str | None,
                  potted: Sequence[int] = ()) -> set[int]:
    """Ball numbers the shooter may legally strike first.

    group: None / "open" = open table (all non-8 balls; 8 only when it is the
    only ball left), "solids" = 1-7 (8 once all solids are gone), "stripes" =
    9-15 (8 once all stripes are gone), "eight" = {8}.
    Cue (0) is never returned; every ball in `potted` is excluded.
    """
    key = group.strip().lower() if isinstance(group, str) else group
    if key not in _GROUPS:
        raise ValueError(f"unknown group: {group!r}")
    potted_set = {int(n) for n in potted}
    on_table = {
        int(b.number) for b in balls
        if int(b.number) != 0 and int(b.number) not in potted_set
        and 1 <= int(b.number) <= 15
    }
    eight = {8} if 8 in on_table else set()
    if key == "eight":
        return eight
    if key == "solids":
        own = on_table & _SOLIDS
    elif key == "stripes":
        own = on_table & _STRIPES
    else:  # open table
        own = on_table - {8}
    return own if own else eight


# ---------------------------------------------------------------------------
# Aim ray
# ---------------------------------------------------------------------------

def _ray_start_dir(cue_xy, angle_deg, direction) -> tuple[tuple[float, float], tuple[float, float]]:
    """Decode cue_xy: (x, y), (x, y, angle_deg), or ((x, y), (through_x, through_y)).
    Direction precedence: `direction` > `angle_deg` > 3-tuple > two-point form > +x.
    """
    two_point = None
    if hasattr(cue_xy, "x") and hasattr(cue_xy, "y"):
        start = (float(cue_xy.x), float(cue_xy.y))
    else:
        seq = list(cue_xy)
        if len(seq) == 2 and not isinstance(seq[0], (int, float)):
            a, b = _xy(seq[0]), _xy(seq[1])
            start = a
            two_point = _unit(b[0] - a[0], b[1] - a[1])
        else:
            start = (float(seq[0]), float(seq[1]))
            if len(seq) >= 3 and angle_deg is None and direction is None:
                angle_deg = float(seq[2])
    if direction is not None:
        d = _unit(float(direction[0]), float(direction[1]))
    elif angle_deg is not None:
        rad = math.radians(float(angle_deg))
        d = (math.cos(rad), math.sin(rad))
    elif two_point is not None:
        d = two_point
    else:
        d = (1.0, 0.0)
    if d is None:
        raise ValueError("aim_ray: zero direction vector")
    return start, d


def _ray_balls(balls, start: tuple[float, float]) -> list[tuple[float, float]]:
    """Non-cue ball centres that can actually be struck from `start`."""
    out: list[tuple[float, float]] = []
    if not balls:
        return out
    for b in balls:
        num = getattr(b, "number", None)
        if num == 0:
            continue
        bx, by = _xy(b)
        if not (math.isfinite(bx) and math.isfinite(by)):
            continue
        if math.hypot(bx - start[0], by - start[1]) < CONTACT_DIST - 1e-9:
            continue  # overlapping the cue at t=0: ignore, cannot hit while leaving
        out.append((bx, by))
    return out


def aim_ray(cue_xy, balls, max_rails: int = 2, step: float = 0.25,
            angle_deg: float | None = None,
            direction: tuple[float, float] | None = None) -> list[tuple[float, float]]:
    """March the cue ball from `cue_xy` and return the polyline of its centres.

    The contract signature has no direction argument, so direction is taken
    from (in order): `direction=(dx, dy)`, `angle_deg` (table convention,
    0 = +x, positive toward +y), a three-tuple `cue_xy=(x, y, angle_deg)`, a
    two-point `cue_xy=((x, y), (through_x, through_y))`, else +x.

    Steps of `step` units; reflects off the centre-cushion box with
    CUSHION_RESTITUTION (0.79) applied to the direction; stops on the first
    non-cue ball contact (contact point on the ball surface is appended) or
    after `max_rails` reflections, ending at the next cushion hit.
    Vertices only: [start, bounce..., end].
    """
    start, d = _ray_start_dir(cue_xy, angle_deg, direction)
    if not (step > 0.0 and math.isfinite(step)):
        raise ValueError("aim_ray: step must be positive and finite")
    max_rails = max(0, int(max_rails))
    others = _ray_balls(balls, start)
    contact2 = CONTACT_DIST * CONTACT_DIST

    px, py = start
    dx, dy = d
    pts: list[tuple[float, float]] = [start]
    rails = 0

    # Bounded march: every segment is at most one table diagonal long.
    max_steps = int(math.ceil((max_rails + 2) * _TABLE_DIAG / step)) + 32
    for _ in range(max_steps):
        qx = px + dx * step
        qy = py + dy * step

        # 1) earliest ball contact along p + t*d, t in (0, step]
        best_t = None
        for bx, by in others:
            fx = px - bx
            fy = py - by
            b = fx * dx + fy * dy
            c = fx * fx + fy * fy - contact2
            disc = b * b - c
            if disc < 0.0:
                continue
            sq = math.sqrt(disc)
            t = -b - sq
            if t <= 1e-9:
                t = -b + sq
            if t <= 1e-9 or t > step + 1e-12:
                continue
            if best_t is None or t < best_t:
                best_t = t

        # 2) earliest cushion crossing along the same micro-step
        cush_t = None
        axis = None
        if dx > 0.0:
            t = (_MAX_X - px) / dx
            if t < 0.0:
                t = 0.0
            if px + dx * step > _MAX_X and t <= step and (cush_t is None or t < cush_t):
                cush_t, axis = t, "x+"
        elif dx < 0.0:
            t = (_MIN_X - px) / dx
            if t < 0.0:
                t = 0.0
            if px + dx * step < _MIN_X and t <= step and (cush_t is None or t < cush_t):
                cush_t, axis = t, "x-"
        if dy > 0.0:
            t = (_MAX_Y - py) / dy
            if t < 0.0:
                t = 0.0
            if py + dy * step > _MAX_Y and (cush_t is None or t < cush_t):
                cush_t, axis = t, "y+"
        elif dy < 0.0:
            t = (_MIN_Y - py) / dy
            if t < 0.0:
                t = 0.0
            if py + dy * step < _MIN_Y and (cush_t is None or t < cush_t):
                cush_t, axis = t, "y-"

        if best_t is not None and (cush_t is None or best_t <= cush_t):
            pts.append((px + dx * best_t, py + dy * best_t))
            return pts

        if cush_t is not None:
            # Restitution scales the cushion-normal component only; the
            # tangential component is kept, then the direction is renormalised.
            if axis == "x+":
                px = _MAX_X
                py = _clamp_y(py + dy * cush_t)
                dx = -dx * CUSHION_RESTITUTION
            elif axis == "x-":
                px = _MIN_X
                py = _clamp_y(py + dy * cush_t)
                dx = -dx * CUSHION_RESTITUTION
            elif axis == "y+":
                py = _MAX_Y
                px = _clamp_x(px + dx * cush_t)
                dy = -dy * CUSHION_RESTITUTION
            else:
                py = _MIN_Y
                px = _clamp_x(px + dx * cush_t)
                dy = -dy * CUSHION_RESTITUTION
            pts.append((px, py))
            rails += 1
            if rails > max_rails:
                return pts
            # renormalise so the speed stays exactly 1.0 after reflection
            n = _unit(dx, dy)
            if n is None:
                return pts
            dx, dy = n
            continue

        px, py = qx, qy

    pts.append((px, py))
    return pts


# ---------------------------------------------------------------------------
# Direct pot
# ---------------------------------------------------------------------------

def solve_direct(cue_xy, target_xy, pocket_key: str, blockers: Sequence = (),
                 *, max_cut_deg: float = DEFAULT_MAX_CUT_DEG) -> Shot:
    """Solve a direct pot into `pocket_key`.

    Ghost ball = target centre minus 2*BALL_R along target->pocket.  Refusals
    in check order: no_solution, cue_not_found, target_not_found,
    ghost_outside_table, cut_not_forward, cut_too_steep, cue_path_blocked,
    object_path_blocked, scratch_risk.  `blockers` are centres of other balls
    (radius BALL_R); entries sitting on cue or target are ignored.  `target`
    in the returned Shot is 0 (no ball number is known here).
    """
    cx, cy = _xy(cue_xy)
    tx, ty = _xy(target_xy)
    cue = (cx, cy)
    target = (tx, ty)

    if pocket_key not in POCKETS:
        return _refuse("no_solution")
    if not _in_box(cx, cy, _POS_TOL):
        return _refuse("cue_not_found")
    if not _in_box(tx, ty, _POS_TOL):
        return _refuse("target_not_found")
    px, py = POCKETS[pocket_key]
    u = _unit(px - tx, py - ty)
    if u is None:
        return _refuse("no_solution")

    ghost = (tx - u[0] * CONTACT_DIST, ty - u[1] * CONTACT_DIST)
    if not _in_box(ghost[0], ghost[1]):
        return _refuse("ghost_outside_table", ghost=ghost)

    h, cut_cos, cut = _heading_cut(cue, ghost, u)
    heading = _heading_deg(h)
    cue_path = (cue, ghost)
    if cut_cos <= _EPS:
        return _refuse("cut_not_forward", heading, cut, ghost, cue_path)
    if cut > max_cut_deg + _EPS:
        return _refuse("cut_too_steep", heading, cut, ghost, cue_path)

    bl = _clean_blockers(blockers, cue, target)
    if _blocked(cue, ghost, bl):
        return _refuse("cue_path_blocked", heading, cut, ghost, cue_path)

    # Pot point: first centre position within POCKET_R of the pocket, clamped
    # into the centre box (pocket mouths sit on/outside the cushion lines).
    qx = _clamp_x(px - u[0] * POCKET_R)
    qy = _clamp_y(py - u[1] * POCKET_R)
    pot = (qx, qy)
    object_path = (target, pot)
    if _blocked(target, pot, bl):
        return _refuse("object_path_blocked", heading, cut, ghost, cue_path, object_path)
    if _scratch_at(ghost, h, u):
        return _refuse("scratch_risk", heading, cut, ghost, cue_path, object_path)

    total = math.hypot(ghost[0] - cx, ghost[1] - cy) + math.hypot(qx - tx, qy - ty)
    score, power = _score(cut_cos, total, 0)
    return Shot(
        kind="direct",
        target=0,
        pocket=pocket_key,
        heading_deg=heading,
        cut_deg=cut,
        power_hint=power,
        ghost=ghost,
        cue_path=cue_path,
        object_path=object_path,
        score=score,
        reason="",
    )


# ---------------------------------------------------------------------------
# Bank shots (mirror-pocket unfolding)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class _Cushion:
    name: str
    axis: str  # "x": line x = value, span on y; "y": line y = value, span on x
    value: float
    lo: float
    hi: float


_CUSHIONS = (
    _Cushion("left", "x", _MIN_X, _MIN_Y, _MAX_Y),
    _Cushion("right", "x", _MAX_X, _MIN_Y, _MAX_Y),
    _Cushion("top", "y", _MIN_Y, _MIN_X, _MAX_X),
    _Cushion("bottom", "y", _MAX_Y, _MIN_X, _MAX_X),
)


def _reflect_point(p, cu: _Cushion) -> tuple[float, float]:
    if cu.axis == "x":
        return (2.0 * cu.value - p[0], p[1])
    return (p[0], 2.0 * cu.value - p[1])


def _on_span(cu: _Cushion, p) -> bool:
    other = p[1] if cu.axis == "x" else p[0]
    return cu.lo - 1e-7 <= other <= cu.hi + 1e-7


def _cross_line(a, b, axis: str, value: float):
    """Where segment a->b meets the line axis=value; None outside (0, 1]."""
    if axis == "x":
        d = b[0] - a[0]
        if abs(d) < 1e-12:
            return None
        t = (value - a[0]) / d
        if t <= 1e-12 or t > 1.0 + 1e-12:
            return None
        return t, (value, a[1] + t * (b[1] - a[1]))
    d = b[1] - a[1]
    if abs(d) < 1e-12:
        return None
    t = (value - a[1]) / d
    if t <= 1e-12 or t > 1.0 + 1e-12:
        return None
    return t, (a[0] + t * (b[0] - a[0]), value)


def _bank_bounces(target, pocket, combo) -> tuple[tuple[float, float], ...] | None:
    """Unfold the pocket across the cushions in `combo` (first hit first) and
    return the physical bounce points on the cushion spans, or None."""
    if len(combo) == 1:
        a = combo[0]
        image = _reflect_point(pocket, a)
        hit = _cross_line(target, image, a.axis, a.value)
        if hit is None:
            return None
        q1 = hit[1]
        if not _on_span(a, q1):
            return None
        return (q1,)

    a, b = combo
    image = _reflect_point(_reflect_point(pocket, b), a)
    hit1 = _cross_line(target, image, a.axis, a.value)
    if hit1 is None:
        return None
    t1, q1 = hit1
    if not _on_span(a, q1):
        return None
    # B' = image of cushion B's line under reflection across cushion A.
    b_value = (2.0 * a.value - b.value) if a.axis == b.axis else b.value
    hit2 = _cross_line(target, image, b.axis, b_value)
    if hit2 is None:
        return None
    t2, q2_image = hit2
    if t2 <= t1 + 1e-9:
        return None
    q2 = _reflect_point(q2_image, a)
    if not _on_span(b, q2):
        return None
    return (q1, q2)


def _solve_bank_candidate(cue, target, pocket_key, pocket, combo, bl, max_cut_deg):
    """Return (shot | None, stage, refusal | None); stage ranks how far it got."""
    tx, ty = target
    cx, cy = cue
    px, py = pocket
    bounces = _bank_bounces(target, pocket, combo)
    if bounces is None:
        return None, 0, _refuse("no_solution")
    u = _unit(bounces[0][0] - tx, bounces[0][1] - ty)
    if u is None:
        return None, 0, _refuse("no_solution")

    ghost = (tx - u[0] * CONTACT_DIST, ty - u[1] * CONTACT_DIST)
    if not _in_box(ghost[0], ghost[1]):
        return None, 1, _refuse("ghost_outside_table", ghost=ghost)

    h, cut_cos, cut = _heading_cut(cue, ghost, u)
    heading = _heading_deg(h)
    cue_path = (cue, ghost)
    if cut_cos <= _EPS:
        return None, 2, _refuse("cut_not_forward", heading, cut, ghost, cue_path)
    if cut > max_cut_deg + _EPS:
        return None, 3, _refuse("cut_too_steep", heading, cut, ghost, cue_path)
    if _blocked(cue, ghost, bl):
        return None, 4, _refuse("cue_path_blocked", heading, cut, ghost, cue_path)

    last = bounces[-1]
    u_last = _unit(px - last[0], py - last[1])
    if u_last is None:
        return None, 4, _refuse("no_solution")
    pot = (
        _clamp_x(px - u_last[0] * POCKET_R),
        _clamp_y(py - u_last[1] * POCKET_R),
    )
    object_path = (target,) + tuple(bounces) + (pot,)

    legs = tuple(zip(object_path[:-1], object_path[1:]))
    for a, b in legs:
        if _blocked(a, b, bl):
            return None, 5, _refuse("object_path_blocked", heading, cut, ghost, cue_path, object_path)
    if _scratch_at(ghost, h, u):
        return None, 6, _refuse("scratch_risk", heading, cut, ghost, cue_path, object_path)

    total = math.hypot(ghost[0] - cx, ghost[1] - cy)
    for a, b in legs:
        total += math.hypot(b[0] - a[0], b[1] - a[1])
    score, power = _score(cut_cos, total, len(combo))
    return (
        Shot("bank", 0, pocket_key, heading, cut, power, ghost, cue_path, object_path, score, ""),
        8,
        None,
    )


def solve_bank(cue_xy, target_xy, pocket_key: str, rails: int = 1,
               blockers: Sequence = (), *, max_cut_deg: float = DEFAULT_MAX_CUT_DEG) -> Shot:
    """Solve a bank into `pocket_key` off `rails` (1 or 2) cushions.

    The pocket is mirrored across the cushion line(s); the object ball travels
    target -> bounce point(s) -> pocket.  The ghost ball is the cue contact
    position for the first leg, exactly as in solve_direct.  Every ordered
    cushion choice is tried (4 for one rail, 12 for two); the highest-scoring
    valid candidate is returned, else the refusal that got furthest is
    returned with kind="none".  `target` in the Shot is 0.
    """
    cue = _xy(cue_xy)
    target = _xy(target_xy)
    if pocket_key not in POCKETS:
        return _refuse("no_solution")
    if rails not in (1, 2):
        return _refuse("no_solution")
    rails_i = int(rails)
    if not _in_box(cue[0], cue[1], _POS_TOL):
        return _refuse("cue_not_found")
    if not _in_box(target[0], target[1], _POS_TOL):
        return _refuse("target_not_found")
    pocket = POCKETS[pocket_key]
    bl = _clean_blockers(blockers, cue, target)
    if rails_i == 1:
        combos = [(c,) for c in _CUSHIONS]
    else:
        combos = [(a, b) for a in _CUSHIONS for b in _CUSHIONS if a.name != b.name]

    best: Shot | None = None
    best_stage = -1
    best_refusal: Shot | None = None
    for combo in combos:
        shot, stage, refusal = _solve_bank_candidate(
            cue, target, pocket_key, pocket, combo, bl, max_cut_deg)
        if shot is not None:
            if best is None or shot.score > best.score + 1e-12:
                best = shot
        elif refusal is not None and stage > best_stage:
            best_stage = stage
            best_refusal = refusal
    if best is not None:
        return best
    return best_refusal if best_refusal is not None else _refuse("no_solution")


# ---------------------------------------------------------------------------
# Best shot
# ---------------------------------------------------------------------------

_REFUSAL_STAGE = {
    "no_solution": 0,
    "ghost_outside_table": 1,
    "cut_not_forward": 2,
    "cut_too_steep": 3,
    "cue_path_blocked": 4,
    "object_path_blocked": 5,
    "scratch_risk": 6,
}


def solve_best(cue_xy, balls: Sequence[Ball], legal: set[int] | None = None,
               max_cut_deg: float = DEFAULT_MAX_CUT_DEG) -> Shot | None:
    """Best legal pot over legal targets x 6 pockets x (direct + 1-rail bank).

    Returns None when the cue ball (number 0) is missing/off table or when
    there is no legal target on the table.  Otherwise returns the highest
    scoring valid shot (ties keep the first in deterministic order: target
    number ascending, POCKETS order, direct before bank).  When nothing is
    valid, returns the refusal that got furthest (then smallest cut), with
    the offending target number filled in.  `legal=None` means open table
    (legal_targets(balls, None)); with the 8-ball only, 8 is the target.
    """
    cue = None
    for b in balls:
        if int(getattr(b, "number", -1)) == 0:
            cue = (float(b.x), float(b.y))
            break
    if cue is None or not _in_box(cue[0], cue[1], _POS_TOL):
        return None

    on_table = [
        b for b in balls
        if int(b.number) != 0 and math.isfinite(float(b.x)) and math.isfinite(float(b.y))
    ]
    legal_set = legal_targets(balls, None) if legal is None else {int(n) for n in legal}
    targets = [b for b in on_table if int(b.number) in legal_set]
    if not targets:
        return None

    targets.sort(key=lambda b: int(b.number))
    uniq: list[Ball] = []
    seen: set[int] = set()
    for b in targets:
        if int(b.number) not in seen:
            seen.add(int(b.number))
            uniq.append(b)

    best: Shot | None = None
    best_refusal: Shot | None = None
    best_ref_key: tuple[int, float] | None = None
    for tb in uniq:
        target = (float(tb.x), float(tb.y))
        number = int(tb.number)
        bl = [(float(o.x), float(o.y)) for o in on_table if o is not tb]
        for pocket_key in POCKETS:
            attempts = (
                solve_direct(cue, target, pocket_key, bl, max_cut_deg=max_cut_deg),
                solve_bank(cue, target, pocket_key, 1, bl, max_cut_deg=max_cut_deg),
            )
            for shot in attempts:
                if shot.reason == "":
                    cand = replace(shot, target=number)
                    if best is None or cand.score > best.score + 1e-12:
                        best = cand
                else:
                    key = (_REFUSAL_STAGE.get(shot.reason, 0), -shot.cut_deg)
                    if best_ref_key is None or key > best_ref_key:
                        best_ref_key = key
                        best_refusal = replace(shot, target=number)

    if best is not None:
        return best
    if best_refusal is not None:
        return best_refusal
    return _refuse("no_solution")

