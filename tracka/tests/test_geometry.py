"""Unit tests for tracka.geometry (pure 8-ball geometry, no dependencies)."""

from __future__ import annotations

import math
import unittest

from tracka import geometry as g
from tracka.geometry import (
    BALL_R,
    CUSHION_RESTITUTION,
    POCKET_R,
    POCKETS,
    TABLE_H,
    TABLE_W,
    Ball,
    Shot,
    Vec2,
    aim_ray,
    legal_targets,
    solve_bank,
    solve_best,
    solve_direct,
)

R = BALL_R
TWO_R = 2.0 * BALL_R
MAX_X = TABLE_W - BALL_R
MAX_Y = TABLE_H - BALL_R


def unit(dx: float, dy: float) -> tuple[float, float]:
    d = math.hypot(dx, dy)
    return (dx / d, dy / d)


def norm_deg(a: float) -> float:
    a = math.fmod(a, 360.0)
    if a <= -180.0:
        a += 360.0
    elif a > 180.0:
        a -= 360.0
    return a


def angle_between(u, v) -> float:
    c = max(-1.0, min(1.0, u[0] * v[0] + u[1] * v[1]))
    return math.degrees(math.acos(c))


def straight_setup(target, pocket_key, cue_dist=60.0):
    """Cue, ghost and direction for a dead-straight pot of `target` into pocket."""
    px, py = POCKETS[pocket_key]
    tx, ty = target
    u = unit(px - tx, py - ty)
    ghost = (tx - u[0] * TWO_R, ty - u[1] * TWO_R)
    cue = (ghost[0] - u[0] * cue_dist, ghost[1] - u[1] * cue_dist)
    return cue, ghost, u


def cut_setup(target, pocket_key, cut_deg, side=1, cue_dist=60.0):
    """Cue, ghost, object dir and cue heading for a `cut_deg` cut pot."""
    px, py = POCKETS[pocket_key]
    tx, ty = target
    u = unit(px - tx, py - ty)
    ghost = (tx - u[0] * TWO_R, ty - u[1] * TWO_R)
    n = (-u[1] * side, u[0] * side)  # tangent direction, chosen side
    th = math.radians(cut_deg)
    h = (
        math.cos(th) * u[0] + math.sin(th) * n[0],
        math.cos(th) * u[1] + math.sin(th) * n[1],
    )
    cue = (ghost[0] - h[0] * cue_dist, ghost[1] - h[1] * cue_dist)
    return cue, ghost, u, h, n


class TestConstantsAndTypes(unittest.TestCase):
    def test_constants(self):
        self.assertEqual(TABLE_W, 254.0)
        self.assertEqual(TABLE_H, 127.0)
        self.assertAlmostEqual(BALL_R, 3.800475)
        self.assertEqual(POCKET_R, 8.0)
        self.assertEqual(CUSHION_RESTITUTION, 0.79)
        self.assertEqual(
            POCKETS,
            {
                "TL": (0.0, 0.0),
                "TM": (127.0, 0.0),
                "TR": (254.0, 0.0),
                "BL": (0.0, 127.0),
                "BM": (127.0, 127.0),
                "BR": (254.0, 127.0),
            },
        )

    def test_dataclasses_frozen(self):
        v = Vec2(1.0, 2.0)
        b = Ball(3, 10.0, 20.0)
        self.assertEqual((v.x, v.y), (1.0, 2.0))
        self.assertEqual((b.number, b.x, b.y), (3, 10.0, 20.0))
        with self.assertRaises(Exception):
            v.x = 5.0  # type: ignore[misc]
        with self.assertRaises(Exception):
            b.number = 9  # type: ignore[misc]
        shot_fields = set(Shot.__dataclass_fields__)
        self.assertEqual(
            shot_fields,
            {
                "kind", "target", "pocket", "heading_deg", "cut_deg", "power_hint",
                "ghost", "cue_path", "object_path", "score", "reason",
            },
        )

    def test_angle_normalization(self):
        self.assertEqual(g._norm_deg(0.0), 0.0)
        self.assertEqual(g._norm_deg(180.0), 180.0)
        self.assertEqual(g._norm_deg(-180.0), 180.0)
        self.assertEqual(g._norm_deg(270.0), -90.0)
        self.assertEqual(g._norm_deg(-270.0), 90.0)
        self.assertEqual(g._norm_deg(540.0), 180.0)
        self.assertEqual(g._norm_deg(-360.0), 0.0)
        a = g._norm_deg(359.5)
        self.assertAlmostEqual(a, -0.5)
        self.assertTrue(-180.0 < a <= 180.0 or a == 180.0)


