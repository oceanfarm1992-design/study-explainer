"""Download and locate the Kokoro text-to-speech model files (runs fully offline afterwards)."""
from __future__ import annotations

import hashlib
import os
import sys
import urllib.request
from pathlib import Path

BASE = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/"
MODEL_FILES = {
    "kokoro-v1.0.onnx": {
        "url": BASE + "kokoro-v1.0.onnx",
        "size": 325532387,
        "sha256": "7d5df8ecf7d4b1878015a32686053fd0eebe2bc377234608764cc0ef3636a6c5",
    },
    "voices-v1.0.bin": {
        "url": BASE + "voices-v1.0.bin",
        "size": 28214398,
        "sha256": "bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d",
    },
}


def home() -> Path:
    return Path(os.environ.get("STUDY_EXPLAINER_HOME", Path.home() / ".study-explainer"))


def models_dir() -> Path:
    return home() / "models"


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def model_paths() -> tuple[Path, Path]:
    d = models_dir()
    return d / "kokoro-v1.0.onnx", d / "voices-v1.0.bin"


def models_ok(verify_hash: bool = False) -> bool:
    for name, meta in MODEL_FILES.items():
        p = models_dir() / name
        if not p.exists() or p.stat().st_size != meta["size"]:
            return False
        if verify_hash and _sha256(p) != meta["sha256"]:
            return False
    return True


def ensure_models(log=print) -> None:
    """Download any missing/corrupt model file. Safe to run repeatedly."""
    d = models_dir()
    d.mkdir(parents=True, exist_ok=True)
    for name, meta in MODEL_FILES.items():
        target = d / name
        if target.exists() and target.stat().st_size == meta["size"] and _sha256(target) == meta["sha256"]:
            log(f"[ok] {name} already present")
            continue
        log(f"[download] {name} ({meta['size'] / 1e6:.0f} MB) -> {target}")
        tmp = target.with_suffix(target.suffix + ".part")
        req = urllib.request.Request(meta["url"], headers={"User-Agent": "study-explainer"})
        with urllib.request.urlopen(req) as r, open(tmp, "wb") as out:
            done, last = 0, -1
            while True:
                block = r.read(1 << 20)
                if not block:
                    break
                out.write(block)
                done += len(block)
                pct = int(done * 100 / meta["size"])
                if pct != last and pct % 10 == 0:
                    log(f"    {pct}%")
                    last = pct
        if tmp.stat().st_size != meta["size"] or _sha256(tmp) != meta["sha256"]:
            tmp.unlink(missing_ok=True)
            sys.exit(f"Checksum mismatch for {name}; download was incomplete or altered. Run again.")
        tmp.replace(target)
        log(f"[ok] {name}")
