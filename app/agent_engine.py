"""agent_engine.py -- Mimi's Active Desktop Agent, UIA Automation, Trial-and-Error Learner & Confirm Gate.

Supports:
- Reading active Windows UI Automation tree (buttons, inputs, menus, rects)
- Moving Mimi's transparent overlay Orb as her live cursor
- Highlighting, drawing arrows, typing screen overlays, and displaying GenUI cards
- Pausing before sensitive actions and asking confirmation via Voice OR Click
- Trial-and-error adaptation + saving learned workflows into persistent RAG memory
"""
from __future__ import annotations

import ctypes
import json
import pathlib
import re
import subprocess
import threading
import time
import uuid
from typing import Any, Callable

import httpx

import llm_provider

user32 = ctypes.windll.user32

# Win32 SendInput structs for mouse/keyboard
INPUT_MOUSE = 0
INPUT_KEYBOARD = 1
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
KEYEVENTF_UNICODE = 0x0004
KEYEVENTF_KEYUP = 0x0002

VK_MAP = {
    "enter": 0x0D, "return": 0x0D, "tab": 0x09, "esc": 0x1B, "escape": 0x1B,
    "space": 0x20, "backspace": 0x08, "delete": 0x2E, "win": 0x5B,
    "ctrl": 0x11, "alt": 0x12, "shift": 0x10,
    "up": 0x26, "down": 0x28, "left": 0x25, "right": 0x27,
}


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", ctypes.c_long), ("dy", ctypes.c_long), ("mouseData", ctypes.c_ulong), ("dwFlags", ctypes.c_ulong), ("time", ctypes.c_ulong), ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong))]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", ctypes.c_ushort), ("wScan", ctypes.c_ushort), ("dwFlags", ctypes.c_ulong), ("time", ctypes.c_ulong), ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong))]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", ctypes.c_ulong), ("union", _INPUT_UNION)]


def _send_inputs(items: list[INPUT]) -> None:
    arr = (INPUT * len(items))(*items)
    user32.SendInput(len(items), arr, ctypes.sizeof(INPUT))


def win32_click(x: int, y: int, right: bool = False) -> None:
    user32.SetCursorPos(int(x), int(y))
    time.sleep(0.05)
    down_f = MOUSEEVENTF_RIGHTDOWN if right else MOUSEEVENTF_LEFTDOWN
    up_f = MOUSEEVENTF_RIGHTUP if right else MOUSEEVENTF_LEFTUP
    i1 = INPUT(type=INPUT_MOUSE)
    i1.union.mi = MOUSEINPUT(0, 0, 0, down_f, 0, None)
    i2 = INPUT(type=INPUT_MOUSE)
    i2.union.mi = MOUSEINPUT(0, 0, 0, up_f, 0, None)
    _send_inputs([i1, i2])


def win32_type(text: str) -> None:
    items: list[INPUT] = []
    for ch in text:
        if ch == "\n":
            for flags in (0, KEYEVENTF_KEYUP):
                inp = INPUT(type=INPUT_KEYBOARD)
                inp.union.ki = KEYBDINPUT(0x0D, 0, flags, 0, None)
                items.append(inp)
            continue
        code = ord(ch)
        for flags in (KEYEVENTF_UNICODE, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP):
            inp = INPUT(type=INPUT_KEYBOARD)
            inp.union.ki = KEYBDINPUT(0, code, flags, 0, None)
            items.append(inp)
    if items:
        _send_inputs(items)


def win32_hotkey(combo: str) -> None:
    parts = [p.strip().lower() for p in combo.split("+") if p.strip()]
    vks = []
    for p in parts:
        if p in VK_MAP:
            vks.append(VK_MAP[p])
        elif len(p) == 1:
            vks.append(ord(p.upper()))
    downs = []
    ups = []
    for vk in vks:
        d = INPUT(type=INPUT_KEYBOARD)
        d.union.ki = KEYBDINPUT(vk, 0, 0, 0, None)
        downs.append(d)
        u = INPUT(type=INPUT_KEYBOARD)
        u.union.ki = KEYBDINPUT(vk, 0, KEYEVENTF_KEYUP, 0, None)
        ups.insert(0, u)
    if downs:
        _send_inputs(downs + ups)


