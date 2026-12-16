"""Alex smoke test. Proves each local building block works on this machine.
Uses local E:\\Repo\\shared models/tools and local Ollama (zero cloud spend).
Results are saved to <root>\\logs\\smoke-test.txt
"""
import argparse
import os
import pathlib
import subprocess
import time
import traceback

import numpy as np
from dotenv import load_dotenv

ap = argparse.ArgumentParser()
ap.add_argument("--root", default=r"D:\Alex")
ap.add_argument("--e5", action="store_true", help="also test multilingual-e5-large (Swahili capable, 2.2 GB)")
ap.add_argument("--whisper", action="store_true", help="also record 5 s from the mic and transcribe it")
ap.add_argument("--no-play", action="store_true", help="synthesize TTS WAV without playing on speakers")
args = ap.parse_args()

ROOT = pathlib.Path(args.root)
load_dotenv(ROOT / "config" / ".env")
LOG = ROOT / "logs" / "smoke-test.txt"
lines = []
results = {}


def out(s=""):
    print(s, flush=True)
    lines.append(s)


def run(name, fn):
    out("")
    out(f"--- {name} ---")
    t = time.time()
    try:
        fn()
        results[name] = "PASS"
        out(f"RESULT: PASS ({time.time() - t:.1f}s)")
    except Exception as e:  # noqa: BLE001
        results[name] = "FAIL"
        out(f"RESULT: FAIL ({type(e).__name__}: {e})")
        out(traceback.format_exc(limit=3))


def t_system():
    import psutil

    vm = psutil.virtual_memory()
    out(f"Alex root: {ROOT}")
    out(f"RAM available: {vm.available / 2**30:.1f} GB of {vm.total / 2**30:.1f} GB")
    out(f"CPU threads: {psutil.cpu_count(logical=True)}")


def _shared_root():
    v = os.getenv("SEMA_SHARED", "").strip()
    return pathlib.Path(v) if v else ROOT / "shared"


def _pick_kokoro_model():
    shared = _shared_root()
    candidates = [
        os.getenv("KOKORO_MODEL"),
        str(ROOT / "models" / "kokoro" / "kokoro-v1.0.onnx"),
        str(shared / "models" / "kokoro-onnx" / "kokoro-v1.0.onnx"),
        str(ROOT / "models" / "kokoro" / "kokoro-v1.0.int8.onnx"),
        str(shared / "models" / "kokoro-onnx" / "kokoro-v1.0.int8.onnx"),
    ]
    for c in candidates:
        if c and pathlib.Path(c).exists():
            return pathlib.Path(c)
    raise FileNotFoundError("No Kokoro ONNX model found under models/kokoro or the shared models folder")


def _pick_kokoro_voices():
    shared = _shared_root()
    candidates = [
        os.getenv("KOKORO_VOICES"),
        str(ROOT / "models" / "kokoro" / "voices-v1.0.bin"),
        str(shared / "models" / "kokoro-onnx" / "voices-v1.0.bin"),
    ]
    for c in candidates:
        if c and pathlib.Path(c).exists():
            return pathlib.Path(c)
    raise FileNotFoundError("No voices-v1.0.bin found")


def t_tts():
    import soundfile as sf
    from kokoro_onnx import Kokoro

    model_path = _pick_kokoro_model()
    voices_path = _pick_kokoro_voices()
    voice = os.getenv("KOKORO_VOICE", "am_michael")
    out(f"Using model: {model_path.name}, voice: {voice}")
    k = Kokoro(str(model_path), str(voices_path))
    if voice not in k.get_voices():
        voice = "af_heart" if "af_heart" in k.get_voices() else sorted(k.get_voices())[0]
        out(f"Fallback voice: {voice}")

    text = "Good morning. I am Alex, your local advisor. Your first task today is to finish the proposal draft."
    t = time.time()
    samples, sr = k.create(text, voice=voice, speed=1.0, lang="en-us")
    gen = time.time() - t
    dur = len(samples) / sr
    out(f"Speech of {dur:.1f}s generated in {gen:.1f}s. Real-time factor {gen / dur:.2f} (below 1.0 means faster than real time).")
    wav_out = ROOT / "data" / "tts-test.wav"
    sf.write(str(wav_out), samples, sr)
    out(f"Saved WAV: {wav_out}")
    if not args.no_play:
        try:
            import sounddevice as sd

            out("Playing Alex voice now...")
            sd.play(samples, sr)
            sd.wait()
        except Exception as e:  # noqa: BLE001
            out(f"Playback skipped/failed ({e}). Audio saved at {wav_out}")


