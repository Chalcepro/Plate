"""Shapes with real curvature, and masks with real anti-aliasing.

Two things here that a "few circles and rounded rectangles" approach never has:

* superellipse corners (squircles). A circular-arc corner meets the straight
  edge with a curvature discontinuity; the eye reads it as a slightly cheap
  join. Continuous-curvature corners are what Apple, Figma and every careful
  brand use, and they cost nothing but the right formula.
* masks are rasterised supersampled and downsampled with a box filter, so
  edges are genuinely smooth instead of Pillow's one-sample-per-pixel polygons.
"""
from __future__ import annotations

import math
import random

from PIL import Image, ImageDraw

__all__ = ["Shape", "rect", "ellipse", "circle", "polygon", "star", "ring",
           "blob", "wave", "chevron", "arrow", "line", "translate", "scale",
           "rotate", "bounds", "mask"]

SS = 4   # supersampling factor for mask rasterisation


class Shape:
    """One or more closed contours, plus holes. Units are pixels, origin top-left."""

    def __init__(self, contours, holes=None):
        self.contours = [list(c) for c in contours if len(c) >= 3]
        self.holes = [list(h) for h in (holes or []) if len(h) >= 3]

    def __repr__(self):
        x0, y0, x1, y1 = bounds(self)
        return f"<Shape {len(self.contours)}c {len(self.holes)}h {x1 - x0:.0f}x{y1 - y0:.0f}>"

    # transforms return new shapes so a shape can be reused
    def translated(self, dx, dy):
        return Shape([[(x + dx, y + dy) for x, y in c] for c in self.contours],
                     [[(x + dx, y + dy) for x, y in h] for h in self.holes])

    def scaled(self, sx, sy=None, about=(0, 0)):
        sy = sx if sy is None else sy
        ax, ay = about
        f = lambda pts: [(ax + (x - ax) * sx, ay + (y - ay) * sy) for x, y in pts]
        return Shape([f(c) for c in self.contours], [f(h) for h in self.holes])

    def rotated(self, degrees, about=None):
        if about is None:
            x0, y0, x1, y1 = bounds(self)
            about = ((x0 + x1) / 2, (y0 + y1) / 2)
        a = math.radians(degrees)
        ca, sa = math.cos(a), math.sin(a)
        ax, ay = about
        def f(pts):
            out = []
            for x, y in pts:
                dx, dy = x - ax, y - ay
                out.append((ax + dx * ca - dy * sa, ay + dx * sa + dy * ca))
            return out
        return Shape([f(c) for c in self.contours], [f(h) for h in self.holes])


# --- primitives --------------------------------------------------------------

def _superellipse_corner(rx, ry, n, steps):
    """Quadrant of a superellipse |x/rx|^n + |y/ry|^n = 1, from (rx,0) to (0,ry)."""
    pts = []
    for i in range(steps + 1):
        t = (i / steps) * (math.pi / 2)
        c, s = math.cos(t), math.sin(t)
        pts.append((rx * abs(c) ** (2.0 / n) * (1 if c >= 0 else -1),
                    ry * abs(s) ** (2.0 / n) * (1 if s >= 0 else -1)))
    return pts


def rect(w, h, radius=0, smooth=2.0, steps=16) -> Shape:
    """A rectangle. radius: scalar or (tl, tr, br, bl).
    smooth: 2.0 = circular corners, 4.0-5.0 = squircle (recommended), higher = squarer."""
    if isinstance(radius, (int, float)):
        r = [float(radius)] * 4
    else:
        r = [float(x) for x in (list(radius) + [0, 0, 0, 0])[:4]]
    lim = min(w, h) / 2
    r = [min(x, lim) for x in r]
    n = max(2.0, float(smooth))
    pts = []
    # top-left, going clockwise
    corners = [
        (r[0], (r[0], r[0]), (-1, -1)),      # tl
        (r[1], (w - r[1], r[1]), (1, -1)),   # tr
        (r[2], (w - r[2], h - r[2]), (1, 1)),# br
        (r[3], (r[3], h - r[3]), (-1, 1)),   # bl
    ]
    for idx, (rad, (cx, cy), (sx, sy)) in enumerate(corners):
        if rad <= 0.01:
            pts.append((cx, cy))
            continue
        q = _superellipse_corner(rad, rad, n, steps)
        # orient each quadrant so the sweep runs clockwise around the rect
        if idx == 0:    seq = [(cx - x, cy - y) for x, y in q]            # left -> top
        elif idx == 1:  seq = [(cx + y, cy - x) for x, y in q]            # top -> right
        elif idx == 2:  seq = [(cx + x, cy + y) for x, y in q]            # right -> bottom
        else:           seq = [(cx - y, cy + x) for x, y in q]            # bottom -> left
        pts.extend(seq)
    return Shape([pts])


def ellipse(w, h, steps=96) -> Shape:
    rx, ry = w / 2, h / 2
    return Shape([[(rx + rx * math.cos(2 * math.pi * i / steps),
                    ry + ry * math.sin(2 * math.pi * i / steps)) for i in range(steps)]])


def circle(d, steps=96) -> Shape:
    return ellipse(d, d, steps)


