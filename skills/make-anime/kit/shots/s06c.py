"""S06c (75 f, 0:41.5-0:44.0) - the robot throws the sliding door open; golden light floods in.

Door view, morning (cache genkan_door_view_morning).  Back view of the robot (overgrowth 0.2:
a few bits of moss left), foreground-left, facing the closed door.
  f0-11   one and a half steps to the door (pose_walk drawings, on twos)
  f12-19  left mitten to the hikite (on twos)
  f20-27  anticipation: twist left, lean back, sink (on twos)
  f28-35  SLAM on ones: door_left flies open in 6 frames, 1-frame bounce at f34
  f36-74  golden light: sun_mask -> sun_mask_open, open shafts, grade -> 'awaken_gold', the robot
          becomes a backlit silhouette with a gold rim, petals blow in toward the camera on the
          gust, soft white-out f60-74 (transition into the summer montage).
Run:  ./.venv/bin/python shots/s06c.py   -> renders/S06c.mp4, renders/S06c_cues.json, review/S06c_*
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

from lib import core, fx  # noqa: E402
from lib import robot as R  # noqa: E402
from shots import door_common as dc  # noqa: E402
from shots import genkan_common as gc  # noqa: E402

N = 75
GLOBAL0 = 1245                      # 0:41.5 at 30 fps
SET = "genkan_door_view_morning"
BASE = (-0.80, 2.98)                # local robot frame origin (BG x, z): centred in the future opening
WALK_END_Z = 0.20                   # local metres walked toward the door
DOOR = {28: 0.12, 29: 0.32, 30: 0.55, 31: 0.76, 32: 0.92, 33: 1.0, 34: 0.965}


def door_open(f):
    if f < 28:
        return 0.0
    return DOOR.get(f, 1.0)


def drawing_frame(f):
    """First frame of the drawing shown at f (twos, except the slam on ones)."""
    return f if 28 <= f <= 35 else (f // 2) * 2


def _stand(z):
    p = R.pose_stand()
    p.root_pos = p.root_pos + np.array([0.0, 0.0, z])
    return p


def _hand_rest(p, side):
    W = p.fk()
    Rw, tw = W["wrist_" + side]
    return tw + Rw @ np.array([0, -R.HAND_OFF, 0])


def robot_pose(G, fd):
    """Pose (local frame) of the drawing that starts at frame fd."""
    if fd < 12:
        d = fd // 2
        p = R.pose_walk((d + 2) / 8.0, stride_deg=24.0)
        p.root_pos = p.root_pos + np.array([0.0, 0.0, WALK_END_Z * (d + 1) / 6.5])
        p.set("torso", pitch=6, roll=-2.5 * math.sin(2 * math.pi * (d + 2) / 8))
        return p
    p = _stand(WALK_END_Z)
    p.set("torso", pitch=4)
    p.set("head", pitch=-3)
    # the rig at this root, to aim the hand in the painted camera's picture
    rxl, _, rzl = p.root_pos
    rig = dc.DoorRig(G, BASE[0] + rzl, BASE[1] + rxl)
    off = np.array([rxl, 0.0, rzl])

    def handle_local(door):
        return dc.ortho_target(G, rig, G.handle_at(door), z_ahead=0.30, y=0.80) + off

    if fd < 20:
        u = R.ease((fd - 12) / 7.0)
        rest = _hand_rest(p, "L")
        p.set("torso", pitch=4 + 3 * u)
        p.reach("L", rest + (handle_local(0.0) - rest) * u)
        p.set("wrist_L", yaw=60 * u, pitch=-10 * u)
        return p
    if fd < 28:
        k = R.ease((fd - 20) / 6.0)
        p.root_pos = p.root_pos + np.array([0.012 * k, -0.012 * k, -0.01 * k])
        p.set("torso", pitch=7 - 10 * k, yaw=10 * k)
        p.set("head", pitch=-3 - 3 * k, yaw=6 * k)
        p.set("shoulder_R", pitch=-8 * k, roll=14 + 6 * k)
        p.set("elbow_R", pitch=-25 * k)
        p.reach("L", handle_local(0.0))
        p.set("wrist_L", yaw=60, pitch=-10)
        return p
    # --- slam (ones) and follow-through ----------------------------------------------------
    if fd <= 35:
        prog = {28: 0.45, 29: 0.85, 30: 1.08, 31: 1.12, 32: 1.08, 33: 1.0, 34: 1.0, 35: 1.0}[fd]
        yaw = 10 + (-26 - 10) * min(prog, 1.12) / 1.12
        if fd >= 33:
            yaw = -22 - 2 * (35 - fd)
        p.root_pos = p.root_pos + np.array([-0.035 * min(prog, 1.0), -0.006, 0.025 * min(prog, 1.0)])
        p.set("torso", pitch=-3 + 13 * min(prog, 1.0), yaw=yaw, roll=-3 * min(prog, 1.0))
        p.set("head", pitch=-6 + 4 * min(prog, 1.0), yaw=-8 * min(prog, 1.0))
        p.set("shoulder_R", pitch=22 * min(prog, 1.0), roll=22)
        p.set("elbow_R", pitch=-35)
        hand_door = min(door_open(fd), 0.36)
        tgt = handle_local(hand_door)
        if fd >= 30:          # released: the arm swings on, down and across in front of the body
            u = R.ease(min(1.0, (fd - 29) / 3.0))
            tgt = handle_local(0.36) + (follow_point(p) - handle_local(0.36)) * u
        p.reach("L", tgt)
        p.set("wrist_L", yaw=60, pitch=-10)
        return p
    s = R.ease((fd - 36) / 22.0)
    p.root_pos = p.root_pos + np.array([-0.035, -0.006 * (1 - s), 0.025])
    p.set("torso", pitch=10 - 7 * s, yaw=-22 + 12 * s, roll=-3 * (1 - s))
    p.set("head", pitch=-2 - 6 * s, yaw=-8 * (1 - s))
    p.set("shoulder_R", pitch=22 * (1 - s), roll=22 - 8 * s)
    p.set("elbow_R", pitch=-35 + 20 * s)
    rest = _hand_rest(_stand(WALK_END_Z), "L") + np.array([-0.035, 0, 0.025])
    out_ = follow_point(p)
    p.reach("L", out_ + (rest - out_) * R.ease(max(0.0, fd - 44) / 24.0))
    p.set("wrist_L", yaw=60 * (1 - s), pitch=-10 * (1 - s))
    return p


def follow_point(p):
    """Where the left mitten ends after throwing the door: low, in front, a little to the right."""
    return np.array([p.root_pos[0], 0.0, p.root_pos[2]]) + np.array([-0.07, 0.40, 0.24])


def gust(f):
    return float(core.smoothstep(30, 36, f)) * (1.0 - 0.25 * float(core.smoothstep(50, 74, f)))


def secondary(fd):
    g = gust(fd)
    return R.Secondary(antenna_bend=(-18.0 * g, 4.0 * g), scarf_wind=(0.25 * g, 0.15 * g, -1.3 * g),
                       scarf_phase=fd * 1.1, scarf_flutter=0.75 * g)


def light_for(fd):
    t = float(core.smoothstep(29, 36, fd))
    return dc.mix_light(dc.light_door_closed(), dc.light_door_open(), t)


def spec_for(G, fd):
    return dict(pose=robot_pose(G, fd), base_bg=BASE, light=light_for(fd), face=R.Face("determined"),
                sec=secondary(fd), overgrowth=0.2, drawing_index=fd, shadow_travel=dc.SUN_TRAVEL,
                shadow_light=dc.light_door_open())


def zoom_for(f):
    if f <= 33:
        return 1.04 + 0.04 * R.ease(f / 33.0)
    return 1.08 + 0.07 * R.ease((f - 33) / 41.0)


SHAKE = {33: (0.0, 5.0), 34: (0.0, -3.0), 35: (0.0, 1.0)}
_PET = {}


NEAR_PETALS = [   # (f_start, f_end, start xy, end xy, size px start, end, spin) - designed passes by the lens
    (36, 46, (1000, 430), (1700, 110), 55, 175, 0.9),
    (40, 50, (900, 610), (180, 840), 50, 160, -0.8),
    (45, 55, (1060, 660), (1860, 930), 45, 150, 1.1),
    (49, 59, (960, 390), (430, 70), 40, 140, -1.0),
]


def draw_near_petals(img, f):
    """A few large petals swirl past the camera, out of focus (output space, after view())."""
    outline = fx._petal_outline()
    pts3 = np.concatenate([outline, np.zeros((len(outline), 1))], 1)
    for k, (fa, fb, a, b, s0, s1, spin) in enumerate(NEAR_PETALS):
        if not (fa <= f <= fb):
            continue
        u = (f - fa) / float(fb - fa)
        e = u ** 1.6                                      # accelerating toward the lens
        a_, b_ = np.asarray(a, np.float64), np.asarray(b, np.float64)
        mid = (a_ + b_) / 2 + np.array([-(b_ - a_)[1], (b_ - a_)[0]]) * 0.18 * (1 if k % 2 else -1)   # curl
        pos = (1 - e) ** 2 * a_ + 2 * (1 - e) * e * mid + e ** 2 * b_
        sz = s0 + (s1 - s0) * e
        td = float(core.hold_frame(f, 2))
        Rm = fx._rot3(np.array([0.7 + spin * 0.30 * td]), np.array([0.3 + spin * 0.22 * td]), np.array([k * 1.3 + spin * 0.12 * td]))[0]
        qq = pts3 @ Rm.T
        front = Rm[2, 2] >= 0
        col = core.hex_rgb("#F6C4D0" if front else "#FBDDE4")
        blur = max(0.0, (sz - 40.0) / 11.0)
        fx._fill_poly_patch(img, qq[:, :2] * sz + pos, col, blur, alpha=0.9)
    return img


def _init():
    G = dc.door_set(SET)
    _PET["p"] = dc.GustPetals(G, "s06c", 170, 31, 66, speed=(2.6, 4.4), size_m=(0.024, 0.036), burst=(31, 42, 0.45),
                              swirl=0.55)



def frame(f):
    G = dc.door_set(SET)
    if "p" not in _PET:
        _init()
    fd = drawing_frame(f)
    spec = spec_for(G, fd)
    lay = dc.render_drawing(G, spec)
    dc.occlude_by_step(G, lay)
    do = door_open(f)
    k_back = float(core.smoothstep(31, 37, f))
    k_pre = 1.0 - float(core.smoothstep(30, 34, f))
    bright = dc.opening_mask(G, do)
    dc.rim_backlit(lay, bright, width=6.0, strength=1.9 * k_back, color="#FFD98A",
                   darken=0.30 * k_pre + 0.86 * k_back, dark_col="#2E2A48", light_px=G.open_center + np.array([0.0, -200.0]))
    ox, oz = lay.origin
    k_open = float(core.smoothstep(32, 46, f))
    k_spill = float(core.smoothstep(32.5, 36.5, f))      # floor + walls catch the flood in 4 frames
    dim = 0.66 * (1.0 - k_spill)
    can = dc.compose(G, door_open=do, sun_open=min(1.0, do * 1.05), sun_strength=0.40 + 0.80 * k_spill + 0.12 * k_open,
                     robot=lay, contact=dc.foot_ao(G, ox, oz), shafts_amt=0.10 + 0.12 * k_spill,
                     shafts_open_amt=0.22 + 0.40 * k_spill, room_dim=dim, dim_rgb="#55578A",
                     room_warm=0.06 * k_spill * (1.0 - 0.4 * float(core.smoothstep(45, 70, f))))
    z = zoom_for(f)
    focus = G.open_center
    sh = SHAKE.get(f, (0.0, 0.0))
    out = dc.view(G, can, zoom=z, focus=focus, shake=sh)
    k_rays = float(core.smoothstep(32.5, 35.0, f)) * (1.0 - 0.45 * float(core.smoothstep(42, 62, f)))
    if k_rays > 0:     # 7 broad soft rays fanning in through the gap toward the camera (robot blocks them)
        rob_a = np.zeros(can.shape[:2], np.float32)
        gc._paste(rob_a, lay.rgba[..., 3].astype(np.float32), lay.x0, lay.y0)
        src = np.clip(bright - rob_a * 1.2, 0, 1)
        src_v = dc.view(G, np.repeat(src[..., None], 3, -1), zoom=z, focus=focus, shake=sh)[..., 0]
        cen = dc.canvas_to_view(G, G.open_center + np.array([-40.0, -150.0]), z, focus, sh)
        rays = dc.ray_fan(src_v, cen, n_rays=7, phase=0.5, reach=0.28)
        rob_v = dc.view(G, np.repeat(rob_a[..., None], 3, -1), zoom=z, focus=focus, shake=sh)[..., 0]
        rays = rays * (1.0 - 0.9 * rob_v)          # the robot's own shadow volume: no rays over it
        out = out + rays[..., None] * core.hex_rgb("#FFD98A") * (0.85 * k_rays)
    _PET["p"].draw(out, f, zoom=z, focus=focus, shake=sh)
    draw_near_petals(out, f)
    g = GLOBAL0 + f
    kg = float(core.smoothstep(33, 46, f))
    bloom = 0.14 + 0.22 * float(core.smoothstep(34, 70, f))
    a = fx.finish(out, "awaken_dark", g, bloom_strength=bloom) if kg < 1 else None
    b = fx.finish(out, "awaken_gold", g, bloom_strength=bloom) if kg > 0 else None
    img = a if b is None else (b if a is None else a + (b - a) * kg)
    w = float(core.smoothstep(58, 73, f)) ** 1.3
    if w > 0:
        img = img + (core.hex_rgb("#FFF8E8") - img) * w
    return core.to_uint8(np.clip(img, 0, 1))


CUES = dict(steps=[0, 8], stop=12, hand_on_handle=19, anticipation=20, door_slide_start=28, door_slam=33,
            wind_petals_burst=31, white_out_start=58, white_out_full=73)


def main(workers=4):
    t0 = time.time()
    G = dc.door_set(SET)
    keys = [20, 33, 50]
    out = os.path.join(P_ROOT, "renders", "S06c.mp4")
    tmp = os.path.join(P_ROOT, "renders", ".S06c.rendering.%d.mp4" % os.getpid())   # readers never see a half file
    kept = core.render_video(frame, list(range(N)), tmp, workers=workers, initializer=_init,
                             keep=set(core.sample_indices(N, 12)) | set(keys))
    os.replace(tmp, out)
    gc.sheet_and_keys(kept, N, "S06c", keys)
    cues = dict(shot="S06c", frames=N, fps=30, global_start_frame=GLOBAL0, **CUES,
                note="frame numbers are shot-local (0-based); door_slam = panel hits the stop, bounce on f34")
    cues_path = os.path.join(P_ROOT, "renders", "S06c_cues.json")
    with open(cues_path + ".tmp", "w") as fh:
        json.dump(cues, fh, indent=1)
    os.replace(cues_path + ".tmp", cues_path)
    print(f"S06c: {N} frames in {time.time() - t0:.1f}s")


if __name__ == "__main__":
    main()
