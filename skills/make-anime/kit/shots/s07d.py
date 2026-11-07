"""S07d - hilltop meadow, high summer (4.5 s = 135 f).  Owner: summer shot agent.

The robot lies in the grass under the big tree, looking up at the cumulonimbus with happy eyes.
Wind waves cross the field, near blades sway on twos, the crown sways and its dapple moves on
the robot.  f60-85 a mejiro flies in from the upper right and lands on the robot's chest (the
chest dial needle jumps), f88 the robot's eyes look down at it, f90 one blink, then a hold while
the bird turns its head.  A few dandelion seeds drift across.  Slow push-in (layout 'camera').

    .venv/bin/python shots/s07d.py            # renders/S07d.mp4 + cues + review sheet/keys
    .venv/bin/python shots/s07d.py --keys     # only the 3 key frames (quick look)
"""
from __future__ import annotations

import json
import math
import os
import sys
import time

import numpy as np
import cv2

P = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if P not in sys.path:
    sys.path.insert(0, P)
from lib import core, fx, robot as R, bird as B  # noqa: E402
from lib.sets import summer as SU  # noqa: E402
from shots.genkan_common import add_glow, AO_TINT  # noqa: E402

F32 = np.float32
ID = "S07d"
N = 135
GLOBAL_START = 1665            # 55.5 s
PRESET = "summer"
WORKERS = 3
import tempfile  # noqa: E402
SP = os.environ.get("S07_TMP", os.path.join(tempfile.gettempdir(), os.path.basename(P) + "_s07d"))
KEYS = (40, 84, 112)

LIGHT = R.Light(direction=(0.30, 0.86, -0.40), key="#FFF6DC", key_tint=0.6, shadow="#5C6FA0", shadow_tint=0.28)
BIRD_LIGHT = (0.55, 0.75, 0.45)
LAND_F = 85
BLINK = {90: 0.5, 91: 1.0, 92: 1.0, 93: 0.45}

# ------------------------------------------------------------------ robot timing


def lie_pose():
    p = R.pose_lie_on_grass()
    # relaxed: near leg flat, far knee a little up, arms resting out on the grass
    p.set("hip_L", roll=6, pitch=-2)
    p.set("knee_L", pitch=4)
    p.set("hip_R", roll=-4, pitch=-16)
    p.set("knee_R", pitch=26)
    p.set("ankle_R", pitch=-8)
    p.set_both("shoulder", pitch=8, roll=72)
    p.set_both("elbow", pitch=-18)
    return p


def dial_at(f):
    keys = [(LAND_F, 128.0), (LAND_F + 1, 158.0), (LAND_F + 3, 134.0), (LAND_F + 5, 147.0), (LAND_F + 7, 140.0),
            (LAND_F + 9, 143.0)]
    v = 128.0
    for k, a in keys:
        if f >= k:
            v = a
    return v


def look_at_f(f):
    up = (0.05, 0.55)            # up toward the cloud (face +y = toward the forehead / horizon)
    down = (0.0, -0.80)          # down at the bird on the chest
    if f < 86:
        return up
    if f < 88:
        return (0.02, -0.15)     # one in-between drawing
    return down


