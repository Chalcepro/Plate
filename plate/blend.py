"""Blend modes over linear-light RGB, following the PDF/CSS compositing spec.

Pillow has no blend modes. These are the ones that actually get used in design
work; the separable ones are per-channel, the four non-separable ones move hue,
saturation, colour or luminosity across while keeping the rest.
"""
from __future__ import annotations

import numpy as np

__all__ = ["apply", "MODES"]


def _lum(c):
    return 0.3 * c[..., 0] + 0.59 * c[..., 1] + 0.11 * c[..., 2]


def _clip_colour(c):
    """Keep a colour in gamut while preserving its luminosity (spec ClipColor)."""
    L = _lum(c)[..., None]
    n = c.min(axis=-1)[..., None]
    x = c.max(axis=-1)[..., None]
    out = c
    lo = n < 0
    with np.errstate(divide="ignore", invalid="ignore"):
        a = np.where(np.abs(L - n) < 1e-9, 0.0, (L - n))
        out = np.where(lo, L + np.nan_to_num((c - L) * L / np.where(a == 0, 1, a)), out)
        b = np.where(np.abs(x - L) < 1e-9, 1.0, (x - L))
        hi = x > 1
        out = np.where(hi, L + np.nan_to_num((out - L) * (1 - L) / np.where(b == 0, 1, b)), out)
    return np.clip(out, 0, 1)


def _set_lum(c, L):
    return _clip_colour(c + (L[..., None] - _lum(c)[..., None]))


def _sat(c):
    return c.max(axis=-1) - c.min(axis=-1)


def _set_sat(c, s):
    mn = c.min(axis=-1)[..., None]
    mx = c.max(axis=-1)[..., None]
    rng = mx - mn
    out = np.where(rng > 1e-9, (c - mn) * (s[..., None] / np.where(rng == 0, 1, rng)), 0.0)
    return out


def _soft_light(b, s):
    d = np.where(b <= 0.25, ((16 * b - 12) * b + 4) * b, np.sqrt(np.clip(b, 0, None)))
    return np.where(s <= 0.5,
                    b - (1 - 2 * s) * b * (1 - b),
                    b + (2 * s - 1) * (d - b))


MODES = {
    "normal":      lambda b, s: s,
    "multiply":    lambda b, s: b * s,
    "screen":      lambda b, s: b + s - b * s,
    "overlay":     lambda b, s: np.where(b <= 0.5, 2 * b * s, 1 - 2 * (1 - b) * (1 - s)),
    "darken":      lambda b, s: np.minimum(b, s),
    "lighten":     lambda b, s: np.maximum(b, s),
    "color_dodge": lambda b, s: np.where(s >= 1, 1.0, np.minimum(1.0, b / np.maximum(1e-6, 1 - s))),
    "color_burn":  lambda b, s: np.where(s <= 0, 0.0, 1 - np.minimum(1.0, (1 - b) / np.maximum(1e-6, s))),
    "hard_light":  lambda b, s: np.where(s <= 0.5, 2 * s * b, 1 - 2 * (1 - s) * (1 - b)),
    "soft_light":  _soft_light,
    "difference":  lambda b, s: np.abs(b - s),
    "exclusion":   lambda b, s: b + s - 2 * b * s,
    "linear_burn": lambda b, s: np.clip(b + s - 1, 0, 1),
    "linear_dodge":lambda b, s: np.clip(b + s, 0, 1),
    "vivid_light": lambda b, s: np.where(
        s <= 0.5,
        np.where(s <= 0, 0.0, 1 - np.minimum(1, (1 - b) / np.maximum(1e-6, 2 * s))),
        np.where(s >= 1, 1.0, np.minimum(1, b / np.maximum(1e-6, 2 * (1 - s))))),
}

_NONSEP = {
    "hue":        lambda b, s: _set_lum(_set_sat(s, _sat(b)), _lum(b)),
    "saturation": lambda b, s: _set_lum(_set_sat(b, _sat(s)), _lum(b)),
    "color":      lambda b, s: _set_lum(s, _lum(b)),
    "luminosity": lambda b, s: _set_lum(b, _lum(s)),
}


def apply(backdrop, source, mode="normal"):
    """Blend source over backdrop, both (H, W, 3) linear float arrays."""
    if mode in (None, "normal"):
        return source
    if mode in _NONSEP:
        return _NONSEP[mode](backdrop, source)
    fn = MODES.get(mode)
    if fn is None:
        raise ValueError(f"unknown blend mode {mode!r}; have {sorted(set(MODES) | set(_NONSEP))}")
    return np.clip(fn(backdrop, source), 0, 1)
