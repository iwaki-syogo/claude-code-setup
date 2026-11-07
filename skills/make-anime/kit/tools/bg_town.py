"""bg_town.py - S01 establishing shot: hillside town by the sea, spring morning.

Writes cache/bg/town_spring/ (depth layers + layout.json) and the review outputs.
World (metres): X right, Y up, Z forward (toward the sea).  Camera on the hill at Y=0,
sea level Y=-78; terrain Y(Z) = -82 (1 - exp(-Z/250)) + bumps.
"""
from __future__ import annotations

import math
import os
import sys
import time

import numpy as np
import cv2

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from lib import core, paint, fx  # noqa: E402

F32 = np.float32
C = core.hex_rgb
CW, CH = 2880, 1620
HORIZON = 600.0
FOC = 4000.0
SEA_Y = -78.0
HOUSE = dict(X=15.0, Z=110.0, w=7.6, d=6.0, h=3.0)
LIGHT = np.array([0.72, 0.58, -0.38]); LIGHT = LIGHT / np.linalg.norm(LIGHT)   # toward the sun
SUN_C = C("#FFF1C9")
SHADOW_MUL = np.array([0.60, 0.62, 0.78], F32)   # blue-violet shade multiplier (#6F7FA8 family)
HAZE = C("#E3ECEE")
LAYER_DEPTH = dict(sky=1e9, far=4000.0, town_far=1000.0, town_mid=330.0, town_near=125.0, poles=30.0, fg=30.0)


def cam():
    return paint.Camera((0, 0, 0), 0.0, 0.0, FOC, CW / 2, HORIZON)


_TZ = np.array([0, 40, 70, 150, 300, 600, 1000, 1700, 3000, 9000], np.float64)
_TY = np.array([-1.6, -12.0, -17.5, -22.0, -32.0, -50.0, -66.0, -77.2, -80.0, -80.0])
from scipy.interpolate import PchipInterpolator  # noqa: E402
_TERR = PchipInterpolator(_TZ, _TY)


def terrain_y(X, Z):
    Z = np.asarray(Z, np.float64); X = np.asarray(X, np.float64)
    base = _TERR(np.clip(Z, 0, 9000))
    bump = 1.6 * np.sin(X / 23.0 + Z / 47.0) * np.exp(-Z / 900.0) + 7.0 * np.exp(-((X + 150) / 110.0) ** 2) * np.exp(-Z / 700)
    return base + bump


def haze_amt(Z):
    return np.clip(1.0 - np.exp(-np.asarray(Z) / 900.0), 0, 0.85)

# --------------------------------------------------------------- sky

def paint_sky():
    hw = (CH, CW)
    yy = np.linspace(0, 1, CH, dtype=F32)[:, None]
    t = np.clip(yy * CH / HORIZON, 0, 1) ** 1.3
    sky = paint.vgrad(hw, 0, HORIZON, C("#94C0E2"), C("#EAF2F0"), ease=lambda s: s ** 1.25)
    xx = np.linspace(0, 1, CW, dtype=F32)[None, :]
    glow = np.exp(-(((xx - 1.05) / 0.45) ** 2 + ((yy * CH - 120) / 700.0) ** 2))
    sky += (C("#FFF1C9") - sky) * (glow * 0.45)[..., None]
    below = (yy * CH > HORIZON)[..., 0] if False else None  # noqa
    var = paint.noise(hw, 300, "skyvar", 2); var /= var.std() + 1e-6
    b1 = paint.Brush(150, 9, seed="skyb1", dry=0.6, taper=0.45)
    paint.brush_pass(sky, sky.copy(), np.ones(hw, F32), b1, "sky1", density=1.3, angle=0.0, angle_jitter=0.03,
                     val_jitter=0.012, temp_jitter=0.008, sat_jitter=0.02, opacity=(0.35, 0.7), var_field=var, var_amount=0.008)
    b2 = paint.Brush(60, 6, seed="skyb2", dry=0.5)
    paint.brush_pass(sky, sky.copy(), np.ones(hw, F32), b2, "sky2", density=0.6, angle=0.02, angle_jitter=0.05,
                     val_jitter=0.015, temp_jitter=0.01, opacity=(0.3, 0.6))
    # clouds: soft spring cumulus groups lit from the upper right
    clouds = [(560, 250, 560, 80, 26), (1460, 145, 400, 52, 16), (2230, 320, 680, 92, 30), (2660, 120, 300, 44, 12),
              (1150, 455, 760, 30, 20)]
    pal = [C("#A3A9C6"), C("#CBC4D6"), C("#EFE9E4"), C("#FFF9EE")]
    for i, (cx, cy, rx, ry, n) in enumerate(clouds):
        rgb, mk, tone, bb = paint.cloud_mass(cx, cy, rx, ry, ("cloud", i), pal, light=(0.55, -0.75, 0.42),
                                             lumps=0.45 if ry > 40 else 0.35)
        x0, y0, x1, y1 = bb
        gy, gx = np.gradient(cv2.GaussianBlur(tone, (0, 0), 5))
        edge_k = np.clip(np.hypot(gx, gy) * 40, 0, 1)
        ang = (np.arctan2(gy, gx) + np.pi / 2) * edge_k
        layer = rgb.copy()
        bc = paint.Brush(max(26, ry * 0.7), max(8, ry * 0.16), seed=("cb", i), dry=0.55, taper=0.45)
        paint.brush_pass(layer, rgb, (mk > 0.25).astype(F32), bc, ("cbp", i), density=1.5, angle=ang, angle_jitter=0.18,
                         val_jitter=0.02, temp_jitter=0.012, opacity=(0.7, 1.0))
        bc2 = paint.Brush(max(12, ry * 0.3), max(4, ry * 0.08), seed=("cb2", i), dry=0.45)
        paint.brush_pass(layer, rgb, (mk > 0.25).astype(F32), bc2, ("cbp2", i), density=0.6, angle=ang, angle_jitter=0.25,
                         val_jitter=0.02, temp_jitter=0.01, opacity=(0.6, 0.9))
        far_k = np.clip((cy - 100) / 500.0, 0, 1) * 0.35
        layer = paint.atmos(layer, far_k, C("#E6EEF0"))
        cx0, cy0, cx1, cy1 = max(0, x0), max(0, y0), min(CW, x1), min(CH, y1)
        sl = (slice(cy0 - y0, cy1 - y0), slice(cx0 - x0, cx1 - x0))
        sky[cy0:cy1, cx0:cx1] += (layer[sl] - sky[cy0:cy1, cx0:cx1]) * mk[sl][..., None]
    # low stratus wisps near the horizon
    for i in range(11):
        r = core.rng("wisp", i)
        y = HORIZON - r.uniform(25, 150); x0 = r.uniform(-200, CW); L = r.uniform(400, 1100)
        pts = np.array([[x0, y], [x0 + L * 0.5, y - r.uniform(-8, 8)], [x0 + L, y + r.uniform(-6, 6)]])
        m = paint.line_mask(hw, [paint.wobble(pts, 3, 80, ("ws", i))], width=r.uniform(5, 11), taper=0.8)
        m = cv2.GaussianBlur(m, (0, 0), 2.5)
        sky += (C("#F7F4EC") - sky) * (m * 0.55)[..., None]
    return np.clip(sky, 0, 1)