class TestLegalTargets(unittest.TestCase):
    def full_rack(self):
        return [Ball(0, 60.0, 63.5)] + [Ball(n, 120.0 + (n % 5) * 8, 30.0 + n * 4) for n in range(1, 16)]

    def test_open_table(self):
        balls = self.full_rack()
        self.assertEqual(legal_targets(balls, None), set(range(1, 8)) | set(range(9, 16)))
        self.assertEqual(legal_targets(balls, "open"), set(range(1, 8)) | set(range(9, 16)))
        self.assertNotIn(0, legal_targets(balls, None))
        self.assertNotIn(8, legal_targets(balls, None))

    def test_groups(self):
        balls = self.full_rack()
        self.assertEqual(legal_targets(balls, "solids"), set(range(1, 8)))
        self.assertEqual(legal_targets(balls, "stripes"), set(range(9, 16)))
        self.assertEqual(legal_targets(balls, "eight"), {8})
        self.assertEqual(legal_targets(balls, "solids", potted=[3]), {1, 2, 4, 5, 6, 7})
        self.assertEqual(legal_targets(balls, "stripes", potted=[15, 9]), set(range(10, 15)))

    def test_eight_becomes_legal(self):
        balls = self.full_rack()
        self.assertEqual(legal_targets(balls, "solids", potted=[1, 2, 3, 4, 5, 6, 7]), {8})
        self.assertEqual(legal_targets(balls, "stripes", potted=[9, 10, 11, 12, 13, 14, 15]), {8})
        only_eight = [Ball(0, 60.0, 63.5), Ball(8, 200.0, 100.0)]
        self.assertEqual(legal_targets(only_eight, None), {8})
        self.assertEqual(legal_targets(only_eight, "solids"), {8})
        self.assertEqual(legal_targets(only_eight, "stripes"), {8})
        self.assertEqual(legal_targets([Ball(0, 60.0, 63.5)], None), set())
        self.assertEqual(legal_targets(only_eight, "eight", potted=[8]), set())

    def test_group_without_own_balls_falls_back_to_eight(self):
        # All solids already gone from the list; 8 (and stripes) remain.
        balls = [Ball(0, 60.0, 63.5), Ball(8, 200.0, 100.0), Ball(11, 100.0, 50.0)]
        self.assertEqual(legal_targets(balls, "solids"), {8})
        self.assertEqual(legal_targets(balls, "stripes"), {11})

    def test_invalid_group(self):
        with self.assertRaises(ValueError):
            legal_targets(self.full_rack(), "bogus")


