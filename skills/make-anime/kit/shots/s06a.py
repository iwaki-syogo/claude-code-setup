"""S06a - extreme close-up of the robot's face, 60 frames (0:35.0-0:37.0).

The mossy face fills the frame, the nest edge with the two chicks at the top.  The eye lamps are
dim (0.35), flicker twice, then ignite in the 'determined' shape (glow 1.2, bloom only around the
lamps) as the head lifts from the phone (anticipation dip -> up with a little overshoot).  On the
same beat the drooped antenna (S05a's end state) springs up THROUGH the moss crown: on ones for
the snap (f22-27: upright at f23 = 'antenna_boing', overshoot f24, the tip lagging a frame), then
decaying wobbles on twos to rest at f40 (= S06b f0); moss crumbs and dust pop off the parting.
From f23 the moss and grass around the stem are parted (robot.render(antenna_part=1)) so the stem
and the red ball read above the moss line against the dark hall.  The moss uses the close-up
surface (robot.render(moss_detail=1): cushions, fine dabs, fuzzy edges, sporophytes).  A 1-2 px
power-up shiver for 4 frames shakes dust off the head; hold to the end.  Light: the phone's cool
glow from below fades out, the warm door light from the right stays.

    ./.venv/bin/python shots/s06a.py               # renders/S06a.mp4 + review + cues
    ./.venv/bin/python shots/s06a.py --still 4 24 44
"""
from __future__ import annotations

import os
import sys
import time
from dataclasses import replace

for _k in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "VECLIB_MAXIMUM_THREADS"):
    os.environ.setdefault(_k, "1")

import numpy as np
import cv2

P_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if P_ROOT not in sys.path:
    sys.path.insert(0, P_ROOT)

from lib import core, fx  # noqa: E402
from lib import robot as R  # noqa: E402
from shots import closeup_common as CC  # noqa: E402

SHOT = "S06a"
N = 60
GLOBAL0 = 1050           # 0:35.0
PRESET = "awaken_dark"
KEY_FRAMES = (4, 26, 44)
F32 = np.float32

RW, RH = 2120, 1260      # robot canvas (a little larger than the frame for the push-in / shiver)
SCALE = 2000.0           # pulled back from 2150: the ball sits ~9 % below the top edge
K2D = SCALE / 2150.0     # 2D layouts (chicks, puff) were tuned at 2150
CAM_YAW, CAM_PITCH = -10.0, 4.0
TARGET = (0.0, 0.985, 0.10)
ST = CC.end_state()
G0 = ST["eye_glow"]
DR = ST["droop"]         # S05a's drooped antenna
PHONE_AT = np.array([0.0, 0.57, 0.31])     # the phone as held in S05b (chest height), out of frame
IGNITE = 26
SNAP = 23                # the antenna is upright, through the moss ('antenna_boing')
PUSH = 0.025             # slow push-in over the shot

