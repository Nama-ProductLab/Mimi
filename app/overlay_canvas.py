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
import threading
import time
from typing import Any

from PIL import Image, ImageDraw, ImageFont

user32 = ctypes.windll.user32
gdi32 = ctypes.windll.gdi32
kernel32 = ctypes.windll.kernel32
user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.DefWindowProcW.restype = ctypes.c_longlong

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


def _load_font(size: int = 14):
    for p in (r"C:\Windows\Fonts\segoeui.ttf", r"C:\Windows\Fonts\arial.ttf"):
        try:
            return ImageFont.truetype(p, size)
        except Exception:
            pass
    return ImageFont.load_default()


class ScreenOverlay:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._hwnd: int | None = None
        self._sw = user32.GetSystemMetrics(0) or 1920
        self._sh = user32.GetSystemMetrics(1) or 1080
        self._orb: dict[str, Any] | None = None  # {x, y, state, label, color}
        self._items: list[dict[str, Any]] = []
        self._dirty = False
        self._running = False
        self._font = _load_font(14)
        self._font_sm = _load_font(12)
        self._accent_rgb = (37, 99, 235)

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

    def show_orb(self, x: int, y: int, state: str = "acting", label: str = "") -> None:
        with self._lock:
            self._orb = {"x": int(x), "y": int(y), "state": state, "label": label}
            self._dirty = True

    def hide_orb(self) -> None:
        with self._lock:
            self._orb = None
            self._dirty = True

    def glide_orb(self, x: int, y: int, state: str = "acting", label: str = "", duration: float = 0.35) -> None:
        with self._lock:
            cur = self._orb or {"x": self._sw // 2, "y": 42}
            sx, sy = int(cur["x"]), int(cur["y"])
        steps = max(6, int(duration / 0.025))
        for i in range(1, steps + 1):
            t = i / steps
            ease = 1 - (1 - t) ** 3
            cx = int(sx + (x - sx) * ease)
            cy = int(sy + (y - sy) * ease)
            self.show_orb(cx, cy, state=state, label=label)
            time.sleep(duration / steps)

    def add_highlight(self, x: int, y: int, w: int, h: int, label: str = "", warn: bool = False, ttl: float = 6.0) -> None:
        with self._lock:
            self._items.append({
                "kind": "rect",
                "x": int(x),
                "y": int(y),
                "w": max(16, int(w)),
                "h": max(16, int(h)),
                "label": label,
                "warn": warn,
                "expires": time.time() + ttl,
            })
            self._dirty = True

    def add_arrow(self, x1: int, y1: int, x2: int, y2: int, label: str = "", ttl: float = 6.0) -> None:
        with self._lock:
            self._items.append({
                "kind": "arrow",
                "x1": int(x1),
                "y1": int(y1),
                "x2": int(x2),
                "y2": int(y2),
                "label": label,
                "expires": time.time() + ttl,
            })
            self._dirty = True

    def add_text(self, x: int, y: int, text: str, ttl: float = 6.0) -> None:
        with self._lock:
            self._items.append({
                "kind": "text",
                "x": int(x),
                "y": int(y),
                "text": text,
                "expires": time.time() + ttl,
            })
            self._dirty = True

    def add_circle(self, cx: int, cy: int, r: int = 36, label: str = "", ttl: float = 8.0) -> None:
        with self._lock:
            self._items.append({
                "kind": "circle",
                "cx": int(cx),
                "cy": int(cy),
                "r": max(12, int(r)),
                "label": label,
                "expires": time.time() + ttl,
            })
            self._dirty = True

    def add_stroke(self, points: list[list[int] | tuple[int, int]], label: str = "", width: int = 4, ttl: float = 10.0) -> None:
        pts = [(int(p[0]), int(p[1])) for p in points if len(p) >= 2]
        if len(pts) < 2:
            return
        with self._lock:
            self._items.append({
                "kind": "stroke",
                "points": pts,
                "label": label,
                "width": max(2, int(width)),
                "expires": time.time() + ttl,
            })
            self._dirty = True

    def add_step(self, x: int, y: int, num: int, label: str = "", ttl: float = 10.0) -> None:
        with self._lock:
            self._items.append({
                "kind": "step",
                "x": int(x),
                "y": int(y),
                "num": int(num),
                "label": label,
                "expires": time.time() + ttl,
            })
            self._dirty = True

    def clear(self) -> None:
        with self._lock:
            self._orb = None
            self._items.clear()
            self._dirty = True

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

        ex = WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE
        self._hwnd = user32.CreateWindowExW(ex, cls_name, "MimiOverlay", WS_POPUP, 0, 0, self._sw, self._sh, 0, 0, hinst, 0)
        msg = wintypes.MSG()
        last_pulse = 0.0

        while self._running:
            while user32.PeekMessageW(ctypes.byref(msg), 0, 0, 0, 1):
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))

            now = time.time()
            with self._lock:
                before = len(self._items)
                self._items = [it for it in self._items if it["expires"] > now]
                if len(self._items) != before:
                    self._dirty = True
                active = bool(self._orb or self._items)
                need_draw = self._dirty or (active and (now - last_pulse) >= 0.06)
                self._dirty = False
                orb_snap = dict(self._orb) if self._orb else None
                items_snap = list(self._items)

            if need_draw:
                last_pulse = now
                if not orb_snap and not items_snap:
                    user32.ShowWindow(self._hwnd, SW_HIDE)
                else:
                    self._render_frame(orb_snap, items_snap, now)
                    user32.ShowWindow(self._hwnd, SW_SHOWNOACTIVATE)
            time.sleep(0.025)

    def _render_frame(self, orb: dict[str, Any] | None, items: list[dict[str, Any]], now: float) -> None:
        img = Image.new("RGBA", (self._sw, self._sh), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        ar, ag, ab = self._accent_rgb

        for it in items:
            kind = it["kind"]
            if kind == "rect":
                x, y, w, h = it["x"], it["y"], it["w"], it["h"]
                col = (245, 158, 11) if it.get("warn") else (ar, ag, ab)
                d.rounded_rectangle((x - 4, y - 4, x + w + 4, y + h + 4), radius=12, outline=(*col, 70), width=6)
                d.rounded_rectangle((x, y, x + w, y + h), radius=10, outline=(*col, 235), width=2)
                if it.get("label"):
                    self._draw_pill(d, x, max(8, y - 30), it["label"], col)
            elif kind == "arrow":
                x1, y1, x2, y2 = it["x1"], it["y1"], it["x2"], it["y2"]
                d.line((x1, y1, x2, y2), fill=(ar, ag, ab, 225), width=3)
                ang = math.atan2(y2 - y1, x2 - x1)
                for off in (2.6, -2.6):
                    ax = x2 + 12 * math.cos(ang + off)
                    ay = y2 + 12 * math.sin(ang + off)
                    d.line((x2, y2, ax, ay), fill=(ar, ag, ab, 235), width=3)
                if it.get("label"):
                    self._draw_pill(d, (x1 + x2) // 2, (y1 + y2) // 2 - 28, it["label"], (ar, ag, ab))
            elif kind == "text":
                self._draw_pill(d, it["x"], it["y"], it["text"], (ar, ag, ab))
            elif kind == "circle":
                cx, cy, r = it["cx"], it["cy"], it["r"]
                d.ellipse((cx - r - 3, cy - r - 3, cx + r + 3, cy + r + 3), outline=(ar, ag, ab, 75), width=6)
                d.ellipse((cx - r, cy - r, cx + r, cy + r), outline=(ar, ag, ab, 240), width=3)
                if it.get("label"):
                    self._draw_pill(d, cx + r + 10, cy - 14, it["label"], (ar, ag, ab))
            elif kind == "stroke":
                pts = it["points"]
                d.line(pts, fill=(ar, ag, ab, 230), width=it.get("width", 4), joint="curve")
                if it.get("label"):
                    self._draw_pill(d, pts[-1][0] + 10, pts[-1][1] - 14, it["label"], (ar, ag, ab))
            elif kind == "step":
                x, y, num = it["x"], it["y"], it["num"]
                d.ellipse((x - 16, y - 16, x + 16, y + 16), fill=(ar, ag, ab, 245), outline=(255, 255, 255, 255), width=2)
                d.text((x - 4, y - 8), str(num), font=self._font_sm, fill=(255, 255, 255, 255))
                if it.get("label"):
                    self._draw_pill(d, x + 22, y - 14, it["label"], (ar, ag, ab))

        if orb:
            ox, oy = orb["x"], orb["y"]
            pulse = 1.0 + 0.16 * math.sin(now * 6.0)
            col = (245, 158, 11) if orb.get("state") == "confirm" else (ar, ag, ab)
            r_halo = int(26 * pulse)
            d.ellipse((ox - r_halo, oy - r_halo, ox + r_halo, oy + r_halo), fill=(*col, 52))
            d.ellipse((ox - 16, oy - 16, ox + 16, oy + 16), fill=(255, 255, 255, 245), outline=(*col, 230), width=2)
            d.ellipse((ox - 9, oy - 9, ox + 9, oy + 9), fill=(*col, 240))
            d.ellipse((ox - 5, oy - 6, ox, oy - 1), fill=(255, 255, 255, 220))
            if orb.get("label"):
                self._draw_pill(d, ox + 24, oy - 14, orb["label"], col)

        self._blit_layered(img)

    def _draw_pill(self, d: ImageDraw.ImageDraw, x: int, y: int, text: str, accent: tuple[int, int, int]) -> None:
        bbox = d.textbbox((0, 0), text, font=self._font_sm)
        tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
        px = max(8, min(self._sw - tw - 28, x))
        py = max(8, min(self._sh - th - 20, y))
        d.rounded_rectangle((px, py, px + tw + 20, py + th + 12), radius=14, fill=(255, 255, 255, 242), outline=(*accent, 210), width=2)
        d.text((px + 10, py + 5), text, font=self._font_sm, fill=(15, 23, 42, 255))

    def _blit_layered(self, img: Image.Image) -> None:
        if not self._hwnd:
            return
        # Premultiply RGBA -> BGRA for Windows UpdateLayeredWindow
        import numpy as np

        arr = np.frombuffer(img.tobytes(), dtype=np.uint8).reshape((self._sh, self._sw, 4)).copy()
        alpha = arr[:, :, 3:4].astype(np.float32) / 255.0
        rgb = (arr[:, :, :3].astype(np.float32) * alpha).astype(np.uint8)
        bgra = np.dstack([rgb[:, :, 2], rgb[:, :, 1], rgb[:, :, 0], arr[:, :, 3]]).tobytes()

        bmi = BITMAPINFOHEADER()
        bmi.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bmi.biWidth = self._sw
        bmi.biHeight = -self._sh  # top-down DIB
        bmi.biPlanes = 1
        bmi.biBitCount = 32
        bmi.biCompression = 0

        hdc_screen = user32.GetDC(0)
        hdc_mem = gdi32.CreateCompatibleDC(hdc_screen)
        bits = ctypes.c_void_p()
        hbmp = gdi32.CreateDIBSection(hdc_mem, ctypes.byref(bmi), DIB_RGB_COLORS, ctypes.byref(bits), None, 0)
        if hbmp and bits.value:
            ctypes.memmove(bits.value, bgra, len(bgra))
            old = gdi32.SelectObject(hdc_mem, hbmp)
            pt_dst = POINT(0, 0)
            pt_src = POINT(0, 0)
            sz = SIZE(self._sw, self._sh)
            blend = BLENDFUNCTION(0, 0, 255, 1)
            user32.UpdateLayeredWindow(self._hwnd, hdc_screen, ctypes.byref(pt_dst), ctypes.byref(sz), hdc_mem, ctypes.byref(pt_src), 0, ctypes.byref(blend), ULW_ALPHA)
            gdi32.SelectObject(hdc_mem, old)
        if hbmp:
            gdi32.DeleteObject(hbmp)
        gdi32.DeleteDC(hdc_mem)
        user32.ReleaseDC(0, hdc_screen)
