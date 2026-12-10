"""Colour, done perceptually.

Everything that mixes, ramps or lightens goes through OKLab/OKLCH, never sRGB.
sRGB interpolation is the single biggest reason amateur gradients turn grey or
muddy in the middle; OKLab interpolation is why pro ones do not.
"""
from __future__ import annotations

import math
import re

import numpy as np

__all__ = [
    "parse", "hexs", "to_oklch", "from_oklch", "mix", "ramp", "lighten", "darken",
    "saturate", "desaturate", "rotate_hue", "with_l", "with_c", "fit_gamut",
    "luminance", "contrast", "lc", "best_on", "tonal", "harmony", "is_flat_safe",
]

# --- transfer functions ------------------------------------------------------

def _to_linear(c):
    c = np.asarray(c, dtype=float)
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def _to_srgb(c):
    c = np.asarray(c, dtype=float)
    return np.where(c <= 0.0031308, c * 12.92, 1.055 * np.clip(c, 0, None) ** (1 / 2.4) - 0.055)


# --- OKLab -------------------------------------------------------------------

_M1 = np.array([
    [0.4122214708, 0.5363325363, 0.0514459929],
    [0.2119034982, 0.6806995451, 0.1073969566],
    [0.0883024619, 0.2817188376, 0.6299787005],
])
_M2 = np.array([
    [0.2104542553, 0.7936177850, -0.0040720468],
    [1.9779984951, -2.4285922050, 0.4505937099],
    [0.0259040371, 0.7827717662, -0.8086757660],
])
_M1i = np.linalg.inv(_M1)
_M2i = np.linalg.inv(_M2)


def linear_to_oklab(rgb):
    lms = np.tensordot(np.asarray(rgb, dtype=float), _M1.T, axes=1)
    return np.tensordot(np.cbrt(lms), _M2.T, axes=1)


def oklab_to_linear(lab):
    lms = np.tensordot(np.asarray(lab, dtype=float), _M2i.T, axes=1)
    return np.tensordot(lms ** 3, _M1i.T, axes=1)


def srgb_to_oklab(rgb):
    return linear_to_oklab(_to_linear(rgb))


def oklab_to_srgb(lab):
    return _to_srgb(oklab_to_linear(lab))


# --- parsing -----------------------------------------------------------------

_NAMED = {
    "black": "#000000", "white": "#ffffff", "transparent": "#00000000",
    "red": "#ff0000", "green": "#008000", "blue": "#0000ff", "grey": "#808080",
    "gray": "#808080", "cream": "#f5efe6", "ink": "#101216",
}
_OKLCH_RE = re.compile(
    r"oklch\(\s*([\d.]+%?)\s+([\d.]+)\s+([-\d.]+)\s*(?:/\s*([\d.]+%?)\s*)?\)", re.I)


def parse(c) -> tuple:
    """Anything a human or a script might write -> (r, g, b, a) floats 0..1 in sRGB."""
    if c is None:
        return (0.0, 0.0, 0.0, 0.0)
    if isinstance(c, (tuple, list, np.ndarray)):
        v = [float(x) for x in c]
        # A value sampled back out of a render can be 1.0000012 rather than 1.0.
        # Testing "> 1.0" to decide between 0..1 and 0..255 therefore turned
        # white into near-black. Allow a tolerance, then clamp.
        eps = 1e-3
        is_bytes = max(v) > 1.0 + eps
        if len(v) == 3:
            v.append(255.0 if is_bytes else 1.0)
        if is_bytes:
            v = [x / 255.0 for x in v]
        return tuple(min(1.0, max(0.0, x)) for x in v[:4])
    s = str(c).strip().lower()
    s = _NAMED.get(s, s)
    m = _OKLCH_RE.match(s)
    if m:
        L = float(m.group(1).rstrip("%")) / (100.0 if "%" in m.group(1) else 1.0)
        C, h = float(m.group(2)), float(m.group(3))
        a = m.group(4)
        alpha = 1.0 if a is None else float(a.rstrip("%")) / (100.0 if "%" in a else 1.0)
        r, g, b = from_oklch(L, C, h)
        return (r, g, b, alpha)
    s = s.lstrip("#")
    if len(s) in (3, 4):
        s = "".join(ch * 2 for ch in s)
    if len(s) == 6:
        s += "ff"
    if len(s) != 8:
        raise ValueError(f"cannot parse colour {c!r}")
    return tuple(int(s[i:i + 2], 16) / 255.0 for i in (0, 2, 4, 6))


