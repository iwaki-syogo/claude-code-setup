"""S08a - entrance (outside), sunset of the red day, 105 frames (1:00.0-1:03.5).

Light (lib/sets/house_ext.py SUNSET_SHADE): the low sun from the front-left is cut by the houses
across the lane - the street and the lower facade sit in cool violet shade, one warm shaft through a
gap falls on the door's left panel.  The robot walks out of the shade into the shaft and stops there.
Robot: two passes per drawing (sun-lit: warm key with a low tint so the mint stays mint, blue-teal
shade side, hot low-sun rim / shade: cool sky only), mixed per pixel by the same sun visibility (robot
pixels unprojected with their depth).  The BG door panel is a lit + a shaded pass mixed by the static
visibility, so the light stays put while the panel slides.  Grade: GRADE (no global orange shift;
violet lift in the shadows, warm gain only in the highlights).

f0-37   walks in from the left: walk drawings on twos with the stance foot locked to the ground
        (root = planted foot - its offset in the pose); the last steps get shorter while it curves
        toward the camera; settle f38-40 (lean overshoot, antenna + scarf lag).
f40-47  lifts the phone (both mittens, IK); the display lights.
f48-77  INSERT (2-D cel, like the S02b mitten): the real calendar still in the phone; the robot's cream
        mittens hold it at the lower sides with the thumbs over the edges, mint forearm cuffs below;
        warm key from the left, cool violet shade side, ink.  Slow push toward the
        「11/6(金) 今日 対面受け取り」 row.  The screen is pasted after the grade (crisp, untinted).
f78-89  looks up from the phone, one decisive nod (dip ~11 deg, back up with an overshoot; the antenna
        one beat late).
f90-104 steps round to the door (phone in the left mitten); the right mitten shoves the left panel, it
        glides open, the robot steps into the doorway.

    ./.venv/bin/python shots/s08a.py [--still f f f]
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

from lib import core, fx, paint  # noqa: E402
from lib import robot as R  # noqa: E402
from lib.sets import house_ext as HX  # noqa: E402
from shots import house_common as HC  # noqa: E402
from shots import genkan_common as GC  # noqa: E402

F32 = np.float32
SHOT, N, VERSION, GLOBAL0 = "S08a", 105, "sunset", 1800
GRADE = dict(lift="#46406A", lift_amt=0.16, gain="#FFCFA6", gain_amt=0.12, sat=1.05, contrast=1.05, expo=1.0,
             warm=0.0)
STOP = (0.80, 4.16)
INS0, INS1 = 48, 78
KEYS = (24, 62, 100)
CAM = (1600.0, 700.0, 1.45)
PUSH = (1.08, 0.56, HX.ZW + 0.024)               # mitten on the left panel's frame (below the 引手)
DOOR = {98: 0.12, 100: 0.26, 102: 0.45, 104: 0.62}
SF_GAIN, SF_CLIP = 1.15, 0.95                    # robot cast shadow = the sun's share of the BG light
UI = os.path.join(P_ROOT, "assets", "ui", "scene4_calendar-spend.png")
LINE_FRAC = 0.586                                # 「11/6(金) 今日 対面受け取り」 row, fraction of the screen height
INK = core.hex_rgb("#3B2E3A")

OFF0, ROT0 = np.array([0.0, 0.07, 0.17]), np.array([-12.0, 0.0, 0.0])
OFF1, ROT1 = np.array(R.PHONE_UP["offset"]), np.array(R.PHONE_UP["rot"])
OFF_1H, ROT_1H = np.array([0.075, 0.12, 0.215]), np.array([-30.0, 18.0, 0.0])   # one-hand hold (left)
GRIP_SIDE = (0.052, -0.020, -0.012)
YAW_STOP = 60.0
CYCLE = 6                                        # walk drawings per cycle
LEGS = ("hip_L", "knee_L", "ankle_L", "hip_R", "knee_R", "ankle_R")


def to_robot(P_bg, root_xz):
    P = np.asarray(P_bg, np.float64)
    return np.array([P[0] - root_xz[0], P[1], -(P[2] - root_xz[1])])


# ------------------------------------------------------------------ lights

def sun_toward():
    return tuple(float(v) for v in -GC._norm(GC.bg_dir_to_robot(HC.ext(VERSION).sun_dir)))


def light_lit():
    td = sun_toward()
    return R.Light(direction=td, key="#FFC29A", key_tint=0.40, key_gain=1.08, shadow="#4E5A9C", shadow_tint=0.40,
                   shadow_gain=0.92, rim_color="#FF9A58", rim_dir=td, rim_width=0.022, rim_gain=1.5)


def light_shade():
    """In the neighbours' shade only the cool sky lights the robot (soft, from above-front)."""
    return R.Light(direction=(-0.25, 0.90, 0.36), key="#9AA2D8", key_tint=0.80, key_gain=0.80, shadow="#4E5A9C",
                   shadow_tint=0.45, shadow_gain=0.82)


# ------------------------------------------------------------------ poses

