"""Animated frames. Animation only changes *how* the notes' content appears; it never adds content.

Layouts (chosen per scene with "layout" in script.json):
  list   points slide in one by one; earlier points dim            (default; any content)
  cards  parallel items as a grid of cards that pop in             (e.g. "four sources", categories)
  flow   numbered steps joined by a connector that draws itself    (ONLY when the notes give an order)
"""
from __future__ import annotations

import math
import os
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

BG = (12, 24, 41)
PANEL = (21, 38, 62)
PANEL_DIM = (16, 31, 52)
ACC = (45, 212, 191)
ACC_DIM = (30, 110, 106)
GOLD = (250, 204, 21)
GOLD_DIM = (90, 84, 30)
TXT = (240, 246, 252)
DIM = (120, 138, 160)
MUTED = (170, 186, 205)
INK = (12, 24, 41)

LAYOUTS = ("list", "cards", "flow")


# ---------- helpers ----------
def clamp(t: float) -> float:
    return max(0.0, min(1.0, t))


def ease(t: float) -> float:
    t = clamp(t)
    return 1 - (1 - t) ** 3


def back(t: float) -> float:
    t = clamp(t)
    c1 = 1.70158
    c3 = c1 + 1
    return 1 + c3 * (t - 1) ** 3 + c1 * (t - 1) ** 2


def lerp(a, b, t):
    return a + (b - a) * t


def lerpc(c1, c2, t):
    return tuple(int(lerp(c1[i], c2[i], t)) for i in range(3))


def mix(c, a):
    """Colour c at opacity a over the background (cheap alpha for the flat background)."""
    return lerpc(BG, c, clamp(a))


_FONT_DIRS = [
    "C:/Windows/Fonts", "/System/Library/Fonts", "/System/Library/Fonts/Supplemental", "/Library/Fonts",
    "/usr/share/fonts", str(Path.home() / ".fonts"), str(Path.home() / "AppData/Local/Microsoft/Windows/Fonts"),
]
_FONT_NAMES = {
    False: ["segoeui.ttf", "Inter-Regular.otf", "Arial.ttf", "arial.ttf", "DejaVuSans.ttf", "LiberationSans-Regular.ttf"],
    True: ["segoeuib.ttf", "Inter-Bold.otf", "Arial Bold.ttf", "arialbd.ttf", "DejaVuSans-Bold.ttf", "LiberationSans-Bold.ttf"],
}
_path_cache: dict = {}
_font_cache: dict = {}


def _find_font_path(bold: bool):
    if bold in _path_cache:
        return _path_cache[bold]
    found = None
    for name in _FONT_NAMES[bold]:
        for d in _FONT_DIRS:
            if not os.path.isdir(d):
                continue
            for root, _, files in os.walk(d):
                if name in files:
                    found = os.path.join(root, name)
                    break
            if found:
                break
        if found:
            break
    _path_cache[bold] = found
    return found


def font(bold: bool, size: int):
    size = max(8, int(size))
    key = (bold, size)
    if key not in _font_cache:
        p = _find_font_path(bold)
        _font_cache[key] = ImageFont.truetype(p, size) if p else ImageFont.load_default(size)
    return _font_cache[key]


def wrap(d, text, f, maxw):
    lines, cur = [], ""
    for w in text.split():
        t = (cur + " " + w).strip()
        if d.textlength(t, font=f) <= maxw:
            cur = t
        else:
            if cur:
                lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


