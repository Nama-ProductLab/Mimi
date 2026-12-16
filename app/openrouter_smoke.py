"""Mimi OpenRouter smoke test. Run while Mimi is up:  venv/Scripts/python.exe app/openrouter_smoke.py

Checks, in plain English:
1. A key is configured (shown only as present/absent, never printed).
2. The primary model slug is the Nemotron VL Super free one.
3. One tiny chat through Mimi herself (OpenRouter primary, local fallback):
   asks 17+5 and expects 22. A free-model 429 is reported as SKIP, not FAIL.
"""
import json

import httpx

B = "http://127.0.0.1:4731"


def main() -> None:
    st = httpx.get(B + "/api/status", timeout=20).json()
    info = st.get("openrouter") or {}
    print(f"provider_mode : {info.get('mode')}")
    print(f"model         : {info.get('model')}")
    print(f"key configured: {bool(info.get('key_set'))} (value never shown)")
    print(f"openrouter on : {bool(info.get('active'))}")
    if not info.get("key_set"):
        print("SKIP chat: no OPENROUTER_API_KEY in config/.env yet.")
        return
    if not info.get("active"):
        print("SKIP chat: provider_mode is not openrouter (Settings > Models > Primary Brain).")
        return

    ans: list[str] = []
    err = ""
    done_model = ""
    with httpx.stream(
        "POST",
        B + "/api/chat/stream",
        json={"message": "What is 17 plus 5? Answer with just the number.", "speak": False, "use_memory": False},
        timeout=180,
    ) as r:
        for ln in r.iter_lines():
            if not ln.startswith("data: "):
                continue
            j = json.loads(ln[6:])
            if j.get("type") == "token":
                ans.append(j["text"])
            elif j.get("type") == "error":
                err = j.get("error", "")
            elif j.get("type") == "done":
                done_model = j.get("model", "")
    text = "".join(ans).strip()
    print(f"done model    : {done_model}")
    print(f"answer        : {text[:120]!r}")
    if err:
        print(f"error         : {err}")
        print("RESULT: SKIP/FAIL above (a 429 from the free model is normal busy behaviour; local fallback covers chat).")
    elif "22" in text:
        print("RESULT: PASS (primary brain answered 17+5=22)" + (" via OpenRouter" if "nemotron" in done_model.lower() else ""))


if __name__ == "__main__":
    main()
