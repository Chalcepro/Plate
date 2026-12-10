"""Command line, for driving Plate from a shell or an agent.

    python -m plate fonts inter
    python -m plate tokens poster --accent "#c8372d"
    python -m plate run poster.py --out out.png --check
    python -m plate reindex
"""
from __future__ import annotations

import argparse
import os
import runpy
import sys


def main(argv=None):
    ap = argparse.ArgumentParser("plate", description="Layered, system-driven graphics.")
    sub = ap.add_subparsers(dest="cmd", required=True)

    f = sub.add_parser("fonts", help="list font families on this machine")
    f.add_argument("query", nargs="?", default="")
    f.add_argument("--weights", action="store_true", help="show the faces of one family")

    t = sub.add_parser("tokens", help="print a system's palette, type scale and grid")
    t.add_argument("preset", nargs="?", default="editorial")
    t.add_argument("--accent", default=None)
    t.add_argument("--size", default="1080x1350")

    r = sub.add_parser("run", help="run a script that builds a Doc named `doc`")
    r.add_argument("script")
    r.add_argument("--out", default=None)
    r.add_argument("--scale", type=float, default=1.0)
    r.add_argument("--check", action="store_true")
    r.add_argument("--tree", action="store_true")
    r.add_argument("--layers", default=None, help="also write every layer as a PNG here")
    r.add_argument("--ora", default=None, help="also write a layered .ora here")

    sub.add_parser("reindex", help="rebuild the font index")

    a = ap.parse_args(argv)
    from . import fontindex

    if a.cmd == "fonts":
        if a.weights and a.query:
            for rec in sorted((x for x in fontindex.all_faces()
                               if a.query.lower() in x["family"].lower()),
                              key=lambda x: (x["family"], x["weight"], x["italic"])):
                print(f'{rec["family"]:<28} {rec["style"]:<22} {rec["weight"]:<4}'
                      f'{"italic" if rec["italic"] else "":<7}{os.path.basename(rec["path"])}')
        else:
            fams = fontindex.families(a.query)
            for name in fams:
                print(name)
            print(f"-- {len(fams)} families", file=sys.stderr)
        return 0

    if a.cmd == "tokens":
        from .system import System
        w, _, h = a.size.partition("x")
        s = System.preset(a.preset, int(w), int(h or w))
        if a.accent:
            s.set_accent(a.accent)
        print(s.describe())
        return 0

    if a.cmd == "reindex":
        fontindex.build()
        return 0

    if a.cmd == "run":
        path = os.path.abspath(a.script)
        sys.path.insert(0, os.path.dirname(path))
        ns = runpy.run_path(path, run_name="__plate__")
        doc = ns.get("doc")
        if doc is None:
            print("script defined no `doc`", file=sys.stderr)
            return 2
        if a.tree:
            print(doc.tree())
        if a.out:
            print(doc.save(a.out, scale=a.scale))
        if a.layers:
            from .export import save_layers
            print(save_layers(doc, a.layers, scale=a.scale))
        if a.ora:
            from .export import save_ora
            print(save_ora(doc, a.ora, scale=a.scale))
        if a.check:
            doc.check()
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
