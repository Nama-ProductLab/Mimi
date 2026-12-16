"""launcher.pyw -- Instant (<1s) native Windows launcher for Mimi.exe."""
import ctypes
import os
import pathlib
import subprocess
import sys


def _resolve_root() -> pathlib.Path:
    if env := os.getenv("MIMI_ROOT") or os.getenv("ALEX_ROOT"):
        p = pathlib.Path(env)
        if (p / "app" / "desktop.pyw").exists():
            return p
    if getattr(sys, "frozen", False):
        exe_dir = pathlib.Path(sys.executable).resolve().parent
        for cand in (exe_dir, exe_dir.parent, pathlib.Path(r"D:\Mimi"), pathlib.Path(r"D:\Alex")):
            if (cand / "app" / "desktop.pyw").exists():
                return cand
    return pathlib.Path(r"D:\Mimi")


def main() -> None:
    root = _resolve_root()
    pyw = root / "venv" / "Scripts" / "pythonw.exe"
    script = root / "app" / "desktop.pyw"
    if not pyw.exists():
        pyw = root / "venv" / "Scripts" / "python.exe"
    if not pyw.exists() or not script.exists():
        ctypes.windll.user32.MessageBoxW(
            0,
            f"Missing Mimi runtime files under {root}.",
            "Mimi Launcher",
            0x10,
        )
        return

    env = dict(os.environ)
    env["MIMI_ROOT"] = str(root)
    env["ALEX_ROOT"] = str(root)
    _shared = root / "shared"
    if _shared.exists():
        env.setdefault("SEMA_SHARED", str(_shared))
        env.setdefault("OLLAMA_MODELS", str(_shared / "models" / "ollama"))
    env.setdefault("HF_HOME", str(root / "models" / "hf"))
    env.setdefault("FASTEMBED_CACHE_PATH", str(root / "models" / "fastembed"))

    subprocess.Popen(
        [str(pyw), str(script)],
        cwd=str(root),
        env=env,
        creationflags=0x08000000,
    )


if __name__ == "__main__":
    main()
