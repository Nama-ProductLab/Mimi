"""Mimi Local Desktop Backend (FastAPI).

Personal companion & active desktop agent:
- Primary brain: OpenRouter Nemotron VL Super (free) | Fallback: local Ollama (fast/deep/vision)
- Voice Out: Kokoro-82M ONNX fp32 (af_heart default) | Voice In: whisper.cpp / sherpa-onnx (silent)
- Layered Memory: Episodic log + Core Profile + Hybrid LanceDB RAG + Sleeping Consolidation + Task Queue
- Overlay: full-screen click-through orb cursor, freehand draw, highlights, text & GenUI cards
"""
from __future__ import annotations

import asyncio
import base64
import io
import json
import os
import pathlib
import subprocess
import sys
import threading
import time
import uuid
from collections import deque
from typing import Any

import httpx
import numpy as np
from dotenv import load_dotenv
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

import agent_engine
import memory_engine
import overlay_canvas
import sema_protocol
import adapt
import llm_provider
import proactive

CREATE_NO_WINDOW = 0x08000000


def resolve_root() -> pathlib.Path:
    if env_root := os.getenv("MIMI_ROOT") or os.getenv("ALEX_ROOT"):
        return pathlib.Path(env_root)
    if getattr(sys, "frozen", False):
        exe_dir = pathlib.Path(sys.executable).resolve().parent
        for cand in (exe_dir, exe_dir.parent):
            if (cand / "config").exists():
                return cand
    here = pathlib.Path(__file__).resolve().parent
    return here.parent if here.name == "app" else here


ROOT = resolve_root()
BUNDLE_DIR = pathlib.Path(getattr(sys, "_MEIPASS", pathlib.Path(__file__).resolve().parent.parent))
STATIC_DIR = BUNDLE_DIR / "static" if (BUNDLE_DIR / "static").exists() else ROOT / "static"

load_dotenv(ROOT / "config" / ".env")

_shared_env = os.getenv("SEMA_SHARED", "").strip()
SHARED_ROOT = pathlib.Path(_shared_env) if _shared_env else ROOT / "shared"
CONFIG_JSON = ROOT / "config" / "mimi.json"
LEGACY_JSON = ROOT / "config" / "alex.json"
INDEX_DIR = ROOT / "data" / "index"
SOURCES_DIR = ROOT / "data" / "sources"
SHOTS_DIR = ROOT / "data" / "shots"
AUDIO_DIR = ROOT / "data" / "audio"
SKILLS_DIR = ROOT / "data" / "skills"
OUTPUTS_DIR = ROOT / "data" / "outputs"
for _d in (INDEX_DIR, SOURCES_DIR, SHOTS_DIR, AUDIO_DIR, SKILLS_DIR, OUTPUTS_DIR):
    _d.mkdir(parents=True, exist_ok=True)

_STARTER_SKILLS = {
    "teach-and-draw.md": "# Teach & Draw\nWhen teaching or explaining on screen, use `draw` (`step`, `circle`, `arrow`, `stroke`) and `text_overlay` to guide the user visually step-by-step while speaking concisely.\n",
    "brainstorm-genui.md": "# Brainstorm & GenUI\nWhen brainstorming together, generate a crisp interactive HTML widget via `genui` with clickable `[data-ask='...']` options or pros/cons so the user can explore ideas live.\n",
    "web-research.md": "# Web Research\nWhen the `internet` permit is enabled, use `web_search` and `web_fetch` to look up current docs/info and cite sources concisely.\n",
}
for _sname, _stext in _STARTER_SKILLS.items():
    _sp = SKILLS_DIR / _sname
    if not _sp.exists():
        _sp.write_text(_stext, encoding="utf-8")

ACTIVE_PORT: int = 4731

DEFAULT_CONFIG: dict[str, Any] = {
    "name": "Mimi",
    "onboarded": False,
    "accent_color": "#2563EB",
    "llm_model": "qwen2.5:1.5b",
    "deep_model": "qwen3:4b",
    "vision_model": "gemma3:4b",
    # Primary brain: OpenRouter free Nemotron VL Super (key stays in config/.env only).
    # Set provider_mode to "ollama" for 100% offline. Local Ollama is always the fallback.
    "provider_mode": "openrouter",
    "openrouter_model": "nvidia/nemotron-3.5-super-vl:free",
    "ollama_host": os.getenv("OLLAMA_HOST", "http://127.0.0.1:11434"),
    "system_prompt": (
        "You are {name}, a sharp, warm, proactive local personal companion running offline. "
        "Be concise, natural for voice, and remember the user's preferences, projects, and workflows."
    ),
    "temperature": 0.35,
    "max_tokens": 240,
    "kokoro_voice": "af_heart",
    "speech_speed": 1.04,
    "auto_speak": True,
    "stt_engine": "whisper.cpp",
    "use_memory": True,
    "include_screen": False,
    "deep_reasoning": False,
    "confirm_mode": "sensitive",
    "always_on_top": True,
    "window_mode": "studio",
    "hotkey_key": "ralt",
    "hotkey_mode": "hybrid",
    "custom_endpoint": "",
    "custom_api_key": "",
    "obsidian_vault": "",
    "permits": {
        "internet": False,
        "ui_control": True,
        "shell": False,
        "screen_sight": True,
        "memory_write": True,
    },
    "disabled_skills": [],
    "persona": "friend",
    "persona_custom": "",
    "proactive": "gentle",
    "proactive_quiet": "22:00-07:00",
    "proactive_speak": False,
}

_CFG_LOCK = threading.Lock()
_ACTIVITY: deque[dict[str, Any]] = deque(maxlen=60)
_EVENT_SUBS: set[asyncio.Queue] = set()
_LOOP: asyncio.AbstractEventLoop | None = None

_KOKORO = None
_KOKORO_LOCK = threading.Lock()
_SPEAK_STOP = threading.Event()
_SPEAK_THREAD: threading.Thread | None = None

_REC_LOCK = threading.Lock()
_REC_ACTIVE = False
_REC_FRAMES: list[np.ndarray] = []
_REC_STREAM = None
_PARTIAL_THREAD: threading.Thread | None = None
_PARTIAL_CACHE: dict[str, Any] = {"text": "", "end": 0, "start": 0}

_CHAT_HISTORY: list[dict[str, str]] = []
_WINDOW_API: Any = None

MEM = memory_engine.MemoryEngine(ROOT)
PROACT = None
SEMA = sema_protocol.SemaBridge()
OVERLAY = overlay_canvas.ScreenOverlay()
CONFIRM_BROKER = agent_engine.ConfirmationBroker()
_AGENT_STOP = threading.Event()
_AGENT_RUNNING = False


def set_active_port(port: int) -> None:
    global ACTIVE_PORT
    ACTIVE_PORT = int(port)


def load_skills_context(cfg: dict[str, Any]) -> tuple[list[dict[str, Any]], str]:
    disabled = set(cfg.get("disabled_skills") or [])
    items = []
    texts = []
    for p in sorted(SKILLS_DIR.glob("*.md")):
        enabled = p.name not in disabled
        content = p.read_text(encoding="utf-8", errors="ignore")
        items.append({"name": p.name, "enabled": enabled, "content": content})
        if enabled:
            texts.append(f"[{p.name}]\n{content[:500]}")
    return items, "\n".join(texts)


