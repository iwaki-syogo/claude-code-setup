"""S02b - mailbox close-up + face close-up, dusk, 75 frames (0:08.5-0:11.0).

(a) f0-39: the lid is open; the robot's right mitten comes in from the left, pinches the delivery
    notice and pulls it up so 「ご不在連絡票」 reads clearly from f18 to f39.  (Mitten + forearm are
    drawn as cel shapes in the robot's palette / ink - only they are visible in this insert.)
(b) f40-74: the robot's face at dusk (rim light), 'surprised' f42-52, then 'sad' f55-74 with the
    antenna drooping (lag) and the head dipping ~8 deg.  Blurred dusk entrance behind.
"""
from __future__ import annotations

import math
import os
from dataclasses import replace
import sys
import time

import numpy as np
import cv2

P_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if P_ROOT not in sys.path:
    sys.path.insert(0, P_ROOT)

from lib import core, paint, fx  # noqa: E402
from lib import robot as R  # noqa: E402
from lib.sets import house_ext as HX  # noqa: E402
from shots import house_common as HC  # noqa: E402

SHOT, N, PRESET, GLOBAL0 = "S02b", 75, "evening", 255
CUT = 40
KEYS = (8, 30, 62)
RIM = core.hex_rgb("#FFC58A")


# ------------------------------------------------------------------ (a) the mitten insert

INK_R = core.hex_rgb("#3B2E3A")                     # lib.ink INK
CREAM_LIT = core.hex_rgb("#D9CCCB")                 # cream in the house shadow, sky-lit top
CREAM_SH = core.hex_rgb("#C4B4C0")                  # robot.shadow_color(cream)
CREAM_DEEP = core.hex_rgb("#A897A8")
MINT_LIT = core.hex_rgb("#86B8B0")
MINT_SH = core.hex_rgb("#72A5A5")                   # robot.shadow_color(mint)
CHIP = core.hex_rgb("#8E8496")
MIT_RX, MIT_RY = 124.0, 106.0                       # mitten semi-axes (px): ~0.11 m wide at ~2000 px/m
ARM_W = 86.0                                        # forearm half width
ANG = 0.14                                          # fingers point right, a little down
PULL_CM = 11.5
TIP_LOCAL = (0.64, 0.60)                            # pinch point on the mitten (x rx, x ry): lower front


def slip_corner():
    q = np.array(_S["mlay"]["slip"]["rest_quad_px"])
    return q[0] + (q[1] - q[0]) * 0.04 + (q[3] - q[0]) * 0.02


