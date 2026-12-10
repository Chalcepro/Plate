"""Named layers. The document is a tree of them, not a string to be parsed.

Every layer keeps what it is - a shape, a paint, a string of text, an image -
and renders itself into its own bounding box. Nothing is flattened until the
document is rendered, so a layer can be found by name, moved, restyled, hidden
or exported on its own at any point.
"""
from __future__ import annotations

import math

import numpy as np
from PIL import Image, ImageFilter

from . import color as _c
from . import effects as _fx
from . import geom as _g
from . import raster as _r
from . import typeset as _t

__all__ = ["Layer", "Group"]


def _paint(size, spec, sys):
    w, h = max(1, int(round(size[0]))), max(1, int(round(size[1])))
    if spec is None:
        return _r.new((w, h), (0, 0, 0, 0))
    if isinstance(spec, (str, tuple, list)):
        spec = {"type": "solid", "color": spec}
    kind = spec.get("type", "solid")
    if kind == "solid":
        return _r.solid((w, h), sys.colour(spec.get("color", "#000")))
    stops = [sys.colour(c) if isinstance(c, str) else c for c in spec.get("stops", ["#000", "#fff"])]
    space = spec.get("space", "oklab")
    if kind == "linear":
        return _r.linear_gradient((w, h), stops, spec.get("angle", 90.0), space)
    if kind == "radial":
        return _r.radial_gradient((w, h), stops, spec.get("center", (0.5, 0.5)),
                                  spec.get("radius", 0.75), space)
    if kind == "conic":
        return _r.conic_gradient((w, h), stops, spec.get("center", (0.5, 0.5)),
                                 spec.get("start", 0.0), space)
    if kind == "image":
        src = spec.get("image") or spec.get("path")
        if isinstance(src, Image.Image):
            return _r.from_pil(src, (w, h), spec.get("fit", "cover"))
        return _r.from_image(src, (w, h), spec.get("fit", "cover"))
    raise ValueError(f"unknown paint type {kind!r}")


