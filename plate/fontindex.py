"""Find fonts on this machine by family and weight, once, then cache it.

Pillow wants a file path. Humans and scripts want "Inter, 800, italic".
"""
from __future__ import annotations

import json
import os
import sys

HOME = os.path.join(os.path.expanduser("~"), ".plate")
CACHE = os.path.join(HOME, "fonts.json")
WOFF2_CACHE = os.path.join(HOME, "woff2")
DIRS = [
    r"C:\Windows\Fonts",
    os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "Windows", "Fonts"),
    os.path.expanduser(r"~/Documents/github/ProtoJam/public/fonts"),
    "/usr/share/fonts", "/Library/Fonts", os.path.expanduser("~/.fonts"),
]
EXTS = (".ttf", ".otf", ".ttc", ".otc")
WOFF2_EXT = ".woff2"


def have_brotli() -> bool:
    """woff2 is brotli-compressed by definition, so without it those files
    cannot be opened at all - there is no fallback to write."""
    try:
        import brotli  # noqa: F401
        return True
    except ImportError:
        try:
            import brotlicffi  # noqa: F401
            return True
        except ImportError:
            return False


def woff2_to_ttf(path):
    """Decompress a .woff2 into a cached .ttf Pillow can open. Needs brotli."""
    os.makedirs(WOFF2_CACHE, exist_ok=True)
    import hashlib
    key = hashlib.sha1(os.path.abspath(path).encode("utf-8")).hexdigest()[:16]
    out = os.path.join(WOFF2_CACHE, f"{key}.ttf")
    if os.path.exists(out) and os.path.getmtime(out) >= os.path.getmtime(path):
        return out
    from fontTools.ttLib import TTFont
    tt = TTFont(path)
    tt.flavor = None
    tt.save(out)
    tt.close()
    return out

_STYLE_WEIGHT = {
    "thin": 100, "hairline": 100, "extralight": 200, "ultralight": 200, "light": 300,
    "book": 400, "regular": 400, "normal": 400, "medium": 500, "demibold": 600,
    "semibold": 600, "bold": 700, "extrabold": 800, "ultrabold": 800, "heavy": 900,
    "black": 900, "extrablack": 950,
}
_STYLE_KEYS = sorted(_STYLE_WEIGHT, key=len, reverse=True)


def _name(tt, ids):
    nm = tt.get("name")
    if nm is None:
        return None
    for i in ids:
        for plat in ((3, 1), (1, 0), (0, 3)):
            r = nm.getName(i, plat[0], plat[1])
            if r is None:
                r = nm.getName(i, plat[0], plat[1], 0x409)
            if r is not None:
                try:
                    return str(r.toUnicode()).strip()
                except Exception:
                    continue
    return None


def _scan_file(path):
    from fontTools.ttLib import TTFont, TTLibError
    out = []
    try:
        nfonts = 1
        if path.lower().endswith((".ttc", ".otc")):
            from fontTools.ttLib import TTCollection
            with TTCollection(path, lazy=True) as coll:
                nfonts = len(coll.fonts)
        for n in range(nfonts):
            try:
                tt = TTFont(path, fontNumber=n if nfonts > 1 else -1, lazy=True)
            except (TTLibError, Exception):
                continue
            try:
                family = _name(tt, (16, 1)) or os.path.splitext(os.path.basename(path))[0]
                style = (_name(tt, (17, 2)) or "Regular")
                os2 = tt.get("OS/2")
                weight = int(getattr(os2, "usWeightClass", 400) or 400)
                sl = style.lower().replace(" ", "").replace("-", "")
                # longest name first: "extrabold" contains "bold", "extralight"
                # contains "light", "semibold" contains "bold".
                for k in _STYLE_KEYS:
                    if k in sl:
                        weight = _STYLE_WEIGHT[k]
                        break
                italic = ("italic" in sl) or ("oblique" in sl) or bool(
                    getattr(tt.get("head"), "macStyle", 0) & 2)
                variable = "fvar" in tt
                out.append(dict(path=path, index=n if nfonts > 1 else 0, family=family,
                                style=style, weight=weight, italic=bool(italic),
                                variable=bool(variable)))
            finally:
                tt.close()
    except Exception:
        pass
    return out


