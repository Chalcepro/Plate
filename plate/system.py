"""The design system: the part that stops output looking improvised.

A layout does not look professional because it has nicer shapes. It looks
professional because every size, space and colour in it came from a short list,
and the list was decided before the layout started. This module is that list,
and `Doc.check()` reports anything that drifted off it.
"""
from __future__ import annotations

from . import color as _c

__all__ = ["System", "Grid"]


class Grid:
    def __init__(self, width, columns=12, gutter=24, margin=96):
        self.width = float(width)
        self.columns = int(columns)
        self.gutter = float(gutter)
        self.margin = float(margin)

    @property
    def content(self):
        return self.width - 2 * self.margin

    @property
    def col_width(self):
        return (self.content - self.gutter * (self.columns - 1)) / self.columns

    def col(self, i):
        """Left edge of column i (0-based).

        col(columns) returns the right edge of the content area, not one gutter
        past it, so `col(0)` to `col(12)` spans exactly the measure.
        """
        if i >= self.columns:
            return self.margin + self.content
        return self.margin + i * (self.col_width + self.gutter)

    @property
    def right(self):
        return self.margin + self.content

    def span(self, n, start=0):
        """Width of n columns."""
        return n * self.col_width + (n - 1) * self.gutter

    def box(self, start, n):
        return (self.col(start), self.span(n))

    def __repr__(self):
        return f"<Grid {self.columns}col margin {self.margin:.0f} gutter {self.gutter:.0f}>"


_PRESETS = {
    # name: (base size, scale ratio, base space, columns, margin ratio, light, flat)
    "poster":    dict(base=18, ratio=1.414, space=8, columns=12, margin=0.085, light=90, flat=False),
    "editorial": dict(base=17, ratio=1.25,  space=8, columns=12, margin=0.075, light=90, flat=False),
    "ui":        dict(base=15, ratio=1.20,  space=4, columns=12, margin=0.05,  light=90, flat=False),
    "flat":      dict(base=18, ratio=1.333, space=8, columns=12, margin=0.08,  light=90, flat=True),
}

_STEPS = ["caption", "small", "body", "lead", "h3", "h2", "h1", "d2", "d1"]