def read_ui_tree(max_items: int = 35) -> dict[str, Any]:
    """Read foreground window title and visible clickable/editable controls via Windows UIA."""
    try:
        import uiautomation as auto

        with auto.UIAutomationInitializerInThread():
            win = auto.GetForegroundControl()
            title = (win.Name or "").strip() if win else ""
            rect = win.BoundingRectangle if win else None
            controls = []
            if win:
                queue = [(win, 0)]
                while queue and len(controls) < max_items:
                    ctrl, depth = queue.pop(0)
                    if depth > 4:
                        continue
                    try:
                        cname = (ctrl.Name or "").strip()
                        ctype = ctrl.ControlTypeName or ""
                        crect = ctrl.BoundingRectangle
                        if cname and crect and crect.width() > 4 and crect.height() > 4:
                            if any(k in ctype for k in ("Button", "Edit", "MenuItem", "TabItem", "ListItem", "Hyperlink", "CheckBox", "ComboBox")):
                                controls.append({
                                    "type": ctype.replace("Control", ""),
                                    "name": cname[:60],
                                    "x": int(crect.left),
                                    "y": int(crect.top),
                                    "w": int(crect.width()),
                                    "h": int(crect.height()),
                                    "cx": int(crect.left + crect.width() // 2),
                                    "cy": int(crect.top + crect.height() // 2),
                                })
                        for ch in ctrl.GetChildren()[:24]:
                            queue.append((ch, depth + 1))
                    except Exception:
                        continue
            return {
                "window": title,
                "bounds": [int(rect.left), int(rect.top), int(rect.width()), int(rect.height())] if rect else None,
                "controls": controls,
            }
    except Exception as exc:
        return {"window": "", "controls": [], "error": str(exc)}


class ConfirmationBroker:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._pending: dict[str, dict[str, Any]] = {}

    def request(self, action_text: str, timeout: float = 45.0, emit_fn: Callable | None = None, speak_fn: Callable | None = None, voice_enabled: bool = False, display_text: str | None = None) -> bool:
        cid = uuid.uuid4().hex[:8]
        ev = threading.Event()
        shown = display_text or action_text
        entry = {"event": ev, "approved": False, "action": shown}
        with self._lock:
            self._pending[cid] = entry
        if emit_fn:
            emit_fn("CONFIRM", shown, state="confirm", meta={"confirm_id": cid, "action": shown})
        if voice_enabled and speak_fn:
            speak_fn(f"Should I {action_text}?")
        ok = ev.wait(timeout=timeout)
        with self._lock:
            res = self._pending.pop(cid, entry)
        return bool(ok and res["approved"])

    def resolve(self, cid: str | None, approved: bool) -> bool:
        with self._lock:
            if cid and cid in self._pending:
                self._pending[cid]["approved"] = approved
                self._pending[cid]["event"].set()
                return True
            if self._pending:
                _, last = next(reversed(self._pending.items()))
                last["approved"] = approved
                last["event"].set()
                return True
        return False


def _extract_json(text: str) -> dict[str, Any] | None:
    cleaned = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL).strip()
    m = re.search(r"\{.*\}", cleaned, flags=re.DOTALL)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except Exception:
        return None


def _web_search(query: str, max_results: int = 5) -> list[dict[str, str]]:
    r = httpx.get(
        "https://html.duckduckgo.com/html/",
        params={"q": query},
        headers={"User-Agent": "Mozilla/5.0"},
        timeout=15.0,
        follow_redirects=True,
    )
    hits = []
    for m in re.finditer(r'<a[^>]+class="result__a"[^>]+href="([^"]+)"[^>]*>(.*?)</a>', r.text, re.DOTALL):
        url = re.sub(r"<.*?>", "", m.group(1))
        title = re.sub(r"<.*?>", "", m.group(2)).strip()
        if title and url:
            hits.append({"title": title, "url": url})
        if len(hits) >= max_results:
            break
    return hits


def _web_fetch(url: str) -> str:
    r = httpx.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=15.0, follow_redirects=True)
    txt = re.sub(r"<(script|style)[\s\S]*?</\1>", " ", r.text, flags=re.IGNORECASE)
    txt = re.sub(r"<[^>]+>", " ", txt)
    return " ".join(txt.split())[:2200]