def cos(a, b):
    a, b = np.asarray(a), np.asarray(b)
    return float(a @ b / (np.linalg.norm(a) * np.linalg.norm(b)))


def bench_embedding(model_name, prefix=""):
    from fastembed import TextEmbedding

    t = time.time()
    m = TextEmbedding(model_name=model_name, cache_dir=str(ROOT / "models" / "fastembed"))
    out(f"{model_name}: loaded in {time.time() - t:.1f}s")
    en = prefix + "The patient has a high fever and a cough."
    sw = prefix + "Mgonjwa ana homa kali na kikohozi."
    other = prefix + "The invoice for the office rent is overdue."
    v_en, v_sw, v_other = list(m.embed([en, sw, other]))
    out(f"  English vs Swahili (same meaning): {cos(v_en, v_sw):.2f}")
    out(f"  English vs unrelated sentence:     {cos(v_en, v_other):.2f}")
    docs = [f"{prefix}Passage {i}: the clinic recorded {i} visits and reviewed the treatment protocol for the quarter." for i in range(48)]
    t = time.time()
    vecs = list(m.embed(docs))
    dt = time.time() - t
    out(f"  Indexing speed: {len(docs) / dt:.1f} short chunks per second (dim={len(vecs[0])})")
    return vecs[0]


def t_embed_and_db():
    import lancedb

    vec = bench_embedding("BAAI/bge-small-en-v1.5")
    db_path = ROOT / "data" / "index" / "smoke.lancedb"
    db = lancedb.connect(str(db_path))
    tbl = db.create_table(
        "smoke",
        data=[{"id": "1", "text": "Alex local memory ready", "vector": vec.tolist()}],
        mode="overwrite",
    )
    hits = tbl.search(vec.tolist()).limit(1).to_list()
    out(f"  LanceDB round-trip hit: '{hits[0]['text']}'")


def t_embed_e5():
    bench_embedding("intfloat/multilingual-e5-large", prefix="passage: ")


def t_vision():
    import mss
    from PIL import Image

    grabber = getattr(mss, "MSS", None) or mss.mss
    with grabber() as s:
        shot = s.grab(s.monitors[1])
        img = Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
    out(f"Screen captured at {img.size[0]}x{img.size[1]}")
    img.thumbnail((1280, 1280))
    p = ROOT / "data" / "shots" / "screen-test.jpg"
    img.save(p, quality=80)
    out(f"Downscaled to {img.size[0]}x{img.size[1]}, {p.stat().st_size // 1024} KB -> {p}")
    out("All vision stays local when paired with local models.")


def t_local_llm():
    import httpx
    from openai import OpenAI

    base_url = os.getenv("OPENAI_BASE_URL", "http://127.0.0.1:11434/v1")
    ollama_host = os.getenv("OLLAMA_HOST", "http://127.0.0.1:11434")
    model = os.getenv("LLM_MODEL", "qwen2.5:1.5b")
    api_key = os.getenv("OPENAI_API_KEY", "ollama")

    r = httpx.get(f"{ollama_host}/api/tags", timeout=10)
    r.raise_for_status()
    names = [m["name"] for m in r.json().get("models", [])]
    out(f"Ollama reachable at {ollama_host} ({len(names)} local models available)")
    if model not in names:
        raise RuntimeError(f"Configured model '{model}' not found in Ollama: {names}")

    client = OpenAI(base_url=base_url, api_key=api_key, timeout=60)
    t = time.time()
    resp = client.chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": "You are Alex, a concise, helpful local personal advisor running offline on the user's PC."},
            {"role": "user", "content": "Introduce yourself in one short sentence and confirm you cost $0 to run."},
        ],
        max_tokens=80,
        temperature=0.2,
    )
    reply = (resp.choices[0].message.content or "").strip()
    out(f"Model: {model} (responded in {time.time() - t:.1f}s, $0 cloud cost)")
    out(f"Alex says: {reply}")


