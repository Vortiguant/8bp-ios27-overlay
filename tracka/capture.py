"""Frame sources for Track A: recorded video files and UVC capture cards.

Source specs accepted by :func:`open_source` / ``--source``:

* ``file:<path>`` or a bare file path -> :class:`FileSource`
* ``dshow:<idx>`` or ``dshow:<name substring>`` -> :class:`UvcSource`, DirectShow
* ``msmf:<idx>`` or ``msmf:<name substring>`` -> :class:`UvcSource`, Media Foundation
* ``<idx>`` -> :class:`UvcSource`, backend ``auto`` (DirectShow first on Windows)

Live sources read on a daemon worker thread and hand the newest frame to
:meth:`UvcSource.read` through a one-slot queue, so a stalled driver can never
block the CLI past ``read_timeout_ms``.
"""
from __future__ import annotations

import math
import os
import queue
import re
import threading
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any

import cv2
import numpy as np

_BACKEND_NAMES = ("auto", "dshow", "msmf")
_ROTATIONS = (0, 90, 180, 270)
_DEVICE_NAME_MAX = 256
_DEFAULT_READ_TIMEOUT_MS = 2000
_JOIN_TIMEOUT_S = 0.25


class FrameSource(ABC):
    """Common interface for every frame producer."""

    name: str = ""
    fps: float = 0.0
    width: int = 0
    height: int = 0

    @abstractmethod
    def open(self) -> None:
        """Acquire the underlying device/file. Raises on failure."""

    @abstractmethod
    def read(self) -> tuple[bool, np.ndarray | None]:
        """Return (ok, frame_bgr). ok=False means end of stream or read failure/timeout."""

    @abstractmethod
    def close(self) -> None:
        """Release the underlying device/file. Safe to call twice."""

    def __enter__(self) -> "FrameSource":
        self.open()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()


# ---------------------------------------------------------------------------
# Source spec parsing + rotation helpers (pure, unit-testable)
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class SourceSpec:
    raw: str
    kind: str                      # "file" | "device"
    path: str = ""
    backend: str = "auto"          # "auto" | "dshow" | "msmf"
    index: int | None = None
    name: str = ""


def normalize_backend(value: str | None) -> str:
    text = str(value or "auto").strip().lower()
    if text == "":
        text = "auto"
    if text not in _BACKEND_NAMES:
        raise ValueError(f"unknown capture backend {value!r}; expected one of {', '.join(_BACKEND_NAMES)}")
    return text


def normalize_rotation(value: int | str | None) -> int:
    try:
        deg = int(value if value is not None else 0)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"invalid rotation {value!r}; expected 0, 90, 180 or 270") from exc
    if deg % 360 not in _ROTATIONS:
        raise ValueError(f"invalid rotation {value!r}; expected 0, 90, 180 or 270")
    return deg % 360


def rotate_frame(frame: np.ndarray, rotate: int) -> np.ndarray:
    """Rotate a frame clockwise by 0/90/180/270 degrees. Other inputs are rejected."""
    deg = normalize_rotation(rotate)
    if deg == 0:
        return frame
    if deg == 90:
        return cv2.rotate(frame, cv2.ROTATE_90_CLOCKWISE)
    if deg == 180:
        return cv2.rotate(frame, cv2.ROTATE_180)
    return cv2.rotate(frame, cv2.ROTATE_90_COUNTERCLOCKWISE)


def parse_source_spec(spec: str) -> SourceSpec:
    """Parse a CLI source string into a :class:`SourceSpec`. Raises ValueError on bad input."""
    raw = str(spec or "")
    text = raw.strip()
    if not text:
        raise ValueError("empty source spec")

    scheme, sep, tail = text.partition(":")
    scheme_l = scheme.lower()
    # A Windows drive path like C:\clips\a.mp4 is a file, not a scheme.
    drive_path = bool(re.match(r"^[A-Za-z]$", scheme)) and tail.startswith(("\\", "/"))

    if sep and not drive_path and scheme_l == "file":
        path = tail.strip()
        if not path:
            raise ValueError("empty path in 'file:' source spec")
        return SourceSpec(raw=raw, kind="file", path=path)

    if sep and not drive_path and scheme_l in ("dshow", "msmf"):
        arg = tail.strip()
        if not arg:
            raise ValueError(f"empty device index or name in {scheme_l}: source spec")
        if re.fullmatch(r"[+-]?\d+", arg):
            index = int(arg)
            if index < 0:
                raise ValueError(f"{scheme_l} index must be >= 0: {spec!r}")
            return SourceSpec(raw=raw, kind="device", backend=scheme_l, index=index)
        return SourceSpec(raw=raw, kind="device", backend=scheme_l, name=arg)

    if sep and not drive_path and re.match(r"^[A-Za-z][A-Za-z0-9+.-]*$", scheme):
        raise ValueError(
            f"unsupported source scheme {scheme!r} in {spec!r}; "
            "use 'file:<path>', 'dshow:<idx|name>', 'msmf:<idx|name>', a bare index or a file path"
        )

    if re.fullmatch(r"[+-]?\d+", text):
        index = int(text)
        if index < 0:
            raise ValueError(f"device index must be >= 0: {spec!r}")
        return SourceSpec(raw=raw, kind="device", backend="auto", index=index)

    return SourceSpec(raw=raw, kind="file", path=text)


