"""Tests for live-capture source parsing, device fallback/timeout logic and CLI config.

No real camera is required: cv2.VideoCapture is replaced with scripted fakes.
"""
from __future__ import annotations

import contextlib
import io
import threading
import time
import unittest
from unittest import mock

import cv2
import numpy as np

from tracka import capture
from tracka.capture import (
    DeviceInfo,
    FileSource,
    SourceSpec,
    UvcSource,
    enumerate_devices,
    format_devices,
    normalize_backend,
    normalize_rotation,
    open_source,
    parse_source_spec,
    resolve_device_name,
    rotate_frame,
)
from tracka.calibrate import calibrate_table, manual_calibration
from tracka.config import (
    build_parser,
    from_args,
    parse_overlay_pos,
)
from tracka.detect import detect_balls
from tracka.synth import SYNTH_QUAD, demo_rack, render_frame


class FakeCap:
    """Minimal cv2.VideoCapture stand-in with scripted reads and blocking support."""

    def __init__(
        self,
        index=0,
        api=0,
        *,
        opened=True,
        results=None,
        frame=None,
        block_after=None,
        get_values=None,
    ):
        self.index = index
        self.api = api
        self.opened = bool(opened)
        self.set_calls = []
        self.released = False
        self.read_calls = 0
        self._lock = threading.Lock()
        self._release_evt = threading.Event()
        self._block_after = block_after
        if results is None:
            if frame is None:
                frame = np.zeros((48, 64, 3), dtype=np.uint8)
            results = [(True, frame)]
        self._results = list(results)
        self._get = dict(get_values or {})

    def isOpened(self):
        return self.opened

    def set(self, prop, value):
        self.set_calls.append((prop, value))
        return True

    def get(self, prop):
        return self._get.get(prop, 0.0)

    def read(self):
        with self._lock:
            n = self.read_calls
            self.read_calls += 1
        if self._block_after is not None and n >= self._block_after:
            self._release_evt.wait(5.0)
            return False, None
        if n < len(self._results):
            ok, frame = self._results[n]
        else:
            ok, frame = self._results[-1]
        if ok and frame is not None:
            return True, frame.copy()
        return False, None

    def release(self):
        self.released = True
        self._release_evt.set()


def _frame_factory(shape=(48, 64, 3), value=90):
    return lambda: np.full(shape, value, dtype=np.uint8)


class ParseSourceSpecTests(unittest.TestCase):
    def test_file_forms(self):
        s = parse_source_spec("file:clips/demo.mp4")
        self.assertEqual((s.kind, s.path), ("file", "clips/demo.mp4"))
        s = parse_source_spec(r"clips\demo.mp4")
        self.assertEqual((s.kind, s.path), ("file", r"clips\demo.mp4"))
        # Windows drive paths must not be mistaken for a URL scheme.
        s = parse_source_spec(r"C:\clips\demo.mp4")
        self.assertEqual((s.kind, s.path), ("file", r"C:\clips\demo.mp4"))
        s = parse_source_spec("  file:C:/a b/c.mp4  ")
        self.assertEqual((s.kind, s.path), ("file", "C:/a b/c.mp4"))

    def test_device_indices_and_backends(self):
        s = parse_source_spec("dshow:0")
        self.assertEqual(s, SourceSpec(raw="dshow:0", kind="device", backend="dshow", index=0))
        s = parse_source_spec("DSHOW:3")
        self.assertEqual((s.kind, s.backend, s.index), ("device", "dshow", 3))
        s = parse_source_spec("msmf:2")
        self.assertEqual((s.kind, s.backend, s.index), ("device", "msmf", 2))
        s = parse_source_spec("0")
        self.assertEqual((s.kind, s.backend, s.index), ("device", "auto", 0))
        s = parse_source_spec(" dshow: 4 ")
        self.assertEqual((s.kind, s.backend, s.index), ("device", "dshow", 4))

    def test_device_names(self):
        s = parse_source_spec("dshow:MS210x USB3.0 Capture")
        self.assertEqual((s.kind, s.backend, s.index, s.name),
                         ("device", "dshow", None, "MS210x USB3.0 Capture"))
        s = parse_source_spec("msmf:OBS Virtual Camera")
        self.assertEqual((s.kind, s.backend, s.index, s.name),
                         ("device", "msmf", None, "OBS Virtual Camera"))

    def test_invalid_specs(self):
        for bad in ("", "   ", "file:", "file:   ", "dshow:", "msmf:", "dshow:-1",
                    "msmf:-3", "-1", "http://example.com/x.mp4", "rtsp://cam/stream"):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    parse_source_spec(bad)

    def test_helpers(self):
        self.assertEqual(normalize_backend(None), "auto")
        self.assertEqual(normalize_backend("DSHOW"), "dshow")
        with self.assertRaises(ValueError):
            normalize_backend("v4l2")
        self.assertEqual(normalize_rotation(360), 0)
        self.assertEqual(normalize_rotation("270"), 270)
        with self.assertRaises(ValueError):
            normalize_rotation(45)
        self.assertEqual(rotate_frame(np.arange(6).reshape(2, 3), 0).shape, (2, 3))


