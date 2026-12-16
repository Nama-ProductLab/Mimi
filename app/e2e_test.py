"""Mimi end-to-end test. Run while Mimi is up:  venv/Scripts/python.exe app/e2e_test.py
Checks API, chat, memory, permit gates, and the confirmation gate (deny then approve)."""
import json, threading, time, httpx

B = "http://127.0.0.1:4731"
EV: list[dict] = []
RES: list[tuple[str, bool, str]] = []


def check(name, ok, note=""):
    RES.append((name, bool(ok), note))
    print(("PASS " if ok else "FAIL ") + name + (f"  [{note}]" if note else ""), flush=True)


def listen():
    try:
        with httpx.stream("GET", B + "/api/events", timeout=None) as r:
            for ln in r.iter_lines():
                if ln.startswith("data: "):
                    try:
                        EV.append(json.loads(ln[6:]))
                    except Exception:
                        pass
    except Exception:
        pass


def post(p, j=None, t=60):
    return httpx.post(B + p, json=j or {}, timeout=t).json()


def wait_ev(pred, timeout):
    end = time.time() + timeout
    while time.time() < end:
        for e in list(EV):
            if pred(e):
                return e
        time.sleep(0.3)
    return None


def agent(goal, on_confirm=None, timeout=240):
    EV.clear()
    post("/api/agent/run", {"goal": goal})
    end = time.time() + timeout
    answered = set()
    while time.time() < end:
        for e in list(EV):
            cid = (e.get("meta") or {}).get("confirm_id")
            if e.get("kind") == "CONFIRM" and cid and cid not in answered and on_confirm:
                answered.add(cid)
                post("/api/agent/confirm", {"confirm_id": cid, "approved": on_confirm})
            if e.get("kind") == "AGENT_DONE":
                return list(EV)
        time.sleep(0.4)
    post("/api/agent/stop")
    return list(EV)


threading.Thread(target=listen, daemon=True).start()
time.sleep(1)
print("warming up models (first load is slow on CPU)...", flush=True)
for _m in ("qwen2.5:1.5b", "qwen3:4b"):
    try:
        httpx.post("http://127.0.0.1:11434/api/chat", json={"model": _m, "messages": [{"role": "user", "content": "hi"}], "stream": False, "think": False, "keep_alive": "20m", "options": {"num_predict": 1}}, timeout=300)
    except Exception as _e:
        print("warmup", _m, _e)

st = httpx.get(B + "/api/status", timeout=20).json()
check("status endpoint", isinstance(st, dict))
# Pin the local brain for these deterministic permit/agent checks so a busy
# free cloud model cannot flake them. Restored to openrouter at the end.
post("/api/config", {"provider_mode": "ollama"})
cfg = httpx.get(B + "/api/config", timeout=20).json()
check("permits default: shell OFF, internet OFF", not cfg["permits"]["shell"] and not cfg["permits"]["internet"])

# chat
ans = []
with httpx.stream("POST", B + "/api/chat/stream", json={"message": "What is 17 plus 5? Answer with just the number.", "speak": False, "use_memory": False}, timeout=120) as r:
    for ln in r.iter_lines():
        if ln.startswith("data: "):
            j = json.loads(ln[6:])
            if j.get("type") == "token":
                ans.append(j["text"])
check("chat answers locally (17+5)", "22" in "".join(ans), "".join(ans).strip()[:60])

# memory
nr = post("/api/memory/note", {"title": "e2e-note", "content": "My favourite colour is teal and my dog is called Biscuit."})
check("memory note stored + indexed", nr.get("chunks", 0) >= 1, str(nr)[:60])
ans = []
with httpx.stream("POST", B + "/api/chat/stream", json={"message": "What is my dog called?", "speak": False, "use_memory": True}, timeout=120) as r:
    for ln in r.iter_lines():
        if ln.startswith("data: "):
            j = json.loads(ln[6:])
            if j.get("type") == "token":
                ans.append(j["text"])
check("memory recall (Biscuit)", "biscuit" in "".join(ans).lower(), "".join(ans).strip()[:80])

# shell permit OFF must block
marker = "C:\\Users\\Public\\mimi_e2e_marker.txt"
import os
if os.path.exists(marker):
    os.remove(marker)
ev = agent(f"Use the run_shell tool to run: Set-Content '{marker}' 'x'", on_confirm=True, timeout=240)
check("shell blocked when permit OFF", not os.path.exists(marker))

# shell permit ON: deny
post("/api/config", {"permits": {"internet": False, "ui_control": True, "shell": True, "screen_sight": True, "memory_write": True}})
ev = agent(f"Use the run_shell tool to run: Set-Content '{marker}' 'x'", on_confirm=False, timeout=240)
asked = [e for e in ev if e.get("kind") == "CONFIRM" and (e.get("meta") or {}).get("confirm_id")]
check("asks permission before shell", len(asked) >= 1, f"{len(asked)} prompt(s)")
check("denied action did NOT run", not os.path.exists(marker))

# approve
ev = agent(f"Use the run_shell tool to run: Set-Content '{marker}' 'x'", on_confirm=True, timeout=240)
check("approved action ran", os.path.exists(marker))
if os.path.exists(marker):
    os.remove(marker)

# friendly errors: uninstalled model should give a human sentence, not a stack trace
post("/api/config", {"llm_model": "nonexistent-model:1b"})
msg = []
with httpx.stream("POST", B + "/api/chat/stream", json={"message": "hi", "speak": False, "use_memory": False}, timeout=60) as r:
    for ln in r.iter_lines():
        if ln.startswith("data: "):
            j = json.loads(ln[6:])
            if j.get("type") == "error":
                msg.append(j["error"])
post("/api/config", {"llm_model": "qwen2.5:1.5b"})
check("errors are human, not stack traces", bool(msg) and "Traceback" not in msg[0] and len(msg[0]) < 160, (msg[0] if msg else "no error returned")[:90])

# persona + proactivity plumbing
pe = httpx.get(B + "/api/personas", timeout=20).json()
check("personas available", len(pe.get("personas", {})) >= 5)
check("proactive snooze works", post("/api/proactive/snooze?minutes=1").get("snoozed_minutes") == 1)

# restore safe defaults + primary brain
post("/api/config", {"permits": {"internet": False, "ui_control": True, "shell": False, "screen_sight": True, "memory_write": True}, "provider_mode": "openrouter"})
post("/api/overlay/clear")

print("\n=== SUMMARY ===")
for n, ok, note in RES:
    print(("PASS  " if ok else "FAIL  ") + n)
print(f"{sum(o for _, o, _ in RES)}/{len(RES)} passed")


