"""Turn study material into numbered source units (S1, S2, ...) with locators.

Everything the agent writes must cite these units, and nothing else is treated as true.
Pictures are kept too, each tied to the unit (slide / page / section) it came from, so a scene may show a
picture only from a unit it cites.
"""
from __future__ import annotations

import hashlib
import io
import json
import re
from pathlib import Path

MAX_UNIT_CHARS = 1400
MIN_IMAGE_PX = 120        # smaller pictures are icons or bullets
MAX_ASPECT = 6.0          # thinner pictures are rules, banners or lines
MAX_IMAGE_SIDE = 1600     # stored pictures are scaled down to this
MAX_PDF_PAGES_RENDERED = 80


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


# ---------- readers: yield (locator, text, [image bytes, ...], kind) ----------
def _pptx_pictures(shapes):
    from pptx.enum.shapes import MSO_SHAPE_TYPE

    for sh in shapes:
        if sh.shape_type == MSO_SHAPE_TYPE.GROUP:
            yield from _pptx_pictures(sh.shapes)
            continue
        try:
            img = sh.image  # pictures and picture placeholders
        except Exception:
            continue
        yield img.blob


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
        pics = list(_pptx_pictures(slide.shapes))
        if text:
            yield f"slide {i}", text, pics


def _docx(path: Path):
    from docx import Document

    doc = Document(str(path))
    rels = doc.part.related_parts
    blip = "{http://schemas.openxmlformats.org/drawingml/2006/main}blip"
    embed = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}embed"
    buf, pics, n, heading = [], [], 0, ""
    blocks = []
    for p in doc.paragraphs:
        found = []
        for el in p._p.iter(blip):
            rid = el.get(embed)
            if rid in rels:
                found.append(rels[rid].blob)
        t = p.text.strip()
        if t and p.style is not None and p.style.name.lower().startswith("heading"):
            if buf:
                blocks.append((heading, "\n".join(buf), pics))
                buf, pics = [], []
            heading = t
        if t:
            buf.append(t)
        pics += found
    if buf or pics:
        blocks.append((heading, "\n".join(buf), pics))
    for tbl in doc.tables:
        rows = [" | ".join(c.text.strip() for c in r.cells) for r in tbl.rows]
        blocks.append(("table", "\n".join(rows), []))
    for heading, text, bpics in blocks:
        parts = _split_long(_clean(text)) if text.strip() else []
        for j, part in enumerate(parts):
            n += 1
            yield (f"section '{heading}' part {n}" if heading else f"part {n}"), part, (bpics if j == 0 else [])


def _pdf_page_renderer(path: Path):
    """Snapshots of whole pages (for diagrams drawn as shapes, not stored as pictures). Needs pypdfium2."""
    try:
        import pypdfium2 as pdfium
    except Exception:
        return None
    try:
        doc = pdfium.PdfDocument(str(path))
    except Exception:
        return None

    def render(i: int) -> bytes | None:
        if i > MAX_PDF_PAGES_RENDERED:
            return None
        try:
            page = doc[i - 1]
            w = page.get_width()
            pil = page.render(scale=1400 / max(w, 1)).to_pil()
            out = io.BytesIO()
            pil.convert("RGB").save(out, "PNG")
            return out.getvalue()
        except Exception:
            return None

    return render


def _pdf(path: Path):
    from pypdf import PdfReader

    render = _pdf_page_renderer(path)
    for i, page in enumerate(PdfReader(str(path)).pages, 1):
        text = _clean(page.extract_text() or "")
        pics = []
        try:
            pics = [im.data for im in page.images]
        except Exception:
            pass
        snap = render(i) if render else None
        for j, part in enumerate(_split_long(text), 1):
            if part:
                extra = pics + ([("page", snap)] if snap else []) if j == 1 else []
                yield (f"page {i}" if j == 1 else f"page {i} (part {j})"), part, extra


def _text(path: Path):
    raw = _clean(path.read_text(encoding="utf-8", errors="replace"))
    n = 0
    for block in re.split(r"\n\s*\n", raw):
        for part in _split_long(block.strip()):
            if part:
                n += 1
                yield f"block {n}", part, []


