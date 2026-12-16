"""cli.py -- Interactive Terminal CLI for Mimi (chat, deep reasoning, active agent, memory).

Run:
  python app/cli.py
  python app/cli.py --deep "Plan my sprint"
  python app/cli.py --act "Draw step 1 on screen and explain"
"""
from __future__ import annotations

import argparse
import pathlib
import sys
import threading

APP_DIR = pathlib.Path(__file__).resolve().parent
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

import agent_engine  # noqa: E402
import httpx  # noqa: E402
import server  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser(description="Mimi Local Companion CLI")
    ap.add_argument("prompt", nargs="*", help="One-shot prompt")
    ap.add_argument("--deep", action="store_true", help="Use deep reasoning model (qwen3:4b)")
    ap.add_argument("--act", action="store_true", help="Run active desktop/overlay agent")
    args = ap.parse_args()

    cfg = server.load_config()
    server.ensure_ollama_running(cfg["ollama_host"], wait=True)

    def handle(text: str) -> None:
        if args.act or text.startswith("/act "):
            goal = text[5:].strip() if text.startswith("/act ") else text
            server.OVERLAY.set_accent(cfg.get("accent_color", "#2563EB"))
            server.OVERLAY.start()
            res = agent_engine.run_agent_task(
                goal=goal,
                cfg=cfg,
                overlay=server.OVERLAY,
                confirm_broker=server.CONFIRM_BROKER,
                emit_fn=lambda k, l, state="idle", meta=None: print(f"[{k}] {l}"),
                speak_fn=None,
                save_skill_fn=server.save_learned_skill,
                search_mem_fn=server.MEM.search,
                stop_flag=threading.Event(),
                skills_ctx=server.load_skills_context(cfg)[1],
                produce_fn=server.produce_output_file,
            )
            print(f"\nMimi: {res.get('answer', '')}\n")
            return

        model = cfg["deep_model"] if args.deep else cfg["llm_model"]
        ctx = server.MEM.build_context(text, use_rag=True)
        sys_msg = cfg["system_prompt"].replace("{name}", cfg.get("name", "Mimi"))
        if ctx:
            sys_msg += f"\n\nMemory:\n{ctx}"
        r = httpx.post(
            f"{cfg['ollama_host']}/api/chat",
            json={
                "model": model,
                "messages": [{"role": "system", "content": sys_msg}, {"role": "user", "content": text}],
                "stream": False,
                "options": {"num_ctx": 2048, "num_thread": 4},
            },
            timeout=120.0,
        )
        ans = ((r.json().get("message") or {}).get("content") or "").strip()
        server.MEM.record_episode("user", text)
        server.MEM.record_episode("assistant", ans)
        print(f"\n{cfg.get('name', 'Mimi')}: {ans}\n")

    if args.prompt:
        handle(" ".join(args.prompt))
        return

    print(f"{cfg.get('name', 'Mimi')} CLI ready (/act <goal>, /sleep to consolidate, /quit to exit).")
    while True:
        try:
            line = input("You: ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if not line or line in ("/quit", "exit"):
            break
        if line == "/sleep":
            print(server.MEM.consolidate_sleep_memory(cfg["ollama_host"], cfg["llm_model"]))
            continue
        handle(line)


if __name__ == "__main__":
    main()