def produce_output_file(filename: str, content: str, to_obsidian: bool = False) -> dict[str, Any]:
    cfg = load_config()
    safe = "".join(c if c.isalnum() or c in "-_. " else "_" for c in pathlib.Path(filename).name).strip() or "output.md"
    vault = pathlib.Path(cfg["obsidian_vault"]) if cfg.get("obsidian_vault") else None
    target_dir = vault if (to_obsidian and vault and vault.exists()) else OUTPUTS_DIR
    dest = target_dir / safe
    dest.write_text(content, encoding="utf-8")
    if safe.lower().endswith((".md", ".txt")):
        MEM.index_text(safe, content, kind="output", importance=1.2)
    return {"name": safe, "path": str(dest), "obsidian": target_dir == vault}


def set_window_api(api: Any) -> None:
    global _WINDOW_API
    _WINDOW_API = api


def load_config() -> dict[str, Any]:
    with _CFG_LOCK:
        cfg = dict(DEFAULT_CONFIG)
        src = CONFIG_JSON if CONFIG_JSON.exists() else (LEGACY_JSON if LEGACY_JSON.exists() else None)
        if src:
            try:
                saved = json.loads(src.read_text(encoding="utf-8"))
                if isinstance(saved, dict):
                    if src == LEGACY_JSON and saved.get("name") == "Alex":
                        saved["name"] = "Mimi"
                        saved["kokoro_voice"] = "af_heart"
                        saved["onboarded"] = False
                    cfg.update(saved)
            except Exception:
                pass
        return cfg


def save_config(patch: dict[str, Any]) -> dict[str, Any]:
    with _CFG_LOCK:
        cfg = dict(DEFAULT_CONFIG)
        if CONFIG_JSON.exists():
            try:
                cfg.update(json.loads(CONFIG_JSON.read_text(encoding="utf-8")))
            except Exception:
                pass
        for k, v in patch.items():
            if k in DEFAULT_CONFIG:
                cfg[k] = v
        CONFIG_JSON.parent.mkdir(parents=True, exist_ok=True)
        CONFIG_JSON.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
        if "accent_color" in patch:
            OVERLAY.set_accent(str(cfg["accent_color"]))
        return cfg


def emit_event(kind: str, label: str, detail: str = "", state: str = "idle", meta: dict[str, Any] | None = None) -> None:
    ev = {
        "id": uuid.uuid4().hex[:8],
        "ts": time.time(),
        "time": time.strftime("%H:%M:%S"),
        "kind": kind,
        "state": state,
        "label": label,
        "detail": detail,
        "meta": meta or {},
    }
    _ACTIVITY.append(ev)
    if _LOOP and _EVENT_SUBS:
        for q in list(_EVENT_SUBS):
            try:
                _LOOP.call_soon_threadsafe(q.put_nowait, ev)
            except Exception:
                pass


def ensure_ollama_running(host: str, wait: bool = True) -> bool:
    try:
        r = httpx.get(f"{host}/api/tags", timeout=1.0)
        if r.status_code == 200:
            return True
    except Exception:
        pass
    ollama_exe = os.getenv("OLLAMA_EXE") or r"C:\Users\Administrator\AppData\Local\Programs\Ollama\ollama.exe"
    if pathlib.Path(ollama_exe).exists():
        env = dict(os.environ)
        env.setdefault("OLLAMA_MODELS", str(SHARED_ROOT / "models" / "ollama"))
        subprocess.Popen([ollama_exe, "serve"], env=env, creationflags=CREATE_NO_WINDOW)
        if wait:
            for _ in range(25):
                time.sleep(0.35)
                try:
                    if httpx.get(f"{host}/api/tags", timeout=1.5).status_code == 200:
                        return True
                except Exception:
                    pass
    return False


def _warmup_background() -> None:
    cfg = load_config()
    OVERLAY.set_accent(cfg.get("accent_color", "#2563EB"))
    OVERLAY.start()
    host = cfg["ollama_host"]
    if ensure_ollama_running(host, wait=True):
        try:
            httpx.post(
                f"{host}/api/generate",
                json={"model": cfg["llm_model"], "prompt": "", "keep_alive": "20m"},
                timeout=30.0,
            )
        except Exception:
            pass
    try:
        get_kokoro()
    except Exception:
        pass


def _idle_sleep_loop() -> None:
    """Periodically consolidate episodic turns into durable memory while idle."""
    while True:
        time.sleep(45)
        try:
            if (time.time() - MEM._last_activity_ts) >= 120:
                cfg = load_config()
                if ensure_ollama_running(cfg["ollama_host"], wait=False):
                    MEM.consolidate_sleep_memory(cfg["ollama_host"], cfg.get("llm_model", "qwen2.5:1.5b"), emit_fn=emit_event)
                # Run any idle-queued background tasks
                for task in MEM.pop_pending_tasks("idle"):
                    _run_queued_task(task)
        except Exception:
            pass


def _run_queued_task(task: dict[str, Any]) -> None:
    goal = task.get("goal", "")
    if not goal:
        return
    cfg = load_config()
    if not ensure_ollama_running(cfg["ollama_host"], wait=True):
        return
    try:
        ctx = MEM.build_context(goal, use_rag=True)
        r = httpx.post(
            f"{cfg['ollama_host']}/api/chat",
            json={
                "model": cfg.get("deep_model") or cfg["llm_model"],
                "messages": [
                    {"role": "system", "content": f"You are {cfg['name']}. Complete this queued task concisely.\n{ctx}"},
                    {"role": "user", "content": goal},
                ],
                "stream": False,
                "options": {"num_ctx": 2048, "num_predict": 260, "num_thread": 4},
            },
            timeout=90.0,
        )
        ans = ((r.json().get("message") or {}).get("content") or "").strip()
        if ans:
            MEM.record_episode("assistant", f"[Queued task: {goal}] {ans}", kind="task")
            emit_event("WAKE_BRIEF", ans, state="idle")
    except Exception:
        pass


def on_power_suspend() -> None:
    """Called when laptop lid closes / Windows enters sleep."""
    try:
        stop_speaking()
        _AGENT_STOP.set()
        CONFIRM_BROKER.resolve(None, False)
        OVERLAY.clear()
        MEM.update_profile({"last_sleep_ts": time.time()})
        cfg = load_config()
        MEM.consolidate_sleep_memory(cfg["ollama_host"], cfg.get("llm_model", "qwen2.5:1.5b"))
    except Exception:
        pass


def on_power_resume() -> None:
    """Called when laptop wakes from lid-open / sleep."""
    def _resume() -> None:
        time.sleep(2.5)
        cfg = load_config()
        if ensure_ollama_running(cfg["ollama_host"], wait=True):
            try:
                httpx.post(f"{cfg['ollama_host']}/api/generate", json={"model": cfg["llm_model"], "prompt": "", "keep_alive": "20m"}, timeout=30.0)
            except Exception:
                pass
            MEM.consolidate_sleep_memory(cfg["ollama_host"], cfg.get("llm_model", "qwen2.5:1.5b"), emit_fn=emit_event)
            for task in MEM.pop_pending_tasks("wake"):
                _run_queued_task(task)
        prof = MEM.get_profile()
        who = f" {prof['user_name']}" if prof.get("user_name") else ""
        emit_event("STATUS", f"Welcome back{who}", state="idle")

    threading.Thread(target=_resume, daemon=True).start()


