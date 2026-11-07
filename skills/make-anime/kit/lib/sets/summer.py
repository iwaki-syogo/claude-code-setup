"""summer.py - summer backgrounds for the 'freedom' montage: S07d meadow, S07b train.

Owner: summer BG painter (this file, tools/bg_summer.py, cache/bg/meadow_summer/,
cache/bg/train_summer/, review/summer/).  Everyone else: read-only.

LOAD / COMPOSE  (all float32 sRGB 0..1, straight alpha, deterministic in t)
--------------
    from lib.sets import summer as SU

S07d meadow (canvas 2304x1296, camera = core.view_crop on the canvas):
    L = SU.load_meadow()                 # layers + L['layout'] (cache/bg/meadow_summer/layout.json)
    g = SU.grass_frame(L, t)             # t = seconds since the shot start
      g['back']   (1296,2304,3)  sky, cumulonimbus, sea (+glitter), islands, field with wind waves,
                                 tree trunk, crown (slight sway).  Everything BEHIND the robot.
      g['front']  (1296,2304,4)  grass tufts on the robot's ground line + near blades (on twos).
      g['dapple'] (1296,2304)    1 = sun, 0 = leaf shadow, moving with the crown.
    robot_rgb *= SU.dapple_tint(g['dapple'])  -> composite: back, robot (+bird), front
    -> core.view_crop(img, cx, cy, zoom)  (layout['camera'] has a suggested push) -> fx.finish(.., 'summer', i)

S07b train (interior 1920x1080, static camera, exterior strips 8000x700, tileable):
    T = SU.load_train()
    out = SU.window_frame(T, t)          # (1080,1920,3) the outside, for the window holes
    img = SU.interior_frame(T, t)        # (1080,1920,4) interior with the pole-shadow flicker applied
    frame = core.over(out, img)          # glass = alpha ~0.2 tint, open window = alpha 0
    robot: dim its sun-lit cels by SU.pole_band(T, t) (H,W 0..1, 1 = shadow of a passing pole)
    then core.over(frame, T['front'])    # hanging straps (in front of everything)
    SU.train_shake(t) -> (dx, dy) px for the tiny rail vibration (apply to the whole frame).

LAYOUT KEYS (layout.json)
-------------------------
meadow: canvas, horizon_y, crest_y_at, ground_camera{focal_px, cam_height_m, vp_x} (ground_XZ()/ground_px()),
  sun_dir_image (x right, y down, z to viewer; upper right), tree{trunk_base_px, crown_ellipse_px},
  camera{start, end} suggested push (view_crop cx, cy, zoom), shade_mult,
  robot{pose, camera{scale,target,center,size,yaw=90,pitch=14} (lib.robot.Camera on the CANVAS),
        px_per_m, bbox_px, ground_line_y, head_px, feet_px, chest_px (dial), chest_top_px (bird's feet),
        anchors_px{...}, light{direction,key,shadow}}.
train: canvas, strip, camera{pos_m, focal_px, cx, cy}, horizon_y, strip_to_screen_dy, windows{X: quad},
  window_main_px (TL,TR,BR,BL), window_open_y_m / glass_y_m, sun_dir_world, seat_m, seat_px,
  px_per_m_at_robot, speeds_px_s, poles{strip_x, dist_outside_wall_m, speed_m_s, pole_q_range_m},
  straps[{pivot_px, ring_px}], robot{pose, camera{... yaw=62, pitch=6}, bbox_px, phone_screen_px (TL,TR,BR,BL),
  phone_center_px, anchors_px, light}.
"""
from __future__ import annotations

import json
import math
import os
import sys

import numpy as np
import cv2

_P = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _P not in sys.path:
    sys.path.insert(0, _P)
from lib import core, paint  # noqa: E402

F32 = np.float32
C = core.hex_rgb

MEADOW, TRAIN = "meadow_summer", "train_summer"
MW, MH = 2304, 1296
TW, TH = 1920, 1080
SW, SH = 8000, 700

# ============================================================== small utils

def _blur(a, s):
    return cv2.GaussianBlur(a, (0, 0), float(s)) if s > 0 else a


def _n01(hw, scale, seed, octaves=3, aniso=(1.0, 1.0)):
    n = paint.noise(hw, scale, seed, octaves, aniso=aniso)
    return (n / (n.std() + 1e-6)).astype(F32)


def _norm3(v):
    v = np.asarray(v, np.float64)
    return v / np.linalg.norm(v)


def _mix(a, b, t):
    t = np.asarray(t, F32)
    if t.ndim == 2:
        t = t[..., None]
    return (a + (np.asarray(b, F32) - a) * t).astype(F32)


def stamp(rgb, alpha, brush, xs, ys, angs, cols, ops, seed=0):
    """Stamp brush strokes with per-stroke colour; also accumulates coverage into `alpha`
    (so strokes may extend a layer's silhouette - leafy / grassy edges)."""
    Hh, Ww = rgb.shape[:2]
    n = len(xs)
    if n == 0:
        return
    ai = (np.round((np.degrees(angs) % 360.0) / 360.0 * brush.angles).astype(int)) % brush.angles
    var = core.rng("stamp", seed).integers(0, brush.variants, n)
    for i in range(n):
        st, ox, oy = brush.stamps[var[i]][ai[i]]
        h, w = st.shape
        px = int(xs[i] + ox); py = int(ys[i] + oy)
        qx0, qy0 = max(0, px), max(0, py)
        qx1, qy1 = min(Ww, px + w), min(Hh, py + h)
        if qx1 <= qx0 or qy1 <= qy0:
            continue
        a = st[qy0 - py:qy1 - py, qx0 - px:qx1 - px] * ops[i]
        sub = rgb[qy0:qy1, qx0:qx1]
        sub += a[..., None] * (cols[i] - sub)
        if alpha is not None:
            sa = alpha[qy0:qy1, qx0:qx1]
            sa += a * (1.0 - sa)


def _paste(dst, rgb, a, x0, y0, wrap_w=None):
    """Composite a local (rgb, a) at (x0, y0) into dst (H,W,3) in place.  wrap_w: horizontal wrap."""
    h, w = a.shape
    xs = [x0] if wrap_w is None else [x0, x0 - wrap_w, x0 + wrap_w]
    for xx in xs:
        X0, Y0 = max(0, xx), max(0, y0)
        X1, Y1 = min(dst.shape[1], xx + w), min(dst.shape[0], y0 + h)
        if X1 <= X0 or Y1 <= Y0:
            continue
        sa = a[Y0 - y0:Y1 - y0, X0 - xx:X1 - xx, None]
        dst[Y0:Y1, X0:X1, :3] += (rgb[Y0 - y0:Y1 - y0, X0 - xx:X1 - xx] - dst[Y0:Y1, X0:X1, :3]) * sa


def _paste_alpha(dst_a, a, x0, y0, wrap_w=None):
    h, w = a.shape
    xs = [x0] if wrap_w is None else [x0, x0 - wrap_w, x0 + wrap_w]
    for xx in xs:
        X0, Y0 = max(0, xx), max(0, y0)
        X1, Y1 = min(dst_a.shape[1], xx + w), min(dst_a.shape[0], y0 + h)
        if X1 <= X0 or Y1 <= Y0:
            continue
        s = a[Y0 - y0:Y1 - y0, X0 - xx:X1 - xx]
        dst_a[Y0:Y1, X0:X1] = s + dst_a[Y0:Y1, X0:X1] * (1 - s)


def _seam_wrap(img, period, blend):
    """img width = period + blend.  Cross-fade the overhang into the start -> tileable."""
    out = img[:, :period].copy()
    ramp = np.linspace(0, 1, blend, dtype=F32)
    sh = (1, blend) + (1,) * (img.ndim - 2)
    r = ramp.reshape(sh)
    out[:, :blend] = img[:, period:period + blend] * (1 - r) + img[:, :blend] * r
    return out

# ======================================================= cumulus (spheres)

def cumulus_spheres(seed, towers, kids=((0.50, 0.34, 8), (0.46, 0.28, 5)), under=0.35):
    """Cauliflower cloud as a union of 3-D spheres (x, y, r, z; image px, z toward viewer).
    towers: list of dict(x, base, top, wb, wt, n, lean).  Each tower = big spheres stacked from
    base to top; `kids` adds generations of smaller bubbles on the upper / outer surface."""
    r = core.rng("cumulus", seed)
    S = []
    for T in towers:
        n = int(T.get("n", 8))
        for k in range(n):
            u = (k + r.uniform(0.1, 0.9)) / n
            y = T["base"] + (T["top"] - T["base"]) * u
            hw = T["wb"] + (T["wt"] - T["wb"]) * u
            rad = hw * r.uniform(0.58, 0.78)
            x = T["x"] + T.get("lean", 0.0) * u + r.uniform(-0.32, 0.32) * hw
            S.append([x, y + rad * 0.30, rad, r.uniform(-0.05, 0.2) * rad])
    parents = [s for s in S]
    for (hi, lo, nk) in kids:
        new = []
        for (x, y, rad, z) in parents:
            for _ in range(nk):
                th = r.uniform(-math.pi, math.pi)
                dx, dy = math.cos(th), math.sin(th)
                if dy > 0.25:                                  # few bubbles underneath
                    dy = -dy if r.uniform() > under else dy * 0.4
                dz = r.uniform(0.05, 1.0)
                v = np.array([dx, dy, dz]); v /= np.linalg.norm(v)
                rc = rad * r.uniform(lo, hi)
                d = rad * r.uniform(0.72, 0.95)
                new.append([x + v[0] * d, y + v[1] * d, rc, z + v[2] * d])
        S += new
        parents = new
    return np.array(S, F32)


def sphere_union(S, x0, y0, w, h):
    """Front surface height and silhouette signed distance (px, >0 inside) of a sphere union."""
    hgt = np.full((h, w), -1e9, F32)
    sd = np.full((h, w), -1e3, F32)
    order = np.argsort(-S[:, 2])            # big first (cheap max)
    for i in order:
        x, y, rad, z = [float(v) for v in S[i]]
        xa, xb = max(0, int(x - rad - x0) - 2), min(w, int(x + rad - x0) + 3)
        ya, yb = max(0, int(y - rad - y0) - 2), min(h, int(y + rad - y0) + 3)
        if xb <= xa or yb <= ya:
            continue
        yy = (np.arange(ya, yb, dtype=F32) + y0 + 0.5 - y)[:, None]
        xx = (np.arange(xa, xb, dtype=F32) + x0 + 0.5 - x)[None, :]
        d2 = xx * xx + yy * yy
        s = rad - np.sqrt(d2)
        cap = np.where(s > 0, np.sqrt(np.maximum(rad * rad - d2, 0)) + z, -1e9).astype(F32)
        np.maximum(hgt[ya:yb, xa:xb], cap, out=hgt[ya:yb, xa:xb])
        np.maximum(sd[ya:yb, xa:xb], s, out=sd[ya:yb, xa:xb])
    return hgt, sd


