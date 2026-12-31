"""Tests for synthetic rendering, calibration and classical ball detection."""
from __future__ import annotations

import time
import unittest

import numpy as np

from tracka import synth
from tracka.calibrate import (
    Calibration,
    calibrate_table,
    image_to_table,
    manual_calibration,
    table_to_image,
)
from tracka.detect import DetectedBall, detect_balls
from tracka.geometry import BALL_R, TABLE_H, TABLE_W
from tracka.synth import SYNTH_QUAD, demo_rack, render_frame

ALT_QUAD = np.array([[420, 120], [1500, 180], [1700, 940], [220, 860]], dtype=np.float32)
IMAGE_SIZE = (1920, 1080)


def _spread_balls():
    """16 non-overlapping balls (cue + 15) well clear of cushions and pockets."""
    top = [0, 1, 2, 3, 4, 5, 6, 7]
    bottom = [8, 9, 10, 11, 12, 13, 14, 15]
    balls = []
    for i, n in enumerate(top):
        balls.append((n, 26.0 + 28.0 * i, 40.0))
    for i, n in enumerate(bottom):
        balls.append((n, 26.0 + 28.0 * i, 88.0))
    return balls


SPREAD = _spread_balls()


def _expected(quad, balls):
    """Ground-truth image-space (number, cx, cy, r) for table-unit balls."""
    out = []
    for n, x, y in balls:
        c = synth.table_to_image(quad, [(x, y)])[0]
        rx = synth.table_to_image(quad, [(x + BALL_R, y)])[0]
        ry = synth.table_to_image(quad, [(x, y + BALL_R)])[0]
        r = 0.5 * (float(np.hypot(*(rx - c))) + float(np.hypot(*(ry - c))))
        out.append((int(n), float(c[0]), float(c[1]), r))
    return out


class CalibrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.empty_frame = render_frame([], seed=3)
        cls.rack_frame = render_frame(demo_rack(), seed=1, with_guideline=True)
        cls.spread_frame = render_frame(SPREAD, seed=11)
        cls.alt_frame = render_frame(SPREAD, quad=ALT_QUAD, seed=5)

    def _assert_quad_close(self, quad, target, tol=15.0):
        self.assertEqual(quad.shape, (4, 2))
        err = np.abs(quad - target).max(axis=1)
        self.assertLess(float(err.max()), tol, msg=f"corner errors px: {err.tolist()}")

    def test_quad_default_quads(self):
        for frame in (self.empty_frame, self.rack_frame, self.spread_frame):
            cal = calibrate_table(frame)
            self.assertIsNotNone(cal)
            self.assertIsInstance(cal, Calibration)
            self.assertEqual(cal.width, IMAGE_SIZE[0])
            self.assertEqual(cal.height, IMAGE_SIZE[1])
            self.assertEqual(cal.H.shape, (3, 3))
            self.assertEqual(cal.inv_H.shape, (3, 3))
            self._assert_quad_close(cal.quad, SYNTH_QUAD)

    def test_quad_alt_perspective(self):
        cal = calibrate_table(self.alt_frame)
        self.assertIsNotNone(cal)
        self._assert_quad_close(cal.quad, ALT_QUAD)

    def test_calibration_none_on_non_table(self):
        self.assertIsNone(calibrate_table(np.zeros((1080, 1920, 3), dtype=np.uint8)))
        self.assertIsNone(calibrate_table(np.full((1080, 1920, 3), 128, dtype=np.uint8)))
        rng = np.random.default_rng(0)
        noise = rng.integers(0, 255, (480, 640, 3), dtype=np.uint8)
        self.assertIsNone(calibrate_table(noise))
        self.assertIsNone(calibrate_table(None))
        self.assertIsNone(calibrate_table(np.zeros((1080, 1920), dtype=np.uint8)))

    def test_manual_calibration_orders_corners(self):
        shuffled = SYNTH_QUAD[[2, 0, 3, 1]]
        cal = manual_calibration(shuffled, 1920, 1080)
        self._assert_quad_close(cal.quad, SYNTH_QUAD, tol=1e-3)

    def test_corner_mapping(self):
        cal = manual_calibration(SYNTH_QUAD, 1920, 1080)
        corners = np.array([[0, 0], [TABLE_W, 0], [TABLE_W, TABLE_H], [0, TABLE_H]], dtype=np.float64)
        img = table_to_image(cal, corners)
        self.assertLess(float(np.abs(img - SYNTH_QUAD).max()), 1e-3)

    def test_image_table_roundtrip(self):
        for cal in (manual_calibration(SYNTH_QUAD, 1920, 1080),
                    calibrate_table(self.spread_frame)):
            self.assertIsNotNone(cal)
            pts = np.array(
                [[0, 0], [TABLE_W, 0], [TABLE_W, TABLE_H], [0, TABLE_H],
                 [127.0, 63.5], [10.25, 20.5], [200.0, 40.0], [63.5, 100.75], [250.0, 120.0]],
                dtype=np.float64,
            )
            img = table_to_image(cal, pts)
            self.assertEqual(img.shape, pts.shape)
            back = image_to_table(cal, img)
            self.assertEqual(back.shape, pts.shape)
            self.assertLess(float(np.abs(back - pts).max()), 0.5)
            # random interior points too
            rng = np.random.default_rng(7)
            rnd = np.column_stack([rng.uniform(0, TABLE_W, 50), rng.uniform(0, TABLE_H, 50)])
            back2 = image_to_table(cal, table_to_image(cal, rnd))
            self.assertLess(float(np.abs(back2 - rnd).max()), 0.5)


class DetectTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.empty_frame = render_frame([], seed=3)
        cls.rack_balls = demo_rack()
        cls.rack_frame = render_frame(cls.rack_balls, seed=1, with_guideline=True)
        cls.spread_frame = render_frame(SPREAD, seed=11)
        cls.guideline_frame = render_frame(SPREAD, seed=12, with_guideline=True)
        cls.alt_frame = render_frame(SPREAD, quad=ALT_QUAD, seed=5)

    def _check_frame(self, frame, quad, balls, tol_center=4.0, tol_radius=0.25,
                     check_numbers=True):
        found = detect_balls(frame)
        expected = _expected(quad, balls)
        self.assertEqual(len(found), len(expected),
                         msg=f"expected {len(expected)} balls, got {len(found)}")
        for b in found:
            self.assertIsInstance(b, DetectedBall)
            self.assertGreater(b.r, 0.0)
            self.assertGreaterEqual(b.conf, 0.0)
            self.assertLessEqual(b.conf, 1.0)
        remaining = list(found)
        for number, ex, ey, er in expected:
            best = min(remaining, key=lambda b: (b.cx - ex) ** 2 + (b.cy - ey) ** 2)
            remaining.remove(best)
            d = float(np.hypot(best.cx - ex, best.cy - ey))
            self.assertLess(d, tol_center,
                            msg=f"ball {number}: centre error {d:.2f}px (exp {ex:.1f},{ey:.1f})")
            ratio = best.r / er
            self.assertGreater(ratio, 1.0 - tol_radius,
                               msg=f"ball {number}: radius {best.r:.1f} vs {er:.1f}")
            self.assertLess(ratio, 1.0 + tol_radius,
                            msg=f"ball {number}: radius {best.r:.1f} vs {er:.1f}")
            if number == 0:
                self.assertEqual(best.number, 0, msg="cue ball must be number 0")
            elif number == 8:
                self.assertEqual(best.number, 8, msg="eight ball must be number 8")
            elif number <= 7:
                self.assertTrue(best.solid, msg=f"ball {number} should be solid")
            else:
                self.assertFalse(best.solid, msg=f"ball {number} should be stripe")
            if check_numbers:
                self.assertEqual(best.number, number,
                                 msg=f"ball at ({ex:.0f},{ey:.0f}): expected {number}, got {best.number}")
        return found

    def test_spread_balls(self):
        self._check_frame(self.spread_frame, SYNTH_QUAD, SPREAD)

    def test_guideline_ignored(self):
        self._check_frame(self.guideline_frame, SYNTH_QUAD, SPREAD)

    def test_touching_rack(self):
        self._check_frame(self.rack_frame, SYNTH_QUAD, self.rack_balls)

    def test_alt_perspective(self):
        self._check_frame(self.alt_frame, ALT_QUAD, SPREAD)

    def test_empty_frames(self):
        self.assertEqual(detect_balls(self.empty_frame), [])
        self.assertEqual(detect_balls(render_frame([], seed=99, with_guideline=False)), [])
        self.assertEqual(detect_balls(np.zeros((1080, 1920, 3), dtype=np.uint8)), [])
        self.assertEqual(detect_balls(np.full((1080, 1920, 3), 128, dtype=np.uint8)), [])

    def test_small_and_bad_inputs(self):
        self.assertEqual(detect_balls(None), [])
        self.assertEqual(detect_balls(np.zeros((10, 10, 3), dtype=np.uint8)), [])
        self.assertEqual(detect_balls(np.zeros((480, 640), dtype=np.uint8)), [])

    def test_cue_only_frame_and_guideline(self):
        balls = [(0, 90.0, 63.5)]
        frame = render_frame(balls, seed=21, with_guideline=True)
        self._check_frame(frame, SYNTH_QUAD, balls)

    def test_detect_speed_regression_guard(self):
        # Wall-clock guard only: the live latency probe (tracka/tools/latency_probe.py)
        # is the benchmark. Keep a loose ceiling so busy machines don't flake the suite.
        for _ in range(2):
            detect_balls(self.rack_frame)
        runs = 8
        t0 = time.perf_counter()
        for _ in range(runs):
            found = detect_balls(self.rack_frame)
        ms = (time.perf_counter() - t0) * 1000.0 / runs
        self.assertEqual(len(found), len(self.rack_balls))
        self.assertLess(ms, 80.0, msg=f"detect_balls mean {ms:.1f} ms on 1080p")


if __name__ == "__main__":
    unittest.main()
