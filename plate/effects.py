"""Light, edges and surface.

The bevel-and-emboss look comes from treating a shadow as one hard offset copy.
Real light gives you at least two: a tight contact shadow that says the object
is touching something, and a broad ambient one that says there is a room. The
`elevation` presets here are built that way, they all share one light direction,
and they are composited in linear light so they darken instead of going grey.

Grain and dither are the other half. A perfectly clean 1080px gradient looks
synthetic; a trace of luminance grain reads as print or film.
"""
from __future__ import annotations

import numpy as np
from PIL import Image, ImageChops, ImageFilter

from . import color as _c
from . import raster as _r

__all__ = ["blur", "dilate", "erode", "shadow", "elevation", "inner_shadow", "glow",
           "stroke", "grain", "vignette", "gradient_map", "chromatic", "halftone",
           "ELEVATION"]

# (offset, blur, spread, alpha) per shadow layer. The offset is a distance;
# the light angle turns it into dx and dy, so every layer agrees on one light.
# Each level is a tight contact shadow plus a broad ambient one.
ELEVATION = {
    0: [],
    1: [(1.0, 2.0, 0.0, 0.11), (1.0, 4.0, -0.5, 0.07)],
    2: [(1.0, 3.0, 0.0, 0.12), (2.0, 8.0, -1.0, 0.08)],
    3: [(1.5, 4.0, 0.0, 0.13), (4.0, 16.0, -1.5, 0.09)],
    4: [(2.0, 6.0, 0.0, 0.14), (8.0, 28.0, -2.0, 0.10)],
    5: [(3.0, 8.0, 0.0, 0.15), (14.0, 44.0, -3.0, 0.11)],
    6: [(4.0, 12.0, 0.0, 0.16), (24.0, 68.0, -4.0, 0.12)],
}


def _as_pil(mask):
    if isinstance(mask, Image.Image):
        return mask.convert("L")
    arr = np.asarray(mask)
    if arr.dtype != np.uint8:
        arr = np.clip(arr * 255.0, 0, 255).astype(np.uint8)
    return Image.fromarray(arr, "L")


def blur(mask, radius):
    if radius <= 0:
        return _as_pil(mask)
    return _as_pil(mask).filter(ImageFilter.GaussianBlur(float(radius)))


def _morph(mask, px, grow=True):
    m = _as_pil(mask)
    px = int(round(abs(px)))
    if px <= 0:
        return m
    f = ImageFilter.MaxFilter if grow else ImageFilter.MinFilter
    # MaxFilter/MinFilter take odd sizes up to 9; iterate for more
    while px > 0:
        step = min(4, px)
        m = m.filter(f(2 * step + 1))
        px -= step
    return m


def dilate(mask, px):
    return _morph(mask, px, True)


def erode(mask, px):
    return _morph(mask, px, False)


def shadow(mask, size, dx=0.0, dy=2.0, blur_px=8.0, spread=0.0,
           colour="#000000", opacity=0.14):
    """One shadow layer as a canvas, ready to composite under the shape."""
    m = _as_pil(mask)
    if spread > 0:
        m = dilate(m, spread)
    elif spread < 0:
        m = erode(m, -spread)
    m = blur(m, blur_px)
    if dx or dy:
        m = ImageChops.offset(m, int(round(dx)), int(round(dy)))
    canvas = _r.solid(size, colour)
    canvas[..., 3] = _r.mask_array(m) * float(opacity)
    return canvas


def elevation(mask, size, level=2, colour="#000000", light_angle=90.0, scale=1.0,
              tint=None):
    """Layered shadows for a given elevation, all agreeing on one light.

    tint: shadow colour borrowed from the backdrop, which is what makes a
    shadow look like it belongs on a coloured surface instead of being grey.
    """
    import math
    layers = ELEVATION.get(int(level), ELEVATION[2])
    if not layers:
        return None
    a = math.radians(light_angle)
    col = colour if tint is None else _c.hexs(_c.mix(colour, tint, 0.35, "oklab"))
    out = None
    for dist, bl, sp, al in layers:
        mag = dist * scale
        s = shadow(mask, size, mag * math.cos(a), mag * math.sin(a),
                   bl * scale, sp * scale, col, al)
        out = s if out is None else _r.composite(out, s)
    return out


def inner_shadow(mask, size, dx=0.0, dy=2.0, blur_px=6.0, colour="#000000", opacity=0.25):
    m = _as_pil(mask)
    inv = ImageChops.invert(m)
    if dx or dy:
        inv = ImageChops.offset(inv, int(round(dx)), int(round(dy)))
    inv = blur(inv, blur_px)
    inside = ImageChops.multiply(inv, m)
    canvas = _r.solid(size, colour)
    canvas[..., 3] = _r.mask_array(inside) * float(opacity)
    return canvas


def glow(mask, size, radius=18.0, colour="#ffffff", opacity=0.5, spread=0.0):
    m = _as_pil(mask)
    if spread:
        m = dilate(m, spread)
    m = blur(m, radius)
    canvas = _r.solid(size, colour)
    canvas[..., 3] = _r.mask_array(m) * float(opacity)
    return canvas