# ---------------------------------------------------------------------------
# Device enumeration (DirectShow via COM monikers on Windows; MSMF via registry)
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class DeviceInfo:
    index: int
    name: str
    backend: str


def _dshow_device_names() -> list[str]:
    """Enumerate DirectShow video input device friendly names in OpenCV index order.

    Walks CLSID_VideoInputDeviceCategory monikers with raw COM vtable calls
    (ctypes only). Returns [] on any failure or on non-Windows hosts.
    """
    if os.name != "nt":
        return []
    try:
        import ctypes
        from ctypes import wintypes
        import uuid

        class _GUID(ctypes.Structure):
            _fields_ = [
                ("Data1", wintypes.DWORD),
                ("Data2", wintypes.WORD),
                ("Data3", wintypes.WORD),
                ("Data4", ctypes.c_ubyte * 8),
            ]

        def _guid(text: str) -> _GUID:
            g = _GUID()
            ctypes.memmove(ctypes.byref(g), uuid.UUID(text).bytes_le, 16)
            return g

        CLSID_SystemDeviceEnum = _guid("62be5d10-60eb-11d0-bd3b-00a0c911ce86")
        IID_ICreateDevEnum = _guid("29840822-5b84-11d0-bd3b-00a0c911ce86")
        CLSID_VideoInputDeviceCategory = _guid("860bb310-5d01-11d0-bd3b-00a0c911ce86")
        IID_IPropertyBag = _guid("55272a00-42cb-11ce-8135-00aa004bb851")

        class _VARIANT(ctypes.Structure):
            class _U(ctypes.Union):
                _fields_ = [("bstrVal", ctypes.c_wchar_p), ("pad", ctypes.c_byte * 16)]

            _fields_ = [
                ("vt", ctypes.c_ushort),
                ("r1", ctypes.c_ushort),
                ("r2", ctypes.c_ushort),
                ("r3", ctypes.c_ushort),
                ("u", _U),
            ]

        ole32 = ctypes.WinDLL("ole32", use_last_error=True)
        oleaut32 = ctypes.WinDLL("oleaut32", use_last_error=True)

        _CoInitializeEx = ole32.CoInitializeEx
        _CoInitializeEx.argtypes = [ctypes.c_void_p, wintypes.DWORD]
        _CoInitializeEx.restype = ctypes.c_long
        _CoUninitialize = ole32.CoUninitialize
        _CoUninitialize.argtypes = []
        _CoUninitialize.restype = None
        _CoCreateInstance = ole32.CoCreateInstance
        _CoCreateInstance.argtypes = [
            ctypes.POINTER(_GUID), ctypes.c_void_p, wintypes.DWORD,
            ctypes.POINTER(_GUID), ctypes.POINTER(ctypes.c_void_p),
        ]
        _CoCreateInstance.restype = ctypes.c_long
        _VariantClear = oleaut32.VariantClear
        _VariantClear.argtypes = [ctypes.POINTER(_VARIANT)]
        _VariantClear.restype = ctypes.c_long

        def _vtable(obj: ctypes.c_void_p) -> Any:
            vt = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
            return vt

        def _call(obj: ctypes.c_void_p, slot: int, restype: Any, *argtypes: Any) -> Any:
            vt = _vtable(obj)
            proto = ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *argtypes)
            return proto(vt[slot])

        def _release(obj: ctypes.c_void_p) -> None:
            if obj:
                try:
                    _call(obj, 2, wintypes.ULONG)(obj)
                except Exception:
                    pass

        co_hr = int(_CoInitializeEx(None, 0x2))  # COINIT_APARTMENTTHREADED
        did_init = co_hr in (0, 1)
        p_enum_dev = ctypes.c_void_p()
        p_class_enum = ctypes.c_void_p()
        names: list[str] = []
        try:
            hr = int(_CoCreateInstance(
                ctypes.byref(CLSID_SystemDeviceEnum), None, 0x17,  # CLSCTX_ALL
                ctypes.byref(IID_ICreateDevEnum), ctypes.byref(p_enum_dev),
            ))
            if hr != 0 or not p_enum_dev.value:
                return []
            # ICreateDevEnum::CreateClassEnumerator = slot 3
            create_enum = _call(
                p_enum_dev, 3, ctypes.c_long,
                ctypes.POINTER(_GUID), ctypes.POINTER(ctypes.c_void_p), wintypes.DWORD,
            )
            hr = int(create_enum(
                p_enum_dev, ctypes.byref(CLSID_VideoInputDeviceCategory),
                ctypes.byref(p_class_enum), 0,
            ))
            if hr != 0 or not p_class_enum.value:
                return []
            # IEnumMoniker::Next = slot 3
            next_fn = _call(
                p_class_enum, 3, ctypes.c_long,
                wintypes.ULONG, ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(wintypes.ULONG),
            )
            fetched = wintypes.ULONG()
            while len(names) < _DEVICE_NAME_MAX:
                p_moniker = ctypes.c_void_p()
                hr = int(next_fn(p_class_enum, 1, ctypes.byref(p_moniker), ctypes.byref(fetched)))
                if hr != 0 or not p_moniker.value or fetched.value == 0:
                    break
                try:
                    # IMoniker::BindToStorage = slot 9
                    bind = _call(
                        p_moniker, 9, ctypes.c_long,
                        ctypes.c_void_p, ctypes.c_void_p,
                        ctypes.POINTER(_GUID), ctypes.POINTER(ctypes.c_void_p),
                    )
                    p_bag = ctypes.c_void_p()
                    if int(bind(p_moniker, None, None, ctypes.byref(IID_IPropertyBag),
                                ctypes.byref(p_bag))) != 0 or not p_bag.value:
                        names.append(f"<device {len(names)}>")
                        continue
                    try:
                        # IPropertyBag::Read = slot 3
                        read_fn = _call(
                            p_bag, 3, ctypes.c_long,
                            ctypes.c_wchar_p, ctypes.POINTER(_VARIANT), ctypes.c_void_p,
                        )
                        var = _VARIANT()
                        name = f"<device {len(names)}>"
                        for prop in ("FriendlyName", "Description"):
                            ctypes.memset(ctypes.byref(var), 0, ctypes.sizeof(var))
                            if int(read_fn(p_bag, prop, ctypes.byref(var), None)) == 0:
                                if var.vt == 8 and var.u.bstrVal:  # VT_BSTR
                                    name = str(var.u.bstrVal).strip() or name
                                _VariantClear(ctypes.byref(var))
                                break
                        names.append(name)
                    finally:
                        _release(p_bag)
                finally:
                    _release(p_moniker)
                if fetched.value == 0:
                    break
            return names
        finally:
            _release(p_class_enum)
            _release(p_enum_dev)
            if did_init:
                _CoUninitialize()
    except Exception:
        return []


