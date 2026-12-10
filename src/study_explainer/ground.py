"""Grounding gate: refuse to render anything the study notes do not support.

Checks (all must pass before a video is rendered):
  1. every point cites existing source units (S1, S2, ...)
  2. every point carries verbatim `evidence` quotes that really occur in the cited units
  3. every number / ordinal / date-like value spoken or shown appears in the cited text
  4. no 'for example', 'imagine', 'typically'... unless the cited text uses that framing itself
  5. content words in narration and on-screen text must appear in the cited text
     (a synonym-tolerant stem match; unsupported terms are listed so the agent can fix them)
These are mechanical checks. They catch invented numbers, examples and outside facts; they cannot
prove a paraphrase is faithful, so the agent must also keep close to the source wording.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

STOP = set(
    """a an the and or but if then than so as of in on at to from by for with without about into onto over under
between among through during before after above below up down out off again further once here there when where why
how all any both each few more most other some such no nor not only own same too very can will just should now is
are was were be been being am do does did doing have has had having it its itself they them their theirs this that
these those i me my we our you your he him his she her which who whom what whose would could may might must shall
also per via get gets got make makes made one lot""".split()
)
GLUE = set(
    """first second third fourth fifth sixth seventh eighth ninth tenth next finally lastly let lets welcome thank
