"""S09 - veranda at magic hour, 270 frames (1:11.0-1:20.0).

The robot sits on the engawa edge (3/4 back), the parcel beside it, the white-eye on its head.
Slow pull-back + slight upward tilt (f0-165, ease in/out).  Legs swing slowly (on twos), f60-80
the head tilts up toward the first star.  Town lights twinkle, the wind chime sways.
Title f75-150 「荷物に、」/「予定を合わせない。」, then f150-165 crossfade to the clean off-white card
with the wordmark, held to f269 (no grain / grade on the card).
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
from lib import robot as R  # noqa: E402
from lib import bird as B  # noqa: E402
from lib.sets import house_ext as HX  # noqa: E402
from shots import house_common as HC  # noqa: E402

SHOT, N, PRESET, GLOBAL0 = "S09", 270, "finale", 2130
CARD0, CARD1 = 150, 165
T_IN, T_OUT = 75, 150
KEYS = (40, 120, 200)
SEAT_H = 0.45
CW, CH = HX.VW, HX.VH
CARD_RGB = core.hex_rgb("#fafaf9")


SEAT_PX = (HX.V_SEAT[0], float(HX._edge_y(HX.V_SEAT[0])) - 12.0)


def vcam():
    return R.Camera(scale=HX.V_PXM, target=(0.0, SEAT_H, 0.06), center=SEAT_PX, size=(CW, CH), yaw=152.0, pitch=11.0)


def vlight():
    d = tuple(float(v) for v in HC.GC._norm((0.15, 0.20, 1.0)))
    return R.Light(direction=d, key="#F2A86B", key_tint=0.9, key_gain=0.95, shadow="#3A3D6E", shadow_tint=0.5,
                   shadow_gain=0.86, rim_color="#F7B27A", rim_dir=d, rim_width=0.016, rim_gain=1.2)


def head_up(f):
    """0..1 tilt toward the star, f60-80 with a small overshoot, then held."""
    if f < 60:
        return 0.0
    t = (f - 60) / 20.0
    return float(core.overshoot_settle(min(1.0, t), amount=0.06, cycles=1.0, decay=5.0)) if t < 1 else 1.0


def make_pose(d):
    f = 2 * d
    p = R.pose_sit_step(SEAT_H)
    ph = 2 * math.pi * f / 64.0
    for s, sg in (("L", 1.0), ("R", -1.0)):
        p.set("knee_" + s, pitch=80 + 11 * sg * math.sin(ph))
        p.set("ankle_" + s, pitch=4 + 5 * sg * math.sin(ph - 0.6))
    u = head_up(f)
    p.set("torso", pitch=7 - 4 * u)
    p.set("neck", pitch=2 - 6 * u)
    p.set("head", pitch=4 - 20 * u, yaw=-10 * u, roll=2 + 3 * u)
    return p


def parcel_prop():
    return R.Prop("parcel", attach="world", offset=(-0.46, SEAT_H + 0.088, -0.04), rot=(0, 18, 0), size=(0.115, 0.088, 0.082))


N_DRAW = CARD1 // 2 + 1


def secondaries():
    pts, heads = [], []
    for f in range(CARD1 + 1):
        p = make_pose(f // 2)
        W = p.fk()
        pts.append(W["antenna"][1] + W["antenna"][0] @ np.array([0, 0.12, 0]))
        heads.append(W["head"][0])
    lag = R.spring_lag(np.array(pts), stiffness=60.0, damping=6.0)
    return [R.lag_to_secondary(lag[2 * d], heads[2 * d], gain_antenna=200.0, gain_scarf=2.0,
                               base=R.Secondary(scarf_wind=(0.25, 0.05, -0.2), scarf_flutter=0.25, scarf_phase=0.4 * d))
            for d in range(N_DRAW)]


_S = {}


def _draw(d):
    if "secs" not in _S:
        _S["secs"] = secondaries()
    fr = R.render(make_pose(d), vcam(), vlight(), face=R.Face("happy", eye_glow=0.8), sec=_S["secs"][d],
                  props=[parcel_prop()], drawing_index=1 + d, nest=0.0)
    x0, y0, x1, y1 = fr.bbox
    cam = vcam()
    r_, u_, f_ = cam.basis()
    yy, xx = np.mgrid[y0:y1, x0:x1].astype(np.float64)
    D = fr.depth[y0:y1, x0:x1].astype(np.float64)
    ok = np.isfinite(D)
    D = np.where(ok, D, 20.0)
    P = (np.asarray(cam.target)[None, None, :] + ((xx - cam.center[0]) / cam.scale)[..., None] * r_
         - ((yy - cam.center[1]) / cam.scale)[..., None] * u_ + (D - 20.0)[..., None] * f_)
    hide = ok & (P[..., 1] < SEAT_H - 0.01) & (P[..., 2] > 0.07)
    rgba = fr.rgba[y0:y1, x0:x1].copy()
    hm = cv2.dilate(hide.astype(np.uint8), np.ones((3, 3), np.uint8), iterations=3).astype(np.float32)
    # ink lines have no depth: also drop thin line pixels just below the seat line that touch hidden fill
    below = (yy > SEAT_PX[1] + 6.0)
    hm = np.maximum(hm, (below & ~ok).astype(np.float32))
    rgba[..., 3] *= 1.0 - cv2.GaussianBlur(hm, (0, 0), 0.8)
    nest = np.asarray(fr.anchors.get("nest", fr.anchors["head_top"]), np.float64)[:2]
    return dict(x0=x0, y0=y0, rgba=rgba.astype(np.float16),
                emi=fr.emissive[y0:y1, x0:x1].astype(np.float16), nest=nest.tolist())


def _init(drawings, L):
    _S["drawings"] = drawings
    _S["L"] = L
    lights = L["layout"]["town_lights"]
    idx = np.full((CH, CW), -1, np.int32)
    for i, li in enumerate(lights):
        x, y, w, h = li["x"], li["y"], li["w"], li["h"]
        xa, xb = int(max(0, x - w / 2 - 2)), int(min(CW, x + w / 2 + 3))
        ya, yb = int(max(0, y - h / 2 - 2)), int(min(CH, y + h / 2 + 3))
        idx[ya:yb, xa:xb] = i
    _S["lidx"] = idx
    r = core.rng("s09", "twinkle")
    _S["tw"] = (r.uniform(40, 110, len(lights)), r.uniform(0, 2 * np.pi, len(lights)), r.uniform(0.0, 0.28, len(lights)))
    _S["title"] = title_layer()
    _S["card"] = card_frame()
    _S["shadow"] = None


def title_layer():
    """Two centred lines on a transparent 1920x1080 frame (+ soft dark shadow)."""
    out = np.zeros((1080, 1920, 4), np.float32)
    lines = ["荷物に、", "予定を合わせない。"]
    size = 92
    imgs = [HX.text_image(t, size, core.hex_rgb("#FFF6E8"), weight=700, pad=12) for t in lines]
    y = 205
    for k, im in enumerate(imgs):
        h, w = im.shape[:2]
        x = (1920 - w) // 2
        # soft dark shadow
        sh = np.zeros_like(im)
        sh[..., :3] = core.hex_rgb("#1A1830")
        sh[..., 3] = cv2.GaussianBlur(im[..., 3], (0, 0), 7) * 0.55
        core.over_at(out, sh, x, y + 4)
        core.over_at(out, im, x, y)
        y += h + 18
    return out


def card_frame():
    c = np.empty((1080, 1920, 3), np.float32)
    c[...] = CARD_RGB
    wm = core.load_image(os.path.join(P_ROOT, "assets", "logo", "wordmark_hd.png"))
    w = 760
    h = int(round(wm.shape[0] * w / wm.shape[1]))
    wm = cv2.resize(wm, (w, h), interpolation=cv2.INTER_AREA)
    core.over_at(c, wm, (1920 - w) // 2, (1080 - h) // 2)
    return c


def twinkle(L, f):
    d = f // 2
    T, ph, amp = _S["tw"]
    fac = 1.0 - amp * (0.5 + 0.5 * np.sin(2 * np.pi * (2 * d) / T + ph))
    idx = _S["lidx"]
    m = np.where(idx >= 0, fac[np.maximum(idx, 0)], 1.0).astype(np.float32)
    lt = L["town_lights"].copy()
    lt[..., 3] *= m
    return lt


def cam_at(f):
    t = HC.ease_io(min(1.0, f / float(CARD1)), 2.0)
    sx, sy = SEAT_PX
    c0 = np.array([sx + 0.14 * 1920, sy - 0.22 * 1080])
    c1 = np.array([CW / 2.0, CH / 2.0])
    z0, z1 = 1.0, 1920.0 / CW
    c = c0 + (c1 - c0) * t
    z = z0 + (z1 - z0) * t
    # keep the crop inside the canvas
    hw, hh = 960 / z, 540 / z
    c[0] = np.clip(c[0], hw, CW - hw); c[1] = np.clip(c[1], hh, CH - hh)
    return c[0], c[1], z


def scene_canvas(f):
    L = _S["L"]
    can = L["sky"][..., :3].copy()
    can = core.over(can, L["sea_town"])
    can = core.over(can, twinkle(L, f))
    can = core.over(can, L["garden"])
    can = core.over(can, L["veranda"])
    dr = _S["drawings"][min(f, CARD1) // 2]
    rgba = dr["rgba"].astype(np.float32)
    h, w = rgba.shape[:2]
    x0, y0 = dr["x0"], dr["y0"]
    # soft contact pool under the barrel + a faint shadow falling toward us (light from the horizon)
    sx, sy = SEAT_PX
    pool = np.zeros((CH, CW), np.float32)
    cv2.ellipse(pool, (int(sx + 4), int(sy - 10)), (120, 26), -5, 0, 360, 1.0, -1, cv2.LINE_AA)
    cv2.ellipse(pool, (int(sx - 60), int(sy + 40)), (150, 46), -12, 0, 360, 0.55, -1, cv2.LINE_AA)
    pool = cv2.GaussianBlur(pool, (0, 0), 16) * (np.arange(CH)[:, None] > HX._edge_y(np.arange(CW))[None, :] - 18)
    can *= (1 - 0.40 * np.clip(pool, 0, 1)[..., None] * np.array([1.0, 1.0, 0.75], np.float32))
    HC.paste_rgba(can, rgba, x0, y0)
    # bird on the head (on twos, an occasional head turn)
    d = min(f, CARD1) // 2
    pose = "head_turn" if (d // 9) % 4 == 2 else "perch"
    brd, info = B.draw_bird(pose, size_px=56, drawing_index=d, facing=1)
    fx_, fy_ = info["foot"]
    nx, ny = dr["nest"]
    HC.paste_rgba(can, brd, int(round(nx - fx_)), int(round(ny - fy_)) + 2)
    can = core.over(can, L["eaves"])
    sw = 3.2 * math.sin(2 * math.pi * f / 96.0) + 1.0 * math.sin(2 * math.pi * f / 41.0)
    st = 7.5 * math.sin(2 * math.pi * (f - 7) / 96.0) + 2.5 * math.sin(2 * math.pi * f / 33.0)
    fl = 0.5 + 0.5 * math.sin(2 * math.pi * f / 27.0)
    can = core.over(can, HX.render_furin(sw, st, fl))
    return np.clip(can, 0, 1)


def render_frame(f):
    if f >= CARD1:
        return core.to_uint8(_S["card"])
    can = scene_canvas(hold(f))
    cx, cy, z = cam_at(f)
    out = HC.view(can, cx, cy, z)
    out = fx.finish(out, PRESET, GLOBAL0 + f)
    # title (clean, after the finish)
    if T_IN <= f < T_OUT:
        a_in = min(1.0, (f - T_IN) / 12.0)
        a_out = min(1.0, (T_OUT - f) / 12.0)
        a = HC.ease_io(min(a_in, a_out))
        dy = int(round(6 * (1 - HC.ease_io(a_in))))
        tl = _S["title"]
        sh = np.roll(tl, -dy, axis=0)
        out = core.over(out, sh, opacity=a)
    if f >= CARD0:
        t = HC.ease_io((f - CARD0) / float(CARD1 - CARD0))
        out = out * (1 - t) + _S["card"] * t
    return core.to_uint8(out)


def hold(f):
    return f


def cues():
    ev = [{"frame": 0, "sfx": "evening_insects_loop"}, {"frame": 0, "sfx": "sea_waves_loop"},
          {"frame": 0, "sfx": "town_far_loop"},
          {"frame": 18, "sfx": "furin_1"}, {"frame": 104, "sfx": "furin_2"}, {"frame": 196, "sfx": "furin_3"},
          {"frame": 44, "sfx": "mejiro_call_2"}, {"frame": 66, "sfx": "servo_whirr_1"}]
    return ev


def main(argv):
    t0 = time.time()
    L = paint.load_layers("veranda_dusk")
    if "--still" in argv:
        fs = [int(a) for a in argv[argv.index("--still") + 1:]]
        need = sorted({min(f, CARD1) // 2 for f in fs})
        got_d = dict(zip(need, core.render_frames(_draw, need, workers=4)))
        drawings = [got_d[min(need, key=lambda n: abs(n - d))] for d in range(N_DRAW)]
    else:
        drawings = list(core.render_frames(_draw, list(range(N_DRAW)), workers=4))
    print(SHOT, "drawings", len(drawings), "%.1fs" % (time.time() - t0), flush=True)
    _init(drawings, L)
    if "--still" in argv:
        for f in [int(a) for a in argv[argv.index("--still") + 1:]]:
            core.save_image(os.path.join(HC.REVIEW, f"{SHOT}_test_f{f:04d}.png"), render_frame(f))
        return
    keep = set(core.sample_indices(N, 12)) | set(KEYS)
    got = core.render_video(render_frame, list(range(N)), os.path.join(HC.RENDERS, f"{SHOT}.mp4"), workers=4,
                            initializer=_init, initargs=(drawings, L), keep=keep)
    HC.write_review(SHOT, got, N, KEYS)
    HC.write_cues(SHOT, cues(), {"frames": N, "global_start_frame": GLOBAL0,
                                 "title": {"in": T_IN, "out": T_OUT}, "card": {"crossfade": [CARD0, CARD1], "hold_to": N - 1}})
    print(SHOT, "done %.1fs" % (time.time() - t0), flush=True)


if __name__ == "__main__":
    main(sys.argv[1:])