class Layer:
    def __init__(self, name, kind, x=0.0, y=0.0, w=0.0, h=0.0, fill=None, shape=None,
                 text=None, font=None, size=None, align="left", tracking=None,
                 leading=None, opacity=1.0, blend="normal", effects=None,
                 visible=True, meta=None):
        self.name = name
        self.kind = kind
        self.x, self.y, self.w, self.h = float(x), float(y), float(w), float(h)
        self.fill = fill
        self.shape = shape
        self.text = text
        self.font = font
        self.size = size
        self.align = align
        self.tracking = tracking
        self.leading = leading
        self.opacity = float(opacity)
        self.blend = blend
        self.effects = list(effects or [])
        self.visible = bool(visible)
        self.meta = dict(meta or {})
        self._layout = None

    # -- geometry -----------------------------------------------------------
    @property
    def box(self):
        return (self.x, self.y, self.x + self.w, self.y + self.h)

    @property
    def right(self):
        return self.x + self.w

    @property
    def bottom(self):
        return self.y + self.h

    @property
    def center(self):
        return (self.x + self.w / 2, self.y + self.h / 2)

    # Characters that actually put ink below the baseline. A line without any
    # of them has empty space at the bottom of its font box, so measuring that
    # box reports an overlap the eye cannot see.
    _DESCENDERS = set(r"gjpqy,;()[]{}/\@$QJ")

    @property
    def visual_box(self):
        """The box the ink really occupies, as opposed to the font box."""
        if self.kind != "text" or self._layout is None:
            return self.box
        lay = self._layout
        f, size = lay["face"], lay["size"]
        n = len(lay["lines"])
        last = lay["lines"][-1]["text"] if lay["lines"] else ""
        drop = (abs(f.descender) * size) if (set(last) & self._DESCENDERS) else 0.0
        bottom = self.y + (n - 1) * lay["line_height"] + f.cap_height * size + drop
        widest = max((l["width"] for l in lay["lines"]), default=self.w)
        left = self.x + min((l["x"] for l in lay["lines"]), default=0.0)
        return (left, self.y, left + widest, bottom)

    def move(self, x=None, y=None, dx=0.0, dy=0.0):
        if x is not None:
            self.x = float(x)
        if y is not None:
            self.y = float(y)
        self.x += dx
        self.y += dy
        return self

    def center_in(self, box, axis="x", optical=True):
        """Centre inside a box. For a single line of text this centres the cap
        height, not the font's ascent-to-descent box: centring the font box
        leaves the line looking low, because the descender space below is empty
        on a line with no descenders. This is the difference between a label
        that sits in its pill and one that nearly does."""
        bx, by, bx1, by1 = box
        if "x" in axis:
            self.x = bx + ((bx1 - bx) - self.w) / 2
        if "y" in axis:
            h = self.h
            if optical and self.kind == "text" and self._layout is not None                     and len(self._layout["lines"]) == 1:
                h = self._layout["face"].cap_height * self._layout["size"]
            self.y = by + ((by1 - by) - h) / 2
        return self

    # -- effect helpers -----------------------------------------------------
    def shadow(self, **kw):
        self.effects.append(dict(kw, type="shadow")); return self

    def elevate(self, level=2, tint=None):
        self.effects.append(dict(type="elevation", level=level, tint=tint)); return self

    def stroke(self, width=2.0, color="line", position="center"):
        self.effects.append(dict(type="stroke", width=width, color=color, position=position))
        return self

    def glow(self, radius=18.0, color="accent", opacity=0.5, spread=0.0):
        self.effects.append(dict(type="glow", radius=radius, color=color,
                                 opacity=opacity, spread=spread)); return self

    def inner_shadow(self, **kw):
        self.effects.append(dict(kw, type="inner_shadow")); return self

    def blur(self, radius=8.0):
        self.effects.append(dict(type="blur", radius=radius)); return self

    # -- rendering ----------------------------------------------------------
    def _mask_and_size(self, sys, scale=1.0):
        """Returns (PIL L mask, w, h, dx, dy) in scaled pixels."""
        if self.kind == "text":
            f = self.font if isinstance(self.font, _t.Face) else _t.face(*(self.font or ("Inter", 400)))
            size = sys.size(self.size) * scale
            m, info = _t.render(self.text, f, size, width=(self.w * scale) or None,
                                align=self.align, tracking=self.tracking,
                                leading=self.leading, anchor="cap")
            ox, oy = info["offset"]
            return m, m.size[0], m.size[1], -ox, -oy
        w = max(1, int(round(self.w * scale)))
        h = max(1, int(round(self.h * scale)))
        if self.kind == "shape" and self.shape is not None:
            sh = self.shape.scaled(scale, scale) if scale != 1.0 else self.shape
            return _g.mask(sh, (w, h)), w, h, 0, 0
        if self.kind == "image":
            canvas = _paint((w, h), self.fill, sys)
            a = np.clip(canvas[..., 3] * 255, 0, 255).astype(np.uint8)
            return Image.fromarray(a, "L"), w, h, 0, 0
        return Image.new("L", (w, h), 255), w, h, 0, 0

    def render(self, sys, scale=1.0):
        """Returns (canvas, ox, oy) in document pixels * scale."""
        if not self.visible or self.opacity <= 0:
            return None, 0, 0
        mask, w, h, mdx, mdy = self._mask_and_size(sys, scale)

        pad = 0.0
        for e in self.effects:
            t = e.get("type")
            if t == "elevation":
                for dist, bl, sp, _a in _fx.ELEVATION.get(int(e.get("level", 2)), []):
                    pad = max(pad, (abs(dist) + bl * 2 + abs(sp)) * scale)
            elif t == "shadow":
                pad = max(pad, (abs(e.get("dy", 2)) + abs(e.get("dx", 0))
                                + e.get("blur", 8) * 2 + abs(e.get("spread", 0))) * scale)
            elif t == "glow":
                pad = max(pad, (e.get("radius", 18) * 2 + abs(e.get("spread", 0))) * scale)
            elif t == "stroke" and e.get("position") in ("outer", "center"):
                pad = max(pad, e.get("width", 2) * scale + 2)
            elif t == "blur":
                pad = max(pad, e.get("radius", 8) * 2.5 * scale)
        pad = int(math.ceil(pad)) + 1

        W, H = w + pad * 2, h + pad * 2
        full = Image.new("L", (W, H), 0)
        full.paste(mask, (pad, pad))

        out = _r.new((W, H))
        # under-layers: shadows and glow
        for e in self.effects:
            t = e.get("type")
            if t == "elevation" and not sys.flat:
                s = _fx.elevation(full, (W, H), e.get("level", 2),
                                  tint=(sys.palette.get(e["tint"], e["tint"]) if e.get("tint") else None),
                                  light_angle=sys.light_angle, scale=scale)
                if s is not None:
                    out = _r.composite(out, s)
            elif t == "shadow" and not sys.flat:
                out = _r.composite(out, _fx.shadow(
                    full, (W, H), e.get("dx", 0) * scale, e.get("dy", 2) * scale,
                    e.get("blur", 8) * scale, e.get("spread", 0) * scale,
                    _c.hexs(sys.colour(e.get("color", "#000"))), e.get("opacity", 0.14)))
            elif t == "glow":
                out = _r.composite(out, _fx.glow(
                    full, (W, H), e.get("radius", 18) * scale,
                    _c.hexs(sys.colour(e.get("color", "accent"))),
                    e.get("opacity", 0.5), e.get("spread", 0) * scale))

        # the layer itself
        body = _paint((W, H), self.fill, sys) if self.fill is not None else None
        if self.kind == "image" and self.fill is not None:
            body = _paint((w, h), self.fill, sys)
            big = _r.new((W, H))
            body = _r.composite_at(big, body, pad, pad)
        if body is not None:
            body = body.copy()
            body[..., 3] = body[..., 3] * _r.mask_array(full)
            for e in self.effects:
                if e.get("type") == "blur":
                    pil = _r.to_pil(body, dither=False)
                    pil = pil.filter(ImageFilter.GaussianBlur(e.get("radius", 8) * scale))
                    body = _r.from_pil(pil)
            out = _r.composite(out, body)

        # over-layers: stroke, inner shadow
        for e in self.effects:
            t = e.get("type")
            if t == "stroke":
                sm = _fx.stroke(full, e.get("width", 2) * scale, e.get("position", "center"))
                sc = _paint((W, H), e.get("color", "line"), sys)
                sc = sc.copy()
                sc[..., 3] = sc[..., 3] * _r.mask_array(sm)
                out = _r.composite(out, sc)
            elif t == "inner_shadow":
                out = _r.composite(out, _fx.inner_shadow(
                    full, (W, H), e.get("dx", 0) * scale, e.get("dy", 2) * scale,
                    e.get("blur", 6) * scale, _c.hexs(sys.colour(e.get("color", "#000"))),
                    e.get("opacity", 0.25)))

        ox = self.x * scale - pad + mdx
        oy = self.y * scale - pad + mdy
        return out, ox, oy

    def __repr__(self):
        return f"<{self.kind} {self.name!r} {self.w:.0f}x{self.h:.0f} at {self.x:.0f},{self.y:.0f}>"


