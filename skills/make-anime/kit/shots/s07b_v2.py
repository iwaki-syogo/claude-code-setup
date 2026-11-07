"""S07b v2 - old local train by the sea, summer (4.0 s = 120 f).  Owner: summer shot agent.

Alternative to shots/s07b.py (kept as the fallback): the camera sits on the facing bench of the
same box seat (set lib/sets/summer.py `train_summer_v2`), so the robot is seen 3/4 from the front,
~700 px tall, with the big half-open window beside it (frame left) and the next window behind it.
f0-30 it looks down at the phone held up (the real calendar screenshot, cheated toward the camera,
aspect kept), f30 the eyes turn into happy arcs with a small head pop (on twos), f42 one
anticipation drawing, f44-50 the head swings to the window (overshoot, antenna follow-through),
f54-120 it gazes at the sparkling sea with happy eyes, dangling its feet; the scarf tails flutter
in the breeze from the open window, the antenna answers the rail joints, pole shadows sweep the
interior and the robot (same schedule as v1), the hanging straps sway.

Robot light/shadow as in v1: key light = the set's sun (SU.SUN_T) in the robot frame, cast shadow
on the seats via a light-space depth test (sun -> interior_nosun), a full-shadow drawing blended
in where a pole's shadow passes (per pixel, from the robot's own surface position).  The
orthographic robot drawing is warped into the set camera's perspective (smooth displacement
field from the drawing's depth) so the knees / feet sit right against the bench.

    .venv/bin/python shots/s07b_v2.py            # renders/S07b_v2.mp4 + cues + review sheet/keys
    (the official S07b files - renders/S07b.mp4, renders/S07b_cues.json, review/S07b_sheet.png,
     review/S07b_fNNN.png - are atomic copies of these outputs: copy again after a re-render)
    .venv/bin/python shots/s07b_v2.py --keys     # only the 3 key frames
"""
from __future__ import annotations

import json
import math
import os
import shutil
import sys
import tempfile
import time
from dataclasses import replace

import numpy as np
import cv2

P = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if P not in sys.path:
    sys.path.insert(0, P)
from lib import core, fx, robot as R  # noqa: E402
from lib.sets import summer as SU  # noqa: E402
from shots.genkan_common import add_glow, AO_TINT  # noqa: E402

F32 = np.float32
ID = "S07b"
OUT = "S07b_v2"
N = 120
GLOBAL_START = 1455            # 48.5 s
PRESET = "summer"
WORKERS = 3
SP = os.path.join(os.environ.get("S07_TMP", tempfile.gettempdir()), "s07b_v2_layers")
KEYS = (20, 34, 90)
CALENDAR = os.path.join(P, "assets", "ui", "scene4_calendar-spend.png")

# ------------------------------------------------------------------ robot placement (train frame)
# The robot sits on the bench of bay 0 (cushion X 0.33..0.80) at its front edge, facing the front of
# the train (-X), body turned 12 deg toward the window wall (+Z).  Robot frame: +Z_r forward,
# +X_r = robot's left (toward the aisle), +Y up.  (Train frame is left-handed: det = -1.)
BODY_A = math.radians(12.0)
O_T = np.array([0.53, 0.0, 1.10])     # knees just past the cushion edge (X 0.33)
Z_R = np.array([-math.cos(BODY_A), 0.0, math.sin(BODY_A)])
X_R = np.array([-math.sin(BODY_A), 0.0, -math.cos(BODY_A)])
Y_R = np.array([0.0, 1.0, 0.0])
CHEST_H = 0.80


def to_robot(v):
    """Train-frame vector(s) (...,3) -> robot frame."""
    v = np.asarray(v, np.float64)
    return np.stack([v @ X_R, v[..., 1], v @ Z_R], -1)


def to_train(Q):
    """Robot-frame point(s) (...,3) -> train frame."""
    Q = np.asarray(Q, np.float64)
    return O_T + Q[..., 0:1] * X_R + Q[..., 1:2] * Y_R + Q[..., 2:3] * Z_R


_L = to_robot(SU.SUN_T)
_L = _L / np.linalg.norm(_L)
LIGHT = R.Light(direction=tuple(float(x) for x in _L), key="#FFF6DC", key_tint=0.65, key_gain=1.05,
                shadow="#5C6FA0", shadow_tint=0.30)
LIGHT_POLE = replace(LIGHT, threshold=2.0, head_threshold=2.0)     # everything in shadow (pole passing)
PCAM = SU.v2_camera()


