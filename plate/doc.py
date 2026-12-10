"""The document: a named layer tree you build, render, inspect and check."""
from __future__ import annotations

import os

from . import effects as _fx
from . import geom as _g
from . import raster as _r
from . import typeset as _t
from .layer import Group, Layer
from .system import System

__all__ = ["Doc"]


class Doc:
    def __init__(self, width=1080, height=1350, system=None, bg="bg", preset="editorial"):
        self.width, self.height = int(width), int(height)
        self.sys = system or System.preset(preset, width, height)
        self.sys.width, self.sys.height = float(width), float(height)
        self.sys.grid.width = float(width)
        self.bg = bg
        self.layers = []
        self._finish = dict(grain=0.010, vignette=0.0, gradient_map=None, chromatic=0.0,
                            halftone=None)

    # -- building -----------------------------------------------------------
    @property
    def grid(self):
        return self.sys.grid

    def space(self, n=1):
        return self.sys.space(n)

    def _add(self, layer, into=None):
        (into.children if into is not None else self.layers).append(layer)
        return layer

    def rect(self, name, at, size, fill="surface", radius=0, smooth=None,
             elevation=None, into=None, **kw):
        w, h = size
        r = self.sys.rad(radius)
        sh = _g.rect(w, h, r, smooth=(smooth if smooth is not None else self.sys.smooth))
        L = Layer(name, "shape", at[0], at[1], w, h, fill=fill, shape=sh, **kw)
        if elevation:
            L.elevate(elevation, tint=self.bg if isinstance(self.bg, str) else None)
        return self._add(L, into)

    def shape(self, name, at, shape, fill="accent", into=None, **kw):
        x0, y0, x1, y1 = _g.bounds(shape)
        L = Layer(name, "shape", at[0], at[1], x1, y1, fill=fill, shape=shape, **kw)
        return self._add(L, into)

    def ellipse(self, name, at, size, fill="accent", into=None, **kw):
        w, h = size
        return self._add(Layer(name, "shape", at[0], at[1], w, h, fill=fill,
                               shape=_g.ellipse(w, h), **kw), into)

    def text(self, name, text, at, size="body", font=("Inter", 400), width=None,
             color="fg", align="left", tracking=None, leading=None, into=None, **kw):
        f = font if isinstance(font, _t.Face) else _t.face(*font)
        px = self.sys.size(size)
        lay = _t.layout(text, f, px, width, align, tracking, leading)
        L = Layer(name, "text", at[0], at[1], width or lay["width"], lay["height"],
                  fill=color, text=text, font=f, size=size, align=align,
                  tracking=tracking, leading=leading, **kw)
        L._layout = lay
        L.meta["lines"] = [l["text"] for l in lay["lines"]]
        return self._add(L, into)

    def fit_text(self, name, text, at, box, font=("Inter", 800), color="fg",
                 align="left", tracking=None, leading=None, lines_max=None, into=None, **kw):
        """Set text as large as the box allows. The usual way a poster headline
        is actually sized."""
        f = font if isinstance(font, _t.Face) else _t.face(*font)
        px = _t.fit_size(text, f, box, leading=leading, tracking=tracking, lines_max=lines_max)
        lay = _t.layout(text, f, px, box[0], align, tracking, leading)
        L = Layer(name, "text", at[0], at[1], box[0], lay["height"], fill=color,
                  text=text, font=f, size=px, align=align, tracking=tracking,
                  leading=leading, **kw)
        L._layout = lay
        L.meta["lines"] = [l["text"] for l in lay["lines"]]
        L.meta["fitted"] = px
        return self._add(L, into)

    def image(self, name, path, at, size, fit="cover", radius=0, smooth=None,
              into=None, **kw):
        w, h = size
        L = Layer(name, "image", at[0], at[1], w, h,
                  fill={"type": "image", "path": path, "fit": fit}, **kw)
        if radius:
            L.shape = _g.rect(w, h, self.sys.rad(radius),
                              smooth=(smooth if smooth is not None else self.sys.smooth))
            L.kind = "shape"
            L.fill = {"type": "image", "path": path, "fit": fit}
        return self._add(L, into)

    def paint(self, name, at, size, fill, into=None, **kw):
        w, h = size
        return self._add(Layer(name, "paint", at[0], at[1], w, h, fill=fill, **kw), into)

    def group(self, name, at, size, clip=True, radius=0, into=None, **kw):
        G = Group(name, at[0], at[1], size[0], size[1], clip=clip, radius=radius, **kw)
        return self._add(G, into)

    def line(self, name, a, b, width=1.0, color="line", into=None, **kw):
        sh = _g.line(a[0] - min(a[0], b[0]), a[1] - min(a[1], b[1]),
                     b[0] - min(a[0], b[0]), b[1] - min(a[1], b[1]), width)
        x0, y0, x1, y1 = _g.bounds(sh)
        return self._add(Layer(name, "shape", min(a[0], b[0]), min(a[1], b[1]),
                               max(1, x1), max(1, y1), fill=color, shape=sh, **kw), into)

    # -- finding ------------------------------------------------------------
    def all_layers(self, root=None):
        out = []
        for L in (root.children if root is not None else self.layers):
            out.append(L)
            if isinstance(L, Group):
                out.extend(self.all_layers(L))
        return out

    def find(self, name):
        for L in self.all_layers():
            if L.name == name:
                return L
        raise KeyError(f"no layer named {name!r}; have {[l.name for l in self.all_layers()]}")

    def __getitem__(self, name):
        return self.find(name)

    def remove(self, name):
        def rec(lst):
            for i, L in enumerate(lst):
                if L.name == name:
                    del lst[i]
                    return True
                if isinstance(L, Group) and rec(L.children):
                    return True
            return False
        return rec(self.layers)

    # -- rendering ----------------------------------------------------------
    def render(self, scale=1.0, finish=True, background=True):
        W, H = int(round(self.width * scale)), int(round(self.height * scale))
        canvas = _r.new((W, H), self.sys.colour(self.bg) if background else (0, 0, 0, 0))
        for L in self.layers:
            c, ox, oy = L.render(self.sys, scale)
            if c is None:
                continue
            canvas = _r.composite_at(canvas, c, ox, oy, L.blend, L.opacity)
        if finish:
            f = self._finish
            if f.get("gradient_map"):
                canvas = _fx.gradient_map(canvas, f["gradient_map"])
            if f.get("halftone"):
                canvas = _fx.halftone(canvas, **f["halftone"])
            if f.get("vignette"):
                canvas = _fx.vignette(canvas, f["vignette"])
            if f.get("chromatic"):
                canvas = _fx.chromatic(canvas, f["chromatic"])
            if f.get("grain"):
                canvas = _fx.grain(canvas, f["grain"])
        return canvas

    def finish(self, **kw):
        self._finish.update(kw)
        return self

    def to_pil(self, scale=1.0, rgb=True):
        img = _r.to_pil(self.render(scale))
        return img.convert("RGB") if rgb else img

    def save(self, path, scale=1.0, rgb=None):
        path = str(path)
        os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
        img = _r.to_pil(self.render(scale))
        if rgb is None:
            rgb = not path.lower().endswith(".png")
        img.convert("RGB" if rgb else "RGBA").save(path)
        return path

    # -- inspection ---------------------------------------------------------
    def tree(self):
        """A compact readable layer list. Short on purpose: an agent should be
        able to read the whole document without spending its context on it."""
        out = [f"{self.width}x{self.height}  bg {self.bg}  "
               f"{len(self.all_layers())} layers  {'flat' if self.sys.flat else 'lit'}"]

        def rec(lst, depth):
            for L in lst:
                pad = "  " * (depth + 1)
                bits = [f"{L.kind:6s}", f"{L.name:<18s}",
                        f"{L.x:>5.0f},{L.y:<5.0f} {L.w:>4.0f}x{L.h:<4.0f}"]
                if L.kind == "text":
                    sz = L.meta.get("fitted", self.sys.size(L.size) if isinstance(L.size, str) else L.size)
                    bits.append(f'"{str(L.text)[:28]}" {sz:g}px/{len(L.meta.get("lines", []))}ln')
                elif isinstance(L.fill, str):
                    bits.append(L.fill)
                elif isinstance(L.fill, dict):
                    bits.append(L.fill.get("type", "paint"))
                if L.effects:
                    bits.append("+" + ",".join(e["type"][:4] for e in L.effects))
                if not L.visible:
                    bits.append("(hidden)")
                out.append(pad + " ".join(bits))
                if isinstance(L, Group):
                    rec(L.children, depth + 1)
        rec(self.layers, 0)
        return "\n".join(out)

    def snap(self, unit=None):
        """Round every layer position onto the spacing grid.

        Positions derived from another layer's measured bottom land on
        fractions of a pixel. Snapping afterwards is how a designer works too:
        place by relationship, then tidy onto the grid.
        """
        u = float(unit or self.sys.space_unit)
        for L in self.all_layers():
            L.x = round(L.x / u) * u
            L.y = round(L.y / u) * u
        return self

    def check(self, verbose=True):
        from .check import check as _check
        return _check(self, verbose=verbose)

    def __repr__(self):
        return f"<Doc {self.width}x{self.height} {len(self.all_layers())} layers>"
