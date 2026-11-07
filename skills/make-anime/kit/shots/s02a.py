"""S02a - entrance (outside), dusk, 105 frames (0:05.0-0:08.5).

The robot, a paper bag with a leek in its left hand, walks in from frame left along the lane
(8-drawing pose_walk cycle on twos, stance foot planted), stops in front of the mailbox and
settles (f58-66), turns to it (3/4 back), raises the free right mitten to the lid (f70-84) and
flips it open (35 deg f86, 70 deg f92), hold to f104.  Backlit dusk: orange rim, purple shade,
long shadow to the right on the lane.  Camera: slow zoom-out + pan to the right (f0-70).

    ./.venv/bin/python shots/s02a.py [--still f f f]
"""
from __future__ import annotations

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
from lib.sets import house_ext as HX  # noqa: E402
from shots import house_common as HC  # noqa: E402

SHOT, N, VERSION, PRESET, GLOBAL0 = "S02a", 105, "dusk", "evening", 150
P0 = (-1.45, 3.62)
STOP = (-0.21, 4.10)
STRIDE = 31.0
WALK_LAST = 56                      # last walk drawing frame (on twos from 0)
KEYS = (20, 62, 96)


def lid_edge(angle):
    a = math.radians(angle)
    yh, D = HX.MB["y1"] + 0.02, HX.MB["d"] + 0.01
    return np.array([HX.MB["x0"] + 0.03, yh + D * math.sin(a) - 0.015, HX.ZW - D * math.cos(a) - 0.03])


def specs():
    """One entry per drawing: (start_frame, dict)."""
    out = []
    nw = WALK_LAST // 2
    pos, heading = HC.walk_plan(P0, STOP, nw, STRIDE)
    for i in range(nw + 1):
        out.append((2 * i, dict(kind="walk", k=i % 8, root=tuple(pos[i]), yaw=heading)))
    yaw_mb = 138.0
    # stop: f58 overshoot lean, f60/62 settle, f64 hold; turn f66-70; reach f72-84; open f86-92
    out.append((58, dict(kind="stand", root=STOP, yaw=heading, lean=4.0, bob=-0.01)))
    out.append((60, dict(kind="stand", root=STOP, yaw=heading, lean=-1.5, bob=0.004)))
    out.append((62, dict(kind="stand", root=STOP, yaw=heading, lean=0.0)))
    for j, f in enumerate((66, 68, 70)):
        t = (j + 1) / 3.0
        out.append((f, dict(kind="stand", root=STOP, yaw=heading + (yaw_mb - heading) * HC.ease_io(t) * (1.06 if j == 1 else 1.0),
                            look=t)))
    for j, f in enumerate(range(72, 86, 2)):
        t = (j + 1) / 7.0
        out.append((f, dict(kind="reach", root=STOP, yaw=yaw_mb, t=HC.ease_io(t), angle=0.0)))
    for f, ang in ((86, 35.0), (88, 52.0), (90, 66.0), (92, 72.0), (94, 70.0)):
        out.append((f, dict(kind="reach", root=STOP, yaw=yaw_mb, t=1.0, angle=ang)))
    return out


SPECS = specs()
STARTS = [s[0] for s in SPECS]


def spec_at(f):
    k = 0
    for i, s in enumerate(STARTS):
        if f >= s:
            k = i
    return k


def lid_at(f):
    if f >= 92:
        return 70
    if f >= 86:
        return 35
    return None


def make_pose(sp):
    if sp["kind"] == "walk":
        p = R.pose_walk(sp["k"] / 8.0, STRIDE)
        y, pi, ro = p.root_rot
        p.root_rot = (sp["yaw"] + y, pi, ro)
        return p
    p = R.pose_stand()
    p.root_rot = (sp["yaw"], 0.0, p.root_rot[2])
    if sp["kind"] == "stand":
        p.set("torso", pitch=1.5 + sp.get("lean", 0.0), roll=-4.5, yaw=-2)
        p.root_pos = p.root_pos + np.array([0.0, sp.get("bob", 0.0), 0.0])
        if sp.get("look"):
            # head leads the turn: look toward the lid
            tgt = to_robot(lid_edge(0.0) + np.array([0, -0.05, 0]), sp["root"])
            p.look_at(tgt, amount=0.6 * sp["look"])
        return p
    # reach: right mitten from rest to the lid front edge, then follows the lid up
    W = p.fk()
    rest = W["wrist_R"][1] + W["wrist_R"][0] @ np.array([0, -R.HAND_OFF, 0])
    tgt = to_robot(lid_edge(sp["angle"]), sp["root"])
    p.set("torso", pitch=4.0, roll=-3.0, yaw=-8)
    p.look_at(to_robot(np.array([0.24, 0.58, HX.ZW - 0.06]), sp["root"]), amount=0.8)
    Wt = p.fk()
    p.reach("R", rest + (tgt - rest) * sp["t"], pole=Wt["torso"][0] @ np.array([-0.9, -0.5, -0.4]))
    p.set("wrist_R", pitch=-25 * sp["t"], yaw=20 * sp["t"])
    return p


