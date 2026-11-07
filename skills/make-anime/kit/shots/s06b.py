"""S06b - genkan interior, spring morning, 135 frames (0:37.0-0:41.5).

The overgrown robot (S04's end state, eyes now bright 'determined') gets up: anticipation
(lean + sink), a heavy push off the step down onto the doma with two creaky stops, overshoot
and settle, then two quick shakes.  Moss, flowers, leaves, nest twigs and dust pour off it
(painted debris from the moss anchors, falling with gravity, tumbling, one bounce, dust puffs;
overgrowth 1.0 -> 0.2).  The mejiro and the two chicks burst up from the nest, circle once,
the parent lands on its shoulder, the chicks on the window frame.  Locked camera, zoom 0.92.

The robot camera is re-fitted per drawing at the point that carries its weight (seat ->
feet), so it stays planted while it moves 0.4 m toward the door (genkan_common.Rig.camera_at).

    ./.venv/bin/python shots/s06b.py                  # renders/S06b.mp4 + review + cues
    ./.venv/bin/python shots/s06b.py --still 0 40 70 120
"""
from __future__ import annotations

import json
import math
import os
import sys
import time

for _k in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "VECLIB_MAXIMUM_THREADS"):
    os.environ.setdefault(_k, "1")

import numpy as np
import cv2

P_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if P_ROOT not in sys.path:
    sys.path.insert(0, P_ROOT)

from lib import core, fx  # noqa: E402
from lib import robot as R  # noqa: E402
from shots import genkan_common as GC  # noqa: E402
from shots import s03, s04  # noqa: E402

SHOT = "S06b"
N = 135
GLOBAL0 = 1110           # 0:37.0
PRESET = "spring_morning"
ZOOM = 0.92
KEY_FRAMES = (30, 50, 120)
S04_END = 329            # set dressing / dust state carried over from the end of S04
F32 = np.float32
C = core.hex_rgb

# ================================================================ timing (drawings)

DRAW = ([0] + list(range(16, 41, 2)) + [44, 46, 48, 50, 54, 56, 58, 60, 62, 64, 66, 68, 70]
        + [78, 80, 82, 84, 86, 92, 94, 96, 98, 100, 102, 104, 106])


def drawing_frame(f):
    k = 0
    for d in DRAW:
        if f >= d:
            k = d
    return k


def _seg(f, a, b, ease="inout"):
    t = float(np.clip((f - a) / float(b - a), 0, 1))
    if ease == "in":
        return t * t
    if ease == "out":
        return 1 - (1 - t) ** 2
    return t * t * (3 - 2 * t)


def grow_at(f):
    """overgrowth 1.0 -> 0.2 in pulses (each pulse = a clump breaks off)."""
    g = 1.0
    for a, b, d in ((30, 36, 0.12), (40, 44, 0.12), (50, 54, 0.12), (62, 66, 0.08), (78, 86, 0.16),
                    (92, 100, 0.16), (102, 106, 0.04)):
        g -= d * _seg(f, a, b, "out")
    return g


def nest_at(f):
    n = 1.0
    for a, b, d in ((31, 36, 0.30), (78, 86, 0.25), (92, 100, 0.20)):
        n -= d * _seg(f, a, b, "out")
    return n


def film_at(f):
    """Dust film on the robot (S04 ended at 0.20)."""
    v = 0.20
    for a, b, d in ((30, 62, 0.06), (78, 86, 0.04), (92, 100, 0.03)):
        v -= d * _seg(f, a, b)
    return v


# ===================================================================== key poses

_S = {}


