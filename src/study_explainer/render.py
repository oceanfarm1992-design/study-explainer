"""Speak each point with Kokoro, draw animated frames, and assemble an MP4 with ffmpeg."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import soundfile as sf

from . import ground, tts
from .anim import Canvas

LEAD, TAIL = 0.45, 0.55
FPS = 30
ANIM_FRAMES = 21  # 0.7 s of motion at the start of every point, then a still hold


def ffmpeg_exe() -> str:
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    try:
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception as e:  # pragma: no cover
        raise RuntimeError("ffmpeg not found. Install ffmpeg or run: pip install imageio-ffmpeg") from e


def _run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError(f"ffmpeg failed: {r.stderr[-800:]}")


def _locators(source: dict, cites: list[str]) -> str:
    loc = {u["id"]: u["locator"] for u in source["units"]}
    return ", ".join(loc[c] for c in cites if c in loc)


def speech_bounds(data: np.ndarray, sr: int) -> tuple[float, float]:
    """Start and end (seconds) of the audible speech inside a clip."""
    loud = np.flatnonzero(np.abs(data) > 0.02)
    if len(loud) == 0:
        return 0.0, len(data) / sr
    return loud[0] / sr, (loud[-1] + 1) / sr


def word_starts(text: str, t0: float, t1: float) -> list[float]:
    """Estimate when each word starts: speech time shared out by word length, with pauses at punctuation."""
    words = text.split()
    weights = []
    for w in words:
        wt = len(re.sub(r"\W", "", w)) + 1.5
        if w.endswith((",", ";", ":")):
            wt += 2.5
        elif w.endswith((".", "!", "?")):
            wt += 5.0
        weights.append(wt)
    total = sum(weights) or 1.0
    starts, acc = [], 0.0
    for wt in weights:
        starts.append(t0 + (t1 - t0) * acc / total)
        acc += wt
    return starts


def chunk_ids(words: list[str], max_words: int = 7) -> list[int]:
    """Group words into short caption phrases that break at sentence ends and commas."""
    ids, cid, n = [], 0, 0
    for w in words:
        ids.append(cid)
        n += 1
        if w.endswith((".", "!", "?")) or n >= max_words or (w.endswith((",", ";", ":")) and n >= 4):
            cid += 1
            n = 0
    return ids


def _cap_at(words, starts, ends_at, chunks, t):
    """Caption state at time t: (words in this phrase, index of the current word) or None."""
    if not words or t < starts[0] or t >= ends_at:
        return None
    i = max(j for j, st in enumerate(starts) if st <= t)
    cid = chunks[i]
    idxs = [j for j, c in enumerate(chunks) if c == cid]
    return ([words[j] for j in idxs], i - idxs[0])


def _frames_job(job: dict):
    """Draw one step: 0.7 s of motion, then a still per spoken word. Runs in a worker process.
    Returns [(png path, seconds)] covering exactly the step's duration."""
    cv = Canvas(*job["size"])
    out = Path(job["dir"])
    name, dur = job["name"], job["dur"]
    words, starts = job["words"], job["starts"]
    chunks = chunk_ids(words)
    ends_at = (starts[-1] + 0.9) if starts else 0.0
    ends_at = min(ends_at, job["speech_end"] + 0.35) if starts else 0.0
    anim_t = ANIM_FRAMES / FPS
    files = []

    def draw(p, t, tag):
        cap = _cap_at(words, starts, ends_at, chunks, t)
        im = cv.frame(job["scene"], job["idx"], job["n"], job["upto"], p, job["srcs"], job["layout"], job["credit"], cap)
        path = out / f"{name}_{tag}.png"
        im.save(path, compress_level=1)
        return path

    for i in range(ANIM_FRAMES):
        files.append((draw(i / (ANIM_FRAMES - 1), i / FPS, f"a{i:03d}"), 1 / FPS))
    marks = sorted({t for t in starts if t > anim_t} | ({ends_at} if ends_at > anim_t else set()))
    bounds = [anim_t] + [m for m in marks if m < dur] + [dur]
    for j in range(len(bounds) - 1):
        d_ = bounds[j + 1] - bounds[j]
        if d_ <= 1e-3:
            continue
        files.append((draw(1.0, bounds[j] + 1e-4, f"h{j:03d}"), d_))
    return name, [(str(p), d_) for p, d_ in files]


