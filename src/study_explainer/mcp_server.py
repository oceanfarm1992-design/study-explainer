"""MCP server so Claude Code, Codex (or any MCP client) can drive the pipeline.

The agent does the *thinking* (writing the script from the notes). This server does everything that must
be mechanical and local: reading files, the grounding gate, Kokoro speech, video rendering, and remembering
the user's preferences and feedback (on this computer only).
"""
from __future__ import annotations

import json
from pathlib import Path

from mcp.server.fastmcp import FastMCP

from . import ground, prefs, project_dir
from .extract import extract, save_source

mcp = FastMCP("study-explainer")


def _proj(name: str) -> Path:
    p = Path(name)
    return p if (p / "source.json").exists() else project_dir(name)


@mcp.tool()
def get_preferences() -> str:
    """Call at the start of every video request (after check_setup). Returns the user's saved preferences
    (voice, speed, theme, motion, layouts they like/avoid, style wishes) and what their past feedback says.
    Follow it for style, pacing and layout choice. It never changes what the notes say."""
    return prefs.lessons()


@mcp.tool()
def set_preferences(updates_json: str) -> str:
    """Save the user's preferences when they state one ("always use the light theme", "slower voice",
    "I like cards"). updates_json is an object with any of:
    voice, speed (0.5-2.0), theme (midnight|paper|chalk), motion (auto|smooth|normal|low|off),
    quality (auto|1080p|720p), style_notes (list of short wishes), prefer_layouts, avoid_layouts,
    share_feedback / share_comments (true/false: change ONLY when the user explicitly says so)."""
    try:
        upd = json.loads(updates_json)
        if not isinstance(upd, dict):
            return "updates_json must be a JSON object"
        cur = prefs.save(upd)
    except (ValueError, json.JSONDecodeError) as e:
        return f"not saved: {e}"
    return "saved. current preferences:\n" + json.dumps(cur, indent=1)


@mcp.tool()
def extract_source(file_path: str, project: str = "") -> str:
    """Read an uploaded study file (.pptx .docx .pdf .md .txt) into numbered source units S1, S2, ...
    Returns the project name, ALL unit texts, and the pictures found in each unit (id, size, file path).
    The script may only use what these units say. Pictures may be shown (layout 'image') only in a scene that
    cites the picture's unit. You may open a picture file to judge whether it is relevant, but the narration
    must still come only from the unit TEXT."""
    src = extract(file_path)
    proj = project_dir(project or Path(file_path).stem)
    save_source(src, proj)
    pics: dict[str, list[str]] = {}
    for im in src.get("images", []):
        pics.setdefault(im["unit"], []).append(
            f"{im['id']} ({im['width']}x{im['height']}{', whole page' if im['kind'] == 'page' else ''}) -> {(proj / im['file']).resolve()}")
    body = "\n\n".join(
        f"[{u['id']}] ({u['locator']})\n{u['text']}" + ("\npictures: " + "; ".join(pics[u["id"]]) if u["id"] in pics else "")
        for u in src["units"])
    return (f"project: {proj.name}\nfile: {src['file']}\nunits: {len(src['units'])}\n"
            f"pictures: {len(src.get('images', []))}\n\n{body}")


@mcp.tool()
def save_script(project: str, script_json: str, strict: bool = False) -> str:
    """Save script.json for a project and run the grounding gate. Returns errors to fix, or a pass message.
    Call again after fixing until it passes. Rendering is refused while errors remain.

    script_json format:
    {"language":"en-us","credit":"optional text","theme":"optional: midnight|paper|chalk",
     "scenes":[
      {"kind":"title","title":"...","subtitle":"...","narration":"...","cites":["S1"]},
      {"tag":"SMALL LABEL","title":"Scene title","layout":"list|cards|flow|equation|tree|image",
       "image":"image layout only: a picture id such as S3-img1 or S4-page",
       "points":[
         {"head":"short heading","detail":"optional on-screen sentence (<230 chars)",
          "chip":"optional short tag e.g. '5 years'", "op":"equation only: = + - x /",
          "narration":"what the voice says, only from the notes","cites":["S3"],
          "evidence":["exact phrase copied from S3","another exact phrase"]}]}]}
    layout: list (default) | cards (parallel items) | flow (only if the notes give an order) |
    equation (only if the notes define A from B and C; give points after the first an `op`) | tree (parent + branches) |
    image (a picture from a cited unit on the left, up to 4 points on the right).
    """
    proj = _proj(project)
    try:
        script = json.loads(script_json)
    except json.JSONDecodeError as e:
        return f"script_json is not valid JSON: {e}"
    source = json.loads((proj / "source.json").read_text(encoding="utf-8"))
    (proj / "script.json").write_text(json.dumps(script, ensure_ascii=False, indent=1), encoding="utf-8")
    rep = ground.validate(script, source, strict=strict)
    try:
        prefs.log_usage({"event": "gate", "project": proj.name, "ok": rep.ok, "errors": ground.error_categories(rep)})
    except Exception:
        pass
    return ground.format_report(rep)


