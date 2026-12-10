"""Animated frames. Animation only changes *how* the notes' content appears; it never adds content.

Layouts (chosen per scene with "layout" in script.json):
  list   points slide in one by one; earlier points dim            (default; any content)
  cards  parallel items as a grid of cards that pop in             (e.g. "four sources", categories)
  flow   numbered steps joined by a connector that draws itself    (ONLY when the notes give an order)
  equation  terms assemble into a formula such as  A = B - C        (ONLY when the notes define A from B and C)
  tree   one parent with branches that grow out of it              (ONLY when the notes say these belong under it)
  image  a picture from the cited slide/page beside the points     (the picture must come from a cited unit)
Word-by-word captions follow the voice at the bottom of every frame.

Motion that never adds content: a slowly drifting background, a gentle camera push-in across each scene,
an underline and pulse on the point while its words are spoken, and a wipe between scenes.
"""
from __future__ import annotations

import math
import os
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

THEMES = {
    # dark navy with teal and gold (the original look)
    "midnight": dict(BG=(12, 24, 41), PANEL=(21, 38, 62), PANEL_DIM=(16, 31, 52), ACC=(45, 212, 191),
                     ACC_DIM=(30, 110, 106), GOLD=(250, 204, 21), GOLD_DIM=(90, 84, 30), TXT=(240, 246, 252),
                     DIM=(120, 138, 160), MUTED=(170, 186, 205), INK=(12, 24, 41), GLOW1=(40, 90, 140), GLOW2=(30, 120, 110)),
    # light paper with indigo and orange
    "paper": dict(BG=(244, 241, 234), PANEL=(255, 255, 255), PANEL_DIM=(236, 232, 223), ACC=(79, 70, 229),
                  ACC_DIM=(165, 160, 220), GOLD=(234, 120, 30), GOLD_DIM=(236, 200, 170), TXT=(24, 28, 40),
                  DIM=(140, 140, 150), MUTED=(70, 74, 90), INK=(255, 255, 255), GLOW1=(220, 214, 250), GLOW2=(250, 225, 200)),
    # green chalkboard with chalk colours
    "chalk": dict(BG=(28, 48, 40), PANEL=(38, 64, 53), PANEL_DIM=(32, 55, 46), ACC=(250, 250, 240),
                  ACC_DIM=(150, 170, 160), GOLD=(255, 214, 102), GOLD_DIM=(110, 100, 60), TXT=(248, 248, 240),
                  DIM=(140, 165, 152), MUTED=(205, 220, 210), INK=(28, 48, 40), GLOW1=(50, 80, 66), GLOW2=(60, 90, 70)),
}
DEFAULT_THEME = "midnight"
CAP_BG = (8, 17, 30)

BG = PANEL = PANEL_DIM = ACC = ACC_DIM = GOLD = GOLD_DIM = TXT = DIM = MUTED = INK = GLOW1 = GLOW2 = (0, 0, 0)


def set_theme(name: str | None) -> str:
    """Switch the palette for this process. Unknown names fall back to the default theme."""
    name = name if name in THEMES else DEFAULT_THEME
    globals().update(THEMES[name])
    return name


set_theme(DEFAULT_THEME)

LAYOUTS = ("list", "cards", "flow", "equation", "tree", "image")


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