def _base(rig):
    if "keys" in _S:
        return _S["keys"]
    G = rig.G
    door_pt = G.near_door_point(1.05)
    K0, _ = s03._poses(rig)                       # = S03/S04 seated pose
    yaw = K0.root_rot[0]
    fwd = np.array([math.sin(math.radians(yaw)), 0.0, math.cos(math.radians(yaw))])
    left = np.array([math.cos(math.radians(yaw)), 0.0, -math.sin(math.radians(yaw))])
    look = rig.to_robot(door_pt)
    look_hi = rig.to_robot(np.array([-0.02, 1.25, G.door_z[0] + 0.35 * (G.door_z[1] - G.door_z[0])]))

    def finish(p, look_pt=look, amt=1.0):
        p.look_at(look_pt, amount=amt)
        return p

    # K1 anticipation: lean forward, head and shoulders sink, mittens press on the knees
    K1 = K0.copy()
    K1.set("torso", pitch=21)
    K1.set("neck", pitch=6)
    K1.root_pos = K0.root_pos + fwd * 0.02 + np.array([0, -0.006, 0])
    W = K1.fk()
    for s in "LR":
        K1.reach(s, W["knee_" + s][1] + np.array([0, 0.045, 0]) + fwd * 0.03)
        K1.set("wrist_" + s, pitch=-14, yaw=-22)
    finish(K1, look, 0.85)
    # K1b scoot: slides to the edge, legs reach for the floor, mittens push on the boards
    K1b = K0.copy()
    K1b.root_pos = K0.root_pos + fwd * 0.17
    K1b.set("torso", pitch=17)
    K1b.set("neck", pitch=3)
    K1b.set_both("hip", pitch=-66, roll=4)
    K1b.set_both("knee", pitch=48)
    K1b.set_both("ankle", pitch=-8)
    W = K1b.fk()
    for s, sx in (("L", 1), ("R", -1)):
        tgt = K1b.root_pos + left * (0.25 * sx) - fwd * 0.04
        tgt[1] = G.step_h + 0.035
        K1b.reach(s, tgt, pole=W["torso"][0] @ np.array([0.7 * sx, 0.1, -0.7]))
        K1b.set("wrist_" + s, pitch=-35, yaw=-10)
    finish(K1b, look, 0.9)
    # K2 landing crouch on the doma (heavy): bent knees, torso forward, mittens on the knees
    K2 = R.pose_stand()
    K2.root_rot = (yaw, 0.0, 0.0)
    K2.root_pos = np.array([0.0, R.PELVIS_STAND_Y, 0.0]) + fwd * 0.40
    K2.set("torso", pitch=27)
    K2.set("neck", pitch=2)
    K2.set_both("hip", pitch=-46, roll=5)
    K2.set_both("knee", pitch=62)
    K2.set_both("ankle", pitch=-16)
    K2.stand_on(0.0)
    W = K2.fk()
    for s in "LR":
        K2.reach(s, W["knee_" + s][1] + np.array([0, 0.05, 0]) + fwd * 0.04)
        K2.set("wrist_" + s, pitch=-15, yaw=-25)
    finish(K2, look, 0.9)
    # K3 half way up (second stop)
    K3 = R.pose_stand()
    K3.root_rot = (yaw, 0.0, 0.0)
    K3.root_pos = np.array([0.0, R.PELVIS_STAND_Y, 0.0]) + fwd * 0.41
    K3.set("torso", pitch=14)
    K3.set_both("hip", pitch=-24, roll=3)
    K3.set_both("knee", pitch=32)
    K3.set_both("ankle", pitch=-8)
    K3.set_both("shoulder", pitch=-10, roll=12)
    K3.set_both("elbow", pitch=-28)
    K3.stand_on(0.0)
    finish(K3, look, 0.95)
    # K5 standing, determined, looking at the door; K4 = overshoot (chest up, +1.5 cm)
    K5 = R.pose_stand()
    K5.root_rot = (yaw + 4.0, K5.root_rot[1], K5.root_rot[2])
    K5.root_pos = K5.root_pos + fwd * 0.42
    K5.set_both("elbow", pitch=-22)
    K5.set("shoulder_L", pitch=-6, roll=13)
    K5.set("shoulder_R", pitch=-8, roll=12)
    K5.stand_on(0.0)
    finish(K5, look_hi, 1.0)
    K4 = K5.copy()
    K4.root_pos = K5.root_pos + np.array([0, 0.015, 0])
    K4.set("torso", pitch=-6, roll=-1.5)
    K4.set_both("shoulder", pitch=-14, roll=17)
    finish(K4, look_hi, 1.0)
    K4.rot["head"] = K4.rot["head"] @ R.euler(-6.0, 0.0, 0.0)
    _S["keys"] = dict(K0=K0, K1=K1, K1b=K1b, K2=K2, K3=K3, K4=K4, K5=K5, fwd=fwd, left=left, look=look_hi)
    return _S["keys"]


SHAKES = {78: 1, 80: -1, 82: 1, 84: -1, 86: 0.25, 92: -1, 94: 1, 96: -1, 98: 1, 100: -0.3, 102: 0.1}

# The phone (picked up between S05b and S06b): held in the left mitten against the belly from f0
# to the end, screen dark (Face.screen_on stays False).  Same phone as S04 / S05a (GC.PHONE_ON_LAP
# size); attached to the torso so it rides the lean, the landing and the shakes; the mitten
# re-grips its outer edge on every drawing (hold_phone, after the shakes).
# The camera sees the robot's RIGHT side (the left mitten is the far one) and the body faces the
# door ~60-77 deg away from it, so a phone flat on the front of the barrel would be seen edge-on.
# The left mitten clutches it at its outer (left) edge, the other edge resting on the belly, the
# display turned 25 deg toward the robot's right = toward the camera.
_PX, _PY, _PSI = 0.035, 0.11, -25.0      # centre x / height on the belly (torso frame), display yaw
_PH = GC.PHONE_ON_LAP["size"]
_PROT = (0.0, _PSI, -6.0)
_RPH = R.euler(*_PROT)
# z: the inner back corner (the edge on the belly) sits on the barrel
_CORNER = _RPH @ np.array([-_PH[0], 0.0, -_PH[2]])
_PZ = math.sqrt(max(R.barrel_r(_PY) ** 2 - (_PX + _CORNER[0]) ** 2, 1e-6)) - _CORNER[2] + 0.002
PHONE_HELD = dict(kind="phone", attach="torso", offset=(_PX, _PY, _PZ), rot=_PROT, size=_PH)
# left mitten centre: over the phone's outer edge, a little up and in front of the display
GRIP_L = tuple(np.array([_PX, _PY, _PZ]) + _RPH @ np.array([_PH[0] + 0.006, 0.010, 0.010]))


def hold_phone(p):
    W = p.fk()
    Rt, tt = W["torso"]
    p.reach("L", tt + Rt @ np.array(GRIP_L), pole=Rt @ np.array([0.8, -0.3, -0.5]))
    p.set("wrist_L", pitch=-20, yaw=-60, roll=0)
    return p


