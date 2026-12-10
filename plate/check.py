"""The oracle: measure the rendered page and report what is actually wrong.

An agent cannot see. It can, however, be told that the caption it just placed
sits at Lc 22 against its background, that the headline is 3px off the grid,
and that the page is now using nine different colours. These are the mistakes
that make work look amateur, and all of them are measurable.

Everything here is measured on the real render, not on the intent.
"""
from __future__ import annotations

import numpy as np
from PIL import ImageChops

from . import color as _c
from . import raster as _r
from .layer import Group

__all__ = ["check"]

MIN_BODY_PX = 11.0
MIN_LC_BODY = 60.0      # roughly WCAG AA for body text
MIN_LC_LARGE = 45.0
MAX_FAMILIES = 2
MAX_SIZES = 5
MAX_FILLS = 6


def _finding(level, code, msg, layer=None):
    return dict(level=level, code=code, message=msg, layer=layer)


def check(doc, verbose=True, scale=1.0):
    f = []
    sysm = doc.sys
    unit = sysm.space_unit
    layers = doc.all_layers()
    # Thresholds live on the system, because "correct" differs by brief: a
    # centred brand wants balance held hard, an editorial layout is
    # deliberately asymmetric. The module constants are only the defaults.
    R = dict(max_families=MAX_FAMILIES, max_sizes=MAX_SIZES, max_fills=MAX_FILLS,
             min_body_px=MIN_BODY_PX, min_lc_body=MIN_LC_BODY, min_lc_large=MIN_LC_LARGE,
             deadband_fraction=0.16, balance_tolerance=0.14, balance_level="info")
    R.update(getattr(sysm, "rules", None) or {})

    # one render, used for every pixel-level test
    canvas = doc.render(scale=scale, finish=False)
    srgb = np.asarray(_r.to_pil(canvas, dither=False).convert("RGB"), dtype=np.float32) / 255.0

    # --- contrast, measured against what is really behind the glyphs --------
    for L in layers:
        if L.kind != "text" or not L.visible:
            continue
        try:
            mask, w, h, mdx, mdy = L._mask_and_size(sysm, scale)
        except Exception:
            continue
        ox = int(round(L.x * scale - 0 + mdx))
        oy = int(round(L.y * scale + mdy))
        H, W = srgb.shape[:2]
        x0, y0 = max(0, ox), max(0, oy)
        x1, y1 = min(W, ox + mask.size[0]), min(H, oy + mask.size[1])
        if x0 >= x1 or y0 >= y1:
            f.append(_finding("warn", "offcanvas", f"text {L.name!r} renders outside the canvas", L.name))
            continue
        sub = srgb[y0:y1, x0:x1]
        m = np.asarray(mask.crop((x0 - ox, y0 - oy, x1 - ox, y1 - oy)), dtype=np.float32) / 255.0
        # Sample an annulus clear of the glyphs, sized relative to the type.
        # A fixed-pixel ring is contaminated by the text's own antialiasing at
        # small sizes - which flatters exactly the text that needs catching -
        # so the radii scale with the rendered cap height.
        from . import effects as _fx
        size_px = float(L.meta.get("fitted",
                                   sysm.size(L.size) if isinstance(L.size, str) else L.size))
        inner = max(2, int(round(0.11 * size_px * scale)))
        outer = inner + max(3, int(round(0.22 * size_px * scale)))
        ring_img = ImageChops.subtract(_fx.dilate(mask, outer), _fx.dilate(mask, inner))
        ring = np.asarray(ring_img.crop((x0 - ox, y0 - oy, x1 - ox, y1 - oy)),
                          dtype=np.float32) / 255.0
        if ring.sum() < 4 or m.sum() < 4:
            continue
        bg = (sub * ring[..., None]).sum(axis=(0, 1)) / max(1e-6, ring.sum())
        fg = _c.parse(sysm.colour(L.fill) if isinstance(L.fill, str) else "#000")
        lc = abs(_c.lc(fg[:3], tuple(bg)))
        need = R["min_lc_large"] if size_px >= 28 else R["min_lc_body"]
        if lc < need:
            f.append(_finding(
                "fail" if lc < need - 15 else "warn", "contrast",
                f"text {L.name!r} is Lc {lc:.0f} on its background "
                f"({_c.hexs(fg)} on {_c.hexs(tuple(bg))}); wants {need:.0f}+ at {size_px:.0f}px",
                L.name))

    # --- the grid -----------------------------------------------------------
    # Column edges are legitimate positions even when they are not multiples of
    # the spacing unit: a 12-column grid almost never lands on an 8px step.
    gr = sysm.grid
    edges = set()
    for i in range(gr.columns + 1):
        edges.add(round(gr.col(i), 1))
        for n in range(1, gr.columns + 1):
            edges.add(round(gr.col(i) + gr.span(n), 1))
    off = []
    for L in layers:
        if isinstance(L, Group) or not L.visible:
            continue
        for label, v in (("x", L.x), ("y", L.y)):
            if v == 0:
                continue
            on_unit = abs(v / unit - round(v / unit)) * unit <= 1.0
            on_col = any(abs(v - e) <= 1.0 for e in edges)
            if not on_unit and not on_col:
                off.append(f"{L.name}.{label}={v:.1f}")
    if off:
        f.append(_finding("warn", "offgrid",
                          f"{len(off)} position(s) off the {unit:g}px grid: " + ", ".join(off[:6])
                          + (" ..." if len(off) > 6 else "")
                          + "  - doc.snap() rounds them"))

    # --- margins ------------------------------------------------------------
    m = sysm.grid.margin
    for L in layers:
        if isinstance(L, Group) or not L.visible or L.kind == "paint":
            continue
        vx0, _vy0, vx1, _vy1 = L.visual_box
        if vx0 <= 0.5 and vx1 >= doc.width - 0.5:
            continue                                  # full bleed is deliberate
        # optical margin alignment deliberately hangs a leading A, T, V or
        # quote mark a little past the margin; that is the correct result, so
        # allow the overhang the typesetter is permitted.
        # snap() may legitimately move a layer by up to half the spacing unit,
        # so the grid cannot be allowed to convict itself of a margin breach.
        slack = max(1.0, unit / 2)
        if L.kind == "text" and L._layout is not None:
            slack = max(1.0, 0.07 * L._layout["size"])
        if 0 < vx0 < m - slack or 0 < doc.width - vx1 < m - slack:
            f.append(_finding("warn", "margin",
                              f"{L.name!r} sits inside the {m:.0f}px margin "
                              f"(left {vx0:.0f}, right {doc.width - vx1:.0f})", L.name))

    # --- type ---------------------------------------------------------------
    fams, sizes, fills = set(), set(), set()
    for L in layers:
        if not L.visible:
            continue
        if L.kind == "text":
            fams.add((L.font.family, L.font.weight) if L.font else ("?", 0))
            sz = float(L.meta.get("fitted", sysm.size(L.size) if isinstance(L.size, str) else L.size))
            sizes.add(round(sz))
            if sz < R["min_body_px"]:
                f.append(_finding("fail", "tiny", f"text {L.name!r} is {sz:.0f}px; under {R['min_body_px']:g}px is unreadable", L.name))
            lines = L.meta.get("lines") or []
            if len(lines) > 1 and len(lines[-1].split()) == 1 and len(lines[-1]) <= 6:
                f.append(_finding("warn", "widow", f"text {L.name!r} ends on a one-word line ({lines[-1]!r})", L.name))
            if L._layout and L.w:
                over = [l["text"] for l in L._layout["lines"] if l["width"] > L.w + 1]
                if over:
                    f.append(_finding("fail", "overflow",
                                      f"text {L.name!r} overflows its {L.w:.0f}px width: {over[0][:36]!r}", L.name))
        if isinstance(L.fill, str):
            fills.add(L.fill)
    families = {a for a, _w in fams}
    if len(families) > R["max_families"]:
        f.append(_finding("warn", "drift.font",
                          f"{len(families)} type families on one page ({', '.join(sorted(families))}); "
                          f"{R['max_families']} is the usual ceiling"))
    if len(sizes) > R["max_sizes"]:
        f.append(_finding("warn", "drift.size",
                          f"{len(sizes)} distinct type sizes ({', '.join(str(s) for s in sorted(sizes))}); "
                          f"a scale normally shows {R['max_sizes']} or fewer on one page"))
    if len(fills) > R["max_fills"]:
        f.append(_finding("warn", "drift.colour",
                          f"{len(fills)} distinct fills ({', '.join(sorted(fills))}); "
                          f"over {R['max_fills']} usually means the palette slipped"))

    # --- off-system values --------------------------------------------------
    known = set(sysm.palette)
    for L in layers:
        if isinstance(L.fill, str) and L.fill not in known:
            try:
                _c.parse(L.fill)
                f.append(_finding("warn", "offpalette",
                                  f"{L.name!r} uses a literal colour {L.fill!r} instead of a palette token "
                                  f"({', '.join(sorted(known))})", L.name))
            except Exception:
                pass
        if L.kind == "text" and not isinstance(L.size, str) and "fitted" not in L.meta:
            f.append(_finding("warn", "offscale",
                              f"text {L.name!r} uses a raw size {L.size}; the scale has "
                              f"{', '.join(f'{k} {v:g}' for k, v in sysm.type.items())}", L.name))

    # --- flat-colour contract ----------------------------------------------
    if sysm.flat:
        for L in layers:
            bad = [e["type"] for e in L.effects if e["type"] in ("elevation", "shadow", "inner_shadow", "glow")]
            if bad:
                f.append(_finding("warn", "flat",
                                  f"{L.name!r} asks for {', '.join(bad)} but the system is flat; "
                                  f"it will not be drawn", L.name))
        for L in layers:
            if isinstance(L.fill, str):
                col = sysm.colour(L.fill)
                if not _c.is_flat_safe(col):
                    f.append(_finding("warn", "flat.colour",
                                      f"{L.name!r} fill {_c.hexs(col)} is pure black/white or fully "
                                      f"saturated, which reads as unfinished in flat work", L.name))

    # --- composition: dead bands and balance --------------------------------
    # The eye reads an unused horizontal band through the middle of a layout as
    # a mistake long before it notices anything else, and it is measurable:
    # how much ink differs from the background, row by row.
    bgc = np.array(_c.parse(sysm.colour(doc.bg))[:3], dtype=np.float32)
    ink = np.abs(srgb - bgc[None, None, :]).mean(axis=2)
    rows = ink.mean(axis=1)
    thresh = max(0.004, rows.max() * 0.04)
    inked = rows > thresh
    if inked.any():
        first, last = int(np.argmax(inked)), int(len(inked) - 1 - np.argmax(inked[::-1]))
        run = best = 0
        best_at = 0
        for i in range(first, last + 1):
            if not inked[i]:
                run += 1
                if run > best:
                    best, best_at = run, i - run + 1
            else:
                run = 0
        H_doc = srgb.shape[0]
        if best > R["deadband_fraction"] * H_doc:
            f.append(_finding("warn", "deadband",
                              f"an empty band {best / scale:.0f}px tall "
                              f"({best / H_doc * 100:.0f}% of the page) runs across the layout at "
                              f"y={best_at / scale:.0f}-{(best_at + best) / scale:.0f}; "
                              f"content above and below it will read as two unrelated posters"))
        cols = ink.mean(axis=0)
        if cols.sum() > 1e-6:
            cx = float((cols * np.arange(len(cols))).sum() / cols.sum()) / len(cols)
            tol = R["balance_tolerance"]
            if abs(cx - 0.5) > tol:
                f.append(_finding(R["balance_level"], "balance",
                                  f"the weight of the page sits at {cx * 100:.0f}% across, "
                                  f"outside the {(0.5 - tol) * 100:.0f}-{(0.5 + tol) * 100:.0f}% "
                                  f"this system allows"))

    # --- empty page / overlap ----------------------------------------------
    alpha_cover = float((canvas[..., 3] > 0.01).mean())
    if alpha_cover < 0.02:
        f.append(_finding("fail", "empty", "the page renders essentially empty"))
    texts = [L for L in layers if L.kind == "text" and L.visible]
    for i, a in enumerate(texts):
        for b in texts[i + 1:]:
            ax0, ay0, ax1, ay1 = a.visual_box
            bx0, by0, bx1, by1 = b.visual_box
            ox = min(ax1, bx1) - max(ax0, bx0)
            oy = min(ay1, by1) - max(ay0, by0)
            if ox <= 2 or oy <= 2:
                continue
            smaller = min((ax1 - ax0) * (ay1 - ay0), (bx1 - bx0) * (by1 - by0))
            if ox * oy > 0.02 * max(1.0, smaller):
                f.append(_finding("warn", "overlap",
                                  f"text {a.name!r} and {b.name!r} overlap by "
                                  f"{ox:.0f}x{oy:.0f}px", a.name))

    order = {"fail": 0, "warn": 1, "info": 2}
    f.sort(key=lambda d: order.get(d["level"], 3))
    if verbose:
        if not f:
            print("check: clean")
        else:
            for d in f:
                tag = {"fail": "FAIL", "warn": "warn", "info": "info"}[d["level"]]
                print(f"  [{tag}] {d['code']}: {d['message']}")
            n_fail = sum(1 for d in f if d["level"] == "fail")
            print(f"check: {n_fail} fail, {len(f) - n_fail} warn")
    return f