def hexs(c, alpha=False) -> str:
    r, g, b, a = parse(c)
    out = "#%02x%02x%02x" % tuple(int(round(x * 255)) for x in (r, g, b))
    if alpha and a < 1.0:
        out += "%02x" % int(round(a * 255))
    return out


# --- OKLCH -------------------------------------------------------------------

def to_oklch(c) -> tuple:
    r, g, b, _ = parse(c)
    L, A, B = srgb_to_oklab([r, g, b])
    C = math.hypot(A, B)
    h = math.degrees(math.atan2(B, A)) % 360.0
    return (float(L), float(C), float(h))


def from_oklch(L, C, h, fit=True) -> tuple:
    rad = math.radians(h)
    lab = [L, C * math.cos(rad), C * math.sin(rad)]
    rgb = oklab_to_srgb(lab)
    if fit and (rgb.min() < -0.001 or rgb.max() > 1.001):
        return fit_gamut(L, C, h)
    return tuple(float(min(1.0, max(0.0, x))) for x in rgb)


def fit_gamut(L, C, h) -> tuple:
    """Reduce chroma until the colour is displayable. Keeps hue and lightness,
    which is what you want; clipping RGB instead shifts the hue."""
    lo, hi = 0.0, C
    for _ in range(24):
        mid = (lo + hi) / 2
        rgb = oklab_to_srgb([L, mid * math.cos(math.radians(h)), mid * math.sin(math.radians(h))])
        if rgb.min() >= -0.0005 and rgb.max() <= 1.0005:
            lo = mid
        else:
            hi = mid
    rgb = oklab_to_srgb([L, lo * math.cos(math.radians(h)), lo * math.sin(math.radians(h))])
    return tuple(float(min(1.0, max(0.0, x))) for x in rgb)


# --- operations --------------------------------------------------------------

def mix(a, b, t: float, space: str = "oklab") -> tuple:
    ra, ga, ba, aa = parse(a)
    rb, gb, bb, ab = parse(b)
    t = float(min(1.0, max(0.0, t)))
    alpha = aa + (ab - aa) * t
    if space == "srgb":
        return (ra + (rb - ra) * t, ga + (gb - ga) * t, ba + (bb - ba) * t, alpha)
    if space == "linear":
        la, lb = _to_linear([ra, ga, ba]), _to_linear([rb, gb, bb])
        out = _to_srgb(la + (lb - la) * t)
        return (*(float(x) for x in np.clip(out, 0, 1)), alpha)
    if space == "oklch":
        La, Ca, ha = to_oklch(a)
        Lb, Cb, hb = to_oklch(b)
        dh = ((hb - ha + 180.0) % 360.0) - 180.0   # short way round
        r, g, bl = from_oklch(La + (Lb - La) * t, Ca + (Cb - Ca) * t, ha + dh * t)
        return (r, g, bl, alpha)
    la, lb = srgb_to_oklab([ra, ga, ba]), srgb_to_oklab([rb, gb, bb])
    out = oklab_to_srgb(la + (lb - la) * t)
    return (*(float(x) for x in np.clip(out, 0, 1)), alpha)


def ramp(stops, n: int = 256, space: str = "oklab", ease=None) -> list:
    """A gradient ramp of n colours. stops: [c, c, ...] or [(pos, c), ...]."""
    if not stops:
        raise ValueError("ramp needs at least one stop")
    norm = []
    if isinstance(stops[0], (tuple, list)) and len(stops[0]) == 2 and not isinstance(stops[0][1], (int, float)):
        norm = [(float(p), c) for p, c in stops]
    else:
        k = max(1, len(stops) - 1)
        norm = [(i / k, c) for i, c in enumerate(stops)]
    norm.sort(key=lambda s: s[0])
    if len(norm) == 1:
        return [parse(norm[0][1])] * n
    out = []
    for i in range(n):
        t = i / max(1, n - 1)
        if ease:
            t = ease(t)
        if t <= norm[0][0]:
            out.append(parse(norm[0][1])); continue
        if t >= norm[-1][0]:
            out.append(parse(norm[-1][1])); continue
        for (p0, c0), (p1, c1) in zip(norm, norm[1:]):
            if p0 <= t <= p1:
                lt = 0.0 if p1 == p0 else (t - p0) / (p1 - p0)
                out.append(mix(c0, c1, lt, space))
                break
    return out