def pose_at(rig, fd):
    K = _base(rig)
    L = R.lerp_pose
    if fd < 16:
        p = K["K0"].copy()
    elif fd <= 30:
        p = L(K["K0"], K["K1"], _seg(fd, 15, 30))
    elif fd <= 36:
        p = L(K["K1"], K["K1b"], _seg(fd, 30, 36, "in"))
    elif fd <= 40:
        p = L(K["K1b"], K["K2"], _seg(fd, 36, 40, "in"))
        if fd >= 40 or p.lowest_point() < 0:
            p.stand_on(0.0)
    elif fd < 46:                                  # creaky stop 1 (strain drawing at 44)
        p = K["K2"].copy()
        if fd >= 44:
            p = L(K["K2"], K["K3"], 0.08)
            p.stand_on(0.0)
    elif fd <= 50:
        p = L(K["K2"], K["K3"], 0.08 + 0.92 * _seg(fd, 44, 50, "out"))
        p.stand_on(0.0)
    elif fd < 56:                                  # creaky stop 2
        p = K["K3"].copy() if fd < 54 else L(K["K3"], K["K4"], 0.06)
        p.stand_on(0.0)
    elif fd <= 62:
        p = L(K["K3"], K["K4"], 0.06 + 0.94 * _seg(fd, 54, 62, "out"))
    elif fd <= 70:
        p = L(K["K4"], K["K5"], _seg(fd, 62, 70))
    else:
        p = K["K5"].copy()
    if p.lowest_point() < -1e-4:                   # never through the doma
        p.stand_on(0.0)
    if fd in SHAKES:                               # quick left-right shakes, head lags
        a = SHAKES[fd]
        p.rot["torso"] = p.rot["torso"] @ R.euler(0.0, 13.0 * a, -7.0 * a)
        p.rot["head"] = p.rot["head"] @ R.euler(2.0 * abs(a), -7.0 * a, 4.0 * a)
        p.set("shoulder_L", pitch=-6 - 8 * a, roll=13 + 12 * max(a, 0))
        p.set("shoulder_R", pitch=-8 + 8 * a, roll=12 + 12 * max(-a, 0))
    return hold_phone(p)


def support_point(rig, p, fd):
    """Robot-world point that carries the weight: the seat while on the step, the feet after."""
    K = _base(rig)
    W = p.fk()
    seat = np.array([W["pelvis"][1][0], rig.G.step_h, W["pelvis"][1][2]])
    feet = []
    for s in "LR":
        Ra, ta = W["ankle_" + s]
        feet.append(ta + Ra @ np.array([0, -0.058, 0.03]))
    fm = np.mean(feet, 0)
    fm[1] = 0.0
    w = _seg(fd, 34, 40)
    return seat * (1 - w) + fm * w


def face_at(fd):
    return R.Face("determined", eye_glow=1.0, eyelid=0.0, look=(0.05, 0.20))


def secondaries(rig):
    if "secs" in _S:
        return _S["secs"]
    pos, heads = [], []
    for f in range(N):
        p = pose_at(rig, drawing_frame(f))
        W = p.fk()
        pos.append(W["antenna"][1] + W["antenna"][0] @ np.array([0, 0.12, 0]))
        heads.append(W["head"][0])
    lag = R.spring_lag(np.array(pos), stiffness=70.0, damping=7.5)
    out = {}
    for d in DRAW:
        sec = R.lag_to_secondary(lag[d], heads[d], gain_antenna=150.0, gain_scarf=3.0)
        if d == 0 or d == 106:
            sec = R.Secondary()
        out[d] = sec
    _S["secs"] = out
    return out


def cam_dict(cam):
    return dict(scale=cam.scale, target=tuple(cam.target), center=tuple(cam.center), yaw=cam.yaw, pitch=cam.pitch)


def cam_from(d, wh):
    return R.Camera(scale=d["scale"], target=tuple(d["target"]), center=tuple(d["center"]), size=wh,
                    yaw=d["yaw"], pitch=d["pitch"])


def _state():
    if "G" not in _S:
        G = GC.genkan()
        _S.update(G=G, rig=GC.Rig(G))
        _S["dust"] = fx.Dust((SHOT, "dust"), 170, GC.dust_region(G), size=(0.9, 2.6), drift=0.22)
        _S["dust2"] = fx.Dust((SHOT, "dust2"), 260, GC.dust_region(G), size=(0.8, 2.2), drift=0.18)
        _S["shaft_mask"] = GC.shaft_light_mask(G)
        _S["bird_cache"] = {}
    return _S


def _draw_job(fd):
    S = _state()
    rig = S["rig"]
    p = pose_at(rig, fd)
    cam = rig.camera_at(support_point(rig, p, fd))
    sec = secondaries(rig)[fd]
    lay = rig.render(p, face=face_at(fd), sec=sec, overgrowth=grow_at(fd), nest=nest_at(fd), drawing_index=0
                     if fd == 0 else 1 + DRAW.index(fd), keep_depth=True, cam=cam, props=[R.Prop(**PHONE_HELD)])
    W = p.fk()
    Rt, tt = W["torso"]
    sh = W["shoulder_R"][1] + Rt @ np.array([-0.02, 0.095, -0.02])
    lay.anchors["shoulder_top_R"] = cam.project(sh).tolist()
    lay.anchors["_cam"] = cam_dict(cam)
    lay.depth = lay.depth.astype(np.float16) if lay.depth is not None else None
    return lay


# ======================================================================= debris

def _clump_world(p, anchor, s):
    jn, pl, nl, sz, t0, fl = anchor
    Rj, tj = p.fk()[jn]
    r_m = sz * (0.30 + 0.70 * s)
    return tj + Rj @ (np.asarray(pl) + np.asarray(nl) * r_m * 0.30), Rj @ np.asarray(nl)


