"""S07c - entrance (outside), summer noon, 90 frames (0:52.5-0:55.5).  No people, no robot.

Locked camera on the empty doorstep.  Time-lapse by two hard cuts: f0-24 empty (sun A),
f25 cut -> parcel_b has appeared (sun B), f55 cut -> parcel_a too (sun C).  A cabbage-white
butterfly flits through once (3 drawings on twos), leaf shadows sway gently.
"""
from __future__ import annotations

import math
import os
import sys
import time

import numpy as np
import cv2

P_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if P_ROOT not in sys.path:
    sys.path.insert(0, P_ROOT)

from lib import core, paint, fx  # noqa: E402
from lib.sets import house_ext as HX  # noqa: E402
from shots import house_common as HC  # noqa: E402

SHOT, N, PRESET, GLOBAL0 = "S07c", 90, "summer", 1575
CUTS = (25, 55)
SUNS = [(-0.45, -0.80, 0.40), (-0.28, -0.82, 0.50), (-0.10, -0.80, 0.60)]
CAM = (1640.0, 830.0, 1.45)
KEYS = (12, 40, 80)


def state(f):
    return 0 if f < CUTS[0] else (1 if f < CUTS[1] else 2)


def build_states():
    out = []
    for k, L in enumerate(SUNS):
        layers, layout = HX.build_entrance("noon", L=L)
        can = layers["sky"][..., :3].copy()
        for nm in ("far", "fence", "interior", "house", "door_panel", "ground"):
            can = core.over(can, layers[nm])
        parcels = [] if k == 0 else (["parcel_b"] if k == 1 else ["parcel_b", "parcel_a"])
        tint = core.hex_rgb(HX.E_LIGHTS["noon"]["shadow_tint"])
        for nm in parcels:
            sm = layers[nm + "_shadow"][..., None]
            can = can * (1 - sm) + can * tint * 1.05 * sm
        can = core.over(can, layers["plants"])
        for nm in parcels:
            can = core.over(can, layers[nm])
        out.append(dict(canvas=can.astype(np.float32), sun_frac=layers["sun_frac"][..., :3].astype(np.float32)))
    return out


_S = {}


def _init(states):
    _S["states"] = states
    r = core.rng("s07c", "leaves")
    _S["leaf"] = [(r.uniform(2060, 2330), r.uniform(900, 1180), r.uniform(18, 44), r.uniform(8, 18), r.uniform(0, 6.28)) for _ in range(26)]


def leaf_shadows(can, sf, f):
    """Dappled shadow of an off-frame tree on the right, swaying a little (on twos)."""
    d = f // 2
    m = np.zeros(can.shape[:2], np.float32)
    for (x, y, rx, ry, ph) in _S["leaf"]:
        dx = 6 * math.sin(0.35 * d + ph); dy = 2 * math.sin(0.27 * d + ph * 1.3)
        cv2.ellipse(m, (int(x + dx), int(y + dy)), (int(rx), int(ry)), (ph * 30) % 180, 0, 360, 1.0, -1, cv2.LINE_AA)
    m = cv2.GaussianBlur(m, (0, 0), 3.0)
    return can * (1 - np.clip(m, 0, 1)[..., None] * sf * 0.9)


def butterfly(img, f):
    """Small cabbage white crossing f8-46 (view px), wings: 3 drawings cycled on twos."""
    if not (8 <= f <= 46):
        return img
    t = (f - 8) / 38.0
    x = 1700 - 1500 * t
    y = 520 + 120 * math.sin(t * 7.0) - 80 * t
    k = (f // 2) % 3
    span = (26, 16, 6)[k]
    body = np.array([[x - 2, y - 7], [x + 2, y - 7], [x + 2, y + 8], [x - 2, y + 8]])
    L = paint.poly_mask_local([body], 2, img.shape[:2])
    out = img.copy()
    for sgn in (-1, 1):
        wing = np.array([[x, y - 2], [x + sgn * span, y - 14 - span * 0.2], [x + sgn * span * 1.1, y - 2], [x + sgn * span * 0.7, y + 9], [x, y + 4]])
        m, bb = paint.poly_mask_local([wing], 2, img.shape[:2])
        if m is not None:
            x0, y0, x1, y1 = bb
            out[y0:y1, x0:x1] += (core.hex_rgb("#F7F5EC") - out[y0:y1, x0:x1]) * m[..., None]
            tip = np.array([[x + sgn * span * 0.75, y - 12], [x + sgn * span, y - 14 - span * 0.2], [x + sgn * span * 1.05, y - 6]])
            m2, bb2 = paint.poly_mask_local([tip], 2, img.shape[:2])
            if m2 is not None:
                a0, b0, a1, b1 = bb2
                out[b0:b1, a0:a1] += (core.hex_rgb("#6E7078") - out[b0:b1, a0:a1]) * m2[..., None] * 0.8
    if L[0] is not None:
        m, bb = L
        x0, y0, x1, y1 = bb
        out[y0:y1, x0:x1] += (core.hex_rgb("#3A3A40") - out[y0:y1, x0:x1]) * m[..., None]
    return out


def render_frame(f):
    st = _S["states"][state(f)]
    can = leaf_shadows(st["canvas"], st["sun_frac"], f)
    out = HC.view(can, *CAM)
    out = butterfly(out, f)
    return fx.finish(out, PRESET, GLOBAL0 + f, out_uint8=True)


def cues():
    return [{"frame": 0, "sfx": "wind_soft_loop"}, {"frame": 0, "sfx": "town_far_loop"}, {"frame": 0, "sfx": "aburazemi_loop"},
            {"frame": CUTS[0], "sfx": "box_set_down_1"}, {"frame": CUTS[1], "sfx": "box_set_down_2"}]


def main(argv):
    t0 = time.time()
    states = build_states()
    print(SHOT, "states %.1fs" % (time.time() - t0), flush=True)
    _init(states)
    if "--still" in argv:
        for f in [int(a) for a in argv[argv.index("--still") + 1:]]:
            core.save_image(os.path.join(HC.REVIEW, f"{SHOT}_test_f{f:04d}.png"), render_frame(f))
        return
    keep = set(core.sample_indices(N, 12)) | set(KEYS)
    got = core.render_video(render_frame, list(range(N)), os.path.join(HC.RENDERS, f"{SHOT}.mp4"), workers=4,
                            initializer=_init, initargs=(states,), keep=keep)
    HC.write_review(SHOT, got, N, KEYS)
    HC.write_cues(SHOT, cues(), {"frames": N, "global_start_frame": GLOBAL0, "cuts": list(CUTS),
                                 "note": "hard cuts = time passing; a box is set down off-screen at each cut"})
    print(SHOT, "done %.1fs" % (time.time() - t0), flush=True)


if __name__ == "__main__":
    main(sys.argv[1:])
