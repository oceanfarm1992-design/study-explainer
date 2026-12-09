"""Local speech with Kokoro (ONNX). Nothing is sent anywhere: text in, WAV out, on this computer."""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

import numpy as np
import soundfile as sf

from .models import model_paths, models_ok

DEFAULT_VOICE = "af_heart"
SAMPLE_RATE = 24000
_kokoro = None


def _engine():
    global _kokoro
    if _kokoro is None:
        if not models_ok():
            raise RuntimeError("Kokoro model files are missing. Run: study-explainer install-models")
        from kokoro_onnx import Kokoro

        onnx, voices = model_paths()
        _kokoro = Kokoro(str(onnx), str(voices))
    return _kokoro


def list_voices() -> list[str]:
    return sorted(_engine().get_voices())


def _chunks(text: str, limit: int = 450) -> list[str]:
    if len(text) <= limit:
        return [text]
    out, cur = [], ""
    for s in re.split(r"(?<=[.!?])\s+", text):
        if cur and len(cur) + len(s) + 1 > limit:
            out.append(cur)
            cur = ""
        cur = (cur + " " + s).strip()
    if cur:
        out.append(cur)
    return out


def synthesize(text: str, out_path: Path, voice: str = DEFAULT_VOICE, speed: float = 1.0, lang: str = "en-us") -> float:
    """Write a mono WAV and return its duration in seconds. Cached by text+voice+speed."""
    out_path = Path(out_path)
    key = hashlib.sha1(f"{voice}|{speed}|{lang}|{text}".encode()).hexdigest()[:12]
    cached = out_path.with_suffix(f".{key}.wav")
    if not cached.exists():
        eng = _engine()
        parts = []
        for chunk in _chunks(text):
            audio, sr = eng.create(chunk, voice=voice, speed=speed, lang=lang)
            assert sr == SAMPLE_RATE
            parts.append(audio)
            parts.append(np.zeros(int(0.25 * sr), dtype=audio.dtype))
        audio = np.concatenate(parts[:-1]) if len(parts) > 1 else parts[0]
        tmp = cached.with_suffix(".tmp.wav")
        sf.write(str(tmp), audio, SAMPLE_RATE)
        tmp.replace(cached)
    out_path.write_bytes(cached.read_bytes())
    info = sf.info(str(out_path))
    return info.frames / info.samplerate
