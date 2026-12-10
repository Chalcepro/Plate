"""Type, set properly.

This Pillow has no raqm, which means it applies no kerning at all: it renders
"AV" exactly as wide as A plus V. At body sizes you barely see it; at 120px on
a poster it is the difference between typography and a word processor.

So this module reads the font's own kerning - GPOS PairPos (formats 1 and 2,
including Extension lookups) and the legacy `kern` table - and places every
glyph itself. On top of that it does the things a designer does by hand:

* sets type on the cap height, not on Pillow's ascent box, so a headline sits
  where you drew the box
* tracking in em, negative by default at display sizes
* leading as a multiple of size, tighter as size grows
* optical margin alignment, so a line starting with A, T, V or a quote mark
  does not look indented
* widow control when wrapping
"""
from __future__ import annotations

import math
import re
from functools import lru_cache

from PIL import Image, ImageDraw, ImageFont

from . import fontindex

__all__ = ["Face", "face", "auto_tracking", "auto_leading", "wrap", "layout", "render", "measure"]

# how far a glyph may hang past the margin, as a fraction of size
OPTICAL = {
    "A": .035, "J": .02, "T": .045, "V": .045, "W": .04, "Y": .045, "X": .01, "Z": .005,
    "O": .015, "C": .015, "G": .015, "Q": .015, "S": .008,
    "o": .012, "c": .012, "e": .012, "d": .008, "q": .008, "s": .006,
    '"': .08, "'": .075, "“": .085, "”": .085, "‘": .075, "’": .075,
    ".": .05, ",": .05, ";": .03, ":": .03, "-": .06, "–": .06, "—": .06,
    "•": .05, "(": .03, "[": .028, "{": .028, "*": .04, "/": .03, "\\": .03, "«": .05,
}


