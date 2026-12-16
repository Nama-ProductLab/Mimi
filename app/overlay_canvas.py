"""overlay_canvas.py -- Full-screen click-through per-pixel-alpha Win32 overlay.

Renders:
- Mimi's luminous floating white/silver/blue Orb acting as her screen cursor
- Highlight boxes around target UI controls (amber halo when waiting for confirmation)
- Drawn arrows/lines & typed text callouts over any application
100% click-through (WS_EX_TRANSPARENT | WS_EX_NOACTIVATE) via UpdateLayeredWindow.
"""
from __future__ import annotations

import ctypes
from ctypes import wintypes
import math
import os
import pathlib
import threading
import time
import traceback
from typing import Any

from PIL import Image, ImageDraw, ImageFilter, ImageFont

try:  # true pixel coordinates (matches UI Automation + SetCursorPos), crisp on high-DPI screens
    ctypes.windll.user32.SetProcessDPIAware()
except Exception:
    pass

user32 = ctypes.windll.user32
gdi32 = ctypes.windll.gdi32
kernel32 = ctypes.windll.kernel32
user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.DefWindowProcW.restype = ctypes.c_longlong


def _ensure_gdi_types() -> None:
    """Pin 64-bit signatures for every GDI call this module makes, every time.

    Without this, ctypes falls back to 32-bit ints and a large HDC/HWND handle
    raises ``OverflowError: int too long to convert`` (the 08:51 crash in
    logs/desktop.log), killing the overlay thread. Setting types is cheap and
    idempotent, so we never rely on a one-time init flag surviving.
    """
    vp, ui, lp = ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p
    user32.GetDC.restype, user32.GetDC.argtypes = vp, [vp]
    user32.ReleaseDC.restype, user32.ReleaseDC.argtypes = ctypes.c_int, [vp, vp]
    user32.CreateWindowExW.restype = vp
    user32.UpdateLayeredWindow.restype = ctypes.c_bool
    user32.UpdateLayeredWindow.argtypes = [vp, vp, ctypes.POINTER(POINT), ctypes.POINTER(SIZE), vp, ctypes.POINTER(POINT), ctypes.c_uint32, lp, ctypes.c_uint32]
    gdi32.CreateCompatibleDC.restype, gdi32.CreateCompatibleDC.argtypes = vp, [vp]
    gdi32.CreateDIBSection.restype = vp
    gdi32.CreateDIBSection.argtypes = [vp, lp, ui, ctypes.POINTER(vp), vp, ui]
    gdi32.SelectObject.restype, gdi32.SelectObject.argtypes = vp, [vp, vp]
    gdi32.DeleteObject.restype, gdi32.DeleteObject.argtypes = ctypes.c_bool, [vp]
    gdi32.DeleteDC.restype, gdi32.DeleteDC.argtypes = ctypes.c_bool, [vp]


def _log_overlay_error(where: str, exc: BaseException) -> None:
    try:
        root = pathlib.Path(os.getenv("MIMI_ROOT") or os.getenv("ALEX_ROOT") or r"D:\Mimi")
        log_dir = root / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        with open(log_dir / "overlay-errors.log", "a", encoding="utf-8") as fh:
            fh.write(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {where}: {type(exc).__name__}: {exc}\n")
            fh.write("".join(traceback.format_exception(type(exc), exc, exc.__traceback__)[-4:]) + "\n")
    except Exception:
        pass

WS_POPUP = 0x80000000
WS_EX_LAYERED = 0x00080000
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOPMOST = 0x00000008
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000
ULW_ALPHA = 0x00000002
SW_SHOWNOACTIVATE = 4
SW_HIDE = 0
DIB_RGB_COLORS = 0


class POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


class SIZE(ctypes.Structure):
    _fields_ = [("cx", ctypes.c_long), ("cy", ctypes.c_long)]


class BLENDFUNCTION(ctypes.Structure):
    _fields_ = [
        ("BlendOp", ctypes.c_byte),
        ("BlendFlags", ctypes.c_byte),
        ("SourceConstantAlpha", ctypes.c_byte),
        ("AlphaFormat", ctypes.c_byte),
    ]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", ctypes.c_long),
        ("biHeight", ctypes.c_long),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", ctypes.c_long),
        ("biYPelsPerMeter", ctypes.c_long),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


class WNDCLASSEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.UINT),
        ("style", wintypes.UINT),
        ("lpfnWndProc", ctypes.WINFUNCTYPE(ctypes.c_longlong, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)),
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


_FD = r"C:\Windows\Fonts"
_FONT_FILES = {
    "r": ("segoeui.ttf",), "b": ("segoeuib.ttf", "seguisb.ttf"), "i": ("segoeuii.ttf",),
    "bi": ("segoeuiz.ttf", "segoeuib.ttf"), "c": ("consola.ttf", "cour.ttf"),
}
_FONT_CACHE: dict[tuple[str, int], Any] = {}


def _font(style: str, size: int):
    key = (style, size)
    if key not in _FONT_CACHE:
        f = None
        for name in _FONT_FILES.get(style, ()) + ("segoeui.ttf", "arial.ttf"):
            try:
                f = ImageFont.truetype(_FD + "\\" + name, size)
                break
            except Exception:
                continue
        _FONT_CACHE[key] = f or ImageFont.load_default()
    return _FONT_CACHE[key]