def robot_camera():
    """Orthographic robot camera along the ray from the chest to the set camera, scale = f / depth."""
    chest = O_T + np.array([0.0, CHEST_H, 0.0])
    d = to_robot(np.asarray(SU.V2_POS, np.float64) - chest)
    yaw = math.degrees(math.atan2(d[0], d[2]))
    pitch = math.degrees(math.asin(d[1] / np.linalg.norm(d)))
    depth = float((chest - np.asarray(PCAM.pos, np.float64)) @ PCAM.F)
    seat = PCAM.project(np.array([O_T + np.array([0.0, SU.SEAT_Y, 0.0])]))[0][0]
    return R.Camera(scale=SU.V2_F / depth, target=(0.0, SU.SEAT_Y, 0.0), center=(float(seat[0]), float(seat[1])),
                    size=(SU.TW, SU.TH), yaw=yaw, pitch=pitch)

# ------------------------------------------------------------------ animation


def _ease(u):
    u = min(1.0, max(0.0, u))
    return u * u * (3 - 2 * u)


HEAD_KEYS = [  # frame, (pitch, yaw, roll) of the head; torso yaw.  -yaw = toward the robot's right (window)
    (0, (12.0, 3.0, 3.0), 0.0),
    (30, (12.0, 3.0, 3.0), 0.0),
    (32, (6.0, 3.0, 4.5), 0.0),        # happy pop
    (34, (13.5, 3.0, 2.5), 0.0),       # overshoot down
    (36, (10.8, 3.0, 3.6), 0.0),
    (38, (12.0, 3.0, 3.0), 0.0),
    (42, (14.5, 7.0, 4.5), 0.0),       # anticipation: dip + counter-turn (one drawing)
    (44, (7.0, -2.0, 1.0), -1.0),
    (48, (-3.0, -13.0, -4.0), -3.5),
    (50, (-6.0, -19.0, -5.5), -5.0),   # overshoot
    (52, (-4.0, -15.0, -4.4), -4.2),
    (54, (-5.0, -16.0, -5.0), -4.5),
    (120, (-5.5, -17.0, -5.0), -4.5),
]


def head_at(fd):
    for (fa, ha, ta), (fb, hb, tb) in zip(HEAD_KEYS[:-1], HEAD_KEYS[1:]):
        if fd <= fb:
            u = _ease((fd - fa) / max(1.0, fb - fa))
            h = tuple(a + (b - a) * u for a, b in zip(ha, hb))
            return h, ta + (tb - ta) * u
    return HEAD_KEYS[-1][1], HEAD_KEYS[-1][2]


PHONE_OFF = (0.0, 0.195, 0.300)
PHONE_K = 0.78        # how far the display normal is cheated from the robot's eyes toward the camera


def _phone_rot():
    """Euler (pitch, yaw, roll) in the torso frame: display normal between the robot's eyes and the
    set camera (mostly the camera), so the real calendar reads without being stretched."""
    p = R.pose_sit_step(SU.SEAT_Y)
    p.set("torso", pitch=3)
    p.set("neck", pitch=4)
    p.set("head", pitch=12, yaw=3, roll=3)
    W = p.fk()
    Rt, tt = W["torso"]
    ph = tt + Rt @ np.array(PHONE_OFF)
    camr = to_robot(np.asarray(SU.V2_POS, np.float64) - O_T)
    c = camr - ph
    c /= np.linalg.norm(c)
    Rh, th = W["head"]
    e = th + Rh @ np.array([0.0, 0.10, 0.16]) - ph
    e /= np.linalg.norm(e)
    n = PHONE_K * c + (1 - PHONE_K) * e
    n /= np.linalg.norm(n)
    nt = Rt.T @ n
    return (-math.degrees(math.asin(float(nt[1]))), math.degrees(math.atan2(nt[0], nt[2])), -3.0)


PHONE_ROT = _phone_rot()
PHONE_LOW = (0.0, 0.150, 0.280)       # once it looks out of the window the phone sinks toward the lap


def phone_at(fd):
    w = _ease((fd - 48) / 18.0)
    off = tuple(a + (b - a) * w for a, b in zip(PHONE_OFF, PHONE_LOW))
    rot = (PHONE_ROT[0] - 10.0 * w, PHONE_ROT[1] - 8.0 * w, PHONE_ROT[2])
    return dict(kind="phone", attach="torso", offset=off, rot=rot)