thanks watching video walk look looking start starting begin turn moving wrap recap remember keep mind key main
important idea point points simply means mean covered covers cover includes include including called see say says
said note notes explain explains section together overall summary quick two three four five
degree degrees percent celsius millimeter millimeters millimetre millimetres""".split()  # spoken forms of the symbols ° % mm
)

UNITS = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
    "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16,
    "seventeen": 17, "eighteen": 18, "nineteen": 19,
}
TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90}
SCALES = {"hundred": 100, "thousand": 1000, "million": 10**6, "billion": 10**9}
ORDINALS = {
    "eleventh": 11, "twelfth": 12, "thirteenth": 13, "fourteenth": 14, "fifteenth": 15, "sixteenth": 16,
    "seventeenth": 17, "eighteenth": 18, "nineteenth": 19, "twentieth": 20, "thirtieth": 30,
}
FREE_ORDINALS = {"first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth", "ninth", "tenth"}
NUMWORDS = set(UNITS) | set(TENS) | set(SCALES) | set(ORDINALS)

OP_WORDS = {
    "=": [],
    "-": ["minus", "less", "deduct", "subtract", "difference", "excluding", "after deducting", "net of"],
    "\u2212": ["minus", "less", "deduct", "subtract", "difference", "excluding", "after deducting", "net of"],
    "+": ["plus", "add", "sum", "total", "together", "combined", "includes"],
    "x": ["times", "multipl", "product"],
    "\u00d7": ["times", "multipl", "product"],
    "/": ["divid", "per ", "ratio", "quotient", "share"],
    "\u00f7": ["divid", "per ", "ratio", "quotient", "share"],
}

FRAMING = [
    "for example", "for instance", "e.g", "imagine", "suppose", "let's say", "typically", "generally", "usually",
    "in practice", "in real life", "in simple terms", "think of", "analogy", "commonly", "often", "in most cases",
]

LAYOUTS = ("list", "cards", "flow", "equation", "tree", "image")
THEMES = ("midnight", "paper", "chalk")

TOKEN = re.compile(r"[a-z]+(?:'[a-z]+)?|\d+(?:[.,]\d+)*")


def tokens(text: str) -> list[str]:
    return TOKEN.findall(text.lower().replace("’", "'"))


def stem(w: str) -> str:
    w = re.sub(r"'s$", "", w)
    for suf in ("isations", "ations", "isation", "ation", "ments", "ment", "ings", "ing", "edly", "ed", "ies", "es", "s", "ly"):
        if w.endswith(suf) and len(w) - len(suf) >= 4:
            w = w[: -len(suf)]
            break
    if w.endswith("y") and len(w) > 4:
        w = w[:-1] + "i"
    if w.endswith("e") and len(w) > 4:
        w = w[:-1]
    return w


def numbers_in(text: str) -> set[str]:
    """Numbers as normalised digit strings: '24', '2017', '15' (from 'fifteenth' or '15th')."""
    toks = tokens(text)
    out = {t.replace(",", "") for t in toks if t[0].isdigit()}
    i = 0
    while i < len(toks):
        t = toks[i]
        if t in UNITS or t in TENS or t in SCALES or t in ORDINALS:
            total, cur, run = 0, 0, []
            while i < len(toks) and (toks[i] in NUMWORDS or (toks[i] == "and" and i + 1 < len(toks) and toks[i + 1] in NUMWORDS and run)):
                w = toks[i]
                i += 1
                if w == "and":
                    continue
                run.append(w)
                if w in UNITS:
                    cur += UNITS[w]
                elif w in TENS:
                    cur += TENS[w]
                elif w in ORDINALS:
                    cur += ORDINALS[w]
                elif w == "hundred":
                    cur = max(cur, 1) * 100
                else:
                    total += max(cur, 1) * SCALES[w]
                    cur = 0
            val = total + cur
            if not (run == ["one"] or val == 0 and run != ["zero"]):
                out.add(str(val))
            continue
        i += 1
    return out


def deligature(s: str) -> str:
    """PDF text has ligatures ('zebra \ufb01sh', 'signi \ufb01cant') and line-break hyphens ('minerali- zation').
    Keep the plain reading AND a repaired reading, so a word or phrase matches whichever way the page shows it.
    This only widens matching to what the page really shows; it never adds words."""
    import unicodedata

    plain = unicodedata.normalize("NFKC", s)
    fixed = re.sub(r"(?<=[A-Za-z]) (?=[\ufb00-\ufb06])", "", s)
    fixed = unicodedata.normalize("NFKC", fixed)
    fixed = re.sub(r"(?<=[a-z])- (?=[a-z])", "", fixed)
    return plain if fixed == plain else plain + "\n" + fixed


def norm_quote(s: str) -> str:
    s = s.casefold().replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    s = s.replace("–", "-").replace("—", "-")
    return re.sub(r"\s+", " ", s).strip()


def sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+", text.strip()) if s.strip()]


@dataclass
class Report:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    used_units: set[str] = field(default_factory=set)

    @property
    def ok(self) -> bool:
        return not self.errors


def _check_text(kind: str, where: str, text: str, src_text: str, src_stems: set[str], src_nums: set[str],
                rep: Report, thr: float, strict: bool, numbers: bool = True):
    if not text.strip():
        return
    # numbers
    for n in (sorted(numbers_in(text) - src_nums) if numbers else []):
        rep.errors.append(f"{where} {kind}: number/date '{n}' is not in the cited source text")
    # framing words that signal examples or outside generalisations
    low = norm_quote(text)
    srclow = norm_quote(src_text)
    for ph in FRAMING:
        if re.search(r"\b" + re.escape(ph) + r"\b", low) and ph not in srclow:
            if ph in ("for example", "for instance", "e.g") and ("example" in srclow or "e.g" in srclow or "instance" in srclow):
                continue
            rep.errors.append(f"{where} {kind}: '{ph}' introduces an example or generalisation the cited text does not make")
    # vocabulary
    for sent in sentences(text) or [text]:
        content = [t for t in tokens(sent)
                   if t.isalpha() or "'" in t
                   if t not in STOP and t not in GLUE and t not in NUMWORDS and t not in FREE_ORDINALS and len(t) >= 3]
        bad = sorted({t for t in content if stem(t) not in src_stems})
        if not content or not bad:
            continue
        ratio = len(bad) / len(content)
        if ratio > thr and len(bad) >= (1 if strict else 2):
            rep.errors.append(f"{where} {kind}: terms not found in cited source: {', '.join(bad)}  | sentence: \"{sent[:120]}\"")
        elif len(bad) >= 1:
            rep.warnings.append(f"{where} {kind}: check these terms against the source: {', '.join(bad)}")


def validate(script: dict, source: dict, strict: bool = False) -> Report:
    rep = Report()
    units = {u["id"]: deligature(u["text"]) for u in source["units"]}
    images = {im["id"]: im for im in source.get("images", [])}
    scenes = script.get("scenes") or []
    if script.get("theme") and script["theme"] not in THEMES:
        rep.errors.append(f"theme must be one of {', '.join(THEMES)} (got {script['theme']!r})")
    if not scenes:
        rep.errors.append("script has no scenes")
        return rep
    nthr_n, nthr_s = (0.10, 0.10) if strict else (0.20, 0.20)

    def resolve(cites, where):
        ids = []
        if not cites:
            rep.errors.append(f"{where}: no `cites` (every point must cite source units like [\"S3\"])")
            return "", set(), set()
        for c in cites:
            if c not in units:
                rep.errors.append(f"{where}: cites unknown unit '{c}'")
            else:
                ids.append(c)
        rep.used_units.update(ids)
        text = "\n".join(units[c] for c in ids)
        return text, {stem(t) for t in tokens(text) if t.isalpha() or "'" in t}, numbers_in(text)

    for si, sc in enumerate(scenes, 1):
        kind = sc.get("kind", "points")
        if kind == "title":
            where = f"scene {si} (title)"
            text, stems, nums = resolve(sc.get("cites"), where)
            title_text = (sc.get("title", "") + ". " + sc.get("subtitle", "")).strip()
            # the deck's own title/filename counts as source
            full = text + "\n" + source.get("file", "") + "\n" + " ".join(u["text"][:200] for u in source["units"][:1])
            fstems = {stem(t) for t in tokens(full) if t.isalpha()}
            _check_text("on-screen", where, title_text, full, fstems, numbers_in(full), rep, nthr_s, strict)
            if sc.get("narration"):
                _check_text("narration", where, sc["narration"], full, fstems, numbers_in(full), rep, nthr_n, strict)
            continue
        points = sc.get("points") or []
        layout = sc.get("layout", "list")
        if layout not in LAYOUTS:
            rep.errors.append(f"scene {si}: layout must be {', '.join(LAYOUTS[:-1])} or {LAYOUTS[-1]} (got {layout!r})")
        elif layout in ("cards", "flow", "tree", "equation") and len(points) > (5 if layout == "equation" else 7):
            rep.errors.append(f"scene {si}: layout '{layout}' takes at most {5 if layout == 'equation' else 7} points")
        elif layout == "image" and len(points) > 4:
            rep.errors.append(f"scene {si}: layout 'image' takes at most 4 points (the picture uses half the screen)")
        # pictures: only from a unit this scene cites, so the picture belongs to the notes being explained
        img_id = sc.get("image")
        if layout == "image" and not img_id:
            rep.errors.append(f"scene {si}: layout 'image' needs an `image` id from extract_source (e.g. \"S3-img1\")")
        if img_id:
            img = images.get(img_id)
            cited = {c for p_ in points for c in (p_.get("cites") or [])}
            if img is None:
                rep.errors.append(f"scene {si}: image '{img_id}' is not one of the pictures extracted from the notes")
            elif img["unit"] not in cited:
                rep.errors.append(
                    f"scene {si}: image '{img_id}' comes from {img['unit']} ({img.get('locator', '')}), "
                    f"which no point in this scene cites")
            elif layout != "image":
                rep.errors.append(f"scene {si}: `image` is shown only with layout 'image'")
            else:
                rep.warnings.append(
                    f"scene {si}: shows picture {img_id} - narration must not describe details that only the picture shows")
        elif layout == "flow":
            rep.warnings.append(f"scene {si}: 'flow' implies an order or sequence - use it only if the notes themselves give that order")
        elif layout == "tree":
            if len(points) < 2:
                rep.errors.append(f"scene {si}: 'tree' needs a parent point followed by at least one branch")
            rep.warnings.append(f"scene {si}: 'tree' claims the later points belong under the first - confirm the notes say so")
        if layout == "equation":
            all_text = " ".join(units.get(c, "") for p_ in points for c in (p_.get("cites") or []))
            low_all = norm_quote(all_text)
            if points and (points[0].get("op") or "").strip():
                rep.errors.append(f"scene {si}: the first term of an equation has no operator")
            for pi_, p_ in enumerate(points, 1):
                op = (p_.get("op") or "").strip()
                if not op:
                    if pi_ > 1:
                        rep.errors.append(f"scene {si} point {pi_}: equation terms after the first need an `op` (=, +, -, x, /)")
                    continue
                if op not in OP_WORDS:
                    rep.errors.append(f"scene {si} point {pi_}: operator '{op}' not allowed (use =, +, -, x or /)")
                elif OP_WORDS[op] and not any(re.search(r"\b" + w, low_all) for w in OP_WORDS[op]):
                    rep.errors.append(
                        f"scene {si} point {pi_}: operator '{op}' needs the cited text to say so (one of: {', '.join(OP_WORDS[op])})")
        if not points:
            rep.errors.append(f"scene {si}: no points")
            continue
        if len(points) > 6:
            rep.errors.append(f"scene {si}: {len(points)} points; split into scenes of at most 6 points")
        scene_cites = sorted({c for p in points for c in (p.get("cites") or [])})
        stext, sstems, snums = resolve(scene_cites, f"scene {si}") if scene_cites else ("", set(), set())
        for field_ in ("title", "tag"):
            if sc.get(field_):
                # scene tags are navigation labels ("Part 2"), so numbering there is not a factual claim
                _check_text(field_, f"scene {si}", sc[field_], stext, sstems, snums, rep, nthr_s, strict,
                            numbers=(field_ != "tag"))
        for pi, p in enumerate(points, 1):
            where = f"scene {si} point {pi}"
            if not p.get("narration", "").strip():
                rep.errors.append(f"{where}: empty narration")
            if len(p.get("detail", "")) > 230:
                rep.errors.append(f"{where}: detail is {len(p['detail'])} characters; keep on-screen detail under 230")
            if len(p.get("head", "")) > 80:
                rep.errors.append(f"{where}: head is too long (max 80 characters)")
            text, stems, nums = resolve(p.get("cites"), where)
            # evidence quotes must be verbatim
            ev = p.get("evidence") or []
            if not ev:
                rep.errors.append(f"{where}: no `evidence` quotes (copy exact phrases from the cited source)")
            nsrc = norm_quote(text)
            for q in ev:
                for frag in re.split(r"…|\.\.\.", q):
                    frag = norm_quote(frag)
                    if len(frag) >= 8 and frag not in nsrc:
                        rep.errors.append(f"{where}: evidence not found verbatim in cited source: \"{frag[:90]}\"")
            for fld in ("head", "detail", "chip"):
                _check_text(fld, where, p.get(fld, ""), text, stems, nums, rep, nthr_s, strict)
            _check_text("narration", where, p.get("narration", ""), text, stems, nums, rep, nthr_n, strict)

    unused = [u["id"] for u in source["units"] if u["id"] not in rep.used_units]
    if unused:
        rep.warnings.append("source units not covered by the video: " + ", ".join(unused))
    return rep


ERROR_KINDS = [("number", "number/date"), ("framing", "introduces an example"), ("terms", "terms not found"),
               ("evidence", "evidence"), ("cites", "cites"), ("image", "image"), ("layout", "layout"),
               ("operator", "operator"), ("length", "characters")]


def error_categories(rep: Report) -> dict[str, int]:
    """Counts of error kinds only (no text): used for the local usage log and anonymous feedback."""
    out: dict[str, int] = {}
    for e in rep.errors:
        kind = next((k for k, key in ERROR_KINDS if key in e), "other")
        out[kind] = out.get(kind, 0) + 1
    return out


def format_report(rep: Report) -> str:
    out = []
    if rep.errors:
        out.append(f"{len(rep.errors)} problem(s) - fix these, then validate again:")
        out += [f"  ERROR  {e}" for e in rep.errors]
    else:
        out.append("Grounding check passed.")
    if rep.warnings:
        out += [f"  warn   {w}" for w in rep.warnings]
    return "\n".join(out)