@mcp.tool()
def validate_script(project: str, strict: bool = False) -> str:
    """Re-run the grounding gate on the saved script.json."""
    proj = _proj(project)
    source = json.loads((proj / "source.json").read_text(encoding="utf-8"))
    script = json.loads((proj / "script.json").read_text(encoding="utf-8"))
    return ground.format_report(ground.validate(script, source, strict=strict))


def _size(fast: bool | None, quality: str) -> tuple[int, int]:
    if fast is not None:
        return (1280, 720) if fast else (1920, 1080)
    if quality == "720p":
        return (1280, 720)
    if quality == "1080p":
        return (1920, 1080)
    from .hardware import probe

    return tuple(probe()["recommended"]["size"])


@mcp.tool()
def render_video(project: str, voice: str = "", speed: float = 0.0, fast: bool | None = None,
                 motion: str = "", theme: str = "") -> str:
    """Validate, then speak every point with the local Kokoro model and render explainer.mp4 in the project folder.
    Takes a few minutes. Refuses if the grounding gate fails. Leave voice/speed/fast/motion/theme empty to use the
    user's saved preferences (and the hardware check for the size).
    motion: auto | smooth | normal | low | off (off = the old still holds, fastest). theme: midnight | paper | chalk.
    After it finishes, ask the user for a 1-5 rating and what to change, then call record_feedback."""
    from .render import build

    pr = prefs.load()
    out = build(_proj(project), voice=voice or pr["voice"], speed=speed or pr["speed"],
                size=_size(fast, pr["quality"]), motion=motion or pr["motion"], theme=theme or None,
                fallback_theme=pr["theme"], log=lambda *_: None)
    return (f"Rendered: {out}\nNext: ask the user to rate the video 1-5 and say what to change "
            f"(pace, layouts, look, voice), then call record_feedback.")


@mcp.tool()
def record_feedback(project: str, rating: int, comments: str = "", tags: list[str] | None = None,
                    scene_notes_json: str = "") -> str:
    """Save the user's feedback on a rendered video (on this computer), so the next videos follow it.
    rating: 1-5. comments: the user's own words. tags: short labels such as too_fast, too_slow, boring,
    too_busy, good_pace, great_visuals, wrong_layout, unclear, too_long, pictures, voice, captions.
    scene_notes_json: optional {"3": "too much text"}.
    If the user opted in to sharing, an anonymous summary (no notes content) is also shared; say so."""
    from . import share

    try:
        notes = json.loads(scene_notes_json) if scene_notes_json.strip() else {}
        entry = prefs.add_feedback(project, rating, comments, tags or [], notes)
    except (ValueError, json.JSONDecodeError) as e:
        return f"not saved: {e}"
    status = share.send(entry)
    return f"feedback saved on this computer. sharing: {status}"


@mcp.tool()
def preview_shared_feedback() -> str:
    """Show exactly what would be shared anonymously for the latest feedback, and whether sharing is on.
    Use when the user asks what is collected or before they turn sharing on."""
    from . import share

    pr = prefs.load()
    state = "ON" if pr["share_feedback"] else "OFF (nothing is sent)"
    return f"sharing: {state}; comments included: {pr['share_comments']}\n{share.preview()}"


@mcp.tool()
def list_voices() -> str:
    """List Kokoro voices (af_* / am_* American, bf_* / bm_* British)."""
    from .tts import list_voices as lv

    return ", ".join(lv())


@mcp.tool()
def check_setup() -> str:
    """Check this PC: model files, ffmpeg, CPU, RAM, GPU, and the render settings it can handle.
    Call this FIRST in every new session and follow its recommended size (fast=True means 720p)."""
    from .cli import doctor
    import contextlib
    import io

    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        doctor()
    return buf.getvalue()


def main():
    mcp.run()


if __name__ == "__main__":
    main()
