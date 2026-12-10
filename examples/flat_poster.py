"""Flat-colour work: no shadows, no gradients pretending to be light.

The flat system refuses shadows outright, and `check()` reports any fill that
is pure black, pure white or fully saturated - the three colours that make
flat work look unfinished.
"""
from plate import Doc, System, geom

sysm = System.preset("flat", width=1080, height=1080, accent="#1f6f5c")
doc = Doc(1080, 1080, system=sysm, bg="bg")
g, S = doc.grid, doc.space

doc.shape("blob", at=(g.col(6), S(6)), shape=geom.blob(560, lobes=6, jitter=0.2, seed=7),
          fill="accent.soft")
doc.shape("tri", at=(g.col(0), 620), shape=geom.polygon(3, 300, rotation=-90), fill="accent")

head = doc.fit_text("head", "Nothing here\nis pretending\nto be lit",
                    at=(g.col(0), S(10)), box=(g.span(8), S(42)),
                    font=("Inter", 800), color="fg", lines_max=3)
doc.text("body", "Flat means the colour does the work. One accent, one neutral, "
                 "and enough space that the shapes can breathe.",
         at=(g.col(5), 700), size="lead", color="fg.muted", width=g.span(7))

doc.snap()
doc.finish(grain=0.008, vignette=0.0)
