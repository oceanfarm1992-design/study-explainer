from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__, ground, project_dir
from .extract import extract, save_source


def _load(project: Path):
    return (
        json.loads((project / "source.json").read_text(encoding="utf-8")),
        json.loads((project / "script.json").read_text(encoding="utf-8")),
    )


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="study-explainer", description="Study notes -> grounded explainer video (local Kokoro voice).")
    ap.add_argument("--version", action="version", version=__version__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("extract", help="read a .pptx/.docx/.pdf/.md/.txt into numbered source units")
    p.add_argument("file")
    p.add_argument("--project", help="project name (default: file name)")

    p = sub.add_parser("validate", help="check script.json against source.json")
    p.add_argument("project")
    p.add_argument("--strict", action="store_true")

    p = sub.add_parser("render", help="validate, speak with Kokoro, and render the MP4")
    p.add_argument("project")
    p.add_argument("--voice", default="af_heart")
    p.add_argument("--speed", type=float, default=1.0)
    p.add_argument("--fast", action="store_true", help="1280x720 instead of 1920x1080")
    p.add_argument("--strict", action="store_true")
    p.add_argument("--motion", default=None, help="auto | smooth | normal | low | off (default: your preference)")
    p.add_argument("--theme", default=None, help="midnight | paper | chalk (default: script, then your preference)")

    p = sub.add_parser("prefs", help="show or change your saved preferences")
    p.add_argument("--set", nargs="*", default=[], metavar="KEY=VALUE",
                   help="e.g. theme=paper speed=0.9 motion=smooth share_feedback=true prefer_layouts=cards,flow")

    p = sub.add_parser("feedback", help="rate a rendered video so the next ones follow it")
    p.add_argument("project")
    p.add_argument("rating", type=int, help="1-5")
    p.add_argument("--comments", default="")
    p.add_argument("--tags", default="", help="comma-separated, e.g. too_fast,boring")

    sub.add_parser("lessons", help="what your preferences and past feedback tell the agent")
    sub.add_parser("share-preview", help="show exactly what anonymous sharing would send (if you turn it on)")

    sub.add_parser("install-models", help="download the Kokoro model files (about 350 MB, once)")
    sub.add_parser("voices", help="list available Kokoro voices")
    sub.add_parser("doctor", help="check that everything is installed")
    sub.add_parser("mcp", help="run the MCP server (stdio)")

    a = ap.parse_args(argv)

    if a.cmd == "extract":
        src = extract(a.file)
        proj = project_dir(a.project or Path(a.file).stem)
        out = save_source(src, proj)
        print(f"{len(src['units'])} source units -> {out}")
        print(f"project: {proj}")
    elif a.cmd == "validate":
        proj = Path(a.project) if Path(a.project).exists() else project_dir(a.project)
        src, scr = _load(proj)
        rep = ground.validate(scr, src, strict=a.strict)
        print(ground.format_report(rep))
        return 0 if rep.ok else 1
    elif a.cmd == "render":
        from .render import build

        from . import prefs

        pr = prefs.load()
        proj = Path(a.project) if Path(a.project).exists() else project_dir(a.project)
        build(proj, voice=a.voice, size=(1280, 720) if a.fast else (1920, 1080), speed=a.speed, strict=a.strict,
              motion=a.motion or pr["motion"], theme=a.theme, fallback_theme=pr["theme"])
    elif a.cmd == "prefs":
        from . import prefs

        upd = {}
        for kv in a.set:
            k, _, v = kv.partition("=")
            upd[k.strip()] = v.split(",") if k.strip() in ("prefer_layouts", "avoid_layouts", "style_notes") else v
        cur = prefs.save(upd) if upd else prefs.load()
        print(json.dumps(cur, indent=1))
    elif a.cmd == "feedback":
        from . import prefs, share

        tags = [t for t in a.tags.split(",") if t.strip()]
        entry = prefs.add_feedback(Path(a.project).name, a.rating, a.comments, tags)
        print("feedback saved on this computer. sharing:", share.send(entry))
    elif a.cmd == "lessons":
        from . import prefs

        print(prefs.lessons())
    elif a.cmd == "share-preview":
        from . import prefs, share

        print("sharing is", "ON" if prefs.load()["share_feedback"] else "OFF (nothing is sent)")
        print(share.preview())
    elif a.cmd == "install-models":
        from .models import ensure_models

        ensure_models()
    elif a.cmd == "voices":
        from .tts import list_voices

        print("\n".join(list_voices()))
    elif a.cmd == "doctor":
        return doctor()
    elif a.cmd == "mcp":
        from .mcp_server import main as run

        run()
    return 0


def doctor() -> int:
    ok = True

    def line(name, good, detail=""):
        nonlocal ok
        ok &= bool(good)
        print(f"[{'ok' if good else 'MISSING'}] {name} {detail}")

    from .models import models_ok, models_dir

    line("Kokoro model files", models_ok(), f"({models_dir()})")
    try:
        from .render import ffmpeg_exe

        line("ffmpeg", True, f"({ffmpeg_exe()})")
    except Exception as e:
        line("ffmpeg", False, str(e))
    for mod in ("kokoro_onnx", "soundfile", "PIL", "pptx", "docx", "pypdf", "pypdfium2", "mcp"):
        try:
            __import__(mod)
            line(mod, True)
        except Exception:
            line(mod, False)
    from .hardware import report

    print("\n" + report())
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
