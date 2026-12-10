#!/usr/bin/env python3
"""One-step installer: python install.py

 1. creates a private virtual environment (.venv) and installs the package
 2. downloads the Kokoro voice model (~350 MB, once, checksum-verified)
 3. registers the MCP server + instructions with Claude Code and/or Codex, if they are installed
 4. runs a speech test

Flags:  --no-register   skip step 3        --no-model   skip step 2
        --claude-only / --codex-only
        --share-feedback / --no-share   answer the optional anonymous-feedback question up front (default: off)
Nothing is sent anywhere unless you opt in to anonymous feedback. Config changes are limited to the lines
printed below and are idempotent.
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import venv
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VENV = ROOT / ".venv"
MARK_BEGIN, MARK_END = "<!-- study-explainer:begin -->", "<!-- study-explainer:end -->"


def run(cmd, **kw):
    print("  $", " ".join(map(str, cmd)))
    return subprocess.run(list(map(str, cmd)), **kw)


def venv_python() -> Path:
    return VENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


SUPPORTED = [(3, 13), (3, 12), (3, 11), (3, 10)]  # the Kokoro voice (onnxruntime) has no wheels for newer Pythons yet


def _base_python() -> list[str] | None:
    """This Python if the voice model supports it, else another installed one (Windows `py -3.x`, or python3.x)."""
    if (3, 10) <= sys.version_info[:2] <= SUPPORTED[0]:
        return None
    for major, minor in SUPPORTED:
        for cmd in (["py", f"-{major}.{minor}"], [f"python{major}.{minor}"]):
            if shutil.which(cmd[0]):
                r = subprocess.run(cmd + ["-c", "import sys; print(sys.version_info[:2])"], capture_output=True, text=True)
                if r.returncode == 0:
                    return cmd
    return []


def step_env():
    print("\n[1/4] Python environment")
    if sys.version_info < (3, 10):
        sys.exit("Python 3.10 or newer is required.")
    if not venv_python().exists():
        base = _base_python()
        if base is None:
            venv.EnvBuilder(with_pip=True).create(VENV)
        elif base:
            print(f"  Python {sys.version_info.major}.{sys.version_info.minor} is too new for the Kokoro voice; using {' '.join(base)}")
            run(base + ["-m", "venv", str(VENV)], check=True)
        else:
            sys.exit(f"Python {sys.version_info.major}.{sys.version_info.minor} is too new for the Kokoro voice model. "
                     "Install Python 3.12 (python.org) and run this installer again.")
    py = venv_python()
    run([py, "-m", "pip", "install", "--upgrade", "pip", "-q"], check=True)
    run([py, "-m", "pip", "install", "-e", str(ROOT), "-q"], check=True)


def step_models():
    print("\n[2/4] Kokoro voice model")
    run([venv_python(), "-m", "study_explainer.cli", "install-models"], check=True)


def step_test():
    print("\n[4/4] Speech test")
    code = (
        "import tempfile, pathlib; from study_explainer import tts; "
        "p=pathlib.Path(tempfile.mkdtemp())/'t.wav'; "
        "d=tts.synthesize('Study explainer is installed and speaking.', p); "
        "print(f'ok: {d:.1f}s of speech generated locally')"
    )
    run([venv_python(), "-c", code], check=True)
    run([venv_python(), "-m", "study_explainer.cli", "doctor"])


def _write_block(path: Path, block: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    if MARK_BEGIN in text:
        pre, rest = text.split(MARK_BEGIN, 1)
        post = rest.split(MARK_END, 1)[1] if MARK_END in rest else ""
        text = pre.rstrip() + "\n\n" + post.lstrip()
    path.write_text(text.rstrip() + f"\n\n{MARK_BEGIN}\n{block.strip()}\n{MARK_END}\n", encoding="utf-8")


def step_register(claude=True, codex=True):
    print("\n[3/4] Registering with your coding agents")
    py = venv_python()
    server = [str(py), "-m", "study_explainer.mcp_server"]
    done = False
    if claude and shutil.which("claude"):
        done = True
        run(["claude", "mcp", "remove", "study-explainer", "--scope", "user"], capture_output=True)
        run(["claude", "mcp", "add", "--scope", "user", "study-explainer", "--", *server])
        skill_dst = Path.home() / ".claude" / "skills" / "study-explainer"
        skill_dst.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / ".claude/skills/study-explainer/SKILL.md", skill_dst / "SKILL.md")
        print(f"  skill installed -> {skill_dst}")
    elif claude:
        print("  Claude Code not found on PATH - skipped (re-run after installing it).")
    if codex and shutil.which("codex"):
        done = True
        run(["codex", "mcp", "remove", "study-explainer"], capture_output=True)
        run(["codex", "mcp", "add", "study-explainer", "--", *server])
        _write_block(Path.home() / ".codex" / "AGENTS.md", (ROOT / "AGENTS.md").read_text(encoding="utf-8"))
        print(f"  instructions added -> {Path.home() / '.codex' / 'AGENTS.md'}")
    elif codex:
        print("  Codex not found on PATH - skipped (re-run after installing it).")
    if not done:
        print("\n  No agent registered. Manual setup (any MCP client):")
        print(f"    command: {py}")
        print("    args:    -m study_explainer.mcp_server")


def step_consent(choice: bool | None):
    """Opt-in only. Default is NO, and nothing is asked when the installer is not run interactively."""
    print("\n[*] Anonymous feedback (optional)")
    if choice is None:
        if not sys.stdin.isatty():
            print("  skipped (not interactive) - sharing stays OFF")
            return
        print("  Help improve study-explainer by sharing anonymous feedback after you rate a video?\n"
              "  Sent: your rating, feedback tags, layouts/theme used, video length, file type, PC tier.\n"
              "  Never sent: your notes, scripts, file names, audio or video. Change any time:\n"
              "    study-explainer prefs --set share_feedback=false")
        ans = input("  Share anonymous feedback? [y/N] ").strip().lower()
        choice = ans in ("y", "yes")
    run([venv_python(), "-m", "study_explainer.cli", "prefs", "--set", f"share_feedback={'true' if choice else 'false'}"],
        capture_output=True)
    print(f"  sharing is {'ON' if choice else 'OFF'}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-register", action="store_true")
    ap.add_argument("--no-model", action="store_true")
    ap.add_argument("--claude-only", action="store_true")
    ap.add_argument("--codex-only", action="store_true")
    ap.add_argument("--share-feedback", dest="share", action="store_true", default=None, help="opt in without asking")
    ap.add_argument("--no-share", dest="share", action="store_false", help="keep sharing off without asking")
    a = ap.parse_args()
    step_env()
    if not a.no_model:
        step_models()
    if not a.no_register:
        step_register(claude=not a.codex_only, codex=not a.claude_only)
    step_consent(a.share)
    if not a.no_model:
        step_test()
    print("\nDone. Open Claude Code or Codex and say:  'Make an explainer video from <your file>'")


if __name__ == "__main__":
    main()