def walk_pose(a, stride_deg):
    """R.pose_walk with a continuous cycle angle a (the 8-drawing cycle is a = 2*pi*k/8)."""
    s = math.sin(a)
    p = R.Pose()
    p.root_pos = np.array([0.0, R.PELVIS_STAND_Y + 0.012 * abs(math.cos(a)) - 0.006, 0.0])
    p.root_rot = (4.0 * s, 2.0, 5.0 * s)
    p.set("torso", pitch=4, roll=-2.5 * s)
    p.set("head", pitch=-1 + 2.0 * math.cos(2 * a), roll=-3.0 * s, yaw=-3 * s)
    hipL, hipR = -stride_deg * s, stride_deg * s
    kneeL = 22 * max(0.0, math.sin(a + math.pi / 2)) * (1 if s > -0.2 else 0.4)
    kneeR = 22 * max(0.0, math.sin(a - math.pi / 2)) * (1 if s < 0.2 else 0.4)
    p.set("hip_L", pitch=hipL, roll=2)
    p.set("hip_R", pitch=hipR, roll=2)
    p.set("knee_L", pitch=kneeL)
    p.set("knee_R", pitch=kneeR)
    p.set("ankle_L", pitch=-(hipL + kneeL) * 0.8)
    p.set("ankle_R", pitch=-(hipR + kneeR) * 0.8)
    p.set("shoulder_L", pitch=16 * s, roll=10)
    p.set("shoulder_R", pitch=-16 * s, roll=10)
    p.set_both("elbow", pitch=-16)
    p.stand_on(0.0)
    return p


def phone_pose(u, yaw, head_pitch=14.0, one_hand=0.0, lean=0.0):
    """Stand, phone held at chest height (u 0 -> 1 lifts it from the belly); one_hand 0 -> 1 moves it to
    a left-mitten-only hold at the left side (frees the right arm)."""
    p = R.pose_stand()
    p.root_rot = (yaw, 0.0, p.root_rot[2])
    p.set("torso", pitch=1.5 + 1.5 * u + lean, roll=-4.5 * (1 - u))
    p.set("neck", pitch=4.0 * u)
    p.set("head", pitch=-2.0 + (head_pitch + 2.0) * u, yaw=-3, roll=3)
    W = p.fk()
    Rt, tt = W["torso"]
    off = OFF0 + (OFF1 - OFF0) * u
    rot = ROT0 + (ROT1 - ROT0) * u
    off = off + (OFF_1H - off) * one_hand
    rot = rot + (ROT_1H - rot) * one_hand
    Rph = R.euler(*rot)
    for s, sx in (("L", 1), ("R", -1)):
        if s == "R" and one_hand > 0.5:
            continue
        edge = off + Rph @ np.array([GRIP_SIDE[0] * sx, GRIP_SIDE[1], GRIP_SIDE[2]])
        p.reach(s, tt + Rt @ edge, pole=Rt @ np.array([0.9 * sx, -0.4, -0.3]))
        p.set("wrist_" + s, pitch=-10, yaw=-55, roll=-8)
    prop = R.Prop("phone", attach="torso", offset=tuple(float(v) for v in off), rot=tuple(float(v) for v in rot))
    return p, prop


def with_legs(p, legs_from):
    for j in LEGS:
        p.rot[j] = legs_from.rot[j].copy()
    p.root_pos = np.array([p.root_pos[0], legs_from.root_pos[1], p.root_pos[2]])
    return p


def timeline():
    """(start_frame, spec) per drawing, without roots (solved by lock_feet)."""
    out = []
    for k in range(15):                          # quick happy steps: 6 drawings per cycle, on twos
        out.append((2 * k, dict(kind="walk", a=2 * math.pi * k / CYCLE, stride=44.0, yaw=98.0)))
    for k, (st, yw) in zip((15, 16, 17), ((28.0, 90.0), (20.0, 78.0), (11.0, 66.0))):
        out.append((2 * k, dict(kind="walk", a=2 * math.pi * k / CYCLE, stride=st, yaw=yw)))
    out.append((36, dict(kind="phone", u=0.0, yaw=YAW_STOP, lean=4.5)))
    out.append((38, dict(kind="phone", u=0.0, yaw=YAW_STOP, lean=-1.2)))
    for f, u, ln in ((40, 0.15, 0.0), (42, 0.50, 0.0), (44, 0.85, 0.0), (46, 1.0, 0.0)):
        out.append((f, dict(kind="phone", u=u, yaw=YAW_STOP, lean=ln)))
    out.append((INS0, dict(kind="insert")))
    for f, hp, tl in ((78, 14.0, 0.0), (80, 3.0, 0.0), (82, 2.0, 0.0), (84, 15.5, 3.0), (86, -3.5, -1.0), (88, 1.5, 0.0)):
        out.append((f, dict(kind="phone", u=1.0, yaw=YAW_STOP, head=hp, nod=f, lean=tl)))
    out.append((90, dict(kind="turn", a=2 * math.pi * 2 / 8, stride=18.0, yaw=112.0, one=0.6)))
    out.append((92, dict(kind="turn", a=2 * math.pi * 6 / 8, stride=14.0, yaw=158.0, one=1.0)))
    out.append((94, dict(kind="door", reach=0.5, push=0.0)))
    out.append((96, dict(kind="door", reach=1.0, push=0.0)))
    out.append((98, dict(kind="door", reach=1.0, push=DOOR[98])))
    out.append((100, dict(kind="door", reach=0.55, push=DOOR[100] - 0.08, lean=4.0)))
    out.append((102, dict(kind="step", a=2 * math.pi * 1 / 8, stride=20.0)))
    out.append((104, dict(kind="step", a=2 * math.pi * 2 / 8, stride=22.0)))
    return out