def build_debris(rig):
    """All debris pieces (deterministic): spawn when a clump's size drops below 0.6."""
    if "debris" in _S:
        return _S["debris"]
    G = rig.G
    pieces, puffs = [], []
    r = core.rng(SHOT, "debris")
    prev = None
    for d in DRAW[1:]:
        dprev = DRAW[DRAW.index(d) - 1]
        g0, g1 = grow_at(dprev), grow_at(d)
        p0, p1 = pose_at(rig, dprev), pose_at(rig, d)
        dt = max(1, d - dprev) / 30.0
        for ai, an in enumerate(R.MOSS_ANCHORS):
            t0 = an[4]
            s0 = float(core.smoothstep(t0, t0 + 0.32, g0))
            s1 = float(core.smoothstep(t0, t0 + 0.32, g1))
            if not (s0 >= 0.6 > s1):
                continue
            c0, _ = _clump_world(p0, an, s0)
            c1, nw = _clump_world(p1, an, s1)
            vb = (c1 - c0) / dt
            sz = an[3]
            kinds = ["moss"] * int(3 + sz * 55) + ["leaf"] * int(1 + r.integers(0, 2)) + (["flower"] * int(2 + r.integers(0, 2)) if an[5] else [])
            for k in kinds:
                v = vb * 0.8 + nw * r.uniform(0.25, 0.75) + np.array([r.normal(0, 0.25), r.uniform(0.15, 0.55), r.normal(0, 0.25)])
                pieces.append(dict(f0=d - r.integers(0, 2), P=rig.to_bg(c1 + r.normal(0, 0.012, 3)), v=GC.bg_dir_to_robot(v),
                                   kind=k, size=r.uniform(0.010, 0.022) if k == "moss" else r.uniform(0.012, 0.02),
                                   rot=r.uniform(0, 6.28), spin=r.uniform(-0.6, 0.6), tone=r.uniform(-0.05, 0.05),
                                   col=int(r.integers(0, 3))))
            puffs.append(dict(f0=d, P=rig.to_bg(c1), r=0.05 + sz * 0.6, a=0.20, rise=0.15))
        n0, n1 = nest_at(dprev), nest_at(d)
        if n0 - n1 > 0.02:
            Wh = p1.fk()["head"]
            cn = Wh[1] + Wh[0] @ (R.NEST_P + R.NEST_N * 0.02)
            for _ in range(int(60 * (n0 - n1))):
                v = np.array([r.normal(0, 0.45), r.uniform(0.3, 0.9), r.normal(0, 0.45)])
                pieces.append(dict(f0=d - int(r.integers(0, 2)), P=rig.to_bg(cn + r.normal(0, 0.03, 3)), v=GC.bg_dir_to_robot(v),
                                   kind="twig", size=r.uniform(0.022, 0.045), rot=r.uniform(0, 6.28),
                                   spin=r.uniform(-0.9, 0.9), tone=r.uniform(-0.05, 0.05), col=0))
            puffs.append(dict(f0=d, P=rig.to_bg(cn), r=0.08, a=0.16, rise=0.2))
    # landing puff at the feet, body dust clouds in the shakes
    K = _base(rig)
    for fr_, rr, a in ((40, 0.22, 0.30), (79, 0.30, 0.22), (93, 0.30, 0.22), (102, 0.24, 0.14)):
        p = pose_at(rig, drawing_frame(fr_))
        W = p.fk()
        base = W["pelvis"][1] * np.array([1, 0, 1])
        if fr_ == 40:
            puffs.append(dict(f0=fr_, P=rig.to_bg(base + np.array([0, 0.02, 0])), r=rr, a=a, rise=0.05, ground=True))
        else:
            for k in range(3):
                q = W["torso"][1] + np.array([r.normal(0, 0.12), r.uniform(0.0, 0.45), r.normal(0, 0.12)])
                puffs.append(dict(f0=fr_ + k, P=rig.to_bg(q), r=rr * r.uniform(0.6, 1.0), a=a, rise=0.25))
    sims = [simulate(G, pc) for pc in pieces]
    for pc, sm in zip(pieces, sims):
        if sm["bounce"] is not None:
            fb, Pb = sm["bounce"]
            if r.uniform() < 0.35:
                puffs.append(dict(f0=fb, P=Pb, r=0.035, a=0.16, rise=0.03, ground=True))
    _S["debris"] = (pieces, sims, puffs)
    return _S["debris"]


def simulate(G, pc, n_frames=N):
    """Ballistic path (bg world) with drag, one bounce on the step/doma, then rest."""
    P = np.asarray(pc["P"], np.float64).copy()
    v = np.asarray(pc["v"], np.float64).copy()
    drag = {"moss": 0.8, "leaf": 3.2, "flower": 2.4, "twig": 1.2}[pc["kind"]]
    sub = 3
    dt = 1.0 / 30.0 / sub
    path = {}
    bounced, rest, bounce = False, False, None
    for f in range(int(pc["f0"]), n_frames):
        path[f] = (P.copy(), rest)
        if rest:
            continue
        for _ in range(sub):
            v[1] -= 9.8 * dt
            v *= (1.0 - drag * dt)
            if pc["kind"] in ("leaf", "flower"):
                v[0] += 0.25 * math.sin(f * 0.7 + pc["rot"]) * dt
            P = P + v * dt
            h = G.step_h if P[0] < G.XS else 0.0
            if P[0] < G.XS and P[1] < G.step_h - 0.01 and v[0] < 0:       # riser face
                P[0] = G.XS + 0.004
                v[0] = -v[0] * 0.3
                h = 0.0
            if P[1] <= h:
                P[1] = h
                if not bounced:
                    bounced = True
                    bounce = (f, P.copy())
                    v = np.array([v[0] * 0.45, -v[1] * 0.30, v[2] * 0.45])
                else:
                    v[:] = 0
                    rest = True
                    break
    return dict(path=path, bounce=bounce)