def _load_font(size: int = 14, semibold: bool = False):
    return _font("b" if semibold else "r", size)


# Distinct, friendly colours. Semantic names map to meaning; the rest cycle so every item looks different.
PALETTE = [
    (37, 99, 235), (124, 58, 237), (13, 148, 136), (234, 88, 12), (219, 39, 119), (22, 163, 74), (2, 132, 199),
]
NAMED = {
    "blue": (37, 99, 235), "violet": (124, 58, 237), "purple": (124, 58, 237), "teal": (13, 148, 136),
    "orange": (234, 88, 12), "pink": (219, 39, 119), "green": (22, 163, 74), "success": (22, 163, 74),
    "red": (220, 38, 38), "error": (220, 38, 38), "danger": (220, 38, 38), "amber": (245, 158, 11),
    "warn": (245, 158, 11), "warning": (245, 158, 11), "sky": (2, 132, 199), "info": (37, 99, 235),
}
_RICH = None


def _parse_rich(text: str) -> list[list[tuple[str, str]]]:
    """Tiny markdown: ***bold italic***, **bold**, *italic*, `code`. Returns lines of (style, text) runs."""
    import re

    global _RICH
    if _RICH is None:
        _RICH = re.compile(r"(\*\*\*.+?\*\*\*|\*\*.+?\*\*|__.+?__|\*.+?\*|_[^_\s][^_]*?_|`.+?`)")
    lines: list[list[tuple[str, str]]] = []
    for raw in str(text).split("\n"):
        runs: list[tuple[str, str]] = []
        for part in _RICH.split(raw):
            if not part:
                continue
            if part.startswith("***") and part.endswith("***") and len(part) > 6:
                runs.append(("bi", part[3:-3]))
            elif (part.startswith("**") and part.endswith("**") and len(part) > 4) or (part.startswith("__") and part.endswith("__") and len(part) > 4):
                runs.append(("b", part[2:-2]))
            elif part.startswith("`") and part.endswith("`") and len(part) > 2:
                runs.append(("c", part[1:-1]))
            elif (part.startswith("*") and part.endswith("*") and len(part) > 2) or (part.startswith("_") and part.endswith("_") and len(part) > 2):
                runs.append(("i", part[1:-1]))
            else:
                runs.append(("r", part))
        lines.append(runs)
    return lines


def _lerp(a, b, t):
    return tuple(int(a[i] * (1 - t) + b[i] * t) for i in range(3))


# --- Astryx motion tokens (core defaults, @astryxdesign/core Foundations > Motion) ---
# Durations: fast 175ms, fast-max 230ms, medium 410ms, slow 975ms, exit = fast.
# Easings: entrance/move cubic-bezier(0.24, 1, 0.4, 1) (decelerate, no overshoot);
# exit cubic-bezier(0.3, 0, 0.6, 0.6) (accelerate away from rest).
def _bezier(x1: float, y1: float, x2: float, y2: float):
    def _b(u: float, a: float, b: float) -> float:
        v = 1.0 - u
        return 3 * v * v * u * a + 3 * v * u * u * b + u * u * u

    def ease(t: float) -> float:
        t = max(0.0, min(1.0, t))
        if t in (0.0, 1.0):
            return t
        u = t
        for _ in range(8):  # Newton solve Bx(u) = t
            x = _b(u, x1, x2) - t
            d = 3 * (1 - u) * (1 - u) * x1 + 6 * (1 - u) * u * (x2 - x1) + 3 * u * u * (1 - x2)
            if abs(d) < 1e-9:
                break
            u -= x / d
            u = max(0.0, min(1.0, u))
        return max(0.0, min(1.0, _b(u, y1, y2)))

    return ease


EASE_STANDARD = _bezier(0.24, 1.0, 0.4, 1.0)  # --ease-entrance / --ease-move (standard character)
EASE_EXIT = _bezier(0.3, 0.0, 0.6, 0.6)       # --ease-exit
DUR_FAST = 0.175
DUR_FAST_MAX = 0.230
DUR_MEDIUM = 0.410
DUR_EXIT = 0.175
DUR_SLOW = 0.975


