# Plate

Layered, system-driven graphics for agents. Pure Python: Pillow, numpy and
fontTools, which are already here. No new dependencies, nothing online.

It exists because an AI asked to "design something" reaches for a few circles,
a rounded rectangle and a bevel, and the result looks like it. The fix is not
more shape primitives. It is the four things a designer actually relies on:

| | What most scripts do | What Plate does |
|---|---|---|
| Colour | interpolate in sRGB | OKLab/OKLCH throughout: mixes, ramps, tints, tonal scales, gamut-fitted |
| Type | `draw.text()` | real kerning read from the font's GPOS, cap-height alignment, tracking, leading, optical margins, widow control |
| Light | one hard drop shadow | layered elevation (contact + ambient) sharing one light angle, tinted by the surface, composited in linear light |
| Structure | arbitrary numbers | a type scale, spacing scale, grid and palette - and a check that reports anything that drifted off them |

Plus the thing a sighted designer gets for free and an agent does not:
`doc.check()` measures the finished render and says what is wrong.

## Why kerning is the headline feature

This Pillow has no raqm, so it applies **no kerning at all** - it renders `AV`
exactly as wide as `A` plus `V`. At 14px nobody notices. At 140px on a poster
it is the whole difference. Plate reads the font's own GPOS pair tables
(formats 1 and 2, including Extension lookups) and the legacy `kern` table, and
places every glyph itself. Inter gives up 11,496 pairs.

## Use

```python
from plate import Doc, System

sysm = System.from_brand("#c8372d", name="poster", width=1080, height=1350)
doc = Doc(1080, 1350, system=sysm, bg="bg")
g, S = doc.grid, doc.space

card = doc.rect("card", at=(g.col(0), 620), size=(g.span(12), S(50)),
                fill="surface", radius="lg", elevation=4)
doc.fit_text("head", "Ninety seconds\nof battery left",
             at=(g.col(0), S(18)), box=(g.span(10), S(38)),
             font=("Inter", 800), color="fg", lines_max=2)

doc.snap()                 # tidy derived positions onto the grid
doc.save("out.png")
print(doc.tree())          # the whole document, small enough to read
doc.check()                # measured faults, not guesses
```

```
python -m plate run examples/poster.py --out out.png --check --tree
python -m plate run examples/poster.py --ora out.ora --layers out_layers/
python -m plate tokens poster --accent "#c8372d"
python -m plate fonts inter --weights
python -m plate reindex
```

## What check() measures

Everything on the real render, never on the intent:

- **contrast** - samples the pixels actually behind each line of text, in an
  annulus sized to the type, and reports Lc
- **dead bands** - an empty horizontal strip across the layout, the fault the
  eye finds first
- **balance** - where the weight of the page really sits
- **grid** - positions off the spacing scale or the column edges (`doc.snap()`)
- **margins** - with the overhang optical alignment is allowed
- **overflow, widows, tiny type, overlap** - using the ink box, not the font box
- **system drift** - too many families, sizes or fills on one page
- **flat contract** - shadows requested in a flat system, and fills that are
  pure black, pure white or fully saturated

## Output

- `doc.save()` - flat PNG
- `export.save_layers()` - every layer as its own transparent PNG plus a manifest
- `export.save_ora()` - a layered OpenRaster document, which Krita and GIMP open
  with the layers intact

## Modules

| file | what |
|---|---|
| `color.py` | OKLab/OKLCH, mixing, ramps, tonal scales, harmony, WCAG and Lc contrast |
| `geom.py` | superellipse (squircle) corners, rings, blobs, waves, supersampled masks |
| `typeset.py` | faces, metrics, GPOS kerning, tracking, leading, wrap, fit-to-box |
| `fontindex.py` | finds fonts by family and weight on this machine |
| `raster.py` | linear-light canvas, dithered gradients, offset compositing |
| `blend.py` | 19 blend modes including the four non-separable ones |
| `effects.py` | elevation, shadows, strokes, glow, grain, vignette, gradient map, halftone |
| `system.py` | palette, type scale, spacing, radii, grid, light |
| `layer.py` / `doc.py` | the named layer tree |
| `check.py` | the oracle |

## Variable fonts and woff2

Pillow renders a variable font at its default instance, so a family shipping as
one variable file would be stuck at Regular for ever - no bold headline. Plate
instead cuts a static instance at the weight you asked for (fontTools
`varLib.instancer`) and caches it in `~/.plate/instances`. First cut of a large
family costs about five seconds; afterwards it loads in 0.07s.

woff2 is brotli-compressed by definition, so `pip install brotli` is the only
way to open one. With brotli present Plate indexes
`Documents/github/ProtoJam/public/fonts` as well - 431 faces across 201
families, Hanken Grotesk among them - decompressing each to a cached ttf.
Without it those files are skipped and the index says so.

## Known limits

- No font fallback: a glyph the chosen face lacks is skipped, not substituted.
- Shaping is Latin-only. Arabic, Devanagari and similar need real shaping.
- PSD is not written; ORA is.
- `check()` renders the page once at full size, about 1.5s for 1080x1350.
