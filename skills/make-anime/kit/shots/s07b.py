"""S07b - old local train by the sea, summer (4.0 s = 120 f).  Owner: summer shot agent.

The robot sits by the window holding the phone up (the real calendar shows, small).
f0-30 looks at the phone (neutral eyes), f30 the eyes turn into happy arcs with a small head
bounce (on twos), f42 one anticipation drawing, f44-52 the head turns toward the window (overshoot,
antenna follow-through), f54-120 it gazes out with happy eyes.  The train shake moves the whole
frame, pole shadows sweep across on their schedule (they also cut the robot's sunlit side), the
scarf tails flutter in the breeze from the half-open window, the antenna answers the rail joints.

    .venv/bin/python shots/s07b.py            # renders/S07b_v1.mp4 + cues + review sheet/keys (retired)
    .venv/bin/python shots/s07b.py --keys     # only the 3 key frames
"""
from __future__ import annotations

import json
import math
import os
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
from shots.genkan_common import add_glow  # noqa: E402

F32 = np.float32
ID = "S07b"
OUT = "S07b_v1"               # retired fallback: files S07b_v1.* (official S07b = shots/s07b_v2.py)
N = 120
GLOBAL_START = 1455            # 48.5 s
PRESET = "summer"
WORKERS = 3
SP = os.environ.get("S07_TMP", os.path.join(tempfile.gettempdir(), os.path.basename(P) + "_s07b"))
KEYS = (20, 34, 90)
CALENDAR = os.path.join(P, "assets", "ui", "scene4_calendar-spend.png")

LIGHT = R.Light(direction=(-0.785, 0.55, 0.285), key="#FFF6DC", key_tint=0.65, key_gain=1.05, shadow="#5C6FA0",
                shadow_tint=0.30)
LIGHT_POLE = replace(LIGHT, threshold=2.0, head_threshold=2.0)     # everything in shadow (pole passing)
# robot frame axes expressed in the train frame (robot faces frame left, turned ~28 deg to the aisle)
O_T = np.array([0.52, 0.0, 1.10])
X_R = np.array([0.469, 0.0, -0.883])
Z_R = np.array([-0.883, 0.0, -0.469])

# ------------------------------------------------------------------ animation


def _ease(u):
    u = min(1.0, max(0.0, u))
    return u * u * (3 - 2 * u)


HEAD_KEYS = [  # frame, (pitch, yaw, roll) of the head; torso yaw
    (0, (14.0, -3.0, 3.0), 0.0),
    (30, (14.0, -3.0, 3.0), 0.0),
    (32, (8.5, -3.0, 4.5), 0.0),       # happy pop
    (34, (15.5, -3.0, 2.5), 0.0),      # overshoot down
    (36, (12.8, -3.0, 3.6), 0.0),
    (38, (14.0, -3.0, 3.0), 0.0),
    (42, (16.5, 3.0, 4.5), 0.0),       # anticipation: dip + counter-turn (one drawing)
    (44, (9.0, -7.0, 0.0), -1.0),
    (48, (-1.5, -19.0, -5.0), -4.0),
    (50, (-3.5, -22.5, -6.0), -5.5),   # overshoot
    (52, (-1.2, -18.5, -4.6), -4.6),
    (54, (-2.0, -20.0, -5.0), -5.0),
    (120, (-2.0, -20.0, -5.0), -5.0),
]


def head_at(fd):
    for (fa, ha, ta), (fb, hb, tb) in zip(HEAD_KEYS[:-1], HEAD_KEYS[1:]):
        if fd <= fb:
            u = _ease((fd - fa) / max(1.0, fb - fa))
            h = tuple(a + (b - a) * u for a, b in zip(ha, hb))
            return h, ta + (tb - ta) * u
    return HEAD_KEYS[-1][1], HEAD_KEYS[-1][2]


PHONE_ROT = (-34.0, 44.0, 0.0)   # PHONE_UP turned toward the aisle camera so the real calendar reads (cheat)
PHONE = dict(kind="phone", attach="torso", offset=R.PHONE_UP["offset"], rot=PHONE_ROT)