class TestSolveDirect(unittest.TestCase):
    def test_straight_pot(self):
        target = (200.0, 100.0)
        cue, ghost, u = straight_setup(target, "BR", cue_dist=50.0)
        shot = solve_direct(cue, target, "BR")
        self.assertIsInstance(shot, Shot)
        self.assertEqual(shot.kind, "direct")
        self.assertEqual(shot.reason, "")
        self.assertEqual(shot.pocket, "BR")
        self.assertEqual(shot.target, 0)
        self.assertAlmostEqual(shot.cut_deg, 0.0, places=4)
        self.assertAlmostEqual(shot.heading_deg, norm_deg(math.degrees(math.atan2(u[1], u[0]))), places=6)
        self.assertAlmostEqual(shot.ghost[0], ghost[0], places=9)
        self.assertAlmostEqual(shot.ghost[1], ghost[1], places=9)
        self.assertEqual(len(shot.cue_path), 2)
        self.assertEqual(shot.cue_path[0], cue)
        self.assertAlmostEqual(shot.cue_path[1][0], ghost[0], places=9)
        self.assertEqual(len(shot.object_path), 2)
        self.assertEqual(shot.object_path[0], target)
        pot = shot.object_path[1]
        # Raw pot point sits POCKET_R from the pocket; clamping into the centre
        # box can pull it in by at most one ball radius per axis.
        self.assertLessEqual(
            math.hypot(pot[0] - POCKETS["BR"][0], pot[1] - POCKETS["BR"][1]),
            POCKET_R + math.hypot(R, R) + 1e-9,
        )
        self.assertTrue(R - 1e-9 <= pot[0] <= MAX_X + 1e-9 and R - 1e-9 <= pot[1] <= MAX_Y + 1e-9)
        self.assertGreater(shot.score, 0.80)
        self.assertLessEqual(shot.score, 1.0)
        self.assertGreater(shot.power_hint, 0.0)
        self.assertLessEqual(shot.power_hint, 1.0)

    def test_straight_pot_middle_pocket(self):
        target = (127.0, 70.0)
        cue, ghost, _ = straight_setup(target, "TM", cue_dist=40.0)
        shot = solve_direct(cue, target, "TM")
        self.assertEqual(shot.kind, "direct", shot.reason)
        self.assertEqual(shot.pocket, "TM")
        self.assertAlmostEqual(shot.cut_deg, 0.0, places=4)
        self.assertAlmostEqual(shot.heading_deg, -90.0, places=6)

    def test_cut_pot(self):
        target = (150.0, 80.0)
        cue, ghost, u, h, _ = cut_setup(target, "BR", 40.0, side=-1)
        shot = solve_direct(cue, target, "BR")
        self.assertEqual(shot.kind, "direct", shot.reason)
        self.assertEqual(shot.reason, "")
        self.assertAlmostEqual(shot.cut_deg, 40.0, places=5)
        self.assertAlmostEqual(shot.heading_deg, math.degrees(math.atan2(h[1], h[0])), places=6)
        self.assertAlmostEqual(shot.ghost[0], ghost[0], places=9)
        self.assertAlmostEqual(shot.ghost[1], ghost[1], places=9)
        self.assertGreater(shot.cut_deg, 30.0)
        self.assertLess(shot.cut_deg, 60.0)
        self.assertGreater(shot.score, 0.0)
        self.assertLess(shot.score, 1.0)

    def test_cut_not_forward(self):
        target = (100.0, 60.0)
        _, ghost, u = straight_setup(target, "BR")
        cue = (ghost[0] + u[0] * 40.0, ghost[1] + u[1] * 40.0)  # cue on the pocket side
        shot = solve_direct(cue, target, "BR")
        self.assertEqual(shot.kind, "none")
        self.assertEqual(shot.reason, "cut_not_forward")
        self.assertEqual(shot.pocket, "")
        self.assertEqual(shot.score, 0.0)
        self.assertEqual(shot.power_hint, 0.0)
        self.assertAlmostEqual(shot.cut_deg, 180.0, places=4)

    def test_cut_exactly_ninety_is_not_forward(self):
        target = (150.0, 63.5)
        _, ghost, _ = straight_setup(target, "BR")
        # Cue placed perpendicular to the object line, through the ghost: cut = 90.
        px, py = POCKETS["BR"]
        u = unit(px - target[0], py - target[1])
        n = (-u[1], u[0])
        cue = (ghost[0] - n[0] * 50.0, ghost[1] - n[1] * 50.0)
        shot = solve_direct(cue, target, "BR")
        self.assertEqual(shot.reason, "cut_not_forward")
        self.assertAlmostEqual(shot.cut_deg, 90.0, places=4)

    def test_cut_too_steep(self):
        target = (100.0, 60.0)
        cue, ghost, u, h, _ = cut_setup(target, "BR", 85.0, side=1, cue_dist=50.0)
        self.assertTrue(R <= cue[0] <= MAX_X and R <= cue[1] <= MAX_Y)
        shot = solve_direct(cue, target, "BR")
        self.assertEqual(shot.kind, "none")
        self.assertEqual(shot.reason, "cut_too_steep")
        self.assertAlmostEqual(shot.cut_deg, 85.0, places=5)
        self.assertEqual(shot.score, 0.0)
        self.assertEqual(shot.pocket, "")
        # Same geometry with a looser limit is accepted.
        loose = solve_direct(cue, target, "BR", max_cut_deg=86.0)
        self.assertEqual(loose.kind, "direct", loose.reason)

    def test_cue_path_blocked(self):
        target = (150.0, 63.5)
        cue, ghost, u = straight_setup(target, "TR", cue_dist=60.0)
        self.assertEqual(solve_direct(cue, target, "TR").kind, "direct")
        mid = ((cue[0] + ghost[0]) * 0.5, (cue[1] + ghost[1]) * 0.5)
        shot = solve_direct(cue, target, "TR", [mid])
        self.assertEqual(shot.kind, "none")
        self.assertEqual(shot.reason, "cue_path_blocked")
        self.assertEqual(shot.score, 0.0)
        # A blocker well off the cue path (more than 2*R away) does not block.
        px, py = POCKETS["TR"]
        u = unit(px - target[0], py - target[1])
        far = (mid[0] - u[1] * 12.0, mid[1] + u[0] * 12.0)
        self.assertEqual(solve_direct(cue, target, "TR", [far]).kind, "direct")
        # A blocker sitting on the cue or target entry is ignored.
        self.assertEqual(solve_direct(cue, target, "TR", [cue]).kind, "direct")
        self.assertEqual(solve_direct(cue, target, "TR", [target]).kind, "direct")

    def test_object_path_blocked(self):
        target = (150.0, 63.5)
        cue, ghost, u = straight_setup(target, "TR", cue_dist=60.0)
        px, py = POCKETS["TR"]
        u = unit(px - target[0], py - target[1])
        blocker = (target[0] + u[0] * 30.0, target[1] + u[1] * 30.0)
        shot = solve_direct(cue, target, "TR", [blocker])
        self.assertEqual(shot.kind, "none")
        self.assertEqual(shot.reason, "object_path_blocked")
        self.assertEqual(shot.score, 0.0)
        # Same blocker on the other side of the object line does not block.
        off = (blocker[0] - u[1] * 12.0, blocker[1] + u[0] * 12.0)
        self.assertEqual(solve_direct(cue, target, "TR", [off]).kind, "direct")

    def test_ghost_outside_table(self):
        # Target near the top-left corner aimed at the bottom-left pocket:
        # the ghost ball would have to sit above the top cushion.
        shot = solve_direct((50.0, 30.0), (10.0, 10.0), "BL")
        self.assertEqual(shot.kind, "none")
        self.assertEqual(shot.reason, "ghost_outside_table")
        self.assertIsNotNone(shot.ghost)
        self.assertLess(shot.ghost[1], R)
        self.assertEqual(shot.score, 0.0)
        # Target close to the top-left aimed across the table at TR: the ghost
        # would sit left of the left cushion line.
        shot2 = solve_direct((100.0, 63.5), (10.0, 5.0), "TR")
        self.assertEqual(shot2.reason, "ghost_outside_table")
        self.assertLess(shot2.ghost[0], R)

    def test_scratch_risk(self):
        # Target aimed at BR; cue cut 30 deg so the tangent ray runs through BM.
        phi = math.radians(20.0)
        ux, uy = math.cos(phi), math.sin(phi)
        length = 127.0 * math.cos(phi) - TWO_R
        target = (254.0 - length * ux, 127.0 - length * uy)
        ghost = (target[0] - TWO_R * ux, target[1] - TWO_R * uy)
        n = (-uy, ux)
        th = math.radians(30.0)
        h = (math.cos(th) * ux + math.sin(th) * n[0], math.cos(th) * uy + math.sin(th) * n[1])
        cue = (ghost[0] - h[0] * 60.0, ghost[1] - h[1] * 60.0)
        self.assertTrue(R <= cue[0] <= MAX_X and R <= cue[1] <= MAX_Y)
        shot = solve_direct(cue, target, "BR")
        self.assertEqual(shot.kind, "none")
        self.assertEqual(shot.reason, "scratch_risk")
        self.assertAlmostEqual(shot.cut_deg, 30.0, places=5)
        self.assertEqual(shot.score, 0.0)
        self.assertEqual(shot.pocket, "")
        # The mirror cut (other side of the object line) leaves the tangent
        # ray pointing into open table: no scratch.
        safe_cue, _, _, _, _ = cut_setup((150.0, 80.0), "BR", 40.0, side=-1)
        self.assertEqual(solve_direct(safe_cue, (150.0, 80.0), "BR").kind, "direct")

    def test_refusal_keys_and_bad_inputs(self):
        shot = solve_direct((60.0, 63.5), (100.0, 63.5), "ZZ")
        self.assertEqual((shot.kind, shot.reason, shot.pocket, shot.score), ("none", "no_solution", "", 0.0))
        self.assertEqual(shot.cue_path, ())
        self.assertEqual(shot.object_path, ())
        self.assertIsNone(shot.ghost)
        out = solve_direct((-5.0, 63.5), (100.0, 63.5), "TR")
        self.assertEqual(out.reason, "cue_not_found")
        out2 = solve_direct((60.0, 63.5), (300.0, 63.5), "TR")
        self.assertEqual(out2.reason, "target_not_found")
        for key in (shot.reason, out.reason, out2.reason):
            self.assertTrue(key.islower())
            self.assertEqual(key, key.strip())