# drawing table: frame -> eye glow, head lift t, expression mix, eyelid (the eye timing of v3,
# unchanged: the extra drawings 23 / 25 / 27 repeat 22 / 24 / 26 and only move the antenna),
# antenna droop, root bend (fwd, side), tip-rod bend (fwd, side), moss parting.  The side bend
# reads as a sideways whip from this camera; the tip lags the root by a frame.
TABLE = [
    (0, G0, 0.0, 0.0, 0.24, DR, (0, 0), (0, 0), 0.0),
    (8, 0.62, 0.0, 0.0, 0.20, DR, (0, 0), (0, 0), 0.0),      # flicker 1 on
    (9, 0.20, 0.0, 0.0, 0.24, DR, (0, 0), (0, 0), 0.0),
    (11, 0.66, 0.0, 0.0, 0.18, DR, (0, 0), (0, 0), 0.0),     # flicker 2 on
    (12, 0.22, 0.0, 0.0, 0.24, DR, (0, 0), (0, 0), 0.0),
    (14, G0, 0.0, 0.0, 0.24, DR, (0, 0), (0, 0), 0.0),       # beat
    (20, 0.30, -0.10, 0.15, 0.34, min(1.0, DR + 0.07), (0, 0), (0, 0), 0.0),   # anticipation: sags
    (22, 0.85, 0.20, 0.45, 0.12, 0.40, (0, 6), (0, 10), 0.6),     # eyes snap: it springs, tip lags
    (23, 0.85, 0.20, 0.45, 0.12, 0.00, (-4, -8), (0, -2), 1.0),   # SNAP: upright, through the moss
    (24, 1.10, 0.62, 0.80, 0.04, 0.00, (-6, -16), (-4, -12), 1.0),  # overshoot
    (25, 1.10, 0.62, 0.80, 0.04, 0.00, (-3, -12), (-3, -18), 1.0),  # the tip still going
    (26, 1.25, 1.06, 1.00, 0.00, 0.00, (-1, -6), (-1, -10), 1.0),   # coming back
    (27, 1.25, 1.06, 1.00, 0.00, 0.00, (1, 2), (0, -3), 1.0),       # passing upright
    (28, 1.20, 0.98, 1.00, 0.00, 0.00, (2, 8), (1, 7), 1.0),        # wobble 1 (back across); twos
    (30, 1.20, 1.00, 1.00, 0.00, 0.00, (1, 4), (1, 7), 1.0),        # the tip lags
    (32, 1.20, 1.00, 1.00, 0.00, 0.00, (-1, -5), (-1, -4), 1.0),    # wobble 2
    (34, 1.20, 1.00, 1.00, 0.00, 0.00, (0, -2), (0, -4), 1.0),
    (36, 1.20, 1.00, 1.00, 0.00, 0.00, (0, 3), (0, 3), 1.0),        # wobble 3
    (38, 1.20, 1.00, 1.00, 0.00, 0.00, (0, 0), (0, 1), 1.0),
    (40, 1.20, 1.00, 1.00, 0.00, 0.00, (0, 0), (0, 0), 1.0),        # at rest (= S06b f0): hold
]
DFR = [r[0] for r in TABLE]


def cam():
    return R.Camera(scale=SCALE, target=TARGET, center=(RW / 2.0, RH / 2.0), size=(RW, RH), yaw=CAM_YAW,
                    pitch=CAM_PITCH)


def drawing_of(f):
    k = 0
    for i, f0 in enumerate(DFR):
        if f >= f0:
            k = i
    return k


def pose_for(t):
    """t 0 = head bowed to the phone (end of S05a/S05b) .. 1 = head up, looking ahead."""
    from shots import s05a
    up = R.pose_sit_step(0.30)
    up.set("torso", pitch=4.0)
    up.look_at(np.array([0.0, 1.16, 1.6]), amount=1.0)
    # still looking down at the phone (a little less bowed than the end of S05a, so the face
    # is in this tight frame)
    down = R.lerp_pose(s05a.look_pose(1.0), up, 0.52)
    if 0.0 <= t <= 1.0:
        return R.lerp_pose(down, up, t)
    if t < 0:
        p = down.copy()
        p.rot["head"] = p.rot["head"] @ R.euler(-40.0 * t, 0, 0)
        return p
    p = up.copy()
    p.rot["head"] = p.rot["head"] @ R.euler(-50.0 * (t - 1.0), 0, 0)
    return p


def secondary(i):
    """The antenna of drawing i (hand-keyed: snap on ones, settle on twos, see TABLE)."""
    _, _, _, _, _, droop, root, tip, _ = TABLE[i]
    return R.Secondary(antenna_droop=float(droop), antenna_bend=tuple(float(x) for x in root),
                       antenna_bend_tip=tuple(float(x) for x in tip))


def light():
    return CC.morning_light_local(key="#FFE2A6")


def draw_job(i):
    f0, glow, t, mix, lid, _, _, _, part = TABLE[i]
    p = pose_for(t)
    face = R.Face("neutral", mix_to="determined", mix=mix, eye_glow=glow, eyelid=lid, glow_max=1.6,
                  look=(0.05, -0.45 + 0.55 * min(max(t, 0.0), 1.0)))
    fr = R.render(p, cam(), light(), face=face, sec=secondary(i), overgrowth=ST["overgrowth"], nest=ST["nest"],
                  drawing_index=(0 if i == 0 else 30 + i), point_lights=[(PHONE_AT, 0.24)], moss_detail=1.0,
                  antenna_part=part)
    d = CC.Drawing.of(fr, dust=ST["dust"])
    d.anchors["_light"] = np.asarray(light().direction)
    return d


