"""S07a - high summer, the long stone stairway seen from the side (4.5 s = 135 f).
Owner: town BG painter.

The robot runs down the stairway from the left third to the right third of the frame while the
camera pans diagonally down-right after it (multiplane: sky / sea / far town 0.06, town 0.30,
stairs + fence 1.0; lib/sets/town.py render_view_stairs).  Run cycle = lib.robot.pose_run seen
from the side (root yaw +90), 8 drawings on twos, one tread per step: every contact drawing
plants the front foot on the middle of the next tread (layout 'treads'), a small hop in
between, the root never lets a sole sink into a tread.  Scarf tails stream behind from a
spring lag of the head (+ running wind), the antenna bounces each step.  The robot is lit by
the BG sun (layout 'sun_dir_world') and its cast shadow on the treads is the painter's own
tread shade ratio, applied only where the tread is sunlit (no double shadow under the fence).

    .venv/bin/python shots/s07a.py            # renders/S07a.mp4 + cues + review sheet/keys
    .venv/bin/python shots/s07a.py --keys     # only the 3 key frames (quick look)
    .venv/bin/python shots/s07a.py --probe    # print the run-cycle contact table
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
from lib import core, fx, paint, robot as R  # noqa: E402
from lib.sets import town  # noqa: E402
from shots.genkan_common import add_glow, AO_TINT  # noqa: E402

F32 = np.float32
ID = "S07a"
N = 135
GLOBAL_START = 1320            # 0:44.0
PRESET = "summer"
WORKERS = 3
KEYS = (14, 66, 122)
TMP = os.path.join(P, "cache", "tmp_s07a")

K0 = 5                         # tread under the front foot at frame 0
STEP = 8                       # frames per step (4 drawings on twos)
HOP = 0.030                    # extra hop (m) at the top of each step
LOC_W, LOC_H = 980, 820        # local robot render
LOC_CX, LOC_CY = 520, 470      # local px of the robot root
FACE = R.Face("happy")
LIGHT = R.Light(direction=tuple(float(v) for v in town.S7_SUN), key="#FFF6DC", key_tint=0.6,
                shadow="#5C6FA0", shadow_tint=0.28)
WIND = np.array([-1.4, 0.5, 0.5])     # running wind (world): tails blown back (-x) and out
YAW_CHEAT = -20.0                     # body turned 20 deg toward the camera: the face lamp and the
                                      # scarf tails (knotted at the chest) read; the run stays +x

# ------------------------------------------------------------------ run cycle on the stairs


def base_pose(k):
    """pose_run drawing k (0..7) facing +x (screen right), root at x = z = 0."""
    p = R.pose_run(k / 8.0 + 1e-6)
    yaw, pitch, roll = p.root_rot
    p.root_rot = (90.0 + YAW_CHEAT + yaw, pitch, roll)
    return p


def soles(p):
    """World sole points (4 per foot) as in Pose.lowest_point()."""
    W = p.fk()
    out = {}
    for s in "LR":
        Ra, ta = W["ankle_" + s]
        out[s] = np.array([ta + Ra @ np.array([cx, -0.058, cz]) for cx in (-0.05, 0.05) for cz in (-0.05, 0.1)])
    return out


def _cycle_table():
    rows = []
    for k in range(8):
        p = base_pose(k)
        so = soles(p)
        low = {s: float(so[s][:, 1].min()) for s in "LR"}
        fx_ = {s: float(so[s][:, 0].mean()) for s in "LR"}
        front = "L" if fx_["L"] > fx_["R"] else "R"
        rows.append(dict(k=k, root_y=float(p.root_pos[1]), low=low, x=fx_, front=front))
    return rows


CYCLE = _cycle_table()
# contact drawings: the front foot is (one of) the lowest and the legs are apart
_cands = [r for r in CYCLE if abs(r["low"][r["front"]] - min(r["low"].values())) < 1e-4
          and abs(r["x"]["L"] - r["x"]["R"]) > 0.12 and r["low"][r["front"]] < 0.004]
DRAW0 = _cands[0]["k"] if _cands else 2


def drawing_of(h):
    return (DRAW0 + h // 2) % 8


def tread_mid(j):
    x0, x1, yt = town.s7_tread(j)
    return 0.5 * (x0 + x1), yt


def contact_root_x(i):
    """Root x at contact i (frame STEP*i): constant speed, one tread per step; the front foot
    lands near the middle of tread K0+i (left / right contacts differ by a few cm because the
    body is turned toward the camera)."""
    ra, rb = CYCLE[DRAW0], CYCLE[(DRAW0 + 4) % 8]
    off = 0.5 * (ra["x"][ra["front"]] + rb["x"][rb["front"]])
    xm, _ = tread_mid(K0 + i)
    return xm - off


def root_at(h):
    """World root offset (X, Y) for the drawing held at frame h (Y is added to the pose's own
    stand_on height): constant speed, the drop to the next tread late in the step, a hop."""
    i, rem = divmod(h, STEP)
    s = rem / float(STEP)
    xa, xb = contact_root_x(i), contact_root_x(i + 1)
    X = xa + (xb - xa) * s
    ya = tread_mid(K0 + i)[1]
    yb = tread_mid(K0 + i + 1)[1]
    e = float(np.clip((s - 0.25) / 0.75, 0, 1))
    e = e * e * (3 - 2 * e)
    Y = ya + (yb - ya) * e + HOP * math.sin(math.pi * s)
    return X, Y


def _leg_params(k, stride_deg=34.0):
    """The leg angles pose_run uses for drawing k (hip pitch incl. its -8, knee)."""
    s_ = math.sin(2 * math.pi * (k / 8.0))
    hipL, hipR = -stride_deg * s_, stride_deg * s_
    return {"L": (hipL - 8.0, 38 * max(0.0, -s_) + 10), "R": (hipR - 8.0, 38 * max(0.0, s_) + 10)}


def _set_leg(p, side, hip_pitch, knee, level=0.0):
    """Leg angles; level 0 = pose_run's ankle rule, 1 = sole kept parallel to the body."""
    half = -((hip_pitch + 8.0) + knee) * 0.5
    p.set("hip_" + side, pitch=hip_pitch, roll=3)
    p.set("knee_" + side, pitch=knee)
    p.set("ankle_" + side, pitch=half + (-(hip_pitch + knee) - half) * level)