class Face:
    """One font file at any size, with its real metrics and real kerning."""

    def __init__(self, family="Inter", weight=400, italic=False, path=None):
        rec = dict(path=path, index=0, family=family, weight=weight, italic=italic) \
            if path else fontindex.find(family, weight, italic)
        self.path = rec["path"]
        self.index = rec.get("index", 0)
        # Cut a static instance at the asked-for weight. static_instance returns
        # the path unchanged for a normal static font, so this is unconditional:
        # relying on the index's `variable` flag missed the case where a caller
        # passes an explicit path and there is no index record to consult.
        inst = fontindex.static_instance(self.path, weight, self.index)
        self.variable = inst != self.path
        if self.variable:
            self.path, self.index = inst, 0
            rec = dict(rec, weight=weight)
        self.family = rec["family"]
        self.weight = rec["weight"]
        self.italic = rec["italic"]
        self.style = rec.get("style", "")
        self._tt = None
        self._kern_pairs = None
        self._kern_classes = None
        self._cmap = None
        self._adv = {}
        self._load_metrics()

    # -- metrics ------------------------------------------------------------
    def _ttfont(self):
        if self._tt is None:
            from fontTools.ttLib import TTFont
            self._tt = TTFont(self.path, fontNumber=self.index if self.index else -1, lazy=True)
        return self._tt

    def _load_metrics(self):
        tt = self._ttfont()
        head = tt["head"]
        self.upem = float(head.unitsPerEm or 1000)
        os2 = tt.get("OS/2")
        hhea = tt.get("hhea")
        self.ascender = float(getattr(hhea, "ascent", 0) or getattr(os2, "sTypoAscender", 800)) / self.upem
        self.descender = float(getattr(hhea, "descent", 0) or getattr(os2, "sTypoDescender", -200)) / self.upem
        cap = getattr(os2, "sCapHeight", None) or 0
        xh = getattr(os2, "sxHeight", None) or 0
        self.cap_height = (float(cap) / self.upem) if cap else 0.72
        self.x_height = (float(xh) / self.upem) if xh else 0.52
        self.line_gap = float(getattr(hhea, "lineGap", 0) or 0) / self.upem

    def _cmap_dict(self):
        if self._cmap is None:
            try:
                self._cmap = self._ttfont().getBestCmap()
            except Exception:
                self._cmap = {}
        return self._cmap

    def gname(self, ch):
        return self._cmap_dict().get(ord(ch))

    def has(self, ch):
        return self.gname(ch) is not None

    def advance(self, ch) -> float:
        """Advance width in em."""
        g = self.gname(ch)
        if g is None:
            return 0.0
        if g not in self._adv:
            try:
                self._adv[g] = self._ttfont()["hmtx"][g][0] / self.upem
            except Exception:
                self._adv[g] = 0.5
        return self._adv[g]

    # -- kerning ------------------------------------------------------------
    def _load_kern(self):
        if self._kern_pairs is not None:
            return
        pairs, classes = {}, []
        tt = self._ttfont()
        try:
            gpos = tt.get("GPOS")
            if gpos is not None and getattr(gpos, "table", None) is not None:
                t = gpos.table
                want = set()
                if getattr(t, "FeatureList", None):
                    for fr in t.FeatureList.FeatureRecord:
                        if fr.FeatureTag == "kern":
                            want.update(fr.Feature.LookupListIndex)
                lookups = t.LookupList.Lookup if getattr(t, "LookupList", None) else []
                subs = []
                for i in sorted(want):
                    if i >= len(lookups):
                        continue
                    lk = lookups[i]
                    for st in (lk.SubTable or []):
                        if lk.LookupType == 9 and getattr(st, "ExtensionLookupType", None) == 2:
                            subs.append(st.ExtSubTable)
                        elif lk.LookupType == 2:
                            subs.append(st)
                for st in subs:
                    fmt = getattr(st, "Format", 0)
                    if fmt == 1:
                        for g1, ps in zip(st.Coverage.glyphs, st.PairSet):
                            for r in ps.PairValueRecord:
                                v = getattr(r.Value1, "XAdvance", 0) if r.Value1 else 0
                                if v:
                                    pairs[(g1, r.SecondGlyph)] = v
                    elif fmt == 2:
                        cov = set(st.Coverage.glyphs)
                        cd1 = dict(st.ClassDef1.classDefs) if st.ClassDef1 else {}
                        cd2 = dict(st.ClassDef2.classDefs) if st.ClassDef2 else {}
                        classes.append((cov, cd1, cd2, st.Class1Record))
        except Exception:
            pass
        try:
            kt = tt.get("kern")
            if kt is not None:
                for sub in kt.kernTables:
                    for (a, b), v in sub.kernTable.items():
                        if v and (a, b) not in pairs:
                            pairs[(a, b)] = v
        except Exception:
            pass
        self._kern_pairs = pairs
        self._kern_classes = classes

    def kern(self, ch1, ch2) -> float:
        """Kerning between two characters, in em. Negative pulls them together."""
        self._load_kern()
        g1, g2 = self.gname(ch1), self.gname(ch2)
        if not g1 or not g2:
            return 0.0
        v = self._kern_pairs.get((g1, g2))
        if v is not None:
            return v / self.upem
        for cov, cd1, cd2, recs in self._kern_classes:
            if g1 in cov and recs:
                c1 = cd1.get(g1, 0)
                c2 = cd2.get(g2, 0)
                try:
                    rec = recs[c1].Class2Record[c2]
                    val = getattr(rec.Value1, "XAdvance", 0) if rec.Value1 else 0
                    if val:
                        return val / self.upem
                except (IndexError, AttributeError):
                    pass
                return 0.0
        return 0.0

    @lru_cache(maxsize=64)
    def pil(self, px: int):
        return ImageFont.truetype(self.path, max(1, int(px)), index=self.index,
                                  layout_engine=ImageFont.Layout.BASIC)

    def __repr__(self):
        return f"<Face {self.family} {self.weight}{'i' if self.italic else ''}>"


_faces = {}


def face(family="Inter", weight=400, italic=False, path=None) -> Face:
    key = (family.lower() if family else path, weight, bool(italic), path)
    if key not in _faces:
        _faces[key] = Face(family, weight, italic, path)
    return _faces[key]


# --- typographic defaults ----------------------------------------------------

def auto_tracking(size, uppercase=False) -> float:
    """Designers tighten big type and open up small type. Returns em."""
    if uppercase:
        return 0.08 if size < 24 else 0.055 if size < 56 else 0.035
    if size >= 110:
        return -0.030
    if size >= 72:
        return -0.022
    if size >= 44:
        return -0.015
    if size >= 28:
        return -0.008
    if size <= 13:
        return 0.006
    return 0.0


def auto_leading(size) -> float:
    """Multiple of size. Tight for display, open for body."""
    if size >= 96:
        return 0.95
    if size >= 60:
        return 1.02
    if size >= 36:
        return 1.12
    if size >= 20:
        return 1.35
    return 1.5


# --- measuring and wrapping --------------------------------------------------

def measure(text, f: Face, size, tracking=None, kerning=True) -> float:
    if not text:
        return 0.0
    tr = auto_tracking(size, text.isupper()) if tracking is None else tracking
    w = 0.0
    for i, ch in enumerate(text):
        w += f.advance(ch)
        if i + 1 < len(text):
            if kerning:
                w += f.kern(ch, text[i + 1])
            w += tr
    return w * size