MOSS_COL = [(C("#7FA35A"), C("#4C7445")), (C("#6E9A4A"), C("#476B3C")), (C("#8DB062"), C("#5E8F4A"))]
FLOWER_COL = [C("#FBF6EA"), C("#F4C6D0"), C("#F2D16B")]
INK = C("#3B2E3A")


def _poly_blob(cx, cy, rad, rot, seed, n=7):
    r = core.rng("blob", seed)
    t = np.linspace(0, 2 * np.pi, n, endpoint=False) + rot
    rr = rad * r.uniform(0.65, 1.15, n)
    return np.stack([cx + np.cos(t) * rr, cy + np.sin(t) * rr * 0.85], 1)


def draw_piece(img, alpha, pc, x, y, ppm, f, fid):
    """One tumbling painted piece (cel 2 tones + thin ink) at canvas px (x, y)."""
    k = pc["kind"]
    td = core.hold_frame(f, 2) - pc["f0"]
    ang = pc["rot"] + pc["spin"] * td
    s = max(2.0, pc["size"] * ppm)
    sh = 16

    def fill(poly, col, a=1.0):
        q = np.round(poly * sh).astype(np.int32)
        cv2.fillPoly(img, [q], tuple(float(c) for c in col), cv2.LINE_AA, shift=4)
        cv2.fillPoly(alpha, [q], a, cv2.LINE_AA, shift=4)

    def ink(poly, closed=True, col=None):
        q = np.round(poly * sh).astype(np.int32)
        cv2.polylines(img, [q], closed, tuple(float(c) for c in (INK if col is None else col)), 1, cv2.LINE_AA, shift=4)

    if k == "moss":
        lit, shd = MOSS_COL[pc["col"]]
        poly = _poly_blob(x, y, s * 0.5, ang, (fid, "m"))
        fill(poly, shd)
        fill(_poly_blob(x - s * 0.08, y - s * 0.10, s * 0.33, ang, (fid, "m2")), lit * (1 + pc["tone"]))
        ink(poly, col=INK * 0.6 + shd * 0.4)
    elif k == "leaf":
        lit, shd = C("#86AE62"), C("#4F7F45")
        flip = abs(math.cos(ang * 1.7)) * 0.75 + 0.25
        t = np.linspace(0, 2 * np.pi, 14, endpoint=False)
        lx, ly = np.cos(t) * s * 0.55, np.sin(t) * s * 0.22 * flip
        ca, sa = math.cos(ang), math.sin(ang)
        poly = np.stack([x + lx * ca - ly * sa, y + lx * sa + ly * ca], 1)
        fill(poly, lit if math.cos(ang * 1.7) > 0 else shd)
        ink(poly, col=INK * 0.55 + shd * 0.45)
    elif k == "flower":
        col = FLOWER_COL[pc["col"] % 3]
        for j in range(5):
            a2 = ang + j * 1.2566
            c = np.array([x + math.cos(a2) * s * 0.28, y + math.sin(a2) * s * 0.24])
            t = np.linspace(0, 2 * np.pi, 8, endpoint=False)
            fill(np.stack([c[0] + np.cos(t) * s * 0.17, c[1] + np.sin(t) * s * 0.15], 1), col)
        t = np.linspace(0, 2 * np.pi, 8, endpoint=False)
        fill(np.stack([x + np.cos(t) * s * 0.12, y + np.sin(t) * s * 0.12], 1), C("#E2B23A"))
    else:  # twig
        L = s * 0.5
        a = np.array([x - math.cos(ang) * L, y - math.sin(ang) * L])
        b = np.array([x + math.cos(ang) * L, y + math.sin(ang) * L])
        q = np.round(np.array([a, b]) * sh).astype(np.int32)
        cv2.line(img, tuple(q[0]), tuple(q[1]), tuple(float(c) for c in C("#6E5440")), max(1, int(round(s * 0.10))),
                 cv2.LINE_AA, shift=4)
        cv2.line(alpha, tuple(q[0]), tuple(q[1]), 1.0, max(1, int(round(s * 0.10))), cv2.LINE_AA, shift=4)


def debris_layers(S, f, lay, cam):
    """(front_rgba, behind_rgba) canvas layers of the debris at frame f."""
    G, rig = S["G"], S["rig"]
    pieces, sims, _ = build_debris(rig)
    Wc, Hc = G.canvas_wh
    out = []
    for _ in range(2):
        out.append([np.zeros((Hc, Wc, 3), F32), np.zeros((Hc, Wc), F32)])
    dep = lay.depth.astype(F32) if lay.depth is not None else None
    for i, (pc, sm) in enumerate(zip(pieces, sims)):
        if f not in sm["path"]:
            continue
        Pb, rest = sm["path"][f]
        Q = rig.to_robot(Pb)
        po = cam.project(Q)
        pp, z = G.cam.project(Pb[None, :])
        w = float(np.clip((f - pc["f0"]) / 8.0, 0, 1))
        x, y = po * (1 - w) + pp[0] * w
        ppm = G.cam.f / float(z[0])
        behind = False
        if dep is not None:
            xi, yi = int(x) - lay.x0, int(y) - lay.y0
            if 0 <= xi < dep.shape[1] and 0 <= yi < dep.shape[0] and np.isfinite(dep[yi, xi]):
                behind = cam.depth_of(Q) > float(dep[yi, xi]) + 0.03
        tgt = out[1] if behind else out[0]
        draw_piece(tgt[0], tgt[1], pc, x, y, ppm, f, i)
    return [np.dstack([c, np.clip(a, 0, 1)]) for c, a in out]


