"""S01 - establishing shot, spring morning (5.0 s = 150 f).  Owner: town BG painter.

From the top of the stone stairway: the sea of roofs runs down to the bay.  Slow push-in with
multiplane parallax (lib/sets/town.py render_view) that settles on the robot's house; cherry
petals drift through, two swallows cross once from left to right high over the town, and the
sea glitter shimmers very slowly (per-pixel twinkle on the far layer's glint mask).

    .venv/bin/python shots/s01.py            # renders/S01.mp4 + cues + review sheet/keys
    .venv/bin/python shots/s01.py --keys     # only the 3 key frames (quick look)
"""
from __future__ import annotations

import json
import math
import os
import sys
import time

import numpy as np

P = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if P not in sys.path:
    sys.path.insert(0, P)
from lib import core, fx, paint  # noqa: E402
from lib.sets import town  # noqa: E402

F32 = np.float32
ID = "S01"
N = 150
GLOBAL_START = 0
PRESET = "spring_morning"
WORKERS = 3
KEYS = (18, 70, 140)

# two swallows: (enter frame, start y, speed px/f, size, swoop amplitude, phase)
SWALLOWS = [(30, 232.0, 30.0, 34.0, 44.0, 0.0), (41, 300.0, 26.0, 26.0, 32.0, 1.7)]

_S = {}


def _init():
    L, layout = town.load("town2_spring")
    _S["L"], _S["layout"] = L, layout
    g = L["sea_glint"].astype(F32)
    if g.ndim == 3:
        g = g[..., 0]
    rows = np.where(g.max(axis=1) > 0.02)[0]
    y0, y1 = (int(rows.min()), int(rows.max()) + 1) if len(rows) else (0, 0)
    _S["gl_rows"] = (y0, y1)
    _S["gl"] = g[y0:y1]
    _S["gl_phase"] = (paint.noise(_S["gl"].shape, 5.0, "s01_twinkle", 2) * 0.5 + 0.5).astype(F32)
    cols = dict(front=core.hex_rgb("#F3BFCC"), front_sh=core.hex_rgb("#DE8AA3"), back=core.hex_rgb("#F8DCE3"),
                back_sh=core.hex_rgb("#D99AB0"), base=core.hex_rgb("#D9728F"))
    _S["petals"] = fx.Petals("S01_petals", 64, (0, 0, core.W, core.H), wind=(2.2, 0.85), size=(9, 22),
                             depth=(0.3, 1.0), colors=cols)


def far_with_shimmer(f):
    """The far layer with its sea glitter re-lit for frame f (slow per-glint twinkle)."""
    far = _S["L"]["far"]
    y0, y1 = _S["gl_rows"]
    if y1 <= y0:
        return far
    out = far.copy()
    t = f / core.FPS
    ph = _S["gl_phase"]
    # each glint pulses on its own phase (~0.3 Hz): a very slow shimmer, no global flicker
    w = np.sin(2 * math.pi * 0.30 * t + ph * 9.0)
    g = _S["gl"]
    up = np.clip(w, 0, 1) * g * 0.42
    dn = np.clip(-w, 0, 1) * g * 0.22
    sub = out[y0:y1, :, :3]
    white = core.hex_rgb("#FFF9EC")
    sub[:] = sub + (white - sub) * up[..., None]
    sub[:] = sub * (1 - dn[..., None])
    return out


def swallow_state(i, f):
    f0, y0, spd, size, amp, ph = SWALLOWS[i]
    if f < f0:
        return None
    s = f - f0
    x = -120.0 + spd * s
    if x > core.W + 160:
        return None
    y = y0 - amp * math.sin(s / 13.0 + ph) - 0.06 * (x - 900.0)
    # heading follows the path (screen y down; heading 0 = flying right)
    dy = -amp * math.cos(s / 13.0 + ph) / 13.0 - 0.06 * spd
    heading = math.degrees(math.atan2(dy, spd))
    drawing = [1, 0, 1, 2][core.drawing_index(f + int(ph * 3), 2) % 4]
    if abs(math.cos(s / 13.0 + ph)) < 0.25 and math.sin(s / 13.0 + ph) > 0:
        drawing = 1                       # glide at the top of the swoop
    return x, y, size, drawing, heading


def frame(f):
    L, layout = _S["L"], _S["layout"]
    t = f / float(N - 1)
    img = town.render_view(L, layout, t, override={"far": far_with_shimmer(f)})
    for i in range(len(SWALLOWS)):
        st = swallow_state(i, f)
        if st is not None:
            x, y, size, drawing, heading = st
            fx.draw_swallow(img, x, y, size, drawing, heading_deg=heading)
    _S["petals"].draw(img, f)
    return core.to_uint8(fx.finish(img, PRESET, GLOBAL_START + f))


def cues():
    ev = []
    for i, (f0, y0, spd, size, amp, ph) in enumerate(SWALLOWS):
        if i == 0:
            ev.append({"frame": f0 + 2, "sfx": "swallow_flyby"})
        # twitter when the bird is a third / two thirds across
        ev.append({"frame": int(f0 + (core.W * (0.30 + 0.25 * i) + 120) / spd), "sfx": "swallow_twitter_%d" % (i + 1)})
    ev.sort(key=lambda e: e["frame"])
    return {"shot": ID, "fps": core.FPS, "frames": N, "global_start_frame": GLOBAL_START, "events": ev,
            "notes": "ambience: town_far_loop + sea_waves_loop (far, soft) + wind_soft_loop; songbirds optional. "
                     "Two swallows cross left -> right once (first f30-f103, second f41-f126)."}


def main(keys_only=False):
    t0 = time.time()
    frames = list(KEYS) if keys_only else list(range(N))
    if keys_only:
        _init()
        for f in KEYS:
            core.save_image(os.path.join(P, "review", "%s_f%03d.png" % (ID, f)), frame(f))
        print("keys %.1fs" % (time.time() - t0))
        return
    keep = set(core.sample_indices(N, 12)) | set(KEYS)
    got = core.render_video(frame, frames, os.path.join(P, "renders", ID + ".mp4"), workers=WORKERS,
                            initializer=_init, keep=keep)
    sheet_idx = core.sample_indices(N, 12)
    sheet = core.contact_sheet([got[k] for k in sheet_idx], cols=4, thumb_w=480, labels=["f%d" % k for k in sheet_idx])
    core.save_image(os.path.join(P, "review", ID + "_sheet.png"), sheet)
    for f in KEYS:
        core.save_image(os.path.join(P, "review", "%s_f%03d.png" % (ID, f)), got[f])
    with open(os.path.join(P, "renders", ID + "_cues.json"), "w") as fh:
        json.dump(cues(), fh, indent=1, ensure_ascii=False)
    print("done %.1fs (%d frames)" % (time.time() - t0, len(frames)))


if __name__ == "__main__":
    main(keys_only="--keys" in sys.argv)
