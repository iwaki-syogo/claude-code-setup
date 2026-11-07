"""S08b (135 f, 1:03.5-1:08.0) - red-day night: the doorbell, the robot hops up, opens the door,
a navy sleeve + white cotton work glove hand over the kraft parcel, a small bow.

Door view, night (cache genkan_door_view_night), warm bulb above the step, outside #34406B.
  f0-11    sitting relaxed on the step edge, back view (held drawing)
  f12      doorbell: the head snaps up, the antenna perks (spring lag)
  f16-23   hops up (rise_from_sit keys, compressed, on twos)
  f24-31   two quick steps to the door (walk drawings on ones)
  f32-37   right mitten to the hikite (twos)
  f38-47   slides door_left open with the hand (twos), f48-57 the panel glides on to fully open
  f56-79   the sleeve (#2F3E63) + 軍手 bring the parcel in from the right, f74-79 offered (held)
  f80-109  receive_box t 0->1 (twos); the glove pushes the box into the mittens, then withdraws
  f110-134 a small bow (ぺこり: torso + head dip ~12 deg and back, on twos)
Run:  ./.venv/bin/python shots/s08b.py   -> renders/S08b.mp4, renders/S08b_cues.json, review/S08b_*
"""
from __future__ import annotations

import json
import math
import os
import sys
import time

import numpy as np

P_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if P_ROOT not in sys.path:
    sys.path.insert(0, P_ROOT)

from lib import core, fx, paint  # noqa: E402
from lib import robot as R  # noqa: E402
from shots import door_common as dc  # noqa: E402
from shots import genkan_common as gc  # noqa: E402

N = 135
GLOBAL0 = 1905                      # 1:03.5 at 30 fps
SET = "genkan_door_view_night"
BASE = (-1.50, 3.62)                # local frame origin (BG x, z): the seat root on the step edge
Z_STAND = 0.17                      # rise_from_sit ends 0.17 m forward
Z_WALK = 0.40                       # two quick steps
Z_DOOR = Z_STAND + Z_WALK           # where it opens the door
Z_MEET = Z_DOOR + 0.12              # small step toward the opening before the handover
TURN = -30.0                        # body turn toward the parcel (to the robot's right)
BOX_RC = np.array([-0.30, 0.70, 0.31])   # offered parcel, robot-centred frame (before the turn)
BOX_SIZE = R.HUG_PARCEL["size"]
ANCHOR_Y = 0.15


def door_open(f):
    if f < 38:
        return 0.0
    if f < 48:
        return 0.40 * R.ease((f - 38) / 10.0)
    return 0.40 + 0.60 * (1 - (1 - min(1.0, (f - 48) / 10.0)) ** 2.2)


def drawing_frame(f):
    return f if 24 <= f <= 31 else (f // 2) * 2


def _ry(deg):
    a = math.radians(deg)
    c, s = math.cos(a), math.sin(a)
    return np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]])


def _turn(p, deg, about):
    """Rotate a whole pose about the vertical axis through `about` (local frame)."""
    M = _ry(deg)
    q = p.copy()
    yaw, pitch, roll = p.root_rot
    q.root_rot = (yaw + deg, pitch, roll)
    q.root_pos = about + M @ (p.root_pos - about)
    return q


def _hand_rest(p, side):
    W = p.fk()
    Rw, tw = W["wrist_" + side]
    return tw + Rw @ np.array([0, -R.HAND_OFF, 0])


def _stand_at(z):
    p = R.pose_stand()
    p.root_pos = p.root_pos + np.array([0.0, 0.0, z])
    return p


def _rig_for(G, p):
    rxl, _, rzl = p.root_pos
    return dc.DoorRig(G, BASE[0] + rzl, BASE[1] + rxl, anchor_y=ANCHOR_Y), np.array([rxl, 0.0, rzl])


# ------------------------------------------------------------------------------- the parcel path

def box_offer_local(f):
    """Parcel centre (local frame) while the glove carries it in (f56-79)."""
    centre = np.array([0.0, 0.0, Z_MEET])
    end = centre + BOX_RC
    start = dc.local_of(BASE, np.array([0.20, 0.82, 2.40]))       # outside, still behind door_right
    u = min(1.0, max(0.0, (f - 56) / 18.0))
    u = 1 - (1 - u) ** 2.4
    arc = np.array([0.0, 0.05 * math.sin(math.pi * u), 0.0])
    return start + (end - start) * u + arc


