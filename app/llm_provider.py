"""llm_provider.py -- Mimi's brain router.

Plain-English: Mimi has two brains.
1. Primary (when a key is set): OpenRouter free model
   ``nvidia/nemotron-3.5-super-vl:free`` (Nemotron 3.5 Super VL 120B-A12B).
   It can chat, reason, and see the screen (vision-language).
2. Fallback (always available, 100% offline): local Ollama models.

The OpenRouter key lives ONLY in ``config/.env`` (``OPENROUTER_API_KEY=...``)
or the ``OPENROUTER_API_KEY`` environment variable. It is never written to
``config/mimi.json`` and never returned by any API endpoint, so it can never
be committed to git (``.env`` is gitignored).
"""
from __future__ import annotations

import os
from typing import Any

import httpx

OPENROUTER_BASE = "https://openrouter.ai/api/v1"
OPENROUTER_MODEL_DEFAULT = "nvidia/nemotron-3.5-super-vl:free"
OPENROUTER_MODELS = [
    OPENROUTER_MODEL_DEFAULT,
    "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free",
]


def openrouter_key(cfg: dict[str, Any] | None = None) -> str:
    if cfg and cfg.get("openrouter_api_key"):
        return str(cfg["openrouter_api_key"]).strip()
    return os.getenv("OPENROUTER_API_KEY", "").strip()


def openrouter_model(cfg: dict[str, Any] | None = None) -> str:
    m = (cfg or {}).get("openrouter_model") or os.getenv("OPENROUTER_MODEL", "")
    return str(m).strip() or OPENROUTER_MODEL_DEFAULT


def provider_mode(cfg: dict[str, Any] | None = None) -> str:
    mode = str((cfg or {}).get("provider_mode") or "openrouter").strip().lower()
    return mode if mode in ("openrouter", "ollama") else "openrouter"


def use_openrouter(cfg: dict[str, Any] | None = None) -> bool:
    return provider_mode(cfg) == "openrouter" and bool(openrouter_key(cfg))


def openrouter_headers(cfg: dict[str, Any] | None = None) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {openrouter_key(cfg)}",
        "Content-Type": "application/json",
        "X-Title": "Mimi by Nama Labs",
        "HTTP-Referer": "http://127.0.0.1:4731",
    }


def status_info(cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    """Safe status for the UI/API: booleans and model names only, never the key."""
    return {
        "mode": provider_mode(cfg),
        "key_set": bool(openrouter_key(cfg)),
        "model": openrouter_model(cfg),
        "active": use_openrouter(cfg),
    }


def _clean_reasoning(text: str) -> str:
    import re

    return re.sub(r"<think>.*?</think>", "", text or "", flags=re.DOTALL).strip()


def chat_once_openrouter(
    cfg: dict[str, Any],
    messages: list[dict[str, Any]],
    temperature: float = 0.35,
    max_tokens: int = 800,
    timeout: float = 120.0,
) -> str:
    r = httpx.post(
        f"{OPENROUTER_BASE}/chat/completions",
        json={
            "model": openrouter_model(cfg),
            "messages": messages,
            "stream": False,
            "temperature": temperature,
            "max_tokens": max_tokens,
        },
        headers=openrouter_headers(cfg),
        timeout=timeout,
    )
    if r.status_code != 200:
        raise RuntimeError(f"OpenRouter HTTP {r.status_code}: {r.text[:200]}")
    data = r.json()
    choices = data.get("choices") or []
    if not choices:
        raise RuntimeError("OpenRouter returned no choices")
    msg = choices[0].get("message") or {}
    text = msg.get("content") or msg.get("reasoning_content") or ""
    if isinstance(text, list):  # some providers return content parts
        text = "".join(p.get("text", "") for p in text if isinstance(p, dict))
    return _clean_reasoning(str(text))


def chat_once_ollama(
    cfg: dict[str, Any],
    messages: list[dict[str, Any]],
    local_model: str,
    temperature: float = 0.35,
    max_tokens: int = 800,
    timeout: float = 120.0,
    fmt_json: bool = False,
) -> str:
    host = str(cfg.get("ollama_host") or "http://127.0.0.1:11434").rstrip("/")
    payload: dict[str, Any] = {
        "model": local_model,
        "messages": messages,
        "stream": False,
        "think": False,
        "keep_alive": "20m",
        "options": {
            "temperature": temperature,
            "num_ctx": 3072,
            "num_predict": max_tokens,
            "num_thread": 4,
        },
    }
    if fmt_json:
        payload["format"] = "json"
    r = httpx.post(f"{host}/api/chat", json=payload, timeout=timeout)
    if r.status_code != 200:
        raise RuntimeError(f"Ollama HTTP {r.status_code}: {r.text[:200]}")
    return str(((r.json().get("message") or {}).get("content") or ""))


def chat_once(
    cfg: dict[str, Any],
    messages: list[dict[str, Any]],
    local_model: str,
    temperature: float = 0.35,
    max_tokens: int = 800,
    timeout: float = 120.0,
    fmt_json: bool = False,
    emit_fn=None,
) -> str:
    """One-shot chat: OpenRouter primary (if configured), Ollama fallback."""
    if use_openrouter(cfg):
        try:
            return chat_once_openrouter(cfg, messages, temperature, max_tokens, timeout)
        except Exception as exc:
            if emit_fn is not None:
                try:
                    emit_fn("BRAIN", "Cloud brain was busy, using your local brain instead.", state="thinking")
                except Exception:
                    pass
            # fall through to local Ollama
    return chat_once_ollama(cfg, messages, local_model, temperature, max_tokens, timeout, fmt_json=fmt_json)
