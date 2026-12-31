"""Annotated frame drawing and the PC-side overlay window (Win32 layered, cv2 fallback)."""
from __future__ import annotations

import ctypes
import os
import time
from typing import Any, Sequence

import cv2
import numpy as np

from .calibrate import table_to_image
from .geometry import BALL_R, POCKETS, POCKET_R

# BGR colours.
_COLOR_RAY = (255, 255, 0)        # cyan
_COLOR_GHOST = (255, 255, 255)    # white
_COLOR_OBJECT = (0, 165, 255)     # orange
_COLOR_VALID = (0, 220, 0)        # green
_COLOR_FOUL = (0, 0, 255)         # red
_COLOR_TARGET = (0, 230, 255)     # yellow
_COLOR_CUE = (200, 200, 200)      # light grey
_COLOR_TEXT = (245, 245, 245)
_COLOR_REFUSAL = (80, 170, 255)   # warning orange-red

_LABEL_FONT = cv2.FONT_HERSHEY_SIMPLEX
_LABEL_SCALE = 0.7
_LABEL_THICK = 2
_COORD_LIMIT = 50000.0


def _project(cal: Any, pts: Sequence[Sequence[float]] | np.ndarray) -> np.ndarray | None:
    """Project table-unit points to image px via calibrate.table_to_image; None on failure."""
    if cal is None:
        return None
    arr = np.asarray(pts, dtype=np.float32).reshape(-1, 2)
    if arr.shape[0] == 0:
        return np.zeros((0, 2), dtype=np.float64)
    try:
        img = table_to_image(cal, arr)
    except Exception:
        return None
    img = np.asarray(img, dtype=np.float64).reshape(-1, 2)
    if not np.all(np.isfinite(img)):
        return None
    return img


def _px_points(pts: np.ndarray) -> np.ndarray:
    clipped = np.clip(pts, -_COORD_LIMIT, _COORD_LIMIT)
    return np.round(clipped).astype(np.int32)


def _px(point: Sequence[float]) -> tuple[int, int]:
    x = float(point[0])
    y = float(point[1])
    if not (np.isfinite(x) and np.isfinite(y)):
        return (0, 0)
    x = max(-_COORD_LIMIT, min(_COORD_LIMIT, x))
    y = max(-_COORD_LIMIT, min(_COORD_LIMIT, y))
    return (int(round(x)), int(round(y)))


def _label_text(shot: Any) -> str:
    if shot is None:
        return "no shot"
    kind = getattr(shot, "kind", "none") or "none"
    reason = getattr(shot, "reason", "") or ""
    if reason or kind == "none":
        return f"no shot: {reason or 'no_solution'}"
    target = getattr(shot, "target", 0)
    pocket = getattr(shot, "pocket", "")
    cut = float(getattr(shot, "cut_deg", 0.0))
    score = float(getattr(shot, "score", 0.0))
    power = float(getattr(shot, "power_hint", 0.0))
    return (
        f"{kind}  T{target} -> {pocket}  cut {cut:.1f} deg  "
        f"score {score:.2f}  power {power:.2f}"
    )


def _draw_label(out: np.ndarray, text: str, color: tuple[int, int, int]) -> None:
    h, w = out.shape[:2]
    (tw, th), baseline = cv2.getTextSize(text, _LABEL_FONT, _LABEL_SCALE, _LABEL_THICK)
    x0, y0 = 14, 14
    x1 = min(w, x0 + tw + 20)
    y1 = min(h, y0 + th + baseline + 18)
    if x1 > x0 + 4 and y1 > y0 + 4:
        roi = out[y0:y1, x0:x1]
        dark = np.full_like(roi, 22)
        out[y0:y1, x0:x1] = cv2.addWeighted(dark, 0.72, roi, 0.28, 0.0)
    org = (x0 + 8, y0 + 6 + th)
    cv2.putText(out, text, org, _LABEL_FONT, _LABEL_SCALE, (0, 0, 0), _LABEL_THICK + 3, cv2.LINE_AA)
    cv2.putText(out, text, org, _LABEL_FONT, _LABEL_SCALE, color, _LABEL_THICK, cv2.LINE_AA)


