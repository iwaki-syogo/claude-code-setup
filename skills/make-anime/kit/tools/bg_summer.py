"""bg_summer.py - build + review the summer sets (S07d meadow, S07b train).

usage:  .venv/bin/python tools/bg_summer.py meadow [--video]
        .venv/bin/python tools/bg_summer.py train  [--video]
Writes cache/bg/meadow_summer|train_summer/* and review/summer/*.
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
from lib import robot as R  # noqa: E402
from lib.sets import summer as SU  # noqa: E402

REV = os.path.join(P, "review", "summer")
F32 = np.float32

# ------------------------------------------------------------------ robot (review + layout)

def meadow_light():
    # toward the sun in robot world (camera yaw 90: screen right = -Z, toward camera = +X)
    return R.Light(direction=(0.30, 0.86, -0.40), key="#FFF6DC", key_tint=0.6, shadow="#5C6FA0",
                   shadow_tint=0.28)


def meadow_robot(center):
    cam = R.Camera(scale=480.0, target=(0.0, 0.0, 0.0), center=center, size=(SU.MW, SU.MH), yaw=90.0, pitch=14.0)
    fr = R.render(R.pose_lie_on_grass(), cam, meadow_light(), face=R.Face("happy", look=(0.0, 0.6)),
                  drawing_index=0)
    return cam, fr


def place_meadow_robot():
    cam, fr = meadow_robot((1150.0, 1040.0))
    x0, y0, x1, y1 = _alpha_bbox(fr.alpha)
    # want body from x~890 .. ~1420, lowest point ~1062
    dx = 1155.0 - (x0 + x1) / 2.0
    dy = 1062.0 - y1
    cam, fr = meadow_robot((1150.0 + round(dx), 1040.0 + round(dy)))
    return cam, fr


def _alpha_bbox(a, thr=0.05):
    ys, xs = np.nonzero(a > thr)
    return int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1


def robot_layout(cam, fr, pose_name, extra=None):
    an = {k: (v.tolist() if hasattr(v, "tolist") else v) for k, v in fr.anchors.items()}
    x0, y0, x1, y1 = _alpha_bbox(fr.alpha)
    d = {"pose": pose_name,
         "camera": {"scale": cam.scale, "target": list(cam.target), "center": list(cam.center),
                    "size": list(cam.size), "yaw": cam.yaw, "pitch": cam.pitch},
         "px_per_m": cam.scale,
         "bbox_px": [x0, y0, x1, y1],
         "anchors_px": {k: an[k] for k in an if not k.endswith("_depth")}}
    if extra:
        d.update(extra)
    return d


def chest_top(fr, ax):
    """Topmost robot pixel above the chest dial = where the bird's feet go."""
    x = int(round(ax[0]))
    col = fr.alpha[:, max(0, x - 2):x + 3].max(1)
    ys = np.nonzero(col > 0.5)[0]
    ys = ys[ys < ax[1] + 5]
    return [float(x), float(ys.min()) if len(ys) else float(ax[1])]

# ------------------------------------------------------------------ meadow

_W = {}


def _meadow_init():
    _W["L"] = SU.load_meadow()
    rob = core.load_image(os.path.join(REV, "_robot_meadow.png"))
    _W["robot"] = rob


def meadow_compose(L, rob, t, cam_t=None):
    g = SU.grass_frame(L, t)
    img = g["back"]
    ra = rob[..., 3:4]
    rgb = rob[..., :3] * SU.dapple_tint(g["dapple"])
    img = img * (1 - ra) + rgb * ra
    fa = g["front"][..., 3:4]
    img = img * (1 - fa) + g["front"][..., :3] * fa
    return img


def meadow_frame(i):
    L, rob = _W["L"], _W["robot"]
    t = i / core.FPS
    img = meadow_compose(L, rob, t)
    cm = L["layout"]["camera"]
    u = core.ease_in_out(min(1.0, i / 89.0), 2.0)
    s, e = cm["start"], cm["end"]
    cx = s["cx"] + (e["cx"] - s["cx"]) * u * 0.66
    cy = s["cy"] + (e["cy"] - s["cy"]) * u * 0.66
    z = s["zoom"] + (e["zoom"] - s["zoom"]) * u * 0.66
    out = core.view_crop(img, cx, cy, float(z))
    return core.to_uint8(fx.finish(out, "summer", i))


def build_meadow(video=False):
    t0 = time.time()
    cam, fr = place_meadow_robot()
    ct = chest_top(fr, fr.anchors["chest_dial"])
    gl = float(cam.project(np.array([0.0, 0.0, 0.0]))[1])
    rl = robot_layout(cam, fr, "pose_lie_on_grass()", {
        "ground_line_y": gl, "chest_px": [float(v) for v in fr.anchors["chest_dial"]], "chest_top_px": ct,
        "head_px": [float(v) for v in fr.anchors["head_top"]],
        "feet_px": [[float(v) for v in fr.anchors["foot_L"]], [float(v) for v in fr.anchors["foot_R"]]],
        "light": {"direction": [0.30, 0.86, -0.40], "key": "#FFF6DC", "shadow": "#5C6FA0", "shadow_tint": 0.28},
        "receivers_note": "ground = world y=0 box e.g. (-3,-1,-3, 3,0,3) for the cast shadow"})
    print("robot placed", rl["bbox_px"], "ground", gl, "chest", ct, flush=True)
    core.save_image(os.path.join(REV, "_robot_meadow.png"), fr.rgba)
    layers, layout = SU.build_meadow(robot_box=rl["bbox_px"])
    layout["robot"] = rl
    SU.save_meadow(layers, layout)
    print("layers saved %.1fs" % (time.time() - t0), flush=True)
    _meadow_init()
    L = _W["L"]
    img = meadow_compose(L, _W["robot"], 1.5)
    core.save_image(os.path.join(REV, "meadow_full.png"), img)
    fr0 = meadow_frame(45)
    core.save_image(os.path.join(REV, "meadow_frame.png"), fr0)
    print("frame %.1fs" % (time.time() - t0), flush=True)
    if video:
        frames = list(range(90))
        keep = set(core.sample_indices(90, 12))
        got = core.render_video(meadow_frame, frames, os.path.join(REV, "meadow_test.mp4"), workers=3,
                                initializer=_meadow_init, keep=keep)
        sheet = core.contact_sheet([got[k] for k in sorted(got)], cols=4, thumb_w=480,
                                   labels=["f%d" % k for k in sorted(got)])
        core.save_image(os.path.join(REV, "meadow_sheet.png"), sheet)
        print("video %.1fs" % (time.time() - t0), flush=True)