def pose_hold_phone():
    """pose_sit_hold_phone_up() with the phone turned ~44 deg toward the camera (mittens re-aimed)."""
    p = R.pose_sit_step(SU.SEAT_Y)
    p.set("torso", pitch=3)
    p.set("neck", pitch=4)
    p.set("head", pitch=14, yaw=-3, roll=3)
    W = p.fk()
    Rt, tt = W["torso"]
    off = np.array(PHONE["offset"])
    Rph = R.euler(*PHONE_ROT)
    for s, sx in (("L", 1), ("R", -1)):
        edge = off + Rph @ np.array([0.052 * sx, -0.020, -0.012])
        p.reach(s, tt + Rt @ edge, pole=Rt @ np.array([0.9 * sx, -0.4, -0.3]))
        p.set("wrist_" + s, pitch=-10, yaw=-55, roll=-8)
    return p


def pose_at(fd):
    p = pose_hold_phone()
    (hp, hy, hr), ty = head_at(fd)
    if fd >= 54:       # gentle life in the hold: tiny tilt drift
        hr += 0.8 * math.sin(2 * math.pi * 0.35 * fd / 30.0)
    p.set("head", pitch=hp, yaw=hy, roll=hr)
    p.set("torso", pitch=3, yaw=ty)
    return p


def face_at(fd):
    if fd < 30:
        return R.Face("neutral", look=(0.0, -0.35), screen_on=True)
    if fd < 32:
        return R.Face("neutral", mix_to="happy", mix=0.5, look=(0.0, -0.2), screen_on=True)
    if fd < 44:
        return R.Face("happy", look=(0.0, -0.15), screen_on=True)
    return R.Face("happy", look=(-0.25, 0.15), screen_on=True)


def drawing_frames():
    return [f for f in range(0, N, 2)]


def bump_dy(t):
    """Vertical rail-joint jolt (m) the robot body feels (same schedule as SU.train_shake)."""
    dx, dy = SU.train_shake(t)
    return -dy * 0.0025


