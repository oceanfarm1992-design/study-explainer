"""Speak each point with Kokoro, draw animated frames, and assemble an MP4 with ffmpeg."""
from __future__ import annotations

import json
import os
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


def _frames_job(job: dict):
    """Draw the motion frames and the final hold frame for one step (runs in a worker process)."""
    cv = Canvas(*job["size"])
    out = Path(job["dir"])
    name = job["name"]
    sc = job["scene"]
    last = None
    for i in range(ANIM_FRAMES):
        p = i / (ANIM_FRAMES - 1)
        if sc.get("kind") == "title":
            im = cv.title_frame(sc, job["idx"], job["n"], job["credit"], p)
        else:
            im = cv.points_frame(sc, job["idx"], job["n"], job["upto"], p, job["srcs"], job["layout"])
        im.save(out / f"{name}_{i:03d}.png", compress_level=1)
        last = im
    last.save(out / f"{name}_hold.png", compress_level=1)
    return name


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
            srcs = [_locators(source, p.get("cites", [])) for p in sc.get("points", [])]
            steps.append(dict(scene=sc, idx=si, n=n, upto=upto, srcs=srcs, layout=sc.get("layout", "list"),
                              credit=credit, size=size, dir=str(work / "frames"), name=f"s{si:02d}_{k}", dur=dur))
        log(f"scene {si}/{n} spoken")

    # 2) frames, in parallel
    try:
        with ProcessPoolExecutor(max_workers=max(1, os.cpu_count() or 1)) as ex:
            for i, _ in enumerate(ex.map(_frames_job, steps), 1):
                if i % 10 == 0:
                    log(f"frames: {i}/{len(steps)} points drawn")
    except Exception as e:  # e.g. restricted environments without multiprocessing
        log(f"parallel drawing unavailable ({e}); drawing serially")
        for st in steps:
            _frames_job(st)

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
    out = dir_.parent / f"scene_{si:02d}.mp4"
    cmd = [ffmpeg_exe(), "-y", "-v", "error"]
    fc, labels = [], []
    for k, st in enumerate(group):
        name = st["name"]
        cmd += ["-framerate", str(FPS), "-i", str(dir_ / f"{name}_%03d.png")]
        cmd += ["-framerate", str(FPS), "-i", str(dir_ / f"{name}_hold.png")]
        hold = max(0.04, st["dur"] - ANIM_FRAMES / FPS)
        fc.append(f"[{2 * k}:v]format=yuv420p,setpts=PTS-STARTPTS[m{k}]")
        fc.append(f"[{2 * k + 1}:v]format=yuv420p,loop=-1:1,trim=duration={hold:.3f},setpts=PTS-STARTPTS[h{k}]")
        labels += [f"[m{k}]", f"[h{k}]"]
    fc.append("".join(labels) + f"concat=n={len(labels)}:v=1:a=0,fps={FPS}{',fade=t=in:d=0.5' if fade_in else ''}[o]")
    tmp = out.with_name(out.stem + ".tmp.mp4")
    cmd += ["-filter_complex", ";".join(fc), "-map", "[o]", "-c:v", "libx264", "-crf", "18", "-preset", "veryfast",
            "-pix_fmt", "yuv420p", "-r", str(FPS), str(tmp)]
    _run(cmd)
    tmp.replace(out)
    return out