# ------------------------------------------------------------------ train

def train_light():
    # SUN_T (train world) expressed in the robot's frame for camera yaw +62 (robot turned ~28 deg
    # toward the aisle, facing frame left): light from the robot's right (window) side, above, a bit in front
    return R.Light(direction=(-0.785, 0.55, 0.285), key="#FFF6DC", key_tint=0.65, key_gain=1.05,
                   shadow="#5C6FA0", shadow_tint=0.30)


def train_robot(lay):
    cam = R.Camera(scale=float(lay["px_per_m_at_robot"]), target=(0.0, SU.SEAT_Y, 0.0),
                   center=tuple(lay["seat_px"]), size=(SU.TW, SU.TH), yaw=62.0, pitch=6.0)
    pose = R.pose_sit_hold_phone_up(step_height=SU.SEAT_Y)
    fr = R.render(pose, cam, train_light(), face=R.Face("happy", screen_on=True), props=[R.Prop(**R.PHONE_UP)],
                  drawing_index=0)
    return cam, fr


def _train_init():
    _W["T"] = SU.load_train()
    _W["robot"] = core.load_image(os.path.join(REV, "_robot_train.png"))


def train_compose(T, rob, t):
    out = SU.window_frame(T, t)
    it = SU.interior_frame(T, t)
    img = out * (1 - it[..., 3:4]) + it[..., :3] * it[..., 3:4]
    band = SU.pole_band(T, t)
    ra = rob[..., 3:4]
    rgb = rob[..., :3] * (1 - 0.30 * band[..., None])
    img = img * (1 - ra) + rgb * ra
    fr = T["front"]
    img = img * (1 - fr[..., 3:4]) + fr[..., :3] * fr[..., 3:4]
    return img


def train_frame(i):
    T, rob = _W["T"], _W["robot"]
    t = i / core.FPS
    img = train_compose(T, rob, t)
    dx, dy = SU.train_shake(t)
    img = core.view_crop(img, 960 - dx, 540 - dy, 1.004)
    return core.to_uint8(fx.finish(img, "summer", i))


def build_train(video=False):
    t0 = time.time()
    layers, layout = SU.build_train()
    print("painted %.1fs" % (time.time() - t0), flush=True)
    cam, fr = train_robot(layout)
    ps = fr.anchors.get("phone_screen")
    rl = robot_layout(cam, fr, "pose_sit_hold_phone_up(step_height=0.43) + Prop(**PHONE_UP)", {
        "phone_screen_px": None if ps is None else np.asarray(ps).tolist(),
        "phone_center_px": None if ps is None else np.asarray(ps).mean(0).tolist(),
        "light": {"direction": [-0.785, 0.55, 0.285], "key": "#FFF6DC", "shadow": "#5C6FA0", "shadow_tint": 0.30},
        "receivers_note": "cushion box (train world) X 0.33..0.80, Y 0.30..0.43, Z 0.45..1.38; backrest X 0.80..0.92"})
    layout["robot"] = rl
    core.save_image(os.path.join(REV, "_robot_train.png"), fr.rgba)
    SU.save_train(layers, layout)
    print("saved %.1fs robot bbox %s" % (time.time() - t0, rl["bbox_px"]), flush=True)
    _train_init()
    img = train_compose(_W["T"], _W["robot"], 1.0)
    core.save_image(os.path.join(REV, "train_full.png"), img)
    core.save_image(os.path.join(REV, "train_frame.png"), train_frame(30))
    print("frame %.1fs" % (time.time() - t0), flush=True)
    if video:
        frames = list(range(90))
        keep = set(core.sample_indices(90, 12))
        got = core.render_video(train_frame, frames, os.path.join(REV, "train_test.mp4"), workers=3,
                                initializer=_train_init, keep=keep)
        sheet = core.contact_sheet([got[k] for k in sorted(got)], cols=4, thumb_w=480,
                                   labels=["f%d" % k for k in sorted(got)])
        core.save_image(os.path.join(REV, "train_sheet.png"), sheet)
        print("video %.1fs" % (time.time() - t0), flush=True)


if __name__ == "__main__":
    what = sys.argv[1] if len(sys.argv) > 1 else "meadow"
    vid = "--video" in sys.argv
    if what == "meadow":
        build_meadow(vid)
    elif what == "train":
        build_train(vid)
    elif what == "train_v2":      # facing-seat camera set for shots/s07b_v2.py (needs the v1 strips)
        t0 = time.time()
        SU.save_train_v2(*SU.build_train_v2())
        print("train_v2 saved %.1fs" % (time.time() - t0), flush=True)