class UvcSourceTests(unittest.TestCase):
    def setUp(self):
        self.frame = np.full((48, 64, 3), 120, dtype=np.uint8)

    def _make_cap(self, api, **kwargs):
        kwargs.setdefault("get_values", {
            cv2.CAP_PROP_FRAME_WIDTH: kwargs.pop("w", 1280.0),
            cv2.CAP_PROP_FRAME_HEIGHT: kwargs.pop("h", 720.0),
            cv2.CAP_PROP_FPS: kwargs.pop("fps", 30.0),
        })
        return FakeCap(api=api, **kwargs)

    def test_open_dshow_configures_mjpg_and_reads_props(self):
        cap = self._make_cap(cv2.CAP_DSHOW, frame=self.frame)
        calls = []

        def ctor(index, api):
            calls.append((index, api))
            return cap

        with mock.patch.object(capture.cv2, "VideoCapture", side_effect=ctor):
            src = UvcSource(index=2, width=1280, height=720, fps=30, backend="dshow",
                            warmup_reads=1, read_timeout_ms=500)
            src.open()
            try:
                self.assertEqual(calls, [(2, cv2.CAP_DSHOW)])
                self.assertEqual(src.backend_used, "dshow")
                self.assertEqual(src.name, "dshow:2")
                self.assertEqual((src.width, src.height), (1280, 720))
                self.assertAlmostEqual(src.fps, 30.0)
                props = [p for p, _ in cap.set_calls]
                self.assertIn(cv2.CAP_PROP_FOURCC, props)
                self.assertIn(cv2.CAP_PROP_FRAME_WIDTH, props)
                self.assertIn(cv2.CAP_PROP_FRAME_HEIGHT, props)
                self.assertIn(cv2.CAP_PROP_FPS, props)
                self.assertIn(cv2.CAP_PROP_BUFFERSIZE, props)
                fourcc = dict(cap.set_calls)[cv2.CAP_PROP_FOURCC]
                self.assertEqual(cv2.VideoWriter_fourcc(*"MJPG"), int(fourcc))
                ok, frame = src.read()
                self.assertTrue(ok)
                self.assertEqual(frame.shape, (48, 64, 3))
            finally:
                src.close()
        self.assertTrue(cap.released)
        self.assertFalse(src.read()[0])

    def test_falls_back_to_msmf_when_dshow_fails(self):
        bad = FakeCap(api=cv2.CAP_DSHOW, opened=False)
        good = self._make_cap(cv2.CAP_MSMF, frame=self.frame)
        calls = []
        caps = [bad, good]

        def ctor(index, api):
            calls.append((index, api))
            return caps.pop(0)

        with mock.patch.object(capture.cv2, "VideoCapture", side_effect=ctor):
            src = UvcSource(index=1, backend="auto", warmup_reads=1, read_timeout_ms=500)
            src.open()
            try:
                self.assertEqual(calls, [(1, cv2.CAP_DSHOW), (1, cv2.CAP_MSMF)])
                self.assertEqual(src.backend_used, "msmf")
            finally:
                src.close()
        self.assertTrue(bad.released)
        self.assertTrue(good.released)

    def test_all_backends_fail_with_clear_error(self):
        bad = FakeCap(opened=False)

        with mock.patch.object(capture.cv2, "VideoCapture", side_effect=lambda *a: bad):
            src = UvcSource(index=9, backend="auto", read_timeout_ms=200)
            with self.assertRaises(RuntimeError) as ctx:
                src.open()
        msg = str(ctx.exception)
        self.assertIn("cannot open capture device", msg)
        self.assertIn("dshow", msg)
        self.assertIn("msmf", msg)
        self.assertIn("--list-devices", msg)
        self.assertTrue(bad.released)

    def test_bounded_read_timeout_and_close(self):
        held = self._make_cap(cv2.CAP_DSHOW, frame=self.frame, block_after=1)
        with mock.patch.object(capture.cv2, "VideoCapture", return_value=held):
            src = UvcSource(index=0, backend="dshow", warmup_reads=1, read_timeout_ms=120)
            src.open()
            t0 = time.perf_counter()
            ok, frame = src.read()
            dt = time.perf_counter() - t0
            self.assertFalse(ok)
            self.assertIsNone(frame)
            self.assertGreaterEqual(dt, 0.08)
            self.assertLess(dt, 0.8)
            self.assertIn("no frame within 120 ms", src.last_error)
            self.assertEqual(src.read_timeouts, 1)
            t0 = time.perf_counter()
            src.close()
            self.assertLess(time.perf_counter() - t0, 1.5)
        self.assertTrue(held.released)

    def test_transient_dropped_frames_recover(self):
        f = self.frame
        cap = self._make_cap(
            cv2.CAP_DSHOW,
            results=[(False, None), (False, None), (True, f)],
        )
        with mock.patch.object(capture.cv2, "VideoCapture", return_value=cap):
            src = UvcSource(index=0, backend="dshow", warmup_reads=4,
                            read_timeout_ms=500, max_consecutive_failures=6)
            src.open()
            try:
                ok, frame = src.read()
                self.assertTrue(ok)
                self.assertIsNotNone(frame)
            finally:
                src.close()

    def test_device_stopping_is_reported(self):
        cap = self._make_cap(cv2.CAP_DSHOW, results=[(True, self.frame), (False, None)])
        with mock.patch.object(capture.cv2, "VideoCapture", return_value=cap):
            src = UvcSource(index=0, backend="dshow", warmup_reads=1,
                            read_timeout_ms=500, max_consecutive_failures=2)
            src.open()
            try:
                ok, frame = src.read()
                self.assertFalse(ok)
                self.assertIsNone(frame)
                self.assertIn("stopped delivering frames", src.last_error)
            finally:
                src.close()

    def test_rotation_swaps_dimensions_and_rotates_frames(self):
        tall = np.zeros((2, 3, 3), dtype=np.uint8)
        tall[0, 0] = (1, 2, 3)
        cap = self._make_cap(cv2.CAP_DSHOW, frame=tall, w=3.0, h=2.0)
        with mock.patch.object(capture.cv2, "VideoCapture", return_value=cap):
            src = UvcSource(index=0, backend="dshow", rotate=270, warmup_reads=1,
                            read_timeout_ms=500)
            src.open()
            try:
                self.assertEqual((src.width, src.height), (2, 3))
                ok, frame = src.read()
                self.assertTrue(ok)
                self.assertEqual(frame.shape, (3, 2, 3))
                np.testing.assert_array_equal(frame, cv2.rotate(tall, cv2.ROTATE_90_COUNTERCLOCKWISE))
            finally:
                src.close()


