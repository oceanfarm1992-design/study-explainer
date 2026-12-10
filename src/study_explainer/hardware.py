"""Probe this PC and recommend how to render. Nothing here is guessed: every value is read from the machine."""
from __future__ import annotations

import os
import platform
import shutil
import subprocess


def _run(cmd: list[str]) -> str:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=10).stdout.strip()
    except Exception:
        return ""


def _ram_gb() -> float | None:
    try:
        if hasattr(os, "sysconf") and "SC_PHYS_PAGES" in os.sysconf_names:
            return round(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 1024**3, 1)
    except Exception:
        pass
    if platform.system() == "Windows":
        out = _run(["powershell", "-NoProfile", "-Command", "(Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory"])
        if out.isdigit():
            return round(int(out) / 1024**3, 1)
    elif platform.system() == "Darwin":
        out = _run(["sysctl", "-n", "hw.memsize"])
        if out.isdigit():
            return round(int(out) / 1024**3, 1)
    return None


def _gpu() -> dict | None:
    if shutil.which("nvidia-smi"):
        out = _run(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader"])
        if out:
            name, _, mem = out.splitlines()[0].partition(",")
            return {"name": name.strip(), "vram": mem.strip(), "kind": "nvidia"}
    if platform.system() == "Darwin" and platform.machine() == "arm64":
        return {"name": "Apple Silicon GPU", "vram": "shared", "kind": "apple"}
    if platform.system() == "Windows":
        out = _run(["powershell", "-NoProfile", "-Command", "(Get-CimInstance Win32_VideoController).Name"])
        if out:
            return {"name": out.splitlines()[0].strip(), "vram": "unknown", "kind": "other"}
    return None


def probe() -> dict:
    ram = _ram_gb()
    cores = os.cpu_count() or 1
    gpu = _gpu()
    if cores >= 4 and (ram or 0) >= 8:
        tier = "full"       # 1080p, all cores
    elif cores >= 2 and (ram or 0) >= 4:
        tier = "standard"   # 720p is safer
    else:
        tier = "light"
    rec = {"size": (1920, 1080) if tier == "full" else (1280, 720), "fast": tier != "full"}
    return {
        "os": f"{platform.system()} {platform.release()}",
        "cpu_cores": cores,
        "ram_gb": ram,
        "gpu": gpu,
        "tier": tier,
        "recommended": rec,
        "notes": [
            "Kokoro voice and the 2D renderer run on the CPU; a GPU is not needed for them.",
            "A GPU is not used yet; a GPU-only 3D style is on the roadmap." if gpu else "No GPU found: 2D style only.",
        ],
    }


def report() -> str:
    p = probe()
    g = p["gpu"]
    lines = [
        f"OS: {p['os']}",
        f"CPU cores: {p['cpu_cores']}   RAM: {p['ram_gb'] if p['ram_gb'] else 'unknown'} GB",
        f"GPU: {g['name'] + ' (' + g['vram'] + ')' if g else 'none detected'}",
        f"Tier: {p['tier']} -> render at {p['recommended']['size'][0]}x{p['recommended']['size'][1]}"
        + (" (use fast=True)" if p["recommended"]["fast"] else ""),
    ] + [f"- {n}" for n in p["notes"]]
    return "\n".join(lines)