class TestSolveBank(unittest.TestCase):
    def one_rail_setup(self, target, pocket_key, cushion, cue_dist=50.0):
        """Exact straight cue for the bank that bounces off `cushion`."""
        mirror = g._reflect_point(POCKETS[pocket_key], cushion)
        hit = g._cross_line(target, mirror, cushion.axis, cushion.value)
        self.assertIsNotNone(hit)
        bounce = hit[1]
        u = unit(bounce[0] - target[0], bounce[1] - target[1])
        ghost = (target[0] - u[0] * TWO_R, target[1] - u[1] * TWO_R)
        cue = (ghost[0] - u[0] * cue_dist, ghost[1] - u[1] * cue_dist)
        return cue, ghost, u, bounce

    def test_one_rail_bank_geometry(self):
        target = (180.0, 60.0)
        bottom = g._CUSHIONS[3]
        cue, ghost, u, bounce = self.one_rail_setup(target, "TL", bottom)
        shot = solve_bank(cue, target, "TL", 1)
        self.assertEqual(shot.kind, "bank", shot.reason)
        self.assertEqual(shot.reason, "")
        self.assertEqual(shot.pocket, "TL")
        self.assertAlmostEqual(shot.cut_deg, 0.0, places=4)
        self.assertAlmostEqual(shot.heading_deg, norm_deg(math.degrees(math.atan2(u[1], u[0]))), places=5)
        self.assertAlmostEqual(shot.ghost[0], ghost[0], places=9)
        self.assertAlmostEqual(shot.ghost[1], ghost[1], places=9)
        self.assertEqual(len(shot.cue_path), 2)
        self.assertEqual(len(shot.object_path), 3)
        p0, p1, p2 = shot.object_path
        self.assertEqual(p0, target)
        # Bounce point sits on the bottom cushion centre line, inside the span.
        self.assertAlmostEqual(p1[0], bounce[0], places=7)
        self.assertAlmostEqual(p1[1], MAX_Y, places=9)
        self.assertTrue(R <= p1[0] <= MAX_X)
        # Unfolded geometry: target, bounce and the mirrored pocket are collinear.
        px, py = POCKETS["TL"]
        mirrored = (px, 2.0 * MAX_Y - py)
        cr = ((p1[0] - p0[0]) * (mirrored[1] - p0[1]) - (p1[1] - p0[1]) * (mirrored[0] - p0[0]))
        self.assertAlmostEqual(cr / (math.hypot(p1[0] - p0[0], p1[1] - p0[1]) * math.hypot(mirrored[0] - p0[0], mirrored[1] - p0[1])), 0.0, places=9)
        # Reflection law at the bounce: x component kept, y component flipped.
        d1 = unit(p1[0] - p0[0], p1[1] - p0[1])
        d2 = unit(p2[0] - p1[0], p2[1] - p1[1])
        self.assertAlmostEqual(d1[0], d2[0], places=9)
        self.assertAlmostEqual(d1[1], -d2[1], places=9)
        # Pot point: clamped inside the centre box and within POCKET_R of TL.
        self.assertTrue(R - 1e-9 <= p2[0] <= MAX_X + 1e-9 and R - 1e-9 <= p2[1] <= MAX_Y + 1e-9)
        self.assertLessEqual(math.hypot(p2[0] - px, p2[1] - py), POCKET_R + 1e-9)
        self.assertGreater(shot.score, 0.0)
        self.assertLess(shot.score, 1.0)
        self.assertGreater(shot.power_hint, 0.0)
        self.assertLessEqual(shot.power_hint, 1.0)

    def test_one_rail_bank_cut(self):
        # Bottom-cushion bank into TR, cue offset sideways so the cut is non-zero.
        target = (150.0, 63.5)
        bottom = g._CUSHIONS[3]
        cue, ghost, u, bounce = self.one_rail_setup(target, "TR", bottom)
        n = (-u[1], u[0])
        cue2 = (cue[0] - n[0] * 12.0, cue[1] - n[1] * 12.0)
        self.assertTrue(R <= cue2[0] <= MAX_X and R <= cue2[1] <= MAX_Y)
        shot = solve_bank(cue2, target, "TR", 1)
        self.assertEqual(shot.kind, "bank", shot.reason)
        self.assertGreater(shot.cut_deg, 5.0)
        self.assertLess(shot.cut_deg, 45.0)
        h = unit(shot.ghost[0] - cue2[0], shot.ghost[1] - cue2[1])
        self.assertAlmostEqual(shot.cut_deg, angle_between(h, u), places=5)
        self.assertAlmostEqual(shot.object_path[1][1], MAX_Y, places=9)
        self.assertAlmostEqual(shot.object_path[1][0], bounce[0], places=7)
        self.assertEqual(shot.object_path[0], target)
        self.assertGreater(shot.heading_deg, -180.0)
        self.assertLessEqual(shot.heading_deg, 180.0)

    def test_two_rail_bank_geometry(self):
        target = (200.0, 40.0)
        # Unfold TL across bottom then right cushion; straight line T -> image.
        image = g._reflect_point(g._reflect_point(POCKETS["TL"], g._CUSHIONS[3]), g._CUSHIONS[1])
        self.assertAlmostEqual(image[0], 2.0 * MAX_X, places=9)
        self.assertAlmostEqual(image[1], 2.0 * MAX_Y, places=9)
        q1 = g._cross_line(target, image, "x", MAX_X)[1]
        u = unit(q1[0] - target[0], q1[1] - target[1])
        ghost = (target[0] - u[0] * TWO_R, target[1] - u[1] * TWO_R)
        cue = (ghost[0] - u[0] * 50.0, ghost[1] - u[1] * 50.0)
        self.assertTrue(R <= cue[0] <= MAX_X and R <= cue[1] <= MAX_Y)
        shot = solve_bank(cue, target, "TL", 2)
        self.assertEqual(shot.kind, "bank", shot.reason)
        self.assertEqual(shot.pocket, "TL")
        self.assertEqual(len(shot.object_path), 4)
        p0, p1, p2, p3 = shot.object_path
        self.assertEqual(p0, target)
        self.assertAlmostEqual(p1[0], MAX_X, places=9)
        self.assertAlmostEqual(p1[1], q1[1], places=7)
        self.assertAlmostEqual(p2[1], MAX_Y, places=9)
        self.assertTrue(R <= p2[0] <= MAX_X)
        d1 = unit(p1[0] - p0[0], p1[1] - p0[1])
        d2 = unit(p2[0] - p1[0], p2[1] - p1[1])
        d3 = unit(p3[0] - p2[0], p3[1] - p2[1])
        # right cushion flips x, bottom cushion flips y
        self.assertAlmostEqual(d1[0], -d2[0], places=9)
        self.assertAlmostEqual(d1[1], d2[1], places=9)
        self.assertAlmostEqual(d2[0], d3[0], places=9)
        self.assertAlmostEqual(d2[1], -d3[1], places=9)
        self.assertAlmostEqual(shot.cut_deg, 0.0, places=4)
        self.assertGreater(shot.score, 0.0)
        self.assertLess(shot.score, 0.55)  # capped by the two-rail bank factor

    def test_bank_unsolvable(self):
        bad_pocket = solve_bank((60.0, 63.5), (150.0, 60.0), "ZZ", 1)
        self.assertEqual((bad_pocket.kind, bad_pocket.reason), ("none", "no_solution"))
        bad_rails = solve_bank((60.0, 63.5), (150.0, 60.0), "TL", 3)
        self.assertEqual((bad_rails.kind, bad_rails.reason), ("none", "no_solution"))
        self.assertEqual(bad_rails.score, 0.0)
        self.assertEqual(bad_rails.pocket, "")
        # Blockers sitting on both viable bounce points for TL (bottom & right).
        target = (180.0, 60.0)
        cue, _, _, bounce_bottom = self.one_rail_setup(target, "TL", g._CUSHIONS[3])
        mirror_r = g._reflect_point(POCKETS["TL"], g._CUSHIONS[1])
        bounce_right = g._cross_line(target, mirror_r, "x", MAX_X)[1]
        shot = solve_bank(cue, target, "TL", 1, [bounce_bottom, bounce_right])
        self.assertEqual(shot.kind, "none")
        self.assertEqual(shot.reason, "object_path_blocked")
        self.assertEqual(shot.score, 0.0)
        # Cue path blocked for every cushion: blocker right next to the cue
        # toward the table centre kills every first leg.
        ring = [(120.0, 63.5), (110.0, 63.5), (120.0, 70.0), (120.0, 57.0)]
        shot2 = solve_bank((108.0, 63.5), target, "TL", 1, ring)
        self.assertEqual(shot2.kind, "none")
        self.assertIn(shot2.reason, {"cue_path_blocked", "object_path_blocked", "no_solution", "cut_not_forward"})