def wrap(text, f: Face, size, width, tracking=None, kerning=True, widows=True) -> list:
    """Greedy wrap, then fix a one-word last line by pulling a word down."""
    out = []
    for para in str(text).split("\n"):
        words = para.split()
        if not words:
            out.append("")
            continue
        lines, cur = [], words[0]
        for w in words[1:]:
            trial = cur + " " + w
            if measure(trial, f, size, tracking, kerning) <= width:
                cur = trial
            else:
                lines.append(cur)
                cur = w
        lines.append(cur)
        if widows and len(lines) > 1 and len(lines[-1].split()) == 1:
            prev = lines[-2].split()
            if len(prev) > 1:
                lines[-2] = " ".join(prev[:-1])
                lines[-1] = prev[-1] + " " + lines[-1]
        out.extend(lines)
    return out


def fit_size(text, f: Face, box, lo=6, hi=400, leading=None, tracking=None, lines_max=None):
    """Largest size at which the text fits the box. Binary search, 1px accurate."""
    bw, bh = box
    best = lo
    while lo <= hi:
        mid = (lo + hi) // 2
        ls = auto_leading(mid) if leading is None else leading
        ln = wrap(text, f, mid, bw, tracking)
        h = len(ln) * mid * ls
        ok = h <= bh and all(measure(l, f, mid, tracking) <= bw for l in ln)
        if ok and (lines_max is None or len(ln) <= lines_max):
            best, lo = mid, mid + 1
        else:
            hi = mid - 1
    return best


# --- layout and render -------------------------------------------------------

def layout(text, f: Face, size, width=None, align="left", tracking=None,
           leading=None, kerning=True, optical=True, widows=True) -> dict:
    tr = auto_tracking(size, str(text).isupper()) if tracking is None else tracking
    ls = auto_leading(size) if leading is None else leading
    lines = wrap(text, f, size, width, tr, kerning, widows) if width else str(text).split("\n")
    placed = []
    maxw = 0.0
    for i, ln in enumerate(lines):
        w = measure(ln, f, size, tr, kerning)
        maxw = max(maxw, w)
        placed.append(dict(text=ln, width=w, index=i))
    boxw = width if width else maxw
    for p in placed:
        if align == "center":
            p["x"] = (boxw - p["width"]) / 2
        elif align == "right":
            p["x"] = boxw - p["width"]
        else:
            p["x"] = 0.0
        if optical and p["text"]:
            shift = OPTICAL.get(p["text"][0], 0.0) * size
            if align == "left":
                p["x"] -= shift
            elif align == "center":
                p["x"] -= shift / 2
        p["y"] = p["index"] * size * ls          # top of each line's em box
        p["baseline"] = p["y"] + f.ascender * size
    return dict(lines=placed, width=maxw, line_height=size * ls, size=size,
                height=(len(placed) - 1) * size * ls + size * (f.ascender - f.descender),
                cap_top=f.ascender * size - f.cap_height * size,
                tracking=tr, leading=ls, face=f)


def render(text, f: Face, size, width=None, align="left", tracking=None, leading=None,
           kerning=True, optical=True, widows=True, ss=3, anchor="cap") -> tuple:
    """Render to an alpha mask. Returns (mask, info).

    anchor='cap' puts the cap height of the first line at y=0, which is what
    you want when aligning a headline to a box. anchor='ascent' uses the font
    box, anchor='baseline' puts the first baseline at y=0.
    """
    lay = layout(text, f, size, width, align, tracking, leading, kerning, optical, widows)
    tr, ls = lay["tracking"], lay["leading"]
    pad = int(size * 0.5) + 4
    W = int(math.ceil((width if width else lay["width"]) + pad * 2))
    H = int(math.ceil(lay["height"] + pad * 2))
    big = Image.new("L", (max(1, W * ss), max(1, H * ss)), 0)
    d = ImageDraw.Draw(big)
    pf = f.pil(int(round(size * ss)))
    for p in lay["lines"]:
        pen = (p["x"] + pad) * ss
        base = (p["baseline"] + pad) * ss
        for i, ch in enumerate(p["text"]):
            if ch != " " and f.has(ch):
                d.text((pen, base), ch, font=pf, fill=255, anchor="ls")
            pen += f.advance(ch) * size * ss
            if i + 1 < len(p["text"]):
                if kerning:
                    pen += f.kern(ch, p["text"][i + 1]) * size * ss
                pen += tr * size * ss
    m = big.resize((W, H), Image.Resampling.BOX)
    if anchor == "cap":
        oy = pad + lay["cap_top"]
    elif anchor == "baseline":
        oy = pad + f.ascender * size
    else:
        oy = pad
    info = dict(lay, offset=(pad, oy), pad=pad, mask_size=(W, H))
    return m, info