TL = timeline()
STARTS = [s[0] for s in TL]


def spec_at(f):
    k = 0
    for i, s in enumerate(STARTS):
        if f >= s:
            k = i
    return k


def door_at(f):
    v = 0.0
    for k in sorted(DOOR):
        if f >= k:
            v = DOOR[k]
    return v


def base_pose(sp):
    """Pose (root at the origin, final yaw) + props + face kwargs for a drawing spec (door push targets
    are added in make_pose once the root is known)."""
    k = sp["kind"]
    if k == "walk":
        p = walk_pose(sp["a"], sp["stride"])
        y, pi, ro = p.root_rot
        p.root_rot = (sp["yaw"] + y, pi, ro)
        return p, [], dict(screen_on=False)
    if k == "phone":
        p, prop = phone_pose(sp["u"], sp["yaw"], head_pitch=sp.get("head", 14.0), lean=sp.get("lean", 0.0))
        return p, ([prop] if sp["u"] > 0.1 else []), dict(screen_on=sp["u"] > 0.6)
    if k == "turn":
        p, prop = phone_pose(1.0, sp["yaw"], head_pitch=5.0, one_hand=sp["one"])
        with_legs(p, walk_pose(sp["a"], sp["stride"]))
        return p, [prop], dict(screen_on=True)
    if k in ("door", "step"):
        p, prop = phone_pose(1.0, 180.0, head_pitch=6.0, one_hand=1.0, lean=sp.get("lean", 0.0))
        if k == "step":
            with_legs(p, walk_pose(sp["a"], sp["stride"]))
            p.set("torso", pitch=7.0)
        return p, [prop], dict(screen_on=True)
    raise ValueError(k)


def foot_offsets(p):
    """BG (x, z) offsets of both ankles from the root + their heights."""
    q = p.copy()
    q.root_pos = np.array([0.0, q.root_pos[1], 0.0])
    W = q.fk()
    off, hy = {}, {}
    for s in "LR":
        a = W["ankle_" + s][1]
        off[s] = np.array([a[0], -a[2]])
        hy[s] = float(a[1])
    return off, hy


def lock_feet(poses, kinds, start):
    """Root (BG x, z) per drawing so the planted foot never skates: walk/step/turn drawings lock the
    foot that pushes back (the stance foot), stand transitions lock the grounded foot that moved least."""
    roots = [np.asarray(start, np.float64)]
    plants = []
    po, ph = foot_offsets(poses[0])
    prev_s = None
    for i in range(1, len(poses)):
        co, chh = foot_offsets(poses[i])
        d = {s: po[s] - co[s] for s in "LR"}
        yaw = math.radians(poses[i].root_rot[0])
        fwd = np.array([math.sin(yaw), -math.cos(yaw)])
        if kinds[i] in ("walk", "step", "turn"):
            s = max("LR", key=lambda q: float(d[q] @ fwd))
        else:
            cand = [q for q in "LR" if chh[q] < 0.02] or list("LR")
            s = min(cand, key=lambda q: float(np.linalg.norm(d[q])))
        if s != prev_s:
            plants.append(i)
        prev_s = s
        roots.append(roots[-1] + d[s])
        po, ph = co, chh
    return roots, plants


def solve_roots():
    """Roots for every drawing (the insert entry reuses the previous one)."""
    idx = [i for i, (f, sp) in enumerate(TL) if sp["kind"] != "insert"]
    poses = [base_pose(TL[i][1])[0] for i in idx]
    kinds = [TL[i][1]["kind"] for i in idx]
    j_stop = [n for n, i in enumerate(idx) if TL[i][0] == 36][0]
    roots, plants = lock_feet(poses, kinds, (0.0, 0.0))
    shift = np.array(STOP) - roots[j_stop]
    out = [None] * len(TL)
    for n, i in enumerate(idx):
        out[i] = tuple(roots[n] + shift)
    for i in range(len(TL)):
        if out[i] is None:
            out[i] = out[i - 1]
    plant_frames = [TL[idx[n]][0] for n in plants]
    return out, plant_frames


ROOTS, PLANT_FRAMES = solve_roots()