def _clear(p, side):
    """Lowest clearance (m) of a foot's sole points over the tread under each point."""
    Ra, ta = p.fk()["ankle_" + side]
    c = 1e9
    for cx in (-0.05, 0.05):
        for cz in (-0.05, 0.1):
            q = ta + Ra @ np.array([cx, -0.058, cz])
            c = min(c, float(q[1] - town.s7_yt(q[0])))
    return c


_POSE = {}


def pose_at(h):
    """Posed robot for the drawing held at frame h.  A foot that would sink into a tread (the
    trailing foot over the higher step) is lifted by bending that leg (knee first, then the
    hip) - the heel kick of running downstairs - instead of raising the whole body."""
    if h in _POSE:
        return _POSE[h].copy()
    k = drawing_of(h)
    p = base_pose(k)
    X, Y = root_at(h)
    p.root_pos = np.array([X, p.root_pos[1] + Y, 0.0])
    legs = _leg_params(k)
    contact = (h % STEP) == 0
    for side in "LR":
        need = 0.0 if contact else 0.006          # at a contact the rear toe may rest on the upper tread
        if _clear(p, side) >= need - 1e-4:
            continue
        hip0, knee0 = legs[side]
        best = None
        for lv in (0.0, 0.5, 1.0):
            for dk in range(0, 105, 5):
                for dh in range(0, -45, -5):
                    cost = dk * dk + 2.0 * dh * dh + 500.0 * lv
                    if best is not None and cost >= best[0]:
                        continue
                    _set_leg(p, side, hip0 + dh, knee0 + dk, lv)
                    c = _clear(p, side)
                    if need <= c <= need + 0.05:
                        best = (cost, dh, dk, lv)
        if best is None:
            _set_leg(p, side, hip0, knee0)
            p.root_pos[1] += max(0.0, need - _clear(p, side))
        else:
            _set_leg(p, side, hip0 + best[1], knee0 + best[2], best[3])
    _POSE[h] = p
    return p.copy()