def run_agent_task(
    goal: str,
    cfg: dict[str, Any],
    overlay: Any,
    confirm_broker: ConfirmationBroker,
    emit_fn: Callable,
    speak_fn: Callable | None,
    save_skill_fn: Callable[[str, str], None],
    search_mem_fn: Callable[[str, int], list[dict[str, Any]]],
    stop_flag: threading.Event,
    skills_ctx: str = "",
    produce_fn: Callable[[str, str, bool], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Execute a multi-step local UI/overlay/reasoning task with permits, trial-and-error, and confirm gate."""
    host = cfg["ollama_host"]
    model = cfg.get("deep_model") or cfg.get("llm_model", "qwen3:4b")
    voice_on = bool(cfg.get("auto_speak", True))
    confirm_mode = cfg.get("confirm_mode", "sensitive")
    permits = cfg.get("permits") or {}

    # Retrieve relevant learned software skills & personal memory
    mem_hits = search_mem_fn(goal, 4)
    mem_ctx = "\n".join(f"- [{h['source']}] {h['text']}" for h in mem_hits) if mem_hits else "None"

    system = (
        f"You are {cfg.get('name', 'Mimi')}, an active local Windows desktop agent. "
        "You can inspect the screen UI tree, move your glowing Orb cursor, draw screen overlays/highlights/text, "
        "click or type into software (with user confirmation for sensitive actions), render interactive GenUI cards, "
        "and remember learned software workflows.\n\n"
        "Respond ONLY with valid JSON using ONE of these shapes:\n"
        '1) Tool step: {"thought":"short live status","tool":"<name>","args":{...}}\n'
        '2) Final answer: {"thought":"done","answer":"concise reply","genui":{"title":"...","html":"..."}(optional)}\n\n'
        "Available tools:\n"
        'Drawing notes: every drawing tool also accepts an optional \"color\" (blue, violet, teal, orange, pink, green, red, amber or #hex). Use DIFFERENT colours for different things (red for warnings, green for done, a new colour per teaching step). Labels and text support **bold**, *italic* and `code`.\n'
        '- inspect_ui: {}  (reads foreground window & clickable control coordinates)\n'
        '- highlight: {"x":int,"y":int,"w":int,"h":int,"label":str}  (draws highlight + label on screen)\n'
        '- draw: {"shape":"circle|arrow|stroke|step","x":int,"y":int,"x2":int,"y2":int,"r":int,"num":int,"points":[[x,y],...],"label":str}  (draws freehand strokes, circles, arrows, or numbered teaching steps)\n'
        '- text_overlay: {"x":int,"y":int,"text":str}  (floats a note on screen)\n'
        '- click: {"x":int,"y":int,"label":str,"sensitive":bool}  (glides orb & clicks)\n'
        '- type_text: {"text":str,"sensitive":bool}\n'
        '- hotkey: {"combo":str}  (e.g. "ctrl+s", "win+r", "enter")\n'
        '- launch_app: {"command":str}  (e.g. "notepad", "calc")\n'
        '- web_search: {"query":str}  (search internet if internet permit is enabled)\n'
        '- web_fetch: {"url":str}  (read a webpage if internet permit is enabled)\n'
        '- run_shell: {"command":str}  (run PowerShell command if shell permit is enabled)\n'
        '- genui: {"title":str,"html":str,"interactive":bool}  (shows dynamic UI card in top HUD)\n'
        '- produce_output: {"filename":str,"content":str,"to_obsidian":bool}  (creates a real Markdown/HTML/Python/CSV deliverable file)\n'
        '- remember: {"app":str,"recipe":str}  (saves a learned workflow or personal note)\n\n'
        f"Active permits: {json.dumps(permits)}\n"
        f"Loaded skills:\n{skills_ctx or 'None'}\n"
        f"Relevant memory & learned skills:\n{mem_ctx}\n"
    )

    ui_now = read_ui_tree(30)
    history = [
        {"role": "system", "content": system},
        {"role": "user", "content": f"Goal: {goal}\nInitial UI state: {json.dumps(ui_now)[:2500]}"},
    ]

    last_window = ui_now.get("window", "")
    steps_done = []

    for step in range(6):
        if stop_flag.is_set():
            overlay.clear()
            return {"answer": "Stopped.", "steps": steps_done}

        emit_fn("THOUGHT", "Thinking...", state="thinking")
        raw = llm_provider.chat_once(
            cfg,
            history,
            local_model=model,
            temperature=0.25,
            max_tokens=900,
            timeout=120.0,
            emit_fn=emit_fn,
        )
        parsed = _extract_json(raw)
        if not parsed:
            overlay.clear()
            clean = re.sub(r"<think>.*?</think>", "", raw, flags=re.DOTALL).strip()
            return {"answer": clean or "Done.", "steps": steps_done}

        thought = str(parsed.get("thought") or "").strip()
        if thought:
            emit_fn("THOUGHT", thought, state="thinking")

        if "answer" in parsed:
            if parsed.get("genui"):
                g = parsed["genui"]
                emit_fn("GENUI", g.get("title", "Mimi Card"), state="idle", meta=g)
            overlay.hide_orb()
            return {"answer": str(parsed["answer"]), "steps": steps_done, "genui": parsed.get("genui")}

        tool = str(parsed.get("tool") or "")
        args = parsed.get("args") or {}
        obs: Any = {}

        if tool == "inspect_ui":
            obs = read_ui_tree(35)
        elif tool == "highlight":
            x, y, w, h = int(args.get("x", 100)), int(args.get("y", 100)), int(args.get("w", 120)), int(args.get("h", 40))
            overlay.glide_orb(x + w // 2, y + h // 2, state="acting", label=str(args.get("label", "")))
            overlay.add_highlight(x, y, w, h, label=str(args.get("label", "")), ttl=10.0, color=args.get("color"))
            obs = {"ok": True}
        elif tool == "draw":
            shape = str(args.get("shape", "circle"))
            lbl = str(args.get("label", ""))
            if shape == "stroke" and isinstance(args.get("points"), list):
                pts = args["points"]
                if pts:
                    overlay.glide_orb(int(pts[0][0]), int(pts[0][1]), state="acting", label=lbl)
                overlay.add_stroke(pts, label=lbl, ttl=12.0, color=args.get("color"))
            elif shape == "arrow":
                x1, y1 = int(args.get("x", 100)), int(args.get("y", 100))
                x2, y2 = int(args.get("x2", 260)), int(args.get("y2", 220))
                overlay.glide_orb(x2, y2, state="acting", label=lbl)
                overlay.add_arrow(x1, y1, x2, y2, label=lbl, ttl=12.0, color=args.get("color"))
            elif shape == "step":
                x, y, num = int(args.get("x", 140)), int(args.get("y", 140)), int(args.get("num", 1))
                overlay.glide_orb(x, y, state="acting", label=lbl)
                overlay.add_step(x, y, num, label=lbl, ttl=12.0, color=args.get("color"))
            else:
                cx, cy, r = int(args.get("x", 300)), int(args.get("y", 300)), int(args.get("r", 42))
                overlay.glide_orb(cx, cy, state="acting", label=lbl)
                overlay.add_circle(cx, cy, r, label=lbl, ttl=12.0, color=args.get("color"))
            obs = {"drawn": shape}
        elif tool == "text_overlay":
            overlay.add_text(int(args.get("x", 120)), int(args.get("y", 120)), str(args.get("text", "")), ttl=8.0, color=args.get("color"))
            obs = {"ok": True}
        elif tool == "click":
            if not permits.get("ui_control", True):
                obs = {"error": "UI control permit is disabled in Settings."}
                continue_msg = True
            else:
                continue_msg = False
            if not continue_msg:
                x, y = int(args.get("x", 0)), int(args.get("y", 0))
                lbl = str(args.get("label") or f"click at ({x},{y})")
                sensitive = bool(args.get("sensitive", True))
                overlay.glide_orb(x, y, state="confirm" if sensitive else "acting", label=lbl)
                overlay.add_highlight(x - 24, y - 16, 48, 32, label=lbl, warn=sensitive, ttl=10.0)
                ok = True
                if confirm_mode == "all" or (confirm_mode == "sensitive" and sensitive):
                    ok = confirm_broker.request(f"click {lbl}", emit_fn=emit_fn, speak_fn=speak_fn, voice_enabled=voice_on)
                if ok:
                    try:
                        overlay.pulse(x, y)
                    except Exception:
                        pass
                    win32_click(x, y)
                    time.sleep(0.35)
                    after = read_ui_tree(25)
                    changed = after.get("window", "") != last_window
                    last_window = after.get("window", "")
                    obs = {"clicked": True, "window_changed": changed, "ui": after}
                else:
                    obs = {"clicked": False, "cancelled_by_user": True}
        elif tool == "type_text":
            if not permits.get("ui_control", True):
                obs = {"error": "UI control permit is disabled in Settings."}
            else:
                txt = str(args.get("text", ""))
                sensitive = bool(args.get("sensitive", True))
                ok = True
                if confirm_mode == "all" or (confirm_mode == "sensitive" and sensitive):
                    ok = confirm_broker.request(f"type '{txt[:40]}'", emit_fn=emit_fn, speak_fn=speak_fn, voice_enabled=voice_on, display_text=f"type '{txt[:400]}'")
                if ok:
                    win32_type(txt)
                    obs = {"typed": True}
                else:
                    obs = {"typed": False, "cancelled_by_user": True}
        elif tool == "hotkey":
            if not permits.get("ui_control", True):
                obs = {"error": "UI control permit is disabled in Settings."}
            else:
                combo = str(args.get("combo", ""))
                ok = True
                if confirm_mode == "all":
                    ok = confirm_broker.request(f"press {combo}", emit_fn=emit_fn, speak_fn=speak_fn, voice_enabled=voice_on)
                if ok:
                    win32_hotkey(combo)
                    time.sleep(0.25)
                    obs = {"pressed": combo, "ui": read_ui_tree(20)}
                else:
                    obs = {"pressed": False}
        elif tool == "launch_app":
            if not permits.get("ui_control", True):
                obs = {"error": "UI control permit is disabled in Settings."}
            else:
                cmd = str(args.get("command", "")).strip()
                ok = True
                if confirm_mode != "none":
                    ok = confirm_broker.request(f"open {cmd}", emit_fn=emit_fn, speak_fn=speak_fn, voice_enabled=voice_on)
                if ok and cmd:
                    subprocess.Popen(cmd, shell=True, creationflags=0x08000000)
                    time.sleep(1.0)
                    obs = {"launched": cmd, "ui": read_ui_tree(25)}
                else:
                    obs = {"launched": False}
        elif tool == "web_search":
            if not permits.get("internet", False):
                obs = {"error": "Internet access permit is OFF. Enable 'Internet Access' in Settings -> Skills & Permits."}
            else:
                q = str(args.get("query", "")).strip()
                emit_fn("THOUGHT", f"Searching web: {q[:50]}", state="acting")
                obs = {"results": _web_search(q)}
        elif tool == "web_fetch":
            if not permits.get("internet", False):
                obs = {"error": "Internet access permit is OFF. Enable 'Internet Access' in Settings -> Skills & Permits."}
            else:
                url = str(args.get("url", "")).strip()
                obs = {"url": url, "text": _web_fetch(url)}
        elif tool == "run_shell":
            if not permits.get("shell", False):
                obs = {"error": "Shell permit is OFF. Enable 'Shell Commands' in Settings -> Skills & Permits."}
            else:
                cmd = str(args.get("command", "")).strip()
                ok = confirm_broker.request(f"run command: {cmd[:50]}", emit_fn=emit_fn, speak_fn=speak_fn, voice_enabled=voice_on, display_text=f"run command: {cmd[:400]}")
                if ok and cmd:
                    p = subprocess.run(["powershell", "-NoProfile", "-Command", cmd], capture_output=True, text=True, timeout=20, creationflags=0x08000000)
                    obs = {"code": p.returncode, "out": (p.stdout + p.stderr)[:1200]}
                else:
                    obs = {"cancelled": True}
        elif tool == "genui":
            emit_fn("GENUI", str(args.get("title", "Mimi")), state="acting", meta=args)
            obs = {"rendered": True}
        elif tool == "produce_output":
            fname = str(args.get("filename", "mimi-output.md"))
            content = str(args.get("content", ""))
            to_obs = bool(args.get("to_obsidian", False))
            if produce_fn and content:
                info = produce_fn(fname, content, to_obs)
                emit_fn("OUTPUT", info.get("name", fname), state="acting", meta=info)
                obs = info
            else:
                obs = {"error": "No content provided"}
        elif tool == "remember":
            app_name = str(args.get("app", "general"))
            recipe = str(args.get("recipe", ""))
            if recipe:
                save_skill_fn(app_name, recipe)
            obs = {"saved": True}
        else:
            obs = {"error": f"Unknown tool {tool}"}

        steps_done.append({"tool": tool, "args": args, "obs_summary": str(obs)[:180]})
        history.append({"role": "assistant", "content": raw})
        history.append({"role": "user", "content": f"Observation: {json.dumps(obs)[:2500]}"})

    overlay.hide_orb()
    return {"answer": "Finished steps.", "steps": steps_done}