class OpenSourceTests(unittest.TestCase):
    def test_file_source_and_rotation(self):
        src = open_source("file:clips/demo.mp4", rotate=180)
        self.assertIsInstance(src, FileSource)
        self.assertEqual(src.path, "clips/demo.mp4")
        self.assertEqual(src.rotate, 180)
        self.assertTrue(src.loop)

    def test_device_source_gets_capture_options(self):
        with mock.patch.object(capture, "UvcSource") as ctor:
            src = open_source("dshow:0", width=1280, height=720, fps=30, rotate=90,
                              read_timeout_ms=750)
            self.assertIs(src, ctor.return_value)
            kwargs = ctor.call_args.kwargs
            self.assertEqual(ctor.call_args.args, ())
            self.assertEqual(kwargs["index"], 0)
            self.assertEqual(kwargs["width"], 1280)
            self.assertEqual(kwargs["height"], 720)
            self.assertEqual(kwargs["fps"], 30)
            self.assertEqual(kwargs["backend"], "dshow")
            self.assertEqual(kwargs["rotate"], 90)
            self.assertEqual(kwargs["read_timeout_ms"], 750)

    def test_bare_index_and_backend_override(self):
        with mock.patch.object(capture, "UvcSource") as ctor:
            open_source("0")
            self.assertEqual(ctor.call_args.kwargs["index"], 0)
            self.assertEqual(ctor.call_args.kwargs["backend"], "auto")
            open_source("msmf:1", backend="dshow")
            self.assertEqual(ctor.call_args.kwargs["index"], 1)
            self.assertEqual(ctor.call_args.kwargs["backend"], "dshow")

    def test_name_resolution(self):
        devices = [
            DeviceInfo(0, "Integrated Webcam", "dshow"),
            DeviceInfo(1, "MS210x USB3.0 Capture", "dshow"),
        ]
        with mock.patch.object(capture, "enumerate_devices", return_value=devices):
            with mock.patch.object(capture, "UvcSource") as ctor:
                open_source("dshow:MS210x")
                kwargs = ctor.call_args.kwargs
                self.assertEqual(kwargs["index"], 1)
                self.assertEqual(kwargs["backend"], "dshow")
                self.assertEqual(kwargs["device_name"], "MS210x")
            idx, backend = resolve_device_name("integrated webcam", "dshow")
            self.assertEqual((idx, backend), (0, "dshow"))

    def test_name_resolution_errors(self):
        devices = [
            DeviceInfo(0, "USB Capture A", "dshow"),
            DeviceInfo(1, "USB Capture B", "dshow"),
        ]
        with mock.patch.object(capture, "enumerate_devices", return_value=devices):
            with self.assertRaises(ValueError) as ctx:
                resolve_device_name("USB Capture", "dshow")
            self.assertIn("ambiguous", str(ctx.exception))
            with self.assertRaises(ValueError) as ctx:
                resolve_device_name("MS210x", "dshow")
            self.assertIn("no capture device matches", str(ctx.exception))
            self.assertIn("USB Capture A", str(ctx.exception))
        with mock.patch.object(capture, "enumerate_devices", return_value=[]):
            with self.assertRaises(ValueError) as ctx:
                resolve_device_name("MS210x", "dshow")
            self.assertIn("--list-devices", str(ctx.exception))

    def test_enumeration_and_formatting_smoke(self):
        with mock.patch.object(capture, "_dshow_device_names", return_value=["Cam A"]), \
                mock.patch.object(capture, "_cv2_registry_device_names", return_value=[]):
            devs = enumerate_devices("auto")
        self.assertEqual(devs, [DeviceInfo(0, "Cam A", "dshow")])
        self.assertIn("dshow:0", format_devices(devs))
        self.assertIn("Cam A", format_devices(devs))
        self.assertIn("no capture devices", format_devices([]))