_PUFF = {}


def puff_sprite(n=96):
    if n not in _PUFF:
        yy, xx = np.mgrid[0:n, 0:n].astype(F32)
        rr = np.hypot(xx - n / 2 + 0.5, yy - n / 2 + 0.5) / (n / 2)
        from lib import paint
        nz = paint.noise((n, n), n / 5.0, (SHOT, "puff"), 3)
        m = np.clip(1.0 - rr + 0.35 * nz, 0, 1) ** 1.6
        _PUFF[n] = cv2.GaussianBlur(m, (0, 0), n / 22.0)
    return _PUFF[n]


def draw_puffs(S, can, f, shaft_mask):
    G, rig = S["G"], S["rig"]
    _, _, puffs = build_debris(rig)
    spr = puff_sprite()
    col = C("#D9CDB8")
    for pf in puffs:
        age = f - pf["f0"]
        if age < 0 or age > 34:
            continue
        P = np.asarray(pf["P"], np.float64) + np.array([0, pf["rise"] * age / 30.0, 0])
        pp, z = G.cam.project(P[None, :])
        ppm = G.cam.f / float(z[0])
        rad = pf["r"] * ppm * (0.55 + 0.9 * (1 - math.exp(-age / 9.0)))
        a = pf["a"] * math.exp(-age / 13.0) * min(1.0, age / 2.0 + 0.3)
        if pf.get("ground"):
            sx, sy = rad * 1.6, rad * 0.55
        else:
            sx, sy = rad, rad * 0.9
        w, h = max(4, int(2 * sx)), max(4, int(2 * sy))
        m = cv2.resize(spr, (w, h), interpolation=cv2.INTER_LINEAR) * a
        x0, y0 = int(pp[0][0] - w / 2), int(pp[0][1] - h / 2)
        xa, ya, xb, yb = max(0, x0), max(0, y0), min(can.shape[1], x0 + w), min(can.shape[0], y0 + h)
        if xb <= xa or yb <= ya:
            continue
        mm = m[ya - y0:yb - y0, xa - x0:xb - x0]
        lit = 0.75 + 0.5 * shaft_mask[ya:yb, xa:xb]
        sub = can[ya:yb, xa:xb]
        sub += (col * lit[..., None] - sub) * mm[..., None]
    return can


# ======================================================================== birds

def bird_img(S, pose, facing, di, size):
    key = (pose, facing, di, size)
    bc = S["bird_cache"]
    if key not in bc:
        from lib import bird as B
        bc[key] = B.draw_bird(pose, size_px=size, drawing_index=di, facing=facing, light=(0.65, 0.55, 0.5))
    return bc[key]


def _bez(a, b, t, lift=0.0):
    a, b = np.asarray(a, np.float64), np.asarray(b, np.float64)
    m = (a + b) / 2 + np.array([0, -lift])
    return (1 - t) ** 2 * a + 2 * (1 - t) * t * m + t * t * b