def _pick_kokoro_paths() -> tuple[pathlib.Path, pathlib.Path]:
    models = [
        pathlib.Path(os.getenv("KOKORO_MODEL", "")),
        ROOT / "models" / "kokoro" / "kokoro-v1.0.onnx",
        SHARED_ROOT / "models" / "kokoro-onnx" / "kokoro-v1.0.onnx",
        ROOT / "models" / "kokoro" / "kokoro-v1.0.int8.onnx",
        SHARED_ROOT / "models" / "kokoro-onnx" / "kokoro-v1.0.int8.onnx",
    ]
    voices = [
        pathlib.Path(os.getenv("KOKORO_VOICES", "")),
        ROOT / "models" / "kokoro" / "voices-v1.0.bin",
        SHARED_ROOT / "models" / "kokoro-onnx" / "voices-v1.0.bin",
    ]
    m = next((p for p in models if str(p) and p.is_file()), None)
    v = next((p for p in voices if str(p) and p.is_file()), None)
    if not m or not v:
        raise FileNotFoundError("Kokoro ONNX model or voices-v1.0.bin not found.")
    return m, v


def get_kokoro():
    global _KOKORO
    with _KOKORO_LOCK:
        if _KOKORO is None:
            from kokoro_onnx import Kokoro

            m, v = _pick_kokoro_paths()
            _KOKORO = Kokoro(str(m), str(v))
        return _KOKORO


def stop_speaking() -> None:
    _SPEAK_STOP.set()
    try:
        import sounddevice as sd

        sd.stop()
    except Exception:
        pass


def speak_text(text: str, voice: str | None = None, speed: float | None = None) -> None:
    global _SPEAK_THREAD
    clean = " ".join(text.replace("*", "").replace("#", "").replace("`", "").split())
    if not clean:
        return
    cfg = load_config()
    v = voice or cfg["kokoro_voice"]
    spd = float(speed or cfg["speech_speed"])
    stop_speaking()
    _SPEAK_STOP.clear()

    def _run() -> None:
        try:
            import sounddevice as sd
            import soundfile as sf

            k = get_kokoro()
            avail = k.get_voices()
            use_voice = v if v in avail else ("af_heart" if "af_heart" in avail else sorted(avail)[0])
            emit_event("VOICE", "Speaking…", state="speaking")
            # Sentence-streamed speech: the first sentence plays as soon as it is
            # synthesized instead of waiting for the whole reply to render.
            import re as _re

            parts = [p.strip() for p in _re.split(r"(?<=[.!?])\s+", clean[:1200]) if p.strip()]
            chunks: list[str] = []
            buf = ""
            for part in parts:
                buf = f"{buf} {part}".strip()
                if len(buf.split()) >= 10:
                    chunks.append(buf)
                    buf = ""
            if buf:
                chunks.append(buf)
            if not chunks:
                chunks = [clean[:1200]]
            played: list = []
            sr = 24000
            for chunk in chunks:
                if _SPEAK_STOP.is_set():
                    return
                samples, sr = k.create(chunk, voice=use_voice, speed=spd, lang="en-us")
                if _SPEAK_STOP.is_set():
                    return
                played.append(np.asarray(samples, dtype=np.float32))
                sd.play(samples, sr)
                sd.wait()
            if played and not _SPEAK_STOP.is_set():
                sf.write(str(AUDIO_DIR / "last-reply.wav"), np.concatenate(played), sr)
            if not _SPEAK_STOP.is_set():
                emit_event("VOICE", "Ready", state="idle")
        except Exception as exc:
            emit_event("ERROR", friendly_error(exc, "speaking"), state="idle")
            emit_event("VOICE", "I could not speak that out loud, but the text is on screen.", state="idle")

    _SPEAK_THREAD = threading.Thread(target=_run, daemon=True)
    _SPEAK_THREAD.start()


def _read_source_file(path: pathlib.Path) -> str:
    if path.suffix.lower() == ".pdf":
        from pypdf import PdfReader

        return "\n".join((page.extract_text() or "") for page in PdfReader(str(path)).pages)
    return path.read_text(encoding="utf-8", errors="ignore")


def index_source_file(path: pathlib.Path) -> int:
    text = _read_source_file(path)
    return MEM.index_text(path.name, text, kind="doc", importance=1.1)


def save_learned_skill(app_name: str, recipe: str) -> None:
    p = SOURCES_DIR / "learned-skills.md"
    line = f"\n## {app_name} ({time.strftime('%Y-%m-%d %H:%M')})\n{recipe.strip()}\n"
    with open(p, "a", encoding="utf-8") as f:
        f.write(line)
    MEM.index_text(p.name, p.read_text(encoding="utf-8", errors="ignore"), kind="skill", importance=1.5)


def capture_screen_bytes(max_dim: int = 960) -> tuple[bytes, tuple[int, int]]:
    import mss
    from PIL import Image

    grabber = getattr(mss, "MSS", None) or mss.mss
    with grabber() as s:
        mon = s.monitors[1] if len(s.monitors) > 1 else s.monitors[0]
        shot = s.grab(mon)
        img = Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
    img.thumbnail((max_dim, max_dim))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=80)
    raw = buf.getvalue()
    (SHOTS_DIR / "latest.jpg").write_bytes(raw)
    return raw, img.size


def transcribe_wav(wav_path: pathlib.Path, engine: str = "whisper.cpp") -> str:
    if engine == "sherpa-sw-en":
        sherpa_dir = pathlib.Path(os.getenv("SHERPA_WHISPER_DIR", "") or SHARED_ROOT / "models" / "sherpa-whisper")
        media_py = pathlib.Path(os.getenv("SHERPA_PYTHON", "") or SHARED_ROOT / "venvs" / "media-audio" / "Scripts" / "python.exe")
        if sherpa_dir.exists() and media_py.exists():
            script = (
                "import sherpa_onnx, soundfile as sf; "
                f"d=r'{sherpa_dir}'; "
                "r=sherpa_onnx.OfflineRecognizer.from_whisper("
                "encoder=d+'\\\\small-encoder.int8.onnx',"
                "decoder=d+'\\\\small-decoder.int8.onnx',"
                "tokens=d+'\\\\small-tokens.txt',language='',task='transcribe'); "
                f"s,sr=sf.read(r'{wav_path}',dtype='float32'); "
                "st=r.create_stream(); st.accept_waveform(sr,s); r.decode_stream(st); "
                "print(st.result.text.strip())"
            )
            p = subprocess.run([str(media_py), "-c", script], check=True, capture_output=True, text=True, creationflags=CREATE_NO_WINDOW)
            return p.stdout.strip()

    wcpp = pathlib.Path(os.getenv("WHISPER_CPP_EXE", str(SHARED_ROOT / "tools" / "whisper-cpp" / "Release" / "whisper-cli.exe")))
    model = pathlib.Path(os.getenv("WHISPER_CPP_MODEL", str(SHARED_ROOT / "models" / "whisper-cpp" / "ggml-base.en-q5_1.bin")))
    if not wcpp.exists() or not model.exists():
        raise FileNotFoundError("whisper.cpp binary or model not found.")
    p = subprocess.run(
        [str(wcpp), "-m", str(model), "-f", str(wav_path), "-t", "4", "-bs", "1", "-bo", "1", "-nt"],
        check=True,
        capture_output=True,
        text=True,
        creationflags=CREATE_NO_WINDOW,
    )
    out = " ".join(ln.strip() for ln in p.stdout.splitlines() if ln.strip())
    return "" if out in ("[BLANK_AUDIO]", "(blank audio)") else out