def hand_track(f):
    """(pinch point px, slip lift cm, squeeze 0..1) for frame f (drawings on twos)."""
    d = (f // 2) * 2
    pull = np.array(_S["mlay"]["slip"]["pull_px_per_cm"])
    grip = slip_corner()
    start = grip + np.array([-820.0, 260.0])
    if d < 12:                                       # reach in from the left, arcing over the box edge
        t = HC.ease_io(d / 12.0, 2.4)
        p = start + (grip - start) * t + np.array([0.0, -90.0 * math.sin(math.pi * t)])
        return p, 0.0, 0.0
    if d < 16:                                       # pinch (squeeze, settle 3 px)
        return grip + np.array([0.0, 3.0]), 0.0, (d - 11) / 5.0
    if d < 26:                                       # pull straight up its own plane
        t = HC.ease_io((d - 16) / 10.0, 2.0)
        cm = PULL_CM * t
        return grip + pull * cm + np.array([0.0, 3.0]), cm, 1.0
    over = 0.6 * math.exp(-(d - 26) / 3.0) * math.cos((d - 26) * 1.1)
    return grip + pull * (PULL_CM + over) + np.array([0.0, 3.0]), PULL_CM + over, 1.0


def _ell(cx, cy, rx, ry, rot=0.0, n=56):
    th = np.linspace(0, 2 * np.pi, n, endpoint=False)
    pts = np.stack([np.cos(th) * rx, np.sin(th) * ry], 1)
    c, s_ = math.cos(rot), math.sin(rot)
    return pts @ np.array([[c, s_], [-s_, c]]) + np.array([cx, cy])


def draw_mitten(img, tip, squeeze):
    """Cel mitten + mint forearm (robot palette, house-shadow tones, warm rim on the upper-left)."""
    H, W = img.shape[:2]
    L = HX.Layer((H, W))
    ca, sa = math.cos(ANG), math.sin(ANG)
    Rm = np.array([[ca, -sa], [sa, ca]])
    rx, ry = MIT_RX * (1 - 0.05 * squeeze), MIT_RY * (1 + 0.03 * squeeze)
    c = np.asarray(tip, np.float64) - np.array([rx * TIP_LOCAL[0], ry * TIP_LOCAL[1]]) @ Rm.T

    def T(p):
        return np.asarray(p, np.float64) @ Rm.T + c

    wrist = T([-rx * 0.80, ry * 0.42])               # the forearm enters the mitten at its lower-left
    elbow = wrist + np.array([-540.0, 230.0])         # the short robot reaches up from the lower left
    dv = wrist - elbow
    dv = dv / (np.linalg.norm(dv) + 1e-6)
    n = np.array([dv[1], -dv[0]])                    # up side of the arm (toward the sun)
    w0, w1 = ARM_W, ARM_W * 0.86                      # slight taper toward the wrist
    arm = np.array([elbow + n * w0, wrist + n * w1, wrist - n * w1, elbow - n * w0])
    HX.fill(L, arm, MINT_SH)
    HX.fill(L, np.array([elbow + n * w0, wrist + n * w1, wrist + n * w1 * 0.45, elbow + n * w0 * 0.45]), MINT_LIT)
    HX.fill_line(L, np.array([elbow + n * w0 * 0.90, wrist + n * w1 * 0.88]), 6.0, RIM, 0.8)
    body = T(_ell(0, 0, rx, ry))
    th_c = (rx * 0.36, ry * 0.66)                    # thumb: front-lower, wraps the card corner
    thumb = T(_ell(th_c[0], th_c[1], rx * 0.36, ry * (0.27 - 0.04 * squeeze), 0.45))
    HX.fill(L, body, CREAM_SH)
    # sky-lit cap on the upper part of the body (cel split)
    cap = T(_ell(-rx * 0.12, -ry * 0.46, rx * 0.84, ry * 0.52))
    mb = paint.poly_mask((H, W), [body])
    mc = paint.poly_mask((H, W), [cap]) * mb
    ys, xs = np.nonzero(mc > 0.01)
    if len(ys):
        bb = (int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1)
        L.put(mc[bb[1]:bb[3], bb[0]:bb[2]], bb, CREAM_LIT, opacity=0.95)
    # two worn chips near the contour (kept off-centre so they never read as a face)
    for (u, v, r_) in ((0.70, -0.52, 5.0), (-0.20, 0.86, 4.0)):
        HX.fill(L, T(_ell(u * rx, v * ry, r_ * 1.6, r_, 0.9)), CHIP, opacity=0.8)
    HX.fill(L, thumb, CREAM_SH)
    HX.fill(L, T(_ell(th_c[0] - rx * 0.04, th_c[1] - ry * 0.10, rx * 0.26, ry * 0.12, 0.45)), CREAM_LIT, opacity=0.9)
    # warm rim on the upper-left contour (sun side)
    th = np.linspace(math.radians(160), math.radians(275), 22)
    HX.fill_line(L, T(np.stack([np.cos(th) * rx * 0.965, np.sin(th) * ry * 0.965], 1)), 7.0, RIM, 0.9, taper=0.6)
    # cuff: the forearm end overlaps the mitten (rounded end of the mint capsule)
    cuff_c = wrist + dv * 6.0
    cuff = _ell(cuff_c[0], cuff_c[1], w1 * 0.40, w1 * 1.0, math.atan2(dv[1], dv[0]))
    HX.fill(L, cuff, MINT_SH)
    HX.fill(L, np.array([wrist + n * w1, wrist + n * w1 * 0.45, cuff_c + n * w1 * 0.45 + dv * 10, cuff_c + n * w1 * 0.95 + dv * 6]), MINT_LIT)
    # ink
    HX.fill_line(L, np.array([elbow + n * w0, wrist + n * w1]), 4.0, INK_R, 0.95)
    HX.fill_line(L, np.array([elbow - n * w0, wrist - n * w1]), 4.4, INK_R, 0.95)
    HX.fill_line(L, np.vstack([body, body[:1]]), 4.2, INK_R, 0.95)
    HX.fill_line(L, np.vstack([cuff[14:44]]), 3.6, INK_R, 0.9)
    HX.fill_line(L, np.vstack([thumb, thumb[:1]]), 3.4, INK_R, 0.95)
    return core.over(img, L.rgba())


def cam_a(f):
    """Locked at first, then a push-in onto the card as it comes up (f12-28)."""
    t = HC.ease_io((f - 12) / 16.0, 2.2)
    cx = 1040.0 + (1110.0 - 1040.0) * t + 6.0 * max(0, f - 28) / 11.0
    cy = 560.0 + (440.0 - 560.0) * t
    return cx, cy, 1.0 + 0.36 * t


def frame_mailbox(f):
    Lm = _S["m"]
    p, cm, sq = hand_track(f)
    img = Lm["wall"][..., :3].copy()
    img = core.over(img, Lm["box_back"])
    img = core.over(img, Lm["lid_070"])
    sl = Lm["slip"]
    if cm:
        dlt = np.array(_S["mlay"]["slip"]["pull_px_per_cm"]) * cm
        M = np.float32([[1, 0, dlt[0]], [0, 1, dlt[1]]])
        sl = core.unpremultiply(cv2.warpAffine(core.premultiply(sl), M, (sl.shape[1], sl.shape[0]),
                                               flags=cv2.INTER_LINEAR))
    img = core.over(img, sl)
    img = core.over(img, Lm["box_front"])
    img = draw_mitten(img, p, sq)
    return HC.view(img, *cam_a(f))


# ------------------------------------------------------------------ (b) the face close-up

FACE_DRAWS = [40, 42, 44, 46, 53, 55, 57, 59, 61, 63, 65, 67, 69, 71]


def face_spec(f0):
    if f0 < 42:
        return dict(expr="neutral", mix_to=None, mix=0.0, dip=4.0, jerk=0.0, droop=0.0, glow=1.0)
    if f0 < 53:
        jerk = {42: -7.0, 44: -4.5}.get(f0, -5.0)
        return dict(expr="surprised", mix_to=None, mix=0.0, dip=0.0, jerk=jerk, droop=0.0, glow=1.35)
    if f0 < 55:
        return dict(expr="surprised", mix_to="sad", mix=0.5, dip=2.0, jerk=-2.0, droop=0.3, glow=1.0)
    t = HC.ease_io(min(1.0, (f0 - 55) / 10.0))
    return dict(expr="sad", mix_to=None, mix=0.0, dip=8.0 * t + 1.0, jerk=0.0, droop=0.35 + 0.6 * t, glow=0.85)


def face_pose(sp):
    p = R.pose_stand()
    p.root_rot = (0.0, 0.0, 0.0)
    p.set("torso", pitch=2.0 + 0.5 * sp["dip"], roll=-2)
    p.set("neck", pitch=1.0 + 0.3 * sp["dip"])
    p.set("head", pitch=sp["dip"] + sp["jerk"], roll=4.0 - 0.3 * sp["dip"], yaw=6)
    return p


def face_light():
    """The set's dusk light, cheated toward the back for the close-up: the face sits in the
    house-shadow lavender and the sun only draws a warm crescent along the upper-left contour."""
    base = HC.light_for("dusk")
    d = np.array([-0.70, 0.36, -0.62])
    d = tuple(float(v) for v in d / np.linalg.norm(d))
    return replace(base, direction=d, rim_dir=d, rim_width=0.020, rim_gain=1.25)


def face_cam():
    return R.Camera(scale=1500.0, target=(0.0, 0.80, 0.0), center=(1010.0, 520.0), size=(1920, 1080), yaw=-24.0, pitch=4.0)


def _face_draw(i):
    f0 = FACE_DRAWS[i]
    sp = face_spec(f0)
    lt = _S["light"]
    face = R.Face(sp["expr"], mix_to=sp["mix_to"], mix=sp["mix"], eye_glow=sp["glow"],
                  eyelid=0.15 if sp["expr"] == "sad" else 0.0, look=(0.05, -0.45))
    bend = 0.0
    if f0 >= 55:
        # droop with a little lagged overshoot
        bend = 9.0 * math.exp(-(f0 - 55) / 6.0) * math.sin((f0 - 55) / 2.2)
    sec = R.Secondary(antenna_droop=sp["droop"], antenna_bend=(bend + (6.0 if f0 in (42, 44) else 0.0), 0.0))
    fr = R.render(face_pose(sp), face_cam(), lt, face=face, sec=sec, drawing_index=10 + i)
    return dict(rgba=fr.rgba.astype(np.float16), emi=fr.emissive.astype(np.float16))


def frame_face(f):
    k = 0
    for i, s in enumerate(FACE_DRAWS):
        if f >= s:
            k = i
    dr = _S["faces"][k]
    img = _S["face_bg"].copy()
    rgba = dr["rgba"].astype(np.float32)
    img = img * (1 - rgba[..., 3:4]) + rgba[..., :3] * rgba[..., 3:4]
    img = np.clip(img + dr["emi"].astype(np.float32) * 0.12, 0, 1)
    return img


def face_background():
    L = HC.ext("dusk").L
    can = L["sky"][..., :3].copy()
    for nm in ("far", "fence", "interior", "house", "door_panel", "mailbox_lid_070", "ground", "plants"):
        can = core.over(can, L[nm])
    v = HC.view(can, 1060.0, 560.0, 1.9)
    v = fx.dof_blur(v, 16.0)
    return v.astype(np.float32)


# ------------------------------------------------------------------ driver

_S = {}


def _init(faces, m, mlay, face_bg):
    _S["faces"], _S["m"], _S["mlay"], _S["face_bg"] = faces, m, mlay, face_bg


def _init_face(light):
    _S["light"] = light


def render_frame(f):
    out = frame_mailbox(f) if f < CUT else frame_face(f)
    return fx.finish(out, PRESET, GLOBAL0 + f, out_uint8=True)


def cues():
    return [{"frame": 2, "sfx": "paper_bag_short_2"}, {"frame": 14, "sfx": "paper_slip"},
            {"frame": 42, "sfx": "eyelid_shutter_1"}, {"frame": 55, "sfx": "robot_beep_sad"},
            {"frame": 56, "sfx": "servo_whirr_2"}]


def main(argv):
    t0 = time.time()
    m = paint.load_layers("mailbox_dusk")
    mlay = m.pop("layout")
    if "--still-a" in argv:
        _S["m"], _S["mlay"] = m, mlay
        for f in [int(a) for a in argv[argv.index("--still-a") + 1:]]:
            core.save_image(os.path.join(HC.REVIEW, f"{SHOT}_test_f{f:04d}.png"), render_frame(f))
        return
    faces = list(core.render_frames(_face_draw, list(range(len(FACE_DRAWS))), workers=4,
                                    initializer=_init_face, initargs=(face_light(),)))
    print(SHOT, "face drawings %.1fs" % (time.time() - t0), flush=True)
    fbg = face_background()
    _init(faces, m, mlay, fbg)
    if "--still" in argv:
        for f in [int(a) for a in argv[argv.index("--still") + 1:]]:
            core.save_image(os.path.join(HC.REVIEW, f"{SHOT}_test_f{f:04d}.png"), render_frame(f))
        return
    keep = set(core.sample_indices(N, 12)) | set(KEYS)
    got = core.render_video(render_frame, list(range(N)), os.path.join(HC.RENDERS, f"{SHOT}.mp4"), workers=4,
                            initializer=_init, initargs=(faces, m, mlay, fbg), keep=keep)
    HC.write_review(SHOT, got, N, KEYS)
    HC.write_cues(SHOT, cues(), {"frames": N, "global_start_frame": GLOBAL0, "cut": CUT,
                                 "readable_slip": [18, 39], "expressions": {"surprised": [42, 52], "sad": [55, 74]}})
    print(SHOT, "done %.1fs" % (time.time() - t0), flush=True)


if __name__ == "__main__":
    main(sys.argv[1:])