def make_pose(i):
    sp = TL[i][1]
    p, props, fk = base_pose(sp)
    if sp["kind"] == "door":
        root = ROOTS[i]
        W = p.fk()
        rest = W["wrist_R"][1] + W["wrist_R"][0] @ np.array([0, -R.HAND_OFF, 0])
        tgt = to_robot((PUSH[0] + sp["push"], PUSH[1], PUSH[2]), root)
        p.set("torso", pitch=4.0 + sp.get("lean", 0.0), roll=-3.0 * min(1.0, sp["push"] / 0.12),
              yaw=4.0 * min(1.0, sp["push"] / 0.12))
        W2 = p.fk()
        p.reach("R", rest + (tgt - rest) * HC.ease_io(sp["reach"]), pole=W2["torso"][0] @ np.array([-0.9, -0.5, 0.3]))
        p.set("wrist_R", yaw=-70 * sp["reach"], pitch=-10 * sp["reach"])
    return p, props, fk


# ------------------------------------------------------------------ secondary motion

NOD_ANTENNA = {84: -10.0, 86: 14.0, 88: 4.0, 90: -2.0}      # one beat late: back on the dip, forward after


def secondaries():
    pts, heads = [], []
    for f in range(N):
        i = spec_at(f)
        if TL[i][1]["kind"] == "insert":
            i -= 1
        p, _, _ = make_pose(i)
        p.root_pos = np.array([0.0, p.root_pos[1], 0.0])
        W = p.fk()
        tip = W["antenna"][1] + W["antenna"][0] @ np.array([0, 0.12, 0])
        ox, oz = ROOTS[i]
        pts.append([tip[0] + ox, tip[1], oz - tip[2]])
        heads.append(W["head"][0])
    lag = R.spring_lag(np.array(pts), stiffness=55.0, damping=6.5)
    out = []
    for i, f0 in enumerate(STARTS):
        lb = lag[f0]
        sec = R.lag_to_secondary(np.array([lb[0], lb[1], -lb[2]]), heads[f0], gain_antenna=150.0, gain_scarf=3.0)
        if f0 in NOD_ANTENNA:
            sec.antenna_bend = (sec.antenna_bend[0] + NOD_ANTENNA[f0], sec.antenna_bend[1])
        out.append(sec)
    return out


# ------------------------------------------------------------------ wide drawings (two light passes)

_S = {}


def _vis_for(lay):
    """Sun visibility per robot pixel: unproject with the robot depth, test SUNSET_SHADE."""
    dep = lay.depth
    h, w = dep.shape
    valid = np.isfinite(dep)
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float64)
    xx += lay.x0
    yy += lay.y0
    dsafe = np.where(valid, dep, 20.0)
    r, u, fw = lay.cam.basis()
    tgt = np.asarray(lay.cam.target, np.float64)
    P = (tgt[None, None, :] + ((xx - lay.cam.center[0]) / lay.cam.scale)[..., None] * r
         - ((yy - lay.cam.center[1]) / lay.cam.scale)[..., None] * u + (dsafe - 20.0)[..., None] * fw)
    ox, oz = lay.origin
    X, Y, Z = P[..., 0] + ox, P[..., 1], oz - P[..., 2]
    v = HX.sunset_vis(X, Y, Z).astype(F32) * valid
    # ink pixels outside the surface: borrow the visibility of the nearest surface
    wv = cv2.blur(valid.astype(F32), (7, 7))
    vv = cv2.blur(v, (7, 7)) / np.maximum(wv, 1e-4)
    return np.where(valid, v, np.clip(vv, 0, 1)).astype(F32)


def _draw(i):
    if "secs" not in _S:
        _S["secs"] = secondaries()
    f0, sp = TL[i]
    if sp["kind"] == "insert":
        return None
    pose, props, fk = make_pose(i)
    look = (0.0, -0.45) if sp["kind"] == "phone" and sp.get("nod") in (None, 78) else (0.12, 0.0)
    face = R.Face("happy", look=look, **fk)
    di = 1 + (int(round(sp["a"] / (2 * math.pi) * CYCLE)) % CYCLE) if sp["kind"] == "walk" else 20 + i
    root = ROOTS[i]
    lit = HC.robot_drawing(VERSION, root, pose, face=face, sec=_S["secs"][i], props=props, drawing_index=di,
                           light=light_lit(), keep_depth=True)
    sh = HC.robot_drawing(VERSION, root, pose, face=face, sec=_S["secs"][i], props=props, drawing_index=di,
                          light=light_shade(), shadow=False)
    lit.origin = root
    if sh.rgba.shape == lit.rgba.shape and sh.x0 == lit.x0 and sh.y0 == lit.y0:
        v = _vis_for(lit)[..., None]
        a = lit.rgba.astype(F32)
        b = sh.rgba.astype(F32)
        rgb = a[..., :3] * v + b[..., :3] * (1 - v)
        lit.rgba = np.concatenate([rgb, a[..., 3:4]], -1).astype(np.float16)
        lit.vis_mean = float((v[..., 0] * a[..., 3]).sum() / max(1.0, a[..., 3].sum()))
    lit.depth = None
    lit.cam = None
    return lit