def stem_points(f):
    """Output-frame px (z = 1, before the push-in) of the antenna at rest in drawing f's pose:
    socket, rod0 base, rod0 end, rod1 end, ball center."""
    t = TABLE[drawing_of(f)][2]
    pts, _ = R.antenna_rest_points(pose_for(t).fk())
    return cam().project(pts) - np.array([RW / 2.0 - CC.OUT_WH[0] / 2.0, RH / 2.0 + 6.0 - CC.OUT_WH[1] / 2.0])


# ======================================================================== the frame

_S = {}


def _init(drawings, plate):
    _S["D"] = drawings
    _S["plate"] = plate
    _S["dust"] = fx.Dust((SHOT, "dust"), 140, (0, 0, 2200, 1300), size=(1.2, 3.6), drift=0.30)
    _S["puff"] = _puff_particles()
    _S["crumbs"] = _crumb_particles()
    _S["stem"] = stem_points(SNAP)


def _puff_particles(n=90):
    r = core.rng(SHOT, "puff")
    return dict(u=r.uniform(-1, 1, n), v=r.uniform(0.0, 1.0, n), vx=r.normal(0, 1.0, n), vy=r.uniform(-2.6, -0.6, n),
                sz=r.uniform(1.4, 4.2, n), t0=r.integers(0, 5, n))


def shiver(f):
    """1-2 px power-up shiver for 4 frames at the ignition key (on ones)."""
    seq = {IGNITE + 4: (2, -1), IGNITE + 5: (-1, 1), IGNITE + 6: (1, 1), IGNITE + 7: (-2, 0)}
    return seq.get(f, (0, 0))


def screen_amt(f):
    return float(1.0 - core.smoothstep(10, 40, f))


