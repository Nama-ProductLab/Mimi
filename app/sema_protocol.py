"""sema_protocol.py -- Zamadam bridge for Swahili support.

Zamadam is a cutting-edge reimagination of Sema, developed by Nama Research
Lab. This bridge is optional: when the local Swahili sidecar and nano
classifier are configured (see config/.env), Swahili and bilingual turns get
extra grounding so names, numbers, and clinical terms stay intact. When they
are absent, everything quietly falls back to the main brain.

Configuration (all optional, set in config/.env):
- SEMA_EXE: path to the local sidecar executable.
- SEMA_DIR: folder holding the sidecar executable (sema_sidecar.exe).
- SEMA_NANO_DIR: folder holding the nano classifier ONNX model files.
- SEMA_NANO_MODEL: nano model filename inside SEMA_NANO_DIR.
- SEMA_NANO_CALIBRATION: calibration filename inside SEMA_NANO_DIR.
"""
from __future__ import annotations

import json
import os
import pathlib
import re
import subprocess
import threading
import time
from typing import Any

import numpy as np

CREATE_NO_WINDOW = 0x08000000

SEMA_DIR = pathlib.Path(os.getenv("SEMA_DIR", ""))
SIDECAR_EXE = pathlib.Path(os.getenv("SEMA_EXE", "") or SEMA_DIR / "sema_sidecar.exe")
NANO_DIR = pathlib.Path(os.getenv("SEMA_NANO_DIR", ""))
NANO_MODEL_NAME = os.getenv("SEMA_NANO_MODEL", "nano_int4_ort.onnx")
NANO_CALIBRATION_NAME = os.getenv("SEMA_NANO_CALIBRATION", "calibration.json")

_SW_HINTS = {
    "habari", "vipi", "mambo", "poa", "sawa", "asante", "karibu", "tafadhali", "naomba",
    "niambie", "nieleze", "nisaidie", "mgonjwa", "homa", "kikohozi", "dawa", "vidonge",
    "meza", "hali", "kuna", "kwenye", "katika", "nini", "gani", "lini", "wapi", "nani",
    "kiswahili", "swahili", "ndio", "hapana", "leo", "kesho", "jana", "nyumbani", "kazi",
    "ninataka", "nataka", "naweza", "unaweza", "tufanye", "soma", "andika", "fungua",
}


def looks_swahili(text: str) -> bool:
    words = set(re.findall(r"[a-zA-Z]+", text.lower()))
    if len(words & _SW_HINTS) >= 1:
        return True
    # Common Bantu subject/tense verb prefixes (ni-na-, a-na-, tu-na-, wa-me-, ha-wa-ja-)
    return bool(re.search(r"\b(ni|u|a|tu|m|wa)(na|li|ta|me|ki)(?=[a-z]{2,})", text.lower()))


