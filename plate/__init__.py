"""Plate - layered, system-driven graphics for agents.

    from plate import Doc, System
    doc = Doc(1080, 1350, system=System.from_brand("#c8372d", name="poster"))
    doc.rect("card", at=(92, 420), size=(896, 520), fill="surface",
             radius="lg", elevation=3)
    doc.fit_text("head", "State Your PIN", at=(124, 470), box=(820, 260),
                 font=("Inter", 800), color="fg")
    doc.save("out.png")
    print(doc.tree())
    doc.check()
"""
from .color import *            # noqa: F401,F403
from .doc import Doc            # noqa: F401
from .system import Grid, System  # noqa: F401
from .layer import Group, Layer   # noqa: F401
from . import color, effects, fontindex, geom, raster, typeset  # noqa: F401

__version__ = "0.1.0"