def draw_overlay(
    frame_bgr: np.ndarray,
    cal: Any,
    balls: Sequence[Any],
    shot: Any,
    ray: Sequence[Sequence[float]],
) -> np.ndarray:
    """Return a copy of frame_bgr with aim ray, ghost ball, object path, pocket ring and label."""
    if frame_bgr is None:
        return frame_bgr
    out = np.array(frame_bgr, copy=True)
    if out.ndim == 2:
        out = cv2.cvtColor(out, cv2.COLOR_GRAY2BGR)

    valid_shot = bool(
        shot is not None
        and not getattr(shot, "reason", "")
        and (getattr(shot, "kind", "none") or "none") in ("direct", "bank")
    )

    # 1. Cue aim ray (table polyline -> image polyline), cyan.
    if cal is not None and ray is not None:
        try:
            ray_arr = np.asarray(ray, dtype=np.float64).reshape(-1, 2)
        except Exception:
            ray_arr = np.zeros((0, 2), dtype=np.float64)
        if ray_arr.shape[0] >= 2:
            pts = _project(cal, ray_arr)
            if pts is not None and pts.shape[0] >= 2:
                poly = _px_points(pts).reshape(-1, 1, 2)
                cv2.polylines(out, [poly], False, _COLOR_RAY, 2, cv2.LINE_AA)
        elif ray_arr.shape[0] == 1:
            pts = _project(cal, ray_arr)
            if pts is not None and pts.shape[0] == 1:
                cv2.circle(out, _px(pts[0]), 4, _COLOR_RAY, -1, cv2.LINE_AA)

    if shot is not None and cal is not None:
        # 2. Object path (target -> pocket), orange.
        obj_path = getattr(shot, "object_path", None)
        if obj_path is not None:
            try:
                obj_arr = np.asarray(obj_path, dtype=np.float64).reshape(-1, 2)
            except Exception:
                obj_arr = np.zeros((0, 2), dtype=np.float64)
            if obj_arr.shape[0] >= 2:
                pts = _project(cal, obj_arr)
                if pts is not None and pts.shape[0] >= 2:
                    poly = _px_points(pts).reshape(-1, 1, 2)
                    cv2.polylines(out, [poly], False, _COLOR_OBJECT, 2, cv2.LINE_AA)

        # 3. Ghost ball: centre at shot.ghost, radius = (2*BALL_R) projected to pixels.
        ghost = getattr(shot, "ghost", None)
        if ghost is not None:
            try:
                gx, gy = float(ghost[0]), float(ghost[1])
            except Exception:
                gx = gy = float("nan")
            if np.isfinite(gx) and np.isfinite(gy):
                pts = _project(cal, [(gx, gy), (gx + 2.0 * BALL_R, gy)])
                if pts is not None and pts.shape[0] == 2:
                    center = _px(pts[0])
                    radius = int(round(float(np.hypot(pts[1, 0] - pts[0, 0], pts[1, 1] - pts[0, 1]))))
                    if radius >= 2:
                        cv2.circle(out, center, radius, _COLOR_GHOST, 2, cv2.LINE_AA)
                        cv2.circle(out, center, 3, _COLOR_GHOST, -1, cv2.LINE_AA)

        # 4. Pocket ring: green when the shot is valid, red when refused/foul (e.g. scratch).
        pocket = getattr(shot, "pocket", "") or ""
        if pocket in POCKETS:
            px, py = POCKETS[pocket]
            pts = _project(cal, [(px, py), (px + POCKET_R, py)])
            if pts is not None and pts.shape[0] == 2:
                center = _px(pts[0])
                radius = int(round(float(np.hypot(pts[1, 0] - pts[0, 0], pts[1, 1] - pts[0, 1]))))
                radius = max(radius, 4)
                ring_color = _COLOR_VALID if valid_shot else _COLOR_FOUL
                cv2.circle(out, center, radius, ring_color, 3, cv2.LINE_AA)

    # 5. Highlight cue ball and target ball from the detected list (image-px centres).
    if balls is not None:
        cue_drawn = False
        target_drawn = False
        target_no = int(getattr(shot, "target", 0) or 0) if shot is not None else 0
        for b in balls:
            try:
                bx, by, br = float(b.cx), float(b.cy), float(b.r)
                bno = int(getattr(b, "number", -1))
            except Exception:
                continue
            if not (np.isfinite(bx) and np.isfinite(by) and np.isfinite(br)):
                continue
            if not cue_drawn and bno == 0:
                cv2.circle(out, (int(round(bx)), int(round(by))), int(round(max(br, 1.0) * 1.15)) + 2,
                           _COLOR_CUE, 1, cv2.LINE_AA)
                cue_drawn = True
            if not target_drawn and target_no > 0 and bno == target_no:
                cv2.circle(out, (int(round(bx)), int(round(by))), int(round(max(br, 1.0) * 1.25)) + 3,
                           _COLOR_TARGET, 2, cv2.LINE_AA)
                target_drawn = True

    # 6. Solver label.
    text = _label_text(shot)
    _draw_label(out, text, _COLOR_TEXT if valid_shot else _COLOR_REFUSAL)
    return out