def receive(fd):
    """receive_box in the turned body: returns (pose, parcel prop) in the local frame."""
    t = min(1.0, max(0.0, (fd - 80) / 29.0))
    centre = np.array([0.0, 0.0, Z_MEET])
    b_turned = _ry(-TURN) @ BOX_RC                 # the box in the turned robot's own frame
    p, prop = R.receive_box(t, box_from=tuple(b_turned))
    p.root_pos = p.root_pos + centre
    p = _turn(p, TURN, centre)
    off = np.asarray(prop.offset) + centre
    off = centre + _ry(TURN) @ (off - centre)
    prop = R.Prop("parcel", attach="world", offset=tuple(off), rot=(0, TURN, 0), size=BOX_SIZE)
    return p, prop, t


# ------------------------------------------------------------------------------------- poses

def robot_pose(G, fd):
    """(pose, props) of the drawing that starts at frame fd (local frame)."""
    props = []
    if fd < 16:
        p = R.pose_sit_step(0.30)
        p.set("torso", pitch=11, roll=-1.5)
        p.set("neck", pitch=3)
        if fd < 12:
            p.set("head", pitch=9, roll=5, yaw=-4)
        else:                                       # doorbell: snaps up toward the door
            k = 1.0 if fd >= 14 else 0.75
            p.set("torso", pitch=11 - 6 * k)
            p.set("head", pitch=9 - 16 * k, roll=5 - 4 * k, yaw=-4 + 2 * k)
        return p, props
    if fd < 24:
        t = {16: 0.30, 18: 0.58, 20: 0.80, 22: 1.0}[fd]
        return R.rise_from_sit(t, 0.30), props
    if fd < 32:
        k = fd - 24
        p = R.pose_walk((k + 1) / 8.0, stride_deg=30.0)
        p.root_pos = p.root_pos + np.array([0.0, 0.0, Z_STAND + Z_WALK * (k + 1) / 8.0])
        p.set("torso", pitch=9, roll=-3 * math.sin(2 * math.pi * (k + 1) / 8))
        return p, props
    if fd < 58:
        p = _stand_at(Z_DOOR)
        p.set("torso", pitch=4)
        p.set("head", pitch=-2, yaw=-6)
        rig, off = _rig_for(G, p)

        def handle_local(door):
            return dc.ortho_target(G, rig, G.handle_at(door), z_ahead=0.30, y=0.80) + off

        rest = _hand_rest(p, "R")
        if fd < 38:
            u = R.ease((fd - 32) / 5.0)
            p.reach("R", rest + (handle_local(0.0) - rest) * u)
            p.set("wrist_R", yaw=60 * u, pitch=-10 * u)
        elif fd < 48:
            u = R.ease((fd - 38) / 10.0)
            p.set("torso", pitch=4 + 2 * u, yaw=-8 * u, roll=-2 * u)
            p.root_pos = p.root_pos + np.array([-0.03 * u, 0.0, 0.0])
            p.reach("R", handle_local(door_open(fd)))
            p.set("wrist_R", yaw=60, pitch=-10)
        else:
            u = R.ease((fd - 48) / 9.0)
            p.set("torso", pitch=6 - 2 * u, yaw=-8 + 4 * u, roll=-2 * (1 - u))
            p.root_pos = p.root_pos + np.array([-0.03 * (1 - u), 0.0, 0.0])
            a = handle_local(0.40)
            p.reach("R", a + (rest - a) * u)
            p.set("wrist_R", yaw=60 * (1 - u), pitch=-10 * (1 - u))
        return p, props
    if fd < 80:
        # a small step toward the opening, then waits; the body turns toward the parcel as it comes in
        u = R.ease((fd - 58) / 8.0)
        p = _stand_at(Z_DOOR + (Z_MEET - Z_DOOR) * u)
        if fd < 66:
            p.set("torso", pitch=5)
        tt = R.ease(min(1.0, max(0.0, (fd - 64) / 12.0)))
        p = _turn(p, TURN * tt, np.array([0.0, 0.0, Z_MEET]))
        p.set("head", pitch=6 * tt, yaw=-10 * (1 - tt))
        props.append(R.Prop("parcel", attach="world", offset=tuple(box_offer_local(fd)), rot=(0, TURN, 0), size=BOX_SIZE))
        return p, props
    p, prop, t = receive(min(fd, 109))
    props.append(prop)
    if fd >= 110:                                   # ぺこり
        k = {110: 0.35, 112: 0.75, 114: 1.0, 116: 1.0, 118: 1.0, 120: 1.0, 122: 0.7, 124: 0.35}.get(fd, 0.0)
        p.set("torso", pitch=-3 + 12 * k)
        p.set("head", pitch=6 + 10 * k, roll=8)
    return p, props


