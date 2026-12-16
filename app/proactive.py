"""proactive.py -- Mimi's gentle, rate-limited, local-only proactivity.

Levels: off | gentle | active.  Quiet hours, daily caps and per-trigger cooldowns keep it from nagging.
Nudges are emitted as PROACTIVE events; the UI shows them on the orb with Do it / Not now buttons.
"""
from __future__ import annotations

import ctypes
import threading
import time
from typing import Any, Callable

APP_OFFERS = {
    "code": ("Want me to review what you are working on or explain an error?", "Look at my screen and help me with the code I am working on."),
    "devenv": ("Stuck in the editor? I can look at your screen and help.", "Look at my screen and help me with what I am doing."),
    "winword": ("Writing something? I can tighten it or brainstorm with you.", "Look at my screen and help me improve what I am writing."),
    "excel": ("Want help with a formula or a quick summary of this sheet?", "Look at my screen and help me with this spreadsheet."),
    "obsidian": ("Want me to turn your notes into a plan or link ideas together?", "Look at my screen and help me organise these notes."),
}


def _foreground_app() -> str:
    try:
        import psutil

        u = ctypes.windll.user32
        hwnd = u.GetForegroundWindow()
        pid = ctypes.c_ulong()
        u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        return psutil.Process(pid.value).name().lower().replace(".exe", "")
    except Exception:
        return ""


class Proactive:
    def __init__(self, load_config: Callable[[], dict], mem, emit: Callable, speak: Callable | None = None) -> None:
        self.load_config, self.mem, self.emit, self.speak = load_config, mem, emit, speak
        self._cool: dict[str, float] = {}
        self._day = time.strftime("%Y-%m-%d")
        self._count_today = 0
        self._session_start = time.time()
        self._last_app = ""
        self.snoozed_until = 0.0

    def start(self) -> None:
        threading.Thread(target=self._loop, daemon=True).start()

    def snooze(self, minutes: int = 60) -> None:
        self.snoozed_until = time.time() + minutes * 60

    def _quiet(self, cfg: dict) -> bool:
        try:
            a, b = str(cfg.get("proactive_quiet", "22:00-07:00")).split("-")
            now = time.strftime("%H:%M")
            return (a <= now or now < b) if a > b else (a <= now < b)
        except Exception:
            return False

    def _ok(self, key: str, cooldown_min: float, cfg: dict) -> bool:
        if time.strftime("%Y-%m-%d") != self._day:
            self._day, self._count_today = time.strftime("%Y-%m-%d"), 0
        cap = 3 if cfg.get("proactive") == "gentle" else 8
        if self._count_today >= cap or time.time() < self.snoozed_until or self._quiet(cfg):
            return False
        return time.time() - self._cool.get(key, 0) >= cooldown_min * 60

    def _nudge(self, key: str, text: str, actions: list[dict] | None = None, cfg: dict | None = None) -> None:
        self._cool[key] = time.time()
        self._count_today += 1
        self.emit("PROACTIVE", text, state="nudge", meta={"key": key, "actions": actions or []})
        if cfg and cfg.get("proactive_speak") and self.speak:
            try:
                self.speak(text)
            except Exception:
                pass

    def tick(self) -> None:
        cfg = self.load_config()
        level = cfg.get("proactive", "gentle")
        if level == "off":
            return
        prof = self.mem.get_profile()
        name = prof.get("user_name") or ""
        idle = time.time() - getattr(self.mem, "_last_activity_ts", time.time())
        hello = f"{name}, " if name else ""
        focus = (prof.get("projects") or [""])[-1]
        app = _foreground_app() if (cfg.get("permits") or {}).get("screen_sight", True) else ""

        if app and app not in ("", "mimi", "pythonw", "python", "explorer"):
            apps = dict(prof.get("apps") or {})
            apps[app] = apps.get(app, 0) + 1
            if sum(apps.values()) % 5 == 0:
                self.mem.update_profile({"apps": dict(sorted(apps.items(), key=lambda x: -x[1])[:12])})
        hour = time.localtime().tm_hour
        if 6 <= hour < 12 and self._ok("morning", 20 * 60, cfg):
            tasks = len([t for t in self.mem.list_tasks() if not t.get("done")])
            msg = (f"Good morning, {name}." if name else "Good morning.") + " Ready when you are." + (f" Today's focus: {focus}." if focus else "")
            if tasks:
                msg += f" {tasks} queued task(s) waiting."
            self._nudge("morning", msg, [{"label": "Plan my day", "goal": "chat:Help me plan today in three steps."}], cfg)
            return
        if self._ok("break", 120, cfg) and time.time() - self._session_start > 2 * 3600 and idle < 300:
            self._session_start = time.time()
            self._nudge("break", f"{hello}you have been at it for a while. Quick stretch and water?", [{"label": "Remind me in 10", "goal": "snooze:10"}], cfg)
            return
        if focus and 9 <= hour < 21 and 45 * 60 < idle < 6 * 3600 and self._ok("idle", 180, cfg):
            self._nudge("idle", f"Still on '{focus[:50]}'? I can break it into the next small step.", [{"label": "Next step", "goal": f"chat:Give me the very next small step for: {focus}"}], cfg)
            return
        if level == "active" and app in APP_OFFERS and app != self._last_app and self._ok(f"app:{app}", 30, cfg):
            self._last_app = app
            text, goal = APP_OFFERS[app]
            self._nudge(f"app:{app}", text, [{"label": "Yes, look", "goal": "agent:" + goal}], cfg)
        self._last_app = app or self._last_app

    def _loop(self) -> None:
        time.sleep(45)
        while True:
            try:
                self.tick()
            except Exception:
                pass
            time.sleep(60)