# --------------------------------------------------------- sea + far land

def paint_far(cm):
    hw = (CH, CW)
    rgba = np.zeros((CH, CW, 4), F32)
    yy = np.arange(CH, dtype=F32)[:, None] * np.ones((1, CW), F32)
    xx = np.ones((CH, 1), F32) * np.arange(CW, dtype=F32)[None, :]
    # sea: from the horizon down
    sea_m = (yy >= HORIZON - 0.5).astype(F32)
    d = np.clip((yy - HORIZON) / 260.0, 0, 1)
    sea = paint.mix(np.broadcast_to(C("#BCD2DC"), (CH, CW, 3)).copy(), C("#5F92BA"), d ** 0.7)
    sea = paint.mix(sea, C("#4F84AE"), np.clip((yy - HORIZON - 260) / 400, 0, 1))
    # sun path glitter on the right
    path = np.exp(-((xx - 2350) / 420.0) ** 2) * np.clip(1 - (yy - HORIZON) / 500, 0, 1)
    sea += (C("#E9EEE6") - sea) * (path * 0.35)[..., None]
    bs = paint.Brush(70, 4, seed="seab", dry=0.6, taper=0.5)
    paint.brush_pass(sea, sea.copy(), sea_m, bs, "seap", density=1.4, angle=0.0, angle_jitter=0.02, val_jitter=0.03,
                     temp_jitter=0.01, opacity=(0.4, 0.8))
    # glints: short bright horizontal dabs, denser on the sun path
    r = core.rng("glint")
    n = 2600
    gx = r.uniform(0, CW, n); gy = HORIZON + 4 + r.uniform(0, 1, n) ** 1.6 * 700
    keep = r.uniform(0, 1, n) < (0.12 + 0.88 * np.exp(-((gx - 2350) / 430.0) ** 2))
    gm = np.zeros(hw, np.uint8)
    for x, y in zip(gx[keep], gy[keep]):
        L = 2 + (y - HORIZON) * 0.035 * r.uniform(0.5, 1.5)
        cv2.line(gm, (int(x * 16), int(y * 16)), (int((x + L) * 16), int(y * 16)), 255, 1, cv2.LINE_AA, shift=4)
    gmf = gm.astype(F32) / 255.0
    sea += (C("#FFF6E0") - sea) * (gmf * 0.55)[..., None]
    rgba[..., :3] = sea; rgba[..., 3] = sea_m
    # far mountains (left peninsula) + right faint range + islands
    def ridge(x0, x1, base_y, peak, seed, rough=0.5):
        xs = np.arange(CW, dtype=F32)
        t = np.clip((xs - x0) / (x1 - x0), 0, 1)
        env = np.sin(np.pi * t) ** 0.7
        n1 = paint.noise((1, CW), 140, (seed, "r1"), 4)[0] * rough
        n2 = paint.noise((1, CW), 35, (seed, "r2"), 2)[0] * rough * 0.35
        h = peak * env * (1 + n1 + n2)
        h = np.where((xs > x0) & (xs < x1), np.maximum(h, 0), 0)
        return base_y - h
    layers = [  # (x0, x1, peak px, colour top, colour base, seed)
        (-300, 1250, 150, "#9DB0C6", "#C3D1DC", "m1"),
        (-200, 700, 95, "#8CA2BB", "#B5C6D4", "m2"),
        (1900, 3300, 55, "#B4C4D4", "#D0DCE3", "m3"),
        (1330, 1520, 22, "#A9BACB", "#C9D6DF", "i1"),
        (1610, 1700, 12, "#AFBFCF", "#CCD8E0", "i2"),
        (2520, 2690, 18, "#B2C2D1", "#CDD9E1", "i3"),
    ]
    for (x0, x1, pk, ct, cb, sd) in layers:
        top = ridge(x0, x1, HORIZON + 1, pk, sd)
        m = (yy >= top[None, :]) & (yy <= HORIZON + 2)
        m = m.astype(F32)
        m = paint.roughen_mask(m, 1.5, 6, (sd, "e"))
        hgt = np.clip((HORIZON - yy) / max(pk, 1), 0, 1)
        col = paint.mix(np.broadcast_to(C(cb), (CH, CW, 3)).copy(), C(ct), hgt ** 0.8)
        # light from the right: slope facing right lighter-warm
        dtop = np.gradient(top)
        lit = np.clip(-dtop[None, :] * 0.6, -1, 1)
        col = col * (1 + 0.06 * lit[..., None]) + (C("#F3E7CF") - col) * (np.clip(lit, 0, 1) * 0.10)[..., None]
        bm = paint.Brush(22, 7, seed=("mb", sd), dry=0.5)
        bb = (max(0, x0), int(top.min()) - 4, min(CW, x1), int(HORIZON + 3))
        paint.brush_pass(col, col.copy(), m, bm, ("mbp", sd), density=1.2, angle=-0.25, angle_jitter=0.35,
                         val_jitter=0.02, temp_jitter=0.012, opacity=(0.6, 0.95), bbox=bb)
        col = paint.atmos(col, 0.25, C("#E3ECEF"))
        rgba[..., :3] += (col - rgba[..., :3]) * m[..., None]
        rgba[..., 3] = np.maximum(rgba[..., 3], m)
    # horizon haze band
    hb = np.exp(-((yy - HORIZON) / 16.0) ** 2)
    rgba[..., :3] += (C("#E8EFEF") - rgba[..., :3]) * (hb * 0.5)[..., None]
    return rgba

# ----------------------------------------------------------------- town

def row_depth(cm):
    """Terrain depth Z for each image row (centre column), solving the ray/terrain hit."""
    ys = np.arange(CH, dtype=np.float64)
    Zs = np.full(CH, np.inf)
    Zgrid = np.geomspace(5, 6000, 4000)
    Yg = terrain_y(0.0, Zgrid)
    yproj = HORIZON - FOC * Yg / Zgrid
    for i, y in enumerate(ys):
        if y <= HORIZON + 1:
            continue
        hit = np.nonzero(yproj <= y)[0]
        if len(hit):
            Zs[i] = Zgrid[hit[0]]
    return Zs


