"""study-explainer: turn study notes into an explainer video, grounded only in the notes."""
import os
import re
from pathlib import Path

__version__ = "0.1.0"


def project_dir(name: str) -> Path:
    """Projects live in ./study-explainer-projects/<name> (override with STUDY_EXPLAINER_PROJECTS)."""
    root = Path(os.environ.get("STUDY_EXPLAINER_PROJECTS", Path.cwd() / "study-explainer-projects"))
    safe = re.sub(r"[^A-Za-z0-9._-]+", "-", name).strip("-") or "project"
    return root / safe
