"""Turn study material into numbered source units (S1, S2, ...) with locators.

Everything the agent writes must cite these units, and nothing else is treated as true.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

MAX_UNIT_CHARS = 1400


def _clean(t: str) -> str:
    t = t.replace("\x0b", " ").replace("\xa0", " ").replace("\t", " ")
    t = re.sub(r"[ ]{2,}", " ", t)
    t = re.sub(r"\n{3,}", "\n\n", t)
    return t.strip()


def _split_long(text: str) -> list[str]:
    if len(text) <= MAX_UNIT_CHARS:
        return [text]
    parts, cur = [], ""
    for para in re.split(r"\n\s*\n|\n", text):
        for sent in re.split(r"(?<=[.!?])\s+", para):
            if cur and len(cur) + len(sent) + 1 > MAX_UNIT_CHARS:
                parts.append(cur.strip())
                cur = ""
            cur += sent + " "
    if cur.strip():
        parts.append(cur.strip())
    return parts


def _pptx(path: Path):
    from pptx import Presentation

    prs = Presentation(str(path))
    for i, slide in enumerate(prs.slides, 1):
        chunks = []
        for sh in slide.shapes:
            if getattr(sh, "has_text_frame", False) and sh.has_text_frame and sh.text_frame.text.strip():
                chunks.append(sh.text_frame.text)
            if getattr(sh, "has_table", False) and sh.has_table:
                for row in sh.table.rows:
                    chunks.append(" | ".join(c.text for c in row.cells))
        if slide.has_notes_slide and slide.notes_slide.notes_text_frame.text.strip():
            chunks.append("Speaker notes: " + slide.notes_slide.notes_text_frame.text)
        text = _clean("\n".join(chunks))
        if text:
            yield f"slide {i}", text


def _docx(path: Path):
    from docx import Document

    doc = Document(str(path))
    buf, n, heading = [], 0, ""
    blocks = []
    for p in doc.paragraphs:
        t = p.text.strip()
        if not t:
            continue
        if p.style is not None and p.style.name.lower().startswith("heading"):
            if buf:
                blocks.append((heading, "\n".join(buf)))
                buf = []
            heading = t
            buf.append(t)
        else:
            buf.append(t)
    if buf:
        blocks.append((heading, "\n".join(buf)))
    for tbl in doc.tables:
        rows = [" | ".join(c.text.strip() for c in r.cells) for r in tbl.rows]
        blocks.append(("table", "\n".join(rows)))
    for heading, text in blocks:
        for part in _split_long(_clean(text)):
            n += 1
            yield (f"section '{heading}' part {n}" if heading else f"part {n}"), part


def _pdf(path: Path):
    from pypdf import PdfReader

    for i, page in enumerate(PdfReader(str(path)).pages, 1):
        text = _clean(page.extract_text() or "")
        for j, part in enumerate(_split_long(text), 1):
            if part:
                yield (f"page {i}" if j == 1 else f"page {i} (part {j})"), part


def _text(path: Path):
    raw = _clean(path.read_text(encoding="utf-8", errors="replace"))
    n = 0
    for block in re.split(r"\n\s*\n", raw):
        for part in _split_long(block.strip()):
            if part:
                n += 1
                yield f"block {n}", part


READERS = {".pptx": _pptx, ".docx": _docx, ".pdf": _pdf, ".md": _text, ".txt": _text, ".markdown": _text}


def extract(path: str | Path) -> dict:
    path = Path(path)
    reader = READERS.get(path.suffix.lower())
    if reader is None:
        raise ValueError(f"Unsupported file type {path.suffix!r}. Supported: {', '.join(sorted(READERS))}")
    units = [
        {"id": f"S{i}", "locator": loc, "text": text}
        for i, (loc, text) in enumerate(reader(path), 1)
    ]
    if not units:
        raise ValueError(
            "No readable text found. If this is a scanned PDF or image-only slides, run OCR first; "
            "the tool will not guess at content it cannot read."
        )
    return {"file": path.name, "units": units}


def save_source(src: dict, project: Path) -> Path:
    project.mkdir(parents=True, exist_ok=True)
    out = project / "source.json"
    out.write_text(json.dumps(src, ensure_ascii=False, indent=1), encoding="utf-8")
    return out