# ---------- canvas ----------
class Canvas:
    def __init__(self, w: int, h: int):
        self.w, self.h = w, h
        self.k = w / 1920
        self._scratch = ImageDraw.Draw(Image.new("RGB", (8, 8)))
        self._geo: dict = {}

    def s(self, v: float) -> int:
        return max(1, int(v * self.k))

    # -- shared chrome
    def base(self, progress: float):
        im = Image.new("RGB", (self.w, self.h), BG)
        d = ImageDraw.Draw(im)
        d.rectangle([0, self.h - self.s(8), self.w, self.h], fill=PANEL)
        d.rectangle([0, self.h - self.s(8), int(self.w * progress), self.h], fill=ACC)
        return im, d

    def header(self, d, sc, idx, n, a):
        s = self.s
        d.text((s(120), s(70)), sc.get("tag", "").upper(), font=font(True, s(26)), fill=mix(ACC, a))
        d.text((s(120), s(112) + int((1 - a) * s(14))), sc.get("title", ""), font=font(True, s(62)), fill=mix(TXT, a))
        label = f"{idx} / {n}"
        d.text((self.w - s(120) - d.textlength(label, font=font(False, s(26))), s(74)), label,
               font=font(False, s(26)), fill=mix(DIM, a))

    def footer(self, d, text, a=1.0):
        if text:
            d.text((self.s(120), self.h - self.s(62)), "Source: " + text, font=font(False, self.s(24)), fill=mix(DIM, a))

    # -- title scene
    def title_frame(self, sc, idx, n, credit, p):
        s = self.s
        im, d = self.base(idx / n)
        e = ease(p)
        d.rounded_rectangle([s(120), s(330), s(120) + int(s(120) * e) + 4, s(342)], 6, fill=ACC)
        y = s(380) + int((1 - e) * s(30))
        for l in wrap(d, sc.get("title", ""), font(True, s(88)), s(1500)):
            d.text((s(120), y), l, font=font(True, s(88)), fill=mix(TXT, e))
            y += s(108)
        if sc.get("subtitle"):
            d.text((s(120), y + s(30)), sc["subtitle"], font=font(False, s(36)), fill=mix(MUTED, ease(p * 1.4 - 0.3)))
        d.text((s(120), self.h - s(130)), credit, font=font(False, s(30)), fill=mix(DIM, ease(p * 1.4 - 0.3)))
        return im

    # -- geometry (cached per scene)
    def _list_geo(self, sc, x_text, width):
        s = self.s
        points = sc["points"]
        for scale in (1.0, 0.9, 0.8, 0.7, 0.6):
            fh, fd = font(True, s(40 * scale)), font(False, s(30 * scale))
            rows, tot = [], 0
            for p in points:
                dl = wrap(self._scratch, p.get("detail", ""), fd, width) if p.get("detail") else []
                h = s((52 + 42 * len(dl) + 26) * scale)
                rows.append((dl, h))
                tot += h
            if s(250) + tot <= self.h - s(90):
                break
        ys, y = [], s(250)
        for _, h in rows:
            ys.append(y)
            y += h
        return dict(rows=rows, ys=ys, scale=scale)

    def _row(self, d, geo, k, p, x0, state, x_text, chip_x1):
        """state: dict(a=appear 0..1, dim=0..1, bar=0..1, pop=0..1, dx=px offset)"""
        s = self.s
        scale = geo["scale"]
        dl, h = geo["rows"][k]
        y = geo["ys"][k]
        a, dim, dx = state["a"], state["dim"], state.get("dx", 0)
        fh, fd, fc = font(True, s(40 * scale)), font(False, s(30 * scale)), font(True, s(28 * scale))
        x_a, x_b = x0 + dx, self.w - s(120) + dx
        d.rounded_rectangle([x_a, y, x_b, y + h - s(14)], 18, fill=mix(lerpc(PANEL, PANEL_DIM, dim), a))
        bar = state.get("bar", 1 - dim)
        if bar > 0.02:
            d.rounded_rectangle([x_a, y, x_a + s(12), y + max(s(14), int((h - s(14)) * bar))], 6, fill=mix(ACC, a))
        d.text((x_text + dx, y + s(20 * scale)), self._points[k].get("head", ""), font=fh,
               fill=mix(lerpc(TXT, MUTED, dim), a))
        for j, l in enumerate(dl):
            d.text((x_text + dx, y + s((20 + 52 + 42 * j - 6) * scale)), l, font=fd, fill=mix(lerpc(MUTED, DIM, dim), a))
        chip = self._points[k].get("chip")
        if chip:
            pop = state.get("pop", 1.0)
            if pop > 0.01:
                tw = d.textlength(chip, font=fc)
                cx1 = chip_x1 + dx
                cx0 = cx1 - tw - s(44)
                cy0, cy1 = y + s(18), y + s(70)
                sc_ = back(pop)
                mw, mh = (cx1 - cx0) / 2, (cy1 - cy0) / 2
                cxm, cym = (cx0 + cx1) / 2, (cy0 + cy1) / 2
                d.rounded_rectangle([cxm - mw * sc_, cym - mh * sc_, cxm + mw * sc_, cym + mh * sc_], s(26),
                                    fill=mix(lerpc(GOLD, GOLD_DIM, dim), a))
                if pop > 0.8:
                    d.text((cx0 + s(22), cy0 + s(7)), chip, font=fc, fill=mix(lerpc(INK, (30, 28, 12), dim), a))

    # -- list / flow
    def points_frame(self, sc, idx, n, upto, p, srcs, layout="list"):
        s = self.s
        self._points = sc["points"]
        im, d = self.base(idx / n)
        first = upto == 0
        self.header(d, sc, idx, n, ease(p) if first else 1.0)
        key = (id(sc), layout)
        if layout == "cards":
            return self._cards_frame(im, d, sc, upto, p, srcs)
        flow = layout == "flow"
        x0 = s(120) + (s(90) if flow else 0)
        x_text = x0 + s(45)
        if key not in self._geo:
            self._geo[key] = self._list_geo(sc, x_text, s(1250) - (s(90) if flow else 0))
        geo = self._geo[key]
        chip_x1 = self.w - s(160)
        for k in range(upto + 1):
            cur = k == upto
            if cur:
                st = dict(a=ease(p / 0.75), dim=0.0, bar=ease(p), pop=clamp((p - 0.35) / 0.5), dx=int((1 - ease(p)) * s(90)))
            elif k == upto - 1:
                st = dict(a=1.0, dim=ease(p), bar=1 - ease(p), pop=1.0)
            else:
                st = dict(a=1.0, dim=1.0, bar=0.0, pop=1.0)
            if flow:
                self._flow_node(d, geo, k, st, p if cur else 1.0, k > 0)
            self._row(d, geo, k, p, x0, st, x_text, chip_x1)
        self.footer(d, srcs[upto] if srcs else "", ease(p))
        return im

    def _flow_node(self, d, geo, k, st, p, has_prev):
        s = self.s
        scale = geo["scale"]
        dl, h = geo["rows"][k]
        y = geo["ys"][k]
        r = s(30 * max(scale, 0.7))
        cx = s(120) + s(40)
        cy = y + (h - s(14)) // 2
        a = st["a"]
        if has_prev:
            py = geo["ys"][k - 1] + (geo["rows"][k - 1][1] - s(14)) // 2
            top = py + r
            bot = cy - r
            frac = ease(p) if st["dim"] == 0 else 1.0
            d.line([cx, top, cx, bot], fill=mix(ACC_DIM, 1.0), width=max(2, s(5)))
            d.line([cx, top, cx, top + (bot - top) * frac], fill=ACC, width=max(2, s(5)))
            if frac < 1.0:
                d.ellipse([cx - s(9), top + (bot - top) * frac - s(9), cx + s(9), top + (bot - top) * frac + s(9)], fill=GOLD)
        fill = mix(ACC if st["dim"] < 0.5 else ACC_DIM, a)
        d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=fill)
        num = str(k + 1)
        f = font(True, s(30 * max(scale, 0.7)))
        tw = d.textlength(num, font=f)
        d.text((cx - tw / 2, cy - s(19 * max(scale, 0.7))), num, font=f, fill=mix(INK, a))

    # -- cards
    def _cards_frame(self, im, d, sc, upto, p, srcs):
        s = self.s
        pts = sc["points"]
        N = len(pts)
        ncols = N if N <= 3 else (2 if N == 4 else 3)
        nrows = math.ceil(N / ncols)
        gap = s(32)
        top, bottom = s(250), self.h - s(100)
        cw = (self.w - 2 * s(120) - gap * (ncols - 1)) // ncols
        ch = min(s(360), (bottom - top - gap * (nrows - 1)) // nrows)
        for k in range(N):
            r_, c_ = divmod(k, ncols)
            x = s(120) + c_ * (cw + gap)
            y = top + r_ * (ch + gap)
            if k > upto:
                d.rounded_rectangle([x, y, x + cw, y + ch], 22, fill=mix(PANEL_DIM, 0.6), outline=mix(DIM, 0.35), width=2)
                continue
            cur = k == upto
            a = ease(p / 0.7) if cur else 1.0
            sc_ = (0.88 + 0.12 * back(p)) if cur else 1.0
            mw, mh = cw / 2 * sc_, ch / 2 * sc_
            cxm, cym = x + cw / 2, y + ch / 2
            dim = ease(p) if k == upto - 1 else (1.0 if k < upto - 1 else 0.0)
            d.rounded_rectangle([cxm - mw, cym - mh, cxm + mw, cym + mh], 22, fill=mix(lerpc(PANEL, PANEL_DIM, dim), a),
                                outline=mix(ACC, a) if cur else None, width=s(4))
            if sc_ > 0.97 or not cur:
                self._card_text(d, pts[k], k, x, y, cw, ch, dim, a)
        self.footer(d, srcs[upto] if srcs else "", ease(p))
        return im

    def _card_text(self, d, pt, k, x, y, cw, ch, dim, a):
        s = self.s
        pad = s(30)
        for scale in (1.0, 0.85, 0.7, 0.6):
            fh, fd = font(True, s(38 * scale)), font(False, s(28 * scale))
            hl = wrap(d, pt.get("head", ""), fh, cw - 2 * pad - s(70))
            dl = wrap(d, pt.get("detail", ""), fd, cw - 2 * pad) if pt.get("detail") else []
            need = s(20) + max(s(56), len(hl) * s(46 * scale)) + len(dl) * s(38 * scale) + (s(60) if pt.get("chip") else 0)
            if need <= ch - pad:
                break
        r = s(26)
        d.ellipse([x + pad, y + pad, x + pad + 2 * r, y + pad + 2 * r], fill=mix(lerpc(ACC, ACC_DIM, dim), a))
        f = font(True, s(28))
        d.text((x + pad + r - d.textlength(str(k + 1), font=f) / 2, y + pad + r - s(17)), str(k + 1), font=f, fill=mix(INK, a))
        if not pt.get("detail"):
            # a card with only a heading: show it large and centred instead of leaving the card empty
            fb = font(True, s(60))
            lines = wrap(d, pt.get("head", ""), fb, cw - 2 * pad)
            ty = y + ch // 2 - len(lines) * s(36) + s(20)
            if ty < y + pad + 2 * r + s(10):
                ty = y + pad + 2 * r + s(10)
            for l in lines:
                d.text((x + pad, ty), l, font=fb, fill=mix(lerpc(TXT, MUTED, dim), a))
                ty += s(72)
            hl = []
        ty = y + pad
        for l in hl:
            d.text((x + pad + 2 * r + s(16), ty + s(4)), l, font=fh, fill=mix(lerpc(TXT, MUTED, dim), a))
            ty += s(46 * scale)
        ty = max(ty, y + pad + 2 * r) + s(14)
        for l in dl:
            d.text((x + pad, ty), l, font=fd, fill=mix(lerpc(MUTED, DIM, dim), a))
            ty += s(38 * scale)
        if pt.get("chip"):
            fc = font(True, s(26))
            tw = d.textlength(pt["chip"], font=fc)
            d.rounded_rectangle([x + pad, y + ch - pad - s(46), x + pad + tw + s(40), y + ch - pad], s(23),
                                fill=mix(lerpc(GOLD, GOLD_DIM, dim), a))
            d.text((x + pad + s(20), y + ch - pad - s(40)), pt["chip"], font=fc, fill=mix(lerpc(INK, (30, 28, 12), dim), a))