def _adj(c, dL=0.0, dC=0.0, dh=0.0, setL=None, setC=None):
    L, C, h = to_oklch(c)
    a = parse(c)[3]
    L = setL if setL is not None else L + dL
    C = setC if setC is not None else C + dC
    r, g, b = from_oklch(min(1.0, max(0.0, L)), max(0.0, C), (h + dh) % 360.0)
    return (r, g, b, a)


def lighten(c, amount=0.08):   return _adj(c, dL=+abs(amount))
def darken(c, amount=0.08):    return _adj(c, dL=-abs(amount))
def saturate(c, amount=0.04):  return _adj(c, dC=+abs(amount))
def desaturate(c, amount=0.04):return _adj(c, dC=-abs(amount))
def rotate_hue(c, degrees):    return _adj(c, dh=degrees)
def with_l(c, L):              return _adj(c, setL=L)
def with_c(c, C):              return _adj(c, setC=C)


# --- contrast ----------------------------------------------------------------

def luminance(c) -> float:
    r, g, b, _ = parse(c)
    lin = _to_linear([r, g, b])
    return float(0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2])


def contrast(a, b) -> float:
    """WCAG 2.1 contrast ratio, 1..21."""
    la, lb = luminance(a), luminance(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


def lc(text, bg) -> float:
    """A readable-contrast number in the spirit of APCA: signed, 0..106ish.
    Not the certified algorithm - a usable approximation that, unlike WCAG,
    does not call light-grey-on-white acceptable."""
    yt, yb = luminance(text), luminance(bg)
    yt, yb = max(yt, 0.0), max(yb, 0.0)
    if yb > yt:   # dark text on light background
        return 1.14 * 100 * (yb ** 0.56 - yt ** 0.57)
    return 1.14 * 100 * (yb ** 0.65 - yt ** 0.62)


def best_on(bg, candidates=("#ffffff", "#000000")) -> tuple:
    return max((parse(c) for c in candidates), key=lambda c: abs(lc(c, bg)))


# --- palettes ----------------------------------------------------------------

_TONE_STEPS = [0.985, 0.962, 0.925, 0.872, 0.806, 0.728, 0.642, 0.552, 0.462, 0.374, 0.286, 0.198]


def tonal(seed, steps=None, chroma_curve=True) -> list:
    """A 12-step tonal ramp at even *perceptual* lightness, like a real design
    system - not `lighten()` called repeatedly, which drifts in hue and chroma."""
    L0, C0, h = to_oklch(seed)
    out = []
    for L in (steps or _TONE_STEPS):
        # chroma has to fall away at both ends or the pale and dark steps go neon
        k = 1.0 - abs(L - 0.62) / 0.62 if chroma_curve else 1.0
        out.append(from_oklch(L, max(0.0, C0 * (0.35 + 0.65 * max(0.0, k))), h))
    return out


def harmony(seed, scheme="analogous", n=3) -> list:
    L, C, h = to_oklch(seed)
    if scheme == "mono":
        return [from_oklch(min(0.95, L + i * 0.11), C * (1 - i * 0.12), h) for i in range(n)]
    if scheme == "complement":
        return [from_oklch(L, C, h), from_oklch(min(0.95, L + 0.06), C * 0.92, (h + 180) % 360)][:max(2, n)]
    if scheme == "triad":
        return [from_oklch(L, C, (h + i * 120) % 360) for i in range(3)][:n]
    if scheme == "split":
        return [from_oklch(L, C, (h + d) % 360) for d in (0, 150, 210)][:n]
    spread = 28.0
    return [from_oklch(L, C, (h + (i - (n - 1) / 2) * spread) % 360) for i in range(n)]


def is_flat_safe(c) -> bool:
    """True if a colour is safe for flat-colour work.

    What makes flat work look unfinished is not vividness, it is a colour
    nobody chose: a channel left at FF with another left at 00. That catches
    every corner of the sRGB cube - #ff0000, #00ff00, #ffff00 and the rest -
    plus pure black and pure white, and it leaves considered brand colours
    alone. Briz red #E72E08 is 0.965 sRGB saturation and perfectly fine; an
    earlier saturation threshold here wrongly condemned it, and a
    distance-from-pure-red test condemned it too, because a good brand red
    really is near red. Asking "did someone type FF and 00" separates the two.
    """
    r, g, b, _ = parse(c)
    if min(r, g, b) >= 0.995:
        return False                      # pure white
    if max(r, g, b) <= 0.02:
        return False                      # pure black
    return not (max(r, g, b) >= 0.98 and min(r, g, b) <= 0.02)
