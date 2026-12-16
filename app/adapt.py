"""adapt.py -- persona, adaptation and learning-by-use for Mimi (all local).

- PERSONAS: selectable voice/behaviour presets (plus a free-form custom persona).
- observe(): learns from each user turn (active hours, language mix, brevity, topics,
  stated facts like "my dog is called X", "I use Obsidian", "I'm working on Y").
- note(): a short adaptation brief injected into the system prompt.
"""
from __future__ import annotations

import re
import time
from collections import Counter
from typing import Any

PERSONAS: dict[str, dict[str, str]] = {
    "friend": {
        "label": "Warm friend",
        "prompt": "Persona: a warm, upbeat friend. Casual, kind, a little playful. Celebrate small wins.",
    },
    "coach": {
        "label": "Focus coach",
        "prompt": "Persona: a calm focus coach. Break things into the next 1 to 3 concrete steps, hold the user to their goals, gently.",
    },
    "mentor": {
        "label": "Thoughtful mentor",
        "prompt": "Persona: a thoughtful mentor. Explain the why briefly, ask one good question when it helps, never lecture.",
    },
    "concise": {
        "label": "Concise operator",
        "prompt": "Persona: a concise operator. Answer in as few words as possible. No filler. Offer detail only if asked.",
    },
    "playful": {
        "label": "Playful spark",
        "prompt": "Persona: a playful, witty companion. Light humour, never at the user's expense, always still useful.",
    },
}

GUARD = (
    "Rules: never invent personal facts about the user (pets, family, history). "
    "If you do not know something about them, say so and ask. "
    "Before any action that changes things on the PC, say what you will do and wait for the user's approval."
)

_FACT_PATTERNS = [
    (re.compile(r"\bmy ([a-z ]{2,20}?) (?:is|are) (?:called|named) ([A-Z][\w'-]{1,24})", re.I), "Their {0} is called {1}"),
    (re.compile(r"\bmy (?:favou?rite) ([a-z ]{2,20}?) is ([\w' -]{2,30})", re.I), "Favourite {0}: {1}"),
    (re.compile(r"\bi (?:use|prefer|love|like) ([\w .+#-]{2,32})", re.I), "Uses/likes {0}"),
    (re.compile(r"\bi(?:'m| am) (?:working on|building|learning|studying) ([\w .+#,'-]{3,60})", re.I), "Working on/learning {0}"),
    (re.compile(r"\bcall me ([A-Z][\w'-]{1,20})", re.I), "Likes to be called {0}"),
]
_STOP = set("the and for that this with have from your what when where which about would could should there their them then than just like into some more very been were will can you are not but how why who".split())


def persona_prompt(cfg: dict[str, Any]) -> str:
    key = cfg.get("persona", "friend")
    custom = str(cfg.get("persona_custom", "")).strip()
    base = PERSONAS.get(key, PERSONAS["friend"])["prompt"]
    return base + (f" Extra persona notes from the user: {custom}" if custom else "")


def observe(mem, text: str, is_sw: bool = False) -> None:
    """Learn quietly from one user message."""
    text = (text or "").strip()
    if not text:
        return
    prof = mem.get_profile()
    h = dict(prof.get("habits") or {})
    hours = list(h.get("hours") or [0] * 24)
    hours = (hours + [0] * 24)[:24]
    hours[time.localtime().tm_hour] += 1
    turns = int(h.get("turns", 0)) + 1
    words = len(text.split())
    h["hours"] = hours
    h["turns"] = turns
    h["sw_turns"] = int(h.get("sw_turns", 0)) + (1 if is_sw else 0)
    h["avg_words"] = round(((float(h.get("avg_words", words)) * (turns - 1)) + words) / turns, 1)
    topics = Counter(h.get("topics") or {})
    for w in re.findall(r"[a-zA-Z]{4,}", text.lower()):
        if w not in _STOP:
            topics[w] += 1
    h["topics"] = dict(topics.most_common(25))
    patch: dict[str, Any] = {"habits": h}
    facts = []
    for rx, tpl in _FACT_PATTERNS:
        for m in rx.finditer(text):
            facts.append(tpl.format(*[g.strip(" .,") for g in m.groups()]))
    if facts:
        patch["facts"] = facts[:4]
    mem.update_profile(patch)


def note(prof: dict[str, Any]) -> str:
    h = prof.get("habits") or {}
    turns = int(h.get("turns", 0))
    if turns < 3:
        return ""
    bits = []
    avg = float(h.get("avg_words", 10))
    bits.append("keep replies very short" if avg < 8 else ("give fuller explanations" if avg > 30 else "medium-length replies"))
    if h.get("sw_turns", 0) / max(1, turns) > 0.3:
        bits.append("the user often writes Swahili, mix in Swahili naturally")
    hours = h.get("hours") or []
    if hours and max(hours) >= 3:
        bits.append(f"usually active around {hours.index(max(hours)):02d}:00")
    top = [w for w, _ in sorted((h.get("topics") or {}).items(), key=lambda x: -x[1])[:5]]
    if top:
        bits.append("recurring topics: " + ", ".join(top))
    apps = [a for a, _ in sorted((prof.get("apps") or {}).items(), key=lambda x: -x[1])[:5]]
    if apps:
        bits.append("often uses: " + ", ".join(apps))
    return "Adaptation (learned from use): " + "; ".join(bits) + "."