def smooth(t: float) -> float:
    t = clamp(t)
    return t * t * (3 - 2 * t)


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
    def __init__(self, w: int, h: int, assets: dict | None = None):
        self.w, self.h = w, h
        self.k = w / 1920
        self._scratch = ImageDraw.Draw(Image.new("RGB", (8, 8)))
        self._geo: dict = {}
        self._tex = None
        self._img_cache: dict = {}
        self.assets = assets or {}  # image id -> {"path": ..., "locator": ...}
        self.fx: dict = {}
        self.bottom = h - self.s(215)  # keep clear of the caption band

    def s(self, v: float) -> int:
        return max(1, int(v * self.k))

    # -- living background: soft glows + a faint dot grid, larger than the frame so it can drift
    def _texture(self):
        if self._tex is None:
            W, H = int(self.w * 1.16), int(self.h * 1.16)
            sw, sh = max(8, W // 8), max(8, H // 8)
            yy, xx = np.mgrid[0:sh, 0:sw].astype(np.float32)
            img = np.zeros((sh, sw, 3), np.float32) + np.array(BG, np.float32)
            blobs = [(0.18, 0.22, 0.30, GLOW1, 0.55), (0.82, 0.30, 0.26, GLOW2, 0.40),
                     (0.62, 0.86, 0.34, GLOW1, 0.45), (0.08, 0.90, 0.22, GLOW2, 0.30)]
            for cx, cy, r, col, st in blobs:
                g = np.exp(-(((xx - cx * sw) ** 2 + (yy - cy * sh) ** 2) / (2 * (r * sw) ** 2)))
                img += g[..., None] * (np.array(col, np.float32) - np.array(BG, np.float32)) * st
            tex = Image.fromarray(np.clip(img, 0, 255).astype(np.uint8)).resize((W, H), Image.BICUBIC)
            d = ImageDraw.Draw(tex)
            step, r = self.s(56), max(1, self.s(2))
            dot = lerpc(BG, DIM, 0.22)
            for y in range(0, H, step):
                for x in range((y // step % 2) * step // 2, W, step):
                    d.ellipse([x - r, y - r, x + r, y + r], fill=dot)
            self._tex = tex
        return self._tex

    def background(self, t: float):
        tex = self._texture()
        mx, my = (tex.width - self.w) / 2, (tex.height - self.h) / 2
        ox = int(mx + mx * 0.85 * math.sin(t * 0.06))
        oy = int(my + my * 0.85 * math.cos(t * 0.045))
        im = tex.crop((ox, oy, ox + self.w, oy + self.h))
        d = ImageDraw.Draw(im)
        # a few slow particles rising; deterministic so frames are reproducible
        for i in range(12):
            speed = 6 + (i * 37 % 11)
            x = (i * 0.618 * self.w + 40 * math.sin(t * 0.3 + i)) % self.w
            y = self.h - ((t * self.s(speed) + i * self.h / 12 * 1.7) % (self.h + self.s(40)))
            r = self.s(3 + i % 4)
            d.ellipse([x - r, y - r, x + r, y + r], fill=lerpc(BG, ACC, 0.18 + 0.06 * (i % 3)))
        return im

    # -- shared chrome
    def base(self, progress: float):
        im = self.background(self.fx.get("t", 0.0))
        return im, ImageDraw.Draw(im)

    def shadow(self, d, box, a, radius=18):
        s = self.s
        x0, y0, x1, y1 = box
        d.rounded_rectangle([x0 + s(8), y0 + s(12), x1 + s(8), y1 + s(12)], radius,
                            fill=lerpc(BG, (0, 0, 0), 0.35 * clamp(a)))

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
                h = s((52 + 42 * len(dl) + 26 + (16 if not dl else 0)) * scale)
                rows.append((dl, h))
                tot += h
            if s(250) + tot <= self.bottom:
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
        if dim < 0.5:
            self.shadow(d, [x_a, y, x_b, y + h - s(14)], a * (1 - dim))
        pulse = state.get("pulse", 0.0)
        d.rounded_rectangle([x_a, y, x_b, y + h - s(14)], 18, fill=mix(lerpc(PANEL, PANEL_DIM, dim), a),
                            outline=lerpc(mix(PANEL, a), GOLD, pulse * 0.8) if pulse > 0.02 else None,
                            width=max(1, s(3)))
        bar = state.get("bar", 1 - dim)
        if bar > 0.02:
            d.rounded_rectangle([x_a, y, x_a + s(12), y + max(s(14), int((h - s(14)) * bar))], 6,
                                fill=mix(lerpc(ACC, GOLD, pulse), a))
        head = self._points[k].get("head", "")
        hx, hy = x_text + dx, y + s(20 * scale)
        d.text((hx, hy), head, font=fh, fill=mix(lerpc(TXT, MUTED, dim), a))
        ul = state.get("ul", 0.0)
        if ul > 0.01 and dim < 0.5:
            uw = d.textlength(head, font=fh) * ease(ul)
            uy = hy + s(50 * scale)
            d.rounded_rectangle([hx, uy, hx + max(2, uw), uy + max(2, s(5))], 3, fill=mix(GOLD, a * (1 - dim)))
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
                sc_ = back(pop) * (1 + 0.12 * state.get("pulse", 0.0))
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
        if layout == "equation":
            return self._equation_frame(im, d, sc, upto, p, srcs)
        if layout == "tree":
            return self._tree_frame(im, d, sc, upto, p, srcs)
        flow = layout == "flow"
        img_w = 0
        if layout == "image":
            img_w = self._image_panel(im, d, sc, upto, p)
        x0 = s(120) + (s(90) if flow else 0) + img_w
        x_text = x0 + s(45)
        if key not in self._geo:
            width = (self.w - s(120) - x_text - s(200)) if img_w else s(1250) - (s(90) if flow else 0)
            self._geo[key] = self._list_geo(sc, x_text, width)
        geo = self._geo[key]
        chip_x1 = self.w - s(160)
        for k in range(upto + 1):
            cur = k == upto
            if cur:
                st = dict(a=ease(p / 0.75), dim=0.0, bar=ease(p), pop=clamp((p - 0.35) / 0.5), dx=int((1 - ease(p)) * s(90)),
                          ul=self.fx.get("ul", 0.0), pulse=self.fx.get("pulse", 0.0))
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
        top, bottom = s(250), self.bottom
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
            a = ease(p / 0.5) if cur else 1.0
            # a card flip: the card turns in edge-on (width 0) to face-on, like a 3D card seen from the front
            flip = ease(clamp(p / 0.6)) if cur else 1.0
            xs = abs(math.sin(flip * math.pi / 2))
            pulse = self.fx.get("pulse", 0.0) if cur else 0.0
            mw, mh = cw / 2 * xs, ch / 2 * (0.94 + 0.06 * flip)
            cxm, cym = x + cw / 2, y + ch / 2
            dim = ease(p) if k == upto - 1 else (1.0 if k < upto - 1 else 0.0)
            if dim < 0.5 and mw > 2:
                self.shadow(d, [cxm - mw, cym - mh, cxm + mw, cym + mh], a, 22)
            face = mix(lerpc(PANEL, PANEL_DIM, dim), a) if flip > 0.5 or not cur else mix(ACC_DIM, a)
            if mw > 2:
                d.rounded_rectangle([cxm - mw, cym - mh, cxm + mw, cym + mh], 22, fill=face,
                                    outline=mix(lerpc(ACC, GOLD, pulse), a) if cur else None, width=s(4 + 2 * pulse))
            if xs > 0.97 or not cur:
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

    # -- equation: terms assemble into a formula
    def _equation_frame(self, im, d, sc, upto, p, srcs):
        s = self.s
        pts = sc["points"]
        for scale in (1.0, 0.85, 0.7, 0.6):
            f, fo = font(True, s(46 * scale)), font(True, s(84 * scale))
            boxes, total = [], 0
            for pt in pts:
                lines = wrap(d, pt.get("head", ""), f, s(520 * scale)) or [""]
                w = max(d.textlength(l, font=f) for l in lines) + s(56)
                h = len(lines) * s(58 * scale) + s(44)
                op = (pt.get("op") or "").replace("-", "\u2212")
                opw = d.textlength(op, font=fo) + s(56) if op else 0
                boxes.append((lines, w, h, op, opw))
                total += w + opw
            if total <= self.w - s(200):
                break
        top, bottom = s(250), self.bottom
        cy = (top + bottom) // 2 - s(70)
        x = (self.w - total) / 2
        pos = []
        for lines, w, h, op, opw in boxes:
            pos.append((x + opw, w, h))
            x += opw + w
        for k in range(upto + 1):
            lines, w, h, op, opw = boxes[k]
            bx, _, _ = pos[k]
            cur = k == upto
            a = ease(p / 0.7) if cur else 1.0
            sc_ = (0.85 + 0.15 * back(p)) if cur else 1.0
            if op:
                ox = bx - opw / 2
                glyph = back(clamp((p - 0.1) / 0.6)) if cur else 1.0
                fs = max(0.2, glyph)
                tw = d.textlength(op, font=fo)
                d.text((ox - tw / 2, cy - s(60 * scale) * fs), op, font=fo, fill=mix(GOLD, a if cur else 1.0))
            mw, mh = w / 2 * sc_, h / 2 * sc_
            cx = bx + w / 2
            outline = ACC if k == 0 else (GOLD if cur else DIM)
            pulse = self.fx.get("pulse", 0.0) if cur else 0.0
            if cur or k == 0:
                self.shadow(d, [cx - mw, cy - mh, cx + mw, cy + mh], a, 20)
            d.rounded_rectangle([cx - mw, cy - mh, cx + mw, cy + mh], 20,
                                fill=mix(PANEL if (cur or k == 0) else PANEL_DIM, a),
                                outline=mix(outline, a), width=s((4 if (cur or k == 0) else 2) + 3 * pulse))
            if sc_ > 0.95 or not cur:
                ty = cy - len(lines) * s(58 * scale) / 2
                for l in lines:
                    d.text((cx - d.textlength(l, font=f) / 2, ty + s(2)), l, font=f,
                           fill=mix(TXT if (cur or k == 0) else MUTED, a))
                    ty += s(58 * scale)
        cur_pt = pts[upto]
        lines, w, h, op, opw = boxes[upto]
        y = cy + h / 2 + s(26)
        if cur_pt.get("chip"):
            fc = font(True, s(28))
            tw = d.textlength(cur_pt["chip"], font=fc)
            cxm = pos[upto][0] + w / 2
            d.rounded_rectangle([cxm - tw / 2 - s(22), y, cxm + tw / 2 + s(22), y + s(52)], s(26), fill=mix(GOLD, ease(p)))
            d.text((cxm - tw / 2, y + s(8)), cur_pt["chip"], font=fc, fill=mix(INK, ease(p)))
            y += s(78)
        if cur_pt.get("detail"):
            fd = font(False, s(34))
            for l in wrap(d, cur_pt["detail"], fd, s(1300)):
                d.text(((self.w - d.textlength(l, font=fd)) / 2, y), l, font=fd, fill=mix(MUTED, ease(p)))
                y += s(46)
        self.footer(d, srcs[upto] if srcs else "", ease(p))
        return im

    # -- tree: first point is the parent, the others branch out of it
    def _tree_frame(self, im, d, sc, upto, p, srcs):
        s = self.s
        pts = sc["points"]
        root, kids = pts[0], pts[1:]
        # root box (left, vertically centred in the content area)
        top, bottom = s(250), self.bottom
        rw, rx = s(520), s(120)
        f = font(True, s(48))
        lines = wrap(d, root.get("head", ""), f, rw - s(56)) or [""]
        rh = len(lines) * s(60) + s(60) + (s(70) if root.get("chip") else 0)
        ry = (top + bottom) // 2
        a0 = ease(p / 0.7) if upto == 0 else 1.0
        sc0 = (0.85 + 0.15 * back(p)) if upto == 0 else 1.0
        cxm = rx + rw / 2
        d.rounded_rectangle([cxm - rw / 2 * sc0, ry - rh / 2 * sc0, cxm + rw / 2 * sc0, ry + rh / 2 * sc0], 22,
                            fill=mix(PANEL, a0), outline=mix(ACC, a0), width=s(4))
        if sc0 > 0.95:
            ty = ry - rh / 2 + s(30)
            for l in lines:
                d.text((cxm - d.textlength(l, font=f) / 2, ty), l, font=f, fill=mix(TXT, a0))
                ty += s(60)
            if root.get("chip"):
                fc = font(True, s(28))
                tw = d.textlength(root["chip"], font=fc)
                d.rounded_rectangle([cxm - tw / 2 - s(22), ty + s(6), cxm + tw / 2 + s(22), ty + s(58)], s(26), fill=mix(GOLD, a0))
                d.text((cxm - tw / 2, ty + s(14)), root["chip"], font=fc, fill=mix(INK, a0))
        if kids:
            sub = {"points": kids}
            key = (id(sc), "tree")
            kx0 = s(760)
            if key not in self._geo:
                self._geo[key] = self._list_geo(sub, kx0 + s(45), self.w - s(120) - kx0 - s(90))
            geo = self._geo[key]
            # centre the stack of branches on the parent
            total = sum(h for _, h in geo["rows"])
            shift = (top + bottom) // 2 - (s(250) + total // 2)
            geo = dict(geo, ys=[y + max(0, shift) for y in geo["ys"]])
            self._points = kids
            mid_x = rx + rw + (kx0 - rx - rw) // 2
            for k in range(min(upto, len(kids))):
                cur = (k == upto - 1)
                dl, h = geo["rows"][k]
                cy_k = geo["ys"][k] + (h - s(14)) // 2
                frac = ease(p) if cur else 1.0
                path = [(rx + rw, ry), (mid_x, ry), (mid_x, cy_k), (kx0, cy_k)]
                self._draw_path(d, path, frac, ACC if cur else ACC_DIM)
                if cur:
                    st = dict(a=ease((p - 0.25) / 0.6), dim=0.0, bar=ease(p), pop=clamp((p - 0.5) / 0.5), dx=int((1 - ease(p)) * s(60)),
                              ul=self.fx.get("ul", 0.0), pulse=self.fx.get("pulse", 0.0))
                else:
                    st = dict(a=1.0, dim=ease(p) if k == upto - 2 else 1.0, bar=0.0, pop=1.0)
                self._row(d, geo, k, p, kx0, st, kx0 + s(45), self.w - s(160))
        self.footer(d, srcs[upto] if srcs else "", ease(p))
        return im

    # -- image: a picture from the cited slide/page on the left, points on the right
    def _load_image(self, img_id: str, box_w: int, box_h: int):
        key = (img_id, box_w, box_h)
        if key not in self._img_cache:
            meta = self.assets.get(img_id) or {}
            pic = None
            try:
                with Image.open(meta["path"]) as src:
                    pic = src.convert("RGB")
                pic.thumbnail((box_w, box_h), Image.LANCZOS)
                if pic.width < box_w * 0.6 and pic.height < box_h * 0.6:  # small picture: enlarge a little
                    f = min(box_w * 0.75 / pic.width, box_h * 0.75 / pic.height)
                    pic = pic.resize((int(pic.width * f), int(pic.height * f)), Image.LANCZOS)
            except Exception:
                pic = None
            self._img_cache[key] = pic
        return self._img_cache[key]

    def _image_panel(self, im, d, sc, upto, p) -> int:
        """Draw the picture panel; returns the horizontal space it takes (panel + gap)."""
        s = self.s
        x0, y0 = s(120), s(250)
        pw = int((self.w - 2 * s(120)) * 0.47)
        x1, y1 = x0 + pw, self.bottom - s(10)
        a = ease(p / 0.7) if upto == 0 else 1.0
        sc_ = (0.94 + 0.06 * ease(p)) if upto == 0 else 1.0
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        hw, hh = pw / 2 * sc_, (y1 - y0) / 2 * sc_
        box = [int(cx - hw), int(cy - hh), int(cx + hw), int(cy + hh)]
        self.shadow(d, box, a, 22)
        d.rounded_rectangle(box, 22, fill=mix(PANEL, a), outline=mix(ACC_DIM, a), width=s(3))
        img_id = sc.get("image", "")
        meta = self.assets.get(img_id) or {}
        label = f"Picture from {meta['locator']}" if meta.get("locator") else ""
        lab_h = s(46) if label else 0
        pad = s(22)
        pic = self._load_image(img_id, pw - 2 * pad, (y1 - y0) - 2 * pad - lab_h)
        if pic is not None:
            if sc_ < 0.999:
                pic = pic.resize((max(1, int(pic.width * sc_)), max(1, int(pic.height * sc_))), Image.BILINEAR)
            px = int(cx - pic.width / 2)
            py = int(box[1] + pad + ((box[3] - box[1]) - 2 * pad - lab_h - pic.height) / 2)
            if a >= 0.999:
                im.paste(pic, (px, py))
            else:
                im.paste(pic, (px, py), Image.new("L", pic.size, int(255 * a)))
        else:
            f = font(False, s(28))
            msg = "(picture could not be loaded)"
            d.text((cx - d.textlength(msg, font=f) / 2, cy), msg, font=f, fill=mix(DIM, a))
        if label:
            f = font(False, s(24))
            d.text((cx - d.textlength(label, font=f) / 2, box[3] - pad - s(30)), label, font=f, fill=mix(MUTED, a))
        return pw + s(50)

    def _draw_path(self, d, pts, frac, color):
        segs = [(pts[i], pts[i + 1]) for i in range(len(pts) - 1)]
        lens = [abs(b[0] - a[0]) + abs(b[1] - a[1]) for a, b in segs]
        want = sum(lens) * frac
        w = max(2, self.s(5))
        for (a, b), L in zip(segs, lens):
            if want <= 0:
                break
            t = min(1.0, want / L) if L else 1.0
            d.line([a, (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)], fill=color, width=w)
            want -= L
        if 0 < frac < 1:
            # travelling dot at the tip of the line
            tip = None
            want = sum(lens) * frac
            for (a, b), L in zip(segs, lens):
                if want <= L:
                    t = want / L if L else 1
                    tip = (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)
                    break
                want -= L
            if tip:
                r = self.s(9)
                d.ellipse([tip[0] - r, tip[1] - r, tip[0] + r, tip[1] + r], fill=GOLD)

    # -- captions (word-by-word, following the voice)
    def caption(self, im, cap):
        """cap = (words, current_index) for the chunk on screen, or None."""
        if not cap:
            return
        words, cur = cap
        s = self.s
        d = ImageDraw.Draw(im)
        for size in (46, 40, 34, 28):
            f = font(True, s(size))
            sp = d.textlength(" ", font=f)
            widths = [d.textlength(w, font=f) for w in words]
            total = sum(widths) + sp * (len(words) - 1)
            if total <= self.w - s(240):
                break
        band_h = s(size + 44)
        y0 = self.h - s(105) - band_h
        x0 = (self.w - total) / 2
        d.rounded_rectangle([x0 - s(34), y0, x0 + total + s(34), y0 + band_h], s(18), fill=CAP_BG)
        x = x0
        for i, (w, wd) in enumerate(zip(words, widths)):
            # fixed caption colours: the band is always dark, whatever the theme
            col = (250, 204, 21) if i == cur else ((240, 246, 252) if i < cur else (120, 138, 160))
            d.text((x, y0 + s(20)), w, font=f, fill=col)
            x += wd + sp

    def progress(self, im, progress):
        d = ImageDraw.Draw(im)
        d.rectangle([0, self.h - self.s(8), self.w, self.h], fill=PANEL)
        d.rectangle([0, self.h - self.s(8), int(self.w * progress), self.h], fill=ACC)

    def zoom(self, im, z: float, focus=(0.5, 0.45)):
        """Camera push-in: scale the frame by z around a focus point (fractions of width/height)."""
        if abs(z - 1.0) < 1e-4:
            return im
        fx, fy = focus[0] * self.w, focus[1] * self.h
        return im.transform((self.w, self.h), Image.AFFINE, (1 / z, 0, fx * (1 - 1 / z), 0, 1 / z, fy * (1 - 1 / z)),
                            resample=Image.BILINEAR)

    def wipe(self, im, amount: float, phase: str):
        """Scene transition. phase 'out': two slanted panels sweep in from the right until they cover the frame.
        phase 'in': they continue off to the left, revealing the new scene. Both meet at a fully covered frame."""
        if amount <= 0 and phase == "out":
            return
        if amount >= 1 and phase == "in":
            return
        d = ImageDraw.Draw(im)
        sk = self.s(260)
        span = self.w + 2 * sk
        if phase == "out":
            u_acc = 1 - ease(min(1.0, amount * 1.25))
            u_main = 1 - ease(max(0.0, amount * 1.25 - 0.25))
        else:
            u_main = -ease(min(1.0, amount * 1.25))
            u_acc = -ease(max(0.0, amount * 1.25 - 0.25))
        for u, col in ((u_acc, ACC), (u_main, PANEL_DIM)):
            x = u * span
            d.polygon([(x, 0), (x + self.w + sk, 0), (x + self.w, self.h), (x - sk, self.h)], fill=col)

    def frame(self, sc, idx, n, upto, p, srcs, layout, credit, cap, fx: dict | None = None):
        """fx (all optional): t = video time (background drift), zoom, ul / pulse = spoken-word emphasis,
        wipe = (amount, 'in'|'out'), fade = 0..1 fade from black, progress = 0..1."""
        self.fx = fx or {}
        if sc.get("kind") == "title":
            im = self.title_frame(sc, idx, n, credit, p)
        else:
            im = self.points_frame(sc, idx, n, upto, p, srcs, layout)
        im = self.zoom(im, self.fx.get("zoom", 1.0))
        self.progress(im, self.fx.get("progress", idx / n))
        self.caption(im, cap)
        if self.fx.get("wipe"):
            self.wipe(im, *self.fx["wipe"])
        fade = self.fx.get("fade", 1.0)
        if fade < 1.0:
            im = Image.blend(Image.new("RGB", im.size, (0, 0, 0)), im, clamp(fade))
        return im
