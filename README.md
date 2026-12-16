<div align="center">

<img src="assets/mimi-256.png" alt="Mimi Orb" width="96" />

# Mimi

**Local-First Personal Companion, Active Screen Overlay & MCP Agent for Windows**

<p>
  <img src="https://img.shields.io/badge/Cost-%240.00%20Local--First-059669?style=for-the-badge" alt="$0 Local" />
  <img src="https://img.shields.io/badge/Brains-Nemotron%20VL%20Super%20Free%20%2B%20Local-2563EB?style=for-the-badge" alt="Models" />
  <img src="https://img.shields.io/badge/Voice-Kokoro%20%2B%20whisper.cpp-0EA5E9?style=for-the-badge" alt="Voice Stack" />
  <img src="https://img.shields.io/badge/Protocol-MCP%20%2B%20OpenAI%20API-7C3AED?style=for-the-badge" alt="MCP + OpenAI" />
</p>

**[Live page: nama-productlab.github.io/Mimi](https://nama-productlab.github.io/Mimi/)** — interactive demo, overlay playground, and brain toggle

**[Highlights](#highlights)** · **[Architecture](#architecture)** · **[Memory & Sleep](#layered--sleeping-memory)** · **[Quickstart](#quickstart-windows)** · **[CLI & MCP](#cli-mcp--ide-integration)** · **[Terms](#terms--license)**

</div>

---

> **Plain-English Summary:** **Mimi** is a Windows desktop companion built by **Nama Labs**. She thinks with a free cloud brain (Nemotron VL Super on OpenRouter) and falls back to local Ollama models automatically at `$0.00`, speaks and listens silently without console popups, floats to a top-center dynamic orb pill when minimized, glides across your screen as an active cursor to draw/teach/brainstorm/operate software with confirmation gates, remembers your life and learned workflows through sleeping memory consolidation, and exposes an MCP server plus OpenAI-compatible API for external agents and IDEs.

---

## Highlights

- **Brain Router: Cloud-First Free, Local Always (`$0.00`)**:
  - **Primary**: OpenRouter `nvidia/nemotron-3.5-super-vl:free` (Nemotron 3.5 Super VL, 1M context, vision + chat) when `OPENROUTER_API_KEY` is set in `config/.env`
  - **Automatic fallback**: local Ollama (fast / deep / vision models configured in Settings) if the cloud brain is busy, rate-limited, or offline
  - **100% offline mode**: one switch in Settings > Models > Primary Brain (`Local only`)
  - Live collapsible reasoning streaming in both modes
- **Top-Center Dynamic Pill & Click-Through Screen Overlay**:
  - Minimizing or closing Studio morphs Mimi to a sleek top-center pill (`340x58`) with live thoughts, GenUI cards, and confirmations
  - Full-screen `WS_EX_TRANSPARENT` layered canvas lets Mimi's glowing Orb glide as her cursor, draw freehand strokes, circles, arrows, numbered teaching steps (`1, 2, 3`), highlight boxes, and text notes over any window
- **Hex-Style Global Hotkey & Tray Presence**:
  - Tap `Right Alt` anywhere to toggle Studio/Pill; hold `Right Alt` to talk silently (`CREATE_NO_WINDOW` `whisper.cpp` / `sherpa-onnx`) and auto-send
  - Background System Tray (`pystray`) with single-instance wake
- **Sensitive Action Confirmation Gate**:
  - Pauses before clicks, typing, app launches, or shell commands and asks via voice (`"yes"` / `"confirm"` / `"cancel"`) or click (`Approve` / `Cancel`)
- **Granular Permits, Skills & Deliverable Outputs**:
  - Explicit toggleable permits (`internet`, `ui_control`, `shell`, `screen_sight`, `memory_write`)
  - Editable Markdown skill packs (`data/skills/*.md`)
  - Produces real files (`data/outputs/` or your linked **Obsidian Vault**) with one-click Open / Reveal cards
- **Natural 3-Step Onboarding**:
  - Pick your name, customize Mimi's name, choose a live-previewed glow color and voice (`af_heart` default), and seed your current focus in seconds (with instant Skip Setup exit)

---

## Architecture

```mermaid
flowchart LR
  UI["Studio + Top-Center Pill (pywebview)"] --> API["FastAPI Backend (server.py)"]
  CLI["Terminal CLI (cli.py)"] --> API
  IDE["Antigravity / Claude / Cursor (MCP + /v1)"] --> API
  API --> BRAIN["Brain Router: OpenRouter Nemotron VL Super (free) -> Local Ollama fallback"]
  API --> MEM["Layered + Sleeping Memory (LanceDB + fastembed)"]
  API --> VOICE["Kokoro TTS + whisper.cpp / sherpa STT"]
  API --> AGENT["UIA Agent + Confirm Gate (agent_engine.py)"]
  AGENT --> OV["Win32 Click-Through Overlay (overlay_canvas.py)"]
```

| Module | File | Responsibility |
| :--- | :--- | :--- |
| Desktop Shell | `app/desktop.pyw` | Native `pywebview` Studio + Top-Center Pill, System Tray, global hotkey, single-instance lock, Windows lid-close/wake power watcher |
| Backend & API | `app/server.py` | FastAPI server, `<think>` stream parser, brain router (OpenRouter primary, Ollama fallback), Kokoro TTS, silent STT, `/v1/chat/completions`, skills & permits |
| Brain Router | `app/llm_provider.py` | OpenRouter Nemotron VL Super (free) first, local Ollama fallback; key only from `config/.env` |
| Swahili Support | `app/sema_protocol.py` | Optional local Swahili grounding bridge (Zamadam, a supportive Sema protocol by Nama Research Lab). Quietly off when the optional local models are absent |
| Screen Overlay | `app/overlay_canvas.py` | Win32 `UpdateLayeredWindow` (`WS_EX_TRANSPARENT`) orb cursor, freehand strokes, circles, arrows, numbered steps, text |
| Active Agent | `app/agent_engine.py` | Windows UIA inspector, `SendInput` automation, trial-and-error workflow learning, web search/fetch, shell runner, GenUI & outputs, confirm gate |
| Memory Engine | `app/memory_engine.py` | Episodic JSONL log, core profile, hybrid vector+keyword+recency RAG, sleeping consolidation, wake/idle task queue |
| MCP Server | `app/mcp_server.py` | JSON-RPC 2.0 stdio MCP server (`mimi_recall`, `mimi_remember`, `mimi_speak`, `mimi_queue_task`, `mimi_overlay_note`) |
| Terminal CLI | `app/cli.py` | Interactive CLI for fast chat, `--deep`, `--act`, and `/sleep` consolidation |

---

## Layered & Sleeping Memory

1. **Episodic Log** (`data/memory/episodes.jsonl`): Captures turns and agent actions immediately.
2. **Core Profile** (`data/memory/profile.json`): Fast-access user name, active focus, preferences, and session continuity summary.
3. **Hybrid RAG** (`data/index/mimi.lancedb`): Combines `BAAI/bge-small-en-v1.5` vector similarity with keyword overlap, recency decay, and importance weighting across notes, uploaded PDFs, learned app skills, and Obsidian notes.
4. **Sleeping Memory Consolidation**: Distills recent episodes into durable facts, projects, and skills automatically while idle, before Windows sleep/lid-close (`WM_POWERBROADCAST`), and on resume/wake, alongside a persistent `wake` / `idle` task queue.

---

## Quickstart (Windows)

```powershell
# 1. (Optional, free cloud brain) copy config\.env.example to config\.env
#    and paste your own OpenRouter key. Set a spend limit in the dashboard.
#    Without a key Mimi simply runs 100% local.

# 2. Pull local Ollama fallback models (fast, deep, vision)
ollama pull qwen2.5:1.5b
ollama pull qwen3:4b
ollama pull gemma3:4b

# 3. Launch Mimi Desktop from source
.\venv\Scripts\pythonw.exe .\app\desktop.pyw

# 4. Or build the local Mimi.exe launcher + Desktop shortcut
powershell -ExecutionPolicy Bypass -File .\build_exe.ps1

# 5. Smoke tests (while Mimi is running)
.\venv\Scripts\python.exe .\app\openrouter_smoke.py
.\venv\Scripts\python.exe .\app\e2e_test.py
```

---

## CLI, MCP & IDE Integration

```powershell
# Interactive terminal CLI
.\venv\Scripts\python.exe .\app\cli.py
.\venv\Scripts\python.exe .\app\cli.py --deep "Reason through this architecture"
.\venv\Scripts\python.exe .\app\cli.py --act "Draw step 1 on screen and explain"
```

Open **Settings -> MCP & IDEs** inside Mimi to copy the ready-to-paste MCP Server JSON and OpenAI-compatible base URL (`http://127.0.0.1:4731/v1`).

---

## Swahili Support (Zamadam)

Mimi supports Swahili and bilingual EN/SW turns. Zamadam is a cutting-edge reimagination of Sema, developed by Nama Research Lab, and Mimi bridges to it as an optional local grounding layer for Swahili turns.

- When the optional local Swahili models are present on your machine, Mimi uses them to keep Swahili grammar natural and to protect names, numbers, and clinical terms in your words.
- Swahili speech recognition is available through sherpa-onnx alongside the fast whisper.cpp path.
- Without those optional models, Swahili turns still work through the main brain with no errors.

---

## Orb, tray, studio

Minimize or close and Mimi becomes a floating glowing orb at the top centre of your screen. Click the orb to grow it into a small tray (quick ask, live thoughts, confirmations). Use the expand button in the tray to open the full Studio. The orb reacts to thinking, listening, speaking and acting.

## Terms & License

Crafted by **Nama Labs** (Odyssey LLC). See [TERMS.md](TERMS.md) and [LICENSE](LICENSE) (Apache License 2.0).

<div align="center">
  <p><strong>Mimi by Nama Labs</strong></p>
</div>


