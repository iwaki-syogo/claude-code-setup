"""bg_town2.py - paint the town2_spring (S01) and stairs_summer (S07a) backgrounds and write
review images / test video into review/town2/.

usage:  .venv/bin/python tools/bg_town2.py [s01|s01video|s07|all]
"""
from __future__ import annotations

import math
import os
import sys
import time

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from lib import core, fx  # noqa: E402
from lib.sets import town  # noqa: E402

REV = os.path.join(ROOT, "review", "town2")


def s01_stills(L=None, layout=None):
    if L is None:
        t = time.time()
        L, layout = town.build_town2_spring()
        print(f"S01 build {time.time() - t:.1f}s")
    os.makedirs(REV, exist_ok=True)
    full = L["sky"].copy()
    for k in layout["layer_order"][1:]:
        full = core.over(full, L[k])
    core.save_image(os.path.join(REV, "S01_canvas_full.png"), full)
    for nm, tt, fi in (("start", 0.0, 0), ("mid", 0.5, 75), ("end", 1.0, 149)):
        t = time.time()
        img = town.render_view(L, layout, tt)
        img = fx.finish(img, "spring_morning", fi)
        core.save_image(os.path.join(REV, f"S01_{nm}.png"), img)
        print(f"S01 {nm}: {time.time() - t:.2f}s/frame")
    return L, layout


# ------------------------------------------------------------ S01 test video

_S = {}


def _s01_init():
    L, layout = town.load("town2_spring")
    _S["L"], _S["layout"] = L, layout
    cols = dict(front=core.hex_rgb("#F3BFCC"), front_sh=core.hex_rgb("#DE8AA3"), back=core.hex_rgb("#F8DCE3"),
                back_sh=core.hex_rgb("#D99AB0"), base=core.hex_rgb("#D9728F"))
    _S["petals"] = fx.Petals("S01_town2_petals", 70, (0, 0, core.W, core.H), wind=(2.4, 0.9), size=(9, 22),
                             depth=(0.3, 1.0), colors=cols)


def _s01_frame(f):
    L, layout = _S["L"], _S["layout"]
    t = f / 149.0
    img = town.render_view(L, layout, t)
    # two swallows crossing right -> left high over the town
    for k, (y0, spd, ph, sc) in enumerate(((300, 24.0, 0, 22), (390, 19.0, 14, 16))):
        x = core.W + 140 - spd * (f - ph * 2)
        y = y0 - 40 * math.sin(f / 28.0 + k) + 0.05 * (x - 900)
        drawing = [1, 0, 1, 2][core.drawing_index(f + ph, 2) % 4]
        fx.draw_swallow(img, x, y, sc, drawing, heading_deg=180 + 8 * math.cos(f / 20.0))
    _S["petals"].draw(img, f)
    return fx.finish(img, "spring_morning", f, out_uint8=True)


def s01_video():
    frames = list(range(150))
    keep = set(core.sample_indices(150, 12))
    t = time.time()
    kept = core.render_video(_s01_frame, frames, os.path.join(REV, "S01_test.mp4"), workers=4,
                             initializer=_s01_init, keep=keep)
    dt = time.time() - t
    sheet = core.contact_sheet([kept[k] for k in sorted(kept)], cols=4, thumb_w=480, labels=sorted(kept))
    core.save_image(os.path.join(REV, "S01_sheet.png"), sheet)
    print(f"S01 video: 150 frames in {dt:.1f}s ({dt / 150 * 4:.2f}s/frame/worker)")


# ------------------------------------------------------------ S07a

def s07_stills():
    t = time.time()
    L, layout = town.build_stairs_summer()
    print(f"S07a build {time.time() - t:.1f}s")
    core.save_image(os.path.join(REV, "S07a_near_full.png"), L["near"])
    for nm, tt, fi in (("start", 0.0, 0), ("mid", 0.5, 67), ("end", 1.0, 134)):
        t = time.time()
        img = town.render_view_stairs(L, layout, tt)
        img = fx.finish(img, "summer", 1320 + fi)
        core.save_image(os.path.join(REV, f"S07a_bg_{nm}.png"), img)
        print(f"S07a {nm}: {time.time() - t:.2f}s/frame")


if __name__ == "__main__":
    what = sys.argv[1] if len(sys.argv) > 1 else "all"
    if what in ("s01", "all"):
        s01_stills()
    if what in ("s01video", "all"):
        s01_video()
    if what in ("s07", "all"):
        s07_stills()
