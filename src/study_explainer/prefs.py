"""Local preferences and feedback, so the tool gets better for *you* video after video.

Everything here is stored on this computer only, in ~/.study-explainer (or STUDY_EXPLAINER_HOME):
  preferences.json   your defaults: voice, speed, theme, motion, quality, style notes, layouts you like or avoid
  feedback.jsonl     your rating and comments after each video
  usage.jsonl        what each render used (layouts, length, settings) - no notes content

What is learned is style, never facts: nothing from one set of notes is ever used in another video.
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

from .models import home

THEMES = ("midnight", "paper", "chalk")
MOTIONS = ("auto", "smooth", "normal", "low", "off")
QUALITIES = ("auto", "1080p", "720p")
LAYOUTS = ("list", "cards", "flow", "equation", "tree", "image")
SUGGESTED_TAGS = ("too_fast", "too_slow", "boring", "too_busy", "good_pace", "great_visuals", "wrong_layout",
                  "unclear", "too_long", "too_short", "voice", "captions", "pictures", "missed_content")

DEFAULTS = {
    "voice": "af_heart",
    "speed": 1.0,
    "theme": "midnight",
    "motion": "auto",
    "quality": "auto",
    "style_notes": [],        # free-form wishes, e.g. "simple words", "short scenes", "exam focus"
    "prefer_layouts": [],
    "avoid_layouts": [],
    "share_feedback": False,  # opt-in: send anonymous feedback to the maintainers (see share.py)
    "share_comments": False,  # opt-in on top: include your written comments in what is sent
    "feedback_endpoint": "",  # where shared feedback goes; empty = saved to the outbox folder only
}


def _path(name: str) -> Path:
    return home() / name


def load() -> dict:
    p = _path("preferences.json")
    data = {}
    if p.exists():
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            data = {}
    return {**DEFAULTS, **{k: v for k, v in data.items() if k in DEFAULTS}}


def _check(key: str, value):
    if key not in DEFAULTS:
        raise ValueError(f"unknown preference '{key}'. Known: {', '.join(DEFAULTS)}")
    if key == "speed":
        value = float(value)
        if not 0.5 <= value <= 2.0:
            raise ValueError("speed must be between 0.5 and 2.0")
    elif key == "theme" and value not in THEMES:
        raise ValueError(f"theme must be one of {', '.join(THEMES)}")
    elif key == "motion" and value not in MOTIONS:
        raise ValueError(f"motion must be one of {', '.join(MOTIONS)}")
    elif key == "quality" and value not in QUALITIES:
        raise ValueError(f"quality must be one of {', '.join(QUALITIES)}")
    elif key in ("prefer_layouts", "avoid_layouts"):
        value = [value] if isinstance(value, str) else list(value)
        bad = [v for v in value if v not in LAYOUTS]
        if bad:
            raise ValueError(f"unknown layout(s) {bad}; use {', '.join(LAYOUTS)}")
    elif key == "style_notes":
        value = [value] if isinstance(value, str) else [str(v) for v in value]
        value = [v.strip()[:200] for v in value if v.strip()][:20]
    elif key in ("share_feedback", "share_comments"):
        if isinstance(value, str):
            value = value.strip().lower() in ("1", "true", "yes", "y", "on")
        value = bool(value)
    elif key in ("voice", "feedback_endpoint"):
        value = str(value).strip()
        if key == "feedback_endpoint" and value and not value.startswith("https://"):
            raise ValueError("feedback_endpoint must be an https:// URL")
    return value


def save(updates: dict) -> dict:
    cur = load()
    for k, v in updates.items():
        cur[k] = _check(k, v)
    p = _path("preferences.json")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(cur, indent=1, ensure_ascii=False), encoding="utf-8")
    return cur


def _append(name: str, entry: dict):
    p = _path(name)
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def _read(name: str, limit: int | None = None) -> list[dict]:
    p = _path(name)
    if not p.exists():
        return []
    out = []
    for line in p.read_text(encoding="utf-8").splitlines():
        try:
            out.append(json.loads(line))
        except Exception:
            continue
    return out[-limit:] if limit else out


def log_usage(entry: dict):
    _append("usage.jsonl", {"ts": int(time.time()), **entry})


def usage(limit: int | None = None) -> list[dict]:
    return _read("usage.jsonl", limit)


def _tag(t: str) -> str:
    return re.sub(r"[^a-z0-9_]+", "_", t.strip().lower()).strip("_")[:30]


def add_feedback(project: str, rating: int, comments: str = "", tags=None, scene_notes: dict | None = None) -> dict:
    rating = int(rating)
    if not 1 <= rating <= 5:
        raise ValueError("rating must be 1-5")
    renders = [u for u in usage() if u.get("event") == "render" and u.get("project") == project]
    last = renders[-1] if renders else {}
    entry = {
        "ts": int(time.time()), "project": project, "rating": rating, "comments": (comments or "").strip()[:2000],
        "tags": sorted({_tag(t) for t in (tags or []) if _tag(t)}),
        "scene_notes": {str(k): str(v)[:300] for k, v in (scene_notes or {}).items()},
        # what the rated video used, so ratings can be linked to layouts and settings
        "layouts": last.get("layouts", []), "theme": last.get("theme"), "motion": last.get("motion"),
        "speed": last.get("speed"), "minutes": last.get("minutes"), "file_type": last.get("file_type"),
    }
    _append("feedback.jsonl", entry)
    return entry


def feedback(limit: int | None = None) -> list[dict]:
    return _read("feedback.jsonl", limit)


def lessons(window: int = 30) -> str:
    """A short summary the agent reads before writing a script: your preferences plus what past feedback says."""
    pr = load()
    lines = ["Your preferences:"]
    lines.append(f"- voice {pr['voice']}, speed {pr['speed']}, theme {pr['theme']}, motion {pr['motion']}, quality {pr['quality']}")
    if pr["style_notes"]:
        lines.append("- style wishes: " + "; ".join(pr["style_notes"]))
    if pr["prefer_layouts"]:
        lines.append("- prefers layouts: " + ", ".join(pr["prefer_layouts"]))
    if pr["avoid_layouts"]:
        lines.append("- avoid layouts: " + ", ".join(pr["avoid_layouts"]))
    fb = feedback(window)
    if not fb:
        lines.append("No feedback recorded yet. After each video, ask for a 1-5 rating and what to change, then call record_feedback.")
        return "\n".join(lines)
    avg = sum(f["rating"] for f in fb) / len(fb)
    lines.append(f"\nFeedback on the last {len(fb)} video(s): average {avg:.1f}/5")
    tags: dict[str, int] = {}
    for f in fb:
        for t in f.get("tags", []):
            tags[t] = tags.get(t, 0) + 1
    if tags:
        lines.append("- said most often: " + ", ".join(f"{t} ({c})" for t, c in sorted(tags.items(), key=lambda x: -x[1])[:8]))
    by_layout: dict[str, list[int]] = {}
    for f in fb:
        for lay in set(f.get("layouts") or []):
            by_layout.setdefault(lay, []).append(f["rating"])
    liked = [l for l, r in by_layout.items() if len(r) >= 2 and sum(r) / len(r) >= 4]
    disliked = [l for l, r in by_layout.items() if len(r) >= 2 and sum(r) / len(r) <= 2.5]
    if liked:
        lines.append("- layouts in well-rated videos: " + ", ".join(sorted(liked)))
    if disliked:
        lines.append("- layouts in poorly rated videos: " + ", ".join(sorted(disliked)))
    speeds = [f for f in fb if "too_fast" in f.get("tags", []) or "too_slow" in f.get("tags", [])]
    if speeds:
        fast = sum("too_fast" in f["tags"] for f in speeds)
        slow = len(speeds) - fast
        if fast > slow:
            lines.append(f"- pace: often too fast -> consider speed {max(0.5, pr['speed'] - 0.1):.1f} and shorter narration")
        elif slow > fast:
            lines.append(f"- pace: often too slow -> consider speed {min(2.0, pr['speed'] + 0.1):.1f} and tighter narration")
    recent = [f for f in fb if f.get("comments")][-5:]
    if recent:
        lines.append("- recent comments: " + " | ".join(f"\"{f['comments'][:160]}\" ({f['rating']}/5)" for f in recent))
    notes = [n for f in fb[-5:] for n in f.get("scene_notes", {}).values()]
    if notes:
        lines.append("- recent scene notes: " + " | ".join(n[:120] for n in notes[-6:]))
    lines.append("Apply these to style, pacing and layout choice only. They never change what the notes say.")
    return "\n".join(lines)