def paint_cumulus(S, seed, light, palette, top_y, base_y, haze_rgb=None, haze_from=None,
                  brush=(26, 9), pad=24, edge_soft=1.6, big_sigma=None):
    """Shade + brush a sphere-union cloud.  Returns (rgb, alpha, (x0, y0)) local.
    Soft-but-defined: stepped tones with soft transitions, crisp lit edges, softer shadow edges."""
    x0 = int(np.floor((S[:, 0] - S[:, 2]).min())) - pad
    y0 = int(np.floor((S[:, 1] - S[:, 2]).min())) - pad
    x1 = int(np.ceil((S[:, 0] + S[:, 2]).max())) + pad
    y1 = int(np.ceil((S[:, 1] + S[:, 2]).max())) + pad
    w, h = x1 - x0, y1 - y0
    hgt, sd = sphere_union(S, x0, y0, w, h)
    rmed0 = float(np.median(S[:, 2]))
    wa = max(1.5, rmed0 * 0.12)
    wx = _n01((h, w), max(6.0, rmed0 * 0.9), (seed, "wx"), 3) * wa
    wy = _n01((h, w), max(6.0, rmed0 * 0.9), (seed, "wy"), 3) * wa
    gyy, gxx = np.mgrid[0:h, 0:w].astype(F32)
    hgt = cv2.remap(hgt, gxx + wx, gyy + wy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    sd = cv2.remap(sd, gxx + wx, gyy + wy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    inside = (sd > 0).astype(F32)
    hz = np.where(hgt > -1e8, hgt, 0.0).astype(F32)
    rmed = float(np.median(S[:, 2]))
    hs = _blur(hz, max(1.5, rmed * 0.10))
    gy, gx = np.gradient(hs)
    nl = np.sqrt(gx * gx + gy * gy + 1.0)
    Lv = _norm3(light).astype(F32)
    ndl = (-gx * Lv[0] - gy * Lv[1] + Lv[2]) / nl
    wrap = np.clip((ndl + 0.25) / 1.25, 0, 1)
    bs = big_sigma or max(8.0, (y1 - y0) * 0.07)
    hb = _blur(hz, bs)
    gyb, gxb = np.gradient(hb)
    nlb = np.sqrt(gxb * gxb + gyb * gyb + 1.0)
    big = np.clip(((-gxb * Lv[0] - gyb * Lv[1] + Lv[2]) / nlb + 0.15) / 1.15, 0, 1)
    cs = max(3.0, rmed * 0.35)
    cav = np.clip((_blur(hz, cs) - hz) / (cs * 1.4), 0, 1)
    yy = (np.arange(h, dtype=F32) + y0)[:, None]
    vert = np.clip((base_y - yy) / max(1.0, base_y - top_y), 0, 1)
    tone = 0.50 * wrap + 0.34 * big + 0.20 * vert - 0.60 * cav - 0.04
    nz = _n01((h, w), max(6.0, rmed * 0.25), (seed, "tn"))
    tone = np.clip(tone + nz * 0.025, 0, 1).astype(F32)
    rgb = paint.ramp(tone, (0.30, 0.47, 0.66), palette, soft=0.07)
    # brush texture following the forms (strokes run along the bubble contours)
    ang = np.arctan2(gyb, gxb) + np.pi / 2
    br = paint.Brush(brush[0], brush[1], (seed, "cb"), variants=5, angles=24, dry=0.2, taper=0.45,
                     bend=0.18, softness=0.9)
    paint.brush_pass(rgb, rgb.copy(), inside, br, (seed, "cbp"), density=0.75, angle=ang,
                     angle_jitter=0.25, val_jitter=0.010, temp_jitter=0.006, sat_jitter=0.02,
                     opacity=(0.35, 0.7), sample_blur=1.0)
    # lit-top highlight dabs: crisp warm-white on the brightest bubble tops
    hi = (tone > 0.80).astype(F32) * inside
    if hi.sum() > 50:
        br2 = paint.Brush(max(8, brush[0] * 0.55), max(4, brush[1] * 0.6), (seed, "ch"), variants=4,
                          angles=24, dry=0.15, taper=0.5, softness=0.8)
        paint.brush_pass(rgb, _mix(rgb, palette[-1], 0.6), hi, br2, (seed, "chp"), density=0.35,
                         angle=ang, angle_jitter=0.3, val_jitter=0.006, opacity=(0.5, 0.8))
    # silhouette: AA from the signed distance; shadow-side edges softer than lit edges
    a = np.clip(sd / 1.1 + 0.5, 0, 1).astype(F32)
    soft = _blur(a, edge_soft * 2.2)
    a = _mix(a[..., None], soft[..., None], np.clip(1.0 - tone * 1.6, 0, 1) * 0.75)[..., 0]
    a = np.minimum(a, np.clip(soft * 1.6, 0, 1)) if edge_soft > 0 else a
    if haze_rgb is not None:
        hf = base_y - 140 if haze_from is None else haze_from
        k = np.clip((yy - hf) / max(1.0, base_y - hf), 0, 1) ** 1.3
        rgb = _mix(rgb, haze_rgb, (k * 0.80)[:, :] * np.ones((1, w), F32))
        a = a * (1.0 - 0.55 * np.clip((yy - base_y + 30) / 60.0, 0, 1))
    return rgb.astype(F32), a.astype(F32), (x0, y0)

# ========================================================== tree helpers

def paint_tubes(hw, tubes, light, palette, stops=(0.30, 0.52, 0.74), seed=0, rgb=None, alpha=None):
    """Branches / trunks as shaded tubes.  tubes = list of (pts (N,2), widths (N,)).
    Cylindrical normal across the width -> stepped bark tones (palette deep..light)."""
    Hh, Ww = hw
    if rgb is None:
        rgb = np.zeros((Hh, Ww, 3), F32)
    if alpha is None:
        alpha = np.zeros((Hh, Ww), F32)
    Lv = _norm3(light).astype(F32)
    tone_img = np.zeros((Hh, Ww), F32)
    for ti, (pts, wid) in enumerate(tubes):
        pts = np.asarray(pts, np.float64); wid = np.asarray(wid, np.float64)
        seg = np.hypot(*np.diff(pts, axis=0).T)
        Ls = np.concatenate([[0], np.cumsum(seg)])
        n = max(2, int(Ls[-1] / 5) + 1)
        s = np.linspace(0, Ls[-1], n)
        P = np.stack([np.interp(s, Ls, pts[:, 0]), np.interp(s, Ls, pts[:, 1])], 1)
        Wd = np.interp(s, Ls, wid)
        pad = int(Wd.max()) + 3
        bx0 = max(0, int(P[:, 0].min()) - pad); bx1 = min(Ww, int(P[:, 0].max()) + pad)
        by0 = max(0, int(P[:, 1].min()) - pad); by1 = min(Hh, int(P[:, 1].max()) + pad)
        if bx1 <= bx0 or by1 <= by0:
            continue
        best = np.full((by1 - by0, bx1 - bx0), 9.0, F32)
        ubest = np.zeros_like(best); px_ = np.zeros_like(best); py_ = np.zeros_like(best)
        for i in range(n - 1):
            p0, p1 = P[i], P[i + 1]
            w0, w1 = Wd[i] / 2, Wd[i + 1] / 2
            d = p1 - p0; L2 = d @ d + 1e-9
            sx0 = max(bx0, int(min(p0[0], p1[0]) - max(w0, w1)) - 2); sx1 = min(bx1, int(max(p0[0], p1[0]) + max(w0, w1)) + 3)
            sy0 = max(by0, int(min(p0[1], p1[1]) - max(w0, w1)) - 2); sy1 = min(by1, int(max(p0[1], p1[1]) + max(w0, w1)) + 3)
            if sx1 <= sx0 or sy1 <= sy0:
                continue
            yy, xx = np.mgrid[sy0:sy1, sx0:sx1].astype(F32) + 0.5
            t = np.clip(((xx - p0[0]) * d[0] + (yy - p0[1]) * d[1]) / L2, 0, 1)
            cx = p0[0] + d[0] * t; cy = p0[1] + d[1] * t
            perp = np.array([-d[1], d[0]]) / math.sqrt(L2)
            sgn = (xx - cx) * perp[0] + (yy - cy) * perp[1]
            dist = np.hypot(xx - cx, yy - cy)
            wl = w0 + (w1 - w0) * t
            u = dist / np.maximum(wl, 1e-3)
            sub = best[sy0 - by0:sy1 - by0, sx0 - bx0:sx1 - bx0]
            m = u < sub
            sub[m] = u[m]
            ubest[sy0 - by0:sy1 - by0, sx0 - bx0:sx1 - bx0][m] = np.sign(sgn[m]) * u[m]
            px_[sy0 - by0:sy1 - by0, sx0 - bx0:sx1 - bx0][m] = perp[0]
            py_[sy0 - by0:sy1 - by0, sx0 - bx0:sx1 - bx0][m] = perp[1]
        cov = np.clip((1.0 - best) * np.maximum(Wd.mean() / 2, 1.0) / 1.0 + 0.5, 0, 1)
        cov = np.where(best < 1.0 + 1.5 / max(Wd.mean() / 2, 1.0), cov, 0).astype(F32)
        uu = np.clip(ubest, -1, 1)
        nz = np.sqrt(np.maximum(1 - uu * uu, 0))
        ndl = uu * px_ * Lv[0] + uu * py_ * Lv[1] + nz * Lv[2]
        tone = np.clip(0.5 + 0.62 * ndl - 0.25 * np.abs(uu) ** 4, 0, 1)
        nzf = _n01(tone.shape, 9, (seed, ti, "bark"), 2, aniso=(1, 3))
        col = paint.ramp(tone, stops, palette, soft=0.05, noise_field=nzf, noise_amt=0.04)
        sub = rgb[by0:by1, bx0:bx1]
        sub += (col - sub) * cov[..., None]
        sa = alpha[by0:by1, bx0:bx1]
        sa += cov * (1 - sa)
        tsub = tone_img[by0:by1, bx0:bx1]
        tsub += (tone - tsub) * cov
    return rgb, alpha, tone_img


def _branch(p0, ang_deg, length, w0, w1, bend, seed, n=9):
    r = core.rng("branch", seed)
    pts = [np.array(p0, np.float64)]
    a = math.radians(ang_deg)
    step = length / (n - 1)
    for i in range(1, n):
        a += math.radians(bend) / n + r.normal(0, 0.10)
        pts.append(pts[-1] + step * np.array([math.cos(a), math.sin(a)]))
    wid = np.linspace(w0, w1, n) * (1 + r.normal(0, 0.04, n))
    return np.array(pts), wid

# ================================================================= MEADOW

M_HORIZON = 560.0
M_FOCAL = 1780.0
M_CAM_H = 0.92                       # camera height over the meadow (m)
M_VPX = 1152.0
SUN_M = (0.58, -0.62, 0.53)          # image-space light (x right, y DOWN, z toward viewer)
SKY_TOP, SKY_HOR = C("#4FA3E0"), C("#BFE3F5")
SEA = C("#3F86C4")
SHADE_MULT = np.array([0.50, 0.60, 0.76], F32)       # meadow sun -> leaf-shade colour transform
SHADE_LIFT = np.array([0.020, 0.045, 0.095], F32)


def crest_y(x):
    x = np.asarray(x, np.float64)
    return 716.0 - 0.020 * x + 9.0 * np.sin(x / 290.0 + 0.6) + 4.0 * np.sin(x / 83.0 + 1.9) \
        - 26.0 * np.exp(-((x - 260.0) / 360.0) ** 2)


def ground_XZ(x, y):
    """Screen px -> ground coords (X right, Z depth) in meters (meadow camera)."""
    dy = np.maximum(np.asarray(y, np.float64) - M_HORIZON, 1.0)
    Z = M_CAM_H * M_FOCAL / dy
    X = (np.asarray(x, np.float64) - M_VPX) * Z / M_FOCAL
    return X, Z


def ground_px(X, Z):
    return M_VPX + X * M_FOCAL / Z, M_HORIZON + M_CAM_H * M_FOCAL / Z


def _meadow_sky(seed):
    H, W = MH, MW
    yy, xx = np.mgrid[0:H, 0:W].astype(F32)
    t = np.clip(yy / M_HORIZON, 0, 1) ** 1.55
    sky = SKY_TOP + (SKY_HOR - SKY_TOP) * t[..., None]
    # paler near the (off-frame, upper right) sun, deeper upper left
    sunfall = np.exp(-(((xx - 2500) / 1500.0) ** 2 + ((yy + 300) / 900.0) ** 2))
    sky = _mix(sky, C("#D4ECF8"), sunfall * 0.35)
    sky = _mix(sky, C("#3E8FD4"), np.clip(1 - xx / 1400, 0, 1) * np.clip(1 - yy / 450, 0, 1) * 0.25)
    var = _n01((H, W), 260, (seed, "skyv"))
    sky = sky * (1 + var[..., None] * 0.012)
    br = paint.Brush(140, 30, (seed, "skyb"), variants=5, angles=36, dry=0.25, taper=0.5, bend=0.06, softness=0.9)
    m = (yy < M_HORIZON + 30).astype(F32)
    paint.brush_pass(sky, sky.copy(), m, br, (seed, "skyp"), density=0.6, angle=-0.04, angle_jitter=0.06,
                     val_jitter=0.008, temp_jitter=0.004, sat_jitter=0.015, opacity=(0.4, 0.7), sample_blur=3)
    return sky.astype(F32)


def _meadow_clouds(sky, seed):
    """Cumulonimbus on the right + small fair-weather cumulus."""
    hor_c = C("#CFE8F4")
    pal = [C("#93A3CB"), C("#A9B8D8"), C("#DCE2EF"), C("#FBF8EF")]
    towers = [
        dict(x=1860, base=610, top=170, wb=400, wt=240, n=9, lean=-20),
        dict(x=1800, base=380, top=-40, wb=250, wt=200, n=6, lean=50),
        dict(x=1520, base=610, top=420, wb=210, wt=130, n=5, lean=-30),
        dict(x=2190, base=610, top=300, wb=300, wt=190, n=6, lean=40),
        dict(x=1330, base=610, top=520, wb=140, wt=90, n=3, lean=-10),
    ]
    S = cumulus_spheres((seed, "cb"), towers, kids=((0.52, 0.36, 7), (0.50, 0.36, 3)))
    rgb, a, (x0, y0) = paint_cumulus(S, (seed, "cbp"), SUN_M, pal, top_y=0, base_y=600,
                                     haze_rgb=hor_c, haze_from=430, brush=(30, 11))
    _paste(sky, rgb, a, x0, y0)
    # small cumulus (left, behind the tree, and low ones)
    small = [(240, 470, 150, 60), (620, 505, 120, 45), (980, 520, 95, 38), (1080, 300, 70, 30),
             (420, 300, 90, 35)]
    for i, (cx, cy, wd, ht) in enumerate(small):
        tw = [dict(x=cx, base=cy + ht * 0.4, top=cy - ht * 0.6, wb=wd, wt=wd * 0.6, n=3, lean=0)]
        Sx = cumulus_spheres((seed, "sm", i), tw, kids=((0.5, 0.32, 6), (0.45, 0.28, 3)), under=0.1)
        rgb, a, (x0, y0) = paint_cumulus(Sx, (seed, "smp", i), SUN_M, pal, top_y=cy - ht, base_y=cy + ht * 0.5,
                                         haze_rgb=hor_c, haze_from=cy - ht * 0.2, brush=(18, 7))
        _paste(sky, rgb, a * (0.92 if cy > 400 else 0.85), x0, y0)
    return sky


def _meadow_sea_islands(sky, seed):
    H, W = MH, MW
    yy, xx = np.mgrid[0:H, 0:W].astype(F32)
    y_h = M_HORIZON
    # sea band from horizon to well under the crest
    sea_m = (yy >= y_h).astype(F32)
    d = np.clip((yy - y_h) / 140.0, 0, 1)
    sea = _mix(C("#8EBEDF")[None, None] * np.ones((H, W, 1), F32), SEA, d ** 0.55)
    sea = _mix(sea, C("#79B4E2"), np.exp(-((xx - 1950) / 520.0) ** 2) * (0.35 * (1 - d) + 0.18))
    br = paint.Brush(46, 3.0, (seed, "seab"), variants=5, angles=36, dry=0.3, taper=0.6, bend=0.02)
    paint.brush_pass(sea, sea.copy(), sea_m, br, (seed, "seap"), density=0.9, angle=0.0, angle_jitter=0.02,
                     val_jitter=0.05, temp_jitter=0.01, sat_jitter=0.03, opacity=(0.4, 0.75))
    sky = _mix(sky, sea, sea_m)
    # haze line on the horizon
    sky = _mix(sky, C("#D3EBF5"), np.exp(-((yy - y_h) / 5.0) ** 2) * 0.5)
    # islands (hazy, lit from the right)
    isl = [(-40, 760, 34, 0), (1330, 1680, 20, 1), (1880, 2010, 9, 2), (820, 1010, 12, 3)]
    for (xa, xb, hgt, k) in isl:
        r = core.rng("island", seed, k)
        xs = np.arange(xa, xb, 2.0)
        u = (xs - xa) / (xb - xa)
        prof = np.sin(np.pi * u) ** 0.7 * hgt
        prof *= 1 + 0.25 * np.sin(u * 9 + r.uniform(0, 6)) + 0.12 * np.sin(u * 23 + r.uniform(0, 6))
        prof += np.abs(np.convolve(r.normal(0, 1, len(xs)), np.ones(5) / 5, "same")) * 1.5
        top = y_h + 1.5 - prof
        poly = np.concatenate([np.stack([xs, top], 1), [[xb, y_h + 2], [xa, y_h + 2]]])
        m, bb = paint.poly_mask_local([poly], pad=2, clip_hw=(H, W))
        if m is None:
            continue
        bx0, by0, bx1, by1 = bb
        slope = np.gradient(np.interp(np.arange(bx0, bx1), xs, top))
        lit = np.clip(-slope * 0.6 + 0.5, 0, 1)[None, :] * np.ones((by1 - by0, 1), F32)
        col = _mix(np.broadcast_to(C("#8DAACB"), (by1 - by0, bx1 - bx0, 3)).copy(), C("#A9C2DA"), lit)
        hz = np.clip((np.arange(by0, by1)[:, None] - (y_h - hgt)) / max(hgt, 1), 0, 1)
        col = _mix(col, C("#C3DCEC"), hz * 0.45 + 0.15)
        sub = sky[by0:by1, bx0:bx1]
        sub += (col - sub) * m[..., None]
    return sky


def _sparkle_layers(seed):
    """Two alternating glitter masks on the sea under the sun side."""
    H, W = MH, MW
    out = []
    for k in range(2):
        r = core.rng("glint", seed, k)
        m = np.zeros((H, W), F32)
        n = 330
        xs = r.uniform(600, 2304, n)
        xs = np.where(r.uniform(0, 1, n) < 0.85, r.normal(1960, 190, n), xs)
        ys = M_HORIZON + 3 + (r.uniform(0, 1, n) ** 1.3) * 150
        for x, y in zip(xs, ys):
            L = (1.5 + (y - M_HORIZON) / 150 * 5) * r.uniform(0.6, 1.4)
            v = r.uniform(0.35, 1.0) * np.exp(-((x - 1960) / 330.0) ** 2) ** 0.7
            cv2.line(m, (int(x - L), int(y)), (int(x + L), int(y)), float(v), 1, cv2.LINE_AA)
        out.append(_blur(m, 0.5))
    return out


def _tree_shade_mask(seed):
    """Ground leaf-shadow (1 = shade) with sun flecks, in screen space."""
    H, W = MH, MW
    yy, xx = np.mgrid[0:H, 0:W].astype(F32)
    X, Z = ground_XZ(xx, yy)
    cxg, czg, rxg, rzg = -2.0, 5.2, 2.97, 3.2
    n1 = _n01((H, W), 90, (seed, "sh1"), 3)
    n2 = _n01((H, W), 22, (seed, "sh2"), 2)
    rr = np.sqrt(((X - cxg) / rxg) ** 2 + ((Z - czg) / rzg) ** 2) + n1 * 0.065 + n2 * 0.02
    shade = np.clip((1.0 - rr) / 0.035 + 0.5, 0, 1)
    shade *= (yy > crest_y(xx) - 2).astype(F32)
    # sun flecks inside (ellipses on the ground, foreshortened)
    fl = np.zeros((H, W), F32)
    r = core.rng("flecks", seed)
    for i in range(1500):
        a = r.uniform(0, 2 * np.pi); d = np.sqrt(r.uniform(0.02, 1.0)) ** 0.45
        Xg = cxg + np.cos(a) * d * rxg; Zg = czg + np.sin(a) * d * rzg
        if Zg < 2.0:
            continue
        rad = min(0.055, (r.uniform(0.010, 0.032) + r.uniform(0, 1) ** 6 * 0.05) * (0.7 + 0.9 * d))
        px, py = ground_px(Xg, Zg)
        if not (0 <= px < W and crest_y(px) < py < H + 40):
            continue
        ax = rad * M_FOCAL / Zg
        ay = max(0.8, ax * M_CAM_H / Zg * 1.15)
        if ax < 0.8:
            continue
        v = 1.0 if r.uniform() < 0.75 else 0.55
        for q in range(int(r.integers(1, 4))):
            ox = r.normal(0, ax * 0.7); oy = r.normal(0, ay * 0.5)
            sc = r.uniform(0.5, 1.0)
            cv2.ellipse(fl, (int((px + ox) * 4), int((py + oy) * 4)), (int(ax * sc * 4), int(ay * sc * 4)),
                        float(r.normal(0, 8)), 0, 360, v, -1, cv2.LINE_AA, 2)
    fl = np.clip(_blur(fl, 1.1) * 1.1, 0, 1)
    light = np.clip(1.0 - shade + shade * fl, 0, 1)
    return light.astype(F32), shade.astype(F32)


def _field(seed, dapple):
    """Meadow ground + painted grass in SUN colours (RGBA), plus the shade variant."""
    H, W = MH, MW
    yy, xx = np.mgrid[0:H, 0:W].astype(F32)
    cy = crest_y(np.arange(W))[None, :].astype(F32)
    u = np.clip((yy - cy) / (H - cy), 0, 1)
    far, mid, near = C("#BCD474"), C("#8FBF4F"), C("#5E9437")
    base = _mix(_mix(np.broadcast_to(far, (H, W, 3)).copy(), mid, np.clip(u / 0.35, 0, 1)), near,
                np.clip((u - 0.35) / 0.65, 0, 1) ** 0.8)
    v1 = _n01((H, W), 120, (seed, "fv1"), 3, aniso=(2.5, 1))
    v2 = _n01((H, W), 40, (seed, "fv2"), 2, aniso=(3, 1))
    base = base * (1 + (v1 * 0.045 + v2 * 0.02)[..., None]) + (v1 * 0.012)[..., None] * np.array([1, 0.3, -0.8], F32)
    base = _mix(base, C("#D3E6BE"), np.clip(1 - u / 0.10, 0, 1) ** 2 * 0.45)
    a = np.clip((yy - cy) + 0.5, 0, 1).astype(F32)
    rgb = base.copy()
    gm = a.copy()
    # far band: short horizontal strokes
    farm = gm * np.clip(1 - u / 0.30, 0, 1)
    br = paint.Brush(18, 3.5, (seed, "fb1"), variants=6, angles=36, dry=0.35, taper=0.5)
    paint.brush_pass(rgb, base, farm, br, (seed, "fp1"), density=1.0, angle=-0.03, angle_jitter=0.18,
                     val_jitter=0.045, temp_jitter=0.015, sat_jitter=0.05, opacity=(0.6, 0.95))
    # mid: blade strokes leaning with the wind (to the right)
    midm = gm * np.clip((u - 0.10) / 0.15, 0, 1)
    br2 = paint.Brush(30, 4.5, (seed, "fb2"), variants=6, angles=36, dry=0.4, taper=0.75, bend=0.15)
    paint.brush_pass(rgb, _blur(base, 1.0), midm, br2, (seed, "fp2"), density=1.25, angle=-np.pi / 2 + 0.28,
                     angle_jitter=0.22, val_jitter=0.06, temp_jitter=0.02, sat_jitter=0.05, opacity=(0.7, 1.0),
                     sample_offset=-0.3)
    # near: long blades
    nearm = gm * np.clip((u - 0.42) / 0.2, 0, 1)
    br3 = paint.Brush(64, 8, (seed, "fb3"), variants=6, angles=36, dry=0.45, taper=0.8, bend=0.2)
    paint.brush_pass(rgb, _blur(rgb, 2.0) * 0.93, nearm, br3, (seed, "fp3"), density=0.9,
                     angle=-np.pi / 2 + 0.22, angle_jitter=0.25, val_jitter=0.07, temp_jitter=0.02,
                     opacity=(0.75, 1.0), sample_offset=-0.4)

    def lit_tips(cols, xs, ys):
        return cols * 0.75 + C("#D6E68E") * 0.25

    br4 = paint.Brush(20, 2.6, (seed, "fb4"), variants=6, angles=36, dry=0.3, taper=0.8)
    paint.brush_pass(rgb, rgb.copy(), midm * 0.35, br4, (seed, "fp4"), density=0.6, angle=-np.pi / 2 + 0.32,
                     angle_jitter=0.2, val_jitter=0.03, opacity=(0.6, 0.9), color_fn=lit_tips)
    # crest: little blade ticks against the sea (extend alpha)
    r = core.rng("crest", seed)
    xs = r.uniform(0, W, 2600)
    ys = crest_y(xs) + r.uniform(0, 4, 2600)
    angs = -np.pi / 2 + 0.25 + r.normal(0, 0.25, 2600)
    cols = base[np.clip(ys.astype(int) + 3, 0, H - 1), np.clip(xs.astype(int), 0, W - 1)] * \
        (1 + r.normal(0, 0.05, (2600, 1))).astype(F32)
    stamp(rgb, a, paint.Brush(9, 1.8, (seed, "tick"), variants=4, angles=36, dry=0.2, taper=0.8),
          xs, ys, angs, cols.astype(F32), r.uniform(0.6, 1.0, 2600), seed=(seed, "tk"))
    # wildflowers: sparse white / yellow specks in the sunny mid field
    r = core.rng("flowers", seed)
    for i in range(70):
        fx = r.uniform(0, W); fy = r.uniform(crest_y(fx) + 30, H - 120)
        if dapple[int(fy), int(fx)] < 0.5 and r.uniform() < 0.7:
            continue
        uu = (fy - crest_y(fx)) / (H - crest_y(fx))
        col = C("#F6F2E4") if r.uniform() < 0.7 else C("#F3D35A")
        for j in range(int(r.integers(2, 6))):
            px = fx + r.normal(0, 10 + 30 * uu); py = fy + r.normal(0, 3 + 8 * uu)
            rad = 1.0 + 2.4 * uu
            cv2.circle(rgb, (int(px * 4), int(py * 4)), int(rad * 4), tuple(float(c) for c in col), -1,
                       cv2.LINE_AA, 2)
    rgb = np.clip(rgb, 0, 1)
    shade = np.clip(rgb * SHADE_MULT + SHADE_LIFT, 0, 1)
    shade = _mix(shade, C("#3D6A58"), 0.10)
    return rgb.astype(F32), shade.astype(F32), np.clip(a, 0, 1).astype(F32)


def _tree(seed):
    """Big broad tree (zelkova / camphor) on the left.  Returns trunk RGBA and crown RGBA."""
    H, W = MH, MW
    Lt = (0.70, -0.45, 0.55)
    bark = [C("#2A2533"), C("#433847"), C("#6D5F59"), C("#A08E76")]
    base = (430.0, 838.0)
    tubes = []
    trunk = np.array([[426, 884], [428, 820], [433, 760], [440, 700], [447, 650], [452, 604]], np.float64)
    tubes.append((trunk, np.array([182, 158, 140, 130, 124, 118])))
    tubes.append((np.array([[430, 850], [392, 876], [345, 890]]), np.array([80, 52, 24])))
    tubes.append((np.array([[440, 850], [484, 874], [532, 886]]), np.array([74, 46, 22])))
    limbs = [((440, 615), -152, 520, 70, 16, 22, 1), ((446, 606), -122, 430, 66, 15, 14, 2),
             ((452, 600), -96, 330, 60, 14, -10, 3), ((458, 604), -66, 470, 64, 14, -16, 4),
             ((462, 612), -36, 620, 60, 12, -14, 5), ((466, 620), -14, 520, 46, 10, -10, 6)]
    for (p0, ang, ln, w0, w1, bend, k) in limbs:
        tubes.append(_branch(p0, ang, ln, w0, w1, bend, (seed, "limb", k)))
        pts, wid = tubes[-1]
        for j, fr in enumerate((0.40, 0.66)):
            i = int(len(pts) * fr)
            a2 = ang + (32 if (k + j) % 2 else -32)
            tubes.append(_branch(pts[i], a2, ln * 0.42, wid[i] * 0.55, 5, bend * 0.5, (seed, "sub", k, j)))
    trgb, ta, ttone = paint_tubes((H, W), tubes, Lt, bark, seed=(seed, "bark"))
    xg = np.arange(W, dtype=F32)
    gcut = 880.0 + 6.0 * np.sin(xg / 23.0) + 4.0 * np.sin(xg / 9.0 + 1.0)
    ta = ta * np.clip(gcut[None, :] - np.arange(H, dtype=F32)[:, None] + 0.5, 0, 1)
    # bark strokes along the trunk + cracks
    br = paint.Brush(26, 4, (seed, "bb"), variants=5, angles=36, dry=0.5, taper=0.6)
    paint.brush_pass(trgb, trgb.copy(), (ta > 0.5).astype(F32), br, (seed, "bbp"), density=0.7,
                     angle=-np.pi / 2, angle_jitter=0.12, val_jitter=0.05, opacity=(0.4, 0.8), sample_blur=1.0)
    r = core.rng("cracks", seed)
    cr = []
    for i in range(22):
        x = r.uniform(360, 500); y0 = r.uniform(610, 830)
        pl = paint.wobble([[x, y0], [x + r.normal(0, 4), y0 + r.uniform(40, 110)]], amp=1.6, step=18, seed=(seed, i))
        cr.append(pl)
    cm = paint.line_mask((H, W), cr, width=1.6, taper=0.6) * (ta > 0.9)
    trgb = _mix(trgb, C("#2A2433"), cm * 0.55)
    # ----- crown: clumps on a broad dome, painted top/back first
    crgb = np.empty((H, W, 3), F32); crgb[:] = C("#355F43")
    ca = np.zeros((H, W), F32)
    ctone = np.zeros((H, W), F32)
    lit_pal = [C("#1F3D37"), C("#355F45"), C("#64953F"), C("#B2CE5E")]
    dark_pal = [C("#172F31"), C("#24443E"), C("#3E6A45"), C("#6F9A48")]
    r = core.rng("crown", seed)
    cxr, cyr, rxr, ryr = 640.0, 250.0, 860.0, 420.0
    pts = []
    for gy in np.arange(-180, 700, 104):
        for gx in np.arange(-260, 1560, 120):
            x = gx + r.uniform(-50, 50) + (60 if int(gy / 104) % 2 else 0)
            y = gy + r.uniform(-30, 30)
            e = ((x - cxr) / rxr) ** 2 + ((y - cyr) / ryr) ** 2
            # flatter, ragged bottom: hanging lobes
            bottom = 470 + 150 * min(1.0, abs(x - 455) / 720.0) + 40 * math.sin(x / 140.0 + 1.0) + 22 * math.sin(x / 57.0)
            if e < 1.0 and y < bottom:
                pts.append((x, y, e))
    pts.sort(key=lambda p: p[1] + r.uniform(-30, 30))
    Lc = (0.58, -0.62, 0.53)
    for i, (x, y, e) in enumerate(pts):
        rad = (175 - 75 * e) * r.uniform(0.55, 1.45)
        rx_, ry_ = rad * r.uniform(1.0, 1.35), rad * r.uniform(0.62, 0.8)
        blobs = paint.crown_blobs(x, y, rx_, ry_, (seed, "cl", i), n=int(22 + 18 * (1 - e)), rmin=0.16,
                                  rmax=0.40, flat_bottom=0.22, zscale=0.7)
        # big-form light: right/top of the dome brighter, underside / interior darker
        b = np.clip(0.55 + 0.42 * (x - cxr) / rxr - 0.55 * (y - cyr) / ryr + 0.25 * e, 0, 1)
        if y > 400:
            b *= 0.5 + 0.5 * max(0.0, 1 - (y - 400) / 160.0)
        pal = [dark_pal[k] + (lit_pal[k] - dark_pal[k]) * b for k in range(4)]
        rgb, m, tone, bb = paint.clump_local(blobs, pal, (seed, "clp", i), light=Lc, tone_noise=0.05,
                                             stops=(0.26, 0.48, 0.72), soft=0.04, cavity=0.75,
                                             edge_rough=2.2, edge_scale=4.5)
        X0, Y0, X1, Y1 = bb
        cx0, cy0 = max(0, X0), max(0, Y0); cx1, cy1 = min(W, X1), min(H, Y1)
        if cx1 <= cx0 or cy1 <= cy0:
            continue
        sm = m[cy0 - Y0:cy1 - Y0, cx0 - X0:cx1 - X0]
        sub = crgb[cy0:cy1, cx0:cx1]
        sub += (rgb[cy0 - Y0:cy1 - Y0, cx0 - X0:cx1 - X0] - sub) * sm[..., None]
        sa = ca[cy0:cy1, cx0:cx1]; sa += sm * (1 - sa)
        st = ctone[cy0:cy1, cx0:cx1]; st += (tone[cy0 - Y0:cy1 - Y0, cx0 - X0:cx1 - X0] * (0.4 + 0.6 * b) - st) * sm
    # leafy brushwork inside the crown
    inside = (ca > 0.5).astype(F32)
    lb = paint.Brush(11, 6, (seed, "lf"), variants=6, angles=36, dry=0.3, taper=0.5, bend=0.25)
    paint.brush_pass(crgb, _blur(crgb, 0.8), inside, lb, (seed, "lfp"), density=0.55, angle=-0.6,
                     angle_jitter=0.9, val_jitter=0.05, temp_jitter=0.015, sat_jitter=0.04, opacity=(0.6, 0.95))

    def brighten(cols, xs, ys):
        return np.clip(cols * 1.10 + C("#E8F0A0") * 0.06, 0, 1)

    hi = inside * (ctone > 0.55)
    lb2 = paint.Brush(8, 4.5, (seed, "lf2"), variants=6, angles=36, dry=0.3, taper=0.5, bend=0.3)
    paint.brush_pass(crgb, crgb.copy(), hi.astype(F32), lb2, (seed, "lf2p"), density=0.35, angle=-0.6,
                     angle_jitter=1.2, val_jitter=0.04, opacity=(0.7, 1.0), color_fn=brighten)
    # leafy silhouette: dabs pushed outward along the edge
    edge = (ca > 0.5).astype(np.uint8)
    er = cv2.erode(edge, np.ones((3, 3), np.uint8))
    ys_, xs_ = np.nonzero(edge - er)
    r = core.rng("crownedge", seed)
    if len(xs_):
        k = r.choice(len(xs_), min(len(xs_), 9000), replace=False)
        ex, ey = xs_[k].astype(F32), ys_[k].astype(F32)
        gy_, gx_ = np.gradient(_blur(ca, 3.0))
        nx = -gx_[ey.astype(int), ex.astype(int)]; ny = -gy_[ey.astype(int), ex.astype(int)]
        nn = np.sqrt(nx * nx + ny * ny) + 1e-6
        off = r.uniform(1.0, 6.0, len(ex))
        px = ex + nx / nn * off; py = ey + ny / nn * off
        cols = crgb[np.clip((ey - ny / nn * 3).astype(int), 0, H - 1), np.clip((ex - nx / nn * 3).astype(int), 0, W - 1)]
        angs = np.arctan2(ny, nx) + r.normal(0, 0.6, len(ex))
        stamp(crgb, ca, paint.Brush(9, 5, (seed, "ed"), variants=6, angles=36, dry=0.2, taper=0.5, bend=0.3),
              px, py, angs, cols.astype(F32), r.uniform(0.75, 1.0, len(ex)), seed=(seed, "eds"))
    # big-form volume: the crown as one mass lit from the upper right, cool dark underside
    ab = _blur(ca, 70.0)
    gyb, gxb = np.gradient(ab * 900.0)
    nlb = np.sqrt(gxb * gxb + gyb * gyb + 1.0)
    Lm = _norm3((0.62, -0.62, 0.48))
    mass = np.clip(((-gxb * Lm[0] - gyb * Lm[1] + Lm[2]) / nlb + 0.25) / 1.25, 0, 1)
    yy_ = np.arange(H, dtype=F32)[:, None]
    under = np.clip((yy_ - 360.0) / 260.0, 0, 1) * np.ones((1, W), F32)
    k = np.clip(0.78 + 0.42 * (mass - 0.5) - 0.30 * under, 0.45, 1.15)
    crgb = np.clip(crgb * k[..., None], 0, 1)
    crgb = _mix(crgb, crgb * np.array([0.70, 0.80, 0.95], F32), np.clip(0.9 - k, 0, 1) * 1.2)
    # sky holes: few, irregular, near the thin outer parts of the crown
    hole = np.zeros((H, W), F32)
    r = core.rng("holes", seed)
    edge_zone = (_blur(ca, 22.0) > 0.55) & (_blur(ca, 22.0) < 0.93) & (ca > 0.98)
    cand_y, cand_x = np.nonzero(edge_zone)
    if len(cand_x):
        got = 0
        for i in range(400):
            if got >= 30:
                break
            j = int(r.integers(0, len(cand_x)))
            hx, hy = cand_x[j], cand_y[j]
            if hy < 20 or hy > 400:
                continue
            got += 1
            for q in range(int(r.integers(4, 9))):
                rr = r.uniform(1.8, 6.5)
                cv2.ellipse(hole, (int((hx + r.normal(0, 7)) * 4), int((hy + r.normal(0, 5)) * 4)),
                            (int(rr * 4), int(rr * r.uniform(0.45, 0.9) * 4)), float(r.uniform(0, 180)), 0, 360,
                            1.0, -1, cv2.LINE_AA, 2)
    hole = _blur(hole, 0.6)
    ca = ca * (1 - hole * 0.95)
    return (trgb, ta), (crgb, np.clip(ca, 0, 1).astype(F32)), (cxr, cyr, rxr, ryr)


def build_meadow(seed="S07d", robot_box=None):
    """Paint all meadow layers; returns (layers, layout).  robot_box = (x0,y0,x1,y1) canvas px kept
    clear of tall near blades (filled in from the robot render by tools/bg_summer.py)."""
    H, W = MH, MW
    sky = _meadow_sky(seed)
    sky = _meadow_clouds(sky, seed)
    sky = _meadow_sea_islands(sky, seed)
    g1, g2 = _sparkle_layers(seed)
    dapple, shade = _tree_shade_mask(seed)
    f_sun, f_shade, f_a = _field(seed, dapple)
    (trgb, ta), (crgb, ca), crown_ell = _tree(seed)
    # the trunk sits in the crown's shade: cool it, keep a few flecks of sun on the lit side
    tfl = np.clip(dapple * 1.0, 0, 1)
    trgb = _mix(np.clip(trgb * np.array([0.80, 0.84, 0.95], F32), 0, 1), trgb, tfl * 0.6)
    r = core.rng("basegrass", seed)
    n = 420
    xs = r.uniform(318, 548, n); ys = r.uniform(872, 896, n)
    fld = _mix(f_shade, f_sun, dapple)
    cols = fld[np.clip(ys.astype(int) + 6, 0, H - 1), np.clip(xs.astype(int), 0, W - 1)]
    cols = np.clip(cols * (1 + r.normal(0, 0.06, (n, 1))), 0, 1).astype(F32)
    stamp(trgb, ta, paint.Brush(24, 3.6, (seed, "bg"), variants=5, angles=36, dry=0.3, taper=0.85), xs, ys,
          -np.pi / 2 + 0.25 + r.normal(0, 0.3, n), cols, r.uniform(0.85, 1.0, n), seed=(seed, "bgs"))
    layers = {
        "sky": sky,
        "glint_a": g1, "glint_b": g2,
        "field_sun": np.dstack([f_sun, f_a]),
        "field_shade": f_shade,
        "trunk": np.dstack([trgb, ta]),
        "crown": np.dstack([crgb, ca]),
        "dapple": dapple,
        "tree_shade": shade,
    }
    layout = {
        "name": MEADOW,
        "canvas": [W, H],
        "horizon_y": M_HORIZON,
        "crest_y_at": {str(x): float(crest_y(x)) for x in (0, 576, 1152, 1728, 2303)},
        "ground_camera": {"focal_px": M_FOCAL, "cam_height_m": M_CAM_H, "vp_x": M_VPX,
                          "note": "ground plane: depth Z = cam_h*f/(y-horizon), X = (x-vp_x)*Z/f"},
        "sun_dir_image": list(SUN_M),
        "sun_note": "high summer sun from the UPPER RIGHT; key #FFF6DC, shadows #5C6FA0 family",
        "tree": {"trunk_base_px": [430, 838], "crown_ellipse_px": list(crown_ell),
                 "sway": "crown displaced <= ~3 px at the rim, 0.17 Hz + gusts (grass_frame)"},
        "layer_order": ["sky(+glint)", "field", "trunk", "crown", "ROBOT", "BIRD", "front(tufts+near blades)"],
        "dapple": "layer 'dapple' (moving version in grass_frame()['dapple']): 1 sun, 0 leaf shadow. "
                  "Robot colours *= dapple_tint(dapple) = mix(shade_mult, 1, dapple).",
        "shade_mult": SHADE_MULT.tolist(),
        "camera": {"suggest": "gentle push", "start": {"cx": 1152, "cy": 648, "zoom": 1920 / 2304},
                   "end": {"cx": 1190, "cy": 690, "zoom": 0.90}, "frames": 135},
    }
    return layers, layout


def save_meadow(layers, layout):
    return paint.save_layers(MEADOW, layers, layout)


def load_meadow():
    return paint.load_layers(MEADOW)

# ---------------------------------------------------------- meadow animation

def _gust(xx, yy, t, seed=0):
    """Wind waves on the ground plane travelling +X (left -> right).  0..1, banded."""
    X, Z = ground_XZ(xx, yy)
    ph1 = (X - 2.6 * t) / 3.4
    ph2 = (X * 0.8 + Z * 0.25 - 1.9 * t) / 7.5
    w1 = 0.5 + 0.5 * np.sin(2 * np.pi * ph1 + 1.3 * np.sin(Z * 0.9 + 0.5))
    w2 = 0.5 + 0.5 * np.sin(2 * np.pi * ph2 + 2.0)
    return (w1 ** 2.5 * (0.45 + 0.55 * w2)).astype(F32)


_GCACHE = {}


def _coarse_grid(H, W, k):
    key = (H, W, k)
    if key not in _GCACHE:
        yy, xx = np.mgrid[0:H:k, 0:W:k].astype(F32)
        _GCACHE[key] = (xx + k / 2, yy + k / 2)
    return _GCACHE[key]


def gust_field(t, H=MH, W=MW, k=8):
    xx, yy = _coarse_grid(H, W, k)
    g = _gust(xx, yy, t)
    return cv2.resize(g, (W, H), interpolation=cv2.INTER_LINEAR)


def _remap(img, dx, dy=None):
    H, W = img.shape[:2]
    key = ("base", H, W)
    if key not in _GCACHE:
        gy, gx = np.mgrid[0:H, 0:W].astype(F32)
        _GCACHE[key] = (gx, gy)
    gx, gy = _GCACHE[key]
    mx = gx - dx
    my = gy if dy is None else gy - dy
    return cv2.remap(img, mx.astype(F32), my.astype(F32), cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)


def _crown_sway(t, H=MH, W=MW):
    k = 16
    xx, yy = _coarse_grid(H, W, k)
    rr = np.clip(np.hypot((xx - 455) / 900.0, (yy - 560) / 520.0), 0, 1.4)
    wv = rr ** 1.3
    s = (np.sin(2 * np.pi * 0.17 * t + xx * 0.0016 + yy * 0.001) * 2.2
         + np.sin(2 * np.pi * 0.43 * t + xx * 0.004 + 1.1) * 0.7)
    gx_ = _gust(np.clip(xx * 0.5 + 900, 0, W), np.full_like(yy, 760.0), t) * 1.5
    dx = (s + gx_) * wv
    dy = 0.35 * np.sin(2 * np.pi * 0.17 * t + xx * 0.0016 + 1.7) * wv
    return (cv2.resize(dx, (W, H), interpolation=cv2.INTER_LINEAR),
            cv2.resize(dy, (W, H), interpolation=cv2.INTER_LINEAR))


def dapple_tint(dapple, shade_mult=None):
    sm = np.array([0.70, 0.76, 0.90], F32) if shade_mult is None else np.asarray(shade_mult, F32)
    sm = np.clip(sm, 0, 1)
    return (sm + (1.0 - sm) * dapple[..., None]).astype(F32)


_BLADES = {}


def _make_blades(layout):
    key = json.dumps(layout.get("robot", {}).get("bbox_px", None))
    if key in _BLADES:
        return _BLADES[key]
    r = core.rng("blades", "S07d")
    rb = layout.get("robot", {}).get("bbox_px", [880, 820, 1420, 1070])
    gl = layout.get("robot", {}).get("ground_line_y", 1050.0)
    B = []
    # (a) tufts along the robot's ground line (hide the contact, overlap its lower edge)
    n = 1500
    xs = r.uniform(560, 1760, n)
    ys = gl - 6 + r.uniform(0, 62, n) ** 1.0
    for x, y in zip(xs, ys):
        near = (y - M_HORIZON) / (MH - M_HORIZON)
        h = r.uniform(18, 58) * (0.7 + 0.6 * near)
        if rb[0] + 30 < x < rb[2] - 30:
            h *= 0.75
        B.append([x, y, h, r.uniform(2.6, 4.6), r.normal(0.22, 0.12), r.uniform(0, 2 * np.pi), r.uniform(0.6, 1.3), 0])
    # (b) mid band between robot and camera
    n = 520
    xs = r.uniform(-40, MW + 40, n)
    ys = r.uniform(gl + 40, MH + 30, n)
    for x, y in zip(xs, ys):
        near = (y - gl) / (MH - gl)
        h = r.uniform(40, 120) * (0.8 + 1.2 * near)
        if rb[0] - 40 < x < rb[2] + 40:
            h = min(h, max(10.0, y - gl - 10) * 0.9 + 20)
        B.append([x, y, h, r.uniform(4, 8) * (0.7 + 0.8 * near), r.normal(0.22, 0.14), r.uniform(0, 2 * np.pi),
                  r.uniform(0.7, 1.3), 1])
    # (c) big near blades from below the frame, framing the corners
    n = 160
    for i in range(n):
        side = r.uniform()
        if side < 0.42:
            x = r.uniform(-80, 760)
        elif side < 0.84:
            x = r.uniform(1560, MW + 80)
        else:
            x = r.uniform(760, 1560)
        y = MH + r.uniform(10, 140)
        h = r.uniform(180, 520) * (0.55 if 760 < x < 1560 else 1.0)
        if rb[0] - 20 < x < rb[2] + 20:
            h = min(h, (y - gl) * 0.85)
        B.append([x, y, h, r.uniform(9, 22), r.normal(0.18, 0.16), r.uniform(0, 2 * np.pi), r.uniform(0.8, 1.2), 2])
    B = np.array(B, np.float64)
    B = B[np.argsort(B[:, 1])]
    _BLADES[key] = B
    return B


def _draw_blades(B, t, dapple, H=MH, W=MW, ss=2):
    """Procedural blades -> straight RGBA (H,W,4).  Premultiplied accumulation at ss x."""
    y_top = int(max(0, (B[:, 1] - B[:, 2]).min() - 40))
    hh = H - y_top
    buf = np.zeros((hh * ss, W * ss, 3), np.uint8)
    al = np.zeros((hh * ss, W * ss), np.uint8)
    xx = B[:, 0]; yy = np.minimum(B[:, 1], H - 1)
    g = _gust(np.clip(xx, 0, W - 1), np.clip(yy, M_HORIZON + 40, H - 1), t)
    dap = dapple[np.clip(yy.astype(int), 0, H - 1), np.clip(xx.astype(int), 0, W - 1)]
    sun_c = [C("#3E7436"), C("#649B43"), C("#9CC45C")]       # base, body, lit edge
    sh_c = [C("#1E3B34"), C("#2E5A45"), C("#4C7E58")]
    near_sun = [C("#244C2C"), C("#356A35"), C("#679A48")]
    near_sh = [C("#12261F"), C("#1B362F"), C("#2E5243")]
    r = core.rng("bladecol", "S07d")
    vj = r.normal(0, 0.06, len(B))
    sstep = np.linspace(0, 1, 7)
    for i in range(len(B)):
        x0, y0, h, w0, lean, ph, fr, kind = B[i]
        amp = (0.05 + 0.04 * kind) * h
        sway = amp * (0.45 * math.sin(2 * math.pi * 0.55 * fr * t + ph) + 1.1 * (g[i] - 0.35))
        dxt = lean * h + sway
        dyl = 1.0 - 0.12 * (dxt / max(h, 1)) ** 2
        px = x0 + dxt * sstep ** 1.8
        py = y0 - h * dyl * sstep
        tx = np.gradient(px); ty = np.gradient(py)
        nn = np.sqrt(tx * tx + ty * ty) + 1e-6
        nx, ny = -ty / nn, tx / nn
        wv = w0 * (1 - sstep) ** 0.85 * 0.5 + 0.15
        L = np.stack([px - nx * wv, py - ny * wv], 1)
        R_ = np.stack([px + nx * wv, py + ny * wv], 1)
        Mid = np.stack([px + nx * wv * 0.15, py + ny * wv * 0.15], 1)
        d = float(dap[i])
        if kind == 2:
            cs = [near_sh[k] + (near_sun[k] - near_sh[k]) * d for k in range(3)]
        else:
            cs = [sh_c[k] + (sun_c[k] - sh_c[k]) * d for k in range(3)]
        k = 1.0 + vj[i]
        body = np.clip(cs[1] * k, 0, 1); dark = np.clip(cs[0] * k, 0, 1); lite = np.clip(cs[2] * k, 0, 1)
        sideA = np.concatenate([L, Mid[::-1]]); sideB = np.concatenate([Mid, R_[::-1]])
        for poly, col in ((sideA, dark if lean > 0 else body), (sideB, body if lean > 0 else lite)):
            q = np.round((poly - [0, y_top]) * ss * 4).astype(np.int32)
            c255 = tuple(int(v * 255) for v in col)
            cv2.fillPoly(buf, [q], c255, cv2.LINE_AA, 2)
            cv2.fillPoly(al, [q], 255, cv2.LINE_AA, 2)
    sm = cv2.resize(buf, (W, hh), interpolation=cv2.INTER_AREA).astype(F32) / 255.0
    sa = cv2.resize(al, (W, hh), interpolation=cv2.INTER_AREA).astype(F32) / 255.0
    out = np.zeros((H, W, 4), F32)
    out[y_top:, :, :3] = sm / np.maximum(sa[..., None], 1e-4)
    out[y_top:, :, 3] = sa
    out[..., :3] = np.clip(out[..., :3], 0, 1)
    return out


def grass_frame(layers, t, blades_on=2):
    """Deterministic meadow frame at time t (s).  See module doc for the returned dict."""
    L = layers
    lay = L["layout"]
    H, W = MH, MW
    g = gust_field(t)
    yy = _GCACHE.setdefault(("yy", H, W), np.mgrid[0:H, 0:W][0].astype(F32))
    near = np.clip((yy - 680) / (H - 680), 0, 1)
    dxf = (1.0 + 4.0 * near) * (g - 0.3)
    fs = _remap(L["field_sun"], dxf)
    fsh = _remap(L["field_shade"], dxf)
    sx, sy = _crown_sway(t)
    dap = _remap(L["dapple"], sx * 0.8, sy * 0.8)
    dap = np.clip(dap, 0, 1)
    field = _mix(fsh, fs[..., :3], dap)
    sheen = C("#E2EDA6")
    k = (g ** 1.4) * (0.10 + 0.30 * dap) * (0.6 + 0.4 * near)
    field = _mix(field, sheen, k)
    back = L["sky"].copy()
    # sea glitter twinkle (alternating drawings every 3 frames)
    ph = int(math.floor(t * 10.0))
    ga = L["glint_a"] if ph % 2 == 0 else L["glint_b"]
    ys0, ys1 = int(M_HORIZON), int(M_HORIZON + 170)
    back[ys0:ys1] = np.clip(back[ys0:ys1] + ga[ys0:ys1, :, None] * C("#FFF6DC") * 0.85, 0, 1)
    back = _mix(back, field, fs[..., 3])
    tr = L["trunk"]
    back = _mix(back, tr[..., :3], tr[..., 3])
    cr = _remap(L["crown"], sx, sy)
    back = _mix(back, cr[..., :3], cr[..., 3])
    td = core.hold_frame(int(round(t * core.FPS)), blades_on) / core.FPS
    front = _draw_blades(_make_blades(lay), td, L["dapple"])
    return {"back": back.astype(F32), "front": front, "dapple": dap.astype(F32)}

# ================================================================== TRAIN
# train world (left-handed, = paint.Camera): X right (= toward the REAR; the train runs toward -X),
# Y up, Z away from the camera toward the window wall.  Meters.
T_CAM_POS = (0.0, 1.10, -1.35)
T_F, T_CX, T_CY = 1251.0, 960.0, 470.0
WALL_Z = 1.40
WIN_Y0, WIN_Y1 = 0.80, 1.62
BAY = 1.84
WIN_HALF = 0.55
RAIL_U = (1.205, 1.245)          # upper sash meeting rail
RAIL_L = (1.31, 1.35)            # raised lower sash bottom rail
SEAT_Y = 0.43
SUN_T = _norm3((-0.62, 0.55, 0.56))
POLE_DIST = 3.0                  # poles stand 3 m outside the wall
TRAIN_V = 12.0                   # m/s
STRIP_HOR = 330                  # strip row of the sea horizon (= screen row T_CY)
STRIP_DY = int(T_CY - STRIP_HOR)  # screen y = strip y + 140
PX_PER_M_POLE = T_F / (WALL_Z + POLE_DIST - T_CAM_POS[2])
POLE_SPACING_PX = 4000
POLES_STRIP_X = (1500, 5500)
SPEEDS = {"sky": 2.0, "far": 6.0, "mid": 150.0, "near": TRAIN_V * PX_PER_M_POLE}
WINDOWS = [(-BAY, "closed"), (0.0, "half"), (BAY, "half")]


def _t_project(P):
    P = np.atleast_2d(np.asarray(P, np.float64))
    d = P - np.array(T_CAM_POS)
    z = np.maximum(d[:, 2], 1e-6)
    return np.stack([T_CX + T_F * d[:, 0] / z, T_CY - T_F * d[:, 1] / z], 1), z


def _face(faces, corners, n, mat, eu, ev, occ=True, tag=None):
    faces.append(dict(c=np.asarray(corners, np.float64), n=np.asarray(n, np.float64), mat=mat,
                      eu=np.asarray(eu, np.float64), ev=np.asarray(ev, np.float64), tag=tag))


def _box(faces, x0, x1, y0, y1, z0, z1, mat, skip=(), mats=None, tag=None):
    mats = mats or {}
    P = lambda x, y, z: (x, y, z)
    spec = {
        "x0": ([P(x0, y0, z0), P(x0, y1, z0), P(x0, y1, z1), P(x0, y0, z1)], (-1, 0, 0), (0, 0, 1), (0, 1, 0)),
        "x1": ([P(x1, y0, z0), P(x1, y1, z0), P(x1, y1, z1), P(x1, y0, z1)], (1, 0, 0), (0, 0, 1), (0, 1, 0)),
        "y0": ([P(x0, y0, z0), P(x1, y0, z0), P(x1, y0, z1), P(x0, y0, z1)], (0, -1, 0), (1, 0, 0), (0, 0, 1)),
        "y1": ([P(x0, y1, z0), P(x1, y1, z0), P(x1, y1, z1), P(x0, y1, z1)], (0, 1, 0), (1, 0, 0), (0, 0, 1)),
        "z0": ([P(x0, y0, z0), P(x1, y0, z0), P(x1, y1, z0), P(x0, y1, z0)], (0, 0, -1), (1, 0, 0), (0, 1, 0)),
        "z1": ([P(x0, y0, z1), P(x1, y0, z1), P(x1, y1, z1), P(x0, y1, z1)], (0, 0, 1), (1, 0, 0), (0, 1, 0)),
    }
    for k, (c, n, eu, ev) in spec.items():
        if k in skip:
            continue
        _face(faces, c, n, mats.get(k, mat), eu, ev, tag=tag)
    return (x0, x1, y0, y1, z0, z1)


def _train_geometry(windows=None, bays=(-1, 0, 1), x_lo=-3.4, x_hi=3.4):
    windows = WINDOWS if windows is None else windows
    F, occ = [], []
    Z = WALL_Z
    # --- wall pieces around the windows (normal -Z toward the room)
    xs = [x_lo]
    for cxw, _ in windows:
        xs += [cxw - WIN_HALF, cxw + WIN_HALF]
    xs += [x_hi]
    for i in range(0, len(xs) - 1):
        xa, xb = xs[i], xs[i + 1]
        in_win = i % 2 == 1
        pieces = [(0.0, WIN_Y0), (WIN_Y1, 2.6)] if in_win else [(0.0, 2.6)]
        for (ya, yb) in pieces:
            for (y_lo, y_hi, mat) in ((ya, min(yb, WIN_Y0), "wall_low"), (max(ya, WIN_Y0), yb, "wall")):
                if y_hi - y_lo > 1e-4:
                    _face(F, [(xa, y_lo, Z), (xb, y_lo, Z), (xb, y_hi, Z), (xa, y_hi, Z)], (0, 0, -1), mat,
                          (1, 0, 0), (0, 1, 0), tag="wall")
    for cxw, kind in windows:
        x0w, x1w = cxw - WIN_HALF, cxw + WIN_HALF
        Zr = Z + 0.075
        # reveals (aluminium), sill ledge
        _face(F, [(x0w, WIN_Y0, Z), (x0w, WIN_Y1, Z), (x0w, WIN_Y1, Zr), (x0w, WIN_Y0, Zr)], (1, 0, 0), "alu", (0, 0, 1), (0, 1, 0))
        _face(F, [(x1w, WIN_Y0, Z), (x1w, WIN_Y1, Z), (x1w, WIN_Y1, Zr), (x1w, WIN_Y0, Zr)], (-1, 0, 0), "alu", (0, 0, 1), (0, 1, 0))
        _face(F, [(x0w, WIN_Y0, Z), (x1w, WIN_Y0, Z), (x1w, WIN_Y0, Zr), (x0w, WIN_Y0, Zr)], (0, 1, 0), "alu", (1, 0, 0), (0, 0, 1))
        _face(F, [(x0w, WIN_Y1, Z), (x1w, WIN_Y1, Z), (x1w, WIN_Y1, Zr), (x0w, WIN_Y1, Zr)], (0, -1, 0), "alu", (1, 0, 0), (0, 0, 1))
        # inner frame lip on the wall
        lip = 0.035
        for (a, b, c_, d_) in ((x0w - lip, x0w, WIN_Y0 - lip, WIN_Y1 + lip), (x1w, x1w + lip, WIN_Y0 - lip, WIN_Y1 + lip),
                               (x0w, x1w, WIN_Y1, WIN_Y1 + lip), (x0w, x1w, WIN_Y0 - lip, WIN_Y0)):
            occ.append(_box(F, a, b, c_, d_, Z - 0.012, Z, "alu", skip=("z1",)))
        # sashes
        if kind == "half":
            occ.append(_box(F, x0w, x1w, RAIL_U[0], RAIL_U[1], Z + 0.05, Z + 0.07, "alu", skip=("z1",)))
            occ.append(_box(F, x0w, x1w, RAIL_L[0], RAIL_L[1], Z + 0.025, Z + 0.045, "alu", skip=("z1",)))
            for (a, b) in ((x0w, x0w + 0.032), (x1w - 0.032, x1w)):
                occ.append(_box(F, a, b, RAIL_L[0], WIN_Y1, Z + 0.025, Z + 0.045, "alu", skip=("z1",)))
        else:
            occ.append(_box(F, x0w, x1w, RAIL_U[0], RAIL_U[1], Z + 0.04, Z + 0.07, "alu", skip=("z1",)))
            for (a, b) in ((x0w, x0w + 0.032), (x1w - 0.032, x1w)):
                occ.append(_box(F, a, b, WIN_Y0, WIN_Y1, Z + 0.025, Z + 0.07, "alu", skip=("z1",)))
        # window table (wood) under each window
        occ.append(_box(F, cxw - 0.25, cxw + 0.25, 0.775, 0.80, Z - 0.20, Z, "wood", skip=("z1",)))
        occ.append(_box(F, cxw - 0.03, cxw + 0.03, 0.70, 0.775, Z - 0.05, Z, "chrome", skip=("z1",)))
    # --- floor
    _face(F, [(x_lo, 0.0, 0.0), (x_hi, 0.0, 0.0), (x_hi, 0.0, Z), (x_lo, 0.0, Z)], (0, 1, 0), "floor", (1, 0, 0), (0, 0, 1))
    # --- seats: bays at k*BAY; in each bay: left bench (faces +X) and right bench (faces -X)
    for k in bays:
        o = k * BAY
        # back-to-back divider between bay k and k+1 is at o+0.80 .. o+1.04
        for side in (-1, 1):
            if side == 1:
                cx0, cx1 = o + 0.33, o + 0.80          # cushion
                bx0, bx1 = o + 0.80, o + 0.92          # backrest
                base = (o + 0.40, o + 0.80)
                front = "x0"
            else:
                cx0, cx1 = o - 0.80, o - 0.33
                bx0, bx1 = o - 0.92, o - 0.80
                base = (o - 0.80, o - 0.40)
                front = "x1"
            occ.append(_box(F, cx0, cx1, 0.30, SEAT_Y, 0.45, Z - 0.02, "moq", tag="cushion"))
            occ.append(_box(F, base[0], base[1], 0.0, 0.30, 0.50, Z - 0.02, "steel"))
            occ.append(_box(F, bx0, bx1, SEAT_Y, 1.13, 0.45, Z - 0.02, "moq", tag="back"))
            # white headrest cover on the cushioned face
            hx = bx0 - 0.004 if side == 1 else bx1 + 0.004
            n_ = (-1, 0, 0) if side == 1 else (1, 0, 0)
            _face(F, [(hx, 0.93, 0.62), (hx, 1.11, 0.62), (hx, 1.11, 1.24), (hx, 0.93, 1.24)], n_, "cover",
                  (0, 0, 1), (0, 1, 0))
            # grab handle on top of the backrest at the aisle end
            gx0, gx1 = (bx0 + 0.02, bx1 - 0.02)
            gm = (bx0 + bx1) / 2
            occ.append(_box(F, gm - 0.012, gm + 0.012, 1.13, 1.19, 0.47, 0.49, "chrome"))
            occ.append(_box(F, gm - 0.012, gm + 0.012, 1.175, 1.195, 0.49, 0.64, "chrome"))
            occ.append(_box(F, gm - 0.012, gm + 0.012, 1.13, 1.19, 0.64, 0.66, "chrome"))
    # --- luggage rack (rods + front bar + brackets)
    for zr in np.linspace(1.10, 1.36, 6):
        occ.append(_box(F, x_lo, x_hi, 1.875, 1.89, zr - 0.006, zr + 0.006, "chrome"))
    occ.append(_box(F, x_lo, x_hi, 1.86, 1.895, 1.06, 1.08, "chrome"))
    for k in bays:
        for xb in (k * BAY - 0.92, k * BAY + 0.92):
            occ.append(_box(F, xb - 0.012, xb + 0.012, 1.80, 1.90, 1.06, Z, "chrome"))
    # --- faded ad frame on the left pier
    ax0, ax1, ay0, ay1 = -1.16, -0.70, 1.24, 1.58
    _box(F, ax0 - 0.02, ax1 + 0.02, ay0 - 0.02, ay1 + 0.02, Z - 0.012, Z, "alu", skip=("z1",))
    _face(F, [(ax0, ay0, Z - 0.013), (ax1, ay0, Z - 0.013), (ax1, ay1, Z - 0.013), (ax0, ay1, Z - 0.013)],
          (0, 0, -1), "ad", (1, 0, 0), (0, 1, 0), tag="ad")
    return F, occ


def _fabric_tex(seed, n=512):
    r = core.rng("fabric", seed)
    f = r.standard_normal((n, n)).astype(F32)
    f = _blur(f, 0.7)
    pile = _n01((n, n), 6, (seed, "pile"), 2, aniso=(0.25, 4))
    mott = _n01((n, n), 60, (seed, "mott"), 2)
    t = f / (f.std() + 1e-6) * 0.5 + pile * 0.35 + mott * 0.4
    return (t / (t.std() + 1e-6)).astype(F32)


def _sample_tex(tex, u, v, scale):
    """Bilinear, wrapping texture lookup at plane coords (u, v) in meters (any shape)."""
    n = tex.shape[0]
    fx = np.mod(np.asarray(u, np.float64) / scale, n); fy = np.mod(np.asarray(v, np.float64) / scale, n)
    x0 = np.floor(fx).astype(np.int64); y0 = np.floor(fy).astype(np.int64)
    ax = (fx - x0).astype(F32); ay = (fy - y0).astype(F32)
    x0 %= n; y0 %= n
    x1 = (x0 + 1) % n; y1 = (y0 + 1) % n
    return (tex[y0, x0] * (1 - ax) * (1 - ay) + tex[y0, x1] * ax * (1 - ay)
            + tex[y1, x0] * (1 - ax) * ay + tex[y1, x1] * ax * ay).astype(F32)


MATS = {
    "wall": C("#EFE5CC"), "wall_low": C("#B3C2AA"), "alu": C("#CDD1D2"), "moq": C("#3A7F97"),
    "cover": C("#F1EEE5"), "wood": C("#8A5634"), "floor": C("#5E6B63"), "steel": C("#40474C"),
    "chrome": C("#D3D8DB"), "ad": C("#E9DCC0"),
}


def _ad_tex(u, v):
    """Sun-faded poster: pastel blocks + a soft photo-like blob, no readable text."""
    out = np.empty(u.shape + (3,), F32); out[:] = C("#ECE2CB")
    uu = u / 0.46; vv = v / 0.34
    blk = (uu > 0.06) & (uu < 0.94) & (vv > 0.40) & (vv < 0.93)
    out[blk] = C("#BFD3D6")
    blob = ((uu - 0.36) / 0.20) ** 2 + ((vv - 0.68) / 0.16) ** 2 < 1
    out[blob] = C("#E8C3A8")
    for (a, b) in ((0.12, 0.30), (0.18, 0.24)):
        bar = (uu > 0.08) & (uu < 0.08 + b * 2.2) & (vv > a - 0.03) & (vv < a)
        out[bar] = C("#C9A9A0")
    stripe = (vv > 0.06) & (vv < 0.10)
    out[stripe] = C("#D9B9B2")
    return out


def _train_render_interior(seed="S07b"):
    """Rasterise the interior at 2x with a z-buffer; per-pixel sun through the windows."""
    SS = 2
    W2, H2 = TW * SS, TH * SS
    F, occ = _train_geometry()
    C0 = np.array(T_CAM_POS, np.float64)
    zb = np.full((H2, W2), np.inf, F32)
    fid = np.full((H2, W2), -1, np.int32)
    for i, f in enumerate(F):
        c = f["c"]; n = f["n"]
        if n @ (C0 - c[0]) <= 0:
            continue
        p2, z = _t_project(c)
        m, bb = paint.poly_mask_local([p2 * SS], pad=1, clip_hw=(H2, W2))
        if m is None:
            continue
        x0, y0, x1, y1 = bb
        yy, xx = np.mgrid[y0:y1, x0:x1].astype(np.float64)
        dx = ((xx + 0.5) / SS - T_CX) / T_F; dy = -((yy + 0.5) / SS - T_CY) / T_F
        den = n[0] * dx + n[1] * dy + n[2]
        t = ((c[0] - C0) @ n) / np.where(np.abs(den) < 1e-9, 1e-9, den)
        t = t.astype(F32)
        sub = zb[y0:y1, x0:x1]
        w = (m > 0.5) & (t < sub) & (t > 0)
        sub[w] = t[w]
        fid[y0:y1, x0:x1][w] = i
    has = fid >= 0
    yy, xx = np.mgrid[0:H2, 0:W2].astype(F32)
    dxr = ((xx + 0.5) / SS - T_CX) / T_F; dyr = -((yy + 0.5) / SS - T_CY) / T_F
    tz = np.where(has, zb, 6.0).astype(F32)
    Px = C0[0] + tz * dxr; Py = C0[1] + tz * dyr; Pz = C0[2] + tz
    N = np.array([f["n"] for f in F], F32)
    nrm = N[np.clip(fid, 0, None)]
    nrm[~has] = 0
    # ---- direct sun: ray toward the sun must leave through a window opening, unblocked
    L = SUN_T.astype(F32)
    ndl = np.clip(nrm @ L, 0, 1)
    s_w = (WALL_Z + 0.06 - Pz) / L[2]
    Hx = Px + s_w * L[0]; Hy = Py + s_w * L[1]
    trans = np.zeros_like(Px)
    for cxw, kind in WINDOWS:
        inw = (np.abs(Hx - cxw) < WIN_HALF - 0.03) & (Hy > WIN_Y0) & (Hy < WIN_Y1)
        if kind == "half":
            tr = np.where(Hy < RAIL_U[0], 1.0, 0.84)
            tr = np.where((Hy > RAIL_U[0]) & (Hy < RAIL_U[1]), 0.0, tr)
            tr = np.where((Hy > RAIL_L[0]) & (Hy < RAIL_L[1]), 0.0, tr)
            tr = np.where(Hy > RAIL_L[1], 0.72, tr)
        else:
            tr = np.where((Hy > RAIL_U[0]) & (Hy < RAIL_U[1]), 0.0, 0.80)
        trans = np.maximum(trans, np.where(inw, tr, 0.0))
    sun = (trans * (ndl > 0.02) * has).astype(F32)
    cand = sun > 0
    if cand.any():
        px, py, pz = Px[cand].astype(np.float64), Py[cand].astype(np.float64), Pz[cand].astype(np.float64)
        Ld = L.astype(np.float64)
        blocked = np.zeros(len(px), bool)
        eps = 0.004
        for (bx0, bx1, by0, by1, bz0, bz1) in occ:
            if bz1 < WALL_Z - 1.2 and by1 < 0.5:
                pass
            tmin = np.full(len(px), eps); tmax = (WALL_Z + 0.06 - pz) / Ld[2]
            for (o, d, lo, hi) in ((px, Ld[0], bx0, bx1), (py, Ld[1], by0, by1), (pz, Ld[2], bz0, bz1)):
                if abs(d) < 1e-9:
                    inside = (o >= lo) & (o <= hi)
                    tmin = np.where(inside, tmin, np.inf)
                    continue
                t1 = (lo - o) / d; t2 = (hi - o) / d
                tmin = np.maximum(tmin, np.minimum(t1, t2)); tmax = np.minimum(tmax, np.maximum(t1, t2))
            blocked |= tmax > tmin + 1e-4
        sv = sun[cand]; sv[blocked] = 0; sun[cand] = sv
    sun = _blur(sun, 1.2)
    # ---- albedo + textures
    alb = np.zeros((H2, W2, 3), F32)
    mats = np.array([f["mat"] for f in F])
    fab = _fabric_tex(seed)
    wood = paint.wood_grain((512, 512), (seed, "wood"))
    mot = _n01((512, 512), 40, (seed, "mot"), 3)
    for mname, base in MATS.items():
        ids = np.nonzero(mats == mname)[0]
        if len(ids) == 0:
            continue
        msk = np.isin(fid, ids)
        if not msk.any():
            continue
        ys_, xs_ = np.nonzero(msk)
        # plane coords
        fi = fid[ys_, xs_]
        eu = np.array([F[i]["eu"] for i in range(len(F))], F32)[fi]
        ev = np.array([F[i]["ev"] for i in range(len(F))], F32)[fi]
        P3 = np.stack([Px[ys_, xs_], Py[ys_, xs_], Pz[ys_, xs_]], 1)
        u = (P3 * eu).sum(1); v = (P3 * ev).sum(1)
        col = np.broadcast_to(base, (len(u), 3)).copy()
        if mname in ("moq",):
            tx = _sample_tex(fab, u[:, None], v[:, None], 0.0016)[:, 0]
            col *= (1 + tx[:, None] * 0.05)
        elif mname in ("wall", "wall_low", "floor", "steel"):
            tx = _sample_tex(mot, u[:, None], v[:, None], 0.006)[:, 0]
            col *= (1 + tx[:, None] * (0.02 if mname != "floor" else 0.05))
            if mname == "steel":
                slot = (np.mod(v * 40, 1.0) < 0.35) & (np.mod(u * 6, 1.0) < 0.8)
                col[slot] *= 0.62
        elif mname == "wood":
            tx = _sample_tex(wood, u[:, None] * 1.0, v[:, None], 0.0012)[:, 0]
            col *= (1 + tx[:, None] * 0.09)
        elif mname == "cover":
            tx = _sample_tex(fab, u[:, None], v[:, None], 0.0009)[:, 0]
            col *= (1 + tx[:, None] * 0.025)
        elif mname == "ad":
            ad_ids = ids
            o_u = np.array([F[i]["c"][0] @ F[i]["eu"] for i in range(len(F))], F32)[fi]
            o_v = np.array([F[i]["c"][0] @ F[i]["ev"] for i in range(len(F))], F32)[fi]
            col = _ad_tex(u - o_u, v - o_v)
            col = col * (1 + _sample_tex(mot, u[:, None], v[:, None], 0.002)[:, 0][:, None] * 0.03)
        alb[ys_, xs_] = np.clip(col, 0, 1)
    # ---- lighting (ambient by normal + window bounce + sun)
    up = np.clip(nrm[..., 1], 0, 1); down = np.clip(-nrm[..., 1], 0, 1)
    toward_cam = np.clip(-nrm[..., 2], 0, 1)
    side = np.abs(nrm[..., 0])
    amb = 0.64 + 0.16 * up - 0.12 * down + 0.05 * toward_cam - 0.02 * side
    # bounce glow from the bright windows onto nearby surfaces (falls off with distance)
    glow = np.zeros_like(Px)
    for cxw, _ in WINDOWS:
        dxw = np.maximum(np.abs(Px - cxw) - WIN_HALF, 0); dyw = np.maximum(np.maximum(WIN_Y0 - Py, Py - WIN_Y1), 0)
        dzw = np.abs(WALL_Z - Pz)
        glow += np.exp(-np.sqrt(dxw ** 2 + dyw ** 2 + (dzw * 1.4) ** 2) / 0.55) * 0.26
    # ambient occlusion in creases (screen-space from depth)
    zf = np.where(has, zb, 6.0).astype(F32)
    ao = np.clip((_blur(zf, 14) - zf) / 0.10, 0, 1) * has
    ao += np.clip((_blur(zf, 40) - zf) / 0.35, 0, 1) * 0.5 * has
    amb_rgb = C("#BCC3DC"); sun_rgb = C("#FFF3D6") * 1.30; glow_rgb = C("#F1F3EC")
    light_nosun = (amb_rgb * (amb * (1 - 0.42 * np.clip(ao, 0, 1)))[..., None] + glow_rgb * glow[..., None])
    lit_sun = sun_rgb * (sun * (0.35 + 0.65 * ndl))[..., None]
    img_nosun = np.clip(alb * light_nosun, 0, 1)
    img_sun = np.clip(alb * (light_nosun + lit_sun), 0, 1)
    # cool the shadows slightly toward the summer shadow family
    img_nosun = _mix(img_nosun, img_nosun * C("#5C6FA0") / C("#5C6FA0").max(), 0.10)
    img_sun = _mix(img_sun, img_sun * C("#5C6FA0") / C("#5C6FA0").max(), 0.10 * (1 - sun))
    # ---- glass panes (tint + faint reflection), alpha
    alpha = has.astype(F32)
    glass_a = np.zeros((H2, W2), F32)
    for cxw, kind in WINDOWS:
        x0w, x1w = cxw - WIN_HALF + 0.03, cxw + WIN_HALF - 0.03
        yspans = [(RAIL_U[1], RAIL_L[0], 0.16), (RAIL_L[1], WIN_Y1, 0.24)] if kind == "half" else \
            [(WIN_Y0, RAIL_U[0], 0.18), (RAIL_U[1], WIN_Y1, 0.18)]
        for (ya, yb, aa) in yspans:
            q, _ = _t_project([(x0w, ya, WALL_Z + 0.05), (x1w, ya, WALL_Z + 0.05), (x1w, yb, WALL_Z + 0.05),
                               (x0w, yb, WALL_Z + 0.05)])
            m = paint.poly_mask((H2, W2), [q * SS]) * (~has)
            glass_a = np.maximum(glass_a, m * aa)
    refl = np.clip(0.5 + 0.5 * np.sin((xx / SS * 0.004 - yy / SS * 0.003) * 6.0), 0, 1)
    gl_rgb = _mix(np.broadcast_to(C("#CFE0E2"), (H2, W2, 3)).copy(), C("#FFFFFF"), refl * 0.5)
    img_sun = np.where(has[..., None], img_sun, gl_rgb)
    img_nosun = np.where(has[..., None], img_nosun, gl_rgb)
    alpha = np.maximum(alpha, glass_a * (1 + refl * 0.3))
    # pole-shadow field: X where the pole must stand for its shadow to hit this pixel
    Zp = WALL_Z + POLE_DIST
    q = Px + (Zp - Pz) * (L[0] / L[2])
    ds = lambda a: cv2.resize(a, (TW, TH), interpolation=cv2.INTER_AREA)
    out = dict(img_sun=ds(img_sun), img_nosun=ds(img_nosun), alpha=ds(alpha.astype(F32)),
               sun=ds(sun * has), pole_q=ds(q.astype(F32)), has=ds(has.astype(F32)), fid=fid[::SS, ::SS])
    return out, F


def _paint_interior(R_):
    """Gouache pass over the rendered interior: brush strokes clipped per surface, crisp edges kept."""
    img = R_["img_sun"].copy(); img0 = R_["img_nosun"].copy()
    fid = R_["fid"]
    has = R_["has"] > 0.5
    var = _n01((TH, TW), 160, ("tr", "var"), 3)
    br = paint.Brush(34, 9, ("tr", "wb"), variants=5, angles=36, dry=0.35, taper=0.5, bend=0.05, softness=0.8)
    # strokes only well inside each surface (erode the per-face region) so edges stay crisp
    edges = cv2.Canny((fid % 251).astype(np.uint8), 0, 1) > 0
    edges |= cv2.Canny(np.clip(R_["sun"] * 255, 0, 255).astype(np.uint8), 40, 90) > 0
    inner = cv2.erode((~edges & has).astype(np.uint8), np.ones((9, 9), np.uint8)).astype(F32)
    for k, (src, dst) in enumerate(((R_["img_sun"], img), (R_["img_nosun"], img0))):
        paint.brush_pass(dst, src, inner, br, ("tr", "wbp"), density=0.5, angle=0.0, angle_jitter=0.08,
                         val_jitter=0.014, temp_jitter=0.008, sat_jitter=0.02, var_field=var, var_amount=0.008,
                         opacity=(0.35, 0.6), sample_blur=1.5)
        bad = np.abs(dst - src).max(-1) > 0.035
        bad = cv2.dilate(bad.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
        dst[bad] = src[bad]
    return img, img0


def _strip_sky(seed):
    Hs, Ws = SH, SW + 400
    yy = np.arange(Hs, dtype=F32)[:, None]
    t = np.clip(yy / STRIP_HOR, 0, 1) ** 1.4
    sky = (SKY_TOP + (SKY_HOR - SKY_TOP) * t[..., None]) * np.ones((1, Ws, 1), F32)
    br = paint.Brush(120, 24, (seed, "ssb"), variants=5, angles=36, dry=0.25, taper=0.5, bend=0.05, softness=0.9)
    paint.brush_pass(sky, sky.copy(), (yy < STRIP_HOR + 10).astype(F32) * np.ones((1, Ws), F32), br,
                     (seed, "ssp"), density=0.5, angle=0.0, angle_jitter=0.05, val_jitter=0.008, opacity=(0.4, 0.7),
                     sample_blur=3)
    sky = _seam_wrap(sky, SW, 400)
    pal = [C("#93A3CB"), C("#A9B8D8"), C("#DCE2EF"), C("#FBF8EF")]
    r = core.rng("stripclouds", seed)
    for i in range(16):
        cx = r.uniform(0, SW); big = r.uniform() < 0.35
        wd = r.uniform(220, 420) if big else r.uniform(90, 200)
        base = STRIP_HOR - r.uniform(4, 30)
        ht = wd * (r.uniform(0.55, 0.9) if big else r.uniform(0.35, 0.55))
        tw = [dict(x=cx, base=base, top=base - ht, wb=wd, wt=wd * 0.55, n=4 if big else 3, lean=r.uniform(-40, 40))]
        S = cumulus_spheres((seed, "sc", i), tw, kids=((0.5, 0.32, 6), (0.45, 0.28, 3)), under=0.1)
        rgb, a, (x0, y0) = paint_cumulus(S, (seed, "scp", i), SUN_M, pal, top_y=base - ht, base_y=base,
                                         haze_rgb=C("#CFE8F4"), haze_from=base - ht * 0.45, brush=(18, 7))
        _paste(sky, rgb, a, x0, y0, wrap_w=SW)
    return sky.astype(F32)


def _strip_far(seed):
    rgb = np.zeros((SH, SW, 3), F32); a = np.zeros((SH, SW), F32)
    r = core.rng("stripfar", seed)
    x = 200.0
    while x < SW - 300:
        wd = r.uniform(260, 1100); hgt = r.uniform(10, 34) * (wd / 700) ** 0.5
        xs = np.arange(0, wd, 2.0)
        u = xs / wd
        prof = np.sin(np.pi * u) ** 0.75 * hgt * (1 + 0.25 * np.sin(u * 8 + r.uniform(0, 6)))
        top = STRIP_HOR + 1 - prof
        poly = np.concatenate([np.stack([xs + x, top], 1), [[x + wd, STRIP_HOR + 2], [x, STRIP_HOR + 2]]])
        m, bb = paint.poly_mask_local([poly], pad=2, clip_hw=(SH, SW))
        if m is not None:
            bx0, by0, bx1, by1 = bb
            slope = np.gradient(np.interp(np.arange(bx0, bx1), xs + x, top))
            lit = np.clip(-slope * 0.6 + 0.5, 0, 1)[None, :]
            col = _mix(np.broadcast_to(C("#8DAACB"), (by1 - by0, bx1 - bx0, 3)).copy(), C("#AAC3DA"),
                       lit * np.ones((by1 - by0, 1), F32))
            col = _mix(col, C("#C3DCEC"), 0.25)
            _paste(rgb, col, m, bx0, by0)
            _paste_alpha(a, m, bx0, by0)
        x += wd + r.uniform(300, 1400)
    return np.dstack([rgb, a])


def _strip_sea(seed):
    Ws = SW + 400
    yy = np.arange(SH, dtype=F32)[:, None]
    d = np.clip((yy - STRIP_HOR) / 190.0, 0, 1)
    sea = _mix(np.broadcast_to(C("#8EBEDF"), (SH, Ws, 3)).copy(), SEA, (d ** 0.5) * np.ones((1, Ws), F32))
    sea = _mix(sea, C("#3474B2"), np.clip((yy - STRIP_HOR - 150) / 200.0, 0, 1) * np.ones((1, Ws), F32))
    m = (yy >= STRIP_HOR).astype(F32) * np.ones((1, Ws), F32)
    br = paint.Brush(50, 3.2, (seed, "sseab"), variants=5, angles=36, dry=0.3, taper=0.6, bend=0.02)
    paint.brush_pass(sea, sea.copy(), m, br, (seed, "sseap"), density=0.9, angle=0.0, angle_jitter=0.02,
                     val_jitter=0.05, temp_jitter=0.01, sat_jitter=0.03, opacity=(0.4, 0.75))
    sea = _seam_wrap(sea, SW, 400)
    sea = _mix(sea, C("#D3EBF5"), np.exp(-((yy - STRIP_HOR) / 4.0) ** 2) * 0.5 * np.ones((1, SW), F32))
    glints = []
    for k in range(2):
        r = core.rng("sglint", seed, k)
        g = np.zeros((SH, SW), F32)
        n = 1500
        xs = r.uniform(0, SW, n); ys = STRIP_HOR + 2 + (r.uniform(0, 1, n) ** 1.4) * 200
        for x, y in zip(xs, ys):
            Lg = (1.5 + (y - STRIP_HOR) / 200 * 6) * r.uniform(0.6, 1.4)
            cv2.line(g, (int(x - Lg), int(y)), (int(x + Lg), int(y)), float(r.uniform(0.3, 1.0)), 1, cv2.LINE_AA)
        glints.append(_blur(g, 0.5))
    return np.dstack([sea, m[:, :SW]]), glints


def _strip_mid(seed):
    """Breakwater + rocky outcrops ~100 m away (just under the horizon)."""
    rgb = np.zeros((SH, SW, 3), F32); a = np.zeros((SH, SW), F32)
    r = core.rng("stripmid", seed)
    x = 100.0
    while x < SW:
        kind = r.uniform()
        if kind < 0.45:          # concrete breakwater segment
            wd = r.uniform(500, 1300); y_top = STRIP_HOR + r.uniform(30, 44); th = r.uniform(9, 13)
            poly = np.array([[x, y_top], [x + wd, y_top + r.uniform(-2, 2)], [x + wd, y_top + th], [x, y_top + th]])
            m, bb = paint.poly_mask_local([poly], pad=2, clip_hw=(SH, SW))
            if m is not None:
                bx0, by0, bx1, by1 = bb
                yl = np.arange(by0, by1, dtype=F32)[:, None]
                col = _mix(np.broadcast_to(C("#E6E1D3"), (by1 - by0, bx1 - bx0, 3)).copy(), C("#9AA3AE"),
                           np.clip((yl - y_top) / 3.0, 0, 1) * np.ones((1, bx1 - bx0), F32))
                _paste(rgb, col, m, bx0, by0, wrap_w=SW)
                _paste_alpha(a, m, bx0, by0, wrap_w=SW)
            # tetrapod row at its foot: small lumps, lit top-right
            jx = x
            while jx < x + wd:
                jx += r.uniform(5, 26)
                tx = jx; ty = y_top + th + r.uniform(-1, 3)
                sz = r.uniform(0.6, 1.25)
                for (ox, oy, rr, col) in ((0, 0, 3.6 * sz, "#7D8590"), (1.0 * sz, -1.2 * sz, 2.0 * sz, "#B9BAB5")):
                    mm = np.zeros((24, 24), np.uint8)
                    cv2.ellipse(mm, (int((12 + ox) * 4), int((12 + oy) * 4)), (int(rr * 4), int(rr * 0.75 * 4)),
                                float(r.uniform(-30, 30)), 0, 360, 255, -1, cv2.LINE_AA, 2)
                    mf = mm.astype(F32) / 255
                    _paste(rgb, np.broadcast_to(C(col), (24, 24, 3)), mf, int(tx) - 12, int(ty) - 12, wrap_w=SW)
                    _paste_alpha(a, mf, int(tx) - 12, int(ty) - 12, wrap_w=SW)
            x += wd + r.uniform(200, 700)
        else:                    # rock outcrop with foam
            wd = r.uniform(120, 420); y_top = STRIP_HOR + r.uniform(22, 60)
            tw = [dict(x=x + wd / 2, base=y_top + wd * 0.10, top=y_top - wd * 0.12, wb=wd * 0.5, wt=wd * 0.3, n=3)]
            S = cumulus_spheres((seed, "rk", int(x)), tw, kids=((0.5, 0.3, 5),), under=0.2)
            c2, a2, (qx, qy) = paint_cumulus(S, (seed, "rkp", int(x)), SUN_M,
                                             [C("#2E3440"), C("#4A505C"), C("#706F6E"), C("#9E9484")],
                                             top_y=y_top - wd * 0.15, base_y=y_top + wd * 0.1, brush=(10, 4), pad=8,
                                             edge_soft=0.4, big_sigma=8)
            yl = (np.arange(c2.shape[0]) + qy)[:, None]
            a2 = a2 * (yl < y_top + wd * 0.07)
            _paste(rgb, c2, a2.astype(F32), qx, qy, wrap_w=SW)
            _paste_alpha(a, a2.astype(F32), qx, qy, wrap_w=SW)
            fy = y_top + wd * 0.07
            fm = paint.line_mask((SH, SW), [np.array([[x + wd * 0.05, fy], [x + wd * 0.95, fy + 1]])], width=2.2, taper=0.6)
            _paste(rgb, np.broadcast_to(C("#F4F8F8"), (SH, SW, 3)), fm * 0.9, 0, 0)
            _paste_alpha(a, fm * 0.9, 0, 0)
            x += wd + r.uniform(300, 900)
    return np.dstack([rgb, a])


def _strip_near(seed):
    """Trackside bushes + utility poles, motion-blurred along x (they pass at ~2600 px/s)."""
    rgb = np.zeros((SH, SW, 3), F32); a = np.zeros((SH, SW), F32)
    r = core.rng("stripnear", seed)
    pal = [C("#14302A"), C("#24483A"), C("#3E6E45"), C("#6E9E4C")]
    x = 0.0
    while x < SW:
        wd = r.uniform(160, 520); top = SH - r.uniform(170, 260)
        blobs = paint.crown_blobs(x + wd / 2, top + 110, wd / 2, 120, (seed, "bush", int(x)), n=40, rmin=0.14,
                                  rmax=0.35, flat_bottom=0.0)
        c2, m2, t2, bb = paint.clump_local(blobs, pal, (seed, "bushp", int(x)), light=SUN_M, edge_rough=3, edge_scale=6)
        _paste(rgb, c2, m2, bb[0], bb[1], wrap_w=SW)
        _paste_alpha(a, m2, bb[0], bb[1], wrap_w=SW)
        x += wd * r.uniform(0.4, 1.4)
    # utility poles
    for xp in POLES_STRIP_X:
        w = 58
        pole = np.array([[xp - w / 2, -10], [xp + w / 2, -10], [xp + w / 2 + 3, SH + 10], [xp - w / 2 - 3, SH + 10]])
        m = paint.poly_mask((SH, SW), [pole])
        xg = np.arange(SW, dtype=F32)[None, :]
        u = np.clip((xg - xp) / (w / 2), -1, 1)
        tone = np.clip(0.5 - 0.55 * u, 0, 1) * np.ones((SH, 1), F32)
        col = paint.ramp(tone, (0.35, 0.6), [C("#3F444C"), C("#646A71"), C("#9A968C")], soft=0.06)
        rgb = _mix(rgb, col, m); a = np.maximum(a, m)
        for yb in (60, 120):     # crossarm stubs / step bolts
            arm = paint.poly_mask((SH, SW), [np.array([[xp - 120, yb], [xp + 120, yb], [xp + 120, yb + 14], [xp - 120, yb + 14]])])
            rgb = _mix(rgb, C("#6B6F75"), arm); a = np.maximum(a, arm)
    # motion blur along x (premultiplied)
    k = 48
    ker = np.ones((1, k), F32) / k
    pm = rgb * a[..., None]
    wrapx = lambda im: np.concatenate([im[:, -k:], im, im[:, :k]], 1)
    pm = cv2.filter2D(wrapx(pm), -1, ker, borderType=cv2.BORDER_REPLICATE)[:, k:-k]
    ab = cv2.filter2D(wrapx(a), -1, ker, borderType=cv2.BORDER_REPLICATE)[:, k:-k]
    rgb = pm / np.maximum(ab[..., None], 1e-4)
    return np.dstack([np.clip(rgb, 0, 1), ab])


def build_train(seed="S07b"):
    R_, F = _train_render_interior(seed)
    img_sun, img_nosun = _paint_interior(R_)
    # straps (front layer): vinyl band + ring, hanging over the aisle
    front = np.zeros((TH, TW, 4), F32)
    straps = []
    for (X, sway) in ((-0.40, 0.0), (0.28, 0.0)):
        Zs = 0.20
        top = _t_project([(X, 2.10, Zs)])[0][0]; bot = _t_project([(X, 1.56, Zs)])[0][0]
        ring_c = _t_project([(X, 1.50, Zs)])[0][0]
        sc = T_F / (Zs - T_CAM_POS[2])
        wband = 0.032 * sc
        band = np.array([[top[0] - wband / 2, top[1]], [top[0] + wband / 2, top[1]], [bot[0] + wband / 2, bot[1]],
                         [bot[0] - wband / 2, bot[1]]])
        m = paint.poly_mask((TH, TW), [band])
        u = np.clip((np.arange(TW, dtype=F32)[None, :] - top[0]) / (wband / 2), -1, 1) * np.ones((TH, 1), F32)
        col = paint.ramp(np.clip(0.55 - 0.5 * u, 0, 1), (0.4,), [C("#B9B4AC"), C("#ECE7DC")], soft=0.05)
        front[..., :3] = _mix(front[..., :3], col, m); front[..., 3] = np.maximum(front[..., 3], m)
        rr = 0.065 * sc
        ring = np.zeros((TH, TW), np.uint8)
        cv2.ellipse(ring, (int(ring_c[0] * 4), int(ring_c[1] * 4)), (int(rr * 4), int(rr * 0.82 * 4)), 0, 0, 360, 255,
                    int(0.017 * sc), cv2.LINE_AA, 2)
        rm = ring.astype(F32) / 255
        front[..., :3] = _mix(front[..., :3], C("#F3F1EA"), rm); front[..., 3] = np.maximum(front[..., 3], rm)
        straps.append({"pivot_px": [float(top[0]), float(top[1])], "ring_px": [float(ring_c[0]), float(ring_c[1])]})
    sky = _strip_sky(seed)
    far = _strip_far(seed)
    sea, (g1, g2) = _strip_sea(seed)
    mid = _strip_mid(seed)
    near = _strip_near(seed)
    qmin, qmax = float(R_["pole_q"].min()), float(R_["pole_q"].max())
    layers = {
        "interior": np.dstack([img_sun, R_["alpha"]]),
        "interior_nosun": img_nosun,
        "sun_mask": np.clip(R_["sun"], 0, 1),
        "pole_q": (R_["pole_q"] - qmin) / (qmax - qmin),
        "front": front,
        "ext_sky": sky, "ext_far": far, "ext_sea": sea, "ext_mid": mid, "ext_near": near,
        "ext_glint_a": g1, "ext_glint_b": g2,
    }
    wins = {}
    for cxw, kind in WINDOWS:
        q, _ = _t_project([(cxw - WIN_HALF, WIN_Y1, WALL_Z), (cxw + WIN_HALF, WIN_Y1, WALL_Z),
                           (cxw + WIN_HALF, WIN_Y0, WALL_Z), (cxw - WIN_HALF, WIN_Y0, WALL_Z)])
        wins["%+.2f" % cxw] = {"kind": kind, "quad_px_TL_TR_BR_BL": q.tolist()}
    layout = {
        "name": TRAIN, "canvas": [TW, TH], "strip": [SW, SH],
        "camera": {"pos_m": list(T_CAM_POS), "focal_px": T_F, "cx": T_CX, "cy": T_CY, "yaw": 0, "pitch": 0,
                   "note": "train world: X right (rear), Y up, Z to the window wall; train runs toward -X (frame left)"},
        "horizon_y": T_CY, "strip_to_screen_dy": STRIP_DY,
        "windows": wins, "window_main_px": wins["+0.00"]["quad_px_TL_TR_BR_BL"],
        "window_open_y_m": [WIN_Y0, RAIL_U[0]], "glass_y_m": [RAIL_U[1], WIN_Y1],
        "sun_dir_world": SUN_T.tolist(),
        "sun_note": "strong summer sun from outside the window wall, from the front of the train (frame left), "
                    "elevation ~33 deg; key #FFF6DC x1.3, interior shadows cool (#B3BCD8 ambient)",
        "seat_m": [0.52, SEAT_Y, 1.10], "seat_px": _t_project([(0.52, SEAT_Y, 1.10)])[0][0].tolist(),
        "px_per_m_at_robot": T_F / (1.10 - T_CAM_POS[2]),
        "speeds_px_s": SPEEDS, "sea_row_speed": "px/s = 3.0 * (strip_y - %d)" % STRIP_HOR,
        "poles": {"strip_x": list(POLES_STRIP_X), "dist_outside_wall_m": POLE_DIST, "speed_m_s": TRAIN_V,
                  "pole_q_range_m": [qmin, qmax]},
        "straps": straps,
        "layer_order": ["window_frame(t)", "interior (sun dimmed by pole_shadow)", "ROBOT", "front (straps)"],
    }
    return layers, layout


def save_train(layers, layout):
    return paint.save_layers(TRAIN, layers, layout)


def load_train():
    return paint.load_layers(TRAIN)

# ---------------------------------------------------------- train animation

_TC = {}


def _strip_map(t):
    key = ("maps",)
    if key not in _TC:
        yy, xx = np.mgrid[0:TH, 0:TW].astype(F32)
        _TC[key] = (xx, yy - STRIP_DY)
    return _TC[key]


def _scroll(layer, off_x, rows=None):
    xx, ys = _strip_map(0)
    if rows is None:
        mx = xx - off_x
    else:
        mx = xx - rows
    mx = np.mod(mx, SW).astype(F32)
    my = np.clip(ys, 0, SH - 1).astype(F32)
    return cv2.remap(layer, mx, my, cv2.INTER_LINEAR, borderMode=cv2.BORDER_WRAP)


def window_frame(layers, t):
    """Outside view at time t: (1080,1920,3).  Content moves toward frame right (train goes left)."""
    L = layers
    out = _scroll(L["ext_sky"], SPEEDS["sky"] * t)
    top = (np.arange(TH)[:, None] < STRIP_DY)
    out = np.where(top[..., None], SKY_TOP, out)
    far = _scroll(L["ext_far"], SPEEDS["far"] * t)
    out = _mix(out, far[..., :3], far[..., 3])
    xx, ys = _strip_map(0)
    sea_off = 3.0 * np.clip(ys - STRIP_HOR, 0, None) * t
    sea = _scroll(L["ext_sea"], 0, rows=sea_off)
    out = _mix(out, sea[..., :3], sea[..., 3])
    gl = L["ext_glint_a"] if int(math.floor(t * 10)) % 2 == 0 else L["ext_glint_b"]
    g = _scroll(gl, 0, rows=sea_off)
    out = np.clip(out + g[..., None] * C("#FFF6DC") * 0.8, 0, 1)
    mid = _scroll(L["ext_mid"], SPEEDS["mid"] * t)
    out = _mix(out, mid[..., :3], mid[..., 3])
    near = _scroll(L["ext_near"], SPEEDS["near"] * t)
    out = _mix(out, near[..., :3], near[..., 3])
    return out.astype(F32)


def _pole_X(t):
    """World X (m) of each pole at time t (they move toward +X)."""
    off = SPEEDS["near"] * t
    xs = []
    for xp in POLES_STRIP_X:
        for k in (-1, 0, 1, 2):
            sx = xp + off + k * SW
            xs.append((sx - T_CX) / PX_PER_M_POLE)
    return np.array(xs)


def pole_band(layers, t, half_w=0.22, shutter=1.0 / 30):
    """(1080,1920) 0..1: fraction of the frame interval a pixel spends in a passing pole's shadow."""
    lay = layers["layout"]
    qmin, qmax = lay["poles"]["pole_q_range_m"]
    q = layers["pole_q"] * (qmax - qmin) + qmin
    Lm = TRAIN_V * shutter
    out = np.zeros_like(q)
    for X in _pole_X(t):
        a0 = np.maximum(q - half_w, X - Lm / 2); a1 = np.minimum(q + half_w, X + Lm / 2)
        out = np.maximum(out, np.clip(a1 - a0, 0, None) / Lm)
    return np.clip(out * 1.0, 0, 1).astype(F32)


def pole_shadow(layers, t):
    return (pole_band(layers, t) * layers["sun_mask"]).astype(F32)


def interior_frame(layers, t, strength=0.85):
    it = layers["interior"]
    sh = pole_band(layers, t) * strength
    rgb = it[..., :3] + (layers["interior_nosun"] - it[..., :3]) * sh[..., None]
    return np.dstack([rgb, it[..., 3]]).astype(F32)


def train_shake(t):
    """Tiny rail vibration (px) + the 'gatan-goton' joint bumps every 25 m (two bogies)."""
    dx = 0.35 * math.sin(2 * math.pi * 7.3 * t) + 0.25 * math.sin(2 * math.pi * 11.7 * t + 1.0)
    dy = 0.45 * math.sin(2 * math.pi * 5.1 * t + 0.4)
    period = 25.0 / TRAIN_V
    for k in range(-1, 4):
        for off in (0.0, 0.16):
            tk = 0.55 + k * period + off
            dy += 1.6 * math.exp(-((t - tk) / 0.035) ** 2)
    return dx, dy


def train_surface_points():
    """World point (train frame, m) seen at every interior pixel (1080,1920,3); NaN in the window
    holes.  For casting the robot's shadow onto the seats / backrest (depth test in light space)."""
    F, _ = _train_geometry()
    C0 = np.array(T_CAM_POS, np.float64)
    zb = np.full((TH, TW), np.inf, F32)
    for f in F:
        c = f["c"]; n = f["n"]
        if n @ (C0 - c[0]) <= 0:
            continue
        p2, z = _t_project(c)
        m, bb = paint.poly_mask_local([p2], pad=1, clip_hw=(TH, TW))
        if m is None:
            continue
        x0, y0, x1, y1 = bb
        yy, xx = np.mgrid[y0:y1, x0:x1].astype(np.float64)
        dx = ((xx + 0.5) - T_CX) / T_F; dy = -((yy + 0.5) - T_CY) / T_F
        den = n[0] * dx + n[1] * dy + n[2]
        t = (((c[0] - C0) @ n) / np.where(np.abs(den) < 1e-9, 1e-9, den)).astype(F32)
        sub = zb[y0:y1, x0:x1]
        w = (m > 0.5) & (t < sub) & (t > 0)
        sub[w] = t[w]
    yy, xx = np.mgrid[0:TH, 0:TW].astype(F32)
    dxr = ((xx + 0.5) - T_CX) / T_F; dyr = -((yy + 0.5) - T_CY) / T_F
    ok = np.isfinite(zb)
    tz = np.where(ok, zb, np.nan).astype(F32)
    return np.stack([C0[0] + tz * dxr, C0[1] + tz * dyr, C0[2] + tz], -1).astype(F32)

# ================================================================== TRAIN v2 (facing-seat camera)
# Same carriage, same materials and light; the camera sits on the facing bench of the robot's box,
# looking toward the rear (+X) and a little toward the window wall, so the robot (on the bench at
# X 0.33..0.80) is seen 3/4 front with the windows beside / behind it.  Exterior strips of the v1
# set are mapped onto world planes (their v1 depths), so the parallax and the pole schedule match.
TRAIN2 = "train_summer_v2"
V2_POS = (-1.02, 1.16, 0.535)          # paint pass: 0.18 m back along the view axis ...
V2_YAW, V2_F, V2_CX, V2_CY = 62.0, 1010.0, 960.0, 330.0     # ... with a longer lens (was 900 px)
V2_GONE = ((0, -1), (-1, 1))          # sea-side benches at / behind the camera (bay, side): not built
V2_X_HI = 6.4
WINDOWS2 = [(-BAY, "closed"), (0.0, "half"), (BAY, "half"), (2 * BAY, "closed"), (3 * BAY, "half")]
V2_BAYS = (-1, 0, 1, 2, 3)
LAYER_D = {"sky": 3000.0, "far": 2500.0, "mid": 100.0, "near": WALL_Z + POLE_DIST - T_CAM_POS[2]}
SEA_DROP = 4.0
MATS2 = dict(MATS, ceil=C("#ECE5D2"), glow=C("#EEF4F1"), lamp=C("#FBFAF1"), door=C("#8F9BA4"), rail=C("#C3C8CC"))
UNLIT = ("glow", "lamp")
MID2 = {n: i for i, n in enumerate(MATS2)}


def _ism(mid, *names):
    return np.isin(mid, [MID2[n] for n in names])


STRAP_RAIL_Y = 2.05
STRAP_RAIL_Z = (0.30, -0.30)
STRAP_X0 = 0.45
# paint pass (v2): atmosphere toward the far end, AO tint, ink lines, hand wobble
HAZE_RGB = C("#DDE4EB")
HAZE_D0, HAZE_D1, HAZE_MAX = 1.7, 8.5, 0.34
AO_TINT_V2 = np.array([0.60, 0.62, 0.80], F32)       # same blue-violet AO multiply as the genkan set
INK_RGB = C("#3B3338")
WOBBLE_AMP, WOBBLE_SCALE = 0.9, 70.0


def _haze_amt(dist):
    """Atmosphere toward the far end of the car (0 near the camera)."""
    return (HAZE_MAX * np.clip((dist - HAZE_D0) / (HAZE_D1 - HAZE_D0), 0, 1) ** 1.1).astype(F32)


def _v2_wobble_maps():
    """Fixed low-frequency displacement (px) that makes the set's straight edges hand-drawn."""
    if "wob" in _V2W:
        return _V2W["wob"]
    dx = _n01((TH, TW), WOBBLE_SCALE, ("v2wob", "x"), 3) * WOBBLE_AMP + \
        _n01((TH, TW), 16.0, ("v2wob", "fx"), 2) * 0.3
    dy = _n01((TH, TW), WOBBLE_SCALE, ("v2wob", "y"), 3) * WOBBLE_AMP + \
        _n01((TH, TW), 16.0, ("v2wob", "fy"), 2) * 0.3
    yy, xx = np.mgrid[0:TH, 0:TW].astype(F32)
    _V2W["wob"] = ((xx + dx).astype(F32), (yy + dy).astype(F32))
    return _V2W["wob"]


_V2W = {}


def _wob(a, nearest=False):
    mx, my = _v2_wobble_maps()
    return cv2.remap(a, mx, my, cv2.INTER_NEAREST if nearest else cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)


def _paint_tex(seed, n=1024, streak_angle=0.0):
    """Gouache wall/ceiling/floor variation (zero mean, std ~1): broad blotches, mid mottling and
    faint strokes along the surface's long axis."""
    big = _n01((n, n), 220, (seed, "big"), 3)
    mid = _n01((n, n), 40, (seed, "mid"), 3)
    st = paint.streaks((n, n), 120, 10, streak_angle, (seed, "st"), 2)
    st = st / (st.std() + 1e-6)
    t = big * 0.62 + mid * 0.30 + st * 0.32
    return (t / (t.std() + 1e-6)).astype(F32)


def _ao_v2(Px, Py, Pz, mpx, has):
    """Analytic ambient occlusion of the carriage: floor/wall/ceiling corners, under and around the
    benches, below the luggage racks, the seat creases."""
    ex = lambda d, s: np.exp(-np.clip(d, 0, None) / s)
    az = np.abs(Pz)
    ao = np.zeros_like(Px)
    benches = []
    for k in V2_BAYS:
        o = k * BAY
        for side, (x0, x1) in ((1, (o + 0.33, o + 0.92)), (-1, (o - 0.92, o - 0.33))):
            for zs in (1, -1):
                if zs == 1 and (k, side) in V2_GONE:
                    continue                      # benches at / behind the camera are not in the set
                benches.append((side, x0, x1, (0.45, WALL_Z - 0.02) if zs == 1 else (-WALL_Z + 0.02, -0.45), o))
    m = _ism(mpx, "floor") & has
    if m.any():
        a = 0.50 * ex(WALL_Z - az, 0.10) + 0.40 * ex(V2_X_HI - Px, 0.14)
        for side, x0, x1, (z0, z1), o in benches:
            dx = np.maximum(np.maximum(x0 - Px, Px - x1), 0)
            dz = np.maximum(np.maximum(z0 - Pz, Pz - z1), 0)
            a = np.maximum(a, np.where((dx == 0) & (dz == 0), 0.80, 0.62 * ex(np.hypot(dx, dz), 0.10)))
        ao = np.where(m, a, ao)
    m = _ism(mpx, "wall", "wall_low", "door") & has
    if m.any():
        a = 0.50 * ex(Py, 0.09) + 0.38 * ex(2.12 - Py, 0.07) + 0.30 * ex(WALL_Z - az, 0.06) * (Px > V2_X_HI - 0.05)
        for side, x0, x1, (z0, z1), o in benches:
            on = np.where(z0 > 0, Pz > 1.0, Pz < -1.0)
            dx = np.maximum(np.maximum(x0 - Px, Px - x1), 0)
            d = np.hypot(dx, np.maximum(Py - 1.13, 0))
            a = np.maximum(a, np.where(on, 0.55 * ex(d, 0.05), 0))
        a = np.maximum(a, 0.42 * ex(1.86 - Py, 0.12) * (Py < 1.86) * (Py > 1.2) * (Pz > 1.0))   # under the racks
        ao = np.where(m, a, ao)
    m = _ism(mpx, "ceil") & has
    if m.any():
        a = 0.40 * ex(Py - 2.12, 0.07) + 0.12 * ex(np.abs(az - 0.55), 0.05)
        for k in V2_BAYS:
            xl = k * BAY + 0.92
            dx = np.maximum(np.abs(Px - xl) - 0.55, 0)
            a = np.maximum(a, 0.30 * ex(np.hypot(dx, np.maximum(az - 0.10, 0)), 0.06))
        for zr in STRAP_RAIL_Z:
            a = np.maximum(a, 0.22 * ex(np.abs(Pz - zr), 0.05) * (Px > STRAP_X0 - 0.1))
        ao = np.where(m, a, ao)
    m = _ism(mpx, "moq") & has
    if m.any():
        a = 0.40 * ex(WALL_Z - 0.02 - az, 0.04)
        for side, x0, x1, (z0, z1), o in benches:
            xb = o + 0.80 if side == 1 else o - 0.80
            inb = (Pz >= z0 - 0.01) & (Pz <= z1 + 0.01) & (Px >= x0 - 0.01) & (Px <= x1 + 0.01)
            d = np.hypot(np.abs(Px - xb), np.abs(Py - SEAT_Y))
            a = np.maximum(a, np.where(inb, 0.5 * ex(d, 0.05), 0))
        ao = np.where(m, a, ao)
    m = _ism(mpx, "steel") & has
    if m.any():
        ao = np.where(m, 0.65 * ex(0.30 - Py, 0.07) + 0.3 * ex(Py, 0.05), ao)
    return np.clip(ao, 0, 1).astype(F32)


def _bounce_v2(Px, Py, Pz, nrm, has, sun, alb, d, tz, cam, ss, n_src=700, low=8):
    """One-bounce light from the sunlit patches (vector irradiance at low resolution, dotted with the
    pixel normal at full resolution).  Returns (H,W,3) irradiance in the units of the sun term."""
    H, W = Px.shape
    dn = np.linalg.norm(d, axis=-1)
    cand = (sun > 0.3) & has
    ys, xs = np.nonzero(cand)
    if len(ys) == 0:
        return np.zeros((H, W, 3), F32)
    r = core.rng("v2bounce", len(ys))
    cos_off = 1.0 / dn[ys, xs]
    nd = np.abs((nrm[ys, xs] * (d[ys, xs] / dn[ys, xs, None])).sum(-1))
    area = (tz[ys, xs] / (cam.f * ss)) ** 2 * cos_off / np.maximum(nd, 0.25)
    pick = r.choice(len(ys), size=min(n_src, len(ys)), replace=False)
    w = area[pick] * (len(ys) / float(len(pick)))
    S = np.stack([Px[ys, xs][pick], Py[ys, xs][pick], Pz[ys, xs][pick]], 1).astype(F32)
    nS = nrm[ys, xs][pick].astype(F32)
    Lr = (alb[ys, xs][pick] * (SUN_RGB_V2 * sun[ys, xs][pick, None]) / np.pi).astype(F32)      # radiance
    hl, wl = H // low, W // low
    P = np.stack([cv2.resize(a, (wl, hl), interpolation=cv2.INTER_AREA) for a in (Px, Py, Pz)], -1).reshape(-1, 3)
    E = np.zeros((len(P), 3, 3), F32)          # (receiver, xyz, rgb)
    for i0 in range(0, len(S), 64):
        Sv = S[i0:i0 + 64]
        dv = Sv[None, :, :] - P[:, None, :]
        r2 = np.maximum((dv ** 2).sum(-1), 0.04)
        om = dv / np.sqrt(r2)[..., None]
        ce = np.clip(-(om * nS[None, i0:i0 + 64]).sum(-1), 0, 1) * w[None, i0:i0 + 64] / r2
        E += np.einsum("pk,pkx,kc->pxc", ce.astype(F32), om.astype(F32), Lr[i0:i0 + 64])
    E = E.reshape(hl, wl, 9)
    E = cv2.resize(cv2.GaussianBlur(E, (0, 0), 1.0), (W, H), interpolation=cv2.INTER_LINEAR).reshape(H, W, 3, 3)
    out = np.clip(np.einsum("hwx,hwxc->hwc", nrm.astype(F32), E), 0, None)
    return (out * has[..., None]).astype(F32)


SUN_RGB_V2 = C("#FFF3D6") * 1.30
BOUNCE_WARM = C("#FFD7A6")


def _gbuffer_lines(dist, nrm, mats_px, has, ss):
    """Ink line mask (2x buffer, 0..1) at depth steps (nearer side), creases and material changes."""
    H, W = dist.shape
    out = np.zeros((H, W), F32)
    for (dy_, dx_) in ((0, 1), (1, 0), (0, -1), (-1, 0)):
        dn = np.roll(np.roll(dist, dy_, 0), dx_, 1)
        hn = np.roll(np.roll(has, dy_, 0), dx_, 1)
        nn = np.roll(np.roll(nrm, dy_, 0), dx_, 1)
        mn = np.roll(np.roll(mats_px, dy_, 0), dx_, 1)
        near = has & ((~hn) | (dn > dist * 1.035 + 0.01))
        crease = has & hn & ((nrm * nn).sum(-1) < 0.85) & (np.abs(dn - dist) < dist * 0.05 + 0.02)
        matc = has & hn & (mn != mats_px) & (np.abs(dn - dist) < dist * 0.05 + 0.02)
        out = np.maximum(out, (near | crease | matc).astype(F32))
    # drop tiny fragments (thin slivers alias into dotted rows)
    n_, lab, stats, _ = cv2.connectedComponentsWithStats((out > 0).astype(np.uint8), connectivity=8)
    keep = np.zeros(n_, bool)
    keep[1:] = (stats[1:, cv2.CC_STAT_AREA] >= 14 * ss) | (np.maximum(stats[1:, cv2.CC_STAT_WIDTH],
                                                                       stats[1:, cv2.CC_STAT_HEIGHT]) >= 12 * ss)
    out = keep[lab].astype(F32)
    # nearer lines a touch thicker
    thick = cv2.dilate(out, np.ones((2, 2), np.uint8))
    k = np.clip((2.6 - dist) / 1.2, 0, 1)
    out = np.maximum(out, thick * k)
    return out


def v2_camera():
    return paint.Camera(pos=V2_POS, yaw_deg=V2_YAW, pitch_deg=0.0, f=V2_F, cx=V2_CX, cy=V2_CY)


def _train_geometry_v2():
    F, occ = _train_geometry(windows=WINDOWS2, bays=V2_BAYS, x_lo=-3.4, x_hi=V2_X_HI)
    # the camera sits on the facing bench of bay 0: drop that bench (cushion, base, backrest, cover, handle)
    def _own_bench(c):
        c = np.asarray(c)
        return (c[:, 0] <= -0.32).all() and (c[:, 0] >= -1.55).all() and (c[:, 2] >= 0.44).all() and \
            (c[:, 2] <= 1.39).all() and (c[:, 1] <= 1.21).all()
    F = [f for f in F if not _own_bench(f["c"])]
    occ = [b for b in occ if not (b[0] >= -1.55 and b[1] <= -0.32 and b[4] >= 0.44 and b[3] <= 1.21)]
    Zw = WALL_Z
    _face(F, [(-3.4, 0.0, -Zw), (V2_X_HI, 0.0, -Zw), (V2_X_HI, 0.0, 0.0), (-3.4, 0.0, 0.0)], (0, 1, 0), "floor",
          (1, 0, 0), (0, 0, 1))
    xs = [-3.4]
    for cxw, _ in WINDOWS2:
        xs += [cxw - WIN_HALF, cxw + WIN_HALF]
    xs += [V2_X_HI]
    for i in range(len(xs) - 1):
        xa, xb = xs[i], xs[i + 1]
        if i % 2 == 1:
            _face(F, [(xa, WIN_Y0, -Zw), (xb, WIN_Y0, -Zw), (xb, WIN_Y1, -Zw), (xa, WIN_Y1, -Zw)], (0, 0, 1), "glow",
                  (1, 0, 0), (0, 1, 0))
            pieces = [(0.0, WIN_Y0), (WIN_Y1, 2.6)]
        else:
            pieces = [(0.0, 2.6)]
        for (ya, yb) in pieces:
            for (y_lo, y_hi, mat) in ((ya, min(yb, WIN_Y0), "wall_low"), (max(ya, WIN_Y0), yb, "wall")):
                if y_hi - y_lo > 1e-4:
                    _face(F, [(xa, y_lo, -Zw), (xb, y_lo, -Zw), (xb, y_hi, -Zw), (xa, y_hi, -Zw)], (0, 0, 1), mat,
                          (1, 0, 0), (0, 1, 0))
    for k in V2_BAYS:
        o = k * BAY
        for side in (-1, 1):
            if side == 1:
                cx0, cx1, bx0, bx1, base = o + 0.33, o + 0.80, o + 0.80, o + 0.92, (o + 0.40, o + 0.80)
            else:
                cx0, cx1, bx0, bx1, base = o - 0.80, o - 0.33, o - 0.92, o - 0.80, (o - 0.80, o - 0.40)
            occ.append(_box(F, cx0, cx1, 0.30, SEAT_Y, -Zw + 0.02, -0.45, "moq"))
            occ.append(_box(F, base[0], base[1], 0.0, 0.30, -Zw + 0.02, -0.50, "steel"))
            occ.append(_box(F, bx0, bx1, SEAT_Y, 1.13, -Zw + 0.02, -0.45, "moq"))
        _box(F, o - 0.25, o + 0.25, 0.775, 0.80, -Zw, -Zw + 0.20, "wood", skip=("z0",))
    for zr in np.linspace(-1.36, -1.10, 6):
        _box(F, -3.4, V2_X_HI, 1.875, 1.89, zr - 0.006, zr + 0.006, "chrome")
    _box(F, -3.4, V2_X_HI, 1.86, 1.895, -1.08, -1.06, "chrome")
    # ceiling: flat centre + two slopes down to the walls, lamp covers on the centre line
    _face(F, [(-3.4, 2.36, -0.55), (V2_X_HI, 2.36, -0.55), (V2_X_HI, 2.36, 0.55), (-3.4, 2.36, 0.55)], (0, -1, 0),
          "ceil", (1, 0, 0), (0, 0, 1))
    for sgn in (1, -1):
        z0, z1 = 0.55 * sgn, Zw * sgn
        n = _norm3((0.0, -0.85, -0.24 * sgn))
        _face(F, [(-3.4, 2.36, z0), (V2_X_HI, 2.36, z0), (V2_X_HI, 2.12, z1), (-3.4, 2.12, z1)], n, "ceil",
              (1, 0, 0), (0, 0.27, 0.96 * sgn))
    for k in V2_BAYS:
        x = k * BAY + 0.92
        _box(F, x - 0.55, x + 0.55, 2.30, 2.36, -0.10, 0.10, "lamp")
    # strap rails (the hand straps hang from them) + thin hangers to the ceiling
    for zr in STRAP_RAIL_Z:
        _box(F, STRAP_X0 - 0.10, V2_X_HI - 0.25, STRAP_RAIL_Y - 0.016, STRAP_RAIL_Y + 0.016, zr - 0.016, zr + 0.016,
             "rail")
        for xh in np.arange(STRAP_X0 + 0.25, V2_X_HI - 0.3, BAY):
            _box(F, xh - 0.009, xh + 0.009, STRAP_RAIL_Y + 0.016, 2.36, zr - 0.009, zr + 0.009, "rail")
    # end wall with a sliding door (window blown out)
    xe = V2_X_HI
    _face(F, [(xe, 0.0, -Zw), (xe, 0.0, Zw), (xe, 2.6, Zw), (xe, 2.6, -Zw)], (-1, 0, 0), "wall", (0, 0, 1), (0, 1, 0))
    _face(F, [(xe - 0.01, 0.0, -0.42), (xe - 0.01, 0.0, 0.42), (xe - 0.01, 1.95, 0.42), (xe - 0.01, 1.95, -0.42)],
          (-1, 0, 0), "door", (0, 0, 1), (0, 1, 0))
    _face(F, [(xe - 0.02, 1.05, -0.26), (xe - 0.02, 1.05, 0.26), (xe - 0.02, 1.75, 0.26), (xe - 0.02, 1.75, -0.26)],
          (-1, 0, 0), "glow", (0, 0, 1), (0, 1, 0))
    return F, occ


def _cam_rays(cam, H, W, ss=1):
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float64)
    a = ((xx + 0.5) / ss - cam.cx) / cam.f
    b = ((yy + 0.5) / ss - cam.cy) / cam.f
    d = cam.F[None, None, :] + cam.R[None, None, :] * a[..., None] - cam.U[None, None, :] * b[..., None]
    return d.astype(F32)


def _clip_near(cam, c, near=0.06):
    """Sutherland-Hodgman clip of a 3-D polygon against the camera's near plane."""
    C0 = np.asarray(cam.pos, np.float64)
    z = (np.asarray(c, np.float64) - C0) @ cam.F
    if (z >= near).all():
        return np.asarray(c, np.float64)
    out = []
    n = len(c)
    for i in range(n):
        a, b = np.asarray(c[i], np.float64), np.asarray(c[(i + 1) % n], np.float64)
        za, zb_ = z[i], z[(i + 1) % n]
        if za >= near:
            out.append(a)
        if (za >= near) != (zb_ >= near):
            tt = (near - za) / (zb_ - za)
            out.append(a + (b - a) * tt)
    return np.array(out) if len(out) >= 3 else None


def _raster(cam, F, H, W, ss):
    C0 = np.asarray(cam.pos, np.float64)
    zb = np.full((H, W), np.inf, F32)
    fid = np.full((H, W), -1, np.int32)
    Fv, Rv, Uv = cam.F, cam.R, cam.U
    for i, f in enumerate(F):
        c = f["c"]; n = f["n"]
        if n @ (C0 - c[0]) <= 0:
            continue
        cc = _clip_near(cam, c)
        if cc is None:
            continue
        p2, z = cam.project(cc)
        p2 = np.clip(p2, -4 * W, 5 * W)
        m, bb = paint.poly_mask_local([p2 * ss], pad=1, clip_hw=(H, W))
        if m is None:
            continue
        x0, y0, x1, y1 = bb
        yy, xx = np.mgrid[y0:y1, x0:x1].astype(np.float64)
        a = ((xx + 0.5) / ss - cam.cx) / cam.f
        b = ((yy + 0.5) / ss - cam.cy) / cam.f
        den = (n @ Fv) + (n @ Rv) * a - (n @ Uv) * b
        t = (((c[0] - C0) @ n) / np.where(np.abs(den) < 1e-9, 1e-9, den)).astype(F32)
        sub = zb[y0:y1, x0:x1]
        w = (m > 0.5) & (t < sub) & (t > 0)
        sub[w] = t[w]
        fid[y0:y1, x0:x1][w] = i
    return zb, fid


def _render_interior_v2(seed="S07b"):
    SS = 2
    W2, H2 = TW * SS, TH * SS
    cam = v2_camera()
    F, occ = _train_geometry_v2()
    C0 = np.asarray(cam.pos, np.float64)
    zb, fid = _raster(cam, F, H2, W2, SS)
    has = fid >= 0
    d = _cam_rays(cam, H2, W2, SS)
    tz = np.where(has, zb, 8.0).astype(F32)
    Px = C0[0] + tz * d[..., 0]; Py = C0[1] + tz * d[..., 1]; Pz = C0[2] + tz * d[..., 2]
    d_full = d
    N = np.array([f["n"] for f in F], F32)
    nrm = N[np.clip(fid, 0, None)]
    nrm[~has] = 0
    L = SUN_T.astype(F32)
    ndl = np.clip(nrm @ L, 0, 1)
    s_w = (WALL_Z + 0.06 - Pz) / L[2]
    Hx = Px + s_w * L[0]; Hy = Py + s_w * L[1]
    trans = np.zeros_like(Px)
    for cxw, kind in WINDOWS2:
        inw = (np.abs(Hx - cxw) < WIN_HALF - 0.03) & (Hy > WIN_Y0) & (Hy < WIN_Y1)
        if kind == "half":
            tr = np.where(Hy < RAIL_U[0], 1.0, 0.84)
            tr = np.where((Hy > RAIL_U[0]) & (Hy < RAIL_U[1]), 0.0, tr)
            tr = np.where((Hy > RAIL_L[0]) & (Hy < RAIL_L[1]), 0.0, tr)
            tr = np.where(Hy > RAIL_L[1], 0.72, tr)
        else:
            tr = np.where((Hy > RAIL_U[0]) & (Hy < RAIL_U[1]), 0.0, 0.80)
        trans = np.maximum(trans, np.where(inw, tr, 0.0))
    mats = np.array([f["mat"] for f in F])
    unlit_ids = np.nonzero(np.isin(mats, UNLIT))[0]
    sun = (trans * (ndl > 0.02) * has * ~np.isin(fid, unlit_ids)).astype(F32)
    cand = sun > 0
    if cand.any():
        px, py, pz = Px[cand].astype(np.float64), Py[cand].astype(np.float64), Pz[cand].astype(np.float64)
        Ld = L.astype(np.float64)
        blocked = np.zeros(len(px), bool)
        for (bx0, bx1, by0, by1, bz0, bz1) in occ:
            if bz1 < 0.0:          # the land-side benches never shade the sea-side sun
                continue
            tmin = np.full(len(px), 0.004); tmax = (WALL_Z + 0.06 - pz) / Ld[2]
            for (o, dd, lo, hi) in ((px, Ld[0], bx0, bx1), (py, Ld[1], by0, by1), (pz, Ld[2], bz0, bz1)):
                t1 = (lo - o) / dd; t2 = (hi - o) / dd
                tmin = np.maximum(tmin, np.minimum(t1, t2)); tmax = np.minimum(tmax, np.maximum(t1, t2))
            blocked |= tmax > tmin + 1e-4
        sv = sun[cand]; sv[blocked] = 0; sun[cand] = sv
    sun = _blur(sun, 1.2)
    alb = np.zeros((H2, W2, 3), F32)
    fab = _fabric_tex(seed)
    wood = paint.wood_grain((512, 512), (seed, "wood"))
    mot = _n01((512, 512), 40, (seed, "mot"), 3)
    ptex = {k: _paint_tex((seed, "pt", k), 1024, ang) for k, ang in
            (("wall", 0.0), ("wall_low", 0.0), ("ceil", 0.0), ("floor", 0.0), ("door", 90.0))}
    warm = _n01((512, 512), 150, (seed, "warmcool"), 2)
    EU = np.array([f["eu"] for f in F], F32); EV = np.array([f["ev"] for f in F], F32)
    mpx = np.full(fid.shape, -1, np.int16)
    for mname, base in MATS2.items():
        ids = np.nonzero(mats == mname)[0]
        if len(ids) == 0:
            continue
        msk = np.isin(fid, ids)
        if not msk.any():
            continue
        mpx[msk] = MID2[mname]
        ys_, xs_ = np.nonzero(msk)
        fi = fid[ys_, xs_]
        P3 = np.stack([Px[ys_, xs_], Py[ys_, xs_], Pz[ys_, xs_]], 1)
        u = (P3 * EU[fi]).sum(1); v = (P3 * EV[fi]).sum(1)
        col = np.broadcast_to(base, (len(u), 3)).copy()
        if mname == "moq":
            col *= (1 + _sample_tex(fab, u, v, 0.0016)[:, None] * 0.05)
            col *= (1 + _sample_tex(mot, u, v, 0.012)[:, None] * 0.035)
        elif mname in ("wall", "wall_low", "floor", "steel", "ceil", "door"):
            col *= (1 + _sample_tex(mot, u, v, 0.006)[:, None] * (0.05 if mname == "floor" else 0.02))
            if mname in ptex:      # gouache variation: value + a little warm/cool drift
                amt = {"wall": 0.045, "wall_low": 0.06, "ceil": 0.04, "floor": 0.07, "door": 0.04}[mname]
                col *= (1 + _sample_tex(ptex[mname], u, v, 0.0045)[:, None] * amt)
                wc = _sample_tex(warm, u, v, 0.010)[:, None]
                col += wc * np.array([0.010, 0.002, -0.010], F32)
            if mname == "floor":   # worn lighter path along the aisle, grime toward the walls
                col *= (1 + 0.05 * np.exp(-(P3[:, 2:3] / 0.35) ** 2) - 0.05 * np.clip((np.abs(P3[:, 2:3]) - 0.9) / 0.5, 0, 1))
            if mname == "steel":
                slot = (np.mod(v * 40, 1.0) < 0.35) & (np.mod(u * 6, 1.0) < 0.8)
                col[slot] *= 0.62
        elif mname in ("chrome", "rail", "alu"):
            col *= (1 + _sample_tex(mot, u, v, 0.02)[:, None] * 0.05)
        elif mname == "wood":
            col *= (1 + _sample_tex(wood, u, v, 0.0012)[:, None] * 0.09)
        elif mname == "cover":
            col *= (1 + _sample_tex(fab, u, v, 0.0009)[:, None] * 0.025)
        elif mname == "ad":
            o_u = np.array([F[i]["c"][0] @ F[i]["eu"] for i in range(len(F))], F32)[fi]
            o_v = np.array([F[i]["c"][0] @ F[i]["ev"] for i in range(len(F))], F32)[fi]
            col = _ad_tex(u - o_u, v - o_v)
        alb[ys_, xs_] = np.clip(col, 0, 1)
    up = np.clip(nrm[..., 1], 0, 1); down = np.clip(-nrm[..., 1], 0, 1)
    toward = np.clip(-(nrm @ cam.F.astype(F32)), 0, 1)
    side = np.abs(nrm[..., 0])
    amb = 0.64 + 0.16 * up - 0.12 * down + 0.05 * toward - 0.02 * side
    glow = np.zeros_like(Px)
    glow_w = np.zeros_like(Px)
    for cxw, _ in WINDOWS2:
        dxw = np.maximum(np.abs(Px - cxw) - WIN_HALF, 0); dyw = np.maximum(np.maximum(WIN_Y0 - Py, Py - WIN_Y1), 0)
        dzw = np.abs(WALL_Z - Pz)
        g_ = np.exp(-np.sqrt(dxw ** 2 + dyw ** 2 + (dzw * 1.4) ** 2) / 0.55)
        glow += g_ * 0.26
        glow_w += np.exp(-np.sqrt(dxw ** 2 + (dyw * 0.8) ** 2 + (dzw * 0.9) ** 2) / 0.85)   # warm spill, wider
    zf = np.where(has, zb, 8.0).astype(F32)
    ao = np.clip((_blur(zf, 14) - zf) / 0.10, 0, 1) * has
    ao += np.clip((_blur(zf, 40) - zf) / 0.35, 0, 1) * 0.5 * has
    ao_a = _ao_v2(Px, Py, Pz, mpx, has)
    ao_k = 1.0 - (1.0 - AO_TINT_V2) * (ao_a * 0.62)[..., None]
    amb_rgb = C("#BCC3DC"); sun_rgb = SUN_RGB_V2; glow_rgb = C("#F1F3EC")
    dn_ = np.linalg.norm(d_full, axis=-1)
    dist = np.where(has, tz * dn_, 50.0).astype(F32)
    bounce = _bounce_v2(Px, Py, Pz, nrm, has, sun, alb, d_full, tz, cam, SS)
    bl = (bounce @ np.array([0.3, 0.55, 0.15], F32))[..., None]
    bounce = (bl * BOUNCE_WARM * 0.75 + bounce * 0.25) * 1.15            # painterly: warm, not the seats' blue
    warm_spill = (C("#FFE6C4") * 0.10 * glow_w[..., None] * (Pz > 0.2)[..., None] *
                  _ism(mpx, "ceil", "wall", "rail", "chrome")[..., None])
    light_nosun = ((amb_rgb * (amb * (1 - 0.42 * np.clip(ao, 0, 1)))[..., None] + glow_rgb * glow[..., None]) * ao_k
                   + bounce + warm_spill)
    lit_sun = sun_rgb * (sun * (0.35 + 0.65 * ndl))[..., None]
    img_nosun = np.clip(alb * light_nosun, 0, 1)
    img_sun = np.clip(alb * (light_nosun + lit_sun), 0, 1)
    sh_c = C("#5C6FA0") / C("#5C6FA0").max()
    img_nosun = _mix(img_nosun, img_nosun * sh_c, 0.10)
    img_sun = _mix(img_sun, img_sun * sh_c, 0.10 * (1 - sun))
    un = np.isin(fid, unlit_ids)
    img_sun[un] = alb[un]; img_nosun[un] = alb[un]
    # atmosphere toward the far end: lighter, lower contrast, a touch of blue
    hz = (_haze_amt(dist) * has)[..., None]
    img_sun = img_sun + (HAZE_RGB - img_sun) * hz
    img_nosun = img_nosun + (HAZE_RGB - img_nosun) * hz
    lines2 = _gbuffer_lines(dist, nrm, mpx, has, SS) * (~un)
    groups2 = {g: _ism(mpx, *ms).astype(F32) for g, ms in
               (("wall", ("wall", "door")), ("wall_low", ("wall_low",)), ("ceil", ("ceil",)), ("floor", ("floor",)),
                ("moq", ("moq", "cover")), ("metal", ("chrome", "rail", "alu", "steel")), ("wood", ("wood",)))}
    # glass panes on the sea side
    glass_a = np.zeros((H2, W2), F32)
    for cxw, kind in WINDOWS2:
        x0w, x1w = cxw - WIN_HALF + 0.03, cxw + WIN_HALF - 0.03
        yspans = [(RAIL_U[1], RAIL_L[0], 0.16), (RAIL_L[1], WIN_Y1, 0.24)] if kind == "half" else \
            [(WIN_Y0, RAIL_U[0], 0.18), (RAIL_U[1], WIN_Y1, 0.18)]
        for (ya, yb, aa) in yspans:
            q, z = cam.project(np.array([(x0w, ya, WALL_Z + 0.05), (x1w, ya, WALL_Z + 0.05), (x1w, yb, WALL_Z + 0.05),
                                         (x0w, yb, WALL_Z + 0.05)]))
            if (z < 0.02).any():
                continue
            m = paint.poly_mask((H2, W2), [q * SS]) * (~has)
            glass_a = np.maximum(glass_a, m * aa)
    yy2, xx2 = np.mgrid[0:H2, 0:W2].astype(F32)
    refl = np.clip(0.5 + 0.5 * np.sin((xx2 / SS * 0.004 - yy2 / SS * 0.003) * 6.0), 0, 1)
    gl_rgb = _mix(np.broadcast_to(C("#CFE0E2"), (H2, W2, 3)).copy(), C("#FFFFFF"), refl * 0.5)
    img_sun = np.where(has[..., None], img_sun, gl_rgb)
    img_nosun = np.where(has[..., None], img_nosun, gl_rgb)
    alpha = np.maximum(has.astype(F32), glass_a * (1 + refl * 0.3))
    Zp = WALL_Z + POLE_DIST
    q = Px + (Zp - Pz) * (L[0] / L[2])
    ds = lambda a_: cv2.resize(a_, (TW, TH), interpolation=cv2.INTER_AREA)
    vq, vz = cam.project(np.array([C0 + np.array([200.0, 0.0, 0.0])]))
    return dict(img_sun=ds(img_sun), img_nosun=ds(img_nosun), alpha=ds(alpha.astype(F32)), sun=ds(sun * has),
                pole_q=ds(q.astype(F32)), has=ds(has.astype(F32)), fid=fid[::SS, ::SS],
                lines=ds(lines2.astype(F32)), groups={k: ds(v) for k, v in groups2.items()},
                haze=ds((_haze_amt(dist) * has).astype(F32)), vp=(float(vq[0][0]), float(vq[0][1]))), F


def _paint_interior_v2(R_, seed="S07b"):
    """Gouache pass at 1x: per-surface brush strokes aimed along the car (clipped exactly to their
    surface group, applied as a texture ratio so the sun / pole-shadow edges stay where the light
    puts them), hand-inked lines (broken, fading into the haze), paper tooth."""
    img = R_["img_sun"].copy()
    img0 = R_["img_nosun"].copy()
    vp = R_["vp"]
    hz = R_["haze"]
    var = _n01((TH, TW), 240, (seed, "v2var"), 2)
    specs = {  # group: (stroke length, width, angle, jitter, density, opacity, value jitter, temp jitter)
        "wall": (46, 14, ("vp", vp), 0.12, 0.9, (0.30, 0.55), 0.020, 0.011),
        "wall_low": (40, 13, ("vp", vp), 0.14, 0.9, (0.32, 0.58), 0.024, 0.012),
        "ceil": (64, 18, ("vp", vp), 0.10, 0.85, (0.28, 0.50), 0.018, 0.011),
        "floor": (46, 12, ("vp", vp), 0.30, 1.0, (0.34, 0.62), 0.026, 0.014),
        "moq": (26, 8, 0.0, 1.3, 0.7, (0.25, 0.45), 0.022, 0.008),
        "metal": (22, 5, ("vp", vp), 0.10, 0.6, (0.30, 0.50), 0.020, 0.006),
        "wood": (30, 7, 0.35, 0.10, 0.6, (0.30, 0.50), 0.020, 0.010),
    }
    ratio = np.ones((TH, TW, 3), F32)
    for gi, (g, (Ls, Ws, ang, jit, dens, op_, vj, tj)) in enumerate(specs.items()):
        cov = R_["groups"][g]
        exact = (cov > 0.5).astype(F32)
        if exact.sum() < 50:
            continue
        ys, xs = np.nonzero(exact)
        x0, y0 = max(0, xs.min() - 30), max(0, ys.min() - 30)
        x1, y1 = min(TW, xs.max() + 31), min(TH, ys.max() + 31)
        ex_ = exact[y0:y1, x0:x1]
        br = paint.Brush(Ls, Ws, seed=(seed, "v2b", gi), dry=0.5, taper=0.4)
        a2 = ("vp", (ang[1][0] - x0, ang[1][1] - y0)) if isinstance(ang, tuple) else ang
        src = img0[y0:y1, x0:x1]
        work = src.copy()
        paint.brush_pass(work, src.copy(), ex_, br, (seed, "v2p", gi), density=dens, angle=a2, angle_jitter=jit,
                         val_jitter=vj, temp_jitter=tj, sat_jitter=0.03, opacity=op_,
                         var_field=var[y0:y1, x0:x1], var_amount=0.012)
        rr = np.clip(work / np.maximum(src, 0.02), 0.8, 1.25)
        k = (cov[y0:y1, x0:x1] * np.clip(1.0 - 1.6 * hz[y0:y1, x0:x1], 0.35, 1.0))[..., None]
        ratio[y0:y1, x0:x1] += (rr - 1.0) * k
    img *= ratio
    img0 *= ratio
    # hand-inked lines: broken, a little uneven in weight, fading into the far-end haze
    ln = R_["lines"]
    brk = np.clip(0.86 + _n01((TH, TW), 36, (seed, "lnbrk"), 2) * 0.32, 0.45, 1.0)
    fade = np.clip(1.0 - 2.3 * hz, 0.15, 1.0)
    a = (ln * brk * fade * 0.46)[..., None]
    img += (INK_RGB - img) * a
    img0 += (INK_RGB - img0) * a
    pap = paint.paper((TH, TW), (seed, "v2paper"))
    img = paint.apply_paper(img, pap, 0.008)
    img0 = paint.apply_paper(img0, pap, 0.008)
    return np.clip(img, 0, 1).astype(F32), np.clip(img0, 0, 1).astype(F32)


def build_train_v2(seed="S07b"):
    R_, F = _render_interior_v2(seed)
    img_sun, img_nosun = _paint_interior_v2(R_, seed)
    # hand wobble: every layer of the set through the same small displacement
    img_sun, img_nosun = _wob(img_sun), _wob(img_nosun)
    alpha, sunm, pq = _wob(R_["alpha"]), _wob(np.clip(R_["sun"], 0, 1)), _wob(R_["pole_q"])
    qmin, qmax = float(pq.min()), float(pq.max())
    cam = v2_camera()
    layers = {"interior": np.dstack([img_sun, alpha]), "interior_nosun": img_nosun,
              "sun_mask": np.clip(sunm, 0, 1), "pole_q": (pq - qmin) / (qmax - qmin)}
    wins = {}
    for cxw, kind in WINDOWS2:
        q, z = cam.project(np.array([(cxw - WIN_HALF, WIN_Y1, WALL_Z), (cxw + WIN_HALF, WIN_Y1, WALL_Z),
                                     (cxw + WIN_HALF, WIN_Y0, WALL_Z), (cxw - WIN_HALF, WIN_Y0, WALL_Z)]))
        wins["%+.2f" % cxw] = {"kind": kind, "quad_px_TL_TR_BR_BL": q.tolist()}
    seat = cam.project(np.array([[0.52, SEAT_Y, 1.10]]))[0][0]
    layout = {"name": TRAIN2, "canvas": [TW, TH], "strips_from": TRAIN,
              "camera": {"pos_m": list(V2_POS), "yaw_deg": V2_YAW, "focal_px": V2_F, "cx": V2_CX, "cy": V2_CY,
                         "note": "paint.Camera(pos, yaw, 0, f, cx, cy) - facing bench, looking to the rear (+X)"},
              "horizon_y": V2_CY, "windows": wins, "sun_dir_world": SUN_T.tolist(),
              "seat_m": [0.52, SEAT_Y, 1.10], "seat_px": seat.tolist(),
              "layer_plane_depth_m (from the v1 camera)": LAYER_D, "sea_drop_m": SEA_DROP,
              "poles": {"strip_x": list(POLES_STRIP_X), "dist_outside_wall_m": POLE_DIST, "speed_m_s": TRAIN_V,
                        "pole_q_range_m": [qmin, qmax]},
              "paint_pass": "gouache strokes per surface, analytic AO, warm bounce, far-end haze, ink lines, "
                            "hand wobble (all layers + train_surface_points_v2)",
              "layer_order": ["window_frame_v2(t)", "interior_frame(t)", "straps_v2(t)", "ROBOT"]}
    return layers, layout


def save_train_v2(layers, layout):
    return paint.save_layers(TRAIN2, layers, layout)


_V2 = {}


def load_train_v2():
    L = paint.load_layers(TRAIN2)
    S = paint.load_layers(TRAIN, [k for k in ("ext_sky", "ext_far", "ext_sea", "ext_mid", "ext_near", "ext_glint_a",
                                               "ext_glint_b")])
    S.pop("layout", None)
    L.update(S)
    return L


def _v2_maps():
    if "maps" in _V2:
        return _V2["maps"]
    cam = v2_camera()
    d = _cam_rays(cam, TH, TW, 1).astype(np.float64)
    C0 = np.asarray(cam.pos, np.float64)
    maps = {}
    for name, D in LAYER_D.items():
        Zp = T_CAM_POS[2] + D
        dz = d[..., 2]
        ok = dz > 1e-3
        t = (Zp - C0[2]) / np.where(ok, dz, 1.0)
        X = C0[0] + t * d[..., 0]; Y = C0[1] + t * d[..., 1]
        u = T_CX + X * T_F / D
        ysh = 0.9 if name == "near" else 0.0
        v = T_CY + (T_CAM_POS[1] - Y - ysh) * T_F / D - STRIP_DY
        maps[name] = (u.astype(F32), np.where(ok, v, -1).astype(F32))
    Ys = T_CAM_POS[1] - SEA_DROP
    dy = d[..., 1]
    ok = dy < -1e-4
    t = (Ys - C0[1]) / np.where(ok, dy, -1.0)
    X = C0[0] + t * d[..., 0]; Z = C0[2] + t * d[..., 2]
    Dp = np.maximum(Z - T_CAM_POS[2], 1.0)
    v = STRIP_HOR + SEA_DROP * T_F / Dp
    u = T_CX + X * T_F / Dp
    maps["sea"] = (u.astype(F32), np.where(ok, v, -1).astype(F32))
    _V2["maps"] = maps
    return maps


def _sample_strip(layer, u, v):
    mx = np.mod(u, SW).astype(F32)
    my = np.clip(v, 0, SH - 1).astype(F32)
    return cv2.remap(layer, mx, my, cv2.INTER_LINEAR, borderMode=cv2.BORDER_WRAP)


def window_frame_v2(layers, t):
    """Outside view for the v2 camera (1080,1920,3): the v1 strips on their world planes."""
    L = layers
    M = _v2_maps()
    u, v = M["sky"]
    out = _sample_strip(L["ext_sky"], u - SPEEDS["sky"] * t, v)
    out = np.where((v < 0)[..., None], SKY_TOP, out)
    u, v = M["far"]
    far = _sample_strip(L["ext_far"], u - SPEEDS["far"] * t, v)
    out = _mix(out, far[..., :3], far[..., 3] * (v >= 0))
    u, v = M["sea"]
    so = 3.0 * np.clip(v - STRIP_HOR, 0, None) * t
    sea = _sample_strip(L["ext_sea"], u - so, v)
    seam = sea[..., 3] * (v >= 0)
    out = _mix(out, sea[..., :3], seam)
    gl = L["ext_glint_a"] if int(math.floor(t * 10)) % 2 == 0 else L["ext_glint_b"]
    g = _sample_strip(gl, u - so, v) * seam
    out = np.clip(out + g[..., None] * C("#FFF6DC") * 0.85, 0, 1)
    u, v = M["mid"]
    mid = _sample_strip(L["ext_mid"], u - SPEEDS["mid"] * t, v)
    out = _mix(out, mid[..., :3], mid[..., 3] * (v >= 0))
    u, v = M["near"]
    near = _sample_strip(L["ext_near"], u - SPEEDS["near"] * t, v)
    out = _mix(out, near[..., :3], near[..., 3] * (v >= 0))
    return out.astype(F32)


def train_surface_points_v2():
    cam = v2_camera()
    F, _ = _train_geometry_v2()
    zb, fid = _raster(cam, F, TH, TW, 1)
    d = _cam_rays(cam, TH, TW, 1)
    ok = np.isfinite(zb)
    tz = np.where(ok, zb, np.nan).astype(F32)
    C0 = np.asarray(cam.pos, F32)
    return _wob((C0[None, None, :] + tz[..., None] * d).astype(F32), nearest=True)


STRAPS_V2 = [(x, STRAP_RAIL_Z[0]) for x in np.arange(STRAP_X0, 5.9, 0.80)] + \
    [(x, STRAP_RAIL_Z[1]) for x in np.arange(STRAP_X0 + 0.40, 5.9, 0.80)]
STRAP_COL = {"light": C("#E6DFD0"), "shade": C("#ABA497"), "cast": C("#837E7B"), "ink": C("#4E4A52"),
             "ring": C("#EEEBE3"), "ring_shade": C("#A2A3AA"), "drop": C("#4F556F")}


def _over(P, A, x0, y0, m, col):
    """Premultiplied 'over' of a coverage mask (local, at x0,y0) in a flat colour."""
    h, w = m.shape
    sub_a = A[y0:y0 + h, x0:x0 + w]
    sub_p = P[y0:y0 + h, x0:x0 + w]
    sub_p *= (1 - m)[..., None]
    sub_p += m[..., None] * col
    sub_a *= (1 - m)
    sub_a += m


def straps_v2(t, ss=2):
    """Hand straps on their rails, swaying with the rail jolts (RGBA 1080x1920).  Each strap: a
    two-tone band (window side light, far side in shadow tone, darker just under the rail and where
    it folds round the ring), a ring with a lit and a shaded side and a thin ink edge, a soft cast
    tone on the ceiling behind it; colours fade into the far-end haze."""
    cam = v2_camera()
    H2, W2 = TH * ss, TW * ss
    Pm = np.zeros((H2, W2, 3), F32)
    A = np.zeros((H2, W2), F32)
    dx, dy = train_shake(t)
    items = []
    for i, (x, z) in enumerate(STRAPS_V2):
        ph = 0.7 * i
        ang = math.radians(4.0 * math.sin(2 * math.pi * 0.85 * t + ph) + 2.5 * dy)        # sideways (toward +-Z)
        fwd = math.radians(2.0 * math.sin(2 * math.pi * 0.6 * t + ph * 1.3))              # fore-aft
        P0 = np.array([x, STRAP_RAIL_Y, z])
        dirv = np.array([math.sin(fwd), -math.cos(ang) * math.cos(fwd), math.sin(ang)])
        items.append((float(np.linalg.norm(P0 - np.asarray(V2_POS))), P0, dirv))
    L2 = np.array([-0.92, -0.38])          # screen direction toward the light (the windows, frame left)
    S4 = ss * 4

    def poly_m(poly, box):
        bx0, by0, bw, bh = box
        m = np.zeros((bh, bw), np.uint8)
        q = np.round((np.asarray(poly) * ss - np.array([bx0, by0])) * 4).astype(np.int32)
        cv2.fillPoly(m, [q], 255, cv2.LINE_AA, 2)
        return m.astype(F32) / 255.0

    def line_m(pts, th, box, closed=False):
        bx0, by0, bw, bh = box
        m = np.zeros((bh, bw), np.uint8)
        q = np.round((np.asarray(pts) * ss - np.array([bx0, by0])) * 4).astype(np.int32)
        cv2.polylines(m, [q], closed, 255, max(1, int(round(th))), cv2.LINE_AA, 2)
        return m.astype(F32) / 255.0

    for dist, P0, dirv in sorted(items, key=lambda it: -it[0]):
        P1 = P0 + dirv * 0.40
        Pc = P0 + dirv * 0.47
        ex_ = np.array([1.0, 0.0, 0.0])
        th = np.linspace(0, 2 * np.pi, 33)[:-1]
        ring3 = Pc[None, :] + 0.065 * (np.cos(th)[:, None] * ex_[None, :] + np.sin(th)[:, None] * dirv[None, :])
        pts3 = np.vstack([[P0, P1, Pc], ring3])
        q, z = cam.project(pts3)
        if (z < 0.1).any():
            continue
        sc = cam.f / z[2]
        hzk = float(_haze_amt(np.array(dist)))
        col = {k: v + (HAZE_RGB - v) * hzk for k, v in STRAP_COL.items()}
        p0, p1, pc, rq = q[0], q[1], q[2], q[3:]
        lo = np.minimum(rq.min(0), np.minimum(p0, p1)) - 0.12 * sc
        hi = np.maximum(rq.max(0), np.maximum(p0, p1)) + 0.12 * sc
        bx0, by0 = int(max(0, math.floor(lo[0] * ss))), int(max(0, math.floor(lo[1] * ss)))
        bx1, by1 = int(min(W2, math.ceil(hi[0] * ss))), int(min(H2, math.ceil(hi[1] * ss)))
        if bx1 - bx0 < 3 or by1 - by0 < 3:
            continue
        box = (bx0, by0, bx1 - bx0, by1 - by0)
        tng = p1 - p0
        tng /= (np.linalg.norm(tng) + 1e-9)
        nrm2 = np.array([-tng[1], tng[0]])
        if nrm2 @ L2 < 0:
            nrm2 = -nrm2                     # nrm2 points toward the light side
        wb = 0.030 * sc
        # cast tone behind it: soft, faint, up and toward the land side (bounce light from below)
        off3 = np.array([0.02, 0.10, -0.08])
        qs, zs_ = cam.project(np.vstack([P0 + off3, P1 + off3, ring3 + off3]))
        if (zs_ > 0.1).all():
            band_s = np.array([qs[0] - nrm2 * wb / 2, qs[0] + nrm2 * wb / 2, qs[1] + nrm2 * wb / 2, qs[1] - nrm2 * wb / 2])
            ms = np.maximum(poly_m(band_s, box), line_m(qs[2:], 0.016 * sc * ss, box, closed=True))
            ms = cv2.GaussianBlur(ms, (0, 0), max(1.0, 0.035 * sc * ss))
            _over(Pm, A, bx0, by0, ms * 0.13 * (1 - hzk), col["drop"])
        # band: light side / shadow side, cast tones at the rail and at the fold over the ring
        e_l = nrm2 * wb / 2
        band = np.array([p0 + e_l, p1 + e_l, p1 - e_l, p0 - e_l])
        _over(Pm, A, bx0, by0, poly_m(band, box), col["shade"])
        lite = np.array([p0 + e_l, p1 + e_l, p1 + e_l * 0.05, p0 + e_l * 0.05])
        _over(Pm, A, bx0, by0, poly_m(lite, box), col["light"])
        pr = p0 + (p1 - p0) * 0.20
        top = np.array([p0 + e_l, pr + e_l, pr - e_l, p0 - e_l])
        mt = poly_m(top, box)
        g_ = np.clip(np.linspace(1, 0, mt.shape[0])[:, None] * 0 + 1, 0, 1)
        _over(Pm, A, bx0, by0, mt * 0.55 * g_, col["cast"])
        pf = p0 + (p1 - p0) * 0.86
        fold = np.array([pf + e_l, p1 + e_l, p1 - e_l, pf - e_l])
        _over(Pm, A, bx0, by0, poly_m(fold, box) * 0.5, col["cast"])
        _over(Pm, A, bx0, by0, line_m([p0 - e_l, p1 - e_l], max(1.0, 0.0035 * sc * ss), box) * 0.8, col["ink"])
        # ring: ink edge, lit body, shadow side away from the light, darker top under the band
        tw = max(2.0, 0.017 * sc * ss)
        _over(Pm, A, bx0, by0, line_m(rq, tw + 2.0, box, closed=True) * 0.9, col["ink"])
        _over(Pm, A, bx0, by0, line_m(rq, tw, box, closed=True), col["ring"])
        cen = rq.mean(0)
        on = rq - cen
        on /= (np.linalg.norm(on, axis=1, keepdims=True) + 1e-9)
        dark = (on @ L2) < -0.15
        segs = []
        for k in range(len(rq)):
            if dark[k] and dark[(k + 1) % len(rq)]:
                segs.append(np.array([rq[k] + (cen - rq[k]) * 0.04, rq[(k + 1) % len(rq)] + (cen - rq[(k + 1) % len(rq)]) * 0.04]))
        if segs:
            ms = np.zeros((box[3], box[2]), F32)
            for sg in segs:
                ms = np.maximum(ms, line_m(sg, tw * 0.62, box))
            _over(Pm, A, bx0, by0, ms * 0.9, col["ring_shade"])
        topk = [k for k in range(len(rq)) if (rq[k] - cen) @ (p0 - cen) / (np.linalg.norm(p0 - cen) + 1e-9) >
                0.80 * np.linalg.norm(rq[k] - cen)]
        if len(topk) >= 2:
            _over(Pm, A, bx0, by0, line_m(rq[sorted(topk)], tw * 0.8, box) * 0.55, col["cast"])
    sm = cv2.resize(Pm, (TW, TH), interpolation=cv2.INTER_AREA)
    sa = cv2.resize(A, (TW, TH), interpolation=cv2.INTER_AREA)
    rgb = sm / np.maximum(sa[..., None], 1e-4)
    return np.dstack([np.clip(rgb, 0, 1), np.clip(sa, 0, 1)]).astype(F32)