def head_track():
    pos, rots = [], []
    for f in range(N + 8):
        h = core.hold_frame(f, 2)
        W = pose_at(h).fk()
        pos.append(W["head"][1]); rots.append(W["head"][0])
    return np.array(pos), rots


def secondary_at(f, lag, rots):
    h = core.hold_frame(f, 2)
    t = h / core.FPS
    step_ph = 2 * math.pi * (h % STEP) / STEP
    base = R.Secondary(antenna_bend=(9.0 * math.sin(step_ph + 0.9), 2.5 * math.sin(step_ph * 0.5)),
                       scarf_wind=tuple(WIND), scarf_phase=2 * math.pi * 1.7 * t, scarf_flutter=0.55)
    return R.lag_to_secondary(lag[h], rots[h], base=base)

# ------------------------------------------------------------------ pre-render (workers)


_W = {}


def _init_pre():
    pos, rots = head_track()
    _W["lag"] = R.spring_lag(pos, stiffness=60.0, damping=6.0)
    _W["rots"] = rots


def _bbox(a, thr=1e-3):
    ys, xs = np.where(a > thr)
    if len(xs) == 0:
        return None
    return int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1


def _pre_job(h):
    p = pose_at(h)
    X, Y = root_at(h)
    pc = town.s7_px(X, p.root_pos[1], 0.0)
    ix, iy = int(math.floor(pc[0])), int(math.floor(pc[1]))
    cam = R.Camera(scale=town.S7_S, target=(X, float(p.root_pos[1]), 0.0),
                   center=(LOC_CX + pc[0] - ix, LOC_CY + pc[1] - iy), size=(LOC_W, LOC_H), yaw=0.0, pitch=town.S7_P)
    j = K0 + h // STEP
    rec = []
    for kk in range(j - 6, j + 4):
        x0, x1, yt = town.s7_tread(kk)
        rec.append((x0, yt - 1.2, town.S7_ZF, x1, yt, town.S7_ZN))
    sec = secondary_at(h, _W["lag"], _W["rots"])
    fr = R.render(p, cam, LIGHT, face=FACE, sec=sec, drawing_index=h // 2, receivers=rec)
    bb = _bbox(fr.alpha)
    sh = fr.shadow if fr.shadow is not None else np.zeros_like(fr.alpha)
    bs = _bbox(sh)
    x0, y0, x1, y1 = bb
    if bs is not None:
        x0, y0, x1, y1 = min(x0, bs[0]), min(y0, bs[1]), max(x1, bs[2]), max(y1, bs[3])
    m = 6
    x0, y0, x1, y1 = max(0, x0 - m), max(0, y0 - m), min(LOC_W, x1 + m), min(LOC_H, y1 + m)
    # feet on the tread (for the contact AO): sole centres within 1 cm of the tread under them
    so = soles(p)
    feet = []
    for s_ in "LR":
        q = so[s_]
        c = q.mean(axis=0)
        yt = float(town.s7_yt(c[0]))
        if q[:, 1].min() - yt < 0.012:
            cp = town.s7_px(c[0], yt, 0.02)
            feet.append([float(cp[0]), float(cp[1])])
    return (h, (ix - LOC_CX + x0, iy - LOC_CY + y0), fr.rgba[y0:y1, x0:x1].astype(np.float16),
            fr.emissive[y0:y1, x0:x1].astype(np.float16), sh[y0:y1, x0:x1].astype(np.float16), feet)

# ------------------------------------------------------------------ frame


def _init_frames(npz_path):
    L, layout = town.load("stairs_summer")
    _W["L"], _W["layout"] = L, layout
    Z = np.load(npz_path)
    keys = [int(k) for k in json.loads(str(Z["keys"]))]
    feet = json.loads(str(Z["feet"]))
    _W["rob"] = {k: (tuple(int(v) for v in Z["off_%d" % i]), Z["rgba_%d" % i], Z["emi_%d" % i], Z["sh_%d" % i],
                     feet[i]) for i, k in enumerate(keys)}
    _W["ratio"] = np.array(layout["tread_shade_ratio"], F32)
    g = L["sea_glint"].astype(F32)
    if g.ndim == 3:
        g = g[..., 0]
    rows = np.where(g.max(axis=1) > 0.02)[0]
    y0, y1 = (int(rows.min()), int(rows.max()) + 1) if len(rows) else (0, 0)
    _W["gl_rows"] = (y0, y1)
    _W["gl"] = g[y0:y1]
    _W["gl_phase"] = (paint.noise(_W["gl"].shape, 4.0, "s07a_twinkle", 2) * 0.5 + 0.5).astype(F32)


def far_with_shimmer(f):
    far = _W["L"]["far"]
    y0, y1 = _W["gl_rows"]
    if y1 <= y0:
        return far
    out = far.copy()
    t = f / core.FPS
    w = np.sin(2 * math.pi * 0.45 * t + _W["gl_phase"] * 9.0)
    g = _W["gl"]
    sub = out[y0:y1, :, :3]
    sub[:] = sub + (core.hex_rgb("#FFFBEF") - sub) * (np.clip(w, 0, 1) * g * 0.45)[..., None]
    sub[:] = sub * (1 - (np.clip(-w, 0, 1) * g * 0.25)[..., None])
    return out


def _place(patch, fxy, size_wh):
    """Shift a patch by a sub-pixel offset (fx, fy in [0, 1))."""
    M = np.array([[1, 0, fxy[0]], [0, 1, fxy[1]]], np.float32)
    return cv2.warpAffine(patch, M, size_wh, flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=0)


def _paste_region(shape, ix, iy, w, h):
    H, W = shape[:2]
    xa, ya, xb, yb = max(0, ix), max(0, iy), min(W, ix + w), min(H, iy + h)
    if xb <= xa or yb <= ya:
        return None
    return (slice(ya, yb), slice(xa, xb)), (slice(ya - iy, yb - iy), slice(xa - ix, xb - ix))


def frame(f):
    L, lay = _W["L"], _W["layout"]
    t = f / float(N - 1)
    h = core.hold_frame(f, 2)
    (ox, oy), rgba, emi, sh, feet = _W["rob"][h]
    rgba = rgba.astype(F32); emi = emi.astype(F32); sh = sh.astype(F32)
    ph, pw = rgba.shape[:2]
    c = town.stairs_pan(lay, t)
    sx, sy = ox - c[0] + core.W / 2, oy - c[1] + core.H / 2
    ix, iy = int(math.floor(sx)), int(math.floor(sy))
    fxy = (sx - ix, sy - iy)
    size = (pw + 2, ph + 2)
    # robot cast shadow only where the tread top is sunlit (no double shadow under the fence)
    ts = L["tread_sun"][max(0, oy):oy + ph, max(0, ox):ox + pw].astype(F32)
    tsp = np.zeros((ph, pw), F32)
    tsp[max(0, -oy):max(0, -oy) + ts.shape[0], max(0, -ox):max(0, -ox) + ts.shape[1]] = ts
    k_sh = _place(np.clip(sh * tsp, 0, 1), fxy, size)
    # contact AO under a planted foot
    ao = np.zeros((ph + 2, pw + 2), F32)
    for (cx, cy) in feet:
        lx, ly = cx - ox + fxy[0], cy - oy + fxy[1]
        cv2.ellipse(ao, (int(lx * 4), int(ly * 4)), (int(0.13 * town.S7_S * 4), int(0.022 * town.S7_S * 4)), 0, 0, 360,
                    1.0, -1, cv2.LINE_AA, 2)
    if feet:
        ao = cv2.GaussianBlur(ao, (0, 0), 5.0)
    ratio = _W["ratio"]

    def near_hook(img, tt):
        reg = _paste_region(img.shape, ix, iy, size[0], size[1])
        if reg is None:
            return img
        dst, src = reg
        sub = img[dst][..., :3]
        k = k_sh[src][..., None]
        sub = sub * (1 - k * (1 - ratio))
        sub = sub * (1 - (1 - AO_TINT) * (ao[src] * 0.5)[..., None])
        img[dst[0], dst[1], :3] = sub
        return img

    out = town.render_view_stairs(L, lay, t, override={"far": far_with_shimmer(f)}, near_hook=near_hook)
    # the robot (in front of everything: it runs on the near layer)
    rp = _place(rgba, fxy, size)
    ep = _place(emi, fxy, size)
    reg = _paste_region(out.shape, ix, iy, size[0], size[1])
    emi_full = np.zeros_like(out[..., :3])
    if reg is not None:
        dst, src = reg
        a = rp[src][..., 3:4]
        out[dst] = out[dst] * (1 - a) + rp[src][..., :3] * a
        emi_full[dst] = ep[src]
    out = add_glow(out, emi_full, 0.18, 0.08)
    return core.to_uint8(fx.finish(out, PRESET, GLOBAL_START + f))

# ------------------------------------------------------------------ main


def contact_frames():
    return [STEP * i for i in range(N // STEP + 1) if STEP * i < N]


def cues():
    order = [1, 3, 2, 4]
    ev = [{"frame": f, "sfx": "robot_run_stone_%d" % order[i % 4]} for i, f in enumerate(contact_frames())]
    return {"shot": ID, "fps": core.FPS, "frames": N, "global_start_frame": GLOBAL_START, "events": ev,
            "notes": "ambience: minmin / aburazemi (cicadas) + wind_soft_loop + faint sea_waves_loop. One footstep "
                     "per tread, every 8 frames (contacts on f0, f8, ... f128); the step after f128 lands at f136 "
                     "(after the cut)."}


def prerender(frames):
    hs = sorted({core.hold_frame(f, 2) for f in frames})
    t0 = time.time()
    res = list(core.render_frames(_pre_job, hs, workers=min(WORKERS, len(hs)), initializer=_init_pre))
    print("robot drawings: %d in %.1fs" % (len(res), time.time() - t0), flush=True)
    os.makedirs(TMP, exist_ok=True)
    arrs = {"keys": json.dumps([int(r[0]) for r in res]), "feet": json.dumps([r[5] for r in res])}
    for i, (k, off, rgba, emi, sh, feet) in enumerate(res):
        arrs["off_%d" % i] = np.array(off); arrs["rgba_%d" % i] = rgba; arrs["emi_%d" % i] = emi
        arrs["sh_%d" % i] = sh
    npz = os.path.join(TMP, "robot_layers.npz")
    np.savez(npz, **arrs)
    return npz


def main(keys_only=False):
    t0 = time.time()
    frames = list(KEYS) if keys_only else list(range(N))
    npz = prerender(frames)
    if keys_only:
        _init_frames(npz)
        for f in KEYS:
            core.save_image(os.path.join(P, "review", "%s_f%03d.png" % (ID, f)), frame(f))
        print("keys %.1fs" % (time.time() - t0))
        return
    keep = set(core.sample_indices(N, 12)) | set(KEYS)
    got = core.render_video(frame, frames, os.path.join(P, "renders", ID + ".mp4"), workers=WORKERS,
                            initializer=_init_frames, initargs=(npz,), keep=keep)
    sheet_idx = core.sample_indices(N, 12)
    sheet = core.contact_sheet([got[k] for k in sheet_idx], cols=4, thumb_w=480, labels=["f%d" % k for k in sheet_idx])
    core.save_image(os.path.join(P, "review", ID + "_sheet.png"), sheet)
    for f in KEYS:
        core.save_image(os.path.join(P, "review", "%s_f%03d.png" % (ID, f)), got[f])
    with open(os.path.join(P, "renders", ID + "_cues.json"), "w") as fh:
        json.dump(cues(), fh, indent=1, ensure_ascii=False)
    print("done %.1fs" % (time.time() - t0))


if __name__ == "__main__":
    if "--probe" in sys.argv:
        print("DRAW0", DRAW0)
        for r in CYCLE:
            print(r)
        for h in range(0, 34, 2):
            print(h, drawing_of(h), [round(v, 3) for v in root_at(h)])
        sys.exit(0)
    main(keys_only="--keys" in sys.argv)