def house_faces(X, Z, w, d, h, yaw, roof, pitch=0.45, over=0.45, ridge_along_x=True):
    """Return list of (poly3d (N,3), normal, kind) for a small house box + gable roof."""
    gy = float(terrain_y(X, Z))
    c, s = math.cos(yaw), math.sin(yaw)
    def P(lx, ly, lz):
        return np.array([X + lx * c + lz * s, gy + ly, Z - lx * s + lz * c])
    hw_, hd = w / 2, d / 2
    base = gy
    faces = []
    # walls (4)
    for (a, b, nrm) in [((-hw_, -hd), (hw_, -hd), (0, 0, -1)), ((hw_, -hd), (hw_, hd), (1, 0, 0)),
                        ((hw_, hd), (-hw_, hd), (0, 0, 1)), ((-hw_, hd), (-hw_, -hd), (-1, 0, 0))]:
        q = np.array([P(a[0], -1.5, a[1]), P(b[0], -1.5, b[1]), P(b[0], h, b[1]), P(a[0], h, a[1])])
        nw = np.array([nrm[0] * c + nrm[2] * s, 0, -nrm[0] * s + nrm[2] * c])
        faces.append((q, nw, "wall"))
    rise = (d / 2 if ridge_along_x else w / 2) * pitch
    if ridge_along_x:
        r0, r1 = P(-hw_ - over, h + rise, 0), P(hw_ + over, h + rise, 0)
        e00, e10 = P(-hw_ - over, h - over * pitch, -hd - over), P(hw_ + over, h - over * pitch, -hd - over)
        e01, e11 = P(-hw_ - over, h - over * pitch, hd + over), P(hw_ + over, h - over * pitch, hd + over)
        n_front = np.array([0, 1.0, -pitch]); n_back = np.array([0, 1.0, pitch])
        Rm = np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]])
        faces.append((np.array([e00, e10, r1, r0]), Rm @ n_front, "roof"))
        faces.append((np.array([r0, r1, e11, e01]), Rm @ n_back, "roof"))
        faces.append((np.array([P(-hw_, h, -hd), P(-hw_, h, hd), P(-hw_, h + rise, 0)]), Rm @ np.array([-1.0, 0, 0]), "gable"))
        faces.append((np.array([P(hw_, h, hd), P(hw_, h, -hd), P(hw_, h + rise, 0)]), Rm @ np.array([1.0, 0, 0]), "gable"))
    else:
        r0, r1 = P(0, h + rise, -hd - over), P(0, h + rise, hd + over)
        el0, el1 = P(-hw_ - over, h - over * pitch, -hd - over), P(-hw_ - over, h - over * pitch, hd + over)
        er0, er1 = P(hw_ + over, h - over * pitch, -hd - over), P(hw_ + over, h - over * pitch, hd + over)
        Rm = np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]])
        faces.append((np.array([el0, r0, r1, el1]), Rm @ np.array([-pitch, 1.0, 0]), "roof"))
        faces.append((np.array([r0, er0, er1, r1]), Rm @ np.array([pitch, 1.0, 0]), "roof"))
        faces.append((np.array([P(-hw_, h, -hd), P(hw_, h, -hd), P(0, h + rise, -hd)]), Rm @ np.array([0, 0, -1.0]), "gable"))
    return faces, gy


ROOF_COLS = [("#4C576B", 0.62), ("#56606F", 0.14), ("#8E949C", 0.10), ("#A65A42", 0.09), ("#6E5D55", 0.05)]
WALL_COLS = [("#E4D9C4", 0.40), ("#6B4E3A", 0.30), ("#B9AE9C", 0.18), ("#8E7A66", 0.12)]


def pick(r, table):
    p = np.array([w for _, w in table]); p /= p.sum()
    return C(table[r.choice(len(table), p=p)][0])


def shade_col(alb, normal, Zdist, sun_vis=1.0):
    n = np.asarray(normal, np.float64); n = n / (np.linalg.norm(n) + 1e-9)
    ndl = max(0.0, float(n @ LIGHT)) * sun_vis
    amb = SHADOW_MUL * (1.0 + 0.15 * max(0.0, n[1]))
    col = alb * (amb + SUN_C * np.array([1.12, 1.0, 0.84], F32) * 1.05 * ndl)
    return paint.atmos(np.clip(col, 0, 1), float(haze_amt(Zdist)), HAZE)


def draw_poly(rgb, alpha, poly2d, col, a=1.0):
    m, bb = paint.poly_mask_local([poly2d], clip_hw=(CH, CW))
    if m is None or m.max() <= 0:
        return None
    paint.paint_local(rgb, m, bb, col, a, alpha)
    return bb


def draw_lines(rgb, lines, width, col, a=1.0, alpha=None):
    m, bb = paint.line_mask_local(lines, width=width, clip_hw=(CH, CW))
    if m is None:
        return
    paint.paint_local(rgb, m, bb, col, a, alpha)