def bird_states(S, f):
    """[(x, y, pose, facing, drawing, size)] of the parent + 2 chicks at frame f (canvas px)."""
    G = S["G"]
    D = S["drawings"]
    lay = D[drawing_frame(f)]
    nest = np.asarray(lay.anchors.get("nest", [0, 0])[:2], np.float64)
    head = np.asarray(lay.anchors.get("head_top", nest)[:2], np.float64)
    shoulder = np.asarray(lay.anchors.get("shoulder_top_R", head)[:2], np.float64)
    n31 = np.asarray(D[drawing_frame(31)].anchors.get("nest", [0, 0])[:2], np.float64)
    h31 = np.asarray(D[drawing_frame(31)].anchors.get("head_top", n31)[:2], np.float64)
    q = G.window_quad
    BL, BR = q[0], q[1]
    sills = [BL + 0.36 * (BR - BL) + np.array([0, 5.0]), BL + 0.62 * (BR - BL) + np.array([0, 6.0])]
    out = []
    specs = [  # (start f, circle centre offset, rx, ry, phase, loop end f, land f, target, size)
        ("parent", 31, np.array([20.0, -150.0]), 215.0, 52.0, 0.0, 55, 64, None, 64),
        ("chick1", 32, np.array([-15.0, -128.0]), 165.0, 40.0, 2.1, 57, 66, sills[0], 42),
        ("chick2", 33, np.array([35.0, -138.0]), 185.0, 45.0, 4.2, 59, 70, sills[1], 40),
    ]
    for name, f0, coff, rx, ry, ph, f1, f2, tgt, size in specs:
        di = f % 3
        if f < f0:                                   # sitting in the nest (chicks peeking)
            if name == "parent":
                out.append((nest[0] + 18, nest[1] - 2, "perch", -1, (f // 16) % 2, size))
            else:
                dx = -18 if name == "chick1" else 8
                out.append((nest[0] + dx, nest[1] + 1, "chickhead", 1, 0, size))
            continue
        cc = h31 + coff
        a0 = math.atan2((n31[1] - 150 - cc[1]) / ry, (n31[0] + 40 - cc[0]) / rx)
        if f < f0 + 6:                               # burst up out of the nest
            t = (f - f0) / 6.0
            p = _bez(n31, cc + np.array([math.cos(a0) * rx, math.sin(a0) * ry]), 1 - (1 - t) ** 2, lift=40)
            vx = 1.0
        elif f < f1:                                 # one loop (counter-clockwise in the image)
            t = (f - f0 - 6) / float(f1 - f0 - 6)
            a = a0 - 2 * math.pi * (t * t * (3 - 2 * t))
            a = a + 0.15 * math.sin(ph + t * 6)
            p = cc + np.array([math.cos(a) * rx, math.sin(a) * ry])
            vx = math.sin(a)                         # d/dt of cos(-a) ~ direction of travel
        elif f < f2:                                 # glide down to the landing spot
            t = (f - f1) / float(f2 - f1)
            a_end = a0 - 2 * math.pi
            start = cc + np.array([math.cos(a_end) * rx, math.sin(a_end) * ry])
            end = shoulder if tgt is None else tgt
            p = _bez(start, end, t * t * (3 - 2 * t), lift=30)
            vx = end[0] - start[0]
        else:                                        # perched
            if tgt is None:
                hop = 0.0
                pose = "perch"
                if 77 <= f < 101:                    # flutters up during the shakes
                    hop = 26 + 10 * math.sin((f - 77) * 0.9)
                    out.append((shoulder[0] + 4, shoulder[1] - hop, ("flap0", "flap1", "flap2")[f % 3], -1, f % 3, size))
                    continue
                if f > 112 and (f // 12) % 3 == 1:
                    pose = "head_turn"
                out.append((shoulder[0] + 4, shoulder[1], pose, -1, 0, size))
            else:
                pose = "head_turn" if ((f + (0 if name == "chick1" else 7)) // 14) % 3 == 2 else "perch"
                out.append((tgt[0], tgt[1], pose, 1, 0, size))
            continue
        fl = ("flap0", "flap1", "flap2", "flap1")[f % 4]
        out.append((p[0], p[1], fl, 1 if vx >= 0 else -1, di, size))
    return out


NEST_PEEPS = {0: {14: 0.5, 15: 0.35}, 1: {8: 0.8, 9: 0.9, 10: 0.5, 22: 0.6}}   # chick B / A beg in the nest


def draw_birds(S, rgba, f):
    states = bird_states(S, f)
    # nestlings still in the nest: S04's (= S05a's) two chicks, B (chick1) left, A (chick2) right
    inside = [i for i, st in enumerate(states[1:3]) if st[2] == "chickhead"]
    if inside:
        lay = S["drawings"][drawing_frame(f)]
        end = s04.chicks_at(s04.N - 1)
        ch = []
        for i in inside:
            u, size, rise, _, tilt, blink, di, facing = end[i]
            g = NEST_PEEPS[i].get(f, 0.0)
            ch.append((u, size, rise + (3.0 if g > 0.6 else 0.0), g, tilt + (0.08 if g > 0 else 0.0), blink,
                       (2 + (f // 2) % 2) if g > 0 else di, facing))
        s04.nest_chicks(S, rgba, lay.anchors, ch, lay.anchors["_cam"]["scale"])
    for (x, y, pose, facing, di, size) in states:
        if pose == "chickhead":
            continue
        img, info = bird_img(S, pose, facing, di, size)
        fx_, fy_ = info["foot"]
        if pose.startswith("flap"):
            fx_, fy_ = img.shape[1] / 2.0, img.shape[0] / 2.0
        s04.paste_rgba(rgba, img, x - fx_, y - fy_)
    return rgba


# ================================================================== contact (AO)

def contact_for(S, p, fd, cam):
    """Pose-driven AO: seat pool while the barrel is on the step, pools under the feet as they
    near the doma (projected with the drawing's camera so they sit under the drawn feet)."""
    G, rig = S["G"], S["rig"]
    Wc, Hc = G.canvas_wh
    out = np.zeros((Hc, Wc), F32)
    W = p.fk()
    seat_w = 1.0 - _seg(fd, 33, 39)
    if seat_w > 0:
        base = rig.contact_shadow(strength=seat_w, feet=False)
        if fd > 30:   # slide the seat pool with the barrel
            dx = W["pelvis"][1] - _base(rig)["K0"].fk()["pelvis"][1]
            q0 = cam.project(np.zeros(3) + np.array([0, G.step_h, 0]))
            q1 = cam.project(dx * np.array([1, 0, 1]) + np.array([0, G.step_h, 0]))
            M = np.array([[1, 0, q1[0] - q0[0]], [0, 1, q1[1] - q0[1]]], np.float64)
            base = cv2.warpAffine(base, M, (Wc, Hc), flags=cv2.INTER_LINEAR)
        out = np.maximum(out, base)
    tt = np.linspace(0, 2 * np.pi, 32, endpoint=False)
    for s in "LR":
        Ra, ta = W["ankle_" + s]
        fp = ta + Ra @ np.array([0, -0.058, 0.03])
        h = float(fp[1])
        k = float(np.clip(1.0 - h / 0.14, 0, 1)) ** 1.5
        if k <= 0.01:
            continue
        pts = np.stack([fp[0] + np.cos(tt) * 0.085, np.zeros_like(tt), fp[2] + np.sin(tt) * 0.075], 1)
        q = cam.project(pts)
        from lib import paint
        m, bb = paint.poly_mask_local([q], pad=24, clip_hw=(Hc, Wc))
        if m is None:
            continue
        m = cv2.GaussianBlur(m, (0, 0), 7.0) * 0.62 * k
        x0, y0, x1, y1 = bb
        out[y0:y1, x0:x1] = np.maximum(out[y0:y1, x0:x1], m)
    return out


# ======================================================================== frames

def _init_frames(drawings, G=None):
    if G is not None:
        GC.install_genkan(G)
    S = _state()
    S["drawings"] = drawings


def render_frame(f):
    S = _state()
    G, rig = S["G"], S["rig"]
    fd = drawing_frame(f)
    lay = S["drawings"][fd]
    cam = cam_from(lay.anchors["_cam"], G.canvas_wh)
    p = pose_at(rig, fd)
    contact = S.setdefault("contact_cache", {})
    if fd not in contact:
        contact.clear()
        contact[fd] = contact_for(S, p, fd, cam)
    front, behind = debris_layers(S, f, lay, cam)
    film = film_at(fd)
    sm = S["shaft_mask"]

    def room_hook(room):
        room = s04.paint_clock(G, room, S04_END)
        iv = s04.ivy_layer(G, S04_END)
        if iv is not None:
            x0, y0, rg = iv
            sub = room[y0:y0 + rg.shape[0], x0:x0 + rg.shape[1]]
            a = rg[..., 3:4]
            sub[..., :3] = sub[..., :3] * (1 - a) + rg[..., :3] * a
        fl = np.isin(G.face_id, (5, 6, 9, 22)).astype(F32)
        room[..., :3] += (np.array([0.66, 0.63, 0.59], F32) - room[..., :3]) * (fl * 0.14)[..., None]
        a = behind[..., 3:4]
        room[..., :3] = room[..., :3] * (1 - a) + behind[..., :3] * a
        return room

    def robot_hook(rgba, emi):
        y = rgba[..., :3] @ np.array([0.2126, 0.7152, 0.0722], F32)
        filmc = np.array([0.70, 0.68, 0.64], F32)
        rgba[..., :3] = rgba[..., :3] + (y[..., None] * 0.35 + filmc * 0.65 - rgba[..., :3]) * film
        s04.paste_rgba(rgba, front, 0, 0)          # debris in front of the robot
        rgba = draw_birds(S, rgba, f)
        return rgba, emi

    def air(canvas):
        canvas = draw_puffs(S, canvas, f, sm)
        canvas = S["dust"].draw(canvas, GLOBAL0 + f, light_mask=sm, color=(1.0, 0.94, 0.80), strength=0.75)
        k = float(core.smoothstep(76, 112, f))
        if k > 0:
            canvas = S["dust2"].draw(canvas, GLOBAL0 + f, light_mask=sm, color=(1.0, 0.95, 0.84), strength=0.9 * k)
        return canvas

    can = GC.compose(G, robot=lay, contact=contact[fd], room_hook=room_hook, robot_hook=robot_hook, air_hook=air,
                     slip=s04.slip_layer(G, S04_END))
    can = s04.env_grade(can, S04_END)
    out = GC.view(G, np.clip(can, 0, 1), zoom=ZOOM)
    return fx.finish(out, PRESET, GLOBAL0 + f, out_uint8=True)


# ============================================================================ cues

def cues():
    ev = [
        (15, "servo_whirr_1"), (22, "joint_creak_1"), (31, "flock_takeoff"), (32, "debris_fall"),
        (33, "mejiro_call_2"), (34, "servo_whirr_2"), (40, "robot_step_stone_1"), (41, "joint_creak_2"),
        (44, "servo_whirr_3"), (50, "joint_creak_3"), (54, "servo_whirr_1"), (58, "mejiro_call_1"),
        (62, "servo_whirr_2"), (64, "wing_flutter"), (66, "wing_flutter"), (70, "wing_flutter"),
        (72, "mejiro_call_4"), (78, "servo_whirr_3"), (78, "debris_fall"), (79, "wing_flutter"),
        (92, "servo_whirr_2"), (94, "joint_creak_1"), (101, "wing_flutter"), (104, "robot_step_stone_2"),
        (114, "mejiro_call_3"),
    ]
    return {"shot": SHOT, "fps": 30, "events": [{"frame": int(a), "sfx": b} for a, b in ev]}


def main(argv):
    t0 = time.time()
    workers = 4
    G = GC.genkan()
    stills = None
    if "--still" in argv:
        stills = [int(a) for a in argv[argv.index("--still") + 1:]]
    print(f"[{SHOT}] rendering {len(DRAW)} robot drawings ...", flush=True)
    drawings = GC.prerender(_draw_job, DRAW, workers=workers, initializer=GC.install_genkan, initargs=(G,))
    print(f"[{SHOT}] drawings done in {time.time() - t0:.1f}s", flush=True)
    if stills is not None:
        imgs = dict(zip(stills, core.render_frames(render_frame, stills, workers=min(workers, len(stills)),
                                                   initializer=_init_frames, initargs=(drawings, G))))
        for f in stills:
            core.save_image(os.path.join(P_ROOT, "review", f"{SHOT}_f{f:04d}.png"), imgs[f])
        print(f"[{SHOT}] stills {stills} in {time.time() - t0:.1f}s")
        return
    keep = set(core.sample_indices(N, 12)) | set(KEY_FRAMES)
    out = os.path.join(P_ROOT, "renders", f"{SHOT}.mp4")
    kept = core.render_video(render_frame, list(range(N)), out, workers=workers, initializer=_init_frames,
                             initargs=(drawings, G), keep=keep)
    GC.sheet_and_keys(kept, N, SHOT, KEY_FRAMES)
    with open(os.path.join(P_ROOT, "renders", f"{SHOT}_cues.json"), "w") as fh:
        json.dump(cues(), fh, indent=1, ensure_ascii=False)
    print(f"[{SHOT}] wrote {out} ({N} frames) in {time.time() - t0:.1f}s", flush=True)


if __name__ == "__main__":
    main(sys.argv[1:])