# -------------------------------------------------------------------------------- secondary

_SEC = {}


def _secondary_table(G):
    if "t" in _SEC:
        return _SEC["t"]
    pts, Rs = [], []
    for f in range(N):
        p, _ = robot_pose(G, drawing_frame(f))
        W = p.fk()
        pts.append(W["head"][1]); Rs.append(W["head"][0])
    lag = R.spring_lag(np.array(pts))
    _SEC["t"] = (lag, Rs)
    return _SEC["t"]


def secondary(G, fd):
    lag, Rs = _secondary_table(G)
    base = R.Secondary()
    if fd >= 12:
        tt = (fd - 12) / 30.0
        kick = math.exp(-tt * 9.0) * math.cos(tt * 30.0)
        base = R.Secondary(antenna_bend=(-26.0 * kick, 3.0 * kick))
    return R.lag_to_secondary(lag[fd], Rs[fd], base=base)


# ------------------------------------------------------------------------- sleeve + glove

SLEEVE, SLEEVE_SH, SLEEVE_RIM, SLEEVE_INK = "#2F3E63", "#212C49", "#E9B878", "#141A2E"
GLOVE, GLOVE_SH, GLOVE_INK = "#EEEBE3", "#BDB7C9", "#5A5468"


def glove_frame(fd):
    """(box centre local, glove withdraw 0..1) or None when no glove is in the picture."""
    if fd < 56:
        return None
    if fd < 80:
        return box_offer_local(fd), 0.0
    _, prop, t = receive(min(fd, 109))
    w = min(1.0, max(0.0, (fd - 96) / 18.0))
    if w >= 1.0:
        return None
    hold = np.asarray(prop.offset) if t <= 0.62 else np.asarray(receive(80 + int(0.62 * 29))[1].offset)
    return hold, R.ease(w)


def _box_pts(cam, origin, centre_local, pts_box):
    """Box-frame points -> canvas px through the robot's ortho camera of this drawing."""
    rot = _ry(TURN)
    P = centre_local + (rot @ np.asarray(pts_box, np.float64).T).T
    rig = dc.DoorRig.__new__(dc.DoorRig)
    rig.ox, rig.oz = origin
    Pbg = np.stack([P[:, 2] + BASE[0], P[:, 1], P[:, 0] + BASE[1]], 1)      # local -> BG
    Q = rig.to_robot(Pbg)
    return cam.project(Q), cam.depth_of(Q)