def build(project: Path, voice: str = tts.DEFAULT_VOICE, size=(1920, 1080), speed: float = 1.0,
          strict: bool = False, log=print, script: dict | None = None, source: dict | None = None,
          skip_grounding: bool = False) -> Path:
    """Validate -> speak -> animate -> encode. `skip_grounding` exists only for internal tooling; the CLI/MCP never set it."""
    project = Path(project)
    source = source or json.loads((project / "source.json").read_text(encoding="utf-8"))
    script = script or json.loads((project / "script.json").read_text(encoding="utf-8"))
    if not skip_grounding:
        rep = ground.validate(script, source, strict=strict)
        if not rep.ok:
            raise ValueError("Refusing to render: the script is not fully supported by the study notes.\n" + ground.format_report(rep))
        log(ground.format_report(rep))
    else:
        rep = None
    lang = script.get("language", "en-us")
    work = project / "work"
    (work / "audio").mkdir(parents=True, exist_ok=True)
    (work / "frames").mkdir(parents=True, exist_ok=True)
    scenes = script["scenes"]
    n = len(scenes)
    credit = script.get("credit") or f"Based on: {source['file']}"

    # 1) speech first: its length decides how long each point stays on screen
    steps, chunks = [], []
    for si, sc in enumerate(scenes, 1):
        if sc.get("kind") == "title":
            texts = [(sc.get("narration") or sc.get("title", ""), None)]
        else:
            texts = [(p["narration"], k) for k, p in enumerate(sc["points"])]
        for k, (text, upto) in enumerate(texts):
            wav = work / "audio" / f"s{si:02d}_{k}.wav"
            a = tts.synthesize(text, wav, voice=voice, speed=speed, lang=lang)
            tail = 1.0 if si == 1 else TAIL
            if si == n and k == len(texts) - 1:
                tail = 1.8
            dur = LEAD + a + tail
            data, sr = sf.read(str(wav), dtype="float32")
            chunks += [np.zeros(int(LEAD * sr), dtype="float32"), data, np.zeros(int(tail * sr), dtype="float32")]
            sp0, sp1 = speech_bounds(data, sr)
            srcs = [_locators(source, p.get("cites", [])) for p in sc.get("points", [])]
            steps.append(dict(scene=sc, idx=si, n=n, upto=upto, srcs=srcs, layout=sc.get("layout", "list"),
                              credit=credit, size=size, dir=str(work / "frames"), name=f"s{si:02d}_{k}", dur=dur,
                              words=text.split(), starts=word_starts(text, LEAD + sp0, LEAD + sp1),
                              speech_end=LEAD + sp1))
        log(f"scene {si}/{n} spoken")

    # 2) frames, in parallel
    try:
        results = {}
        with ProcessPoolExecutor(max_workers=max(1, os.cpu_count() or 1)) as ex:
            for i, (nm, files) in enumerate(ex.map(_frames_job, steps), 1):
                results[nm] = files
                if i % 10 == 0:
                    log(f"frames: {i}/{len(steps)} points drawn")
    except Exception as e:  # e.g. restricted environments without multiprocessing
        log(f"parallel drawing unavailable ({e}); drawing serially")
        results = dict(_frames_job(st) for st in steps)
    for st in steps:
        st["files"] = results[st["name"]]

    # 3) one encoded file per scene
    scene_files = []
    for si in range(1, n + 1):
        group = [s for s in steps if s["idx"] == si]
        scene_files.append(_encode_scene(work / "frames", si, group, fade_in=(si == 1)))
        log(f"scene {si}/{n} encoded")

    audio = np.concatenate(chunks)
    wav_all = work / "narration.wav"
    sf.write(str(wav_all), audio, tts.SAMPLE_RATE)
    listing = work / "list.txt"
    listing.write_text("".join(f"file '{p.resolve().as_posix()}'\n" for p in scene_files), encoding="utf-8")
    silent = work / "video_only.mp4"
    _run([ffmpeg_exe(), "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(listing), "-c", "copy", str(silent)])
    out = project / "explainer.mp4"
    tmp = project / "explainer.tmp.mp4"
    _run([ffmpeg_exe(), "-y", "-v", "error", "-i", str(silent), "-i", str(wav_all), "-map", "0:v", "-map", "1:a",
          "-c:v", "copy", "-af", "loudnorm=I=-16:TP=-1.5:LRA=11", "-c:a", "aac", "-b:a", "160k", "-ar", "44100",
          "-shortest", "-movflags", "+faststart", str(tmp)])
    tmp.replace(out)
    if rep is not None:
        (project / "script.report.txt").write_text(ground.format_report(rep), encoding="utf-8")
    log(f"done: {out}  ({len(audio) / tts.SAMPLE_RATE / 60:.1f} min)")
    return out


def _encode_scene(dir_: Path, si: int, group: list[dict], fade_in=False) -> Path:
    """One MP4 per scene from a concat list of (still, duration) pairs."""
    out = dir_.parent / f"scene_{si:02d}.mp4"
    lst = dir_.parent / f"scene_{si:02d}.txt"
    lines, last = [], None
    for st in group:
        for path, d_ in st["files"]:
            lines.append(f"file '{Path(path).resolve().as_posix()}'\nduration {d_:.5f}\n")
            last = path
    lines.append(f"file '{Path(last).resolve().as_posix()}'\n")  # concat demuxer needs the last file repeated
    lst.write_text("".join(lines), encoding="utf-8")
    tmp = out.with_name(out.stem + ".tmp.mp4")
    vf = f"fps={FPS},format=yuv420p" + (",fade=t=in:d=0.5" if fade_in else "")
    _run([ffmpeg_exe(), "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(lst), "-vf", vf,
          "-c:v", "libx264", "-crf", "18", "-preset", "veryfast", "-pix_fmt", "yuv420p", "-r", str(FPS), str(tmp)])
    tmp.replace(out)
    return out
