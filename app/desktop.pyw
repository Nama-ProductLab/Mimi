"""desktop.pyw -- Mimi Desktop Shell, Top-Center Dynamic Orb Pill, Tray & Hex-style Hotkey.

- Minimizing or Closing morphs cleanly to the Top-Center Dynamic Orb Pill (not gone!).
- Giving an action command auto-minimizes Studio to the Top-Center Pill while Mimi's
  click-through Orb moves across the screen and overlays highlights/GenUI/confirmations.
- Tray icon lets you Open Studio, Top Pill, Hide Completely, or Quit.
"""
from __future__ import annotations

import ctypes
import os
import pathlib
import socket
import sys
import threading
import time
import traceback

APP_DIR = pathlib.Path(__file__).resolve().parent
ROOT_DIR = APP_DIR.parent
for p in (str(APP_DIR), str(ROOT_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

MIMI_ROOT = pathlib.Path(os.environ.setdefault("MIMI_ROOT", os.environ.get("ALEX_ROOT") or str(ROOT_DIR if (ROOT_DIR / "config").exists() else pathlib.Path(r"D:\Mimi"))))
os.environ.setdefault("ALEX_ROOT", str(MIMI_ROOT))
os.environ.setdefault("OLLAMA_MODELS", r"E:\Repo\shared\models\ollama")

LOG_FILE = MIMI_ROOT / "logs" / "desktop.log"
LOG_FILE.parent.mkdir(parents=True, exist_ok=True)

if sys.stdout is None or sys.stderr is None:
    _log_fh = open(LOG_FILE, "a", encoding="utf-8", buffering=1)
    if sys.stdout is None:
        sys.stdout = _log_fh
    if sys.stderr is None:
        sys.stderr = _log_fh

import server  # noqa: E402
import uvicorn  # noqa: E402


def _log(msg: str) -> None:
    ts = time.strftime("%Y-%m-%d %H:%M:%S")
    try:
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(f"[{ts}] {msg}\n")
    except Exception:
        pass


def _free_port() -> int:
    env_port = int(os.environ.get("MIMI_PORT", "4731") or 4731)
    try:
        with socket.socket() as s:
            s.bind(("127.0.0.1", env_port))
            return env_port
    except OSError:
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            return s.getsockname()[1]


PORT = _free_port()
server.set_active_port(PORT)
_SERVER_ERROR: str | None = None
_WIN = None
_HWND: int = 0
_TRAY = None
_QUITTING = False


def _screen_size() -> tuple[int, int]:
    try:
        u32 = ctypes.windll.user32
        try:
            scale = max(1.0, u32.GetDpiForSystem() / 96.0)
        except Exception:
            scale = 1.0
        # pywebview multiplies positions/sizes by the DPI scale itself, so hand it logical units
        return int(u32.GetSystemMetrics(0) / scale), int(u32.GetSystemMetrics(1) / scale)
    except Exception:
        return 1920, 1080


def _apply_dwm_round() -> None:
    """Per-pixel transparency: WebView2 renders alpha, DWM glass shows the desktop through it."""
    global _HWND
    try:
        native = getattr(_WIN, "native", None)
        if native is None:
            return
        from System import Action
        from System.Drawing import Color

        def _do():
            global _HWND
            _HWND = int(native.Handle.ToInt32())
            native.BackColor = Color.Black
            margins = (ctypes.c_int * 4)(-1, -1, -1, -1)
            ctypes.windll.dwmapi.DwmExtendFrameIntoClientArea(_HWND, ctypes.byref(margins))
            none = ctypes.c_int(1)  # DWMSBT_NONE: no Mica/acrylic backdrop behind the glass
            ctypes.windll.dwmapi.DwmSetWindowAttribute(_HWND, 38, ctypes.byref(none), 4)
            dont_round = ctypes.c_int(1)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(_HWND, 33, ctypes.byref(dont_round), 4)
            r = (ctypes.c_int * 4)()
            ctypes.windll.user32.GetWindowRect(_HWND, ctypes.byref(r))
            _log(f"transparency applied rect={list(r)} screen={_screen_size()} dpi={ctypes.windll.user32.GetDpiForSystem()}")

        if native.InvokeRequired:
            native.Invoke(Action(_do))
        else:
            _do()
    except Exception as exc:
        _log(f"transparency failed: {exc}")

ORB_W, ORB_H = 300, 200
TRAY_W = 400


class MimiWindowAPI:
    def __init__(self) -> None:
        self._mode = "studio"
        self._visible = True
        self._pill_h = 112

    def set_on_top(self, enabled: bool) -> bool:
        if _WIN is not None:
            _WIN.on_top = bool(enabled)
        return bool(enabled)

    def resize_pill(self, height: int, width: int = 420) -> dict:
        if _WIN is None or self._mode != "pill":
            return {"ok": False}
        sw, _ = _screen_size()
        w = max(340, min(560, int(width)))
        h = max(104, min(460, int(height)))
        self._pill_h = h
        x = max(12, (sw - w) // 2)
        _WIN.resize(w, h)
        _WIN.move(x, 6)
        _apply_dwm_round()
        return {"w": w, "h": h}

    def show_window(self, mode: str | None = None) -> dict:
        if mode in ("orb", "pill", "hud", "studio"):
            return self.set_window_mode(mode)
        if _WIN is not None:
            _WIN.show()
            self._visible = True
            _apply_dwm_round()
        return {"visible": True, "mode": self._mode}

    def hide_completely(self) -> dict:
        if _WIN is not None:
            server.stop_speaking()
            _WIN.hide()
            self._visible = False
        return {"visible": False}

    def minimize_to_top_pill(self) -> dict:
        return self.set_window_mode("orb")

    def set_window_mode(self, mode: str) -> dict:
        if _WIN is None:
            return {"mode": mode}
        mode = "pill" if mode in ("pill", "hud") else ("orb" if mode == "orb" else "studio")
        self._mode = mode
        sw, sh = _screen_size()
        if mode in ("orb", "pill"):
            w, h = (ORB_W, ORB_H) if mode == "orb" else (TRAY_W, 112)
            self._pill_h = h
            x = max(12, (sw - w) // 2)
            y = 6
            _WIN.on_top = True
            _WIN.resize(w, h)
            _WIN.move(x, y)
            _WIN.show()
        else:
            w, h = 880, 620
            x = max(20, (sw - w) // 2)
            y = max(20, (sh - h) // 2)
            cfg = server.load_config()
            _WIN.on_top = bool(cfg.get("always_on_top", True))
            _WIN.resize(w, h)
            _WIN.move(x, y)
            _WIN.show()
        self._visible = True
        _apply_dwm_round()
        _log(f"mode={mode} target={w}x{h}@{x},{y}")
        server.emit_event("WINDOW", mode.upper(), state="idle", meta={"window_mode": mode})
        return {"mode": mode, "w": w, "h": h}

    def quit_app(self) -> None:
        global _QUITTING
        _QUITTING = True
        server.on_power_suspend()
        server.stop_speaking()
        server.OVERLAY.clear()
        try:
            if _TRAY is not None:
                _TRAY.stop()
        except Exception:
            pass
        if _WIN is not None:
            _WIN.destroy()


def _is_hotkey_down(key_name: str) -> bool:
    u32 = ctypes.windll.user32
    down = lambda vk: bool(u32.GetAsyncKeyState(vk) & 0x8000)
    if key_name == "ralt":
        return down(0xA5)
    if key_name == "lalt":
        return down(0xA4)
    if key_name == "alt_a":
        return down(0x12) and down(0x41)
    if key_name == "alt_space":
        return down(0x12) and down(0x20)
    if key_name == "f8":
        return down(0x77)
    return down(0xA5)


def _hotkey_loop(api: MimiWindowAPI) -> None:
    was_down = False
    down_at = 0.0
    ptt_started = False

    while not _QUITTING:
        time.sleep(0.03)
        cfg = server.load_config()
        hmode = cfg.get("hotkey_mode", "hybrid")
        if hmode == "off":
            was_down = False
            ptt_started = False
            continue
        hkey = cfg.get("hotkey_key", "ralt")
        pressed = _is_hotkey_down(hkey)

        if pressed and not was_down:
            was_down = True
            down_at = time.time()
            ptt_started = False
            if hmode == "hold_to_talk":
                ptt_started = True
                if not api._visible:
                    api.show_window("orb")
                server.start_recording()

        elif pressed and was_down:
            if hmode == "hybrid" and not ptt_started and (time.time() - down_at) >= 0.26:
                ptt_started = True
                if not api._visible:
                    api.show_window("orb")
                server.start_recording()

        elif not pressed and was_down:
            was_down = False
            if ptt_started:
                ptt_started = False
                try:
                    server.stop_recording(auto_send=True)
                except Exception as exc:
                    server.emit_event("STT", f"Voice error: {exc}", state="idle")
            elif hmode in ("tap_toggle", "hybrid"):
                if not api._visible:
                    api.show_window("orb")
                elif api._mode == "studio":
                    api.set_window_mode("orb")
                else:
                    api.set_window_mode("studio")


def _power_monitor_loop() -> None:
    """Listen for Windows lid-close/sleep (PBT_APMSUSPEND) and wake (PBT_APMRESUMEAUTOMATIC)."""
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.DefWindowProcW.restype = ctypes.c_longlong

    WM_POWERBROADCAST = 0x0218
    PBT_APMSUSPEND = 0x0004
    PBT_APMRESUMESUSPEND = 0x0007
    PBT_APMRESUMEAUTOMATIC = 0x0012

    class WNDCLASSEXW(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.UINT), ("style", wintypes.UINT),
            ("lpfnWndProc", ctypes.WINFUNCTYPE(ctypes.c_longlong, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)),
            ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int),
            ("hInstance", wintypes.HINSTANCE), ("hIcon", wintypes.HICON),
            ("hCursor", wintypes.HANDLE), ("hbrBackground", wintypes.HBRUSH),
            ("lpszMenuName", wintypes.LPCWSTR), ("lpszClassName", wintypes.LPCWSTR), ("hIconSm", wintypes.HICON),
        ]

    @ctypes.WINFUNCTYPE(ctypes.c_longlong, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
    def wnd_proc(hwnd, msg, wparam, lparam):
        if msg == WM_POWERBROADCAST:
            if wparam == PBT_APMSUSPEND:
                _log("Power suspend / lid-close detected -> consolidating memory")
                server.on_power_suspend()
            elif wparam in (PBT_APMRESUMEAUTOMATIC, PBT_APMRESUMESUSPEND):
                _log("Power wake detected -> resuming Mimi")
                server.on_power_resume()
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    hinst = kernel32.GetModuleHandleW(None)
    wc = WNDCLASSEXW()
    wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
    wc.lpfnWndProc = wnd_proc
    wc.hInstance = hinst
    wc.lpszClassName = "MimiPowerWatch"
    user32.RegisterClassExW(ctypes.byref(wc))
    user32.CreateWindowExW(0, "MimiPowerWatch", "MimiPower", 0, 0, 0, 0, 0, 0, 0, hinst, 0)
    msg = wintypes.MSG()
    while not _QUITTING:
        if user32.GetMessageW(ctypes.byref(msg), 0, 0, 0) <= 0:
            break
        user32.TranslateMessage(ctypes.byref(msg))
        user32.DispatchMessageW(ctypes.byref(msg))


def _start_tray(api: MimiWindowAPI) -> None:
    global _TRAY
    try:
        import pystray
        from PIL import Image

        icon_path = MIMI_ROOT / "assets" / "mimi-256.png"
        if not icon_path.exists():
            icon_path = MIMI_ROOT / "assets" / "alex-256.png"
        img = Image.open(icon_path) if icon_path.exists() else Image.new("RGBA", (64, 64), (37, 99, 235, 255))
        menu = pystray.Menu(
            pystray.MenuItem("Open Mimi Studio", lambda *_: api.show_window("studio"), default=True),
            pystray.MenuItem("Floating Orb", lambda *_: api.show_window("orb")),
            pystray.MenuItem("Hide Completely", lambda *_: api.hide_completely()),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Quit", lambda *_: api.quit_app()),
        )
        _TRAY = pystray.Icon("Mimi", img, "Mimi - Right Alt to speak", menu)
        _TRAY.run()
    except Exception:
        _log(f"Tray error: {traceback.format_exc()}")


def _serve() -> None:
    global _SERVER_ERROR
    try:
        _log(f"Starting FastAPI/uvicorn on 127.0.0.1:{PORT}")
        uvicorn.run(server.app, host="127.0.0.1", port=PORT, log_config=None, access_log=False)
    except Exception:
        _SERVER_ERROR = traceback.format_exc()
        _log(f"Server crash:\n{_SERVER_ERROR}")


def _wait_ready() -> None:
    for _ in range(200):
        if _SERVER_ERROR:
            raise RuntimeError(_SERVER_ERROR)
        try:
            with socket.create_connection(("127.0.0.1", PORT), 0.25):
                return
        except OSError:
            time.sleep(0.05)
    raise TimeoutError(f"Mimi server did not bind port {PORT} in time")


def main() -> None:
    global _WIN
    try:
        # Single-instance check: wake existing Mimi if already running on default port
        try:
            import httpx
            if httpx.post("http://127.0.0.1:4731/api/window/show", timeout=0.6).status_code == 200:
                return
        except Exception:
            pass
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Mimi.Local.Companion")
        except Exception:
            pass
        _log("Mimi desktop launching...")
        api = MimiWindowAPI()
        server.set_window_api(api)
        threading.Thread(target=_serve, daemon=True).start()
        _wait_ready()

        url = f"http://127.0.0.1:{PORT}/"
        import webview

        cfg = server.load_config()
        sw, sh = _screen_size()
        wm = cfg.get("window_mode")
        mode = "orb" if wm in ("pill", "hud", "orb") else "studio"
        w, h = (ORB_W, ORB_H) if mode == "orb" else (880, 620)
        x = max(12, (sw - w) // 2)
        y = 6 if mode == "orb" else max(20, (sh - h) // 2)
        api._mode = mode

        win = webview.create_window(
            cfg.get("name", "Mimi"),
            url,
            js_api=api,
            width=w,
            height=h,
            x=x,
            y=y,
            min_size=(120, 100),
            frameless=True,
            easy_drag=True,
            shadow=False,
            transparent=True,
            on_top=bool(cfg.get("always_on_top", True) or mode == "orb"),
            background_color="#fafbff",
        )
        _WIN = win

        def _on_closing():
            if _QUITTING:
                return False
            api.minimize_to_top_pill()
            return True

        win.events.closing += _on_closing
        win.events.shown += _apply_dwm_round
        threading.Thread(target=_start_tray, args=(api,), daemon=True).start()
        threading.Thread(target=_hotkey_loop, args=(api,), daemon=True).start()
        threading.Thread(target=_power_monitor_loop, daemon=True).start()

        icon_file = MIMI_ROOT / "assets" / "mimi.ico"
        if not icon_file.exists():
            icon_file = MIMI_ROOT / "assets" / "alex.ico"
        _log(f"Starting webview on {url} (mode={mode})")
        webview.start(
            gui="edgechromium",
            debug=False,
            icon=str(icon_file) if icon_file.exists() else None,
        )
        _log("Mimi webview exited cleanly.")
    except Exception:
        err = traceback.format_exc()
        _log(f"Fatal startup error:\n{err}")
        ctypes.windll.user32.MessageBoxW(0, f"Mimi failed to start:\n\n{err[:900]}\n\nSee {LOG_FILE}", "Mimi Error", 0x10)


if __name__ == "__main__":
    main()