class Group(Layer):
    """A clipped box of layers. Give it a box; children are placed in document
    coordinates and anything outside the box is cut."""

    def __init__(self, name, x, y, w, h, clip=True, radius=0.0, smooth=None, **kw):
        super().__init__(name, "group", x, y, w, h, **kw)
        self.children = []
        self.clip = bool(clip)
        self.radius = radius
        self.smooth = smooth

    def add(self, layer):
        self.children.append(layer)
        return layer

    def render(self, sys, scale=1.0):
        if not self.visible or self.opacity <= 0 or not self.children:
            return None, 0, 0
        W = max(1, int(round(self.w * scale)))
        H = max(1, int(round(self.h * scale)))
        canvas = _r.new((W, H))
        if self.fill is not None:
            canvas = _r.composite(canvas, _paint((W, H), self.fill, sys))
        for ch in self.children:
            c, ox, oy = ch.render(sys, scale)
            if c is None:
                continue
            canvas = _r.composite_at(canvas, c, ox - self.x * scale, oy - self.y * scale,
                                     ch.blend, ch.opacity)
        if self.clip and self.radius:
            r = sys.rad(self.radius) * scale
            m = _g.mask(_g.rect(W, H, r, smooth=(self.smooth or sys.smooth)), (W, H))
            canvas = canvas.copy()
            canvas[..., 3] = canvas[..., 3] * _r.mask_array(m)
        return canvas, self.x * scale, self.y * scale

    def __repr__(self):
        return f"<group {self.name!r} {len(self.children)} children>"