def draw_house(rgb, alpha, cm, X, Z, w, d, h, yaw, seed, detail=1.0, ridge_along_x=True, roof_col=None, wall_col=None,
               post_walls=None):
    r = core.rng("house", seed)
    roof_alb = roof_col if roof_col is not None else pick(r, ROOF_COLS)
    wall_alb = wall_col if wall_col is not None else pick(r, WALL_COLS)
    roof_alb = roof_alb * r.uniform(0.92, 1.08)
    plaster_top = r.uniform() < 0.55
    faces, gy = house_faces(X, Z, w, d, h, yaw, None, pitch=r.uniform(0.40, 0.55), ridge_along_x=ridge_along_x)
    scale = FOC / Z
    # soft contact/cast shadow on the ground toward the left (light from the right)
    if detail >= 0:
        q, _ = cm.project([(X - w * 0.5 - h * 0.6, gy, Z - d * 0.5), (X + w * 0.5, gy, Z - d * 0.5),
                           (X + w * 0.5, gy, Z + d * 0.5 + h * 0.3), (X - w * 0.5 - h * 0.6, gy, Z + d * 0.5 + h * 0.3)])
        m, bb = paint.poly_mask_local([q], pad=6, clip_hw=(CH, CW))
        if m is not None:
            m = cv2.GaussianBlur(m, (0, 0), max(0.8, scale * 0.25))
            x0, y0, x1, y1 = bb
            rgb[y0:y1, x0:x1] *= (1 - 0.35 * m[..., None] * np.array([1.0, 0.95, 0.75], F32))
    vis = []
    for q3, nrm, kind in faces:
        ctr = q3.mean(0)
        view = ctr - cm.pos
        if np.dot(nrm, view) >= 0:
            continue
        q2, dd = cm.project(q3)
        if dd.min() < 1:
            continue
        vis.append((float(np.linalg.norm(view)), q3, q2, nrm, kind))
    vis.sort(key=lambda v: (v[4] == "roof", -v[0]))   # walls/gables first, roofs on top (seen from above)
    walls_done = False
    for dist, q3, q2, nrm, kind in vis:
        if kind == "roof" and not walls_done:
            walls_done = True
            if post_walls is not None:
                post_walls()
        alb = roof_alb if kind == "roof" else wall_alb
        if kind == "gable":
            alb = C("#E7DDC9") if plaster_top else wall_alb * 1.05
        col = shade_col(alb, nrm, Z)
        bb = draw_poly(rgb, alpha, q2, col)
        if bb is None or detail <= 0:
            continue
        if kind == "roof" and scale * 0.3 > 2.2:
            n_l = int(np.clip(np.linalg.norm(q3[1] - q3[0]) / 0.30, 3, 60))
            lines = [np.array([q2[0] + (q2[1] - q2[0]) * (k / n_l), q2[3] + (q2[2] - q2[3]) * (k / n_l)]) for k in range(1, n_l)]
            draw_lines(rgb, lines, max(0.7, scale * 0.05), col * 0.70, 0.6)
            hl = [ln + [scale * 0.06, 0] for ln in lines[::2]]
            draw_lines(rgb, hl, max(0.6, scale * 0.03), np.clip(col * 1.25 + 0.03, 0, 1), 0.35)
            draw_lines(rgb, [np.array([q2[0], q2[1]])], max(1.0, scale * 0.10), col * 0.45, 0.8)   # eave (tile ends)
            draw_lines(rgb, [np.array([q2[3], q2[2]])], max(1.2, scale * 0.16), np.clip(col * 1.12, 0, 1), 0.9)  # ridge cap
        if kind == "wall" and scale > 5:
            def lerp3(u, v):
                lo = q3[0] + (q3[1] - q3[0]) * u
                hi = q3[3] + (q3[2] - q3[3]) * u
                return lo + (hi - lo) * v
            hv = (h + 1.5)
            if plaster_top and h > 4:
                pq = np.array([lerp3(0, (1.5 + h * 0.55) / hv), lerp3(1, (1.5 + h * 0.55) / hv), lerp3(1, 1), lerp3(0, 1)])
                p2, _ = cm.project(pq)
                draw_poly(rgb, alpha, p2, shade_col(C("#E6DCC8"), nrm, Z))
            if wall_alb.mean() < 0.45 and scale > 9:   # dark wooden boards: horizontal board lines
                nb = int(h / 0.22)
                bl_ = []
                for k in range(1, nb):
                    v = (1.5 + k * 0.22) / hv
                    a2, _ = cm.project(np.array([lerp3(0, v), lerp3(1, v)]))
                    bl_.append(a2)
                if bl_:
                    draw_lines(rgb, bl_, max(0.6, scale * 0.025), col * 0.7, 0.5)
            Wlen = np.linalg.norm(q3[1] - q3[0])
            n_w = int(max(1, Wlen // 2.4))
            floors = [(1.5 + 0.9) / hv, (1.5 + 2.1) / hv] if h < 4 else [(1.5 + 0.9) / hv, (1.5 + 2.1) / hv, (1.5 + 3.6) / hv, (1.5 + 4.8) / hv]
            for fi in range(0, len(floors), 2):
                for k in range(n_w):
                    if r.uniform() < 0.35:
                        continue
                    t0 = (k + 0.22) / n_w; t1 = (k + 0.78) / n_w
                    wq = np.array([lerp3(t0, floors[fi]), lerp3(t1, floors[fi]), lerp3(t1, floors[fi + 1]), lerp3(t0, floors[fi + 1])])
                    w2, _ = cm.project(wq)
                    glass = C("#C3D3DA") if r.uniform() < 0.55 else C("#43404A")
                    draw_poly(rgb, alpha, w2, shade_col(glass, nrm, Z))
                    if scale > 12:
                        draw_lines(rgb, [np.vstack([w2, w2[:1]])], max(0.8, scale * 0.04), shade_col(C("#D9CFBC"), nrm, Z), 0.8)
                        mid = 0.5 * (w2[0] + w2[1]), 0.5 * (w2[3] + w2[2])
                        draw_lines(rgb, [np.array(mid)], max(0.7, scale * 0.03), shade_col(C("#8C7A68"), nrm, Z), 0.7)
            top2, _ = cm.project(np.array([q3[3], q3[2]]))
            draw_lines(rgb, [top2 + [0, scale * 0.16]], max(1.0, scale * 0.32), col * 0.55, 0.65)   # eave shadow
    return gy


def tree_blobs(cx, cy, rad, seed, n=None, flat=0.3):
    n = n or int(np.clip(rad * 0.8, 10, 60))
    return paint.crown_blobs(cx, cy, rad * 1.1, rad * 0.85, seed, n=n, rmin=0.16, rmax=0.36, flat_bottom=flat)


PAL_GREEN = [C("#2F4E44"), C("#4E7A52"), C("#7FA35A"), C("#B5CD7C")]
PAL_DARK = [C("#24403C"), C("#3A5E4C"), C("#5B8456"), C("#8DAF6A")]
PAL_CHERRY = [C("#B47E98"), C("#E79AB0"), C("#F4C6D0"), C("#FCE7EA")]


def paint_trees(rgb, alpha, cm, trees, seed, stroke=True):
    """trees = list of (x_px, y_px, radius_px, palette, Zdist).  Painted as clumps + dabs."""
    for i, (x, y, rad, pal, Zd) in enumerate(trees):
        bl = tree_blobs(x, y, rad, (seed, i))
        pal2 = [paint.atmos(c[None, None, :], float(haze_amt(Zd)), HAZE)[0, 0] for c in pal]
        trgb, mk, tone, bb = paint.clump_local(bl, pal2, (seed, "t", i), light=(0.62, -0.62, 0.48), tone_noise=0.07,
                                               edge_rough=max(1.0, rad * 0.05), edge_scale=max(3.0, rad * 0.12))
        if stroke and rad > 10:
            dab = paint.Brush(max(5, rad * 0.22), max(3, rad * 0.13), seed=(seed, "dab", int(rad // 6)), dry=0.3, taper=0.3)
            layer = trgb.copy()
            paint.brush_pass(layer, trgb, (mk > 0.3).astype(F32), dab, (seed, "dp", i), density=1.3,
                             angle=-0.9, angle_jitter=0.9, val_jitter=0.05, temp_jitter=0.02, opacity=(0.8, 1.0))
            trgb = layer
        x0, y0, x1, y1 = bb
        cx0, cy0, cx1, cy1 = max(0, x0), max(0, y0), min(CW, x1), min(CH, y1)
        if cx1 <= cx0 or cy1 <= cy0:
            continue
        sub_m = mk[cy0 - y0:cy1 - y0, cx0 - x0:cx1 - x0]
        sub_c = trgb[cy0 - y0:cy1 - y0, cx0 - x0:cx1 - x0]
        rgb[cy0:cy1, cx0:cx1] += (sub_c - rgb[cy0:cy1, cx0:cx1]) * sub_m[..., None]
        alpha[cy0:cy1, cx0:cx1] = np.maximum(alpha[cy0:cy1, cx0:cx1], sub_m)


def path_x(z):
    z = np.asarray(z, np.float64)
    return -7.0 + (z - 32) * 0.21 + 1.8 * np.sin(z / 9.0)


def paint_town_band(cm, zmin, zmax, seed, Zrow, detail=1.0, include_house=False, fill_below=False):
    """Ground + paths + houses + trees for depths [zmin, zmax) as an RGBA layer."""
    hw = (CH, CW)
    rgb = np.zeros((CH, CW, 3), F32); alpha = np.zeros(hw, F32)
    r = core.rng("town", seed)
    sel = (Zrow >= zmin) & (Zrow < zmax)
    if fill_below:
        sel |= (Zrow < zmin)
    rows = np.nonzero(sel)[0]
    if len(rows):
        y0, y1 = max(0, rows.min() - 8), rows.max() + 1
        gh = y1 - y0
        Zr = np.where(np.isfinite(Zrow[y0:y1]), Zrow[y0:y1], zmax)[:, None]
        n1 = paint.noise((gh, CW), 40, (seed, "g"), 3); n2 = paint.noise((gh, CW), 9, (seed, "g2"), 2)
        g = paint.ramp(np.clip(0.5 + n1 * 0.8 + n2 * 0.4, 0, 1), (0.3, 0.55, 0.78),
                       [C("#617C52"), C("#7A9256"), C("#93A363"), C("#ABAE74")], soft=0.10)
        Zg = np.broadcast_to(Zr, (gh, CW))
        beach = np.clip((Zg - 1500.0) / 250.0, 0, 1)
        g = paint.mix(g, C("#D9CFB6"), beach * 0.9)
        g = g * (SHADOW_MUL * 0.62 + SUN_C * 0.52)
        g = paint.atmos(g, haze_amt(Zr), HAZE)
        b = paint.Brush(18, 7, seed=(seed, "gb"), dry=0.4)
        paint.brush_pass(g, g.copy(), np.ones((gh, CW), F32), b, (seed, "gbp"), density=1.0, angle=0.15,
                         angle_jitter=0.5, val_jitter=0.04, temp_jitter=0.02, opacity=(0.6, 0.95))
        rgb[y0:y1] = g
        ramp_a = np.clip((np.arange(gh)[:, None] - 0) / 8.0, 0, 1)
        alpha[y0:y1] = ramp_a
    # winding stone stairway / lane (near + mid): a light band on the ground
    if zmin < 400:
        zs = np.linspace(max(zmin, 32), min(zmax, 104), 90)
        xs_ = path_x(zs)
        L = []; R = []
        for xw, zw in zip(xs_, zs):
            gy = float(terrain_y(xw, zw))
            q, _ = cm.project([(xw - 1.3, gy + 0.02, zw), (xw + 1.3, gy + 0.02, zw)])
            L.append(q[0]); R.append(q[1])
        poly = np.vstack([np.array(L), np.array(R)[::-1]])
        m, bb = paint.poly_mask_local([poly], clip_hw=(CH, CW))
        if m is not None:
            m = paint.roughen_mask(m, 1.5, 6, (seed, "path"))
            paint.paint_local(rgb, m, bb, shade_col(C("#C9BFAE"), (0, 1, 0), 120.0), 1.0, alpha)
            steps = []
            for k in range(0, len(L) - 1, 2):
                steps.append(np.array([L[k], R[k]]))
            draw_lines(rgb, steps, 1.2, shade_col(C("#857C72"), (0, 1, 0), 150.0), 0.6)
    items = []
    z = zmin
    while z < zmax:
        dz = float(np.clip(z * 0.06, 8.0, 60.0))
        half = z * math.tan(math.radians(21)) + 20
        x = -half + r.uniform(0, 10)
        while x < half:
            w = r.uniform(6.0, 10.5); d = r.uniform(5.0, 8.5)
            gap = r.uniform(2.0, 7.0) * (1 + z / 500)
            zz = z + r.uniform(-dz * 0.3, dz * 0.3)
            pl = r.uniform()
            if include_house and zz < 100:
                pl = 0.75 + 0.25 * pl          # foreground hillside: gardens and trees, no houses
            elif zmin >= 560:
                pl = pl * 2.1                  # far town: sparser, greener
            if pl < 0.70:
                items.append(("house", x, zz, w, d))
            elif pl < 0.88:
                items.append(("tree", x, zz, r.uniform(3.5, 6.5), None))
            if r.uniform() < 0.45:
                items.append(("tree", x + w * 0.5 + gap * 0.5, zz + r.uniform(-2, 2), r.uniform(2.5, 5.0), None))
            if include_house and zz < 100:
                for _ in range(3):   # garden shrubs on the foreground slope
                    items.append(("tree", x + r.uniform(-w, w), zz + r.uniform(-dz, dz) * 0.5, r.uniform(0.8, 1.8), None))
            x += w + gap
        z += dz
    def clear(it):
        _, x, zz, *_ = it
        if include_house and abs(x - HOUSE["X"]) < 14 and abs(zz - HOUSE["Z"]) < 10:
            return False
        if include_house and HOUSE["Z"] - 60 < zz < HOUSE["Z"] and abs(x - HOUSE["X"]) < 9:
            return False   # keep the view to the robot house open
        if zz < 108 and abs(x - path_x(zz)) < 4.0:
            return False
        if include_house and zz < HOUSE["Z"] and abs(x - HOUSE["X"]) < 6 + (HOUSE["Z"] - zz) * 0.05:
            return False
        return True
    items = [it for it in items if clear(it)]
    if include_house:
        hq, _ = cm.project([(HOUSE["X"] - 13, terrain_y(HOUSE["X"], HOUSE["Z"]) + 12, HOUSE["Z"]),
                            (HOUSE["X"] + 5, terrain_y(HOUSE["X"], HOUSE["Z"]) - 3, HOUSE["Z"] - 4)])
        hb = (hq[:, 0].min(), hq[:, 1].min(), hq[:, 0].max(), hq[:, 1].max())
        def off_house(it):
            kind, x, zz, w, d = it
            if zz >= HOUSE["Z"] - 2:
                return True
            gy = float(terrain_y(x, zz))
            size = (w if kind == "tree" else max(w, 6)) * 1.3
            q, _ = cm.project([(x - size, gy + size * 1.4, zz), (x + size, gy, zz)])
            return q[1][0] < hb[0] or q[0][0] > hb[2] or q[0][1] > hb[3] or q[1][1] < hb[1]
        items = [it for it in items if off_house(it)]
        items.append(("robot", HOUSE["X"], HOUSE["Z"], 0, 0))
    items.sort(key=lambda it: -it[2])
    house_px = None
    for it in items:
        kind, x, zz, w, d = it
        if kind == "robot":
            house_px = paint_robot_house(rgb, alpha, cm)
        elif kind == "house":
            hh = r.choice([2.9, 3.1, 5.6, 5.9], p=[0.35, 0.30, 0.22, 0.13])
            draw_house(rgb, alpha, cm, x, zz, w, d, hh, r.uniform(-0.15, 0.15), (seed, x, zz), detail,
                       ridge_along_x=r.uniform() < 0.72)
        else:
            gy = float(terrain_y(x, zz))
            q, dd = cm.project([(x, gy + w * 0.9, zz)])
            rad = FOC * w * 0.62 / zz
            if include_house and zz < 100:
                rad = min(rad, 125.0)
            u = r.uniform()
            pal = PAL_CHERRY if u < 0.30 else (PAL_GREEN if u < 0.72 else PAL_DARK)
            if rad >= 1.5:
                paint_trees(rgb, alpha, cm, [(q[0][0], q[0][1], rad, pal, zz)], (seed, "tr", x, zz), stroke=rad > 7)
    return rgb, alpha, house_px


def paint_robot_house(rgb, alpha, cm):
    """The robot's small old wooden house + stone terrace wall + cherry tree (near layer)."""
    X, Z, w, d, h = HOUSE["X"], HOUSE["Z"], HOUSE["w"], HOUSE["d"], HOUSE["h"]
    gy = float(terrain_y(X, Z))
    # stone terrace wall in front of the plot
    q, _ = cm.project([(X - 7, gy - 0.2, Z - 4.2), (X + 6.5, gy - 0.2, Z - 4.2), (X + 6.5, gy - 2.6, Z - 4.4), (X - 7, gy - 2.6, Z - 4.4)])
    stone = shade_col(C("#A39C8F"), (0, 0.2, -1), Z)
    bb = draw_poly(rgb, alpha, q, stone)
    if bb is not None:
        x0, y0, x1, y1 = bb
        st = paint.noise((y1 - y0, x1 - x0), 3.5, "stones", 2)
        cells = (np.abs(np.sin(np.arange(x1 - x0)[None, :] / 4.2 + np.arange(y1 - y0)[:, None] * 0.4)) < 0.18)
        sub = rgb[y0:y1, x0:x1]
        mm = paint.poly_mask((CH, CW), [q])[y0:y1, x0:x1]
        sub *= (1 + (st * 0.25 - cells * 0.12)[..., None] * mm[..., None])
    c, s_ = math.cos(0.06), math.sin(0.06)
    def P(lx, ly, lz):
        return np.array([X + lx * c + lz * s_, gy + ly, Z - lx * s_ + lz * c])
    def extras():
        band = np.array([P(-w / 2, h - 0.8, -d / 2 - 0.01), P(w / 2, h - 0.8, -d / 2 - 0.01), P(w / 2, h, -d / 2 - 0.01), P(-w / 2, h, -d / 2 - 0.01)])
        q3, _ = cm.project(band)
        draw_poly(rgb, alpha, q3, shade_col(C("#E8DFCB"), (0, 0, -1), Z))
        # entrance on the front (camera-facing) wall, right part: frosted-glass sliding door + canopy
        fz = -d / 2 - 0.02
        door = np.array([P(1.2, 0, fz), P(3.2, 0, fz), P(3.2, 1.85, fz), P(1.2, 1.85, fz)])
        q2, _ = cm.project(door)
        draw_poly(rgb, alpha, q2, shade_col(C("#E6DDBF"), (0, 0, -1), Z) * np.array([1.05, 1.0, 0.92], F32))
        for lx in (1.2, 2.2, 3.2):
            a2, _ = cm.project(np.array([P(lx, 0, fz - 0.01), P(lx, 1.85, fz - 0.01)]))
            draw_lines(rgb, [a2], 1.8, shade_col(C("#4C3628"), (0, 0, -1), Z), 0.95)
        for yy in (0.45, 0.95, 1.4, 1.85):
            a2, _ = cm.project(np.array([P(1.2, yy, fz - 0.01), P(3.2, yy, fz - 0.01)]))
            draw_lines(rgb, [a2], 1.4, shade_col(C("#4C3628"), (0, 0, -1), Z), 0.9)
        kick = np.array([P(1.2, 0, fz - 0.01), P(3.2, 0, fz - 0.01), P(3.2, 0.45, fz - 0.01), P(1.2, 0.45, fz - 0.01)])
        k2, _ = cm.project(kick)
        draw_poly(rgb, alpha, k2, shade_col(C("#6B4E3A"), (0, 0, -1), Z))
        can = np.array([P(1.0, 2.05, fz), P(3.4, 2.05, fz), P(3.4, 1.95, fz - 0.7), P(1.0, 1.95, fz - 0.7)])
        c2, _ = cm.project(can)
        draw_poly(rgb, alpha, c2, shade_col(C("#4A5468"), (0, 1, -0.4), Z))
        cs = np.array([P(1.0, 1.9, fz - 0.01), P(3.4, 1.9, fz - 0.01), P(3.4, 1.62, fz - 0.01), P(1.0, 1.62, fz - 0.01)])
        s2, _ = cm.project(cs)
        draw_poly(rgb, alpha, s2, shade_col(C("#6B4E3A"), (0, 0, -1), Z) * 0.75, 0.55)
        mb = np.array([P(3.45, 0.75, fz - 0.03), P(3.75, 0.75, fz - 0.03), P(3.75, 1.15, fz - 0.03), P(3.45, 1.15, fz - 0.03)])
        m2, _ = cm.project(mb)
        draw_poly(rgb, alpha, m2, shade_col(C("#B5452F"), (0, 0, -1), Z))   # little red mailbox by the door
        for zz in np.linspace(-d / 2 + 0.5, d / 2 - 0.5, 3):   # small windows on the front wall
            pass
        for lx in (-3.0, -1.2):
            wq = np.array([P(lx, 1.0, -d / 2 - 0.02), P(lx + 1.2, 1.0, -d / 2 - 0.02), P(lx + 1.2, 1.9, -d / 2 - 0.02), P(lx, 1.9, -d / 2 - 0.02)])
            w2, _ = cm.project(wq)
            draw_poly(rgb, alpha, w2, shade_col(C("#C9D4D8"), (0, 0, -1), Z))
            draw_lines(rgb, [np.vstack([w2, w2[:1]])], 1.4, shade_col(C("#4C3628"), (0, 0, -1), Z), 0.9)
            draw_lines(rgb, [np.array([0.5 * (w2[0] + w2[1]), 0.5 * (w2[3] + w2[2])])], 1.2, shade_col(C("#4C3628"), (0, 0, -1), Z), 0.9)
    gyy = draw_house(rgb, alpha, cm, X, Z, w, d, h, 0.06, "robohouse", 1.0, ridge_along_x=True,
                     roof_col=C("#46526A"), wall_col=C("#6E4F3A"), post_walls=extras)
    # cherry tree beside the house (left), big and full
    tq, _ = cm.project([(X - 7.0, gy + 6.2, Z - 1.0)])
    rad = FOC * 5.6 / (Z - 1)
    trunk = paint.line_mask((CH, CW), [np.array([[tq[0][0] + rad * 0.1, tq[0][1] + rad * 1.4], [tq[0][0], tq[0][1] + rad * 0.5],
                                                  [tq[0][0] - rad * 0.3, tq[0][1]]])], width=rad * 0.12, taper=0.4)
    rgb[...] += (C("#4E3C40") - rgb) * trunk[..., None]
    alpha[...] = np.maximum(alpha, trunk)
    paint_trees(rgb, alpha, cm, [(tq[0][0], tq[0][1], rad, PAL_CHERRY, Z)], "robotree", stroke=True)
    hq, _ = cm.project([(X, gy + h + 1.2, Z)])
    return hq[0]


def paint_poles(cm):
    """Near power pole + wires against the sky, and a farther pole."""
    rgba = np.zeros((CH, CW, 4), F32)
    rgb = rgba[..., :3]; al = np.zeros((CH, CW), F32)
    poles = [(-5.5, 25.0, 10.5), (2.0, 92.0, 10.0), (9.0, 32.0, 10.5)]
    tops = []
    for i, (X, Z, hgt) in enumerate(poles):
        gy = float(terrain_y(X, Z))
        q, _ = cm.project([(X, gy - 2.0, Z), (X, gy + hgt, Z)])
        wpx = FOC * 0.32 / Z
        pts = np.array([q[0], q[1]])
        m = paint.line_mask((CH, CW), [pts], widths=[[wpx * 1.12, wpx * 0.85]])
        # lit right edge, shadowed body (concrete pole)
        xs = np.arange(CW, dtype=F32)[None, :]
        rel = np.clip((xs - (pts[0, 0] - wpx / 2)) / max(wpx, 1), 0, 1)
        col = paint.mix(np.broadcast_to(C("#6E7385"), (CH, CW, 3)).copy(), C("#C9C2B2"), rel ** 3)
        rgb += (col - rgb) * m[..., None]; al = np.maximum(al, m)
        # cross arms + insulators
        ty = q[1][1]
        for k, (dy, half) in enumerate(((0.55, 1.0), (1.35, 0.8))):
            ya = ty + FOC * dy / Z
            arm = paint.line_mask((CH, CW), [np.array([[pts[1, 0] - FOC * half / Z, ya], [pts[1, 0] + FOC * half / Z, ya]])], width=max(1.2, FOC * 0.09 / Z))
            rgb += (C("#4F5566") - rgb) * arm[..., None]; al = np.maximum(al, arm)
            for sx in (-0.8, 0.0, 0.8):
                ix = pts[1, 0] + FOC * half * sx / Z
                ins = paint.line_mask((CH, CW), [np.array([[ix, ya], [ix, ya - FOC * 0.16 / Z]])], width=max(1.2, FOC * 0.07 / Z))
                rgb += (C("#D8D5CC") - rgb) * ins[..., None]; al = np.maximum(al, ins)
            tops.append([(pts[1, 0] + FOC * half * sx / Z, ya - FOC * 0.16 / Z) for sx in (-0.8, 0.0, 0.8)])
        # transformer can on the near pole
        if i == 0:
            cy_ = ty + FOC * 2.4 / Z
            can = np.array([[pts[1, 0] - wpx * 1.6, cy_], [pts[1, 0] - wpx * 0.5, cy_], [pts[1, 0] - wpx * 0.5, cy_ + wpx * 3.2], [pts[1, 0] - wpx * 1.6, cy_ + wpx * 3.2]])
            cm_ = paint.poly_mask((CH, CW), [can])
            rgb += (C("#7D8494") - rgb) * cm_[..., None]; al = np.maximum(al, cm_)
    # wires: catenary-ish sag between pole tops, plus wires leaving the frame
    def wire(p0, p1, sag, wid):
        t = np.linspace(0, 1, 60)
        x = p0[0] + (p1[0] - p0[0]) * t
        y = p0[1] + (p1[1] - p0[1]) * t + sag * 4 * t * (1 - t)
        return np.stack([x, y], 1), wid
    wires = []
    near, far, side = tops[0:2], tops[2:4], tops[4:6]
    for k in range(3):
        wires.append(wire(near[0][k], far[0][k], 40 + 8 * k, 2.2))
        wires.append(wire(near[1][k], far[1][k], 36 + 6 * k, 2.0))
        wires.append(wire(near[0][k], side[0][k], 30 + 5 * k, 2.0))
        wires.append(wire(side[0][k], (CW + 400, side[0][k][1] + 160), 60, 1.8))
        wires.append(wire(near[1][k], (-600, near[1][k][1] - 420), -70, 2.6))
    for pts, wid in wires:
        m = paint.line_mask((CH, CW), [pts], width=wid)
        rgb += (C("#3A3F4E") - rgb) * (m * 0.9)[..., None]; al = np.maximum(al, m * 0.9)
    rgba[..., 3] = al
    return rgba


def paint_fg_branches():
    """Out-of-focus cherry branch entering from the top-left corner: a dark branch with
    twigs, blossom clusters with lit/shadow sides and loose single flowers (mild DOF)."""
    hw = (CH, CW)
    rgb = np.zeros((CH, CW, 3), F32); al = np.zeros(hw, F32)
    br = paint.wobble(np.array([[-80, 40], [200, 120], [470, 190], [760, 175], [930, 120]]), 7, 120, "fgb")
    m = paint.line_mask(hw, [br], widths=[np.linspace(34, 10, len(br))])
    tw = [paint.wobble(np.array([[260, 140], [360, 270], [420, 360]]), 4, 60, "fgt1"),
          paint.wobble(np.array([[520, 195], [640, 110], [700, 40]]), 4, 60, "fgt2"),
          paint.wobble(np.array([[700, 180], [800, 270], [880, 300]]), 4, 60, "fgt3"),
          paint.wobble(np.array([[120, 100], [150, 220], [130, 300]]), 4, 60, "fgt4")]
    m = np.maximum(m, paint.line_mask(hw, tw, width=11, taper=0.6))
    bark = paint.mix(np.broadcast_to(C("#3B2C33"), (CH, CW, 3)).copy(), C("#6A5458"), np.clip(paint.noise(hw, 6, "bark", 2) * 3 + 0.3, 0, 1) * 0.5)
    rgb += (bark - rgb) * m[..., None]; al = np.maximum(al, m)
    clumps = [(150, 110, 95), (330, 250, 80), (420, 380, 62), (600, 175, 92), (700, 60, 70), (95, 290, 70),
              (860, 290, 66), (800, 170, 58), (240, 40, 60)]
    pal = [C("#B37591"), C("#E492AB"), C("#F4C6D0"), C("#FCE8EC")]
    for i, (x, y, rad) in enumerate(clumps):
        bl = paint.crown_blobs(x, y, rad, rad * 0.8, ("fgc", i), n=34, rmin=0.14, rmax=0.30, flat_bottom=0.1)
        trgb, mk, tone, bb = paint.clump_local(bl, pal, ("fgc", i), light=(0.6, -0.65, 0.45), edge_rough=3, edge_scale=6)
        dab = paint.Brush(13, 8, seed=("fgd", i), dry=0.3)
        lay = trgb.copy()
        paint.brush_pass(lay, trgb, (mk > 0.3).astype(F32), dab, ("fgdp", i), density=1.4, angle=-0.6, angle_jitter=1.2,
                         val_jitter=0.05, temp_jitter=0.02, opacity=(0.85, 1.0))
        x0, y0, x1, y1 = bb
        cx0, cy0, cx1, cy1 = max(0, x0), max(0, y0), min(CW, x1), min(CH, y1)
        sub_m = mk[cy0 - y0:cy1 - y0, cx0 - x0:cx1 - x0]
        rgb[cy0:cy1, cx0:cx1] += (lay[cy0 - y0:cy1 - y0, cx0 - x0:cx1 - x0] - rgb[cy0:cy1, cx0:cx1]) * sub_m[..., None]
        al[cy0:cy1, cx0:cx1] = np.maximum(al[cy0:cy1, cx0:cx1], sub_m)
    # loose five-petal flowers on the cluster rims
    r = core.rng("fgflowers")
    for k in range(40):
        i = r.integers(0, len(clumps)); x, y, rad = clumps[i]
        a = r.uniform(0, 2 * np.pi); d = rad * r.uniform(0.75, 1.05)
        fx_, fy_ = x + np.cos(a) * d, y + np.sin(a) * d * 0.8
        fr = r.uniform(7, 12)
        tt = np.linspace(0, 2 * np.pi, 40)
        rr = fr * (0.75 + 0.25 * np.abs(np.cos(2.5 * tt)))
        poly = np.stack([fx_ + np.cos(tt) * rr, fy_ + np.sin(tt) * rr], 1)
        fm, fb = paint.poly_mask_local([poly], clip_hw=hw)
        if fm is None:
            continue
        paint.paint_local(rgb, fm, fb, pal[3] if r.uniform() < 0.6 else pal[2], 1.0, al)
        cm_, cb_ = paint.poly_mask_local([np.stack([fx_ + np.cos(tt) * fr * 0.25, fy_ + np.sin(tt) * fr * 0.25], 1)], clip_hw=hw)
        paint.paint_local(rgb, cm_, cb_, C("#C96A86"), 0.9)
    rgba = np.dstack([rgb, al])
    return fx.dof_blur(rgba, 6.0)


def build():
    t0 = time.time()
    cm = cam()
    Zrow = row_depth(cm)
    sky = paint_sky()
    far = paint_far(cm)
    tf_rgb, tf_a, _ = paint_town_band(cm, 560, 2400, "far", Zrow, detail=0.0)
    tm_rgb, tm_a, _ = paint_town_band(cm, 200, 560, "mid", Zrow, detail=1.0)
    tn_rgb, tn_a, house_px = paint_town_band(cm, 40, 200, "near", Zrow, detail=1.0, include_house=True, fill_below=True)
    poles = paint_poles(cm)
    fg = paint_fg_branches()
    # painterly unifying pass on the town bands (screen space, small dabs)
    for nm, (rgb, a, L, Wd, dens, ang, jit, op) in dict(
            far=(tf_rgb, tf_a, 24, 5, 1.6, 0.0, 0.08, (0.75, 1.0)),      # distant town painted as horizontal marks
            ).items():
        b = paint.Brush(L, Wd, seed=("tu", nm), dry=0.4)
        paint.brush_pass(rgb, rgb.copy(), (a > 0.6).astype(F32), b, ("tup", nm), density=dens, angle=ang,
                         angle_jitter=jit, val_jitter=0.025, temp_jitter=0.012, opacity=op)
    # far band: soften the speckle of tiny roofs (aerial perspective also softens edges)
    tf_rgb[...] = cv2.GaussianBlur(tf_rgb, (0, 0), 1.4)
    tf_a[...] = cv2.GaussianBlur(tf_a, (0, 0), 0.8)
    pap = paint.paper((CH, CW), "town")
    sky = paint.apply_paper(sky, pap, 0.009)
    layers = dict(sky=sky, far=far, town_far=np.dstack([tf_rgb, tf_a]), town_mid=np.dstack([tm_rgb, tm_a]),
                  town_near=np.dstack([tn_rgb, tn_a]), poles=poles, fg=fg)
    for k in ("far", "town_far", "town_mid", "town_near"):
        layers[k][..., :3] = paint.apply_paper(layers[k][..., :3], pap, 0.009)
    layout = dict(name="town_spring", canvas=[CW, CH], horizon_y=HORIZON, focal_px=FOC,
                  robot_house_px=[round(float(house_px[0]), 1), round(float(house_px[1]), 1)],
                  layer_depth_m=LAYER_DEPTH, layer_order=["sky", "far", "town_far", "town_mid", "town_near", "poles", "fg"],
                  push_in=dict(frames=150, start=dict(cx=CW / 2, cy=CH / 2, zoom=1920 / CW),
                               end=dict(cx=float(house_px[0]) - 120, cy=float(house_px[1]) - 40, zoom=1920 / CW * 1.42),
                               dolly_m=7.0),
                  light_dir_world=LIGHT.tolist(), note="parallax: see bg_town.render_view()")
    paint.save_layers("town_spring", layers, layout)
    print(f"town painted in {time.time() - t0:.1f}s")
    return layers, layout

# ----------------------------------------------------------- camera move

def view_params(layout, t):
    """t in 0..1 -> (cx, cy, zoom, dolly_m)."""
    pi = layout["push_in"]
    e = float(core.ease_in_out(t, 2.2))
    s, en = pi["start"], pi["end"]
    cx = s["cx"] + (en["cx"] - s["cx"]) * e
    cy = s["cy"] + (en["cy"] - s["cy"]) * e
    zoom = s["zoom"] * (en["zoom"] / s["zoom"]) ** e
    return cx, cy, zoom, pi["dolly_m"] * e


def render_view(L, layout, t, out_wh=(core.W, core.H)):
    cx, cy, zoom, dolly = view_params(layout, t)
    px, py = CW / 2, HORIZON   # principal point: the dolly scales layers about it
    out = None
    for name in layout["layer_order"]:
        lay = L[name]
        Zl = layout["layer_depth_m"][name]
        s = Zl / max(Zl - dolly, 1e-3) if Zl < 1e8 else 1.0
        # canvas point p -> scaled about principal point -> view crop
        M1 = np.array([[s, 0, px * (1 - s)], [0, s, py * (1 - s)], [0, 0, 1]])
        V = np.vstack([core.view_matrix(cx, cy, zoom, out_wh), [0, 0, 1]])
        M = (V @ M1)[:2]
        if lay.shape[-1] == 3:
            out = core.warp_affine(lay, M, out_wh, "linear", "edge")
        else:
            w = core.warp_affine(lay, M, out_wh, "linear", "transparent")
            out = core.over(out, w)
    return out


def lookdev(rev):
    t = time.time()
    L, layout = build()
    t_bg = time.time() - t
    full = L["sky"].copy()
    for k in layout["layer_order"][1:]:
        full = core.over(full, L[k])
    core.save_image(os.path.join(rev, "town_spring_full.png"), full)
    t = time.time()
    a = fx.finish(render_view(L, layout, 0.0), "spring_morning", 0)
    t_fin = time.time() - t
    core.save_image(os.path.join(rev, "town_spring_frame_start.png"), a)
    b = fx.finish(render_view(L, layout, 1.0), "spring_morning", 149)
    core.save_image(os.path.join(rev, "town_spring_frame_end.png"), b)
    print(f"town: paint {t_bg:.1f}s, view+finish {t_fin:.2f}s/frame")

# ------------------------------------------------------------ petals test

_PT = {}


def _pt_init():
    L = paint.load_layers("town_spring")
    _PT["L"] = L
    _PT["layout"] = L.pop("layout")
    cols = dict(front=core.hex_rgb("#F3BFCC"), front_sh=core.hex_rgb("#DE8AA3"), back=core.hex_rgb("#F8DCE3"),
                back_sh=core.hex_rgb("#D99AB0"), base=core.hex_rgb("#D9728F"))
    _PT["petals"] = fx.Petals("S01_petals", 150, (0, 0, core.W, core.H), wind=(2.6, 1.0), size=(10, 24),
                              depth=(0.3, 1.0), colors=cols)


def _pt_frame(f):
    L, layout = _PT["L"], _PT["layout"]
    n = 90
    t = f / (n - 1)
    img = render_view(L, layout, t * 0.6)   # the test covers the first 3 s of the 5 s move
    # swallows: two birds crossing right->left on a gentle arc, 3-drawing flap on twos
    for k, (y0, spd, ph, sc) in enumerate(((360, 26.0, 0, 26), (470, 21.0, 9, 19))):
        x = core.W + 120 - spd * (f - ph * 2)
        y = y0 - 50 * math.sin(f / 30.0 + k) + 0.06 * (x - 900)
        drawing = [1, 0, 1, 2][core.drawing_index(f + ph, 2) % 4]
        fx.draw_swallow(img, x, y, sc, drawing, heading_deg=180 + 8 * math.cos(f / 20.0))
    _PT["petals"].draw(img, f)
    return fx.finish(img, "spring_morning", f, out_uint8=True)


def petals_test(rev):
    frames = list(range(90))
    keep = set(core.sample_indices(90, 12))
    t = time.time()
    kept = core.render_video(_pt_frame, frames, os.path.join(rev, "petals_test.mp4"), workers=6,
                             initializer=_pt_init, keep=keep)
    dt = time.time() - t
    sheet = core.contact_sheet([kept[k] for k in sorted(kept)], cols=4, thumb_w=480, labels=sorted(kept))
    core.save_image(os.path.join(rev, "petals_test_sheet.png"), sheet)
    print(f"petals test: 90 frames in {dt:.1f}s ({dt / 90 * 6:.2f}s/frame/worker)")


if __name__ == "__main__":
    lookdev(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "review", "paint"))