class System:
    """Palette, type scale, spacing, radii, grid, light. Everything a layer
    can refer to by name instead of by number."""

    def __init__(self, width=1080, height=1350, base=17, ratio=1.25, space=8,
                 columns=12, margin=0.08, light=90.0, flat=False, palette=None):
        self.width, self.height = float(width), float(height)
        self.base, self.ratio, self.space_unit = float(base), float(ratio), float(space)
        self.light_angle = float(light)
        self.flat = bool(flat)
        # snap the margin to the spacing unit, or the system's own grid check
        # would flag the system's own margin as off-grid
        self.grid = Grid(width, columns, gutter=space * 3,
                         margin=round(width * margin / space) * space)
        self.type = self._build_type()
        self.radius = {"none": 0.0, "xs": space * 0.5, "sm": space, "md": space * 2,
                       "lg": space * 4, "xl": space * 7, "pill": 9999.0}
        self.palette = dict(palette or self.default_palette())
        self.smooth = 4.2          # squircle exponent used by default
        # What check() treats as a fault. Tunable because "correct" differs by
        # brief: a centred brand wants balance held hard, an editorial layout
        # is deliberately asymmetric.
        self.rules = dict(
            max_families=2, max_sizes=5, max_fills=6,
            min_body_px=11.0, min_lc_body=60.0, min_lc_large=45.0,
            deadband_fraction=0.16,
            balance_tolerance=0.14, balance_level="info",
        )

    # -- scales -------------------------------------------------------------
    def _build_type(self):
        idx = _STEPS.index("body")
        return {name: round(self.base * (self.ratio ** (i - idx)), 1)
                for i, name in enumerate(_STEPS)}

    def space(self, n=1):
        """Spacing from the scale: 1, 2, 3... times the base unit."""
        return self.space_unit * n

    @staticmethod
    def default_palette():
        return {
            "bg": "#f6f3ee", "surface": "#ffffff", "surface.sunk": "#efeae2",
            "fg": "#15181d", "fg.muted": "#5d6470", "line": "#ddd7cd",
            "accent": "#c8372d", "accent.fg": "#ffffff", "accent.soft": "#f6d9d4",
        }

    @classmethod
    def preset(cls, name="editorial", width=1080, height=1350, accent=None, **kw):
        p = dict(_PRESETS.get(name, _PRESETS["editorial"]))
        p.update(kw)
        s = cls(width=width, height=height, **p)
        if accent:
            s.set_accent(accent)
        return s

    @classmethod
    def from_brand(cls, accent, bg=None, fg=None, name="editorial", width=1080,
                   height=1350, neutral_hue=None, **kw):
        """Build a whole coherent palette from one brand colour, in OKLCH.

        Tints and shades are taken at even perceptual lightness and the neutrals
        are given a trace of the brand hue, which is what stops a palette
        looking like a brand colour dropped onto stock grey.
        """
        s = cls.preset(name, width, height, **kw)
        s.set_accent(accent, bg=bg, fg=fg, neutral_hue=neutral_hue)
        return s

    def set_accent(self, accent, bg=None, fg=None, neutral_hue=None):
        """neutral_hue: the hue the papers and inks lean towards, if it is not
        the accent's own. Real brands often pair a red with a golden cream
        rather than a pink one, and tying the neutrals to the accent hue cannot
        express that."""
        L, C, h = _c.to_oklch(accent)
        tones = _c.tonal(accent)
        self.palette["accent"] = _c.hexs(accent)
        self.palette["accent.soft"] = _c.hexs(tones[2])
        self.palette["accent.fg"] = _c.hexs(_c.best_on(accent, ("#ffffff", "#15181d")))
        nh = h if neutral_hue is None else float(neutral_hue)
        if bg is None:
            bg = _c.from_oklch(0.965, min(0.012, C * 0.08), nh)
        if fg is None:
            fg = _c.from_oklch(0.21, min(0.03, C * 0.12), nh)
        self.palette["bg"] = _c.hexs(bg)
        self.palette["surface"] = _c.hexs(_c.with_l(bg, 0.995))
        self.palette["surface.sunk"] = _c.hexs(_c.with_l(bg, 0.925))
        self.palette["fg"] = _c.hexs(fg)
        self.palette["fg.muted"] = _c.hexs(_c.with_l(fg, 0.50))
        self.palette["line"] = _c.hexs(_c.with_l(bg, 0.875))
        return self

    # -- lookup -------------------------------------------------------------
    def colour(self, token):
        if isinstance(token, str) and token in self.palette:
            return _c.parse(self.palette[token])
        return _c.parse(token)

    def size(self, token):
        if isinstance(token, str):
            if token in self.type:
                return self.type[token]
            raise KeyError(f"unknown type step {token!r}; have {sorted(self.type)}")
        return float(token)

    def rad(self, token):
        if isinstance(token, str):
            if token in self.radius:
                return self.radius[token]
            raise KeyError(f"unknown radius {token!r}; have {sorted(self.radius)}")
        return float(token)

    def describe(self):
        lines = [f"System {self.width:.0f}x{self.height:.0f}  base {self.base}  ratio {self.ratio}"
                 f"  {'FLAT (no shadows)' if self.flat else f'light {self.light_angle:.0f}deg'}"]
        lines.append("  type:   " + "  ".join(f"{k} {v:g}" for k, v in self.type.items()))
        lines.append("  space:  " + " ".join(str(int(self.space(n))) for n in (1, 2, 3, 4, 6, 8, 12, 16)))
        lines.append("  radius: " + " ".join(f"{k} {v:g}" for k, v in self.radius.items() if v < 1000))
        lines.append(f"  grid:   {self.grid}")
        for k, v in self.palette.items():
            lines.append(f"  {k:14s} {v}")
        return "\n".join(lines)

    def __repr__(self):
        return f"<System {self.width:.0f}x{self.height:.0f} base {self.base}>"
