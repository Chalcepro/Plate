"""Getting the work out: flat PNG, every layer as its own PNG, and ORA.

ORA (OpenRaster) is a zip of layer PNGs plus a stack description. Krita, GIMP
and Photoshop (with a plugin) open it with the layers intact, so the handoff is
an editable document rather than a flattened picture somebody has to recreate.
"""
from __future__ import annotations

import json
import os
import zipfile
from xml.sax.saxutils import escape

from PIL import Image

from . import raster as _r

__all__ = ["save_png", "save_layers", "save_ora"]

_ORA_BLEND = {
    "normal": "svg:src-over", "multiply": "svg:multiply", "screen": "svg:screen",
    "overlay": "svg:overlay", "darken": "svg:darken", "lighten": "svg:lighten",
    "color_dodge": "svg:color-dodge", "color_burn": "svg:color-burn",
    "hard_light": "svg:hard-light", "soft_light": "svg:soft-light",
    "difference": "svg:difference", "exclusion": "svg:exclusion",
    "hue": "svg:hue", "saturation": "svg:saturation", "color": "svg:color",
    "luminosity": "svg:luminosity",
}


def save_png(doc, path, scale=1.0, rgb=None):
    return doc.save(path, scale=scale, rgb=rgb)


def _render_layer(doc, L, scale):
    c, ox, oy = L.render(doc.sys, scale)
    if c is None:
        return None
    img = _r.to_pil(c, dither=False)
    return img, int(round(ox)), int(round(oy))


def save_layers(doc, folder, scale=1.0, flatten_groups=True):
    """Every top-level layer as its own transparent PNG, plus a manifest."""
    folder = os.path.abspath(str(folder))
    os.makedirs(folder, exist_ok=True)
    man = {"width": int(doc.width * scale), "height": int(doc.height * scale),
           "scale": scale, "background": doc.sys.palette.get(doc.bg, doc.bg),
           "layers": []}
    items = doc.layers if flatten_groups else doc.all_layers()
    for i, L in enumerate(items):
        out = _render_layer(doc, L, scale)
        if out is None:
            continue
        img, ox, oy = out
        fn = f"{i:02d}_{L.kind}_{L.name}.png".replace("/", "-")
        img.save(os.path.join(folder, fn))
        man["layers"].append(dict(file=fn, name=L.name, kind=L.kind, x=ox, y=oy,
                                  w=img.size[0], h=img.size[1], opacity=L.opacity,
                                  blend=L.blend, visible=L.visible,
                                  text=(L.text if L.kind == "text" else None)))
    doc.to_pil(scale).save(os.path.join(folder, "_flat.png"))
    with open(os.path.join(folder, "manifest.json"), "w", encoding="utf-8") as fh:
        json.dump(man, fh, indent=2)
    return folder


def save_ora(doc, path, scale=1.0):
    """A layered OpenRaster document."""
    path = str(path)
    W, H = int(round(doc.width * scale)), int(round(doc.height * scale))
    os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
    rendered = []
    for i, L in enumerate(doc.layers):
        out = _render_layer(doc, L, scale)
        if out is None:
            continue
        rendered.append((i, L, out))
    bg = Image.new("RGBA", (W, H), tuple(int(round(v * 255)) for v in doc.sys.colour(doc.bg)))

    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        # the mimetype entry must be first and stored uncompressed
        z.writestr(zipfile.ZipInfo("mimetype"), "image/openraster", zipfile.ZIP_STORED)
        parts = [f'<?xml version="1.0" encoding="UTF-8"?>',
                 f'<image w="{W}" h="{H}" xres="72" yres="72">', "<stack>"]
        # ORA stacks are listed top-first
        for i, L, (img, ox, oy) in reversed(rendered):
            name = f"data/{i:02d}_{L.name.replace('/', '-')}.png"
            buf = os.path.join(os.path.dirname(os.path.abspath(path)), f".__plate_{i}.png")
            img.save(buf)
            z.write(buf, name)
            os.remove(buf)
            parts.append(
                f'<layer name="{escape(L.name)}" src="{name}" x="{ox}" y="{oy}" '
                f'opacity="{L.opacity:.3f}" visibility="{"visible" if L.visible else "hidden"}" '
                f'composite-op="{_ORA_BLEND.get(L.blend, "svg:src-over")}"/>')
        parts += ["</stack>", "</image>"]
        z.writestr("stack.xml", "\n".join(parts))
        flat = doc.to_pil(scale, rgb=False)
        for nm, im in (("mergedimage.png", flat),
                       ("Thumbnails/thumbnail.png",
                        flat.copy().resize((min(256, W), max(1, int(H * min(256, W) / W))),
                                           Image.Resampling.LANCZOS))):
            buf = os.path.join(os.path.dirname(os.path.abspath(path)), ".__plate_tmp.png")
            im.save(buf)
            z.write(buf, nm)
            os.remove(buf)
    return path