def stroke(mask, width=2.0, position="center"):
    """A stroke as its own mask, so it can take any paint."""
    m = _as_pil(mask)
    w = max(1, int(round(width)))
    if position == "outer":
        outer, inner = dilate(m, w), m
    elif position == "inner":
        outer, inner = m, erode(m, w)
    else:
        half = max(1, w // 2)
        outer, inner = dilate(m, half), erode(m, w - half)
    return ImageChops.subtract(outer, inner)


# --- surface -----------------------------------------------------------------

def grain(canvas, amount=0.012, mono=True, seed=0, coarse=1):
    """Luminance grain, added in perceptual (sRGB) space.

    Adding noise in linear light looks catastrophic: a saturated red has a blue
    channel near 0.02 linear, so +/-0.03 there is a swing of over 100%. Amount
    is in sRGB units, so 0.012 is about 3 levels out of 255 - which is all you
    want. Above 0.03 it stops being grain and starts being noise.
    """
    if amount <= 0:
        return canvas
    h, w = canvas.shape[:2]
    rng = np.random.default_rng(seed)
    if coarse > 1:
        small = rng.normal(0, 1, (max(1, h // coarse), max(1, w // coarse), 1 if mono else 3))
        n = np.asarray(Image.fromarray(
            np.clip(small[..., 0] * 64 + 128, 0, 255).astype(np.uint8)
        ).resize((w, h), Image.Resampling.BILINEAR), dtype=np.float32)
        n = (n - 128.0) / 64.0
        n = n[..., None]
    else:
        n = rng.normal(0, 1, (h, w, 1 if mono else 3)).astype(np.float32)
    out = canvas.copy()
    srgb = _c._to_srgb(np.clip(out[..., :3], 0, 1)).astype(np.float32)
    # grain is least visible in the highlights, as on film
    weight = (1.0 - 0.55 * np.clip(srgb.mean(axis=-1, keepdims=True), 0, 1))
    srgb = np.clip(srgb + n * float(amount) * weight, 0, 1)
    out[..., :3] = _c._to_linear(srgb).astype(np.float32)
    return out


def vignette(canvas, amount=0.18, radius=0.95, softness=0.8):
    h, w = canvas.shape[:2]
    xs = (np.arange(w, dtype=np.float32)[None, :] / max(1, w - 1) - 0.5) * 2
    ys = (np.arange(h, dtype=np.float32)[:, None] / max(1, h - 1) - 0.5) * 2
    d = np.sqrt(xs ** 2 + ys ** 2) / max(1e-6, radius * 1.414)
    v = np.clip((d - (1 - softness)) / max(1e-6, softness), 0, 1) ** 1.6
    out = canvas.copy()
    out[..., :3] = np.clip(out[..., :3] * (1 - v[..., None] * amount), 0, 1)
    return out


def gradient_map(canvas, stops, space="oklab", mix=1.0, dither=True):
    """Recolour by luminance through a ramp. Two stops gives you a duotone."""
    lut_rgb, _lut_a = _r._ramp_lut(stops, space)
    lin = canvas[..., :3]
    lum = np.clip(0.2126 * lin[..., 0] + 0.7152 * lin[..., 1] + 0.0722 * lin[..., 2], 0, 1)
    n = lut_rgb.shape[0]
    if dither:
        lum = np.clip(lum + (_r._tile((canvas.shape[1], canvas.shape[0]), _r.BAYER) - 0.5) / n, 0, 1)
    mapped = lut_rgb[np.clip((lum * (n - 1)).astype(np.int32), 0, n - 1)]
    out = canvas.copy()
    out[..., :3] = np.clip(lin * (1 - mix) + mapped * mix, 0, 1)
    return out


def chromatic(canvas, px=1.2):
    """A whisper of channel separation. Over 2px it stops being a whisper."""
    if px <= 0:
        return canvas
    out = canvas.copy()
    k = int(round(px))
    out[..., 0] = np.roll(canvas[..., 0], k, axis=1)
    out[..., 2] = np.roll(canvas[..., 2], -k, axis=1)
    return out


def halftone(canvas, cell=6.0, angle=15.0, colour=None, background=None):
    """Amplitude-modulated dot screen. Prints, posters, risograph looks."""
    import math
    h, w = canvas.shape[:2]
    lin = canvas[..., :3]
    lum = np.clip(0.2126 * lin[..., 0] + 0.7152 * lin[..., 1] + 0.0722 * lin[..., 2], 0, 1)
    a = math.radians(angle)
    xs = np.arange(w, dtype=np.float32)[None, :]
    ys = np.arange(h, dtype=np.float32)[:, None]
    u = (xs * math.cos(a) - ys * math.sin(a)) / cell
    v = (xs * math.sin(a) + ys * math.cos(a)) / cell
    du = (u % 1.0) - 0.5
    dv = (v % 1.0) - 0.5
    dist = np.sqrt(du ** 2 + dv ** 2) / 0.7071
    ink = (dist > np.sqrt(np.clip(1.0 - lum, 0, 1))).astype(np.float32)
    fg = _c.parse(colour or "#101216")
    bg = _c.parse(background or "#ffffff")
    fgl = _c._to_linear(fg[:3]).astype(np.float32)
    bgl = _c._to_linear(bg[:3]).astype(np.float32)
    out = canvas.copy()
    out[..., :3] = ink[..., None] * bgl + (1 - ink[..., None]) * fgl
    return out