def polygon(sides, size, rotation=-90.0) -> Shape:
    r = size / 2
    a0 = math.radians(rotation)
    return Shape([[(r + r * math.cos(a0 + 2 * math.pi * i / sides),
                    r + r * math.sin(a0 + 2 * math.pi * i / sides)) for i in range(sides)]])


def star(points, size, inner=0.48, rotation=-90.0) -> Shape:
    R = size / 2
    r = R * inner
    a0 = math.radians(rotation)
    pts = []
    for i in range(points * 2):
        rad = R if i % 2 == 0 else r
        a = a0 + math.pi * i / points
        pts.append((R + rad * math.cos(a), R + rad * math.sin(a)))
    return Shape([pts])


def ring(outer, thickness, steps=128) -> Shape:
    o = circle(outer, steps)
    inner_d = max(0.0, outer - 2 * thickness)
    i = circle(inner_d, steps).translated(thickness, thickness)
    return Shape(o.contours, i.contours)


def _catmull(pts, per_seg=12, closed=True):
    """Smooth a point ring into a curve. Used for organic shapes that still
    read as deliberate rather than hand-wobbled."""
    n = len(pts)
    out = []
    rng = range(n) if closed else range(n - 1)
    for i in rng:
        p0 = pts[(i - 1) % n]
        p1 = pts[i % n]
        p2 = pts[(i + 1) % n]
        p3 = pts[(i + 2) % n]
        for j in range(per_seg):
            t = j / per_seg
            t2, t3 = t * t, t * t * t
            x = 0.5 * ((2 * p1[0]) + (-p0[0] + p2[0]) * t +
                       (2 * p0[0] - 5 * p1[0] + 4 * p2[0] - p3[0]) * t2 +
                       (-p0[0] + 3 * p1[0] - 3 * p2[0] + p3[0]) * t3)
            y = 0.5 * ((2 * p1[1]) + (-p0[1] + p2[1]) * t +
                       (2 * p0[1] - 5 * p1[1] + 4 * p2[1] - p3[1]) * t2 +
                       (-p0[1] + 3 * p1[1] - 3 * p2[1] + p3[1]) * t3)
            out.append((x, y))
    return out


def blob(size, lobes=7, jitter=0.16, seed=0) -> Shape:
    rnd = random.Random(seed)
    R = size / 2
    ring_pts = []
    for i in range(lobes):
        a = 2 * math.pi * i / lobes
        rad = R * (1.0 + rnd.uniform(-jitter, jitter))
        ring_pts.append((R + rad * math.cos(a), R + rad * math.sin(a)))
    return Shape([_catmull(ring_pts, per_seg=14)])


def wave(w, amplitude, cycles=2.0, thickness=8.0, phase=0.0, steps=240) -> Shape:
    top, bot = [], []
    for i in range(steps + 1):
        t = i / steps
        x = t * w
        y = amplitude + amplitude * math.sin(2 * math.pi * cycles * t + phase)
        top.append((x, y - thickness / 2))
        bot.append((x, y + thickness / 2))
    return Shape([top + bot[::-1]])


def chevron(w, h, thickness=None) -> Shape:
    t = thickness if thickness is not None else h * 0.34
    return Shape([[(0, 0), (w / 2, h - t), (w, 0), (w, t), (w / 2, h), (0, t)]])


def arrow(w, h, stem=0.34, head=0.42) -> Shape:
    sy0, sy1 = h * (0.5 - stem / 2), h * (0.5 + stem / 2)
    hx = w * (1 - head)
    return Shape([[(0, sy0), (hx, sy0), (hx, 0), (w, h / 2), (hx, h), (hx, sy1), (0, sy1)]])


def line(x0, y0, x1, y1, thickness=2.0, cap="butt") -> Shape:
    dx, dy = x1 - x0, y1 - y0
    L = math.hypot(dx, dy) or 1.0
    nx, ny = -dy / L * thickness / 2, dx / L * thickness / 2
    ex, ey = (dx / L * thickness / 2, dy / L * thickness / 2) if cap == "square" else (0.0, 0.0)
    return Shape([[(x0 + nx - ex, y0 + ny - ey), (x1 + nx + ex, y1 + ny + ey),
                   (x1 - nx + ex, y1 - ny + ey), (x0 - nx - ex, y0 - ny - ey)]])


# --- helpers -----------------------------------------------------------------

def translate(shape, dx, dy):  return shape.translated(dx, dy)
def scale(shape, sx, sy=None): return shape.scaled(sx, sy)
def rotate(shape, deg, about=None): return shape.rotated(deg, about)


def bounds(shape) -> tuple:
    pts = [p for c in shape.contours for p in c] or [(0, 0)]
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    return (min(xs), min(ys), max(xs), max(ys))


def mask(shape, size, ss=SS) -> Image.Image:
    """Rasterise to an 8-bit alpha mask, supersampled then box-filtered."""
    w, h = int(size[0]), int(size[1])
    big = Image.new("L", (max(1, w * ss), max(1, h * ss)), 0)
    d = ImageDraw.Draw(big)
    for c in shape.contours:
        d.polygon([(x * ss, y * ss) for x, y in c], fill=255)
    for hole in shape.holes:
        d.polygon([(x * ss, y * ss) for x, y in hole], fill=0)
    return big.resize((w, h), Image.Resampling.BOX)