class ScreenOverlay:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._hwnd: int | None = None
        self._sw = user32.GetSystemMetrics(0) or 1920
        self._sh = user32.GetSystemMetrics(1) or 1080
        # Orb default size adapts to the logical screen (physical size is DPI-aware here).
        try:
            _dpi = user32.GetDpiForSystem() or 96
        except Exception:
            _dpi = 96
        _logical_min = min(self._sw, self._sh) / max(1.0, _dpi / 96.0)
        self._orb_scale = max(0.5, min(1.0, _logical_min / 1080.0))
        self._orb: dict[str, Any] | None = None
        self._items: list[dict[str, Any]] = []
        self._dirty = False
        self._running = False
        self._font_sm = _font("r", 12)
        self._accent_rgb = (37, 99, 235)
        self._color_i = 0
        self._fa = 1.0  # per-item fade factor used by the paint helpers
        self._luma_cache: dict[tuple[int, int], tuple[float, float]] = {}

    def set_accent(self, hex_color: str) -> None:
        h = hex_color.lstrip("#")
        if len(h) == 6:
            self._accent_rgb = (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))
            self._dirty = True

    def start(self) -> None:
        if self._running:
            return
        self._running = True
        threading.Thread(target=self._win_thread, daemon=True).start()

    # ------------------------------------------------------------ colour logic
    def _bg_luma(self, x: int, y: int) -> float:
        # Cached per 64px cell for 1s: screenshotting per item made the cursor stutter.
        key = (int(x) // 64, int(y) // 64)
        now = time.time()
        hit = self._luma_cache.get(key)
        if hit and now - hit[0] < 1.0:
            return hit[1]
        try:
            from PIL import ImageGrab

            x0, y0 = max(0, int(x) - 14), max(0, int(y) - 14)
            im = ImageGrab.grab(bbox=(x0, y0, min(self._sw, x0 + 28), min(self._sh, y0 + 28))).convert("L").resize((1, 1))
            luma = im.getpixel((0, 0)) / 255.0
        except Exception:
            luma = 0.6
        if len(self._luma_cache) > 512:
            self._luma_cache.clear()
        self._luma_cache[key] = (now, luma)
        return luma

    def _pick(self, color: Any, x: int, y: int, warn: bool = False) -> tuple[int, int, int]:
        """Explicit colour (name or #hex) wins; warnings are amber; otherwise cycle the palette.
        The result is tuned to the pixels underneath: lighter on dark apps, deeper on light apps."""
        col = None
        if isinstance(color, str) and color:
            c = color.strip().lower()
            if c in NAMED:
                col = NAMED[c]
            elif c.startswith("#") and len(c) == 7:
                try:
                    col = (int(c[1:3], 16), int(c[3:5], 16), int(c[5:7], 16))
                except ValueError:
                    col = None
        if col is None and warn:
            col = NAMED["amber"]
        if col is None:
            col = PALETTE[self._color_i % len(PALETTE)]
            self._color_i += 1
        luma = self._bg_luma(x, y)
        if luma < 0.38:
            col = _lerp(col, (255, 255, 255), 0.22)
        elif luma > 0.75:
            col = _lerp(col, (0, 0, 0), 0.12)
        return col

    # ------------------------------------------------------------ orb (spring-driven, never pops)
    def show_orb(self, x: int, y: int, state: str = "acting", label: str = "") -> None:
        with self._lock:
            if self._orb is None:
                self._orb = {"x": self._sw / 2, "y": 38.0, "vx": 0.0, "vy": 0.0, "alpha": 0.0, "ta": 1.0, "hiding": False}
            self._orb.update({"tx": float(x), "ty": float(y), "state": state, "label": label, "ta": 1.0, "hiding": False})
            self._dirty = True

    def hide_orb(self) -> None:
        with self._lock:
            if self._orb:
                self._orb.update({"tx": self._sw / 2, "ty": 38.0, "ta": 0.0, "hiding": True, "label": ""})
            self._dirty = True

    def glide_orb(self, x: int, y: int, state: str = "acting", label: str = "", duration: float | None = None) -> None:
        self.show_orb(x, y, state=state, label=label)
        end = time.time() + 2.4
        while time.time() < end:
            with self._lock:
                o = self._orb
                done = (not o) or (math.hypot(o["x"] - x, o["y"] - y) < 3.0 and math.hypot(o["vx"], o["vy"]) < 70)
            if done:
                break
            time.sleep(0.015)

    def pulse(self, x: int, y: int) -> None:
        with self._lock:
            now = time.time()
            self._items.append({"kind": "ripple", "x": int(x), "y": int(y), "born": now, "expires": now + DUR_MEDIUM + 0.04, "color": self._accent_rgb})
            self._dirty = True

    def _step_orb(self, dt: float) -> None:
        o = self._orb
        if not o:
            return
        # Stiff, near-critical spring (Astryx: frequent motion must never lag
        # behind the user; character 'standard' = decisive, no overshoot).
        k = 430.0
        c = 2 * 0.92 * math.sqrt(k)
        o["vx"] += (k * (o["tx"] - o["x"]) - c * o["vx"]) * dt
        o["vy"] += (k * (o["ty"] - o["y"]) - c * o["vy"]) * dt
        speed = math.hypot(o["vx"], o["vy"])
        if speed > 2800.0:  # clamp slingshot across long glides
            o["vx"] *= 2800.0 / speed
            o["vy"] *= 2800.0 / speed
        o["x"] += o["vx"] * dt
        o["y"] += o["vy"] * dt
        o["alpha"] += (o["ta"] - o["alpha"]) * min(1.0, dt * 9.0)
        if o.get("hiding") and o["alpha"] < 0.03:
            self._orb = None

    # ------------------------------------------------------------ items
    def _add(self, item: dict[str, Any], ttl: float) -> None:
        now = time.time()
        item.update({"born": now, "expires": now + ttl})
        with self._lock:
            self._items.append(item)
            self._dirty = True

    def add_highlight(self, x: int, y: int, w: int, h: int, label: str = "", warn: bool = False, ttl: float = 6.0, color: str | None = None) -> None:
        col = self._pick(color, x + w // 2, y + h // 2, warn)
        self._add({"kind": "rect", "x": int(x), "y": int(y), "w": max(16, int(w)), "h": max(16, int(h)), "label": label, "color": col}, ttl)

    def add_arrow(self, x1: int, y1: int, x2: int, y2: int, label: str = "", ttl: float = 6.0, color: str | None = None) -> None:
        col = self._pick(color, (x1 + x2) // 2, (y1 + y2) // 2)
        self._add({"kind": "arrow", "x1": int(x1), "y1": int(y1), "x2": int(x2), "y2": int(y2), "label": label, "color": col}, ttl)

    def add_text(self, x: int, y: int, text: str, ttl: float = 6.0, color: str | None = None) -> None:
        col = self._pick(color, x, y)
        self._add({"kind": "text", "x": int(x), "y": int(y), "text": text, "color": col}, ttl)

    def add_circle(self, cx: int, cy: int, r: int = 36, label: str = "", ttl: float = 8.0, color: str | None = None) -> None:
        col = self._pick(color, cx, cy)
        self._add({"kind": "circle", "cx": int(cx), "cy": int(cy), "r": max(12, int(r)), "label": label, "color": col}, ttl)

    def add_stroke(self, points: list[list[int] | tuple[int, int]], label: str = "", width: int = 4, ttl: float = 10.0, color: str | None = None) -> None:
        pts = [(int(p[0]), int(p[1])) for p in points if len(p) >= 2]
        if len(pts) < 2:
            return
        col = self._pick(color, pts[0][0], pts[0][1])
        self._add({"kind": "stroke", "points": pts, "label": label, "width": max(2, int(width)), "color": col}, ttl)

    def add_step(self, x: int, y: int, num: int, label: str = "", ttl: float = 10.0, color: str | None = None) -> None:
        col = self._pick(color, x, y)
        self._add({"kind": "step", "x": int(x), "y": int(y), "num": int(num), "label": label, "color": col}, ttl)

    def clear(self) -> None:
        with self._lock:
            now = time.time()
            for it in self._items:
                it["expires"] = min(it["expires"], now + 0.35)  # fade out, don't vanish
            if self._orb:
                self._orb.update({"tx": self._sw / 2, "ty": 38.0, "ta": 0.0, "hiding": True, "label": ""})
            self._dirty = True

    # ------------------------------------------------------------ window thread
    def _win_thread(self) -> None:
        @ctypes.WINFUNCTYPE(ctypes.c_longlong, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
        def wnd_proc(hwnd, msg, wparam, lparam):
            return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

        self._wnd_proc_ref = wnd_proc
        hinst = kernel32.GetModuleHandleW(None)
        cls_name = "MimiTransparentOverlay"
        wc = WNDCLASSEXW()
        wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
        wc.lpfnWndProc = wnd_proc
        wc.hInstance = hinst
        wc.lpszClassName = cls_name
        user32.RegisterClassExW(ctypes.byref(wc))

        _ensure_gdi_types()
        ex = WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE
        self._hwnd = user32.CreateWindowExW(ex, cls_name, "MimiOverlay", WS_POPUP, 0, 0, self._sw, self._sh, 0, 0, hinst, 0)
        msg = wintypes.MSG()
        last = time.time()
        shown = False

        while self._running:
            while user32.PeekMessageW(ctypes.byref(msg), 0, 0, 0, 1):
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))

            now = time.time()
            dt = min(0.05, now - last)
            last = now
            with self._lock:
                self._items = [it for it in self._items if it["expires"] > now]
                self._step_orb(dt)
                active = bool(self._orb or self._items)
                orb_snap = dict(self._orb) if self._orb else None
                items_snap = list(self._items)
                self._dirty = False

            if active:
                # Idle skip: a settled orb over static items never changes pixels,
                # so do not repaint it. This frees the CPU for whisper and chat.
                _busy = orb_snap and orb_snap.get("state") in ("acting", "thinking", "confirm")
                _animating = any((now - it.get("born", now)) < DUR_FAST_MAX + 0.01 or (it["expires"] - now) < DUR_EXIT + 0.02 or it["kind"] == "ripple" for it in items_snap)
                _orb_settled = (
                    orb_snap
                    and math.hypot(orb_snap.get("vx", 0), orb_snap.get("vy", 0)) < 2.0
                    and abs(orb_snap.get("alpha", 1.0) - orb_snap.get("ta", 1.0)) < 0.01
                )
                _sig = (
                    (round(orb_snap["x"]), round(orb_snap["y"]), orb_snap.get("state"), orb_snap.get("label"))
                    if orb_snap else None,
                    tuple(id(it) for it in items_snap),
                )
                if _orb_settled and not _busy and not _animating and getattr(self, "_frame_sig", None) == _sig and shown:
                    time.sleep(0.03)
                    continue
                self._frame_sig = _sig
                try:
                    self._render_frame(orb_snap, items_snap, now)
                except Exception as exc:  # never let one bad frame kill the cursor thread
                    _log_overlay_error("render_frame", exc)
                if not shown:
                    user32.ShowWindow(self._hwnd, SW_SHOWNOACTIVATE)
                    shown = True
                time.sleep(0.012)
            else:
                if shown:
                    user32.ShowWindow(self._hwnd, SW_HIDE)
                    shown = False
                time.sleep(0.03)

    # ------------------------------------------------------------ painting helpers
    def _paste(self, img: Image.Image, patch: Image.Image, ox: int, oy: int) -> None:
        w, h = patch.size
        x0, y0 = max(0, -ox), max(0, -oy)
        x1, y1 = min(w, self._sw - ox), min(h, self._sh - oy)
        if x1 <= x0 or y1 <= y0:
            return
        part = patch.crop((x0, y0, x1, y1))
        if self._fa < 0.999:
            r, g, b, a = part.split()
            part = Image.merge("RGBA", (r, g, b, a.point(lambda v, f=self._fa: int(v * f))))
        img.alpha_composite(part, (ox + x0, oy + y0))

    def _aa(self, img: Image.Image, ox: int, oy: int, w: int, h: int, fn, ss: int = 3, blur: float = 0.0) -> None:
        w, h = max(2, int(w)), max(2, int(h))
        patch = Image.new("RGBA", (w * ss, h * ss), (0, 0, 0, 0))
        fn(ImageDraw.Draw(patch), ss)
        patch = patch.resize((w, h), Image.LANCZOS)
        if blur:
            patch = patch.filter(ImageFilter.GaussianBlur(blur))
        self._paste(img, patch, int(ox), int(oy))

    def _layout_rich(self, text: str, max_w: int = 380):
        """Word-wrap rich text. Returns (lines of [(style, word, width)], text_w, line_h)."""
        size = 14  # Astryx --font-size-base
        lines = []
        for runs in _parse_rich(text[:400]):
            cur: list[tuple[str, str, int]] = []
            cw = 0
            for style, chunk in runs:
                for word in chunk.replace("\t", " ").split(" "):
                    if word == "":
                        continue
                    f = _font(style, size)
                    ww = int(f.getlength(word + " "))
                    if cur and cw + ww > max_w:
                        lines.append(cur)
                        cur, cw = [], 0
                    cur.append((style, word, ww))
                    cw += ww
            lines.append(cur)
        tw = max([sum(w for _, _, w in ln) for ln in lines] + [20])
        return lines, tw, 21

    def _draw_pill(self, img: Image.Image, x: int, y: int, text: str, accent: tuple[int, int, int], flip_left_of: int | None = None) -> None:
        lines, tw, lh = self._layout_rich(str(text))
        pw, ph = tw + 44, max(34, len(lines) * lh + 12)
        px = x
        if px + pw > self._sw - 8:
            px = (flip_left_of - pw - 10) if flip_left_of is not None else self._sw - pw - 8
        px = max(8, px)
        py = max(8, min(self._sh - ph - 8, y))
        pad = 14
        # Astryx --radius-full for one-line pills, --radius-container (12px) multi-line.
        pill_rad = (ph // 2) if len(lines) <= 1 else 12
        patch = Image.new("RGBA", (pw + 2 * pad, ph + 2 * pad + 6), (0, 0, 0, 0))
        # Astryx --shadow-med: two soft layers, 1px 2px + 2px 12px at ~10% black (over dark apps, a touch stronger).
        for dy, blur, alpha in ((3, 6, 34), (1, 2, 26)):
            sh = Image.new("RGBA", patch.size, (0, 0, 0, 0))
            ImageDraw.Draw(sh).rounded_rectangle((pad, pad + dy, pad + pw, pad + dy + ph), radius=pill_rad, fill=(15, 23, 42, alpha))
            patch.alpha_composite(sh.filter(ImageFilter.GaussianBlur(blur)))
        ss = 3
        body = Image.new("RGBA", (pw * ss, ph * ss), (0, 0, 0, 0))
        bd = ImageDraw.Draw(body)
        rad = pill_rad * ss
        # --border-width 1px in neutral --color-border. No accent bar: the card
        # stays a clean white surface; colour lives in the shape it describes.
        bd.rounded_rectangle((0, 0, pw * ss - 1, ph * ss - 1), radius=rad, fill=(255, 255, 255, 248), outline=(15, 23, 42, 46), width=ss)
        patch.alpha_composite(body.resize((pw, ph), Image.LANCZOS), (pad, pad))
        td = ImageDraw.Draw(patch)
        ty = pad + 6
        for ln in lines:
            tx = pad + 18
            for style, word, ww in ln:
                color = (*_lerp(accent, (15, 23, 42), 0.35), 255) if style == "b" or style == "bi" else ((60, 72, 96, 255) if style == "i" else ((15, 23, 42, 255)))
                if style == "c":
                    cw = int(_font("c", 13).getlength(word)) + 8
                    td.rounded_rectangle((tx - 3, ty + 1, tx + cw - 3, ty + lh - 3), radius=4, fill=(*_lerp(accent, (255, 255, 255), 0.85), 255))
                    td.text((tx + 1, ty + 1), word, font=_font("c", 13), fill=(*_lerp(accent, (15, 23, 42), 0.4), 255))
                    tx += cw + 4
                else:
                    td.text((tx, ty), word, font=_font(style, 14), fill=color)
                    tx += ww
            ty += lh
        self._paste(img, patch, px - pad, py - pad)

    def _orb_sprite(self, col: tuple[int, int, int], S: int, osc: float):
        """Pre-rendered halo and sphere sprites, cached per color and size.

        Rendering these from scratch every frame cost about 40ms. Now they are
        drawn once (supersampled, then downscaled) and pasted per frame.
        """
        cache = getattr(self, "_sprite_cache", None)
        if cache is None:
            cache = self._sprite_cache = {}
        key = (col, S)
        if key in cache:
            return cache[key]
        ss = 2
        big = S * ss
        c = big // 2
        halo_big = Image.new("RGBA", (big, big), (0, 0, 0, 0))
        hd = ImageDraw.Draw(halo_big)
        for k in range(10, 0, -1):
            rr = int((20 + k * 3.0) * osc * ss)
            hd.ellipse((c - rr, c - rr, c + rr, c + rr), fill=(*col, int(4 + (10 - k) * 2.6)))
        halo = halo_big.filter(ImageFilter.GaussianBlur(5 * ss // 2)).resize((S, S), Image.LANCZOS)

        sphere_big = Image.new("RGBA", (big, big), (0, 0, 0, 0))
        sd = ImageDraw.Draw(sphere_big)
        R = max(6 * ss, int(19 * osc * ss))
        sd.ellipse((c - R, c - R, c + R, c + R), fill=(*[int(v * 0.62) for v in col], 255))
        steps = 16
        for i in range(steps):
            t = i / steps
            rr = int(R * (1 - t * 0.9))
            cx2 = c - int(t * 7 * ss)
            cy2 = c - int(t * 8 * ss)
            mix = t ** 1.5
            cc = tuple(int(col[j] * (1 - mix) + 255 * mix) for j in range(3))
            sd.ellipse((cx2 - rr, cy2 - rr, cx2 + rr, cy2 + rr), fill=(*cc, 255))
        sd.ellipse((c - R, c - R, c + R, c + R), outline=(255, 255, 255, 235), width=int(2 * ss))
        sd.ellipse((c - int(9 * osc * ss), c - int(13 * osc * ss), c - int(3 * osc * ss), c - int(8 * osc * ss)), fill=(255, 255, 255, 200))
        sphere = sphere_big.resize((S, S), Image.LANCZOS)

        if len(cache) > 6:
            cache.clear()
        cache[key] = (halo, sphere)
        return halo, sphere

    def _render_frame(self, orb: dict[str, Any] | None, items: list[dict[str, Any]], now: float) -> None:
        # Static annotations stay calm and steady (Astryx: continuous loops are
        # for busy indicators only). Only the orb pulses, and only while busy.
        breathe = 0.65
        regular = [it for it in items if it["kind"] != "ripple"]
        ripples = [it for it in items if it["kind"] == "ripple"]
        animating = any((now - it.get("born", now)) < DUR_FAST_MAX + 0.01 or (it["expires"] - now) < DUR_EXIT + 0.02 for it in regular)
        sig = tuple(id(it) for it in regular)
        cache = getattr(self, "_base_cache", None)
        if not animating and cache and cache[0] == sig:
            img = cache[1].copy()
            todo = ripples
        else:
            img = Image.new("RGBA", (self._sw, self._sh), (0, 0, 0, 0))
            todo = regular + ripples
        snap_done = bool(not animating and cache and cache[0] == sig)

        for it in todo:
            kind = it["kind"]
            if kind == "ripple" and not snap_done:
                if not animating:
                    self._base_cache = (sig, img.copy())
                snap_done = True
            A = tuple(it.get("color") or self._accent_rgb)
            born, exp = it.get("born", now), it["expires"]
            # Astryx timing: entrance --duration-fast-max on --ease-entrance,
            # exit --duration-exit on --ease-exit (accelerates away, matched direction).
            ease = EASE_STANDARD((now - born) / DUR_FAST_MAX)
            draw_ease = EASE_STANDARD((now - born) / DUR_MEDIUM)  # spatial draw-on: --duration-medium, --ease-move
            remaining = exp - now
            fout = 1.0 if remaining >= DUR_EXIT else 1.0 - EASE_EXIT(1.0 - remaining / DUR_EXIT)
            self._fa = max(0.0, min(1.0, ease * fout))
            if self._fa <= 0.01:
                continue
            pop = 0.94 + 0.06 * ease  # decisive settle, no overshoot (standard character)
            if kind == "rect":
                x, y, w, h = it["x"], it["y"], it["w"], it["h"]
                m = 14
                def f(d, ss, w=w, h=h):
                    d.rounded_rectangle((m * ss, m * ss, (m + w) * ss, (m + h) * ss), radius=12 * ss, outline=(*A, int(60 + 60 * breathe)), width=7 * ss)
                self._aa(img, x - m, y - m, w + 2 * m, h + 2 * m, f, ss=2, blur=5)
                def g(d, ss, w=w, h=h):
                    d.rounded_rectangle((m * ss, m * ss, (m + w) * ss, (m + h) * ss), radius=12 * ss, fill=(*A, 16), outline=(*A, 240), width=int(2.5 * ss))
                    d.rounded_rectangle(((m - 4) * ss, (m - 4) * ss, (m + w + 4) * ss, (m + h + 4) * ss), radius=16 * ss, outline=(*A, 70), width=ss)  # hairline outer ring, concentric (+4px)
                self._aa(img, x - m, y - m, w + 2 * m, h + 2 * m, g)
                if it.get("label"):
                    self._draw_pill(img, x, y - 60, it["label"], A)
            elif kind == "circle":
                cx, cy, r = it["cx"], it["cy"], int(it["r"] * (0.7 + 0.3 * ease))
                size = 2 * r + 40
                def f(d, ss, r=r, size=size):
                    c = size * ss // 2
                    d.ellipse((c - r * ss, c - r * ss, c + r * ss, c + r * ss), outline=(*A, int(55 + 55 * breathe)), width=8 * ss)
                self._aa(img, cx - size // 2, cy - size // 2, size, size, f, ss=2, blur=5)
                def g(d, ss, r=r, size=size):
                    c = size * ss // 2
                    d.ellipse((c - r * ss, c - r * ss, c + r * ss, c + r * ss), fill=(*A, 9), outline=(*A, 242), width=int(3 * ss))
                    d.ellipse((c - (r - 7) * ss, c - (r - 7) * ss, c + (r - 7) * ss, c + (r - 7) * ss), outline=(*A, 95), width=ss)  # inner hairline
                self._aa(img, cx - size // 2, cy - size // 2, size, size, g)
                if it.get("label"):
                    self._draw_pill(img, cx + r + 14, cy - 17, it["label"], A, flip_left_of=cx - r)
            elif kind in ("arrow", "stroke"):
                pts = [(it["x1"], it["y1"]), (it["x2"], it["y2"])] if kind == "arrow" else it["points"]
                if kind == "arrow":  # draw-on animation (--ease-move over --duration-medium)
                    (x1, y1), (x2, y2) = pts
                    pts = [(x1, y1), (x1 + (x2 - x1) * draw_ease, y1 + (y2 - y1) * draw_ease)]
                else:
                    n = max(2, int(len(pts) * draw_ease))
                    pts = pts[:n]
                xs, ys = [p[0] for p in pts], [p[1] for p in pts]
                pad = 24
                bx, by = int(min(xs)) - pad, int(min(ys)) - pad
                bw, bh = int(max(xs) - min(xs)) + 2 * pad, int(max(ys) - min(ys)) + 2 * pad
                width = 4 if kind == "arrow" else it.get("width", 4)
                def _stroke(d, ss, alpha, wdt):
                    loc = [((px - bx) * ss, (py - by) * ss) for px, py in pts]
                    d.line(loc, fill=(*A, alpha), width=int(wdt * ss), joint="curve")
                    for px, py in (loc[0], loc[-1]):
                        rr = wdt * ss / 2
                        d.ellipse((px - rr, py - rr, px + rr, py + rr), fill=(*A, alpha))
                    if kind == "arrow" and len(loc) >= 2:
                        (x1, y1), (x2, y2) = loc[0], loc[-1]
                        ang = math.atan2(y2 - y1, x2 - x1)
                        L = 20 * ss
                        d.polygon([(x2, y2), (x2 - L * math.cos(ang - 0.45), y2 - L * math.sin(ang - 0.45)), (x2 - L * math.cos(ang + 0.45), y2 - L * math.sin(ang + 0.45))], fill=(*A, min(255, alpha + 10)))

                def f_glow(d, ss):
                    _stroke(d, ss, int(65 + 45 * breathe), width + 5)

                self._aa(img, bx, by, bw, bh, f_glow, ss=2, blur=5)

                def f(d, ss):
                    _stroke(d, ss, 238, width)

                self._aa(img, bx, by, bw, bh, f, ss=3)
                if it.get("label") and draw_ease > 0.7:
                    ex, ey = (pts[len(pts) // 2] if kind == "arrow" else pts[-1])
                    self._draw_pill(img, int(ex) + 12, int(ey) - 40, it["label"], A)
            elif kind == "text":
                self._draw_pill(img, it["x"], int(it["y"] + (1 - ease) * 10), it["text"], A)
            elif kind == "step":
                x, y, num = it["x"], it["y"], it["num"]
                def f(d, ss):
                    c = 24 * ss
                    R = int(18 * ss * pop)
                    d.ellipse((c - R, c - R, c + R, c + R), fill=(*A, 250), outline=(255, 255, 255, 255), width=2 * ss)
                    hr = max(2, int(5 * ss * pop))
                    d.ellipse((c - int(R * 0.45) - hr, c - int(R * 0.55) - hr, c - int(R * 0.45) + hr, c - int(R * 0.55) + hr), fill=(255, 255, 255, 170))  # glass specular
                self._aa(img, x - 24, y - 24, 48, 48, f)
                num_patch = Image.new("RGBA", (48, 48), (0, 0, 0, 0))
                ImageDraw.Draw(num_patch).text((24, 24), str(num), font=_font("b", 16), fill=(255, 255, 255, 255), anchor="mm")
                self._paste(img, num_patch, x - 24, y - 24)
                if it.get("label"):
                    self._draw_pill(img, x + 28, y - 17, it["label"], A)
            elif kind == "ripple":
                t = min(1.0, (now - born) / DUR_MEDIUM)
                r = int(10 + 52 * (1 - (1 - t) ** 2))
                size = 2 * r + 12
                self._fa = 1.0
                def f(d, ss, r=r, size=size, t=t):
                    c = size * ss // 2
                    d.ellipse((c - r * ss, c - r * ss, c + r * ss, c + r * ss), outline=(*A, int(230 * (1 - t))), width=max(1, int(3.5 * (1 - t * 0.6) * ss)))
                self._aa(img, it["x"] - size // 2, it["y"] - size // 2, size, size, f, ss=2)

        self._fa = 1.0
        if not snap_done and not animating:
            self._base_cache = (sig, img.copy())
        if orb:
            ox, oy = int(orb["x"]), int(orb["y"])
            self._fa = max(0.0, min(1.0, orb.get("alpha", 1.0)))
            col = (245, 158, 11) if orb.get("state") == "confirm" else tuple(self._accent_rgb)
            osc = self._orb_scale
            S = max(64, int(130 * osc))
            busy = orb.get("state") in ("acting", "thinking", "confirm")
            pulse = 1.0 + (0.05 * math.sin(now * 2 * math.pi / DUR_SLOW) if busy else 0.0)  # --duration-slow loop, busy only
            speed = math.hypot(orb.get("vx", 0), orb.get("vy", 0))
            halo_sprite, sphere_sprite = self._orb_sprite(col, S, osc)

            def _paste_scaled(sprite, scale):
                if abs(scale - 1.0) < 0.005:
                    self._paste(img, sprite, ox - S // 2, oy - S // 2)
                else:
                    ns = max(8, int(S * scale))
                    self._paste(img, sprite.resize((ns, ns), Image.LANCZOS), ox - ns // 2, oy - ns // 2)

            _paste_scaled(halo_sprite, pulse)
            _paste_scaled(sphere_sprite, 1.0 + (pulse - 1.0) * 0.3)
            if orb.get("state") in ("acting", "thinking") or speed > 120:
                # Orbiting sparks are cheap direct dots on the frame.
                od = ImageDraw.Draw(img)
                for k in range(3):
                    a = now * 2.6 + k * 2.094
                    sx = ox + math.cos(a) * 31 * osc
                    sy = oy + math.sin(a) * 31 * osc
                    rr = 3.2 - k * 0.7
                    od.ellipse((sx - rr, sy - rr, sx + rr, sy + rr), fill=(*col, int(235 * self._fa)))
            if orb.get("label"):
                self._draw_pill(img, ox + 34, oy - 17, orb["label"], col, flip_left_of=ox - 34)
        self._fa = 1.0
        self._blit_layered(img)
    def _blit_layered(self, img: Image.Image) -> None:
        if not self._hwnd:
            return
        _ensure_gdi_types()
        # Only push the pixels that actually contain something (moves/resizes the layered window to fit)
        bbox = img.getbbox()
        if not bbox:
            return
        bx0, by0, bx1, by1 = max(0, bbox[0] - 2), max(0, bbox[1] - 2), min(self._sw, bbox[2] + 2), min(self._sh, bbox[3] + 2)
        img = img.crop((bx0, by0, bx1, by1))
        cw, ch = img.size
        # Premultiply RGBA -> BGRA for Windows UpdateLayeredWindow
        r_, g_, b_, a_ = img.convert("RGBa").split()
        bgra = Image.merge("RGBA", (b_, g_, r_, a_)).tobytes()

        bmi = BITMAPINFOHEADER()
        bmi.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bmi.biWidth = cw
        bmi.biHeight = -ch  # top-down DIB
        bmi.biPlanes = 1
        bmi.biBitCount = 32
        bmi.biCompression = 0

        def _vp(v):
            return ctypes.c_void_p(int(v) & 0xFFFFFFFFFFFFFFFF) if v else None

        hdc_screen = hdc_mem = hbmp = None
        try:
            hdc_screen = user32.GetDC(None)
            if not hdc_screen:
                return
            hdc_mem = gdi32.CreateCompatibleDC(_vp(hdc_screen))
            if not hdc_mem:
                return
            bits = ctypes.c_void_p()
            hbmp = gdi32.CreateDIBSection(_vp(hdc_mem), ctypes.byref(bmi), DIB_RGB_COLORS, ctypes.byref(bits), None, 0)
            if hbmp and bits.value:
                ctypes.memmove(bits.value, bgra, len(bgra))
                old = gdi32.SelectObject(_vp(hdc_mem), _vp(hbmp))
                pt_dst = POINT(bx0, by0)
                pt_src = POINT(0, 0)
                sz = SIZE(cw, ch)
                blend = BLENDFUNCTION(0, 0, 255, 1)
                user32.UpdateLayeredWindow(_vp(self._hwnd), _vp(hdc_screen), ctypes.byref(pt_dst), ctypes.byref(sz), _vp(hdc_mem), ctypes.byref(pt_src), 0, ctypes.byref(blend), ULW_ALPHA)
                gdi32.SelectObject(_vp(hdc_mem), _vp(old) if old else None)
        except Exception as exc:
            _log_overlay_error("_blit_layered", exc)
        finally:
            try:
                if hbmp:
                    gdi32.DeleteObject(_vp(hbmp))
            except Exception:
                pass
            try:
                if hdc_mem:
                    gdi32.DeleteDC(_vp(hdc_mem))
            except Exception:
                pass
            try:
                if hdc_screen:
                    user32.ReleaseDC(None, _vp(hdc_screen))
            except Exception:
                pass


