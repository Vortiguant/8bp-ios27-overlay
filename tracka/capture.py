"""Frame sources for Track A: recorded video files and UVC capture cards."""
from __future__ import annotations

import math
import os
from abc import ABC, abstractmethod

import cv2
import numpy as np


class FrameSource(ABC):
    """Common interface for every frame producer."""

    name: str = ""
    fps: float = 0.0

    @abstractmethod
    def open(self) -> None:
        """Acquire the underlying device/file. Raises on failure."""

    @abstractmethod
    def read(self) -> tuple[bool, np.ndarray | None]:
        """Return (ok, frame_bgr). ok=False means end of stream or hard read failure."""

    @abstractmethod
    def close(self) -> None:
        """Release the underlying device/file. Safe to call twice."""

    def __enter__(self) -> "FrameSource":
        self.open()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()


class FileSource(FrameSource):
    """Reads frames from a video file with cv2.VideoCapture."""

    def __init__(self, path: str, loop: bool = True) -> None:
        self.path = str(path)
        self.loop = bool(loop)
        self.name = f"file:{self.path}"
        self.fps = 0.0
        self.width = 0
        self.height = 0
        self._cap: cv2.VideoCapture | None = None

    def _open_capture(self) -> bool:
        if not os.path.isfile(self.path):
            return False
        cap = cv2.VideoCapture(self.path)
        if not cap.isOpened():
            cap.release()
            return False
        self._cap = cap
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
        if math.isfinite(fps) and fps > 0.0:
            self.fps = fps
        elif self.fps <= 0.0:
            self.fps = 30.0
        w = float(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0.0)
        h = float(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0.0)
        if math.isfinite(w) and w > 0:
            self.width = int(w)
        if math.isfinite(h) and h > 0:
            self.height = int(h)
        return True

    def _release(self) -> None:
        cap, self._cap = self._cap, None
        if cap is not None:
            try:
                cap.release()
            except Exception:
                pass

    def open(self) -> None:
        if not os.path.isfile(self.path):
            raise FileNotFoundError(f"video file not found: {self.path}")
        self._release()
        if not self._open_capture():
            raise RuntimeError(f"cannot open video file: {self.path}")

    def read(self) -> tuple[bool, np.ndarray | None]:
        cap = self._cap
        if cap is None:
            return False, None
        ok, frame = cap.read()
        if ok and frame is not None:
            return True, frame
        if not self.loop:
            return False, None
        # End of stream: rewind in place first, reopen if the backend refuses to seek.
        cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
        ok, frame = cap.read()
        if ok and frame is not None:
            return True, frame
        self._release()
        if not self._open_capture():
            return False, None
        cap = self._cap
        if cap is None:
            return False, None
        ok, frame = cap.read()
        if ok and frame is not None:
            return True, frame
        return False, None

    def close(self) -> None:
        self._release()


class UvcSource(FrameSource):
    """UVC capture card / webcam via DirectShow, requesting MJPG at the given size/fps."""

    def __init__(self, index: int = 0, width: int = 1920, height: int = 1080, fps: float = 60) -> None:
        self.index = int(index)
        self.width = int(width)
        self.height = int(height)
        self.fps = float(fps)
        self.name = f"dshow:{self.index}"
        self._cap: cv2.VideoCapture | None = None

    def open(self) -> None:
        self.close()
        backend = getattr(cv2, "CAP_DSHOW", cv2.CAP_ANY)
        cap = cv2.VideoCapture(self.index, backend)
        if not cap.isOpened():
            cap.release()
            raise RuntimeError(
                f"cannot open capture device {self.name} (UVC card busy or not present?)"
            )
        try:
            fourcc = cv2.VideoWriter_fourcc(*"MJPG")
            cap.set(cv2.CAP_PROP_FOURCC, fourcc)
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, float(self.width))
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, float(self.height))
            cap.set(cv2.CAP_PROP_FPS, float(self.fps))
            try:
                cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
            except Exception:
                pass
        except Exception:
            # Property negotiation failures are non-fatal; the driver keeps defaults.
            pass
        self._cap = cap

        actual_fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
        if math.isfinite(actual_fps) and actual_fps > 0.0:
            self.fps = actual_fps
        w = float(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0.0)
        h = float(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0.0)
        if math.isfinite(w) and w > 0:
            self.width = int(w)
        if math.isfinite(h) and h > 0:
            self.height = int(h)

        # Warm up: many UVC drivers drop the first few reads after format negotiation.
        for _ in range(5):
            ok, frame = cap.read()
            if ok and frame is not None:
                break

    def read(self) -> tuple[bool, np.ndarray | None]:
        cap = self._cap
        if cap is None:
            return False, None
        for _ in range(3):
            ok, frame = cap.read()
            if ok and frame is not None:
                return True, frame
        return False, None

    def close(self) -> None:
        cap, self._cap = self._cap, None
        if cap is not None:
            try:
                cap.release()
            except Exception:
                pass


def open_source(spec: str) -> FrameSource:
    """Build a FrameSource from a CLI spec: 'file:<path>', 'dshow:<idx>', or a bare file path."""
    text = (spec or "").strip()
    if not text:
        raise ValueError("empty source spec")
    if text.startswith("file:"):
        path = text[len("file:"):].strip()
        if not path:
            raise ValueError("empty path in 'file:' source spec")
        return FileSource(path, loop=True)
    if text.startswith("dshow:"):
        raw = text[len("dshow:"):].strip()
        try:
            index = int(raw)
        except ValueError as exc:
            raise ValueError(f"invalid dshow index in source spec: {spec!r}") from exc
        if index < 0:
            raise ValueError(f"dshow index must be >= 0: {spec!r}")
        return UvcSource(index=index)
    return FileSource(text, loop=True)