# ---------------------------------------------------------------------------
# Windows Win32 declarations (loaded lazily only on Windows).
# ---------------------------------------------------------------------------
if os.name == "nt":
    from ctypes import wintypes

    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    _LRESULT = ctypes.c_ssize_t
    _WNDPROC = ctypes.WINFUNCTYPE(
        _LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM
    )

    class _WNDCLASSEXW(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.UINT),
            ("style", wintypes.UINT),
            ("lpfnWndProc", _WNDPROC),
            ("cbClsExtra", ctypes.c_int),
            ("cbWndExtra", ctypes.c_int),
            ("hInstance", wintypes.HINSTANCE),
            ("hIcon", wintypes.HICON),
            ("hCursor", wintypes.HANDLE),
            ("hbrBackground", wintypes.HBRUSH),
            ("lpszMenuName", wintypes.LPCWSTR),
            ("lpszClassName", wintypes.LPCWSTR),
            ("hIconSm", wintypes.HICON),
        ]

    class _POINT(ctypes.Structure):
        _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]

    class _SIZE(ctypes.Structure):
        _fields_ = [("cx", wintypes.LONG), ("cy", wintypes.LONG)]

    class _MSG(ctypes.Structure):
        _fields_ = [
            ("hwnd", wintypes.HWND),
            ("message", wintypes.UINT),
            ("wParam", wintypes.WPARAM),
            ("lParam", wintypes.LPARAM),
            ("time", wintypes.DWORD),
            ("pt", _POINT),
        ]

    class _BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [
            ("biSize", wintypes.DWORD),
            ("biWidth", wintypes.LONG),
            ("biHeight", wintypes.LONG),
            ("biPlanes", wintypes.WORD),
            ("biBitCount", wintypes.WORD),
            ("biCompression", wintypes.DWORD),
            ("biSizeImage", wintypes.DWORD),
            ("biXPelsPerMeter", wintypes.LONG),
            ("biYPelsPerMeter", wintypes.LONG),
            ("biClrUsed", wintypes.DWORD),
            ("biClrImportant", wintypes.DWORD),
        ]

    class _BITMAPINFO(ctypes.Structure):
        _fields_ = [
            ("bmiHeader", _BITMAPINFOHEADER),
            ("bmiColors", wintypes.DWORD * 3),
        ]

    class _BLENDFUNCTION(ctypes.Structure):
        _fields_ = [
            ("BlendOp", ctypes.c_ubyte),
            ("BlendFlags", ctypes.c_ubyte),
            ("SourceConstantAlpha", ctypes.c_ubyte),
            ("AlphaFormat", ctypes.c_ubyte),
        ]

    _user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    _user32.DefWindowProcW.restype = _LRESULT
    _user32.RegisterClassExW.argtypes = [ctypes.POINTER(_WNDCLASSEXW)]
    _user32.RegisterClassExW.restype = wintypes.ATOM
    _user32.UnregisterClassW.argtypes = [wintypes.LPCWSTR, wintypes.HINSTANCE]
    _user32.UnregisterClassW.restype = wintypes.BOOL
    _user32.CreateWindowExW.argtypes = [
        wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
        ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
        wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID,
    ]
    _user32.CreateWindowExW.restype = wintypes.HWND
    _user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    _user32.ShowWindow.restype = wintypes.BOOL
    _user32.UpdateWindow.argtypes = [wintypes.HWND]
    _user32.UpdateWindow.restype = wintypes.BOOL
    _user32.DestroyWindow.argtypes = [wintypes.HWND]
    _user32.DestroyWindow.restype = wintypes.BOOL
    _user32.GetSystemMetrics.argtypes = [ctypes.c_int]
    _user32.GetSystemMetrics.restype = ctypes.c_int
    _user32.GetDC.argtypes = [wintypes.HWND]
    _user32.GetDC.restype = wintypes.HDC
    _user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
    _user32.ReleaseDC.restype = ctypes.c_int
    _user32.UpdateLayeredWindow.argtypes = [
        wintypes.HWND, wintypes.HDC, ctypes.POINTER(_POINT), ctypes.POINTER(_SIZE),
        wintypes.HDC, ctypes.POINTER(_POINT), wintypes.DWORD,
        ctypes.POINTER(_BLENDFUNCTION), wintypes.DWORD,
    ]
    _user32.UpdateLayeredWindow.restype = wintypes.BOOL
    _user32.PeekMessageW.argtypes = [
        ctypes.POINTER(_MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT, wintypes.UINT,
    ]
    _user32.PeekMessageW.restype = wintypes.BOOL
    _user32.TranslateMessage.argtypes = [ctypes.POINTER(_MSG)]
    _user32.TranslateMessage.restype = wintypes.BOOL
    _user32.DispatchMessageW.argtypes = [ctypes.POINTER(_MSG)]
    _user32.DispatchMessageW.restype = _LRESULT
    _user32.PostQuitMessage.argtypes = [ctypes.c_int]
    _user32.PostQuitMessage.restype = None
    _kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
    _kernel32.GetModuleHandleW.restype = wintypes.HMODULE
    _user32.SetProcessDPIAware.argtypes = []
    _user32.SetProcessDPIAware.restype = wintypes.BOOL

    _gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
    _gdi32.CreateCompatibleDC.restype = wintypes.HDC
    _gdi32.DeleteDC.argtypes = [wintypes.HDC]
    _gdi32.DeleteDC.restype = wintypes.BOOL
    _gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
    _gdi32.SelectObject.restype = wintypes.HGDIOBJ
    _gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
    _gdi32.DeleteObject.restype = wintypes.BOOL
    _gdi32.CreateDIBSection.argtypes = [
        wintypes.HDC, ctypes.POINTER(_BITMAPINFO), wintypes.UINT,
        ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD,
    ]
    _gdi32.CreateDIBSection.restype = wintypes.HBITMAP

    _WS_POPUP = 0x80000000
    _WS_VISIBLE = 0x10000000
    _WS_EX_LAYERED = 0x00080000
    _WS_EX_TOPMOST = 0x00000008
    _WS_EX_TRANSPARENT = 0x00000020
    _WS_EX_TOOLWINDOW = 0x00000080
    _WS_EX_NOACTIVATE = 0x08000000
    _SW_SHOWNOACTIVATE = 4
    _PM_REMOVE = 0x0001
    _ULW_ALPHA = 0x02
    _AC_SRC_OVER = 0x00
    _AC_SRC_ALPHA = 0x01
    _DIB_RGB_COLORS = 0
    _BI_RGB = 0
    _WM_DESTROY = 0x0002
    _WM_QUIT = 0x0012
    _WM_ERASEBKGND = 0x0014

_DPI_SET = False


def _enable_dpi_awareness() -> None:
    global _DPI_SET
    if _DPI_SET or os.name != "nt":
        return
    _DPI_SET = True
    try:
        shcore = ctypes.WinDLL("shcore")
        shcore.SetProcessDpiAwareness.argtypes = [ctypes.c_int]
        shcore.SetProcessDpiAwareness.restype = ctypes.c_long
        shcore.SetProcessDpiAwareness(2)  # PROCESS_PER_MONITOR_DPI_AWARE
        return
    except Exception:
        pass
    try:
        _user32.SetProcessDPIAware()
    except Exception:
        pass


def _as_bgr(frame_bgr: np.ndarray) -> np.ndarray | None:
    if frame_bgr is None or not hasattr(frame_bgr, "shape") or frame_bgr.size == 0:
        return None
    frame = frame_bgr
    if frame.ndim == 2:
        frame = cv2.cvtColor(frame, cv2.COLOR_GRAY2BGR)
    elif frame.ndim == 3 and frame.shape[2] == 4:
        frame = cv2.cvtColor(frame, cv2.COLOR_BGRA2BGR)
    elif frame.ndim != 3 or frame.shape[2] != 3:
        return None
    return frame


class Overlay:
    """PC-only overlay: click-through topmost Win32 layered window, or cv2.imshow fallback."""

    def __init__(
        self,
        title: str = "Pool Assistant",
        width: int = 1280,
        height: int = 720,
        win32: bool = True,
        x: int | None = None,
        y: int | None = None,
    ) -> None:
        self.title = str(title)
        self.width = max(1, int(width))
        self.height = max(1, int(height))
        self._req_x = None if x is None else int(x)
        self._req_y = None if y is None else int(y)

        self._hwnd: int | None = None
        self._hinst: Any = None
        self._class_name: str = ""
        self._class_registered = False
        self._wndproc: Any = None
        self._wc: Any = None
        self._x = 0
        self._y = 0
        self._win_w = self.width
        self._win_h = self.height

        self._closed = False
        self._fallback = False
        self._fallback_ready = False
        self._shown_once = False

        want_win32 = bool(win32) and os.name == "nt"
        if want_win32:
            _enable_dpi_awareness()
            try:
                self._init_win32()
            except Exception:
                self._cleanup_win32()
                self._hwnd = None
        if self._hwnd is None:
            self._init_fallback()

    # -- properties ---------------------------------------------------------
    @property
    def closed(self) -> bool:
        return self._closed

    @property
    def is_win32(self) -> bool:
        return self._hwnd is not None

    # -- Win32 layered window ----------------------------------------------
    def _init_win32(self) -> None:
        if os.name != "nt":
            raise RuntimeError("Win32 overlay requires Windows")
        hinst = _kernel32.GetModuleHandleW(None)
        if not hinst:
            raise ctypes.WinError(ctypes.get_last_error())
        self._hinst = hinst
        self._class_name = f"TrackAOverlay_{os.getpid()}_{time.monotonic_ns()}"

        def _wnd_proc(hwnd, msg, wparam, lparam):
            try:
                if msg == _WM_DESTROY:
                    _user32.PostQuitMessage(0)
                    return 0
                if msg == _WM_ERASEBKGND:
                    return 1
                return _user32.DefWindowProcW(hwnd, msg, wparam, lparam)
            except Exception:
                return 0

        self._wndproc = _WNDPROC(_wnd_proc)
        wc = _WNDCLASSEXW()
        wc.cbSize = ctypes.sizeof(_WNDCLASSEXW)
        wc.style = 0x0003  # CS_HREDRAW | CS_VREDRAW
        wc.lpfnWndProc = self._wndproc
        wc.cbClsExtra = 0
        wc.cbWndExtra = 0
        wc.hInstance = hinst
        wc.hIcon = None
        wc.hCursor = None
        wc.hbrBackground = None
        wc.lpszMenuName = None
        wc.lpszClassName = self._class_name
        wc.hIconSm = None
        self._wc = wc
        atom = _user32.RegisterClassExW(ctypes.byref(wc))
        if not atom:
            raise ctypes.WinError(ctypes.get_last_error())
        self._class_registered = True

        screen_w = int(_user32.GetSystemMetrics(0))
        screen_h = int(_user32.GetSystemMetrics(1))
        if screen_w <= 0 or screen_h <= 0:
            raise RuntimeError("no display metrics available")
        # Virtual-screen bounds (multi-monitor): SM_XVIRTUALSCREEN..SM_CYVIRTUALSCREEN.
        vx = int(_user32.GetSystemMetrics(76))
        vy = int(_user32.GetSystemMetrics(77))
        vw = int(_user32.GetSystemMetrics(78)) or screen_w
        vh = int(_user32.GetSystemMetrics(79)) or screen_h
        self._win_w = max(1, min(self.width, vw))
        self._win_h = max(1, min(self.height, vh))
        if self._req_x is not None or self._req_y is not None:
            rx = self._req_x if self._req_x is not None else vx + (vw - self._win_w) // 2
            ry = self._req_y if self._req_y is not None else vy + (vh - self._win_h) // 2
            self._x = max(vx, min(int(rx), vx + vw - self._win_w))
            self._y = max(vy, min(int(ry), vy + vh - self._win_h))
        else:
            self._x = max(0, (screen_w - self._win_w) // 2)
            self._y = max(0, (screen_h - self._win_h) // 2)

        ex_style = (
            _WS_EX_LAYERED | _WS_EX_TOPMOST | _WS_EX_TRANSPARENT
            | _WS_EX_TOOLWINDOW | _WS_EX_NOACTIVATE
        )
        style = _WS_POPUP | _WS_VISIBLE
        hwnd = _user32.CreateWindowExW(
            ex_style, self._class_name, self.title, style,
            self._x, self._y, self._win_w, self._win_h,
            None, None, hinst, None,
        )
        if not hwnd:
            raise ctypes.WinError(ctypes.get_last_error())
        self._hwnd = hwnd
        _user32.ShowWindow(hwnd, _SW_SHOWNOACTIVATE)
        _user32.UpdateWindow(hwnd)

    def _cleanup_win32(self) -> None:
        hwnd, self._hwnd = self._hwnd, None
        if hwnd and os.name == "nt":
            try:
                _user32.DestroyWindow(hwnd)
            except Exception:
                pass
        if self._class_registered and self._class_name and os.name == "nt":
            try:
                _user32.UnregisterClassW(self._class_name, self._hinst)
            except Exception:
                pass
        self._class_registered = False
        self._wndproc = None
        self._wc = None

    def _pump(self) -> None:
        msg = _MSG()
        while _user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, _PM_REMOVE):
            if msg.message == _WM_QUIT:
                break
            _user32.TranslateMessage(ctypes.byref(msg))
            _user32.DispatchMessageW(ctypes.byref(msg))

    def _build_bgra(self, frame_bgr: np.ndarray) -> np.ndarray | None:
        frame = _as_bgr(frame_bgr)
        if frame is None:
            return None
        W, H = self._win_w, self._win_h
        fh, fw = frame.shape[:2]
        scale = min(W / float(fw), H / float(fh))
        nw = max(1, min(W, int(round(fw * scale))))
        nh = max(1, min(H, int(round(fh * scale))))
        interp = cv2.INTER_AREA if scale < 1.0 else cv2.INTER_LINEAR
        resized = cv2.resize(frame, (nw, nh), interpolation=interp)
        x0 = (W - nw) // 2
        y0 = (H - nh) // 2
        # BGRA buffer with alpha=0 in the letterbox bars and 255 over the frame.
        # Bars are zero-filled, so the result is already premultiplied.
        bgra = np.zeros((H, W, 4), dtype=np.uint8)
        region = bgra[y0:y0 + nh, x0:x0 + nw]
        region[..., :3] = resized
        region[..., 3] = 255
        return np.ascontiguousarray(bgra)

    def _show_win32(self, frame_bgr: np.ndarray) -> bool:
        bgra = self._build_bgra(frame_bgr)
        if bgra is None or self._hwnd is None:
            return True
        H, W = self._win_h, self._win_w
        screen_dc = _user32.GetDC(None)
        if not screen_dc:
            return False
        mem_dc = None
        hbmp = None
        old_obj = None
        try:
            mem_dc = _gdi32.CreateCompatibleDC(screen_dc)
            if not mem_dc:
                return False
            bmi = _BITMAPINFO()
            bmi.bmiHeader.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
            bmi.bmiHeader.biWidth = W
            bmi.bmiHeader.biHeight = -H  # top-down DIB
            bmi.bmiHeader.biPlanes = 1
            bmi.bmiHeader.biBitCount = 32
            bmi.bmiHeader.biCompression = _BI_RGB
            bits = ctypes.c_void_p()
            hbmp = _gdi32.CreateDIBSection(
                mem_dc, ctypes.byref(bmi), _DIB_RGB_COLORS, ctypes.byref(bits), None, 0
            )
            if not hbmp or not bits.value:
                return False
            ctypes.memmove(bits.value, bgra.ctypes.data, bgra.nbytes)
            old_obj = _gdi32.SelectObject(mem_dc, hbmp)
            pt_dst = _POINT(self._x, self._y)
            pt_src = _POINT(0, 0)
            size = _SIZE(W, H)
            blend = _BLENDFUNCTION(_AC_SRC_OVER, 0, 255, _AC_SRC_ALPHA)
            ok = _user32.UpdateLayeredWindow(
                self._hwnd, screen_dc,
                ctypes.byref(pt_dst), ctypes.byref(size),
                mem_dc, ctypes.byref(pt_src), 0,
                ctypes.byref(blend), _ULW_ALPHA,
            )
            if not ok:
                return False
        finally:
            if mem_dc and old_obj:
                _gdi32.SelectObject(mem_dc, old_obj)
            if hbmp:
                _gdi32.DeleteObject(hbmp)
            if mem_dc:
                _gdi32.DeleteDC(mem_dc)
            _user32.ReleaseDC(None, screen_dc)
        self._pump()
        return True

    # -- cv2 fallback window ------------------------------------------------
    def _init_fallback(self) -> None:
        self._fallback = True
        self._fallback_ready = False
        try:
            cv2.namedWindow(self.title, cv2.WINDOW_NORMAL)
            cv2.resizeWindow(self.title, self.width, self.height)
            self._fallback_ready = True
        except Exception:
            self._fallback_ready = False

    def _letterbox_bgr(self, frame_bgr: np.ndarray) -> np.ndarray | None:
        frame = _as_bgr(frame_bgr)
        if frame is None:
            return None
        W, H = self.width, self.height
        fh, fw = frame.shape[:2]
        scale = min(W / float(fw), H / float(fh))
        nw = max(1, min(W, int(round(fw * scale))))
        nh = max(1, min(H, int(round(fh * scale))))
        interp = cv2.INTER_AREA if scale < 1.0 else cv2.INTER_LINEAR
        resized = cv2.resize(frame, (nw, nh), interpolation=interp)
        canvas = np.zeros((H, W, 3), dtype=np.uint8)
        x0 = (W - nw) // 2
        y0 = (H - nh) // 2
        canvas[y0:y0 + nh, x0:x0 + nw] = resized
        return canvas

    def _show_fallback(self, frame_bgr: np.ndarray) -> None:
        if not self._fallback_ready:
            return
        canvas = self._letterbox_bgr(frame_bgr)
        if canvas is None:
            return
        try:
            cv2.imshow(self.title, canvas)
            key = cv2.waitKey(1) & 0xFF
        except Exception:
            self._fallback_ready = False
            return
        if key in (27, ord("q"), ord("Q")):
            self.close()
            return
        if self._shown_once:
            try:
                if cv2.getWindowProperty(self.title, cv2.WND_PROP_VISIBLE) < 1:
                    self.close()
                    return
            except Exception:
                pass
        self._shown_once = True

    # -- public API ---------------------------------------------------------
    def show(self, frame_bgr: np.ndarray) -> None:
        if self._closed:
            return
        if self._hwnd is not None:
            ok = False
            try:
                ok = self._show_win32(frame_bgr)
            except Exception:
                ok = False
            if ok:
                return
            # Blit failed: degrade to the cv2 window once.
            self._cleanup_win32()
            self._init_fallback()
        if self._fallback:
            self._show_fallback(frame_bgr)

    def close(self) -> None:
        self._cleanup_win32()
        if self._fallback_ready:
            try:
                cv2.destroyWindow(self.title)
            except Exception:
                pass
            try:
                cv2.waitKey(1)
            except Exception:
                pass
            self._fallback_ready = False
        self._closed = True

    def __enter__(self) -> "Overlay":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()