def compose(lay, root, door_shift):
    L = HC.ext(VERSION).L
    can = L["sky"][..., :3].copy()
    for k in ("far", "fence", "interior", "house"):
        can = core.over(can, L[k])
    dl, ds = L["door_panel_lit"], L["door_panel_shade"]
    if door_shift:
        px = door_shift * HX.EF / (HX.ZW + 0.03)
        M = np.float32([[1, 0, px], [0, 1, 0]])
        wh = (dl.shape[1], dl.shape[0])
        dl = core.unpremultiply(cv2.warpAffine(core.premultiply(dl), M, wh))
        ds = core.unpremultiply(cv2.warpAffine(core.premultiply(ds), M, wh))
    v = L["door_vis"][..., None]
    can = core.over(can, np.concatenate([dl[..., :3] * v + ds[..., :3] * (1 - v), dl[..., 3:4]], -1))
    can = core.over(can, L["ground"])
    can = core.over(can, L["plants"])
    sf = np.clip(L["sun_frac"][..., :3] * SF_GAIN, 0, SF_CLIP)
    HC.apply_shadow(can, lay, sf)
    HC.contact_pool(can, VERSION, root)
    HC.paste_rgba(can, lay.rgba.astype(F32), lay.x0, lay.y0)
    emi = lay.emissive.astype(F32)
    h, w = emi.shape[:2]
    sub = can[max(0, lay.y0):lay.y0 + h, max(0, lay.x0):lay.x0 + w]
    e = emi[max(0, -lay.y0):max(0, -lay.y0) + sub.shape[0], max(0, -lay.x0):max(0, -lay.x0) + sub.shape[1]]
    sub[...] = np.clip(sub + e * 0.12, 0, 1)
    return np.clip(can, 0, 1)


# ------------------------------------------------------------------ the insert (2-D cel)

C = core.hex_rgb
CREAM_L, CREAM_S, CREAM_D = C("#F7D3B2"), C("#B4A4C6"), C("#9182AE")   # lit / shade / crease (sunset)
MINT_L, MINT_S = C("#A9D2AE"), C("#5F8FA2")
RIM = C("#FF9A58")
CHIP = C("#7F7392")
PHONE, PHONE_RIM, PHONE_SHEEN = C("#262B38"), C("#D8926C"), C("#566082")
S_BASE = 7800.0                                  # px per metre of the phone at the start of the push
ROW_AT = np.array([960.0, 340.0])                # where the key row sits on screen (push anchor)
TILT = math.radians(-4.0)
SW, SH, BW, BH = 0.0325, 0.0675, 0.037, 0.076   # screen / body half sizes (m), as the 3-D prop
Y_ROW = SH - 2 * SH * LINE_FRAC


def ins_zoom(f):
    t = HC.ease_io((f - INS0 - 4) / float(INS1 - INS0 - 6), 1.7)
    return 1.0 + 0.24 * t