def _cv2_registry_device_names(api: int) -> list[str]:
    """Names via OpenCV >= 5 videoio_registry.enumerateDevices, if present."""
    try:
        registry = getattr(cv2, "videoio_registry", None)
        enum_fn = getattr(registry, "enumerateDevices", None) if registry is not None else None
        if enum_fn is None:
            return []
        out: list[str] = []
        for dev in enum_fn(api) or ():
            idx = int(getattr(dev, "index", len(out)))
            name = str(getattr(dev, "name", "") or f"<device {idx}>")
            out.append(name)
        return out
    except Exception:
        return []


def enumerate_devices(backend: str = "auto") -> list[DeviceInfo]:
    """List capture devices for a backend ("dshow", "msmf" or "auto" = both)."""
    backend = normalize_backend(backend)
    order = ("dshow", "msmf") if backend == "auto" else (backend,)
    devices: list[DeviceInfo] = []
    for name in order:
        if name == "dshow" and os.name == "nt":
            names = _dshow_device_names()
        elif name == "msmf":
            api = getattr(cv2, "CAP_MSMF", None)
            names = _cv2_registry_device_names(api) if api is not None else []
        else:
            names = []
        for i, dev_name in enumerate(names):
            devices.append(DeviceInfo(index=i, name=dev_name, backend=name))
    return devices