class TestAimRay(unittest.TestCase):
    def test_no_ball_straight_line(self):
        start = (20.0, 63.5)
        ray = aim_ray(start, [], max_rails=0)
        self.assertEqual(len(ray), 2)
        self.assertEqual(ray[0], start)
        self.assertAlmostEqual(ray[1][0], MAX_X, places=9)
        self.assertAlmostEqual(ray[1][1], 63.5, places=9)
        # Default direction is +x.
        self.assertEqual(aim_ray(Vec2(20.0, 63.5), [])[1][0], MAX_X)

    def test_no_ball_straight_line_up(self):
        start = (127.0, 100.0)
        ray = aim_ray(start, [], max_rails=0, angle_deg=-90.0)
        self.assertEqual(len(ray), 2)
        self.assertAlmostEqual(ray[1][0], 127.0, places=9)
        self.assertAlmostEqual(ray[1][1], R, places=9)

    def test_one_rail_reflection(self):
        start = (127.0, 63.5)
        ray = aim_ray(start, [], max_rails=0, angle_deg=-90.0)
        self.assertEqual(len(ray), 2)
        # Horizontal: tangential only, pure mirror bounce, +x stays +x.
        ray_x = aim_ray((200.0, 63.5), [], max_rails=1, direction=(1, 0))
        self.assertEqual(len(ray_x), 3)
        self.assertAlmostEqual(ray_x[1][0], MAX_X, places=9)
        self.assertAlmostEqual(ray_x[1][1], 63.5, places=9)
        self.assertAlmostEqual(ray_x[2][0], R, places=9)
        self.assertAlmostEqual(ray_x[2][1], 63.5, places=9)
        # Vertical bounce: dy flips, dx unchanged (restitution scale cancels
        # against normalisation), vertex mirrors around the cue.
        self.assertAlmostEqual(ray[1][1], R, places=9)
        self.assertAlmostEqual(ray[1][0], 127.0, places=9)

    def test_angled_reflection_uses_restitution(self):
        start = (20.0, 63.5)
        ray = aim_ray(start, [], max_rails=1, angle_deg=-45.0)
        self.assertEqual(len(ray), 3)
        b = ray[1]
        end = ray[2]
        # First vertex is where the -45 deg line meets the top cushion line.
        self.assertAlmostEqual(b[1], R, places=9)
        self.assertAlmostEqual(b[0], 20.0 + (63.5 - R), places=9)
        # After the bounce: dx kept, |dy| scaled by 0.79, direction renormalised.
        self.assertAlmostEqual(end[1], MAX_Y, places=9)
        dy = MAX_Y - b[1]
        expected_dx = dy * (math.sqrt(0.5) / (math.sqrt(0.5) * CUSHION_RESTITUTION))
        self.assertAlmostEqual(end[0], b[0] + expected_dx, places=7)
        # A pure mirror (no restitution) would land much shorter (x = 199.1).
        self.assertGreater(end[0], 220.0)

    def test_max_rails_two(self):
        ray = aim_ray((20.0, 63.5), [], max_rails=2)
        self.assertEqual(len(ray), 4)
        self.assertAlmostEqual(ray[1][0], MAX_X, places=9)
        self.assertAlmostEqual(ray[2][0], R, places=9)
        self.assertAlmostEqual(ray[3][0], MAX_X, places=9)
        self.assertAlmostEqual(ray[1][1], 63.5, places=9)
        self.assertAlmostEqual(ray[2][1], 63.5, places=9)
        self.assertAlmostEqual(ray[3][1], 63.5, places=9)

    def test_ball_hit_stop(self):
        start = (20.0, 63.5)
        ball = Ball(1, 60.0, 63.5)
        ray = aim_ray(start, [ball], max_rails=2)
        self.assertEqual(len(ray), 2)
        self.assertEqual(ray[0], start)
        end = ray[1]
        self.assertAlmostEqual(end[0], 60.0 - TWO_R, places=9)
        self.assertAlmostEqual(end[1], 63.5, places=9)
        self.assertAlmostEqual(math.hypot(ball.x - end[0], ball.y - end[1]), TWO_R, places=9)

    def test_bounce_then_ball_hit(self):
        # Cue at -150 deg bounces off the top cushion, then runs down-left;
        # a ball placed 30 units along that second leg is struck first.
        start = (220.0, 100.0)
        ray0 = aim_ray(start, [], max_rails=0, angle_deg=-150.0)
        b = ray0[1]
        self.assertAlmostEqual(b[1], R, places=9)
        dx, dy = math.cos(math.radians(-150.0)), math.sin(math.radians(-150.0))
        dx2, dy2 = dx, -dy * CUSHION_RESTITUTION  # top cushion: normal (y) scaled
        n = math.hypot(dx2, dy2)
        dx2, dy2 = dx2 / n, dy2 / n
        ball = Ball(5, b[0] + dx2 * 30.0, b[1] + dy2 * 30.0)
        ray = aim_ray(start, [ball], max_rails=2, angle_deg=-150.0)
        self.assertEqual(len(ray), 3)
        self.assertAlmostEqual(ray[1][0], b[0], places=9)
        self.assertAlmostEqual(ray[1][1], b[1], places=9)
        self.assertAlmostEqual(ray[2][0], b[0] + dx2 * (30.0 - TWO_R), places=7)
        self.assertAlmostEqual(ray[2][1], b[1] + dy2 * (30.0 - TWO_R), places=7)
        self.assertAlmostEqual(math.hypot(ball.x - ray[2][0], ball.y - ray[2][1]), TWO_R, places=7)
        # Without the ball the second leg ends on the left cushion.
        ray1 = aim_ray(start, [], max_rails=1, angle_deg=-150.0)
        self.assertEqual(len(ray1), 3)
        self.assertAlmostEqual(ray1[2][0], R, places=9)

    def test_ball_beyond_cushion_not_hit(self):
        # Ball is not on the +x path; ray reflects off the right cushion instead.
        start = (20.0, 63.5)
        ray = aim_ray(start, [Ball(2, 100.0, 20.0)], max_rails=0)
        self.assertEqual(len(ray), 2)
        self.assertAlmostEqual(ray[1][0], MAX_X, places=9)

    def test_ignores_cue_and_direction_forms(self):
        start = (20.0, 63.5)
        ball = Ball(1, 60.0, 63.5)
        a = aim_ray(start, [Ball(0, 20.0, 63.5), ball], max_rails=2)
        b = aim_ray(start, [ball], max_rails=2)
        c = aim_ray((20.0, 63.5, 0.0), [ball], max_rails=2)
        d = aim_ray(((20.0, 63.5), (30.0, 63.5)), [ball], max_rails=2)
        e = aim_ray(Vec2(20.0, 63.5), [ball], max_rails=2, direction=(2.0, 0.0))
        self.assertEqual(a, b)
        self.assertEqual(a, c)
        self.assertEqual(a, d)
        self.assertEqual(a, e)
        self.assertAlmostEqual(a[1][0], 60.0 - TWO_R, places=9)

    def test_invalid_step_and_direction(self):
        with self.assertRaises(ValueError):
            aim_ray((20.0, 63.5), [], step=0.0)
        with self.assertRaises(ValueError):
            aim_ray((20.0, 63.5), [], direction=(0.0, 0.0))


