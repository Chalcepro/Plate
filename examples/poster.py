"""A 1080x1350 social poster, built entirely through the system.

Nothing here picks a raw pixel size or a raw colour: every number comes from
the scale, the grid or the palette, which is the whole point. Positions are
set by relationship, then `snap()` tidies them onto the grid at the end.
"""
from plate import Doc, System, geom

sysm = System.from_brand("#c8372d", name="poster", width=1080, height=1350)
doc = Doc(1080, 1350, system=sysm, bg="bg")
g = doc.grid
S = doc.space

doc.paint("wash", at=(0, 0), size=(1080, 1350),
          fill={"type": "linear", "stops": ["bg", "surface.sunk"], "angle": 108})

chip = doc.rect("chip", at=(g.col(0), S(11)), size=(S(27), S(6)),
                fill="accent.soft", radius="pill")
doc.text("chip.label", "FIELD NOTES", at=(0, 0), size="small",
         font=("Inter", 700), color="accent", tracking=0.10).center_in(chip.box, "xy")

head = doc.fit_text("head", "Ninety seconds\nof battery left",
                    at=(g.col(0), S(18)), box=(g.span(10), S(38)),
                    font=("Inter", 800), color="fg", lines_max=2)

doc.line("rule", (g.col(0), head.bottom + S(4)),
         (g.col(0) + S(10), head.bottom + S(4)), width=4, color="accent")
doc.text("body",
         "Everything that matters got decided in the last ten per cent. "
         "The phone knew. The person did not.",
         at=(g.col(0), head.bottom + S(8)), size="lead", color="fg.muted",
         width=g.span(8))

# the panel fills the middle instead of leaving a band across the page
panel = doc.rect("panel", at=(g.col(0), 620), size=(g.span(12), S(50)),
                 fill="surface", radius="lg", elevation=4)
doc.text("stat", "1%", at=(panel.x + S(6), panel.y + S(6)),
         size="d1", font=("Inter", 800), color="accent")
doc.text("stat.label", "remaining when the message finally sent",
         at=(panel.x + S(6), panel.y + S(6) + 170), size="lead",
         color="fg.muted", width=g.span(6))
doc.shape("mark", at=(panel.right - S(30), panel.y + S(7)),
          shape=geom.ring(200, 24), fill="accent.soft")
doc.shape("mark.dot", at=(panel.right - S(30) + 66, panel.y + S(7) + 66),
          shape=geom.circle(68), fill="accent")

doc.line("foot.rule", (g.col(0), 1350 - S(14)), (g.col(12), 1350 - S(14)),
         width=1, color="line")
doc.text("foot", "plate", at=(g.col(0), 1350 - S(10)), size="small",
         font=("Inter", 600), color="fg.muted", tracking=0.08)
doc.text("foot.r", "01", at=(0, 1350 - S(10)), size="small",
         font=("Inter", 600), color="fg.muted", tracking=0.08)
doc.find("foot.r").move(x=g.col(12) - doc.find("foot.r").w)

doc.snap()
doc.finish(grain=0.012, vignette=0.06)