def resolve_device_name(name: str, backend: str = "auto") -> tuple[int, str]:
    """Resolve a device-name substring to (index, backend). Raises ValueError if absent/ambiguous."""
    text = str(name or "").strip()
    if not text:
        raise ValueError("empty capture device name")
    backend = normalize_backend(backend)
    order = ("dshow", "msmf") if backend == "auto" else (backend,)
    needle = text.casefold()
    seen: list[DeviceInfo] = []
    for b in order:
        devices = [d for d in enumerate_devices(b) if d.backend == b]
        seen.extend(devices)
        if not devices:
            continue
        exact = [d for d in devices if d.name.casefold() == needle]
        if exact:
            return exact[0].index, b
        partial = [d for d in devices if needle in d.name.casefold()]
        if len(partial) == 1:
            return partial[0].index, b
        if len(partial) > 1:
            listing = ", ".join(f"{d.index}:{d.name}" for d in partial)
            raise ValueError(f"capture device name {name!r} is ambiguous on {b} ({listing}); use an index")
    if seen:
        listing = ", ".join(f"{d.backend}:{d.index}={d.name}" for d in seen)
        raise ValueError(f"no capture device matches {name!r} ({backend}); available: {listing}")
    raise ValueError(
        f"no capture device named {name!r} found on backend {backend}; "
        "run 'python -m tracka.main --list-devices' or pass an index like dshow:0"
    )


def format_devices(devices: list[DeviceInfo]) -> str:
    if not devices:
        return "no capture devices found (check USB / camera privacy settings; try --backend msmf)"
    lines = []
    for d in devices:
        lines.append(f"  {d.backend}:{d.index}  {d.name}")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# File source
# ---------------------------------------------------------------------------
class FileSource(FrameSource):
    """Reads frames from a video file with cv2.VideoCapture."""

    def __init__(self, path: str, loop: bool = True, rotate: int = 0) -> None:
        self.path = str(path)
        self.loop = bool(loop)
        self.rotate = normalize_rotation(rotate)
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
        if self.rotate in (90, 270):
            self.width, self.height = self.height, self.width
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
            return True, rotate_frame(frame, self.rotate) if self.rotate else frame
        if not self.loop:
            return False, None
        # End of stream: rewind in place first, reopen if the backend refuses to seek.
        cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
        ok, frame = cap.read()
        if ok and frame is not None:
            return True, rotate_frame(frame, self.rotate) if self.rotate else frame
        self._release()
        if not self._open_capture():
            return False, None
        cap = self._cap
        if cap is None:
            return False, None
        ok, frame = cap.read()
        if ok and frame is not None:
            return True, rotate_frame(frame, self.rotate) if self.rotate else frame
        return False, None

    def close(self) -> None:
        self._release()


# ---------------------------------------------------------------------------
# Live capture device source
# ---------------------------------------------------------------------------
def _backend_order(preferred: str) -> tuple[str, ...]:
    preferred = normalize_backend(preferred)
    if preferred == "auto":
        if os.name == "nt":
            return ("dshow", "msmf")
        return ("any",)
    if preferred in ("dshow", "msmf") and os.name != "nt":
        # Explicit Windows backend requested off-Windows: fail clearly instead of guessing.
        return (preferred,)
    return (preferred,)