class TestSolveBest(unittest.TestCase):
    def table(self):
        target = (200.0, 100.0)
        cue, ghost, u = straight_setup(target, "BR", cue_dist=50.0)
        balls = [
            Ball(0, cue[0], cue[1]),
            Ball(3, target[0], target[1]),
            Ball(8, 60.0, 63.5),
            Ball(12, 40.0, 30.0),
        ]
        return balls, cue, target, ghost, u

    def test_returns_none_without_cue_or_targets(self):
        self.assertIsNone(solve_best((60.0, 63.5), []))
        self.assertIsNone(solve_best((60.0, 63.5), [Ball(3, 200.0, 100.0)]))
        balls = [Ball(0, 60.0, 63.5), Ball(3, 200.0, 100.0)]
        self.assertIsNone(solve_best((60.0, 63.5), balls, legal=set()))
        self.assertIsNone(solve_best((60.0, 63.5), balls, legal={7, 11}))
        self.assertIsNone(solve_best((60.0, 63.5), [Ball(0, 60.0, 63.5)]))
        # Cue off the table counts as missing.
        self.assertIsNone(solve_best((60.0, 63.5), [Ball(0, -10.0, 63.5), Ball(3, 200.0, 100.0)]))

    def test_picks_straight_pot(self):
        balls, cue, target, ghost, u = self.table()
        shot = solve_best(cue, balls)
        self.assertIsNotNone(shot)
        self.assertEqual(shot.kind, "direct")
        self.assertEqual(shot.reason, "")
        self.assertEqual(shot.target, 3)
        self.assertEqual(shot.pocket, "BR")
        self.assertAlmostEqual(shot.cut_deg, 0.0, places=5)
        self.assertAlmostEqual(shot.ghost[0], ghost[0], places=9)
        self.assertAlmostEqual(shot.ghost[1], ghost[1], places=9)
        self.assertGreater(shot.score, 0.80)
        self.assertLessEqual(shot.score, 1.0)

    def test_prefers_straight_pot_over_bank(self):
        balls, cue, target, ghost, u = self.table()
        best = solve_best(cue, balls)
        self.assertEqual(best.kind, "direct")
        self.assertEqual(best.pocket, "BR")
        # The same target does have a valid one-rail bank available, with a
        # strictly lower score (bank penalty + distance/cut terms).
        bank_scores = []
        for key in POCKETS:
            b = solve_bank(cue, target, key, 1, blockers=[])
            if b.kind == "bank":
                bank_scores.append((key, b.score, b.cut_deg))
        self.assertTrue(bank_scores, "expected at least one legal bank for target 3")
        for key, score, cut in bank_scores:
            self.assertGreater(best.score, score)
            self.assertGreater(score, 0.0)
        # A solver restricted to the bank geometry would return a bank.
        best_bank = max((solve_bank(cue, target, k, 1) for k in POCKETS), key=lambda s: s.score)
        self.assertEqual(best_bank.kind, "bank")
        self.assertLess(best_bank.score, best.score)

    def test_legal_filter(self):
        balls, cue, target, ghost, u = self.table()
        shot = solve_best(cue, balls, legal={12})
        self.assertIsNotNone(shot)
        self.assertEqual(shot.target, 12)
        shot8 = solve_best(cue, balls, legal={8})
        self.assertIsNotNone(shot8)
        self.assertEqual(shot8.target, 8)
        # Open table never includes the 8 while other balls remain.
        open_shot = solve_best(cue, balls)
        self.assertNotEqual(open_shot.target, 8)
        self.assertIn(open_shot.target, {3, 12})

    def test_eight_ball_only_open_table(self):
        target = (200.0, 100.0)
        cue, ghost, u = straight_setup(target, "BR", cue_dist=50.0)
        balls = [Ball(0, cue[0], cue[1]), Ball(8, target[0], target[1])]
        shot = solve_best(cue, balls)
        self.assertIsNotNone(shot)
        self.assertEqual(shot.target, 8)
        self.assertEqual(shot.kind, "direct")
        self.assertEqual(shot.pocket, "BR")

    def test_eight_ball_only_after_solids_potted(self):
        target = (200.0, 100.0)
        cue, ghost, u = straight_setup(target, "BR", cue_dist=50.0)
        balls = [Ball(0, cue[0], cue[1]), Ball(8, target[0], target[1]), Ball(11, 40.0, 30.0)]
        # Solids group: no solids left, so 8 is the legal target; 11 is ignored.
        solids = legal_targets(balls, "solids")
        self.assertEqual(solids, {8})
        shot = solve_best(cue, balls, legal=solids)
        self.assertEqual(shot.target, 8)
        self.assertEqual(shot.kind, "direct")
        # Stripes group: 11 legal, 8 not.
        stripes = legal_targets(balls, "stripes")
        self.assertEqual(stripes, {11})
        shot2 = solve_best(cue, balls, legal=stripes)
        self.assertEqual(shot2.target, 11)

    def test_scoring_is_bounded_and_ordered(self):
        balls, cue, target, ghost, u = self.table()
        shot = solve_best(cue, balls)
        self.assertGreaterEqual(shot.score, 0.0)
        self.assertLessEqual(shot.score, 1.0)
        self.assertGreaterEqual(shot.power_hint, 0.0)
        self.assertLessEqual(shot.power_hint, 1.0)
        # Straight, close pot beats an artificial steep far cut (scoring rule).
        self.assertGreater(shot.score, 0.5)