def _transcribe_frames(frames: list, engine: str, wav_name: str = "mic-partial.wav") -> str:
    """Write frames to a wav and transcribe. Used live (partials) and on stop."""
    import soundfile as sf

    if not frames:
        return ""
    audio = np.concatenate(frames, axis=0)
    wav_path = AUDIO_DIR / wav_name
    sf.write(str(wav_path), audio, 16000, subtype="PCM_16")
    return transcribe_wav(wav_path, engine)


def _partial_loop() -> None:
    """While recording, transcribe the recent audio about once a second and
    stream TRANSCRIPT_PARTIAL events so words appear live as you speak."""
    last_text = ""
    while _REC_ACTIVE:
        time.sleep(0.9)
        if not _REC_ACTIVE:
            break
        with _REC_LOCK:
            frames = list(_REC_FRAMES)
        total = sum(len(f) for f in frames)
        if total < 16000 * 1.2:
            continue
        # Bound the cost: transcribe the most recent 16 seconds.
        window = []
        acc = 0
        for f in reversed(frames):
            window.append(f)
            acc += len(f)
            if acc >= 16000 * 16:
                break
        window.reverse()
        try:
            cfg = load_config()
            text = _transcribe_frames(window, cfg.get("stt_engine", "whisper.cpp"))
        except Exception:
            continue
        text = text.strip()
        _PARTIAL_CACHE["text"] = text
        _PARTIAL_CACHE["end"] = total
        _PARTIAL_CACHE["start"] = total - acc
        if text and text != last_text:
            last_text = text
            emit_event("TRANSCRIPT_PARTIAL", text, state="listening")


def start_recording() -> str:
    global _REC_ACTIVE, _REC_FRAMES, _REC_STREAM, _PARTIAL_THREAD
    import sounddevice as sd

    stop_speaking()
    _PARTIAL_CACHE.update({"text": "", "end": 0, "start": 0})
    with _REC_LOCK:
        if _REC_ACTIVE:
            return "already_recording"
        _REC_FRAMES = []

        def _cb(indata, frames, time_info, status):
            if _REC_ACTIVE:
                _REC_FRAMES.append(indata.copy())

        stream = None
        try:
            stream = sd.InputStream(samplerate=16000, channels=1, dtype="float32", callback=_cb)
            stream.start()
        except Exception as exc:
            # Never leave _REC_ACTIVE stuck: voice must work again next press.
            _REC_ACTIVE = False
            _REC_STREAM = None
            _REC_FRAMES = []
            try:
                if stream is not None:
                    stream.close()
            except Exception:
                pass
            emit_event("ERROR", friendly_error(exc, "listening"), state="idle")
            return "error"
        _REC_STREAM = stream
        _REC_ACTIVE = True
    emit_event("STT", "Listening…", state="listening")
    _PARTIAL_THREAD = threading.Thread(target=_partial_loop, daemon=True)
    _PARTIAL_THREAD.start()
    return "recording"


def stop_recording(auto_send: bool = False) -> str:
    global _REC_ACTIVE, _REC_STREAM, _REC_FRAMES
    with _REC_LOCK:
        if not _REC_ACTIVE:
            return ""
        _REC_ACTIVE = False
        stream, _REC_STREAM = _REC_STREAM, None
        frames, _REC_FRAMES = _REC_FRAMES, []
    if stream is not None:
        try:
            stream.stop()
        except Exception:
            pass
        try:
            stream.close()
        except Exception:
            pass
    if not frames:
        emit_event("STT", "Ready", state="idle")
        return ""
    cfg = load_config()
    emit_event("STT", "Listening back...", state="thinking")
    # Fast path: if the last live partial already covered this utterance from
    # the start and almost to the end, reuse it instead of transcribing again.
    total_samples = sum(len(f) for f in frames)
    if (
        _PARTIAL_CACHE.get("text")
        and _PARTIAL_CACHE.get("start", 1) == 0
        and total_samples - int(_PARTIAL_CACHE.get("end", 0)) <= 24000
    ):
        text = str(_PARTIAL_CACHE["text"])
    else:
        try:
            text = _transcribe_frames(frames, cfg.get("stt_engine", "whisper.cpp"), "mic-raw.wav")
        except Exception as exc:
            emit_event("ERROR", friendly_error(exc, "listening back"), state="idle")
            return ""

    low = text.lower().strip(" .!?,")
    if CONFIRM_BROKER._pending and low:
        if any(w in low for w in ("yes", "confirm", "go", "approve", "do it", "okay", "ok", "ndio")):
            CONFIRM_BROKER.resolve(None, True)
            emit_event("CONFIRM", "Confirmed by voice", state="acting")
            return text
        if any(w in low for w in ("no", "cancel", "stop", "don't", "abort", "hapana")):
            CONFIRM_BROKER.resolve(None, False)
            emit_event("CONFIRM", "Cancelled by voice", state="idle")
            return text

    if auto_send and text:
        emit_event("HOTKEY_TRANSCRIPT", text, state="thinking", meta={"auto_send": True})
    else:
        emit_event("STT", "Ready", state="idle")
    return text


app = FastAPI(title="Mimi Local Companion")
if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