def sleeve_hooks(G, fd, lay):
    """2-D cel shapes of the delivery person's arm, built on the parcel's projected near edge:
    sleeve + knitted glove cuff (before the door panels) and the gloved hand - fingers wrapped
    under the near bottom edge, thumb up the side - in front of the parcel (after the robot)."""
    gf = glove_frame(fd)
    if gf is None:
        return None, None
    centre, w = gf
    hx, hy, hz = BOX_SIZE
    corners = [(sx * hx, -hy, sz * hz) for sx in (-1, 1) for sz in (-1, 1)] + [(0.0, 0.0, 0.0)]
    q, dep = _box_pts(lay.cam, lay.origin, centre, corners)
    box_depth = float(dep[-1])
    bot = sorted(range(4), key=lambda i: dep[i])[:2]          # near bottom edge (closest to the camera)
    a_, b_ = q[bot[0]], q[bot[1]]
    BL, BR = (a_, b_) if a_[0] < b_[0] else (b_, a_)
    sc = float(lay.cam.scale)
    m = sc / 520.0
    ed = (BR - BL) / max(np.linalg.norm(BR - BL), 1e-6)
    dn = np.array([-ed[1], ed[0]])
    if dn[1] < 0:
        dn = -dn
    L = float(np.linalg.norm(BR - BL))
    shift = np.array([1.0, 0.18]) * (300.0 * m) * w

    def P(v):
        return np.asarray(v, np.float64) + shift

    wrist = P(BR + ed * 14 * m + dn * 12 * m)
    cuff_end = P(BR + ed * 44 * m + dn * 22 * m)
    far = P(BR + ed * 330 * m + dn * 105 * m)

    def outside_hook(canvas):
        t = np.linspace(0, 1, 9)
        mid = (cuff_end + far) / 2 + dn * 10 * m
        path = ((1 - t) ** 2)[:, None] * cuff_end + (2 * (1 - t) * t)[:, None] * mid + (t ** 2)[:, None] * far
        wd = (46 + 22 * t) * m
        outline, shade, hi = dc.tube_polys(path, wd)
        canvas = dc._ink_fill(canvas, [outline], SLEEVE, SLEEVE_SH, [shade], SLEEVE_RIM, [hi[1:]], ink=SLEEVE_INK, ink_w=2.2)
        band = dc.tube_polys(path[:3], wd[:3] + 2 * m)
        canvas = dc._ink_fill(canvas, [band[0]], "#26335A", "#1B2440", [band[1]], SLEEVE_RIM, [band[2][1:]], ink=SLEEVE_INK, ink_w=2.0)
        fold = paint.line_mask_local([path[4:7] + dn * 6 * m], width=1.6 * max(m, 0.8), clip_hw=canvas.shape[:2])
        if fold[0] is not None:
            x0, y0, x1, y1 = fold[1]
            canvas[y0:y1, x0:x1] += (core.hex_rgb(SLEEVE_INK) - canvas[y0:y1, x0:x1]) * (fold[0] * 0.6)[..., None]
        if w > 0.12:     # the hand let go: a loose gloved fist leads the arm out
            fist = dc_ell(wrist - ed * 14 * m + dn * 2 * m, 20 * m, 15 * m, ang_of(cuff_end, wrist))
            canvas = dc._ink_fill(canvas, [fist], GLOVE, GLOVE_SH, [dc_ell(wrist - ed * 12 * m + dn * 8 * m, 15 * m, 7 * m, 0.0)],
                                  None, None, ink=GLOVE_INK, ink_w=1.6)
        cf = dc.tube_polys(np.array([wrist, cuff_end]), np.array([30, 40]) * m)          # knitted cuff of the glove
        canvas = dc._ink_fill(canvas, [cf[0]], "#E7E3D9", GLOVE_SH, [cf[1]], None, None, ink=GLOVE_INK, ink_w=1.7)
        return canvas

    def front_hook(canvas):
        if w > 0.12:
            return canvas
        Hc, Wc = canvas.shape[:2]
        rob = np.zeros((Hc, Wc), np.float32)
        a = lay.rgba[..., 3].astype(np.float32) * (lay.depth < box_depth - 0.06)
        gc._paste(rob, a, lay.x0, lay.y0)
        keep = 1.0 - np.clip(rob, 0, 1)
        qe, _ = G.cam.project(np.array([[-0.035, 0.0, 2.63], [-0.035, 1.8, 2.63]]))
        xe = float(qe[:, 0].mean())
        keep = keep * np.clip(xe - (np.arange(Wc, dtype=np.float32)[None, :] + 0.5), 0, 1)
        # palm + fingers: one rounded shape under the near bottom edge, its top lapping over the edge
        x_tip = BL + (BR - BL) * 0.30
        top_l, top_r = P(x_tip - dn * 7 * m), P(BR + ed * 6 * m - dn * 7 * m)
        bot_r, bot_l = P(BR + ed * 16 * m + dn * 16 * m), P(x_tip + dn * 11 * m)
        tip_c = P(x_tip + dn * 2 * m)
        arc = [tip_c + (-ed * np.cos(a) + dn * np.sin(a)) * 9.5 * m for a in np.linspace(-np.pi / 2, np.pi / 2, 9)]
        hand = np.vstack([np.array(arc)[::-1], [top_r], [bot_r], [bot_l]])
        hand = np.vstack([[top_l], hand[1:]])
        sh = np.vstack([P(x_tip + dn * 5 * m), P(BR + ed * 12 * m + dn * 7 * m), bot_r, bot_l])
        canvas = dc._ink_fill(canvas, [hand], GLOVE, GLOVE_SH, [sh], None, None, ink=GLOVE_INK, ink_w=1.6, mask_out=keep)
        # finger separations (three short lines at the curled tips)
        segs = [np.array([P(x_tip + ed * (12 + 11 * k) * m - dn * 6 * m), P(x_tip + ed * (13 + 11 * k) * m + dn * 4 * m)])
                for k in range(3)]
        ln = paint.line_mask_local(segs, width=1.3 * max(m, 0.8), clip_hw=(Hc, Wc))
        if ln[0] is not None:
            x0, y0, x1, y1 = ln[1]
            canvas[y0:y1, x0:x1] += (core.hex_rgb(GLOVE_INK) - canvas[y0:y1, x0:x1]) * (ln[0] * keep[y0:y1, x0:x1] * 0.85)[..., None]
        # thumb up the right side of the parcel
        th = dc.tube_polys(np.array([P(BR + ed * 4 * m + dn * 2 * m), P(BR + ed * 1 * m - dn * 30 * m)]), np.array([15, 12]) * m)
        canvas = dc._ink_fill(canvas, [th[0]], GLOVE, GLOVE_SH, [th[1]], None, None, ink=GLOVE_INK, ink_w=1.5, mask_out=keep)
        return canvas

    return outside_hook, front_hook


