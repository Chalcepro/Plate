"""The pixel layer: paints, gradients, compositing, output.

Three choices here that matter more than they sound:

* compositing happens in **linear light**, so a shape's antialiased edge against
  a dark background does not go pale, and blurs do not darken.
* gradients are evaluated through a 256-entry perceptual LUT with **ordered
  dither** on the lookup. Banding in a large gradient is the single most common
  giveaway of a quickly-made graphic, and dithering removes it for free.
* the final 8-bit conversion dithers too, for the same reason.
"""
from __future__ import annotations

import math

import numpy as np
from PIL import Image

from . import blend as _blend
from . import color as _c

__all__ = ["new", "solid", "linear_gradient", "radial_gradient", "conic_gradient",
           "from_image", "composite", "to_pil", "from_pil", "mask_array", "BAYER"]

# 8x8 ordered dither, values in [0, 1)
BAYER = np.array([
    [0, 32, 8, 40, 2, 34, 10, 42], [48, 16, 56, 24, 50, 18, 58, 26],
    [12, 44, 4, 36, 14, 46, 6, 38], [60, 28, 52, 20, 62, 30, 54, 22],
    [3, 35, 11, 43, 1, 33, 9, 41], [51, 19, 59, 27, 49, 17, 57, 25],
    [15, 47, 7, 39, 13, 45, 5, 37], [63, 31, 55, 23, 61, 29, 53, 21],
], dtype=np.float32) / 64.0