def pose_hold_phone(ph):
    """Sitting at the bench edge, the mittens hold the phone by its lower corners (display free,
    cheated to the camera)."""
    p = R.pose_sit_step(SU.SEAT_Y)
    p.set("torso", pitch=3)
    p.set("neck", pitch=4)
    p.set("head", pitch=12, yaw=3, roll=3)
    W = p.fk()
    Rt, tt = W["torso"]
    off = np.array(ph["offset"])
    Rph = R.euler(*ph["rot"])
    for s, sx in (("L", 1), ("R", -1)):
        edge = off + Rph @ np.array([0.047 * sx, -0.052, -0.016])
        p.reach(s, tt + Rt @ edge, pole=Rt @ np.array([0.9 * sx, -0.4, -0.3]))
        p.set("wrist_" + s, pitch=-10, yaw=-55, roll=-8)
    return p


SWING_F0 = 58


def pose_at(fd):
    p = pose_hold_phone(phone_at(fd))
    (hp, hy, hr), ty = head_at(fd)
    if fd >= 54:       # gentle life in the hold: tiny tilt drift
        hr += 0.9 * math.sin(2 * math.pi * 0.35 * fd / 30.0)
        hp += 0.6 * math.sin(2 * math.pi * 0.27 * fd / 30.0 + 0.8)
    p.set("head", pitch=hp, yaw=hy, roll=hr)
    p.set("torso", pitch=3, yaw=ty)
    if fd >= SWING_F0:  # happy dangling feet (alternating), eased in
        w = _ease((fd - SWING_F0) / 12.0)
        ph = 2 * math.pi * 0.9 * (fd - SWING_F0) / 30.0
        for s, off in (("L", 0.0), ("R", math.pi)):
            p.set("knee_" + s, pitch=80.0 - 9.0 * w * (0.5 + 0.5 * math.sin(ph + off)))
    return p


def face_at(fd):
    if fd < 30:
        return R.Face("neutral", look=(0.05, -0.45), screen_on=True)
    if fd < 32:
        return R.Face("neutral", mix_to="happy", mix=0.5, look=(0.0, -0.3), screen_on=True)
    if fd < 44:
        return R.Face("happy", look=(0.0, -0.2), screen_on=True)
    return R.Face("happy", look=(-0.3, 0.12), screen_on=True)


def drawing_frames():
    return [f for f in range(0, N, 2)]


def bump_dy(t):
    """Vertical rail-joint jolt (m) the robot body feels (same schedule as SU.train_shake)."""
    dx, dy = SU.train_shake(t)
    return -dy * 0.0025


WIND_R = to_robot(np.array([0.6, 0.0, -0.8])) * 0.62 + np.array([0.0, 0.05, 0.0])   # breeze from the window


