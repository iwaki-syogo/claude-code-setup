"""bg_house_ext.py - builds the house-exterior sets and their review stills.

  .venv/bin/python tools/bg_house_ext.py [entrance] [mailbox] [veranda] [--only dusk,noon,sunset]

Writes cache/bg/entrance_{dusk,noon,sunset}/, cache/bg/mailbox_dusk/, cache/bg/veranda_dusk/ and
review/house_ext/*.png.  Painting code lives in lib/sets/house_ext.py.
"""
from __future__ import annotations

import os
import sys
import time

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from lib import core, paint, fx  # noqa: E402
from lib.sets import house_ext as HX  # noqa: E402

REV = os.path.join(ROOT, "review", "house_ext")


def comp(layers, order):
    out = None
    for k in order:
        if k not in layers:
            continue
        v = layers[k]
        if out is None:
            out = v[..., :3].copy() if v.shape[-1] == 3 else v[..., :3] * v[..., 3:4]
            continue
        if v.ndim == 2:
            continue
        out = core.over(out, v) if v.shape[-1] == 4 else v.copy()
    return out


def crop_center(img, w=1920, h=1080, cx=None, cy=None):
    H, W = img.shape[:2]
    cx = W // 2 if cx is None else cx
    cy = H // 2 if cy is None else cy
    x0 = int(np.clip(cx - w // 2, 0, W - w)); y0 = int(np.clip(cy - h // 2, 0, H - h))
    return img[y0:y0 + h, x0:x0 + w]


def save_set(name, layers, layout):
    lay = {k: v for k, v in layers.items()}
    paint.save_layers(name, lay, layout)


def run_entrance(versions):
    for v in versions:
        t0 = time.time()
        layers, layout = HX.build_entrance(v)
        save_set("entrance_" + v, layers, layout)
        order = ["sky", "far", "fence", "interior", "house", "door_panel", "ground", "plants"]
        img = comp(layers, order)
        if v == "noon":
            tint = core.hex_rgb(HX.E_LIGHTS["noon"]["shadow_tint"])
            for nm in ("parcel_b", "parcel_a"):
                sm = layers[nm + "_shadow"][..., None]
                img = img * (1 - sm) + img * tint * 1.05 * sm
                img = core.over(img, layers[nm])
        ccx = {"dusk": 1100, "noon": 1330, "sunset": 1200}[v]
        fin = fx.finish(crop_center(img, cx=ccx), HX.E_LIGHTS[v]["preset"], 7)
        nm = {"dusk": "entrance_dusk", "noon": "entrance_noon_parcels", "sunset": "entrance_sunset"}[v]
        core.save_image(os.path.join(REV, nm + ".png"), fin)
        core.save_image(os.path.join(REV, "_" + nm + "_full.png"), img)
        print(v, "done %.1fs" % (time.time() - t0), flush=True)


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    only = None
    for a in sys.argv[1:]:
        if a.startswith("--only="):
            only = a.split("=", 1)[1].split(",")
    if not args or "entrance" in args:
        run_entrance(only or ["dusk", "noon", "sunset"])
    if not args or "mailbox" in args:
        HX_m = getattr(HX, "run_mailbox", None)
        if HX_m:
            HX_m(REV)
    if not args or "veranda" in args:
        HX_v = getattr(HX, "run_veranda", None)
        if HX_v:
            HX_v(REV)