class SidecarDaemon:
    """Thread-safe persistent JSONL client for the optional local sidecar."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._proc: subprocess.Popen | None = None

    @property
    def available(self) -> bool:
        return SIDECAR_EXE.is_file()

    def _ensure(self) -> subprocess.Popen:
        if self._proc is None or self._proc.poll() is not None:
            self._proc = subprocess.Popen(
                [str(SIDECAR_EXE), "serve"],
                cwd=str(SIDECAR_EXE.parent),
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                encoding="utf-8",
                bufsize=1,
                creationflags=CREATE_NO_WINDOW,
            )
        return self._proc

    def call(self, payload: dict[str, Any]) -> dict[str, Any]:
        if not self.available:
            return {"ok": False, "error": "sidecar not found"}
        with self._lock:
            try:
                proc = self._ensure()
                assert proc.stdin and proc.stdout
                proc.stdin.write(json.dumps(payload, ensure_ascii=False) + "\n")
                proc.stdin.flush()
                line = proc.stdout.readline()
                if not line:
                    self._proc = None
                    return {"ok": False, "error": "sidecar closed"}
                return json.loads(line)
            except Exception as exc:
                self._proc = None
                return {"ok": False, "error": str(exc)}


class NanoClassifier:
    """Optional local nano ONNX classifier for Swahili grounding heads."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._sess = None
        self._tok = None
        self._vocabs: dict[str, list[str]] = {}
        self._cal: dict[str, Any] = {}
        self._out_names: list[str] = []

    @property
    def available(self) -> bool:
        return (NANO_DIR / NANO_MODEL_NAME).is_file() and (NANO_DIR / "tokenizer" / "tokenizer.json").is_file()

    def _ensure(self) -> bool:
        if self._sess is not None:
            return True
        if not self.available:
            return False
        with self._lock:
            if self._sess is not None:
                return True
            import onnxruntime as ort
            from tokenizers import Tokenizer

            self._tok = Tokenizer.from_file(str(NANO_DIR / "tokenizer" / "tokenizer.json"))
            self._vocabs = json.loads((NANO_DIR / "label_vocabs.json").read_text(encoding="utf-8"))
            self._cal = json.loads((NANO_DIR / NANO_CALIBRATION_NAME).read_text(encoding="utf-8"))
            opts = ort.SessionOptions()
            opts.intra_op_num_threads = 2
            opts.inter_op_num_threads = 1
            self._sess = ort.InferenceSession(
                str(NANO_DIR / NANO_MODEL_NAME),
                sess_options=opts,
                providers=["CPUExecutionProvider"],
            )
            self._out_names = [o.name for o in self._sess.get_outputs()]
            return True

    def classify(self, text: str, max_len: int = 48) -> dict[str, Any]:
        if not self._ensure():
            return {"ok": False, "error": "nano classifier not found"}
        t0 = time.perf_counter()
        enc = self._tok.encode(text)
        ids = np.zeros((1, max_len), dtype=np.int64)
        mask = np.zeros((1, max_len), dtype=np.int64)
        n = min(max_len, len(enc.ids))
        if n:
            ids[0, :n] = enc.ids[:n]
            mask[0, :n] = enc.attention_mask[:n]

        outs = self._sess.run(None, {"input_ids": ids, "attention_mask": mask})
        by_name = dict(zip(self._out_names, outs))
        temps = self._cal.get("temperatures", {})
        heads_cal = self._cal.get("heads", {})

        preds: dict[str, Any] = {"ok": True, "latency_ms": round((time.perf_counter() - t0) * 1000.0, 2)}
        for head in ("status", "mode", "pos", "subject", "tense", "negation", "mood"):
            lname = f"logits_{head}"
            if lname not in by_name or head not in self._vocabs:
                continue
            logits = by_name[lname][0].astype(np.float64)
            T = float(temps.get(head, 1.0))
            scaled = logits / max(0.05, T)
            scaled -= np.max(scaled)
            probs = np.exp(scaled)
            probs /= np.sum(probs)
            vocab = self._vocabs[head]
            top_i = int(np.argmax(probs))
            top_p = float(probs[top_i])

            # Prediction set from the calibration file: keep labels within the calibrated threshold.
            q_hat = (
                ((heads_cal.get(head) or {}).get("split_conformal") or {}).get("0.05") or {}
            ).get("q_hat")
            c_set = [vocab[i] for i, p in enumerate(probs) if q_hat is not None and (1.0 - p) <= float(q_hat)]
            if not c_set:
                c_set = [vocab[top_i]]
            preds[head] = {
                "label": vocab[top_i],
                "conf": round(top_p, 4),
                "prediction_set": c_set[:3],
            }
        return preds


class SemaBridge:
    """Optional Zamadam bridge: local sidecar plus nano classifier for Swahili turns."""

    def __init__(self) -> None:
        self.sys0 = SidecarDaemon()
        self.sys1 = NanoClassifier()

    def status(self) -> dict[str, Any]:
        ping = self.sys0.call({"cmd": "ping"}) if self.sys0.available else {"ok": False}
        return {
            "protocol": "Zamadam supportive Sema protocol",
            "sys0_available": self.sys0.available,
            "sys0_ping": ping,
            "sys1_available": self.sys1.available,
            "sys1_model": "nano neural classifier (ONNX, optional)",
        }

    def prepare_context(self, text: str) -> dict[str, Any]:
        """Run the optional sidecar and nano classifier for Swahili/bilingual input."""
        sidecar = self.sys0.call({"cmd": "sidecar", "text": text}) if self.sys0.available else {}
        sc_data = sidecar.get("data") if isinstance(sidecar.get("data"), dict) else {}
        probe = f"Analyze Kiswahili/bilingual input: '{text}'"
        sys1 = self.sys1.classify(probe) if self.sys1.available else {}

        hints = []
        if sc_data.get("sys2_text") and sc_data.get("sys2_text") != text:
            hints.append(f"Sidecar protected text: {sc_data['sys2_text']}")
        if sc_data.get("slot_hints"):
            hints.append(f"Protected slots: {json.dumps(sc_data['slot_hints'])}")
        if sys1.get("ok"):
            m = sys1.get("mode", {})
            p = sys1.get("pos", {})
            s = sys1.get("subject", {})
            t = sys1.get("tense", {})
            hints.append(
                f"Neural grounding ({sys1.get('latency_ms')}ms): mode={m.get('label')} ({m.get('conf')}), "
                f"pos={p.get('label')}, subject={s.get('label')}, tense={t.get('label')}, set_size={len(m.get('prediction_set', []))}"
            )
        return {
            "sidecar": sc_data,
            "sys1": sys1,
            "grounding_note": "\n".join(hints),
        }

    def realign_reply(self, reply: str, sidecar_env: dict[str, Any]) -> str:
        if not self.sys0.available or not sidecar_env or not sidecar_env.get("slot_hints"):
            return reply
        res = self.sys0.call({
            "cmd": "realign",
            "text": reply,
            "sidecar": {
                "protected": sidecar_env.get("protected"),
                "sys2_text": sidecar_env.get("sys2_text", ""),
                "slot_hints": sidecar_env.get("slot_hints", []),
            },
            "bilingual": True,
        })
        data = res.get("data") if isinstance(res.get("data"), dict) else {}
        return data.get("text") or reply