def dc_ell(c, rx, ry, ang, n=28):
    t = np.linspace(0, 2 * np.pi, n, endpoint=False)
    ca, sa = math.cos(ang), math.sin(ang)
    x, y = np.cos(t) * rx, np.sin(t) * ry
    return np.stack([c[0] + x * ca - y * sa, c[1] + x * sa + y * ca], 1)


def ang_of(a, b):
    return math.atan2(b[1] - a[1], b[0] - a[0])


# ----------------------------------------------------------------------------------- frames

def spec_for(G, fd):
    p, props = robot_pose(G, fd)
    rxl, _, rzl = p.root_pos
    seated = fd < 18
    chest = np.array([BASE[0] + rzl, (0.30 if seated else 0.0) + 0.62, BASE[1] + rxl])
    return dict(pose=p, base_bg=BASE, props=props, anchor_y=ANCHOR_Y, light=dc.light_bulb(chest),
                face=R.Face("surprised" if 12 <= fd < 30 else "happy" if fd >= 100 else "neutral"),
                sec=secondary(G, fd), overgrowth=0.0, drawing_index=fd, shadow_travel=dc.bulb_travel(chest)), seated


def _init():
    G = dc.door_set(SET)
    _secondary_table(G)


def frame(f):
    G = dc.door_set(SET)
    fd = drawing_frame(f)
    spec, seated = spec_for(G, fd)
    lay = dc.render_drawing(G, spec)
    dc.occlude_by_step(G, lay)
    ox, oz = lay.origin
    if seated:
        rig = dc.DoorRig(G, ox, oz, anchor_y=ANCHOR_Y)
        contact = rig.contact_shadow(strength=0.9)
    else:
        contact = dc.foot_ao(G, ox, oz, strength=0.6)
    if 56 <= fd < 80:      # the parcel slides out from behind the edge of door_right (matte right of it)
        q, _ = G.cam.project(np.array([[-0.035, 0.0, 2.63], [-0.035, 1.8, 2.63]]))
        xe = float(q[:, 0].mean())
        rg = lay.rgba.astype(np.float32)
        xs = np.arange(lay.x0, lay.x0 + rg.shape[1], dtype=np.float32)[None, :] + 0.5
        rg[..., 3] *= np.clip(xe - xs, 0, 1)
        lay.rgba = rg.astype(np.float16)
    oh, fh = sleeve_hooks(G, fd, lay)
    can = dc.compose(G, door_open=door_open(f), robot=lay, contact=contact, outside_hook=oh, front_hook=fh,
                     night_shadow=0.62)
    out = dc.view(G, can, zoom=1.03 + 0.03 * R.ease(f / (N - 1)), focus=G.open_center)
    img = fx.finish(out, "red_night", GLOBAL0 + f)
    return core.to_uint8(np.clip(img, 0, 1))


CUES = dict(doorbell=12, antenna_perk=12, hop_up=18, landing=20, steps=[25, 29], hand_on_handle=37,
            door_slide=[38, 58], sleeve_enters=56, box_offered=74, box_handover=93, glove_withdraws=96,
            bow=[110, 126])


def main(workers=4):
    t0 = time.time()
    keys = [14, 74, 104]
    out = os.path.join(P_ROOT, "renders", "S08b.mp4")
    kept = core.render_video(frame, list(range(N)), out, workers=workers, initializer=_init,
                             keep=set(core.sample_indices(N, 12)) | set(keys))
    gc.sheet_and_keys(kept, N, "S08b", keys)
    cues = dict(shot="S08b", frames=N, fps=30, global_start_frame=GLOBAL0, **CUES,
                note="shot-local 0-based frames; door_slide = [start, fully open]; bow = [down, back up]")
    with open(os.path.join(P_ROOT, "renders", "S08b_cues.json"), "w") as fh:
        json.dump(cues, fh, indent=1)
    print(f"S08b: {N} frames in {time.time() - t0:.1f}s")


if __name__ == "__main__":
    main()