def robot_key(f):
    """Drawing key for frame f: drawings on twos, the blink on ones."""
    if f in BLINK:
        return ("blink", f)
    return ("d", (f // 2) * 2)


def robot_params(key):
    kind, f = key
    t = f / core.FPS
    eyelid = BLINK.get(f, 0.0) if kind == "blink" else 0.0
    face = R.Face("happy", look=look_at_f(f), eyelid=eyelid, dial=dial_at(f))
    g = 0.5 + 0.5 * math.sin(2 * math.pi * 0.31 * t + 0.7)
    sec = R.Secondary(antenna_bend=(2.5 * math.sin(2 * math.pi * 0.62 * t), 3.5 * math.sin(2 * math.pi * 0.47 * t + 1.0)),
                      scarf_wind=(0.0, 0.06, -0.40 - 0.30 * g), scarf_phase=2 * math.pi * 0.9 * t,
                      scarf_flutter=0.30)
    return face, sec


def robot_camera(layout):
    c = layout["robot"]["camera"]
    return R.Camera(scale=c["scale"], target=tuple(c["target"]), center=tuple(c["center"]),
                    size=tuple(c["size"]), yaw=c["yaw"], pitch=c["pitch"])

# ------------------------------------------------------------------ pre-render (workers)

_W = {}


def _init_pre(layout):
    _W["layout"] = layout
    _W["cam"] = robot_camera(layout)


def _pre_job(key):
    cam = _W["cam"]
    face, sec = robot_params(key)
    fr = R.render(lie_pose(), cam, LIGHT, face=face, sec=sec, drawing_index=key[1] // 2,
                  receivers=[(-4.0, -1.0, -4.0, 4.0, 0.0, 4.0)])
    x0, y0, x1, y1 = fr.bbox
    m = 40
    x0, y0 = max(0, x0 - m), max(0, y0 - m)
    x1, y1 = min(SU.MW, x1 + m), min(SU.MH, y1 + m)
    sh = fr.shadow[y0:y1, x0:x1] if fr.shadow is not None else np.zeros((y1 - y0, x1 - x0), F32)
    an = {k: np.asarray(v).tolist() for k, v in fr.anchors.items() if not k.endswith("_depth")}
    return key, (x0, y0), fr.rgba[y0:y1, x0:x1].astype(np.float16), fr.emissive[y0:y1, x0:x1].astype(np.float16), \
        sh.astype(np.float16), an

# ------------------------------------------------------------------ bird


def bird_state(f, perch):
    """(drawing, (foot_x, foot_y) canvas px, size_px, facing) or None."""
    if f < 60:
        return None
    px, py = perch
    if f < LAND_F:
        s = (f - 60) / float(LAND_F - 60)
        u = core.ease_out(s, 1.7)
        P0 = np.array([2380.0, 150.0]); P1 = np.array([1720.0, 210.0])
        P2 = np.array([px + 150.0, py - 190.0]); P3 = np.array([px, py])
        q = ((1 - u) ** 3) * P0 + 3 * ((1 - u) ** 2) * u * P1 + 3 * (1 - u) * u * u * P2 + u ** 3 * P3
        if f >= LAND_F - 5:
            dr = "flap0" if f >= LAND_F - 3 else "flap1"     # flare before touch-down
        else:
            dr = ("flap0", "flap1", "flap2", "flap1")[(f // 2) % 4]
        size = 60.0 + 10.0 * u
        return dr, (float(q[0]), float(q[1]) - 10.0 * (1 - u)), size, -1
    if f < LAND_F + 2:
        return "hop", (px, py), 70.0, -1
    if 104 <= f < 118 or 126 <= f < 133:
        return "head_turn", (px, py), 70.0, -1
    return "perch", (px, py), 70.0, -1


_BIRD = {}


def bird_tile(dr, size, facing, shade):
    key = (dr, round(size, 1), facing, round(shade, 2))
    if key not in _BIRD:
        sm = tuple(float(v) for v in (SU.dapple_tint(np.full((1, 1), shade, F32))[0, 0]))
        rgba, info = B.draw_bird(dr, size_px=size, drawing_index=0, facing=facing, light=BIRD_LIGHT, shadow_mult=sm)
        _BIRD[key] = (rgba, info)
    return _BIRD[key]

# ------------------------------------------------------------------ dandelion seeds

SEEDS = [  # x0 (out px at t=0), y0, vx, vy (px/s), bob amp, bob Hz, phase, radius
    (-80, 320, 160, -16, 20, 0.45, 0.0, 15.0),
    (260, 560, 125, -12, 14, 0.60, 1.3, 12.0),
    (-260, 760, 185, -20, 24, 0.38, 2.1, 19.0),
    (980, 210, 115, -8, 12, 0.52, 0.6, 10.5),
    (-520, 470, 170, -14, 18, 0.41, 2.8, 14.0),
]


def draw_seeds(img, t, td):
    for i, (x0, y0, vx, vy, amp, hz, ph, rad) in enumerate(SEEDS):
        x = x0 + vx * t
        y = y0 + vy * t + amp * math.sin(2 * math.pi * hz * t + ph)
        if not (-40 < x < core.W + 40 and -40 < y < core.H + 40):
            continue
        ss = 4
        n = int(rad * 2.6) + 8
        tile = np.zeros((n * ss, n * ss), np.uint8)
        stem = np.zeros((n * ss, n * ss), np.uint8)
        c = n * ss / 2.0
        rot = 0.6 * math.sin(2 * math.pi * 0.3 * td + ph)
        r = core.rng("seed", i)
        k = 14
        for j in range(k):
            a = rot + 2 * math.pi * j / k + r.normal(0, 0.08)
            L = rad * ss * r.uniform(0.85, 1.05)
            cv2.line(tile, (int(c), int(c)), (int(c + L * math.cos(a)), int(c - abs(L * math.sin(a)) * 0.85)),
                     230, max(2, int(ss * 0.7)), cv2.LINE_AA)
            cv2.circle(tile, (int(c + L * math.cos(a)), int(c - abs(L * math.sin(a)) * 0.85)), int(ss * 0.9), 255, -1,
                       cv2.LINE_AA)
        cv2.line(stem, (int(c), int(c)), (int(c + rad * 0.15 * ss), int(c + rad * 0.9 * ss)), 255, ss, cv2.LINE_AA)
        cv2.ellipse(stem, (int(c + rad * 0.18 * ss), int(c + rad * 1.0 * ss)), (int(ss * 0.9), int(ss * 2.0)),
                    10, 0, 360, 255, -1, cv2.LINE_AA)
        a = cv2.resize(tile, (n, n), interpolation=cv2.INTER_AREA).astype(F32) / 255.0 * 0.95
        s = cv2.resize(stem, (n, n), interpolation=cv2.INTER_AREA).astype(F32) / 255.0
        X0, Y0 = int(x - n / 2), int(y - n / 2)
        xa, ya, xb, yb = max(0, X0), max(0, Y0), min(core.W, X0 + n), min(core.H, Y0 + n)
        if xb <= xa or yb <= ya:
            continue
        aa = a[ya - Y0:yb - Y0, xa - X0:xb - X0, None]
        sa = s[ya - Y0:yb - Y0, xa - X0:xb - X0, None]
        sub = img[ya:yb, xa:xb]
        sub[:] = sub * (1 - aa) + core.hex_rgb("#FFF9EC") * aa
        sub[:] = sub * (1 - sa * 0.9) + core.hex_rgb("#7D6A52") * sa * 0.9
    return img

# ------------------------------------------------------------------ frame


def _init_frames(npz_path, perch):
    _W["L"] = SU.load_meadow()
    Z = np.load(npz_path)
    keys = json.loads(str(Z["keys"]))
    _W["rob"] = {tuple(k): (tuple(int(v) for v in Z["off_%d" % i]), Z["rgba_%d" % i], Z["emi_%d" % i], Z["sh_%d" % i])
                 for i, k in enumerate(keys)}
    _W["perch"] = perch


def camera_at(f, layout):
    cm = layout["camera"]
    s, e = cm["start"], cm["end"]
    u = float(core.ease_in_out(f / float(N - 1), 2.0))
    return (s["cx"] + (e["cx"] - s["cx"]) * u, s["cy"] + (e["cy"] - s["cy"]) * u,
            s["zoom"] + (e["zoom"] - s["zoom"]) * u)


def frame(f):
    L = _W["L"]
    lay = L["layout"]
    t = f / core.FPS
    g = SU.grass_frame(L, t)
    back, dap = g["back"], g["dapple"]
    (x0, y0), rgba, emi, sh = _W["rob"][tuple(robot_key(f))]
    rgba = rgba.astype(F32); emi = emi.astype(F32); sh = sh.astype(F32)
    h, w = rgba.shape[:2]
    sub = back[y0:y0 + h, x0:x0 + w]
    d = dap[y0:y0 + h, x0:x0 + w]
    fa = L["field_sun"][y0:y0 + h, x0:x0 + w, 3]
    # robot cast shadow blocks the sun on the grass; contact AO under the body
    shade_rgb = np.clip(sub * SU.SHADE_MULT + SU.SHADE_LIFT, 0, 1)
    k = np.clip(sh * d * fa * 0.9, 0, 1)[..., None]
    sub = sub + (shade_rgb - sub) * k
    aoc = _W.setdefault("ao", {})
    ao = aoc.get(tuple(robot_key(f)))
    if ao is None:
        a_ = rgba[..., 3]
        pool = cv2.GaussianBlur(cv2.dilate((a_ > 0.5).astype(np.uint8), np.ones((9, 25), np.uint8)).astype(F32), (0, 0), 10)
        low = np.clip((np.arange(h, dtype=F32)[:, None] - (lay["robot"]["ground_line_y"] - y0 - 70)) / 60.0, 0, 1)
        ao = (pool * low).astype(F32)
        aoc[tuple(robot_key(f))] = ao
    sub = sub * (1 - (1 - AO_TINT) * (ao * 0.55)[..., None])
    # robot, dimmed by the leaf shade
    rr = rgba[..., :3] * SU.dapple_tint(d, shade_mult=(0.76, 0.81, 0.92))
    ra = rgba[..., 3:4]
    sub = sub * (1 - ra) + rr * ra
    back[y0:y0 + h, x0:x0 + w] = sub
    emi_full = np.zeros_like(back)
    emi_full[y0:y0 + h, x0:x0 + w] = emi
    back = add_glow(back, emi_full, 0.18, 0.08)
    # bird
    bs = bird_state(f, _W["perch"])
    if bs is not None:
        dr, (bx, by), size, facing = bs
        shade = float(dap[int(np.clip(by - 20, 0, SU.MH - 1)), int(np.clip(bx, 0, SU.MW - 1))])
        tile, info = bird_tile(dr, size, facing, shade)
        fx_, fy_ = info["foot"]
        X0, Y0 = int(round(bx - fx_)), int(round(by - fy_))
        if dr in ("perch", "head_turn", "hop"):
            # soft contact shadow of the bird on the chest
            cs = np.zeros_like(back[..., 0])
            cv2.ellipse(cs, (int(bx * 4), int((by + 2) * 4)), (int(size * 0.32 * 4), int(size * 0.09 * 4)), 0, 0, 360,
                        1.0, -1, cv2.LINE_AA, 2)
            cs = cv2.GaussianBlur(cs, (0, 0), 2.5)
            back = back * (1 - (1 - AO_TINT) * (cs * 0.7)[..., None])
        th, tw = tile.shape[:2]
        xa, ya, xb, yb = max(0, X0), max(0, Y0), min(SU.MW, X0 + tw), min(SU.MH, Y0 + th)
        if xb > xa and yb > ya:
            tt = tile[ya - Y0:yb - Y0, xa - X0:xb - X0]
            ta = tt[..., 3:4]
            back[ya:yb, xa:xb] = back[ya:yb, xa:xb] * (1 - ta) + tt[..., :3] * ta
    fr_ = g["front"]
    canvas = back * (1 - fr_[..., 3:4]) + fr_[..., :3] * fr_[..., 3:4]
    cx, cy, z = camera_at(f, lay)
    out = core.view_crop(canvas, cx, cy, float(z))
    td = core.hold_frame(f, 2) / core.FPS
    out = draw_seeds(out, t, td)
    return core.to_uint8(fx.finish(out, PRESET, GLOBAL_START + f))

# ------------------------------------------------------------------ main


def cues():
    ev = [{"frame": 60, "sfx": "wing_flutter"}, {"frame": 72, "sfx": "wing_flutter"},
          {"frame": LAND_F, "sfx": "mejiro_call_1"}, {"frame": LAND_F + 2, "sfx": "robot_beep_happy"},
          {"frame": 90, "sfx": "eyelid_shutter_1"}, {"frame": 104, "sfx": "mejiro_call_3"}]
    return {"shot": ID, "fps": core.FPS, "frames": N, "global_start_frame": GLOBAL_START, "events": ev,
            "notes": "ambience: grass_wind_loop + minmin (summer). Bird lands on the chest at f85 (dial needle jumps); "
                     "eyes look down f88, blink f90-93, bird head turns f104 and f126."}


def main(keys_only=False):
    t0 = time.time()
    L = SU.load_meadow()
    lay = L["layout"]
    os.makedirs(SP, exist_ok=True)
    frames = list(KEYS) if keys_only else list(range(N))
    ukeys = sorted({robot_key(f) for f in frames}, key=lambda k: (k[1], k[0]))
    res = list(core.render_frames(_pre_job, ukeys, workers=min(WORKERS, len(ukeys)), initializer=_init_pre,
                                  initargs=(lay,)))
    print("robot drawings: %d in %.1fs" % (len(res), time.time() - t0), flush=True)
    arrs = {"keys": json.dumps([list(k) for k, *_ in res])}
    perch = None
    for i, (k, off, rgba, emi, sh, an) in enumerate(res):
        arrs["off_%d" % i] = np.array(off); arrs["rgba_%d" % i] = rgba; arrs["emi_%d" % i] = emi
        arrs["sh_%d" % i] = sh
        if perch is None:
            cd = an["chest_dial"]
            perch = (float(cd[0]) + 6.0, float(cd[1]) - 6.0)
    npz = os.path.join(SP, "robot_layers.npz")
    np.savez(npz, **arrs)
    print("perch", perch, flush=True)
    if keys_only:
        _init_frames(npz, perch)
        for f in KEYS:
            core.save_image(os.path.join(P, "review", "%s_f%03d.png" % (ID, f)), frame(f))
        print("keys %.1fs" % (time.time() - t0))
        return
    keep = set(core.sample_indices(N, 12)) | set(KEYS)
    got = core.render_video(frame, frames, os.path.join(P, "renders", ID + ".mp4"), workers=WORKERS,
                            initializer=_init_frames, initargs=(npz, perch), keep=keep)
    sheet_idx = core.sample_indices(N, 12)
    sheet = core.contact_sheet([got[k] for k in sheet_idx], cols=4, thumb_w=480, labels=["f%d" % k for k in sheet_idx])
    core.save_image(os.path.join(P, "review", ID + "_sheet.png"), sheet)
    for f in KEYS:
        core.save_image(os.path.join(P, "review", "%s_f%03d.png" % (ID, f)), got[f])
    with open(os.path.join(P, "renders", ID + "_cues.json"), "w") as fh:
        json.dump(cues(), fh, indent=1, ensure_ascii=False)
    print("done %.1fs" % (time.time() - t0))


if __name__ == "__main__":
    main(keys_only="--keys" in sys.argv)