def secondaries():
    """Antenna + scarf for every drawing frame: spring lag of the head (incl. rail jolts)."""
    pts, Rs = [], []
    for f in range(N):
        fd = (f // 2) * 2
        W = pose_at(fd).fk()
        Rh, th = W["head"]
        pts.append(th + np.array([0.0, bump_dy(f / 30.0), 0.0]))
        Rs.append(Rh)
    lag = R.spring_lag(np.array(pts), stiffness=48.0, damping=6.0)
    out = {}
    for fd in drawing_frames():
        t = fd / 30.0
        gust = 1.0 + 0.18 * math.sin(2 * math.pi * 0.45 * t + 0.6)
        base = R.Secondary(scarf_wind=tuple(WIND_R * gust), scarf_phase=2 * math.pi * 1.6 * t, scarf_flutter=0.42)
        out[fd] = R.lag_to_secondary(lag[fd], Rs[fd], gain_antenna=380.0, gain_scarf=3.0, base=base)
    return out

# ------------------------------------------------------------------ robot jobs (workers)


_W = {}


def _init_pre(secs, pts):
    _W["cam"] = robot_camera()
    _W["secs"] = secs
    _W["pts"] = pts
    cal = core.load_image(CALENDAR)[..., :3]
    # keep the screenshot's aspect: pad the sides to the phone display's aspect (edge colour)
    hx, hy = 0.037 - 0.0045, 0.076 - 0.0085
    h, w = cal.shape[:2]
    want_w = int(round(h * hx / hy))
    pad = max(0, want_w - w)
    _W["cal"] = cv2.copyMakeBorder(cal, 0, 0, pad // 2, pad - pad // 2, cv2.BORDER_REPLICATE)


def _light_cam(light, px_per_m=420.0, half=1.6):
    Ld = np.asarray(light.direction, np.float64)
    Ld /= np.linalg.norm(Ld)
    yaw = math.degrees(math.atan2(Ld[0], Ld[2]))
    pitch = math.degrees(math.asin(float(np.clip(Ld[1], -1, 1))))
    n = int(2 * half * px_per_m)
    return R.Camera(scale=px_per_m, target=(0.0, 0.75, 0.0), center=(n / 2.0, n / 2.0), size=(n, n), yaw=yaw,
                    pitch=pitch)


def cast_shadow(pose, sec, pts, phone):
    """Robot shadow on the interior surfaces (H,W) 0..1 (depth test in light space)."""
    lc = _light_cam(LIGHT)
    fl = R.render(pose, lc, replace(LIGHT, cast=False), face=R.Face("happy"), sec=sec, props=[R.Prop(**phone)],
                  drawing_index=0, ss=1)
    A = fl.alpha.astype(F32)
    D = np.where(np.isfinite(fl.depth), fl.depth, 1e6).astype(F32)
    ok = np.isfinite(pts[..., 0])
    pz = np.nan_to_num(pts, nan=-50.0)
    Q = to_robot(pz - O_T)
    uv = lc.project(Q.reshape(-1, 3)).reshape(Q.shape[:2] + (2,))
    dep = lc.depth_of(Q.reshape(-1, 3)).reshape(Q.shape[:2])
    u = uv[..., 0].astype(F32) - 0.5
    v = uv[..., 1].astype(F32) - 0.5
    a = cv2.remap(A, u, v, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=0)
    Dm = cv2.erode(D, np.ones((3, 3), np.uint8))
    dr = cv2.remap(Dm, u, v, cv2.INTER_NEAREST, borderMode=cv2.BORDER_CONSTANT, borderValue=1e6)
    sh = np.nan_to_num(a * (dep > dr + 0.03) * ok).astype(F32)
    sh = cv2.GaussianBlur(sh, (0, 0), 1.4)
    sh = np.clip((sh - 0.25) / 0.5, 0, 1)
    return cv2.GaussianBlur(sh, (0, 0), 1.0).astype(F32)


def paste_screen(rgba, fr, cal):
    """Map the real calendar screenshot (aspect kept by side padding) onto the phone display (lit)."""
    q = fr.anchors.get("phone_screen")
    m = fr.masks.get("phone_screen")
    if q is None or m is None or m.max() <= 0:
        return rgba
    q = np.asarray(q, np.float32)
    ys, xs = np.nonzero(m > 0.01)
    x0, x1, y0, y1 = xs.min() - 2, xs.max() + 3, ys.min() - 2, ys.max() + 3
    hpx = max(np.linalg.norm(q[3] - q[0]), np.linalg.norm(q[2] - q[1]))
    h, w = cal.shape[:2]
    sc = min(1.0, 2.5 * hpx / h)
    small = cv2.resize(cal, (max(8, int(round(w * sc))), max(8, int(round(h * sc)))), interpolation=cv2.INTER_AREA)
    sh_, sw_ = small.shape[:2]
    src = np.array([[0, 0], [sw_, 0], [sw_, sh_], [0, sh_]], np.float32)
    Hm = cv2.getPerspectiveTransform(src, q - np.array([x0, y0], np.float32))
    warped = cv2.warpPerspective(small, Hm, (x1 - x0, y1 - y0), flags=cv2.INTER_LINEAR,
                                 borderMode=cv2.BORDER_REPLICATE)
    mm = m[y0:y1, x0:x1, None]
    sub = rgba[y0:y1, x0:x1, :3]
    rgba[y0:y1, x0:x1, :3] = sub * (1 - mm) + np.clip(warped * 1.04, 0, 1) * mm
    return rgba


def _nblur(v, m, s):
    return cv2.GaussianBlur(v * m, (0, 0), s) / np.maximum(cv2.GaussianBlur(m, (0, 0), s), 1e-5)


WARP_K = 0.7          # 1 = full set-camera perspective, 0 = orthographic drawing


def persp_warp(fr, rcam, pad=90):
    """Turn the orthographic drawing into the set camera's perspective: displacement field from the
    drawing's own depth (smoothed, extended past the silhouette), inverted by fixed-point iteration.
    Returns (x0, y0, maps(mx,my), world points (h,w,3) of the source pixels or NaN)."""
    bx0, by0, bx1, by1 = fr.bbox
    x0, y0 = max(0, bx0 - pad), max(0, by0 - pad)
    x1, y1 = min(SU.TW, bx1 + pad), min(SU.TH, by1 + pad)
    D = fr.depth[y0:y1, x0:x1]
    m = (np.isfinite(D) & (fr.alpha[y0:y1, x0:x1] > 0.02)).astype(F32)
    yy, xx = np.mgrid[y0:y1, x0:x1].astype(np.float64)
    xx += 0.5
    yy += 0.5
    r, u, f = rcam.basis()
    Dd = np.where(m > 0, D, 20.0).astype(np.float64)
    Q = (np.asarray(rcam.target, np.float64) + ((xx - rcam.center[0]) / rcam.scale)[..., None] * r
         - ((yy - rcam.center[1]) / rcam.scale)[..., None] * u + (Dd - 20.0)[..., None] * f)
    Pw = to_train(Q)
    p2, _ = PCAM.project(Pw.reshape(-1, 3))
    p2 = p2.reshape(Pw.shape[:2] + (2,))
    dx = ((p2[..., 0] - xx) * WARP_K).astype(F32)
    dy = ((p2[..., 1] - yy) * WARP_K).astype(F32)
    dxs, dys = _nblur(dx, m, 14.0), _nblur(dy, m, 14.0)
    dxb, dyb = _nblur(dx, m, 55.0), _nblur(dy, m, 55.0)
    wgt = np.clip(cv2.GaussianBlur(m, (0, 0), 14.0) * 3.0, 0, 1)
    dxf = dxs * wgt + dxb * (1 - wgt)
    dyf = dys * wgt + dyb * (1 - wgt)
    sx, sy = (xx - dxf).astype(F32), (yy - dyf).astype(F32)
    for _ in range(4):
        dxi = cv2.remap(dxf, sx - x0 - 0.5, sy - y0 - 0.5, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        dyi = cv2.remap(dyf, sx - x0 - 0.5, sy - y0 - 0.5, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        sx, sy = (xx - dxi).astype(F32), (yy - dyi).astype(F32)
    mx, my = sx - x0 - 0.5, sy - y0 - 0.5
    Pw = np.where(m[..., None] > 0, Pw, np.nan).astype(F32)
    return x0, y0, (mx, my), Pw


def _warp(a, maps):
    return cv2.remap(a, maps[0], maps[1], cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=0)


ZP = SU.WALL_Z + SU.POLE_DIST
LXZ = float(SU.SUN_T[0] / SU.SUN_T[2])


def _pre_job(job):
    fd, variant, want_shadow = job
    pose = pose_at(fd)
    sec = _W["secs"][fd]
    light = LIGHT if variant == "lit" else LIGHT_POLE
    rcam = _W["cam"]
    fr = R.render(pose, rcam, light, face=face_at(fd), sec=sec, props=[R.Prop(**phone_at(fd))],
                  drawing_index=fd // 2)
    rgba = paste_screen(fr.rgba.copy(), fr, _W["cal"])
    x0, y0, maps, Pw = persp_warp(fr, rcam)
    h, w = maps[0].shape
    out = {"x0": np.array(x0), "y0": np.array(y0),
           "rgba": _warp(rgba[y0:y0 + h, x0:x0 + w], maps).astype(np.float16),
           "emi": _warp(fr.emissive[y0:y0 + h, x0:x0 + w], maps).astype(np.float16)}
    if variant == "lit":
        q = Pw[..., 0] + (ZP - Pw[..., 2]) * LXZ
        qm = np.isfinite(q).astype(F32)
        qf = _nblur(np.nan_to_num(q, nan=0.0).astype(F32), qm, 6.0)
        qf = np.where(qm > 0, np.nan_to_num(q, nan=0.0), qf).astype(F32)
        out["q"] = _warp(qf, maps).astype(F32)
    if want_shadow:
        sh = cast_shadow(pose, sec, _W["pts"], phone_at(fd))
        ys, xs = np.nonzero(sh > 0.004)
        if len(xs):
            sx0, sy0, sx1, sy1 = xs.min(), ys.min(), xs.max() + 1, ys.max() + 1
            out.update(sh=(np.clip(sh[sy0:sy1, sx0:sx1], 0, 1) * 255 + 0.5).astype(np.uint8),
                       sh_x0=np.array(sx0), sh_y0=np.array(sy0))
    path = os.path.join(SP, "%s_%03d.npz" % (variant, fd))
    np.savez(path, **out)
    return job, path, (x0, y0, x0 + w, y0 + h)

# ------------------------------------------------------------------ frames


def _init_frames(index):
    _W["T"] = SU.load_train_v2()
    _W["index"] = index
    _W["ao"] = np.load(os.path.join(SP, "contact_ao.npy")).astype(F32)
    _W["cache"] = {}


def _get(variant, fd):
    key = (variant, fd)
    c = _W["cache"]
    if key not in c:
        if len(c) > 6:
            c.clear()
        c[key] = dict(np.load(os.path.join(SP, "%s_%03d.npz" % (variant, fd))))
    return c[key]


def _nearest_shadow(fd):
    ks = _W["index"]["shadow_fds"]
    best = min(ks, key=lambda k: abs(k - fd))
    d = _get("lit", best)
    sh = np.zeros((SU.TH, SU.TW), F32)
    if "sh" in d:
        a = d["sh"].astype(F32) / 255.0
        x0, y0 = int(d["sh_x0"]), int(d["sh_y0"])
        sh[y0:y0 + a.shape[0], x0:x0 + a.shape[1]] = a
    return sh


def pole_band_q(q, t, half_w=0.22, shutter=1.0 / 30):
    """SU.pole_band() for arbitrary surface positions q (m): the pole shadow schedule of the set."""
    Lm = SU.TRAIN_V * shutter
    out = np.zeros_like(q)
    for X in SU._pole_X(t):
        a0 = np.maximum(q - half_w, X - Lm / 2)
        a1 = np.minimum(q + half_w, X + Lm / 2)
        out = np.maximum(out, np.clip(a1 - a0, 0, None) / Lm)
    return np.clip(out, 0, 1).astype(F32)


def frame(f):
    T = _W["T"]
    t = f / core.FPS
    fd = (f // 2) * 2
    out = SU.window_frame_v2(T, t)
    it = SU.interior_frame(T, t)
    rs = _nearest_shadow(fd)
    rgb = it[..., :3] + (T["interior_nosun"] - it[..., :3]) * (rs * 0.92)[..., None]
    rgb = rgb * (1 - (1 - AO_TINT) * (_W["ao"] * 0.5)[..., None])
    a = it[..., 3:4]
    img = out * (1 - a) + rgb * a
    st = SU.straps_v2(t)                       # all straps hang beyond the robot (depth >= 1.46 m)
    img = img * (1 - st[..., 3:4]) + st[..., :3] * st[..., 3:4]
    d = _get("lit", fd)
    x0, y0 = int(d["x0"]), int(d["y0"])
    rr = d["rgba"].astype(F32)
    ee = d["emi"].astype(F32)
    h, w = rr.shape[:2]
    bb = pole_band_q(d["q"], t)
    if fd in _W["index"]["pole_fds"] and bb.max() > 0.01:
        rp = _get("pole", fd)["rgba"].astype(F32)
        k = (bb * 0.85)[..., None]
        rr = np.concatenate([rr[..., :3] + (rp[..., :3] - rr[..., :3]) * k, rr[..., 3:]], -1)
    ra = rr[..., 3:4]
    sub = img[y0:y0 + h, x0:x0 + w]
    img[y0:y0 + h, x0:x0 + w] = sub * (1 - ra) + rr[..., :3] * ra
    emi = np.zeros_like(img)
    emi[y0:y0 + h, x0:x0 + w] = ee
    img = add_glow(img, emi, 0.22, 0.08)
    dx, dy = SU.train_shake(t)
    img = core.view_crop(img, 960 - dx, 540 - dy, 1.006)
    return core.to_uint8(fx.finish(img, PRESET, GLOBAL_START + f))

# ------------------------------------------------------------------ main


def contact_ao(pts):
    """Soft occlusion of the seat around the robot's bottom (sphere approximation, robot frame)."""
    Q = to_robot(np.nan_to_num(pts, nan=-50.0) - O_T)
    ao = np.zeros(pts.shape[:2], F32)
    for c, r in (((0.0, SU.SEAT_Y + 0.10, -0.02), 0.17), ((0.0, SU.SEAT_Y + 0.05, 0.08), 0.12)):
        dd = np.linalg.norm(Q - np.array(c), axis=-1)
        ao += np.clip((r / np.maximum(dd, r)) ** 2.2, 0, 1).astype(F32)
    ao *= np.isfinite(pts[..., 0])
    return cv2.GaussianBlur(np.clip(ao, 0, 1), (0, 0), 2.0).astype(F32)


def cues():
    ev = [{"frame": 30, "sfx": "robot_beep_happy"}, {"frame": 42, "sfx": "servo_whirr_1"}]
    return {"shot": ID, "version": "v2", "fps": core.FPS, "frames": N, "global_start_frame": GLOBAL_START,
            "events": ev,
            "notes": "ambience: train_interior_loop (rail joints inside it; visual jolts at t=0.55+2.08k s, "
                     "+0.16 s second bogie).  Happy eyes f30 (head pop 32-38), head turn: anticipation f42, swing "
                     "f44-50, settle f54; feet start dangling f58.  Pole shadows cross the robot ~f32 and ~f78."}


def pole_frames(q_lo, q_hi):
    hits = set()
    for f in range(N):
        t = f / core.FPS
        for X in SU._pole_X(t):
            if q_lo - 0.6 < X < q_hi + 0.6:
                hits.add((f // 2) * 2)
    return hits


def main(keys_only=False):
    t0 = time.time()
    if os.path.isdir(SP):
        shutil.rmtree(SP)
    os.makedirs(SP, exist_ok=True)
    pts = SU.train_surface_points_v2()
    np.save(os.path.join(SP, "contact_ao.npy"), contact_ao(pts).astype(np.float16))
    secs = secondaries()
    frames = list(KEYS) if keys_only else list(range(N))
    fds = sorted({(f // 2) * 2 for f in frames})
    # the robot's q range (pole-shadow coordinate) from its bounding volume
    corners = np.array([[x, y, z] for x in (-0.25, 0.25) for y in (0.0, 1.3) for z in (-0.25, 0.35)])
    Pc = to_train(corners)
    qs = Pc[:, 0] + (ZP - Pc[:, 2]) * LXZ
    pole_fds = pole_frames(qs.min(), qs.max())
    shadow_fds = set(fds)          # every drawing (the dangling feet and the head drift move the shadow)
    jobs = [(fd, "lit", fd in shadow_fds) for fd in fds] + [(fd, "pole", False) for fd in fds if fd in pole_fds]
    print("jobs", len(jobs), "pole drawings", sorted(fd for fd in fds if fd in pole_fds), "phone rot",
          np.round(PHONE_ROT, 1), flush=True)
    boxes = {}
    for job, path, box in core.render_frames(_pre_job, jobs, workers=min(WORKERS, len(jobs)), initializer=_init_pre,
                                             initargs=(secs, pts)):
        boxes[job] = box
    print("robot drawings %.1fs" % (time.time() - t0), flush=True)
    index = {"shadow_fds": sorted(shadow_fds), "pole_fds": sorted(fd for fd in fds if fd in pole_fds)}
    lit_box = boxes[(fds[0], "lit", fds[0] in shadow_fds)]
    print("robot box (perspective, padded)", lit_box, flush=True)
    if keys_only:
        _init_frames(index)
        for f in KEYS:
            core.save_image(os.path.join(P, "review", "%s_f%03d.png" % (OUT, f)), frame(f))
        print("keys %.1fs" % (time.time() - t0))
        return
    keep = set(core.sample_indices(N, 12)) | set(KEYS)
    got = core.render_video(frame, frames, os.path.join(P, "renders", OUT + ".mp4"), workers=WORKERS,
                            initializer=_init_frames, initargs=(index,), keep=keep)
    idx = core.sample_indices(N, 12)
    sheet = core.contact_sheet([got[k] for k in idx], cols=4, thumb_w=480, labels=["f%d" % k for k in idx])
    core.save_image(os.path.join(P, "review", OUT + "_sheet.png"), sheet)
    for f in KEYS:
        core.save_image(os.path.join(P, "review", "%s_f%03d.png" % (OUT, f)), got[f])
    with open(os.path.join(P, "renders", OUT + "_cues.json"), "w") as fh:
        json.dump(cues(), fh, indent=1, ensure_ascii=False)
    print("done %.1fs" % (time.time() - t0))


if __name__ == "__main__":
    main(keys_only="--keys" in sys.argv)
