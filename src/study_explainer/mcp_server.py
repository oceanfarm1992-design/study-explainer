"""MCP server so Claude Code, Codex (or any MCP client) can drive the pipeline.

The agent does the *thinking* (writing the script from the notes). This server does everything that must
be mechanical and local: reading files, the grounding gate, Kokoro speech, and video rendering.
"""
from __future__ import annotations

import json
from pathlib import Path

from mcp.server.fastmcp import FastMCP

from . import ground, project_dir
from .extract import extract, save_source

mcp = FastMCP("study-explainer")


def _proj(name: str) -> Path:
    p = Path(name)
    return p if (p / "source.json").exists() else project_dir(name)


@mcp.tool()
def extract_source(file_path: str, project: str = "") -> str:
    """Read an uploaded study file (.pptx .docx .pdf .md .txt) into numbered source units S1, S2, ...
    Returns the project name and ALL unit texts. The script may only use what these units say."""
    src = extract(file_path)
    proj = project_dir(project or Path(file_path).stem)
    save_source(src, proj)
    body = "\n\n".join(f"[{u['id']}] ({u['locator']})\n{u['text']}" for u in src["units"])
    return f"project: {proj.name}\nfile: {src['file']}\nunits: {len(src['units'])}\n\n{body}"


@mcp.tool()
def save_script(project: str, script_json: str, strict: bool = False) -> str:
    """Save script.json for a project and run the grounding gate. Returns errors to fix, or a pass message.
    Call again after fixing until it passes. Rendering is refused while errors remain.

    script_json format:
    {"language":"en-us","credit":"optional text",
     "scenes":[
      {"kind":"title","title":"...","subtitle":"...","narration":"...","cites":["S1"]},
      {"tag":"SMALL LABEL","title":"Scene title","layout":"list|cards|flow|equation|tree","points":[
         {"head":"short heading","detail":"optional on-screen sentence (<230 chars)",
          "chip":"optional short tag e.g. '5 years'", "op":"equation only: = + - x /",
          "narration":"what the voice says, only from the notes","cites":["S3"],
          "evidence":["exact phrase copied from S3","another exact phrase"]}]}]}
    layout: list (default) | cards (parallel items) | flow (only if the notes give an order) |
    equation (only if the notes define A from B and C; give points after the first an `op`) | tree (parent + branches).
    """
    proj = _proj(project)
    try:
        script = json.loads(script_json)
    except json.JSONDecodeError as e:
        return f"script_json is not valid JSON: {e}"
    source = json.loads((proj / "source.json").read_text(encoding="utf-8"))
    (proj / "script.json").write_text(json.dumps(script, ensure_ascii=False, indent=1), encoding="utf-8")
    return ground.format_report(ground.validate(script, source, strict=strict))


@mcp.tool()
def validate_script(project: str, strict: bool = False) -> str:
    """Re-run the grounding gate on the saved script.json."""
    proj = _proj(project)
    source = json.loads((proj / "source.json").read_text(encoding="utf-8"))
    script = json.loads((proj / "script.json").read_text(encoding="utf-8"))
    return ground.format_report(ground.validate(script, source, strict=strict))


@mcp.tool()
def render_video(project: str, voice: str = "af_heart", speed: float = 1.0, fast: bool = False) -> str:
    """Validate, then speak every point with the local Kokoro model and render explainer.mp4 in the project folder.
    Takes a few minutes. Refuses if the grounding gate fails."""
    from .render import build

    out = build(_proj(project), voice=voice, speed=speed, size=(1280, 720) if fast else (1920, 1080), log=lambda *_: None)
    return f"Rendered: {out}"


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