class UvcSource(FrameSource):
    """UVC capture card / webcam / virtual camera with negotiated format and bounded reads."""

    def __init__(
        self,
        index: int = 0,
        width: int = 1920,
        height: int = 1080,
        fps: float = 60,
        *,
        backend: str = "auto",
        device_name: str = "",
        rotate: int = 0,
        read_timeout_ms: int = _DEFAULT_READ_TIMEOUT_MS,
        warmup_reads: int = 5,
        max_consecutive_failures: int = 5,
    ) -> None:
        self.index = int(index)
        if self.index < 0:
            raise ValueError("capture index must be >= 0")
        self.width = int(width)
        self.height = int(height)
        if self.width <= 0 or self.height <= 0:
            raise ValueError("capture width/height must be > 0")
        self.requested_width = self.width
        self.requested_height = self.height
        self.fps = float(fps)
        if not (math.isfinite(self.fps) and self.fps > 0):
            raise ValueError("capture fps must be a positive finite number")
        self.requested_fps = self.fps
        self.backend = normalize_backend(backend)
        self.backend_used = ""
        self.device_name = str(device_name or "")
        self.rotate = normalize_rotation(rotate)
        self.read_timeout_ms = int(read_timeout_ms)
        if self.read_timeout_ms <= 0:
            raise ValueError("read_timeout_ms must be > 0")
        self.warmup_reads = max(1, int(warmup_reads))
        self.max_consecutive_failures = max(1, int(max_consecutive_failures))

        label = self.backend if self.backend != "auto" else ("dshow" if os.name == "nt" else "camera")
        suffix = self.device_name or str(self.index)
        self.name = f"{label}:{suffix}"
        self._cap: cv2.VideoCapture | None = None
        self._reader: threading.Thread | None = None
        self._stop = threading.Event()
        self._frames: queue.Queue[tuple[bool, np.ndarray | None]] = queue.Queue(maxsize=1)
        self._closed = True
        self.last_error = ""
        self.read_timeouts = 0

    # -- capture setup ------------------------------------------------------
    @staticmethod
    def _api(backend: str) -> int | None:
        if backend == "any":
            return None
        return getattr(cv2, "CAP_" + backend.upper(), None)

    def _open_capture(self) -> cv2.VideoCapture:
        errors: list[str] = []
        for backend in _backend_order(self.backend):
            api = self._api(backend)
            if backend != "any" and api is None:
                errors.append(f"{backend}: backend not available in this OpenCV build")
                continue
            cap = None
            try:
                if api is None:
                    cap = cv2.VideoCapture(self.index)
                else:
                    cap = cv2.VideoCapture(self.index, api)
                if cap is not None and cap.isOpened():
                    self.backend_used = backend
                    return cap
                if cap is not None:
                    try:
                        cap.release()
                    except Exception:
                        pass
                errors.append(f"{backend}: not opened")
            except Exception as exc:
                if cap is not None:
                    try:
                        cap.release()
                    except Exception:
                        pass
                errors.append(f"{backend}: {type(exc).__name__}: {exc}")
        detail = "; ".join(errors) if errors else "no backend tried"
        raise RuntimeError(
            f"cannot open capture device {self.name} ({detail}). "
            "Device missing, busy in another app, or blocked by camera privacy settings; "
            "run 'python -m tracka.main --list-devices' and check index/name or --backend msmf."
        )

    @staticmethod
    def _safe_set(cap: Any, prop: int, value: float) -> bool:
        try:
            return bool(cap.set(prop, value))
        except Exception:
            return False

    @staticmethod
    def _safe_get(cap: Any, prop: int) -> float:
        try:
            value = float(cap.get(prop) or 0.0)
        except Exception:
            return 0.0
        return value if math.isfinite(value) else 0.0

    def _configure(self, cap: Any) -> None:
        # MJPG first, then size/fps: DirectShow keeps the MJPG pin while changing format.
        try:
            fourcc = cv2.VideoWriter_fourcc(*"MJPG")
        except Exception:
            fourcc = None
        if fourcc is not None:
            self._safe_set(cap, cv2.CAP_PROP_FOURCC, float(fourcc))
        self._safe_set(cap, cv2.CAP_PROP_FRAME_WIDTH, float(self.requested_width))
        self._safe_set(cap, cv2.CAP_PROP_FRAME_HEIGHT, float(self.requested_height))
        self._safe_set(cap, cv2.CAP_PROP_FPS, float(self.requested_fps))
        self._safe_set(cap, cv2.CAP_PROP_BUFFERSIZE, 1.0)

    def _read_props(self, cap: Any) -> None:
        actual_fps = self._safe_get(cap, cv2.CAP_PROP_FPS)
        if actual_fps > 0.0:
            self.fps = actual_fps
        w = self._safe_get(cap, cv2.CAP_PROP_FRAME_WIDTH)
        h = self._safe_get(cap, cv2.CAP_PROP_FRAME_HEIGHT)
        if w > 0.0:
            self.width = int(round(w))
        if h > 0.0:
            self.height = int(round(h))
        if self.rotate in (90, 270):
            self.width, self.height = self.height, self.width

    # -- worker thread ------------------------------------------------------
    def _put_latest(self, item: tuple[bool, np.ndarray | None]) -> None:
        try:
            self._frames.put_nowait(item)
            return
        except queue.Full:
            pass
        try:
            self._frames.get_nowait()
        except queue.Empty:
            pass
        try:
            self._frames.put_nowait(item)
        except queue.Full:
            pass

    def _reader_loop(self, cap: Any, stop: threading.Event) -> None:
        failures = 0
        while not stop.is_set():
            try:
                ok, frame = cap.read()
            except Exception as exc:
                self.last_error = f"read raised {type(exc).__name__}: {exc}"
                ok, frame = False, None
            if stop.is_set():
                break
            if ok and frame is not None:
                failures = 0
                try:
                    if self.rotate:
                        frame = rotate_frame(frame, self.rotate)
                except Exception as exc:
                    self.last_error = f"rotate failed: {exc}"
                    ok, frame = False, None
                if ok:
                    self._put_latest((True, frame))
                    continue
            failures += 1
            if failures >= self.max_consecutive_failures:
                self.last_error = self.last_error or "capture device stopped delivering frames"
                self._put_latest((False, None))
                break
            stop.wait(0.005)

    def open(self) -> None:
        self.close()
        self._stop = threading.Event()
        self._frames = queue.Queue(maxsize=1)
        self._closed = True
        self.last_error = ""
        self.read_timeouts = 0

        cap = self._open_capture()
        self._cap = cap
        self._configure(cap)
        # Reset negotiated fields so failed reopen does not keep stale numbers.
        self.fps = self.requested_fps
        self.width = self.requested_width
        self.height = self.requested_height
        self._read_props(cap)

        stop = self._stop
        reader = threading.Thread(
            target=self._reader_loop, args=(cap, stop),
            name=f"tracka-{self.name}", daemon=True,
        )
        self._reader = reader
        self._closed = False
        reader.start()

        # Warm up behind the same deadline as steady-state reads: many UVC drivers drop
        # the first few frames after format negotiation.
        got_frame = False
        for _ in range(self.warmup_reads):
            if not reader.is_alive():
                break
            ok, frame = self.read()
            if ok and frame is not None:
                got_frame = True
                break
            if self.read_timeouts and self.last_error:
                break
        if not got_frame:
            reason = self.last_error or "no frame delivered"
            self.close()
            raise RuntimeError(
                f"capture device {self.name} opened but produced no usable frame within "
                f"{self.read_timeout_ms} ms ({reason})"
            )

    def read(self) -> tuple[bool, np.ndarray | None]:
        if self._closed or self._reader is None:
            return False, None
        try:
            ok, frame = self._frames.get(timeout=self.read_timeout_ms / 1000.0)
        except queue.Empty:
            self.read_timeouts += 1
            self.last_error = f"no frame within {self.read_timeout_ms} ms"
            return False, None
        return bool(ok), frame

    def close(self) -> None:
        self._closed = True
        self._stop.set()
        reader, self._reader = self._reader, None
        cap, self._cap = self._cap, None
        if reader is not None and reader.is_alive():
            reader.join(timeout=_JOIN_TIMEOUT_S)
        if cap is not None:
            try:
                cap.release()
            except Exception:
                pass
        if reader is not None and reader.is_alive():
            reader.join(timeout=_JOIN_TIMEOUT_S)
        # Drain any queued frame so a later open() starts clean.
        try:
            while True:
                self._frames.get_nowait()
        except queue.Empty:
            pass