def _tile(size, m):
    w, h = size
    return np.tile(m, (h // m.shape[0] + 1, w // m.shape[1] + 1))[:h, :w]


def new(size, rgba=(0, 0, 0, 0)):
    """A linear-light RGBA float32 canvas, straight (non-premultiplied) alpha."""
    w, h = int(size[0]), int(size[1])
    r, g, b, a = _c.parse(rgba)
    out = np.zeros((h, w, 4), dtype=np.float32)
    out[..., :3] = _c._to_linear([r, g, b]).astype(np.float32)
    out[..., 3] = a
    return out


def solid(size, colour):
    return new(size, colour)


def _ramp_lut(stops, space="oklab", n=256):
    cols = _c.ramp(stops, n, space)
    arr = np.array([[c[0], c[1], c[2]] for c in cols], dtype=np.float32)
    alpha = np.array([c[3] for c in cols], dtype=np.float32)
    return _c._to_linear(arr).astype(np.float32), alpha


def _sample(lut_rgb, lut_a, t, dither=True):
    n = lut_rgb.shape[0]
    t = np.clip(t, 0.0, 1.0)
    if dither:
        t = t + (_tile((t.shape[1], t.shape[0]), BAYER) - 0.5) / n
        t = np.clip(t, 0.0, 1.0)
    idx = np.clip((t * (n - 1)).astype(np.int32), 0, n - 1)
    out = np.empty(t.shape + (4,), dtype=np.float32)
    out[..., :3] = lut_rgb[idx]
    out[..., 3] = lut_a[idx]
    return out


def linear_gradient(size, stops, angle=90.0, space="oklab", dither=True):
    """angle in degrees: 0 = left-to-right, 90 = top-to-bottom."""
    w, h = int(size[0]), int(size[1])
    xs = np.linspace(0, 1, w, dtype=np.float32)[None, :]
    ys = np.linspace(0, 1, h, dtype=np.float32)[:, None]
    a = math.radians(angle)
    t = xs * math.cos(a) + ys * math.sin(a)
    lo, hi = t.min(), t.max()
    t = (t - lo) / (hi - lo if hi > lo else 1.0)
    t = np.broadcast_to(t, (h, w)).astype(np.float32)
    return _sample(*_ramp_lut(stops, space), t, dither)


def radial_gradient(size, stops, center=(0.5, 0.5), radius=0.75, space="oklab",
                    dither=True, aspect=True):
    w, h = int(size[0]), int(size[1])
    cx, cy = center
    xs = (np.arange(w, dtype=np.float32)[None, :] / max(1, w - 1)) - cx
    ys = (np.arange(h, dtype=np.float32)[:, None] / max(1, h - 1)) - cy
    if aspect:
        if w >= h:
            ys = ys * (h / w)
        else:
            xs = xs * (w / h)
    t = np.sqrt(xs ** 2 + ys ** 2) / max(1e-6, radius)
    return _sample(*_ramp_lut(stops, space), np.clip(t, 0, 1), dither)


def conic_gradient(size, stops, center=(0.5, 0.5), start=0.0, space="oklab", dither=True):
    w, h = int(size[0]), int(size[1])
    cx, cy = center
    xs = (np.arange(w, dtype=np.float32)[None, :] / max(1, w - 1)) - cx
    ys = (np.arange(h, dtype=np.float32)[:, None] / max(1, h - 1)) - cy
    ang = (np.degrees(np.arctan2(ys, xs)) - start) % 360.0
    return _sample(*_ramp_lut(stops, space), (ang / 360.0).astype(np.float32), dither)


def from_pil(img, size=None, fit="cover"):
    """A PIL image as a linear canvas, optionally resized to fill a box."""
    im = img.convert("RGBA")
    if size:
        tw, th = int(size[0]), int(size[1])
        sw, sh = im.size
        if fit == "cover":
            s = max(tw / sw, th / sh)
        elif fit == "contain":
            s = min(tw / sw, th / sh)
        else:
            s = None
        if s:
            im = im.resize((max(1, int(round(sw * s))), max(1, int(round(sh * s)))),
                           Image.Resampling.LANCZOS)
            ox, oy = (im.size[0] - tw) // 2, (im.size[1] - th) // 2
            im = im.crop((ox, oy, ox + tw, oy + th))
        else:
            im = im.resize((tw, th), Image.Resampling.LANCZOS)
    arr = np.asarray(im, dtype=np.float32) / 255.0
    out = np.empty(arr.shape, dtype=np.float32)
    out[..., :3] = _c._to_linear(arr[..., :3]).astype(np.float32)
    out[..., 3] = arr[..., 3]
    return out


def from_image(path, size=None, fit="cover"):
    with Image.open(path) as im:
        return from_pil(im, size, fit)


def mask_array(mask):
    """PIL 'L' mask -> float array 0..1."""
    if isinstance(mask, np.ndarray):
        return np.clip(mask.astype(np.float32), 0, 1) if mask.dtype != np.uint8 \
            else mask.astype(np.float32) / 255.0
    return np.asarray(mask.convert("L"), dtype=np.float32) / 255.0


def composite(dst, src, mode="normal", opacity=1.0, mask=None):
    """Source-over with a blend mode, in linear light. Returns a new array."""
    if src.shape[:2] != dst.shape[:2]:
        raise ValueError(f"size mismatch: dst {dst.shape[:2]} vs src {src.shape[:2]}")
    sa = src[..., 3] * float(opacity)
    if mask is not None:
        sa = sa * mask_array(mask)
    sa = np.clip(sa, 0, 1)[..., None]
    da = dst[..., 3:4]
    blended = _blend.apply(dst[..., :3], src[..., :3], mode)
    # where the backdrop is transparent the blend has nothing to act on
    src_rgb = blended * da + src[..., :3] * (1 - da)
    out_a = sa + da * (1 - sa)
    safe = np.where(out_a > 1e-6, out_a, 1.0)
    out_rgb = (src_rgb * sa + dst[..., :3] * da * (1 - sa)) / safe
    out = np.empty_like(dst)
    out[..., :3] = np.clip(out_rgb, 0, 1)
    out[..., 3] = out_a[..., 0]
    return out


def to_pil(canvas, dither=True, background=None):
    """Linear canvas -> 8-bit sRGB PIL image."""
    c = canvas
    if background is not None:
        bg = new((c.shape[1], c.shape[0]), background)
        c = composite(bg, c)
    rgb = _c._to_srgb(np.clip(c[..., :3], 0, 1))
    rgb = np.asarray(rgb, dtype=np.float32) * 255.0
    if dither:
        rgb = rgb + (_tile((c.shape[1], c.shape[0]), BAYER)[..., None] - 0.5)
    arr = np.empty(c.shape, dtype=np.uint8)
    arr[..., :3] = np.clip(np.round(rgb), 0, 255).astype(np.uint8)
    arr[..., 3] = np.clip(np.round(c[..., 3] * 255), 0, 255).astype(np.uint8)
    return Image.fromarray(arr, "RGBA")


def composite_at(dst, src, x, y, mode="normal", opacity=1.0, mask=None):
    """Composite a smaller canvas into a larger one at (x, y), clipped.

    Layers render into their own bounding box rather than a full-size canvas:
    at 1080x1350 a full-canvas float layer is 23 MB, so twenty of them would be
    half a gigabyte. This keeps a poster inside a few tens of megabytes.
    """
    H, W = dst.shape[:2]
    h, w = src.shape[:2]
    x, y = int(round(x)), int(round(y))
    dx0, dy0 = max(0, x), max(0, y)
    dx1, dy1 = min(W, x + w), min(H, y + h)
    if dx0 >= dx1 or dy0 >= dy1:
        return dst
    sx0, sy0 = dx0 - x, dy0 - y
    sub_src = src[sy0:sy0 + (dy1 - dy0), sx0:sx0 + (dx1 - dx0)]
    sub_mask = None
    if mask is not None:
        ma = mask_array(mask)
        sub_mask = ma[sy0:sy0 + (dy1 - dy0), sx0:sx0 + (dx1 - dx0)]
    out = dst.copy()
    out[dy0:dy1, dx0:dx1] = composite(dst[dy0:dy1, dx0:dx1], sub_src, mode, opacity, sub_mask)
    return out
