"""Opt-in, anonymous feedback to the maintainers, so the tool improves for everyone.

Off by default. Nothing is sent unless the user has turned on `share_feedback` (at install or with
`study-explainer prefs --set share_feedback=true`).

What may be sent: the rating, feedback tags, which layouts / theme / motion / speed the video used, its length,
the input file type (e.g. ".pptx"), this PC's render tier, and counts of grounding-gate error kinds.
Written comments are sent only if the user also turned on `share_comments`.
Never sent: study notes, script text, file names, project names, audio, video, or anything that identifies the user.

Where it goes: `feedback_endpoint` in preferences, or the STUDY_EXPLAINER_FEEDBACK_URL environment variable,
or DEFAULT_ENDPOINT below. With no endpoint set, payloads are only written to ~/.study-explainer/outbox/,
where the user can read them and share them by hand (for example in a GitHub issue).
"""
from __future__ import annotations

import json
import os
import platform
import time
import urllib.request
import uuid

from . import __version__, prefs
from .models import home

DEFAULT_ENDPOINT = ""  # maintainers: set to your collector URL (https://...) to receive opted-in feedback
SAFE_KEYS = ("rating", "tags", "layouts", "theme", "motion", "speed", "minutes", "file_type")


def endpoint() -> str:
    return os.environ.get("STUDY_EXPLAINER_FEEDBACK_URL") or prefs.load().get("feedback_endpoint") or DEFAULT_ENDPOINT


def _tier() -> str:
    try:
        from .hardware import probe

        return probe()["tier"]
    except Exception:
        return "unknown"


def _gate_kinds(limit: int = 50) -> dict[str, int]:
    out: dict[str, int] = {}
    for u in prefs.usage(limit):
        if u.get("event") == "gate":
            for k, v in (u.get("errors") or {}).items():
                out[k] = out.get(k, 0) + int(v)
    return out


def build_payload(entry: dict, include_comments: bool | None = None) -> dict:
    """The exact anonymous payload for one feedback entry. Shown to the user before anything is sent."""
    if include_comments is None:
        include_comments = prefs.load().get("share_comments", False)
    data = {k: entry.get(k) for k in SAFE_KEYS if entry.get(k) not in (None, [], "")}
    if include_comments:
        if entry.get("comments"):
            data["comments"] = entry["comments"]
        if entry.get("scene_notes"):
            data["scene_notes"] = list(entry["scene_notes"].values())
    return {
        "schema": 1,
        "id": uuid.uuid4().hex,  # random per message; not linked to the user or the computer
        "version": __version__,
        "os": platform.system(),
        "tier": _tier(),
        "feedback": data,
        "gate_error_kinds": _gate_kinds(),
    }


def preview(entry: dict | None = None) -> str:
    entry = entry or (prefs.feedback(1) or [{}])[-1]
    return json.dumps(build_payload(entry), indent=1, ensure_ascii=False)


def send(entry: dict, force_preview: bool = False) -> str:
    """Send one feedback entry if the user opted in. Returns a short status line for the user."""
    pr = prefs.load()
    if not pr.get("share_feedback"):
        return "not shared (sharing is off; it stays on this computer)"
    payload = build_payload(entry)
    if force_preview:
        return json.dumps(payload, indent=1)
    url = endpoint()
    outbox = home() / "outbox"
    if not url:
        outbox.mkdir(parents=True, exist_ok=True)
        f = outbox / f"{int(time.time())}-{payload['id'][:8]}.json"
        f.write_text(json.dumps(payload, indent=1, ensure_ascii=False), encoding="utf-8")
        return f"saved for sharing (no feedback server set): {f}"
    req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), method="POST",
                                 headers={"Content-Type": "application/json", "User-Agent": f"study-explainer/{__version__}"})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return f"shared anonymously (HTTP {r.status})"
    except Exception as e:
        outbox.mkdir(parents=True, exist_ok=True)
        f = outbox / f"{int(time.time())}-{payload['id'][:8]}.json"
        f.write_text(json.dumps(payload, indent=1, ensure_ascii=False), encoding="utf-8")
        return f"could not reach the feedback server ({type(e).__name__}); saved to {f}"