def t_stt_local():
    import sounddevice as sd

    devices = sd.query_devices()
    ins = [d["name"] for d in devices if d["max_input_channels"] > 0]
    outs = [d["name"] for d in devices if d["max_output_channels"] > 0]
    out(f"Audio inputs ({len(ins)}): {ins[:3]}")
    out(f"Audio outputs ({len(outs)}): {outs[:3]}")

    _shared = _shared_root()
    wcpp = pathlib.Path(os.getenv("WHISPER_CPP_EXE", "") or _shared / "tools" / "whisper-cpp" / "Release" / "whisper-cli.exe")
    wcpp_model = pathlib.Path(os.getenv("WHISPER_CPP_MODEL", "") or _shared / "models" / "whisper-cpp" / "ggml-base.en-q5_1.bin")
    sherpa_sw = pathlib.Path(os.getenv("SHERPA_WHISPER_DIR", "") or _shared / "models" / "sherpa-whisper")
    out(f"whisper.cpp CLI present: {wcpp.exists()} ({wcpp})")
    out(f"whisper.cpp EN model present: {wcpp_model.exists()} ({wcpp_model.name})")
    out(f"sherpa Swahili+EN model present: {sherpa_sw.exists()} ({sherpa_sw})")

    wav_out = ROOT / "data" / "tts-test.wav"
    if wcpp.exists() and wcpp_model.exists() and wav_out.exists():
        wav_16k = ROOT / "data" / "tts-test-16k.wav"
        subprocess.run(
            ["ffmpeg", "-y", "-i", str(wav_out), "-ar", "16000", "-ac", "1", str(wav_16k)],
            check=True,
            capture_output=True,
        )
        t = time.time()
        p = subprocess.run(
            [str(wcpp), "-m", str(wcpp_model), "-f", str(wav_16k), "-t", "4", "-nt"],
            check=True,
            capture_output=True,
            text=True,
        )
        transcript = " ".join(ln.strip() for ln in p.stdout.splitlines() if ln.strip())
        out(f"whisper.cpp self-test on Alex TTS ({time.time() - t:.1f}s): {transcript}")


def t_whisper_mic():
    import sounddevice as sd
    from faster_whisper import WhisperModel

    t = time.time()
    m = WhisperModel("small", device="cpu", compute_type="int8", download_root=str(ROOT / "models" / "whisper"))
    out(f"Whisper small loaded in {time.time() - t:.1f}s")
    out("Recording 5 seconds. Speak now (try one English and one Swahili sentence)...")
    rec = sd.rec(5 * 16000, samplerate=16000, channels=1, dtype="float32")
    sd.wait()
    t = time.time()
    segs, info = m.transcribe(rec[:, 0], beam_size=1)
    text = " ".join(s.text for s in segs).strip()
    out(f"Detected language: {info.language} (confidence {info.language_probability:.2f})")
    out(f"Transcript: {text}")
    out(f"Transcribed 5 s of audio in {time.time() - t:.1f}s")


run("System", t_system)
run("Speech out (Kokoro - Alex)", t_tts)
run("Embeddings + LanceDB (bge-small)", t_embed_and_db)
if args.e5:
    run("Embeddings, multilingual (e5-large)", t_embed_e5)
run("Sight (screen capture)", t_vision)
run("Local LLM brain (Alex / Ollama)", t_local_llm)
run("Local STT + Audio devices (whisper.cpp)", t_stt_local)
if args.whisper:
    run("Speech in mic (faster-whisper)", t_whisper_mic)

out("")
out("=== SUMMARY ===")
for k_, v_ in results.items():
    out(f"{v_}  {k_}")
LOG.parent.mkdir(parents=True, exist_ok=True)
LOG.write_text("\n".join(lines), encoding="utf-8")
out(f"\nSaved: {LOG}")