def friendly_error(exc: BaseException, what: str = "that") -> str:
    """Turn any exception into one short, human sentence. The full trace goes to logs/mimi-errors.log."""
    import traceback

    try:
        LOGS_DIR = ROOT / "logs"
        LOGS_DIR.mkdir(parents=True, exist_ok=True)
        with open(LOGS_DIR / "mimi-errors.log", "a", encoding="utf-8") as fh:
            fh.write(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {what}: {type(exc).__name__}: {exc}\n")
            fh.write("".join(traceback.format_exception(type(exc), exc, exc.__traceback__)[-3:]) + "\n")
    except Exception:
        pass
    name = type(exc).__name__
    text = str(exc).lower()
    if isinstance(exc, (httpx.ConnectError, httpx.ConnectTimeout)) or "connection" in text and "refused" in text:
        return "My local brain is not running yet. I am waking it up, please try again in a few seconds."
    if isinstance(exc, (httpx.ReadTimeout, httpx.TimeoutException, TimeoutError)):
        return "That took longer than expected. The model may still be loading, so try once more."
    status_code = getattr(getattr(exc, "response", None), "status_code", None)
    if status_code == 429 or "429" in text or "rate limit" in text or "rate-limited" in text:
        return "My cloud brain is rate-limited right now (free models get busy). I switched to your local brain, please try again."
    if status_code in (401, 403) or "401" in text or "403" in text and "openrouter" in text:
        return "My cloud brain rejected the key. Check OPENROUTER_API_KEY in config/.env, or switch to Local in Settings, then Models."
    if (status_code == 404) or ("not found" in text and "model" in text):
        return "That model is not installed yet. Open Settings, then Models, to pick one that is."
    if isinstance(exc, MemoryError) or "out of memory" in text or "insufficient memory" in text:
        return "Not enough free memory for that. Close a few heavy apps or switch to the fast model."
    if isinstance(exc, PermissionError):
        return "Windows blocked that. I need permission to do it."
    if isinstance(exc, FileNotFoundError):
        return "I could not find a file I need. Check Settings, then Memory."
    return f"Something went wrong while doing {what}. I logged the details, and you can try again."

@app.on_event("startup")
async def _on_startup() -> None:
    global _LOOP
    _LOOP = asyncio.get_running_loop()
    threading.Thread(target=_warmup_background, daemon=True).start()
    threading.Thread(target=_idle_sleep_loop, daemon=True).start()
    global PROACT
    PROACT = proactive.Proactive(load_config, MEM, emit_event, speak_text)
    PROACT.start()


class ChatReq(BaseModel):
    message: str
    include_screen: bool | None = None
    use_memory: bool | None = None
    speak: bool | None = None
    deep: bool | None = None
    reset: bool = False


class OnboardReq(BaseModel):
    user_name: str = ""
    name: str = "Mimi"
    accent_color: str = "#2563EB"
    kokoro_voice: str = "af_heart"
    focus_note: str = ""


class TaskReq(BaseModel):
    goal: str
    trigger: str = "wake"


class AgentReq(BaseModel):
    goal: str


class ConfirmReq(BaseModel):
    confirm_id: str | None = None
    approved: bool


class PullReq(BaseModel):
    model: str


class NoteReq(BaseModel):
    title: str
    content: str


@app.get("/")
def home() -> HTMLResponse:
    index = STATIC_DIR / "index.html"
    if not index.exists():
        return HTMLResponse("<h1>Missing static/index.html</h1>", status_code=500)
    # WebView2 aggressively caches; never serve a stale shell after an update.
    return HTMLResponse(
        index.read_text(encoding="utf-8"),
        headers={"Cache-Control": "no-cache, no-store, must-revalidate", "Pragma": "no-cache", "Expires": "0"},
    )


@app.get("/api/status")
def api_status() -> dict[str, Any]:
    import psutil

    cfg = load_config()
    ensure_ollama_running(cfg["ollama_host"], wait=False)
    vm = psutil.virtual_memory()
    ollama_ok = False
    models: list[dict[str, Any]] = []
    try:
        r = httpx.get(f"{cfg['ollama_host']}/api/tags", timeout=2.0)
        if r.status_code == 200:
            ollama_ok = True
            for m in r.json().get("models", []):
                name = m["name"]
                models.append({
                    "name": name,
                    "size_gb": round(m.get("size", 0) / (1024**3), 2),
                    "vision": any(v in name.lower() for v in ("gemma3", "llava", "qwen2.5vl", "qwen2-vl", "moondream", "minicpm")),
                })
    except Exception:
        pass

    voices = ["af_heart", "af_bella", "af_sky", "am_michael", "am_adam", "bm_george"]
    try:
        if _KOKORO is not None:
            voices = sorted(_KOKORO.get_voices())
    except Exception:
        pass

    docs = [p.name for p in sorted(SOURCES_DIR.iterdir()) if p.is_file()]
    return {
        "name": cfg["name"],
        "openrouter": llm_provider.status_info(cfg),
        "ollama_ok": ollama_ok,
        "models": models,
        "voices": voices,
        "docs": docs,
        "ram_free_gb": round(vm.available / (1024**3), 1),
        "ram_total_gb": round(vm.total / (1024**3), 1),
        "config": cfg,
        "profile": MEM.get_profile(),
        "tasks": MEM.list_tasks(),
        "skills": load_skills_context(cfg)[0],
        "sema": SEMA.status(),
        "port": ACTIVE_PORT,
    }


@app.get("/api/sema/status")
def api_sema_status() -> dict[str, Any]:
    return SEMA.status()


@app.post("/api/sema/analyze")
def api_sema_analyze(body: dict[str, Any]) -> dict[str, Any]:
    text = str(body.get("text", "")).strip()
    if not text:
        raise HTTPException(status_code=400, detail="Text required")
    return SEMA.prepare_context(text)


@app.get("/api/skills")
def api_skills() -> dict[str, Any]:
    cfg = load_config()
    items, _ = load_skills_context(cfg)
    return {"skills": items}


@app.post("/api/skills")
def api_skills_save(body: dict[str, Any]) -> dict[str, Any]:
    cfg = load_config()
    if "name" in body and "content" in body:
        fname = "".join(c if c.isalnum() or c in "-_." else "_" for c in str(body["name"]).strip()) or "skill"
        if not fname.endswith(".md"):
            fname += ".md"
        (SKILLS_DIR / fname).write_text(str(body["content"]), encoding="utf-8")
    if "toggle" in body:
        disabled = set(cfg.get("disabled_skills") or [])
        tname = str(body["toggle"])
        if tname in disabled:
            disabled.remove(tname)
        else:
            disabled.add(tname)
        cfg = save_config({"disabled_skills": sorted(disabled)})
    items, _ = load_skills_context(cfg)
    return {"skills": items}


@app.get("/api/integrations")
def api_integrations() -> dict[str, Any]:
    mcp_path = str(ROOT / "app" / "mcp_server.py")
    py_path = str(ROOT / "venv" / "Scripts" / "python.exe")
    mcp_json = {
        "mcpServers": {
            "mimi": {
                "command": py_path,
                "args": [mcp_path],
                "env": {"MIMI_ROOT": str(ROOT), "MIMI_API_URL": f"http://127.0.0.1:{ACTIVE_PORT}"},
            }
        }
    }
    return {
        "openai_base_url": f"http://127.0.0.1:{ACTIVE_PORT}/v1",
        "api_base": f"http://127.0.0.1:{ACTIVE_PORT}",
        "mcp_config": mcp_json,
        "mcp_tools": ["mimi_recall", "mimi_remember", "mimi_speak", "mimi_queue_task", "mimi_overlay_note"],
    }


@app.post("/v1/chat/completions")
def api_openai_compat(body: dict[str, Any]) -> dict[str, Any]:
    """OpenAI-compatible endpoint so external IDEs/agents can talk to Mimi + her RAG memory."""
    cfg = load_config()
    msgs = list(body.get("messages") or [])
    last_user = next((m.get("content", "") for m in reversed(msgs) if m.get("role") == "user"), "")
    ctx = MEM.build_context(str(last_user), use_rag=True)
    if ctx:
        msgs = [{"role": "system", "content": f"Mimi memory context:\n{ctx}"}] + msgs

    custom_ep = (cfg.get("custom_endpoint") or "").strip().rstrip("/")
    model = str(body.get("model") or cfg["llm_model"])
    if custom_ep:
        headers = {"Authorization": f"Bearer {cfg.get('custom_api_key', '')}"}
        r = httpx.post(f"{custom_ep}/chat/completions", json={"model": model, "messages": msgs}, headers=headers, timeout=120.0)
        r.raise_for_status()
        return r.json()

    if llm_provider.use_openrouter(cfg):
        try:
            r = httpx.post(
                f"{llm_provider.OPENROUTER_BASE}/chat/completions",
                json={
                    "model": llm_provider.openrouter_model(cfg),
                    "messages": msgs,
                    "temperature": body.get("temperature", cfg["temperature"]),
                },
                headers=llm_provider.openrouter_headers(cfg),
                timeout=120.0,
            )
            if r.status_code == 200:
                return r.json()
            raise RuntimeError(f"OpenRouter HTTP {r.status_code}: {r.text[:200]}")
        except Exception:
            pass  # fall through to local Ollama below

    ensure_ollama_running(cfg["ollama_host"], wait=True)
    r = httpx.post(
        f"{cfg['ollama_host']}/v1/chat/completions",
        json={"model": model, "messages": msgs, "temperature": body.get("temperature", cfg["temperature"])},
        timeout=120.0,
    )
    r.raise_for_status()
    return r.json()


@app.post("/api/onboard")
def api_onboard(req: OnboardReq) -> dict[str, Any]:
    cfg = save_config({
        "name": req.name.strip() or "Mimi",
        "accent_color": req.accent_color or "#2563EB",
        "kokoro_voice": req.kokoro_voice or "af_heart",
        "onboarded": True,
    })
    patch: dict[str, Any] = {}
    if req.user_name.strip():
        patch["user_name"] = req.user_name.strip()
    if req.focus_note.strip():
        patch["projects"] = [req.focus_note.strip()]
        MEM.index_text("user-focus.md", f"User focus: {req.focus_note.strip()}", kind="memory", importance=1.5)
    prof = MEM.update_profile(patch) if patch else MEM.get_profile()
    return {"config": cfg, "profile": prof}


@app.get("/api/memory/state")
def api_memory_state() -> dict[str, Any]:
    return {"profile": MEM.get_profile(), "tasks": MEM.list_tasks()}


@app.post("/api/memory/consolidate")
def api_memory_consolidate() -> dict[str, Any]:
    cfg = load_config()
    ensure_ollama_running(cfg["ollama_host"], wait=True)
    return MEM.consolidate_sleep_memory(cfg["ollama_host"], cfg.get("llm_model", "qwen2.5:1.5b"), emit_fn=emit_event)


@app.post("/api/tasks/add")
def api_tasks_add(req: TaskReq) -> dict[str, Any]:
    return MEM.add_task(req.goal, req.trigger)


@app.get("/api/config")
def api_get_config() -> dict[str, Any]:
    return load_config()


@app.post("/api/config")
def api_set_config(patch: dict[str, Any]) -> dict[str, Any]:
    cfg = save_config(patch)
    if _WINDOW_API is not None:
        if "always_on_top" in patch:
            _WINDOW_API.set_on_top(bool(cfg["always_on_top"]))
        if "window_mode" in patch:
            _WINDOW_API.set_window_mode(str(cfg["window_mode"]))
    return cfg


@app.get("/api/events")
async def api_events():
    q: asyncio.Queue = asyncio.Queue(maxsize=100)
    _EVENT_SUBS.add(q)

    async def gen():
        try:
            while True:
                try:
                    ev = await asyncio.wait_for(q.get(), timeout=15.0)
                    yield f"data: {json.dumps(ev)}\n\n"
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
        finally:
            _EVENT_SUBS.discard(q)

    return StreamingResponse(gen(), media_type="text/event-stream")


@app.post("/api/window/show")
def api_window_show() -> dict[str, Any]:
    if _WINDOW_API is not None:
        return _WINDOW_API.show_window("studio")
    return {"ok": False}


@app.post("/api/open_path")
def api_open_path(body: dict[str, Any]) -> dict[str, Any]:
    raw_p = pathlib.Path(str(body.get("path", ""))).resolve()
    cfg = load_config()
    allowed_roots = [ROOT.resolve()]
    if cfg.get("obsidian_vault"):
        allowed_roots.append(pathlib.Path(cfg["obsidian_vault"]).resolve())
    if not raw_p.exists() or not any(raw_p == r or r in raw_p.parents for r in allowed_roots):
        raise HTTPException(status_code=403, detail="Path not allowed or missing")
    if body.get("reveal"):
        subprocess.Popen(["explorer", "/select,", str(raw_p)])
    else:
        os.startfile(str(raw_p))  # noqa: S606
    return {"opened": str(raw_p)}


@app.post("/api/chat/reset")
def api_chat_reset() -> dict[str, str]:
    _CHAT_HISTORY.clear()
    return {"status": "ok"}


@app.post("/api/chat/stream")
async def api_chat_stream(req: ChatReq):
    cfg = load_config()
    if req.reset:
        _CHAT_HISTORY.clear()

    use_screen = cfg["include_screen"] if req.include_screen is None else req.include_screen
    use_mem = cfg["use_memory"] if req.use_memory is None else req.use_memory
    do_speak = cfg["auto_speak"] if req.speak is None else req.speak
    use_deep = cfg["deep_reasoning"] if req.deep is None else req.deep
    host = cfg["ollama_host"]
    model = cfg["vision_model"] if use_screen else (cfg["deep_model"] if use_deep else cfg["llm_model"])

    images_b64: list[str] = []
    if use_screen:
        try:
            raw, _ = capture_screen_bytes(960)
            images_b64.append(base64.b64encode(raw).decode("ascii"))
        except Exception:
            pass

    ctx_block = MEM.build_context(req.message, use_rag=use_mem)
    is_sw = sema_protocol.looks_swahili(req.message)
    if is_sw and not use_screen and not use_deep:
        # Use Gemma3 4B for Swahili turns so Swahili grammar stays natural alongside Sema grounding
        model = cfg["vision_model"]
    sema_ctx = SEMA.prepare_context(req.message) if is_sw else {}
    system_msg = cfg["system_prompt"].replace("{name}", cfg.get("name", "Mimi"))
    system_msg += "\n\n" + adapt.persona_prompt(cfg) + "\n" + adapt.GUARD
    _adapt_note = adapt.note(MEM.get_profile())
    if _adapt_note:
        system_msg += "\n" + _adapt_note
    if ctx_block:
        system_msg += f"\n\nMemory context:\n{ctx_block}"
    if sema_ctx.get("grounding_note"):
        system_msg += f"\n\n[Zamadam grounding]\n{sema_ctx['grounding_note']}"
        m_info = (sema_ctx.get("sys1") or {}).get("mode") or {}
        if m_info:
            emit_event("SEMA", "Reading your Swahili...", state="thinking")

    user_entry: dict[str, Any] = {"role": "user", "content": req.message}
    if images_b64:
        user_entry["images"] = images_b64

    messages = [{"role": "system", "content": system_msg}] + _CHAT_HISTORY[-8:] + [user_entry]
    MEM.record_episode("user", req.message, kind="chat")
    try:
        adapt.observe(MEM, req.message, is_sw)
    except Exception:
        pass

    async def _ollama_stream(state: dict, full_reply: list[str]):
        """Local Ollama NDJSON stream, yielded in Mimi's token/think protocol."""
        ensure_ollama_running(host, wait=True)
        state["model"] = model
        payload = {
            "model": model,
            "messages": messages,
            "stream": True,
            "keep_alive": "20m",
            "options": {
                "temperature": float(cfg["temperature"]),
                "num_predict": max(640, int(cfg["max_tokens"]) * 3) if use_deep else int(cfg["max_tokens"]),
                "num_ctx": 2048,
                "num_thread": 4,
            },
        }
        in_think = False
        pending = ""
        async with httpx.AsyncClient(timeout=180.0) as client:
            async with client.stream("POST", f"{host}/api/chat", json=payload) as resp:
                if resp.status_code != 200:
                    err_txt = (await resp.aread()).decode("utf-8", errors="ignore")
                    raise RuntimeError(f"Ollama HTTP {resp.status_code}: {err_txt}")
                async for line in resp.aiter_lines():
                    if not line:
                        continue
                    chunk = json.loads(line)
                    msg_obj = chunk.get("message") or {}
                    th_tok = msg_obj.get("thinking", "")
                    if th_tok:
                        state["tokens"] += 1
                        state["yielded"] = True
                        yield f"data: {json.dumps({'type': 'think', 'text': th_tok})}\n\n"
                    tok = msg_obj.get("content", "")
                    if tok:
                        state["tokens"] += 1
                        pending += tok
                        while pending:
                            if not in_think:
                                idx = pending.find("<think>")
                                if idx != -1:
                                    before = pending[:idx]
                                    if before:
                                        full_reply.append(before)
                                        state["yielded"] = True
                                        yield f"data: {json.dumps({'type': 'token', 'text': before})}\n\n"
                                    pending = pending[idx + 7:]
                                    in_think = True
                                    continue
                                safe_len = max(0, len(pending) - 7) if "<" in pending[-7:] else len(pending)
                                if safe_len:
                                    out_tok = pending[:safe_len]
                                    pending = pending[safe_len:]
                                    full_reply.append(out_tok)
                                    state["yielded"] = True
                                    yield f"data: {json.dumps({'type': 'token', 'text': out_tok})}\n\n"
                                break
                            else:
                                idx = pending.find("</think>")
                                if idx != -1:
                                    th = pending[:idx]
                                    if th:
                                        state["yielded"] = True
                                        yield f"data: {json.dumps({'type': 'think', 'text': th})}\n\n"
                                    pending = pending[idx + 8:]
                                    in_think = False
                                    continue
                                safe_len = max(0, len(pending) - 8) if "<" in pending[-8:] else len(pending)
                                if safe_len:
                                    th = pending[:safe_len]
                                    pending = pending[safe_len:]
                                    state["yielded"] = True
                                    yield f"data: {json.dumps({'type': 'think', 'text': th})}\n\n"
                                break
                    if chunk.get("done"):
                        break
        if pending:
            state["yielded"] = True
            if in_think:
                yield f"data: {json.dumps({'type': 'think', 'text': pending})}\n\n"
            else:
                full_reply.append(pending)
                yield f"data: {json.dumps({'type': 'token', 'text': pending})}\n\n"

    async def _openrouter_stream(state: dict, full_reply: list[str]):
        """OpenRouter (Nemotron VL Super free) SSE stream in the same protocol."""
        or_model = llm_provider.openrouter_model(cfg)
        state["model"] = or_model
        or_messages: list[dict[str, Any]] = []
        for m in messages:
            if m is user_entry and images_b64:
                parts: list[dict[str, Any]] = [{"type": "text", "text": req.message}]
                for b64 in images_b64:
                    parts.append({"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}})
                or_messages.append({"role": "user", "content": parts})
            elif m is user_entry:
                or_messages.append({"role": "user", "content": req.message})
            else:
                or_messages.append(m)
        payload = {
            "model": or_model,
            "messages": or_messages,
            "stream": True,
            "temperature": float(cfg["temperature"]),
            "max_tokens": max(640, int(cfg["max_tokens"]) * 3) if use_deep else int(cfg["max_tokens"]),
        }
        in_think = False
        pending = ""
        async with httpx.AsyncClient(timeout=180.0) as client:
            async with client.stream(
                "POST",
                f"{llm_provider.OPENROUTER_BASE}/chat/completions",
                json=payload,
                headers=llm_provider.openrouter_headers(cfg),
            ) as resp:
                if resp.status_code != 200:
                    err_txt = (await resp.aread()).decode("utf-8", errors="ignore")
                    raise RuntimeError(f"OpenRouter HTTP {resp.status_code}: {err_txt}")
                async for line in resp.aiter_lines():
                    if not line or not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        break
                    try:
                        chunk = json.loads(data)
                    except Exception:
                        continue
                    if chunk.get("error"):
                        raise RuntimeError(f"OpenRouter error: {str(chunk.get('error'))[:200]}")
                    choices = chunk.get("choices") or []
                    if not choices:
                        continue
                    delta = choices[0].get("delta") or {}
                    th_tok = delta.get("reasoning_content") or delta.get("reasoning") or ""
                    if th_tok:
                        state["tokens"] += 1
                        state["yielded"] = True
                        yield f"data: {json.dumps({'type': 'think', 'text': th_tok})}\n\n"
                    tok = delta.get("content") or ""
                    if isinstance(tok, list):
                        tok = "".join(p.get("text", "") for p in tok if isinstance(p, dict))
                    if tok:
                        state["tokens"] += 1
                        pending += str(tok)
                        while pending:
                            if not in_think:
                                idx = pending.find("<think>")
                                if idx != -1:
                                    before = pending[:idx]
                                    if before:
                                        full_reply.append(before)
                                        state["yielded"] = True
                                        yield f"data: {json.dumps({'type': 'token', 'text': before})}\n\n"
                                    pending = pending[idx + 7:]
                                    in_think = True
                                    continue
                                safe_len = max(0, len(pending) - 7) if "<" in pending[-7:] else len(pending)
                                if safe_len:
                                    out_tok = pending[:safe_len]
                                    pending = pending[safe_len:]
                                    full_reply.append(out_tok)
                                    state["yielded"] = True
                                    yield f"data: {json.dumps({'type': 'token', 'text': out_tok})}\n\n"
                                break
                            else:
                                idx = pending.find("</think>")
                                if idx != -1:
                                    th = pending[:idx]
                                    if th:
                                        state["yielded"] = True
                                        yield f"data: {json.dumps({'type': 'think', 'text': th})}\n\n"
                                    pending = pending[idx + 8:]
                                    in_think = False
                                    continue
                                safe_len = max(0, len(pending) - 8) if "<" in pending[-8:] else len(pending)
                                if safe_len:
                                    th = pending[:safe_len]
                                    pending = pending[safe_len:]
                                    state["yielded"] = True
                                    yield f"data: {json.dumps({'type': 'think', 'text': th})}\n\n"
                                break
        if pending:
            state["yielded"] = True
            if in_think:
                yield f"data: {json.dumps({'type': 'think', 'text': pending})}\n\n"
            else:
                full_reply.append(pending)
                yield f"data: {json.dumps({'type': 'token', 'text': pending})}\n\n"

    async def event_stream():
        t0 = time.time()
        full_reply: list[str] = []
        state: dict[str, Any] = {"tokens": 0, "yielded": False, "model": model}
        emit_event("THOUGHT", "Thinking...", state="thinking")
        try:
            if llm_provider.use_openrouter(cfg):
                # Free-tier providers occasionally drop a stream before the first
                # token: retry once, then fall back to the local brain.
                for attempt in range(2):
                    try:
                        state["yielded"] = False
                        state["tokens"] = 0
                        full_reply.clear()
                        async for ev in _openrouter_stream(state, full_reply):
                            yield ev
                        break
                    except Exception as exc:
                        if state["yielded"]:
                            raise
                        friendly_error(exc, "the cloud brain")
                        if attempt == 0:
                            continue
                        emit_event("BRAIN", "Cloud brain was busy, using your local brain instead.", state="thinking")
                        full_reply.clear()
                        async for ev in _ollama_stream(state, full_reply):
                            yield ev
            else:
                async for ev in _ollama_stream(state, full_reply):
                    yield ev
            reply_text = "".join(full_reply).strip()
            dt = max(0.01, time.time() - t0)
            _CHAT_HISTORY.append({"role": "user", "content": req.message})
            _CHAT_HISTORY.append({"role": "assistant", "content": reply_text})
            MEM.record_episode("assistant", reply_text, kind="chat")
            if do_speak and reply_text:
                speak_text(reply_text)
            else:
                emit_event("BRAIN", "Ready", state="idle")
            yield f"data: {json.dumps({'type': 'done', 'elapsed': round(dt, 2), 'tokens': state['tokens'], 'model': state.get('model', model)})}\n\n"
        except Exception as exc:
            _msg = friendly_error(exc, "that reply")
            try:
                threading.Thread(target=ensure_ollama_running, args=(host,), daemon=True).start()
            except Exception:
                pass
            emit_event("ERROR", _msg, state="idle")
            yield f"data: {json.dumps({'type': 'error', 'error': _msg})}\n\n"

    return StreamingResponse(event_stream(), media_type="text/event-stream")


@app.post("/api/agent/run")
def api_agent_run(req: AgentReq) -> dict[str, Any]:
    global _AGENT_RUNNING
    if _AGENT_RUNNING:
        return {"status": "busy"}
    _AGENT_RUNNING = True
    _AGENT_STOP.clear()
    cfg = load_config()
    ensure_ollama_running(cfg["ollama_host"], wait=True)
    MEM.record_episode("user", req.goal, kind="agent")

    if _WINDOW_API is not None:
        _WINDOW_API.set_window_mode("orb")
    emit_event("AGENT_START", "Working on it", state="thinking")

    def _bg() -> None:
        global _AGENT_RUNNING
        try:
            _, skills_ctx = load_skills_context(cfg)
            res = agent_engine.run_agent_task(
                goal=req.goal,
                cfg=cfg,
                overlay=OVERLAY,
                confirm_broker=CONFIRM_BROKER,
                emit_fn=emit_event,
                speak_fn=speak_text,
                save_skill_fn=save_learned_skill,
                search_mem_fn=MEM.search,
                stop_flag=_AGENT_STOP,
                skills_ctx=skills_ctx,
                produce_fn=produce_output_file,
            )
            ans = res.get("answer", "")
            MEM.record_episode("assistant", ans, kind="agent")
            emit_event("AGENT_DONE", ans, state="idle", meta=res)
            if cfg.get("auto_speak", True) and ans:
                speak_text(ans)
        except Exception as exc:
            emit_event("AGENT_DONE", friendly_error(exc, "that task"), state="idle")
        finally:
            OVERLAY.clear()
            _AGENT_RUNNING = False

    threading.Thread(target=_bg, daemon=True).start()
    return {"status": "started"}


@app.post("/api/agent/confirm")
def api_agent_confirm(req: ConfirmReq) -> dict[str, Any]:
    ok = CONFIRM_BROKER.resolve(req.confirm_id, req.approved)
    return {"resolved": ok, "approved": req.approved}


@app.post("/api/agent/stop")
def api_agent_stop() -> dict[str, str]:
    _AGENT_STOP.set()
    CONFIRM_BROKER.resolve(None, False)
    OVERLAY.clear()
    stop_speaking()
    emit_event("BRAIN", "Stopped", state="idle")
    return {"status": "stopped"}


@app.post("/api/overlay/clear")
def api_overlay_clear() -> dict[str, str]:
    OVERLAY.clear()
    return {"status": "cleared"}


@app.post("/api/speak")
def api_speak(body: dict[str, Any]) -> dict[str, str]:
    speak_text(str(body.get("text", "")), body.get("voice"), body.get("speed"))
    return {"status": "speaking"}


@app.post("/api/speak/stop")
def api_speak_stop() -> dict[str, str]:
    stop_speaking()
    emit_event("VOICE", "Ready", state="idle")
    return {"status": "stopped"}


@app.post("/api/sight/capture")
def api_sight_capture() -> dict[str, Any]:
    raw, size = capture_screen_bytes(960)
    return {"width": size[0], "height": size[1], "kb": len(raw) // 1024}


@app.get("/api/sight/latest")
def api_sight_latest():
    p = SHOTS_DIR / "latest.jpg"
    if not p.exists():
        raise HTTPException(status_code=404, detail="No capture yet")
    return FileResponse(str(p), media_type="image/jpeg")


@app.post("/api/stt/start")
def api_stt_start() -> dict[str, str]:
    return {"status": start_recording()}


@app.post("/api/stt/stop")
def api_stt_stop() -> dict[str, Any]:
    return {"text": stop_recording(auto_send=False)}


@app.post("/api/memory/note")
def api_memory_note(req: NoteReq) -> dict[str, Any]:
    safe_name = "".join(c if c.isalnum() or c in "-_." else "_" for c in req.title.strip()) or "note"
    if not safe_name.endswith(".md"):
        safe_name += ".md"
    p = SOURCES_DIR / safe_name
    p.write_text(req.content, encoding="utf-8")
    count = index_source_file(p)
    return {"file": p.name, "chunks": count}


@app.post("/api/memory/upload")
async def api_memory_upload(file: UploadFile = File(...)) -> dict[str, Any]:
    safe = pathlib.Path(file.filename or "upload.txt").name
    dest = SOURCES_DIR / safe
    dest.write_bytes(await file.read())
    count = index_source_file(dest)
    return {"file": safe, "chunks": count}


@app.post("/api/models/pull")
async def api_models_pull(req: PullReq):
    cfg = load_config()
    host = cfg["ollama_host"]
    model = req.model.strip()
    if not model:
        raise HTTPException(status_code=400, detail="Model name required")

    async def stream():
        async with httpx.AsyncClient(timeout=None) as client:
            async with client.stream("POST", f"{host}/api/pull", json={"model": model, "stream": True}) as resp:
                async for line in resp.aiter_lines():
                    if not line:
                        continue
                    yield f"data: {line}\n\n"

    return StreamingResponse(stream(), media_type="text/event-stream")



@app.get("/api/personas")
def api_personas() -> dict[str, Any]:
    return {"personas": {k: v["label"] for k, v in adapt.PERSONAS.items()}}


@app.post("/api/proactive/snooze")
def api_proactive_snooze(minutes: int = 60) -> dict[str, Any]:
    if PROACT is not None:
        PROACT.snooze(minutes)
    return {"snoozed_minutes": minutes}