def secondaries():
    """Antenna + scarf for every drawing frame: spring lag of the head (incl. rail jolts)."""
    fds = drawing_frames()
    pts, Rs = [], []
    for f in range(N):
        fd = (f // 2) * 2
        W = pose_at(fd).fk()
        Rh, th = W["head"]
        pts.append(th + np.array([0.0, bump_dy(f / 30.0), 0.0]))
        Rs.append(Rh)
    lag = R.spring_lag(np.array(pts), stiffness=48.0, damping=6.0)
    out = {}
    for fd in fds:
        t = fd / 30.0
        base = R.Secondary(scarf_wind=(0.55, 0.05, -0.12), scarf_phase=2 * math.pi * 1.3 * t, scarf_flutter=0.34)
        out[fd] = R.lag_to_secondary(lag[fd], Rs[fd], gain_antenna=380.0, gain_scarf=3.0, base=base)
    return out

# ------------------------------------------------------------------ robot jobs (workers)

_W = {}


def _init_pre(layout, secs, pts):
    _W["layout"] = layout
    c = layout["robot"]["camera"]
    _W["cam"] = R.Camera(scale=c["scale"], target=tuple(c["target"]), center=tuple(c["center"]),
                         size=(SU.TW, SU.TH), yaw=c["yaw"], pitch=c["pitch"])
    _W["secs"] = secs
    _W["pts"] = pts
    _W["cal"] = core.load_image(CALENDAR)[..., :3]


def _light_cam(light, px_per_m=420.0, half=1.6):
    Ld = np.asarray(light.direction, np.float64); Ld /= np.linalg.norm(Ld)
    yaw = math.degrees(math.atan2(Ld[0], Ld[2])); pitch = math.degrees(math.asin(float(np.clip(Ld[1], -1, 1))))
    n = int(2 * half * px_per_m)
    return R.Camera(scale=px_per_m, target=(0.0, 0.75, 0.0), center=(n / 2.0, n / 2.0), size=(n, n), yaw=yaw,
                    pitch=pitch)


def cast_shadow(pose, sec, pts):
    """Robot shadow on the interior surfaces (H,W) 0..1 (depth test in light space)."""
    lc = _light_cam(LIGHT)
    fl = R.render(pose, lc, replace(LIGHT, cast=False), face=R.Face("happy"), sec=sec, props=[R.Prop(**PHONE)],
                  drawing_index=0, ss=1)
    A = fl.alpha.astype(F32)
    D = np.where(np.isfinite(fl.depth), fl.depth, 1e6).astype(F32)
    ok = np.isfinite(pts[..., 0])
    pz = np.nan_to_num(pts, nan=-50.0)
    d = pz - O_T
    Q = np.stack([d @ X_R, pz[..., 1], d @ Z_R], -1)
    uv = lc.project(Q.reshape(-1, 3)).reshape(Q.shape[:2] + (2,))
    dep = lc.depth_of(Q.reshape(-1, 3)).reshape(Q.shape[:2])
    u = uv[..., 0].astype(F32) - 0.5; v = uv[..., 1].astype(F32) - 0.5
    a = cv2.remap(A, u, v, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=0)
    Dm = cv2.erode(D, np.ones((3, 3), np.uint8))
    dr = cv2.remap(Dm, u, v, cv2.INTER_NEAREST, borderMode=cv2.BORDER_CONSTANT, borderValue=1e6)
    sh = np.nan_to_num(a * (dep > dr + 0.03) * ok).astype(F32)
    sh = cv2.GaussianBlur(sh, (0, 0), 1.4)
    sh = np.clip((sh - 0.25) / 0.5, 0, 1)
    return cv2.GaussianBlur(sh, (0, 0), 1.0).astype(F32)


def paste_screen(rgba, fr, cal):
    """Warp the real calendar screenshot into the phone display (lit)."""
    q = fr.anchors.get("phone_screen")
    m = fr.masks.get("phone_screen")
    if q is None or m is None or m.max() <= 0:
        return rgba
    q = np.asarray(q, np.float32)
    h, w = cal.shape[:2]
    src = np.array([[0, 0], [w, 0], [w, h], [0, h]], np.float32)
    Hm = cv2.getPerspectiveTransform(src, q)
    ys, xs = np.nonzero(m > 0.01)
    x0, x1, y0, y1 = xs.min() - 2, xs.max() + 3, ys.min() - 2, ys.max() + 3
    Tm = np.array([[1, 0, -x0], [0, 1, -y0], [0, 0, 1]], np.float64) @ Hm
    small = cv2.resize(cal, (max(8, int(w / 6)), max(8, int(h / 6))), interpolation=cv2.INTER_AREA)
    Tm = Tm @ np.diag([w / small.shape[1], h / small.shape[0], 1.0])
    warped = cv2.warpPerspective(small, Tm, (x1 - x0, y1 - y0), flags=cv2.INTER_AREA, borderMode=cv2.BORDER_REPLICATE)
    mm = m[y0:y1, x0:x1, None]
    sub = rgba[y0:y1, x0:x1, :3]
    rgba[y0:y1, x0:x1, :3] = sub * (1 - mm) + np.clip(warped * 1.04, 0, 1) * mm
    return rgba


def _pre_job(job):
    fd, variant, want_shadow = job
    pose = pose_at(fd)
    sec = _W["secs"][fd]
    light = LIGHT if variant == "lit" else LIGHT_POLE
    fr = R.render(pose, _W["cam"], light, face=face_at(fd), sec=sec, props=[R.Prop(**PHONE)],
                  drawing_index=fd // 2)
    x0, y0, x1, y1 = fr.bbox
    rgba = paste_screen(fr.rgba.copy(), fr, _W["cal"])
    crop = (x0, y0, rgba[y0:y1, x0:x1].astype(np.float16), fr.emissive[y0:y1, x0:x1].astype(np.float16))
    sh = cast_shadow(pose, sec, _W["pts"]).astype(np.float16) if want_shadow else None
    return job, crop, sh

# ------------------------------------------------------------------ frames


def _init_frames(npz_path):
    _W["T"] = SU.load_train()
    Z = np.load(npz_path)
    jobs = json.loads(str(Z["jobs"]))
    _W["crop"] = {}
    _W["shadow"] = {}
    for i, (fd, variant, ws) in enumerate(jobs):
        _W["crop"][(fd, variant)] = (int(Z["x0_%d" % i]), int(Z["y0_%d" % i]), Z["rgba_%d" % i], Z["emi_%d" % i])
        if ws:
            _W["shadow"][fd] = Z["sh_%d" % i]


def _nearest_shadow(fd):
    ks = sorted(_W["shadow"].keys())
    best = min(ks, key=lambda k: abs(k - fd))
    return _W["shadow"][best]


def frame(f):
    T = _W["T"]
    t = f / core.FPS
    fd = (f // 2) * 2
    out = SU.window_frame(T, t)
    it = SU.interior_frame(T, t)
    rs = _nearest_shadow(fd).astype(F32)
    rgb = it[..., :3] + (T["interior_nosun"] - it[..., :3]) * (rs * 0.92)[..., None]
    a = it[..., 3:4]
    img = out * (1 - a) + rgb * a
    band = SU.pole_band(T, t)
    x0, y0, rr, ee = _W["crop"][(fd, "lit")]
    rr = rr.astype(F32); ee = ee.astype(F32)
    h, w = rr.shape[:2]
    bb = band[y0:y0 + h, x0:x0 + w]
    if (fd, "pole") in _W["crop"] and bb.max() > 0.01:
        _, _, rp, ep = _W["crop"][(fd, "pole")]
        k = (bb * 0.85)[..., None]
        rr = np.concatenate([rr[..., :3] + (rp[..., :3].astype(F32) - rr[..., :3]) * k, rr[..., 3:]], -1)
    ra = rr[..., 3:4]
    sub = img[y0:y0 + h, x0:x0 + w]
    img[y0:y0 + h, x0:x0 + w] = sub * (1 - ra) + rr[..., :3] * ra
    emi = np.zeros_like(img)
    emi[y0:y0 + h, x0:x0 + w] = ee
    img = add_glow(img, emi, 0.22, 0.08)
    fr_ = T["front"]
    img = img * (1 - fr_[..., 3:4]) + fr_[..., :3] * fr_[..., 3:4]
    dx, dy = SU.train_shake(t)
    img = core.view_crop(img, 960 - dx, 540 - dy, 1.006)
    return core.to_uint8(fx.finish(img, PRESET, GLOBAL_START + f))

# ------------------------------------------------------------------ main


def cues():
    ev = [{"frame": 30, "sfx": "robot_beep_happy"}, {"frame": 42, "sfx": "servo_whirr_1"}]
    return {"shot": ID, "fps": core.FPS, "frames": N, "global_start_frame": GLOBAL_START, "events": ev,
            "notes": "ambience: train_interior_loop (rail joints inside it; visual jolts at t=0.55+2.08k s, "
                     "+0.16 s second bogie).  Happy eyes f30 (head pop 32-38), head turn: anticipation f42, swing "
                     "f44-50, settle f54.  Pole shadows sweep the interior at f26-36 and f72-82."}


def band_hits_robot(T, bbox):
    x0, y0, x1, y1 = bbox
    hits = set()
    for f in range(N):
        b = SU.pole_band(T, f / core.FPS)[y0:y1, x0:x1]
        if b.max() > 0.01:
            hits.add((f // 2) * 2)
    return hits


def main(keys_only=False):
    t0 = time.time()
    T = SU.load_train()
    lay = T["layout"]
    os.makedirs(SP, exist_ok=True)
    pts = SU.train_surface_points()
    secs = secondaries()
    frames = list(KEYS) if keys_only else list(range(N))
    fds = sorted({(f // 2) * 2 for f in frames})
    bbox = lay["robot"]["bbox_px"]
    pole_fds = band_hits_robot(T, (bbox[0] - 30, bbox[1] - 30, bbox[2] + 30, bbox[3] + 30))
    shadow_fds = {0, 120 - 2} | {fd for fd in range(28, 58, 2)} if not keys_only else set(fds)
    jobs = [(fd, "lit", fd in shadow_fds) for fd in fds] + [(fd, "pole", False) for fd in fds if fd in pole_fds]
    print("jobs", len(jobs), "pole drawings", sorted(pole_fds), flush=True)
    res = list(core.render_frames(_pre_job, jobs, workers=min(WORKERS, len(jobs)), initializer=_init_pre,
                                  initargs=(lay, secs, pts)))
    print("robot drawings %.1fs" % (time.time() - t0), flush=True)
    arrs = {"jobs": json.dumps([list(j) for j, _, _ in res])}
    for i, (job, (x0, y0, rgba, emi), sh) in enumerate(res):
        arrs["x0_%d" % i] = np.array(x0); arrs["y0_%d" % i] = np.array(y0)
        arrs["rgba_%d" % i] = rgba; arrs["emi_%d" % i] = emi
        if sh is not None:
            arrs["sh_%d" % i] = sh
    npz = os.path.join(SP, "robot_layers.npz")
    np.savez(npz, **arrs)
    if keys_only:
        _init_frames(npz)
        for f in KEYS:
            core.save_image(os.path.join(P, "review", "%s_f%03d.png" % (OUT, f)), frame(f))
        print("keys %.1fs" % (time.time() - t0))
        return
    keep = set(core.sample_indices(N, 12)) | set(KEYS)
    got = core.render_video(frame, frames, os.path.join(P, "renders", OUT + ".mp4"), workers=WORKERS,
                            initializer=_init_frames, initargs=(npz,), keep=keep)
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