def chicks_at(f):
    alarm = IGNITE + 4 <= f < IGNITE + 12
    gA = 0.9 if (alarm and (f // 2) % 2 == 0) else (0.3 if alarm else 0.0)
    gB = 0.7 if (alarm and (f // 2) % 2 == 1) else 0.0
    k = K2D
    return [(-1.05, 160 * k, (74 + (10 if alarm else 0)) * k, gB, -0.10, f in (16, 17), 3, -1),
            (-0.50, 176 * k, (60 + (16 if alarm else 0)) * k, gA, 0.12 if alarm else 0.02, False, 4 + (f // 2) % 2,
             -1)]


def _crumb_particles(n=48):
    """Moss crumbs and dust specks knocked off where the antenna breaks through (f23..)."""
    r = core.rng(SHOT, "crumbs")
    return dict(s=r.uniform(0.0, 1.0, n), side=np.where(r.uniform(0, 1, n) < 0.5, -1.0, 1.0),
                off=r.uniform(4.0, 16.0, n), vx=r.uniform(0.8, 6.5, n), vy=r.uniform(-12.0, -3.5, n),
                sz=r.uniform(2.0, 5.4, n), kind=r.uniform(0, 1, n), t0=r.integers(0, 3, n),
                ang=r.uniform(0, 180, n), ecc=r.uniform(0.45, 0.9, n), spin=r.uniform(-30, 30, n))


_CRUMB_COLS = (np.array([0.655, 0.737, 0.361], F32), np.array([0.525, 0.659, 0.353], F32),
               np.array([0.416, 0.545, 0.263], F32), np.array([0.247, 0.353, 0.180], F32))
_DUST_COL = np.array([0.85, 0.80, 0.71], F32)


def _crumbs(frame, f, z, dx, dy):
    """2D crumbs in the output frame (they follow the push-in and the shiver like the robot)."""
    t = f - SNAP
    if t < 0 or t > 26:
        return frame
    P = _S["crumbs"]
    pts = _S["stem"]
    a = pts[2] + (pts[1] - pts[2]) * 0.30          # just below the moss line on the stem
    b = pts[2] + (pts[3] - pts[2]) * 0.85          # up to the crown top
    tt = (t - P["t0"]).astype(F32)
    alive = tt >= 0
    tt = np.maximum(tt, 0)
    dust = P["kind"] > 0.72
    g = np.where(dust, 0.12, 1.05)
    vy = np.where(dust, P["vy"] * 0.35, P["vy"])
    vx = np.where(dust, P["vx"] * 0.45, P["vx"]) * P["side"]
    x0 = a[0] + (b[0] - a[0]) * P["s"] + P["side"] * P["off"]
    y0 = a[1] + (b[1] - a[1]) * P["s"]
    x = x0 + vx * tt * (1.0 - 0.012 * tt)
    y = y0 + vy * tt + 0.5 * g * tt * tt
    life = np.where(dust, 1.0 - tt / 24.0, 1.0 - np.clip((tt - 12.0) / 10.0, 0, 1))
    X = CC.OUT_WH[0] / 2.0 + (x - CC.OUT_WH[0] / 2.0) * z + dx
    Y = CC.OUT_WH[1] / 2.0 + (y - CC.OUT_WH[1] / 2.0) * z + dy
    H, W = frame.shape[:2]
    layers = {}
    for i in range(len(x)):
        if not alive[i] or life[i] <= 0.02 or not (-10 < X[i] < W + 10 and -10 < Y[i] < H + 10):
            continue
        key = "dust" if dust[i] else int(P["kind"][i] / 0.18) % len(_CRUMB_COLS)
        m = layers.setdefault(key, np.zeros((H, W), np.uint8))
        r1 = float(P["sz"][i] * (0.55 if dust[i] else 1.0) * z)
        ang = float(P["ang"][i] + P["spin"][i] * tt[i])
        lv = int(255 * min(1.0, float(life[i])) * (0.7 if dust[i] else 1.0))
        cv2.ellipse(m, (int(round(X[i] * 16)), int(round(Y[i] * 16))),
                    (max(1, int(r1 * 16)), max(1, int(r1 * float(P["ecc"][i]) * 16))), ang, 0, 360, lv, -1,
                    cv2.LINE_AA, 4)
    for key, m in layers.items():
        col = _DUST_COL if key == "dust" else _CRUMB_COLS[key]
        mf = m.astype(F32)[..., None] / 255.0
        frame = frame * (1 - mf) + col * mf
    return frame


def render_frame(f):
    D = _S["D"]
    d = D[drawing_of(f)]
    dx, dy = shiver(f)
    rgba = d.rgba.astype(F32)
    amt = screen_amt(f)
    if amt > 0.002:
        lit = d.masks.get("point_lit_0")
        if lit is not None:
            rgba = CC.screen_light(rgba, lit, 0.40 * amt)
    # robot canvas (premultiplied RGB + alpha)
    lay = np.zeros((RH, RW, 4), F32)
    h, w = rgba.shape[:2]
    lay[d.y0:d.y0 + h, d.x0:d.x0 + w] = rgba
    rgb = lay[..., :3] * lay[..., 3:4]
    al = lay[..., 3:4].copy()
    blight = CC.screen_light_dir(cam(), np.asarray(d.anchors["_light"]))
    if "nest_rim" in d.anchors:
        sub = np.zeros((RH, RW, 4), F32)
        for ch in chicks_at(f):
            _chick_layer(sub, d.anchors["nest_rim"], ch, blight)
        a = sub[..., 3:4]
        rgb = rgb * (1 - a) + sub[..., :3] * a
        al = a + al * (1 - a)
    emi = np.zeros((RH, RW, 3), F32)
    emi[d.y0:d.y0 + h, d.x0:d.x0 + w] = d.emissive.astype(F32)
    z = 1.0 + PUSH * float(core.ease_in_out(f / (N - 1.0), 2.0))
    cx, cy = RW / 2.0 - dx / z, RH / 2.0 + 6.0 - dy / z
    rob = core.view_crop(rgb, cx, cy, z, CC.OUT_WH, border="transparent", interp="lanczos")
    ra = core.view_crop(al[..., 0], cx, cy, z, CC.OUT_WH, border="transparent", interp="lanczos")[..., None]
    emo = core.view_crop(emi, cx, cy, z, CC.OUT_WH, border="transparent", interp="linear")
    bg = CC.plate_crop(_S["plate"], 860.0, 420.0, 3.4, 22.0)
    bg = bg * np.array([0.62, 0.62, 0.72], F32)          # the dark hall around the face
    frame = bg * (1 - ra) + np.clip(rob, 0, None)
    frame = _crumbs(frame, f, z, dx, dy)
    frame = CC.end_grade(frame)
    glow = TABLE[drawing_of(f)][1]
    k = float(np.clip((glow - 0.4) / 0.8, 0, 1))
    from shots import genkan_common as GC
    frame = GC.add_glow(frame, emo, amount=0.30 + 0.55 * k, core_gain=0.12 + 0.20 * k)
    # dust: slow motes in the door light + a puff shaken off the head by the shiver
    lm = _light_mask()
    frame = _S["dust"].draw(frame, GLOBAL0 + f, light_mask=lm, color=(1.0, 0.92, 0.76), strength=0.55,
                            offset=(140, 120))
    frame = _puff(frame, f, lm)
    return fx.finish(np.clip(frame, 0, 1), PRESET, GLOBAL0 + f, bloom_strength=0.05, out_uint8=True)


def _chick_layer(sub4, rim, ch, light):
    blk = np.zeros(sub4.shape[:2] + (3,), F32)
    wht = np.ones(sub4.shape[:2] + (3,), F32)
    CC.paste_chicks(blk, rim, [ch], light=light, overlap=5.0)
    CC.paste_chicks(wht, rim, [ch], light=light, overlap=5.0)
    al = np.clip(1.0 - (wht - blk).mean(-1, keepdims=True), 0, 1)
    col = np.where(al > 1e-4, blk / np.maximum(al, 1e-4), 0)
    a0 = sub4[..., 3:4]
    sub4[..., :3] = sub4[..., :3] * a0 * (1 - al) + col * al
    sub4[..., 3:4] = al + a0 * (1 - al)
    sub4[..., :3] = np.where(sub4[..., 3:4] > 1e-4, sub4[..., :3] / np.maximum(sub4[..., 3:4], 1e-4), 0)
    return sub4


_LM = {}


def _light_mask():
    if "m" not in _LM:
        yy, xx = np.mgrid[0:CC.OUT_WH[1], 0:CC.OUT_WH[0]].astype(F32)
        u = (xx / CC.OUT_WH[0]) * 0.9 - (yy / CC.OUT_WH[1]) * 0.30
        _LM["m"] = (0.25 + 0.75 * np.clip((u - 0.10) / 0.55, 0, 1)).astype(F32)
    return _LM["m"]


def _puff(frame, f, lm):
    t = f - (IGNITE + 4)
    if t < 0 or t > 30:
        return frame
    P = _S["puff"]
    cxo, cyo = CC.OUT_WH[0] / 2.0, CC.OUT_WH[1] / 2.0 - 6.0
    x0, x1 = cxo + (520.0 - cxo) * K2D, cxo + (1520.0 - cxo) * K2D     # the head top (tuned at 2150)
    ys = cyo + (210.0 - cyo) * K2D
    tt = np.maximum(t - P["t0"], 0).astype(F32)
    decel = (1 - np.exp(-tt / 9.0)) * 9.0
    x = x0 + (P["u"] * 0.5 + 0.5) * (x1 - x0) + P["vx"] * decel * 5.0
    y = ys + P["v"] * 160 + P["vy"] * decel * 6.0 - 0.02 * tt * tt
    life = np.clip(1.0 - tt / 30.0, 0, 1) * (tt > 0)
    acc = np.zeros(frame.shape[:2], F32)
    ok = (x > 2) & (x < frame.shape[1] - 3) & (y > 2) & (y < frame.shape[0] - 3) & (life > 0)
    np.add.at(acc, (y[ok].astype(int), x[ok].astype(int)), (P["sz"][ok] ** 2) * life[ok])
    acc = cv2.GaussianBlur(acc, (0, 0), 1.6)
    acc = np.clip(acc * 0.30, 0, 1) * lm
    frame += (np.array([0.93, 0.89, 0.80], F32) - frame) * acc[..., None] * 0.8
    return frame


def cues():
    return {
        "shot": SHOT, "frames": N, "fps": 30, "global_start_frame": GLOBAL0,
        "eye_flickers": [8, 11],
        "ignition": {"start": 22, "full": IGNITE, "glow": [round(G0, 2), 1.2], "expression": "determined"},
        "head_lift": {"anticipation": 20, "up": [22, 26], "settle": 28},
        "antenna_spring": {"release": 22, "snap": SNAP, "overshoot": 24, "wobbles": [28, 32, 36], "rest": 40,
                           "timing": "ones f22-27, twos f28-40, at rest (S06b f0) from f40"},
        "antenna_boing": SNAP,
        "moss_crumbs": [SNAP, SNAP + 22],
        "power_shiver": [IGNITE + 4, IGNITE + 7],
        "dust_puff": IGNITE + 4,
        "chicks_peep": [IGNITE + 4, IGNITE + 12],
        "screen_glow_fade": [10, 40],
        "sound_hints": {"low_machine_hum_rises": [20, 30], "power_up_whine_peak": IGNITE,
                        "lamp_flicker_buzz": [8, 12], "antenna_boing": SNAP, "moss_crumb_patter": [SNAP, SNAP + 14],
                        "dust_rustle": [30, 45]},
    }


def main(argv):
    t0 = time.time()
    workers = int(os.environ.get("CLOSEUP_WORKERS", "4"))   # <= 4; 3 while other renders run
    tj = time.time()
    jobs = list(range(len(TABLE)))
    if "--still" in argv:
        jobs = sorted({drawing_of(int(a)) for a in argv[argv.index("--still") + 1:] if a.isdigit()} | {0})
    got = CC.drawings(SHOT, draw_job, jobs, workers, reuse="--reuse" in argv,
                         redo=[int(x) for x in argv[argv.index("--redo") + 1].split(",")] if "--redo" in argv else ())
    drawings = [got.get(i, got[jobs[0]]) for i in range(len(TABLE))]
    t_draw = time.time() - tj
    plate, _ = CC.set_plate_morning(grade=False)
    if "--still" in argv:
        fs = [int(a) for a in argv[argv.index("--still") + 1:] if a.isdigit() and argv[argv.index(a) - 1] != "--redo"]
        imgs = core.render_frames(render_frame, fs, workers=min(workers, len(fs)), initializer=_init,
                                  initargs=(drawings, plate))
        sdir = argv[argv.index("--out") + 1] if "--out" in argv else os.path.join(P_ROOT, "review")
        for f, im in zip(fs, imgs):
            core.save_image(os.path.join(sdir, f"{SHOT}_f{f:04d}.png"), im)
        print(f"[{SHOT}] drawings {t_draw:.1f}s, stills {fs} in {time.time() - t0:.1f}s")
        return
    keep = set(core.sample_indices(N, 12)) | set(KEY_FRAMES)
    out = os.path.join(P_ROOT, "renders", f"{SHOT}.mp4")
    tmp = os.path.join(P_ROOT, "renders", f"{SHOT}.tmp.mp4")     # readers never see a half-written file
    tf = time.time()
    kept = core.render_video(render_frame, list(range(N)), tmp, workers=workers, keep=keep, initializer=_init,
                             initargs=(drawings, plate))
    os.replace(tmp, out)
    t_frames = time.time() - tf
    CC.write_review(SHOT, kept, N, KEY_FRAMES)
    CC.write_cues(SHOT, cues())
    print(f"[{SHOT}] wrote {out} ({N} frames): drawings {t_draw:.1f}s ({len(TABLE)}), frames {t_frames:.1f}s, "
          f"total {time.time() - t0:.1f}s; end state from {ST['source']}", flush=True)


if __name__ == "__main__":
    main(sys.argv[1:])