READERS = {".pptx": _pptx, ".docx": _docx, ".pdf": _pdf, ".md": _text, ".txt": _text, ".markdown": _text}


def _normalise(blob: bytes):
    """Open a picture, drop the ones that are too small or too thin, return (png/jpeg bytes, ext, w, h) or None."""
    from PIL import Image

    try:
        with Image.open(io.BytesIO(blob)) as im:
            im.load()
            w, h = im.size
            if min(w, h) < MIN_IMAGE_PX or max(w, h) / max(1, min(w, h)) > MAX_ASPECT:
                return None
            alpha = im.mode in ("RGBA", "LA", "P") and ("transparency" in im.info or im.mode != "P")
            im = im.convert("RGBA" if alpha else "RGB")
            im.thumbnail((MAX_IMAGE_SIDE, MAX_IMAGE_SIDE))
            if alpha:  # flatten on white so diagrams with transparent backgrounds stay readable
                flat = Image.new("RGB", im.size, (255, 255, 255))
                flat.paste(im, mask=im.split()[-1])
                im = flat
            out = io.BytesIO()
            if blob[:8] == b"\x89PNG\r\n\x1a\n" or alpha:
                im.save(out, "PNG", optimize=True)
                ext = "png"
            else:
                im.save(out, "JPEG", quality=90)
                ext = "jpg"
            return out.getvalue(), ext, im.width, im.height
    except Exception:
        return None  # formats Pillow cannot open (EMF/WMF, ...) are skipped


def extract(path: str | Path) -> dict:
    path = Path(path)
    reader = READERS.get(path.suffix.lower())
    if reader is None:
        raise ValueError(f"Unsupported file type {path.suffix!r}. Supported: {', '.join(sorted(READERS))}")
    units, raw_pics = [], []
    for i, (loc, text, pics) in enumerate(reader(path), 1):
        uid = f"S{i}"
        units.append({"id": uid, "locator": loc, "text": text})
        for blob in pics:
            kind = "picture"
            if isinstance(blob, tuple):
                kind, blob = blob
            raw_pics.append((uid, loc, kind, blob))
    if not units:
        raise ValueError(
            "No readable text found. If this is a scanned PDF or image-only slides, run OCR first; "
            "the tool will not guess at content it cannot read."
        )
    # pictures repeated on many units are logos or template art, not content
    counts: dict[str, set] = {}
    for uid, _, kind, blob in raw_pics:
        if kind == "picture":
            counts.setdefault(hashlib.sha1(blob).hexdigest(), set()).add(uid)
    repeated = {h for h, us in counts.items() if len(units) >= 4 and len(us) >= max(3, len(units) // 2)}
    images, blobs, seen, per_unit = [], {}, set(), {}
    for uid, loc, kind, blob in raw_pics:
        hsh = hashlib.sha1(blob).hexdigest()
        if hsh in repeated or (uid, hsh) in seen:
            continue
        seen.add((uid, hsh))
        norm = _normalise(blob)
        if norm is None:
            continue
        data, ext, w, h = norm
        if kind == "page":
            iid = f"{uid}-page"
        else:
            per_unit[uid] = per_unit.get(uid, 0) + 1
            iid = f"{uid}-img{per_unit[uid]}"
        f = f"images/{iid}.{ext}"
        images.append({"id": iid, "unit": uid, "locator": loc, "kind": kind, "file": f, "width": w, "height": h})
        blobs[f] = data
    return {"file": path.name, "units": units, "images": images, "_blobs": blobs}


def save_source(src: dict, project: Path) -> Path:
    project.mkdir(parents=True, exist_ok=True)
    blobs = src.pop("_blobs", {}) or {}
    if blobs:
        (project / "images").mkdir(exist_ok=True)
        for rel, data in blobs.items():
            (project / rel).write_bytes(data)
    out = project / "source.json"
    out.write_text(json.dumps(src, ensure_ascii=False, indent=1), encoding="utf-8")
    return out
