"""Speak each point with Kokoro, draw animated frames, and assemble an MP4 with ffmpeg.

Frames are streamed straight into ffmpeg (no PNG files on disk). Each spoken point becomes one short clip;
the clips are joined at the end. Frame counts come from the running total of time, so the picture never
drifts away from the narration however long the video is.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from pathlib import Path

import numpy as np
import soundfile as sf

from . import ground, tts
from .anim import Canvas, set_theme, smooth

LEAD, TAIL = 0.45, 0.55
FPS = 30
ANIM_FRAMES = 21  # 0.7 s of entrance motion at the start of every point
WIPE = 0.4        # seconds of scene transition on each side of a scene change
ZOOM = 0.04       # camera push-in across a scene (4 %)
MOTION_FPS = {"smooth": 15, "normal": 10, "low": 5, "off": 0}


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


def emphasis_times(point: dict | None, words: list[str], starts: list[float]) -> list[float]:
    """When the narration says a word from the point's heading or chip: those moments get an underline and pulse.
    Only words already on screen are emphasised, so emphasis never adds content."""
    if not point:
        return []
    keys = {ground.stem(t) for t in ground.tokens(point.get("head", "") + " " + point.get("chip", ""))
            if t not in ground.STOP and len(t) >= 3}
    out = []
    for w, st in zip(words, starts):
        toks = [t for t in ground.tokens(w) if len(t) >= 3]
        if toks and ground.stem(toks[0]) in keys:
            out.append(st)
    return out


def frame_plan(nframes: int, start_frame: int, t0: float, dur: float, anim_frames: int, hold_fps: int,
               wipe_in: bool, wipe_out: bool, cap_marks: list[float], emph: list[float]) -> list[bool]:
    """For each frame of a step: True when it must be drawn fresh, False when the previous picture can repeat.
    Motion-heavy moments (entrances, wipes, emphasis) are drawn at the full frame rate; quiet holds at hold_fps."""
    plan, last_tick, mi = [], None, 0
    marks = sorted(cap_marks)
    for i in range(nframes):
        t = (start_frame + i) / FPS - t0
        fresh = i == 0 or i < anim_frames
        fresh |= wipe_in and t < WIPE
        fresh |= wipe_out and t > dur - WIPE
        fresh |= any(0 <= t - e < 0.55 for e in emph)
        while mi < len(marks) and marks[mi] <= t:
            mi += 1
            fresh = True
        if hold_fps:
            tick = int(t * hold_fps)
            if tick != last_tick:
                fresh = True
                last_tick = tick
        plan.append(fresh)
    return plan


def _frames_job(job: dict):
    """Draw and encode one spoken point as its own clip. Runs in a worker process."""
    set_theme(job.get("theme"))
    w, h = job["size"]
    cv = Canvas(w, h, assets=job.get("assets"))
    dur, t0 = job["dur"], job["t0"]
    words, starts = job["words"], job["starts"]
    chunks = chunk_ids(words)
    ends_at = (starts[-1] + 0.9) if starts else 0.0
    ends_at = min(ends_at, job["speech_end"] + 0.35) if starts else 0.0
    f0 = round(t0 * FPS)
    nframes = max(1, round((t0 + dur) * FPS) - f0)
    hold_fps = job["hold_fps"]
    emph = job.get("emph", [])
    first_e = min(emph) if emph else (starts[0] + 0.3 if starts else None)
    cap_marks = list(starts) + [ends_at]
    plan = frame_plan(nframes, f0, t0, dur, ANIM_FRAMES, hold_fps, job["wipe_in"], job["wipe_out"], cap_marks, emph)
    sc_t0, sc_dur, total = job["scene_t0"], job["scene_dur"], job["total"]

    out = Path(job["clip"])
    cmd = [ffmpeg_exe(), "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}", "-r", str(FPS),
           "-i", "-", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
           "-threads", "2", "-r", str(FPS), str(out)]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    buf = None
    try:
        for i in range(nframes):
            if plan[i] or buf is None:
                tl = (f0 + i) / FPS - t0           # time inside this point
                tg = (f0 + i) / FPS                # time in the whole video
                p = min(1.0, i / (ANIM_FRAMES - 1))
                fx = {"progress": job["idx"] / job["n"]}
                if hold_fps:
                    fx["t"] = tg
                    fx["zoom"] = 1 + ZOOM * smooth((tg - sc_t0) / max(sc_dur, 1e-3))
                if first_e is not None and tl >= first_e:
                    fx["ul"] = min(1.0, (tl - first_e) / 0.4)
                pulses = [tl - e for e in emph if 0 <= tl - e < 0.55]
                if pulses:
                    fx["pulse"] = 1 - min(pulses) / 0.55
                if job["wipe_in"] and tl < WIPE:
                    fx["wipe"] = (tl / WIPE, "in")
                elif job["wipe_out"] and tl > dur - WIPE:
                    fx["wipe"] = ((tl - (dur - WIPE)) / WIPE, "out")
                if tg < 0.6:
                    fx["fade"] = tg / 0.6
                elif tg > total - 0.8:
                    fx["fade"] = max(0.0, (total - tg) / 0.8)
                cap = _cap_at(words, starts, ends_at, chunks, tl)
                im = cv.frame(job["scene"], job["idx"], job["n"], job["upto"], p, job["srcs"], job["layout"],
                              job["credit"], cap, fx)
                buf = im.tobytes()
            proc.stdin.write(buf)
        proc.stdin.close()
        err = proc.stderr.read().decode(errors="replace")
        if proc.wait():
            raise RuntimeError(f"ffmpeg failed: {err[-800:]}")
    finally:
        if proc.poll() is None:
            proc.kill()
    return job["name"], str(out), nframes


def resolve_motion(motion: str | None, size) -> int:
    """Frames per second for the quiet parts of each point. 'auto' = smooth at 1080p, normal below."""
    motion = (motion or "auto").lower()
    if motion == "auto":
        motion = "smooth" if size[0] >= 1920 else "normal"
    if motion not in MOTION_FPS:
        raise ValueError(f"motion must be auto, {', '.join(MOTION_FPS)} (got {motion!r})")
    return MOTION_FPS[motion]


def build(project: Path, voice: str = tts.DEFAULT_VOICE, size=(1920, 1080), speed: float = 1.0,
          strict: bool = False, log=print, script: dict | None = None, source: dict | None = None,
          skip_grounding: bool = False, motion: str | None = "auto", theme: str | None = None,
          fallback_theme: str | None = None) -> Path:
    """Validate -> speak -> animate -> encode. `skip_grounding` exists only for internal tooling; the CLI/MCP never set it."""
    started = time.time()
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
    hold_fps = resolve_motion(motion, size)
    theme = set_theme(theme or script.get("theme") or fallback_theme)  # explicit > script > saved preference
    lang = script.get("language", "en-us")
    work = project / "work"
    (work / "audio").mkdir(parents=True, exist_ok=True)
    clips_dir = work / "clips"
    if clips_dir.exists():
        shutil.rmtree(clips_dir)
    clips_dir.mkdir(parents=True)
    scenes = script["scenes"]
    n = len(scenes)
    credit = script.get("credit") or f"Based on: {source['file']}"
    assets = {im["id"]: {"path": str((project / im["file"]).resolve()), "locator": im.get("locator", "")}
              for im in source.get("images", [])}

    # 1) speech first: its length decides how long each point stays on screen
    steps, chunks, t_cursor = [], [], 0.0
    for si, sc in enumerate(scenes, 1):
        if sc.get("kind") == "title":
            texts = [(sc.get("narration") or sc.get("title", ""), None)]
        else:
            texts = [(p["narration"], k) for k, p in enumerate(sc["points"])]
        scene_steps = []
        for k, (text, upto) in enumerate(texts):
            wav = work / "audio" / f"s{si:02d}_{k}.wav"
            a = tts.synthesize(text, wav, voice=voice, speed=speed, lang=lang)
            tail = 1.0 if si == 1 else TAIL
            if si == n and k == len(texts) - 1:
                tail = 1.8
            data, sr = sf.read(str(wav), dtype="float32")
            chunks += [np.zeros(int(round(LEAD * sr)), dtype="float32"), data, np.zeros(int(round(tail * sr)), dtype="float32")]
            dur = (int(round(LEAD * sr)) + len(data) + int(round(tail * sr))) / sr  # exactly the audio length
            sp0, sp1 = speech_bounds(data, sr)
            srcs = [_locators(source, p.get("cites", [])) for p in sc.get("points", [])]
            words = text.split()
            starts = word_starts(text, LEAD + sp0, LEAD + sp1)
            point = sc["points"][upto] if upto is not None else None
            st = dict(scene=sc, idx=si, n=n, upto=upto, srcs=srcs, layout=sc.get("layout", "list"),
                      credit=credit, size=size, name=f"s{si:02d}_{k}", dur=dur, t0=t_cursor,
                      words=words, starts=starts, speech_end=LEAD + sp1, emph=emphasis_times(point, words, starts),
                      hold_fps=hold_fps, theme=theme, assets=assets, wipe_in=False, wipe_out=False,
                      clip=str(clips_dir / f"s{si:02d}_{k:02d}.mp4"))
            t_cursor += dur
            scene_steps.append(st)
        scene_steps[0]["wipe_in"] = si > 1 and hold_fps > 0
        scene_steps[-1]["wipe_out"] = si < n and hold_fps > 0
        sc_t0 = scene_steps[0]["t0"]
        sc_dur = sum(s["dur"] for s in scene_steps)
        for s in scene_steps:
            s["scene_t0"], s["scene_dur"] = sc_t0, sc_dur
        steps += scene_steps
        log(f"scene {si}/{n} spoken")
    for st in steps:
        st["total"] = t_cursor

    # 2) frames, drawn and encoded in parallel (one clip per spoken point)
    workers = max(1, (os.cpu_count() or 2) - 1)
    try:
        with ProcessPoolExecutor(max_workers=workers) as ex:
            for i, _ in enumerate(ex.map(_frames_job, steps), 1):
                if i % 5 == 0 or i == len(steps):
                    log(f"frames: {i}/{len(steps)} points drawn")
    except (OSError, NotImplementedError, BrokenProcessPool) as e:  # restricted environments without multiprocessing
        log(f"parallel drawing unavailable ({e}); drawing serially")
        for st in steps:
            _frames_job(st)

    # 3) join the clips, add the narration
    audio = np.concatenate(chunks)
    wav_all = work / "narration.wav"
    sf.write(str(wav_all), audio, tts.SAMPLE_RATE)
    listing = work / "list.txt"
    listing.write_text("".join(f"file '{Path(s['clip']).resolve().as_posix()}'\n" for s in steps), encoding="utf-8")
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
    minutes = len(audio) / tts.SAMPLE_RATE / 60
    log(f"done: {out}  ({minutes:.1f} min)")
    try:  # local usage log feeds the preferences / feedback summary; never leaves this computer by itself
        from . import prefs

        prefs.log_usage({
            "event": "render", "project": project.name, "file_type": Path(source.get("file", "")).suffix.lower(),
            "scenes": n, "points": len(steps), "layouts": [sc.get("layout", "list") for sc in scenes if sc.get("kind") != "title"],
            "images": sum(1 for sc in scenes if sc.get("image")), "minutes": round(minutes, 2),
            "render_seconds": round(time.time() - started, 1), "size": f"{size[0]}x{size[1]}",
            "motion": motion or "auto", "theme": theme, "voice": voice, "speed": speed,
        })
    except Exception:
        pass
    return out