# ---------------------------------------------------------------------------
# Factory
# ---------------------------------------------------------------------------
def open_source(
    spec: str,
    *,
    backend: str | None = None,
    width: int = 1920,
    height: int = 1080,
    fps: float = 60.0,
    rotate: int = 0,
    read_timeout_ms: int = _DEFAULT_READ_TIMEOUT_MS,
) -> FrameSource:
    """Build a FrameSource from a CLI spec, or raise ValueError/RuntimeError with a clear reason.

    ``backend`` (auto/dshow/msmf) overrides the spec's backend when not auto.
    Width/height/fps/rotate/timeout apply to live capture devices only.
    """
    parsed = parse_source_spec(spec)
    deg = normalize_rotation(rotate)
    if parsed.kind == "file":
        return FileSource(parsed.path, loop=True, rotate=deg)

    chosen = normalize_backend(backend) if backend not in (None, "", "auto") else parsed.backend
    index: int | None = parsed.index
    device_name = ""
    if parsed.name:
        device_name = parsed.name
        index, chosen = resolve_device_name(parsed.name, chosen)
    assert index is not None
    return UvcSource(
        index=index,
        width=width,
        height=height,
        fps=fps,
        backend=chosen,
        device_name=device_name,
        rotate=deg,
        read_timeout_ms=read_timeout_ms,
    )
