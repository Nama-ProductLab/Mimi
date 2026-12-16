"""memory_engine.py -- Layered Personal Memory, Hybrid RAG, Sleeping Consolidation & Task Queue.

Three memory layers:
1. Working / Episodic Log (data/memory/episodes.jsonl): instant append of turns & actions.
2. Core Profile & Session Continuity (data/memory/profile.json): user name, key facts,
   active projects, and last session summary (always available in <1ms).
3. Semantic Vector Store (LanceDB via fastembed): hybrid vector + keyword + recency recall
   across uploaded files, learned app skills, and sleep-consolidated memories.

Sleeping Memory Consolidation:
- Runs automatically during idle periods, on Windows wake (PBT_APMRESUMEAUTOMATIC),
  or before sleep/quit to distill raw episodes into durable facts, projects, and skills.
"""
from __future__ import annotations

import json
import pathlib
import re
import threading
import time
from typing import Any, Callable

import httpx


class MemoryEngine:
    def __init__(self, root: pathlib.Path) -> None:
        self.root = root
        self.mem_dir = root / "data" / "memory"
        self.sources_dir = root / "data" / "sources"
        self.index_dir = root / "data" / "index"
        for d in (self.mem_dir, self.sources_dir, self.index_dir):
            d.mkdir(parents=True, exist_ok=True)

        self.episodes_path = self.mem_dir / "episodes.jsonl"
        self.profile_path = self.mem_dir / "profile.json"
        self.tasks_path = self.mem_dir / "tasks.json"
        self.consolidated_md = self.sources_dir / "mimi-memory.md"

        self._lock = threading.Lock()
        self._embedder = None
        self._embed_lock = threading.Lock()
        self._last_activity_ts = time.time()
        self._consolidating = False

    def touch_activity(self) -> None:
        self._last_activity_ts = time.time()

    def get_profile(self) -> dict[str, Any]:
        with self._lock:
            base = {
                "user_name": "",
                "facts": [],
                "projects": [],
                "last_summary": "",
                "last_consolidated_ts": 0.0,
                "last_sleep_ts": 0.0,
            }
            if self.profile_path.exists():
                try:
                    data = json.loads(self.profile_path.read_text(encoding="utf-8"))
                    if isinstance(data, dict):
                        base.update(data)
                except Exception:
                    pass
            return base

    def update_profile(self, patch: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            prof = {
                "user_name": "",
                "facts": [],
                "projects": [],
                "last_summary": "",
                "last_consolidated_ts": 0.0,
                "last_sleep_ts": 0.0,
            }
            if self.profile_path.exists():
                try:
                    prof.update(json.loads(self.profile_path.read_text(encoding="utf-8")))
                except Exception:
                    pass
            for k, v in patch.items():
                if k in ("facts", "projects") and isinstance(v, list):
                    existing = list(prof.get(k, []))
                    for item in v:
                        s = str(item).strip()
                        if s and s.lower() not in {x.lower() for x in existing}:
                            existing.append(s)
                    prof[k] = existing[-30:]
                else:
                    prof[k] = v
            self.profile_path.write_text(json.dumps(prof, indent=2), encoding="utf-8")
            return prof

    def record_episode(self, role: str, text: str, kind: str = "chat") -> None:
        self.touch_activity()
        clean = " ".join(text.split())
        if not clean:
            return
        entry = {"ts": time.time(), "time": time.strftime("%Y-%m-%d %H:%M"), "role": role, "kind": kind, "text": clean[:1200]}
        with self._lock:
            with open(self.episodes_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")

    def recent_episodes(self, since_ts: float = 0.0, limit: int = 24) -> list[dict[str, Any]]:
        if not self.episodes_path.exists():
            return []
        rows = []
        with self._lock:
            for ln in self.episodes_path.read_text(encoding="utf-8", errors="ignore").splitlines():
                if not ln.strip():
                    continue
                try:
                    obj = json.loads(ln)
                    if float(obj.get("ts", 0)) > since_ts:
                        rows.append(obj)
                except Exception:
                    continue
        return rows[-limit:]

    def get_embedder(self):
        with self._embed_lock:
            if self._embedder is None:
                from fastembed import TextEmbedding

                self._embedder = TextEmbedding(
                    model_name="BAAI/bge-small-en-v1.5",
                    cache_dir=str(self.root / "models" / "fastembed"),
                )
            return self._embedder

    def _lancedb_table(self):
        import lancedb

        db = lancedb.connect(str(self.index_dir / "mimi.lancedb"))
        if "chunks" in db.table_names():
            return db, db.open_table("chunks")
        return db, None

    def index_text(self, source: str, text: str, kind: str = "doc", importance: float = 1.0) -> int:
        clean = " ".join(text.split())
        if not clean:
            return 0
        chunks, i, idx = [], 0, 0
        size, overlap = 600, 90
        while i < len(clean):
            chunks.append({"id": f"{source}#{idx}", "source": source, "text": clean[i : i + size]})
            idx += 1
            if i + size >= len(clean):
                break
            i += max(1, size - overlap)
        emb = self.get_embedder()
        vecs = list(emb.embed([c["text"] for c in chunks]))
        now = time.time()
        rows = [
            {
                "id": c["id"],
                "source": c["source"],
                "kind": kind,
                "ts": now,
                "importance": float(importance),
                "text": c["text"],
                "vector": v.tolist(),
            }
            for c, v in zip(chunks, vecs)
        ]
        db, tbl = self._lancedb_table()
        if tbl is None:
            db.create_table("chunks", data=rows)
        else:
            try:
                tbl.delete(f"source = '{source.replace(chr(39), '')}'")
            except Exception:
                pass
            tbl.add(rows)
        return len(rows)

    def search(self, query: str, limit: int = 4) -> list[dict[str, Any]]:
        _, tbl = self._lancedb_table()
        if tbl is None or not query.strip():
            return []
        emb = self.get_embedder()
        vec = next(emb.embed([query])).tolist()
        raw_hits = tbl.search(vec).limit(max(8, limit * 2)).to_list()
        q_words = {w for w in re.findall(r"[a-z0-9]{3,}", query.lower())}
        now = time.time()
        scored = []
        for h in raw_hits:
            txt = str(h.get("text", ""))
            dist = float(h.get("_distance", 0.5))
            vec_sim = 1.0 / (1.0 + max(0.0, dist))
            t_words = set(re.findall(r"[a-z0-9]{3,}", txt.lower()))
            kw_overlap = (len(q_words & t_words) / max(1, len(q_words))) if q_words else 0.0
            age_days = max(0.0, (now - float(h.get("ts", now))) / 86400.0)
            recency = 1.0 / (1.0 + age_days * 0.1)
            imp = float(h.get("importance", 1.0))
            score = (0.62 * vec_sim) + (0.20 * kw_overlap) + (0.10 * recency) + (0.08 * min(2.0, imp))
            scored.append((score, {"source": h.get("source", ""), "text": txt, "score": round(score, 3)}))
        scored.sort(key=lambda x: x[0], reverse=True)
        return [item for _, item in scored[:limit]]

    def build_context(self, query: str, use_rag: bool = True) -> str:
        prof = self.get_profile()
        parts: list[str] = []
        if prof.get("user_name"):
            parts.append(f"User's name: {prof['user_name']}")
        if prof.get("projects"):
            parts.append("Active user focus: " + "; ".join(prof["projects"][-4:]))
        if prof.get("facts"):
            parts.append("Known user preferences/facts: " + "; ".join(prof["facts"][-5:]))
        if prof.get("last_summary"):
            parts.append("Last session summary: " + prof["last_summary"])

        if use_rag and query.strip():
            try:
                hits = self.search(query, limit=3)
                if hits:
                    snippets = "\n".join(f"- [{h['source']}] {h['text']}" for h in hits)
                    parts.append("Recalled notes & skills:\n" + snippets)
            except Exception:
                pass
        return "\n".join(parts)

    def consolidate_sleep_memory(self, ollama_host: str, model: str = "qwen2.5:1.5b", emit_fn: Callable | None = None) -> dict[str, Any]:
        """Sleeping Memory: distills raw episodic turns into durable facts, projects, and skills."""
        if self._consolidating:
            return {"status": "already_running"}
        prof = self.get_profile()
        episodes = self.recent_episodes(since_ts=float(prof.get("last_consolidated_ts", 0.0)), limit=24)
        if len(episodes) < 2:
            return {"status": "nothing_new", "episodes": len(episodes)}

        self._consolidating = True
        try:
            if emit_fn:
                emit_fn("MEMORY", "Consolidating memories…", state="thinking")
            transcript = "\n".join(f"{e['role']}: {e['text']}" for e in episodes)
            prompt = (
                "Distill this conversation into durable personal memory JSON.\n"
                'Return ONLY JSON: {"summary":"1-2 sentence summary","facts":["durable user preferences/facts"],"projects":["active goals/tasks"],"skills":["software tips learned"]}\n\n'
                f"Conversation:\n{transcript[:3000]}"
            )
            r = httpx.post(
                f"{ollama_host}/api/chat",
                json={
                    "model": model,
                    "messages": [{"role": "user", "content": prompt}],
                    "stream": False,
                    "keep_alive": "10m",
                    "options": {"temperature": 0.1, "num_ctx": 2048, "num_predict": 220, "num_thread": 4},
                },
                timeout=45.0,
            )
            r.raise_for_status()
            raw = (r.json().get("message") or {}).get("content", "")
            m = re.search(r"\{.*\}", raw, flags=re.DOTALL)
            data = json.loads(m.group(0)) if m else {}

            facts = [str(x) for x in (data.get("facts") or []) if str(x).strip()]
            projects = [str(x) for x in (data.get("projects") or []) if str(x).strip()]
            skills = [str(x) for x in (data.get("skills") or []) if str(x).strip()]
            summary = str(data.get("summary") or "").strip()

            newest_ts = float(episodes[-1]["ts"])
            updated = self.update_profile({
                "facts": facts,
                "projects": projects,
                "last_summary": summary or prof.get("last_summary", ""),
                "last_consolidated_ts": newest_ts,
            })

            # Write durable Markdown memory & re-index into LanceDB
            md_lines = ["# Mimi Consolidated Memory\n"]
            if updated.get("user_name"):
                md_lines.append(f"- User: {updated['user_name']}\n")
            if updated.get("last_summary"):
                md_lines.append(f"\n## Recent Summary\n{updated['last_summary']}\n")
            if updated.get("projects"):
                md_lines.append("\n## Active Projects & Focus\n" + "\n".join(f"- {p}" for p in updated["projects"]) + "\n")
            if updated.get("facts"):
                md_lines.append("\n## Preferences & Facts\n" + "\n".join(f"- {f}" for f in updated["facts"]) + "\n")
            if skills:
                md_lines.append("\n## Consolidated Skills\n" + "\n".join(f"- {s}" for s in skills) + "\n")
            self.consolidated_md.write_text("".join(md_lines), encoding="utf-8")
            self.index_text("mimi-memory.md", "".join(md_lines), kind="memory", importance=1.4)

            if emit_fn:
                emit_fn("MEMORY", "Memory consolidated", state="idle")
            return {"status": "consolidated", "facts": len(facts), "projects": len(projects), "summary": summary}
        except Exception as exc:
            return {"status": "error", "error": str(exc)}
        finally:
            self._consolidating = False

    # ---------------- Deferred / Wake Task Queue ----------------
    def list_tasks(self) -> list[dict[str, Any]]:
        if not self.tasks_path.exists():
            return []
        try:
            return json.loads(self.tasks_path.read_text(encoding="utf-8"))
        except Exception:
            return []

    def add_task(self, goal: str, trigger: str = "wake") -> dict[str, Any]:
        with self._lock:
            tasks = self.list_tasks()
            item = {"id": f"t_{int(time.time()*1000)}", "goal": goal.strip(), "trigger": trigger, "status": "pending", "created": time.strftime("%Y-%m-%d %H:%M")}
            tasks.append(item)
            self.tasks_path.write_text(json.dumps(tasks, indent=2), encoding="utf-8")
            return item

    def pop_pending_tasks(self, trigger: str | None = None) -> list[dict[str, Any]]:
        with self._lock:
            tasks = self.list_tasks()
            ready = []
            for t in tasks:
                if t.get("status") == "pending" and (trigger is None or t.get("trigger") == trigger):
                    t["status"] = "dispatched"
                    ready.append(dict(t))
            self.tasks_path.write_text(json.dumps(tasks, indent=2), encoding="utf-8")
            return ready