def to_robot(P_bg, root_xz):
    P = np.asarray(P_bg, np.float64)
    return np.array([P[0] - root_xz[0], P[1], -(P[2] - root_xz[1])])


def secondaries():
    """Antenna + scarf lag from the antenna tip path in BG space (all frames, held drawings)."""
    pts, heads = [], []
    for f in range(N):
        sp = SPECS[spec_at(f)][1]
        p = make_pose(sp)
        p.root_pos = np.array([0.0, p.root_pos[1], 0.0])
        W = p.fk()
        tip = W["antenna"][1] + W["antenna"][0] @ np.array([0, 0.12, 0])
        ox, oz = sp["root"]
        pts.append([tip[0] + ox, tip[1], oz - tip[2]])
        heads.append(W["head"][0])
    lag = R.spring_lag(np.array(pts), stiffness=60.0, damping=7.0)
    out = []
    for i, f0 in enumerate(STARTS):
        lb = lag[f0]
        lr = np.array([lb[0], lb[1], -lb[2]])
        sec = R.lag_to_secondary(lr, heads[f0], gain_antenna=160.0, gain_scarf=3.0)
        out.append(sec)
    return out


_S = {}


def _draw(i):
    if "secs" not in _S:
        _S["secs"] = secondaries()
    f0, sp = SPECS[i]
    pose = make_pose(sp)
    face = R.Face("neutral", look=(0.0, -0.1) if sp["kind"] != "reach" else (0.2, -0.35))
    props = [R.Prop("shopping_bag", attach="hand_L")]
    di = 1 + i if sp["kind"] != "walk" else 1 + sp["k"]
    return HC.robot_drawing(VERSION, sp["root"], pose, face=face, sec=_S["secs"][i], props=props, drawing_index=di)


def _init(drawings, sets):
    HC.install(sets)
    _S["drawings"] = drawings


def cam_at(f):
    t = HC.ease_io(min(1.0, f / 70.0), 2.2)
    zoom = 1.20 + (1.0 - 1.20) * t
    cx = 1480 + (1235 - 1480) * t
    cy = 735 + (655 - 735) * t
    return cx, cy, zoom


def render_frame(f):
    i = spec_at(f)
    lay = _S["drawings"][i]
    root = SPECS[i][1]["root"]
    can = HC.compose_entrance(VERSION, robots=[(lay, root)], lid=lid_at(f))
    cx, cy, z = cam_at(f)
    out = HC.view(can, cx, cy, z)
    return fx.finish(out, PRESET, GLOBAL0 + f, out_uint8=True)


def cues():
    ev = []
    # footfalls: a planted-foot change every second walk drawing (k even) -> every 4 frames
    for f0, sp in SPECS:
        if sp["kind"] == "walk" and f0 > 0 and sp["k"] % 2 == 0 and f0 >= 6:
            ev.append({"frame": f0, "sfx": "robot_step_stone_%d" % (1 + (f0 // 4) % 4)})
    ev.append({"frame": 58, "sfx": "robot_step_stone_2"})
    ev.append({"frame": 4, "sfx": "paper_bag_rustle"})
    ev.append({"frame": 60, "sfx": "paper_bag_short_1"})
    ev.append({"frame": 30, "sfx": "crow_far_1"})
    ev.append({"frame": 84, "sfx": "mailbox_open"})
    return ev


def main(argv):
    t0 = time.time()
    sets = {VERSION: HC.ext(VERSION)}
    jobs = list(range(len(SPECS)))
    drawings = list(core.render_frames(_draw, jobs, workers=4, initializer=HC.install, initargs=(sets,)))
    print(SHOT, "drawings", len(drawings), "%.1fs" % (time.time() - t0), flush=True)
    _init(drawings, sets)
    if "--still" in argv:
        fs = [int(a) for a in argv[argv.index("--still") + 1:]]
        for f in fs:
            core.save_image(os.path.join(HC.REVIEW, f"{SHOT}_test_f{f:04d}.png"), render_frame(f))
        return
    keep = set(core.sample_indices(N, 12)) | set(KEYS)
    os.makedirs(HC.RENDERS, exist_ok=True)
    got = core.render_video(render_frame, list(range(N)), os.path.join(HC.RENDERS, f"{SHOT}.mp4"), workers=4,
                            initializer=_init, initargs=(drawings, sets), keep=keep)
    HC.write_review(SHOT, got, N, KEYS)
    HC.write_cues(SHOT, cues(), {"frames": N, "global_start_frame": GLOBAL0})
    print(SHOT, "done %.1fs" % (time.time() - t0), flush=True)


if __name__ == "__main__":
    main(sys.argv[1:])