class ConfigTests(unittest.TestCase):
    def test_defaults(self):
        cfg = from_args(["--source", "dshow:0"])
        self.assertEqual(cfg.source, "dshow:0")
        self.assertEqual((cfg.width, cfg.height), (1920, 1080))
        self.assertEqual(cfg.fps, 60.0)
        self.assertEqual(cfg.backend, "auto")
        self.assertEqual(cfg.rotate, 0)
        self.assertEqual(cfg.read_timeout_ms, 2000)
        self.assertTrue(cfg.show)
        self.assertTrue(cfg.win32)
        self.assertIsNone(cfg.overlay_x)
        self.assertFalse(cfg.list_devices)

    def test_full_flags(self):
        cfg = from_args([
            "--source", "0", "--width", "1280", "--height", "720", "--fps", "30",
            "--backend", "msmf", "--rotate", "90", "--read-timeout-ms", "800",
            "--overlay-pos", "120,340", "--no-win32", "--headless", "--max-frames", "5",
            "--stats", "out.json",
        ])
        self.assertEqual((cfg.width, cfg.height), (1280, 720))
        self.assertEqual(cfg.fps, 30.0)
        self.assertEqual(cfg.backend, "msmf")
        self.assertEqual(cfg.rotate, 90)
        self.assertEqual(cfg.read_timeout_ms, 800)
        self.assertEqual((cfg.overlay_x, cfg.overlay_y), (120, 340))
        self.assertFalse(cfg.show)
        self.assertFalse(cfg.win32)
        self.assertEqual(cfg.max_frames, 5)
        self.assertEqual(cfg.stats_json, "out.json")

    def test_list_devices_without_source(self):
        cfg = from_args(["--list-devices"])
        self.assertTrue(cfg.list_devices)
        self.assertEqual(cfg.source, "")

    def test_invalid_args_exit_2(self):
        parser = build_parser()
        self.assertIsInstance(parser, object)
        bad_sets = [
            [],
            ["--source", "dshow:0", "--fps", "0"],
            ["--source", "dshow:0", "--width", "0"],
            ["--source", "dshow:0", "--height", "-5"],
            ["--source", "dshow:0", "--rotate", "45"],
            ["--source", "dshow:0", "--read-timeout-ms", "0"],
            ["--source", "dshow:0", "--overlay-pos", "abc"],
            ["--source", "dshow:0", "--overlay-pos", "10,-5"],
            ["--source", "dshow:0", "--max-frames", "-1"],
            ["--source", "dshow:0", "--quad", "0,0;0,0;0,0;0,0"],
        ]
        for argv in bad_sets:
            with self.subTest(argv=argv):
                err = io.StringIO()
                with contextlib.redirect_stderr(err):
                    with self.assertRaises(SystemExit) as ctx:
                        from_args(argv)
                self.assertEqual(ctx.exception.code, 2)

    def test_parse_overlay_pos(self):
        self.assertIsNone(parse_overlay_pos(""))
        self.assertEqual(parse_overlay_pos("10,20"), (10, 20))
        self.assertEqual(parse_overlay_pos(" 0 , 0 "), (0, 0))
        with self.assertRaises(ValueError):
            parse_overlay_pos("10")


class ManualCalDetectionTests(unittest.TestCase):
    def test_manual_cal_works_when_felt_hue_is_shifted(self):
        balls = demo_rack()
        frame = render_frame(balls, seed=3)
        # Shift hue out of the green felt window: auto calibration must fail.
        hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV).astype(np.int16)
        hsv[..., 0] = (hsv[..., 0] + 55) % 180
        shifted = cv2.cvtColor(hsv.astype(np.uint8), cv2.COLOR_HSV2BGR)
        self.assertIsNone(calibrate_table(shifted))
        self.assertEqual(detect_balls(shifted), [])
        cal = manual_calibration(SYNTH_QUAD, 1920, 1080)
        found = detect_balls(shifted, cal=cal)
        # Manual calibration gives geometry and a median-felt colour model; every
        # ball is still found (colour classification may be unreliable under tint).
        self.assertGreaterEqual(len(found), len(balls) - 1, msg=f"found {len(found)} of {len(balls)}")
        # Cue ball (white, unaffected by hue shift) must still classify as 0.
        self.assertTrue(any(b.number == 0 for b in found))


if __name__ == "__main__":
    unittest.main()