def ins_map(f):
    """phone-local metres (x right, y up) -> output px, for frame f (push-in on ones, hands on twos)."""
    z = ins_zoom(f)
    d = (f // 2) * 2
    drift = np.array([2.0 * math.sin(d / 3.8), 1.6 * math.sin(d / 5.1 + 0.6)])
    ca, sa = math.cos(TILT), math.sin(TILT)
    Rm = np.array([[ca, -sa], [sa, ca]])
    row_local = Rm @ np.array([0.0, -Y_ROW]) * S_BASE

    def T(p):
        p = np.asarray(p, np.float64)
        q = p * np.array([1.0, -1.0])
        img = (q @ Rm.T) * S_BASE - row_local + ROW_AT + drift
        return ROW_AT + (img - ROW_AT) * z
    return T, z


def _ell(c, rx, ry, rot=0.0, n=72):
    th = np.linspace(0, 2 * np.pi, n, endpoint=False)
    pts = np.stack([np.cos(th) * rx, np.sin(th) * ry], 1)
    cr, sr = math.cos(rot), math.sin(rot)
    return pts @ np.array([[cr, sr], [-sr, cr]]) + np.asarray(c)


def _rrect(cx, cy, hx, hy, r, n=10):
    pts = []
    for (sx, sy, a0) in ((1, 1, 0), (-1, 1, 90), (-1, -1, 180), (1, -1, 270)):
        ccx, ccy = cx + sx * (hx - r), cy + sy * (hy - r)
        for t in np.linspace(math.radians(a0), math.radians(a0 + 90), n):
            pts.append((ccx + r * math.cos(t), ccy + r * math.sin(t)))
    return np.array(pts)


def _capsule(p0, p1, r, n=24):
    p0, p1 = np.asarray(p0, np.float64), np.asarray(p1, np.float64)
    d = p1 - p0
    a = math.atan2(d[1], d[0])
    pts = [p1 + r * np.array([math.cos(t), math.sin(t)]) for t in np.linspace(a - math.pi / 2, a + math.pi / 2, n)]
    pts += [p0 + r * np.array([math.cos(t), math.sin(t)]) for t in np.linspace(a + math.pi / 2, a + 1.5 * math.pi, n)]
    return np.array(pts)


def _put_mask(L, m, col, opacity=1.0):
    ys, xs = np.nonzero(m > 0.004)
    if not len(ys):
        return
    bb = (int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1)
    L.put(m[bb[1]:bb[3], bb[0]:bb[2]], bb, col, opacity=opacity)


def _cel(L, hw, shape_px, lit_px, lit_col, shade_col, deep_px=None, deep_col=None):
    """Fill a shape with the shade tone, then the lit cel (shape ∩ lit_px), then an optional deep crease."""
    ms = paint.poly_mask(hw, [shape_px])
    _put_mask(L, ms, shade_col)
    if lit_px is not None:
        _put_mask(L, ms * paint.poly_mask(hw, [lit_px]), lit_col)
    if deep_px is not None:
        _put_mask(L, ms * paint.poly_mask(hw, [deep_px]), deep_col, 0.9)
    return ms


MIT_K = 0.66                                     # close-up cheat: the mittens a little smaller than the 3-D ones


def _rot(v, ang):
    c, s_ = math.cos(ang), math.sin(ang)
    return np.array([c * v[0] - s_ * v[1], s_ * v[0] + c * v[1]])


def mitten(L, hw, T, z, side):
    """One mitten (side -1 = left, +1 = right) and its mint forearm, behind the phone.  Returns the
    thumb spec (drawn later, in front of the phone)."""
    sx = float(side)
    k = MIT_K
    mc = np.array([sx * 0.051, -0.049])
    rx, ry = 0.056 * k, 0.064 * k
    rot = sx * math.radians(14.0)                 # long axis leans outward at the bottom
    lw = 4.4 * z
    # forearm: mint capsule leaving the frame at the bottom corner; a darker cuff band (ring seen at an
    # angle -> elliptic seams) just outside the mitten
    fa0 = mc + _rot(np.array([sx * rx * 0.70, -ry * 0.71]), -rot)      # leaves the mitten at its lower outer side
    fa1 = fa0 + np.array([sx * 0.100, -0.085])
    ra = 0.0465 * k
    dfa = (fa1 - fa0) / np.linalg.norm(fa1 - fa0)
    nrm = np.array([-dfa[1], dfa[0]])
    if nrm @ np.array([-1.0, 0.6]) < 0:          # the normal that faces the sun (upper left)
        nrm = -nrm
    arm = np.array([T(p) for p in _capsule(fa0, fa1, ra)])
    ma = paint.poly_mask(hw, [arm])
    _put_mask(L, ma, MINT_S)
    stripe = np.array([T(p) for p in (fa0 + nrm * ra * 1.2 - dfa * ra, fa1 + nrm * ra * 1.2 + dfa * ra,
                                      fa1 + nrm * ra * (0.10 if side < 0 else 0.62) + dfa * ra,
                                      fa0 + nrm * ra * (0.10 if side < 0 else 0.62) - dfa * ra)])
    _put_mask(L, ma * paint.poly_mask(hw, [stripe]), MINT_L if side < 0 else MINT_L * 0.55 + MINT_S * 0.45)
    c0, c1 = fa0 + dfa * 0.010, fa0 + dfa * 0.024
    band = np.array([T(p) for p in (c0 + nrm * ra * 1.1, c1 + nrm * ra * 1.1, c1 - nrm * ra * 1.1, c0 - nrm * ra * 1.1)])
    _put_mask(L, ma * paint.poly_mask(hw, [band]), MINT_S * 0.70)
    _put_mask(L, ma * paint.poly_mask(hw, [band]) * paint.poly_mask(hw, [stripe]), MINT_L * 0.80 if side < 0 else MINT_S * 0.86)
    tt = np.linspace(-math.pi / 2, math.pi / 2, 24)
    for cc, wl, op in ((c0, 3.2, 0.85), (c1, 3.6, 0.9)):
        seam = np.array([T(cc + nrm * ra * math.sin(t) + dfa * ra * 0.30 * math.cos(t)) for t in tt])
        HX.fill_line(L, seam, wl * z, INK, op)
    if side < 0:
        HX.fill_line(L, np.array([T(p) for p in (fa0 + nrm * ra * 0.93, fa1 + nrm * ra * 0.93)]), 6.0 * z, RIM, 0.75)
    HX.fill_line(L, np.vstack([arm, arm[:1]]), lw, INK, 0.92)
    # mitten body
    body = np.array([T(p) for p in _ell(mc, rx, ry, -rot)])
    mb = paint.poly_mask(hw, [body])
    _put_mask(L, mb, CREAM_S)
    if side < 0:
        lit = np.array([T(p) for p in _ell(mc + [-0.006, 0.008], rx * 0.98, ry * 0.92, -rot)])
        _put_mask(L, mb * paint.poly_mask(hw, [lit]), CREAM_L)
        core_s = np.array([T(p) for p in _ell(mc + [0.020, -0.016], rx * 0.62, ry * 0.40, -rot)])
        _put_mask(L, mb * paint.poly_mask(hw, [core_s]) * (1 - paint.poly_mask(hw, [lit])), CREAM_D, 0.8)
        gl = np.array([T(p) for p in _ell(mc + [-0.014, 0.016], 0.0042, 0.0026, -0.5)])
        HX.fill(L, gl, C("#FFF6EA"), opacity=0.9)
    else:
        lit = np.array([T(p) for p in _ell(mc + [-0.010, 0.016], rx * 0.62, ry * 0.52, -rot)])
        _put_mask(L, mb * paint.poly_mask(hw, [lit]), CREAM_L * 0.55 + CREAM_S * 0.45)
    for (u, v, r_) in ((0.58, -0.60, 0.0015), (-0.25, 0.78, 0.0012)):
        q = mc + _rot(np.array([u * rx * sx, v * ry]), -rot)
        HX.fill(L, np.array([T(p) for p in _ell(q, r_ * 1.5, r_, 0.6)]), CHIP, opacity=0.7)
    th = np.linspace(math.radians(95), math.radians(215), 28)
    if side > 0:
        th = np.linspace(math.radians(70), math.radians(125), 14)
    rim_arc = np.array([T(mc + _rot(np.array([math.cos(t) * rx * 0.965, math.sin(t) * ry * 0.965]), -rot)) for t in th])
    HX.fill_line(L, rim_arc, 7.0 * z, RIM, 0.9, taper=0.5)
    HX.fill_line(L, np.vstack([body, body[:1]]), lw, INK, 0.95)
    # the thumb: from the mitten's upper inner side over the phone's edge (pointing up and in)
    t0 = np.array([sx * 0.045, -0.047])
    t1 = np.array([sx * (BW - 0.0030), -0.028])
    return (t0, t1)


def draw_thumb(L, hw, spec, T, z, side):
    """Thumb in front of the phone: lit cel toward the sun on the left thumb, shade + rim on the right."""
    t0, t1 = spec
    r = 0.0098
    th = np.array([T(p) for p in _capsule(t0, t1, r)])
    ms = paint.poly_mask(hw, [th])
    _put_mask(L, ms, CREAM_S)
    if side < 0:
        lit = np.array([T(p) for p in _capsule(t0 + [-0.002, 0.003], t1 + [-0.002, 0.003], r * 0.78)])
        _put_mask(L, ms * paint.poly_mask(hw, [lit]), CREAM_L)
    else:
        top = np.array([T(p) for p in _capsule(t0 + [-0.001, 0.004], t1 + [-0.001, 0.004], r * 0.55)])
        _put_mask(L, ms * paint.poly_mask(hw, [top]), CREAM_L * 0.55 + CREAM_S * 0.45)
    HX.fill_line(L, np.vstack([th, th[:1]]), 4.0 * z, INK, 0.95)
    return ms


def insert_frame(f):
    """(RGB before grade, screen RGB, screen mask (screen minus thumbs)) at output size."""
    W, H = 1920, 1080
    hw = (H, W)
    T, z = ins_map(f)
    # background: the robot's mint chest, out of focus; warm from the left, cool teal to the right
    xx = np.linspace(0, 1, W, dtype=F32)[None, :, None]
    yy = np.linspace(0, 1, H, dtype=F32)[:, None, None]
    bg = MINT_L * (1 - xx) + MINT_S * 0.86 * xx
    bg = bg * (1.0 - 0.18 * yy) + C("#3F3A5C") * 0.18 * yy
    scarf = np.clip(1.0 - yy / 0.10, 0, 1) ** 1.5
    bg = bg * (1 - scarf * 0.85) + C("#B8322E") * scarf * 0.85
    dial = np.exp(-(((xx - 0.80) / 0.10) ** 2 + ((yy - 0.92) / 0.18) ** 2))
    bg = bg * (1 - 0.55 * dial) + C("#C9A45C") * 0.55 * dial
    bg = np.broadcast_to(bg, (H, W, 3)).astype(F32)
    bg = cv2.GaussianBlur(bg, (0, 0), 22.0)
    Lb = HX.Layer(hw)                                     # behind the phone: forearms + mitten bodies
    thumbs = []
    for side in (-1, 1):
        thumbs.append((side, mitten(Lb, hw, T, z, side)))
    Lp = HX.Layer(hw)                                     # the phone body
    body = np.array([T(p) for p in _rrect(0.0, 0.0, BW, BH, 0.0060)])
    HX.fill(Lp, body, PHONE)
    HX.fill_line(Lp, np.array([T(p) for p in ((-BW + 0.0012, BH - 0.010), (-BW + 0.0012, -BH + 0.010))]), 5.0 * z, PHONE_RIM, 0.9)
    HX.fill_line(Lp, np.array([T(p) for p in ((BW - 0.0014, BH - 0.012), (BW - 0.0014, -BH + 0.012))]), 4.0 * z, PHONE_SHEEN, 0.8)
    HX.fill_line(Lp, np.vstack([body, body[:1]]), 4.6 * z, INK, 0.95)
    screen = np.array([T(p) for p in _rrect(0.0, 0.0, SW, SH, 0.0042)])
    HX.fill(Lp, screen, C("#F2F2F0"))
    Lt = HX.Layer(hw)                                     # thumbs in front of the phone
    tms = np.zeros(hw, F32)
    for side, spec in thumbs:
        tms = np.maximum(tms, draw_thumb(Lt, hw, spec, T, z, side))
    img = bg
    img = core.over(img, Lb.rgba())
    img = core.over(img, Lp.rgba())
    img = core.over(img, Lt.rgba())
    # the real still, mapped exactly onto the screen rectangle (affine: tilt + scale)
    ui = _S["ui"]
    hh, ww = ui.shape[:2]
    tl, tr, bl = T((-SW, SH)), T((SW, SH)), T((-SW, -SH))
    sc = np.linalg.norm(tr - tl) / ww
    key = (round(sc, 3),)
    if _S.get("ui_key") != key:
        _S["ui_small"] = cv2.resize(ui, (max(8, int(round(ww * sc))), max(8, int(round(hh * sc)))), interpolation=cv2.INTER_AREA)
        _S["ui_key"] = key
    us = _S["ui_small"]
    hs, ws = us.shape[:2]
    M = cv2.getAffineTransform(np.float32([[0, 0], [ws, 0], [0, hs]]), np.float32([tl, tr, bl]))
    scr = cv2.warpAffine(us, M, (W, H), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    sm = paint.poly_mask(hw, [screen]) * (1 - np.clip(Lt.a * 1.2, 0, 1))
    return img, scr, sm


# ------------------------------------------------------------------ frames

def _init(drawings, sets, ui):
    HC.install(sets)
    _S["drawings"], _S["ui"] = drawings, ui


def render_frame(f):
    if INS0 <= f < INS1:
        img, scr, m = insert_frame(f)
        out = fx.finish(img, GRADE, GLOBAL0 + f, vignette_strength=0.26)
        out = out * (1 - m[..., None]) + scr * m[..., None]
        return core.to_uint8(np.clip(out, 0, 1))
    i = spec_at(f)
    lay = _S["drawings"][i]
    can = compose(lay, ROOTS[i], door_at(f))
    out = HC.view(can, *CAM)
    return fx.finish(out, GRADE, GLOBAL0 + f, out_uint8=True)


def cues():
    ev = [{"frame": 0, "sfx": "higurashi_1"}, {"frame": 18, "sfx": "crow_far_2"}]
    n = 0
    for f0 in PLANT_FRAMES:
        if f0 <= 40:
            ev.append({"frame": f0, "sfx": "robot_step_stone_%d" % (1 + n % 4)})
            n += 1
    ev += [{"frame": 44, "sfx": "screen_wake"}, {"frame": 84, "sfx": "robot_beep_happy"},
           {"frame": 86, "sfx": "servo_whirr_1"}]
    for f0 in sorted(set([90, 92, 104] + [p for p in PLANT_FRAMES if 90 <= p <= 104])):   # turn steps + step in
        ev.append({"frame": f0, "sfx": "robot_step_stone_%d" % (1 + n % 4)})
        n += 1
    ev.append({"frame": 97, "sfx": "door_slide_gentle"})
    return ev


def load_ui():
    return core.load_image(UI)[..., :3].astype(F32)


def main(argv):
    t0 = time.time()
    sets = {VERSION: HC.ext(VERSION)}
    if "--still" in argv:
        fs = [int(a) for a in argv[argv.index("--still") + 1:]]
        need = sorted(set(spec_at(f) for f in fs if not (INS0 <= f < INS1)))
    else:
        fs = None
        need = list(range(len(TL)))
    got = dict(zip(need, core.render_frames(_draw, need, workers=4, initializer=HC.install, initargs=(sets,))))
    drawings = [got.get(i) for i in range(len(TL))]
    print(SHOT, "drawings", len(need), "%.1fs" % (time.time() - t0), flush=True)
    ui = load_ui()
    _init(drawings, sets, ui)
    if fs is not None:
        for f in fs:
            core.save_image(os.path.join(HC.REVIEW, f"{SHOT}_test_f{f:04d}.png"), render_frame(f))
        return
    keep = set(core.sample_indices(N, 12)) | set(KEYS)
    os.makedirs(HC.RENDERS, exist_ok=True)
    tmp = os.path.join(HC.RENDERS, f".{SHOT}.tmp.mp4")
    got = core.render_video(render_frame, list(range(N)), tmp, workers=4, initializer=_init,
                            initargs=(drawings, sets, ui), keep=keep)
    os.replace(tmp, os.path.join(HC.RENDERS, f"{SHOT}.mp4"))
    HC.write_review(SHOT, got, N, KEYS)
    HC.write_cues(SHOT, cues(), {"frames": N, "global_start_frame": GLOBAL0, "insert": [INS0, INS1 - 1],
                                 "screen": "assets/ui/scene4_calendar-spend.png (pasted after the grade)",
                                 "foot_plants": PLANT_FRAMES})
    print(SHOT, "done %.1fs" % (time.time() - t0), flush=True)


if __name__ == "__main__":
    main(sys.argv[1:])