def build(dirs=None, verbose=True) -> list:
    files, woff2 = [], []
    for d in (dirs or DIRS):
        if not d or not os.path.isdir(d):
            continue
        for root, _dirs, names in os.walk(d):
            for nm in names:
                low = nm.lower()
                if low.endswith(EXTS):
                    files.append(os.path.join(root, nm))
                elif low.endswith(WOFF2_EXT):
                    woff2.append(os.path.join(root, nm))
    if woff2:
        if have_brotli():
            for w in woff2:
                try:
                    files.append(woff2_to_ttf(w))
                except Exception:
                    pass
        elif verbose:
            print(f"  {len(woff2)} .woff2 faces skipped: `pip install brotli` to use them",
                  flush=True)
    recs = []
    for i, f in enumerate(files):
        recs.extend(_scan_file(f))
        if verbose and i % 250 == 0:
            print(f"  {i}/{len(files)}", flush=True)
    os.makedirs(os.path.dirname(CACHE), exist_ok=True)
    with open(CACHE, "w", encoding="utf-8") as fh:
        json.dump(recs, fh)
    if verbose:
        fams = len({r["family"] for r in recs})
        print(f"indexed {len(recs)} faces in {fams} families -> {CACHE}", flush=True)
        if woff2 and not have_brotli():
            print(f"  ({len(woff2)} woff2 faces are still locked; `pip install brotli` unlocks them)",
                  flush=True)
    return recs


INSTANCE_CACHE = os.path.join(HOME, "instances")


def static_instance(path, weight=400, index=0, axes=None):
    """Pin a variable font to one weight and return a static .ttf.

    Pillow renders a variable font at its default instance, which means a
    family that ships as one variable file is stuck at Regular - no bold
    headline, ever. fontTools can cut a static instance at any point on the
    axis, so this does that once and caches it.
    """
    from fontTools.ttLib import TTFont
    probe = TTFont(path, fontNumber=index if index else -1, lazy=True)
    has_fvar = "fvar" in probe
    if not has_fvar:
        probe.close()
        return path
    avail = {a.axisTag: (a.minValue, a.defaultValue, a.maxValue) for a in probe["fvar"].axes}
    probe.close()
    loc = dict(axes or {})
    if "wght" in avail:
        lo, _d, hi = avail["wght"]
        loc["wght"] = max(lo, min(hi, float(weight)))
    if not loc:
        return path

    import hashlib
    key = hashlib.sha1(
        (os.path.abspath(path) + repr(sorted(loc.items()))).encode("utf-8")).hexdigest()[:16]
    os.makedirs(INSTANCE_CACHE, exist_ok=True)
    out = os.path.join(INSTANCE_CACHE, f"{key}.ttf")
    if os.path.exists(out) and os.path.getmtime(out) >= os.path.getmtime(path):
        return out
    try:
        from fontTools.varLib import instancer
        tt = TTFont(path, fontNumber=index if index else -1)
        inst = instancer.instantiateVariableFont(tt, loc, inplace=False, updateFontNames=False)
        inst.save(out)
        inst.close()
        tt.close()
        return out
    except Exception:
        return path


_cache = None


def all_faces(rebuild=False) -> list:
    global _cache
    if _cache is not None and not rebuild:
        return _cache
    if os.path.exists(CACHE) and not rebuild:
        try:
            with open(CACHE, encoding="utf-8") as fh:
                _cache = json.load(fh)
                return _cache
        except Exception:
            pass
    _cache = build(verbose=False)
    return _cache


def families(query="") -> list:
    q = query.lower()
    return sorted({r["family"] for r in all_faces() if q in r["family"].lower()})


def find(family, weight=400, italic=False, prefer=None) -> dict:
    """Closest face to the request. Never raises: falls back to a sane default."""
    faces = all_faces()
    fl = family.lower().strip()
    # Gather exact-family and substring matches together: the static faces of a
    # family are often named "Inter 18pt" while the variable file is "Inter",
    # so an exact-only match would hand back a variable file stuck at weight 400.
    seen = set()
    exact = []
    for r in faces:
        name = r["family"].lower()
        if name == fl or fl in name:
            k = (r["path"], r["index"])
            if k not in seen:
                seen.add(k)
                exact.append(r)
    if not exact:
        for fb in (prefer or ["Inter", "Segoe UI", "Arial", "DejaVu Sans", "Helvetica"]):
            exact = [r for r in faces if r["family"].lower() == fb.lower()]
            if exact:
                break
    if not exact:
        exact = faces[:1]
    if not exact:
        raise RuntimeError("no fonts found on this machine; run plate.fontindex.build()")
    # prefer static faces over variable ones: Pillow cannot set a variable axis
    # without extra work, so a variable file renders at its default weight.
    def score(r):
        return (abs(r["weight"] - weight),
                0 if r["italic"] == bool(italic) else 1,
                1 if r["variable"] else 0,          # Pillow renders a variable file at its default
                0 if r["family"].lower() == fl else 1,
                len(r["family"]), len(r["style"]))
    return sorted(exact, key=score)[0]


if __name__ == "__main__":
    build(verbose="-q" not in sys.argv)