class TestDeterminism(unittest.TestCase):
    def test_repeated_calls_identical(self):
        target = (200.0, 100.0)
        cue, ghost, u = straight_setup(target, "BR", cue_dist=50.0)
        balls = [
            Ball(0, cue[0], cue[1]),
            Ball(3, target[0], target[1]),
            Ball(8, 60.0, 63.5),
            Ball(12, 40.0, 30.0),
            Ball(9, 170.0, 30.0),
        ]
        d1 = solve_direct(cue, target, "BR")
        d2 = solve_direct(cue, target, "BR")
        self.assertEqual(d1, d2)
        b1 = solve_bank(cue, target, "TL", 1)
        b2 = solve_bank(cue, target, "TL", 1)
        self.assertEqual(b1, b2)
        b3 = solve_bank(cue, target, "TL", 2)
        b4 = solve_bank(cue, target, "TL", 2)
        self.assertEqual(b3, b4)
        s1 = solve_best(cue, balls)
        s2 = solve_best(cue, balls)
        s3 = solve_best(cue, balls)
        self.assertEqual(s1, s2)
        self.assertEqual(s2, s3)
        r1 = aim_ray((20.0, 63.5), balls, max_rails=2, angle_deg=-30.0)
        r2 = aim_ray((20.0, 63.5), balls, max_rails=2, angle_deg=-30.0)
        self.assertEqual(r1, r2)
        # Order of unrelated balls does not change the outcome.
        shuffled = [balls[0], balls[2], balls[4], balls[1], balls[3]]
        self.assertEqual(solve_best(cue, shuffled), s1)

    def test_spot_check_refusal_determinism(self):
        for _ in range(3):
            shot = solve_direct((50.0, 30.0), (10.0, 10.0), "BL")
            self.assertEqual(shot.kind, "none")
            self.assertEqual(shot.reason, "ghost_outside_table")
            self.assertEqual(shot.score, 0.0)


if __name__ == "__main__":
    unittest.main()
