"""メジロ (Japanese white-eye) — 2D drawings in the same ink / cel style as the robot.

    from lib import bird as B
    rgba, info = B.draw_bird('perch', size_px=200, drawing_index=0, facing=1)
    # rgba: (H,W,4) float32 sRGB, straight alpha.  info['foot'] = (x, y) pixel in the tile where
    # the toes touch the perch; info['eye'] = eye center; info['beak'] = beak tip.
    # Paste so that `foot` lands on the perch point (robot anchors['nest'], a hand, the phone).

Drawings: 'perch', 'head_turn', 'hop', 'peck', 'flap0', 'flap1', 'flap2'
(flap cycle = 3 drawings: wings up / level / down).  facing=+1 beak to the right, -1 mirrored.
size_px = body length (tail tip to beak tip) in output pixels; works from ~40 to ~300 px
(ink ~1.3 px at 200 px).  Shadows use robot.shadow_color so the bird sits in the same light.
Deterministic: same args => same pixels (drawing_index only jitters the ink <= 0.35 px).
"""
from __future__ import annotations

import math

import numpy as np
import cv2

from .ink import INK, hexc, mix, smoothstep, smooth_field, gauss

f32 = np.float32

C_BACK = hexc('#8FA83A')       # olive green back
C_BACK_L = hexc('#A9BE4A')
C_THROAT = hexc('#E3D148')     # yellow throat
C_BELLY = hexc('#E9E6DD')      # greyish white belly
C_FLANK = hexc('#CFC6B6')
C_WING = hexc('#7F9634')
C_WING_D = hexc('#5E6E2B')
C_PRIM = hexc('#55642A')
C_TAIL = hexc('#5F7029')
C_BEAK = hexc('#4B4541')
C_EYE = hexc('#231D20')
C_RING = hexc('#FDFCF7')
C_LEG = hexc('#6E625C')

POSES = ('perch', 'head_turn', 'hop', 'peck', 'flap0', 'flap1', 'flap2')


def _rot(x, y, a):
    c, s = math.cos(a), math.sin(a)
    return x * c - y * s, x * s + y * c


def _ell(X, Y, cx, cy, rx, ry, ang=0.0):
    x, y = _rot(X - cx, Y - cy, -ang)
    k = np.sqrt((x / rx) ** 2 + (y / ry) ** 2)
    return (k - 1.0) * min(rx, ry)


def _cap(X, Y, ax, ay, bx, by, r):
    px, py = X - ax, Y - ay
    vx, vy = bx - ax, by - ay
    h = np.clip((px * vx + py * vy) / (vx * vx + vy * vy + 1e-12), 0, 1)
    return np.sqrt((px - vx * h) ** 2 + (py - vy * h) ** 2) - r


def _feather(X, Y, ax, ay, ang, L, r0, tip=0.22):
    """tapered, pointed feather from (ax,ay) along angle `ang`."""
    bx, by = ax + math.cos(ang) * L, ay + math.sin(ang) * L
    px, py = X - ax, Y - ay
    vx, vy = bx - ax, by - ay
    h = np.clip((px * vx + py * vy) / (vx * vx + vy * vy + 1e-12), 0, 1)
    rr = r0 * (1.0 - (1.0 - tip) * h ** 1.6)
    return np.sqrt((px - vx * h) ** 2 + (py - vy * h) ** 2) - rr


def _tri(X, Y, p0, p1, p2):
    def cross(o, a_, X_, Y_):
        return (a_[0] - o[0]) * (Y_ - o[1]) - (a_[1] - o[1]) * (X_ - o[0])
    pts = [p0, p1, p2]
    d = np.full(X.shape, 1e9, f32)
    for i in range(3):
        a = pts[i]
        b = pts[(i + 1) % 3]
        ex, ey = b[0] - a[0], b[1] - a[1]
        wx, wy = X - a[0], Y - a[1]
        h = np.clip((wx * ex + wy * ey) / (ex * ex + ey * ey), 0, 1)
        d = np.minimum(d, (wx - ex * h) ** 2 + (wy - ey * h) ** 2)
    c0, c1, c2 = cross(p0, p1, X, Y), cross(p1, p2, X, Y), cross(p2, p0, X, Y)
    inside = ((c0 >= 0) & (c1 >= 0) & (c2 >= 0)) | ((c0 <= 0) & (c1 <= 0) & (c2 <= 0))
    return np.where(inside, -np.sqrt(d), np.sqrt(d))


def _layout(pose):
    P = dict(body_a=0.30, head=(0.36, 0.25), head_r=0.255, beak_a=0.0, wing='fold', tail_a=-0.30,
             legs='perch', eye_dx=0.07, beak_len=0.15, crouch=0.0)
    if pose == 'head_turn':
        P.update(head=(0.35, 0.27), beak_a=-0.55, eye_dx=0.03, beak_len=0.13)
    elif pose == 'hop':
        P.update(body_a=0.18, legs='hop', wing='lift', tail_a=-0.12, crouch=-0.12)
    elif pose == 'peck':
        P.update(body_a=-0.55, head=(0.40, 0.08), beak_a=-0.55, tail_a=0.35)
    elif pose.startswith('flap'):
        k = int(pose[-1])
        P.update(body_a=0.10, legs='tuck', wing=('up', 'level', 'down')[k], tail_a=-0.05)
    return P


def _const(c):
    return lambda X, Y: c


def _wing_set(name, bx, by, ang, folded, far=False):
    """Coverts + 4 overlapping primaries (each its own part, so ink separates the feathers)."""
    parts = []
    dk = 0.9 if far else 1.0
    if folded:
        # primaries first (under the coverts), pointing back along the body
        for k in range(4):
            a = ang + math.pi - 0.10 + 0.07 * k
            ax_, ay_ = bx + math.cos(ang) * (-0.06 + 0.035 * k), by + math.sin(ang) * (-0.06 + 0.035 * k) - 0.018 * k
            L = 0.30 + 0.035 * (3 - k)
            parts.append((f'{name}_p{k}', (lambda ax_=ax_, ay_=ay_, a=a, L=L:
                                           (lambda X, Y: _feather(X, Y, ax_, ay_, a, L, 0.058)))(),
                          _const(C_PRIM * dk)))
        parts.append((f'{name}_cov', lambda X, Y: _ell(X, Y, bx + math.cos(ang) * 0.02, by + math.sin(ang) * 0.02,
                                                      0.25, 0.135, ang - 0.12),
                      _cov_col(bx, by, ang, dk)))
    else:
        for k in range(5):
            a = ang - 0.34 + 0.15 * k
            L = 0.40 + 0.06 * math.sin(math.pi * (k + 0.5) / 5.5)
            ax_, ay_ = bx + math.cos(ang) * 0.10, by + math.sin(ang) * 0.10
            parts.append((f'{name}_p{k}', (lambda ax_=ax_, ay_=ay_, a=a, L=L:
                                           (lambda X, Y: _feather(X, Y, ax_, ay_, a, L, 0.070, 0.18)))(),
                          _const((C_PRIM if k < 3 else C_WING_D) * dk)))
        parts.append((f'{name}_cov', lambda X, Y: _ell(X, Y, bx + math.cos(ang) * 0.13, by + math.sin(ang) * 0.13,
                                                      0.19, 0.115, ang),
                      _cov_col(bx, by, ang, dk)))
    return parts


def _cov_col(bx, by, ang, dk):
    def f(X, Y):
        u, v = _rot(X - bx, Y - by, -ang)
        c = np.empty(X.shape + (3,), f32)
        c[:] = C_WING * dk
        c[v > 0.05] = C_BACK * dk
        return c
    return f


def _parts(pose):
    L = _layout(pose)
    ba = L['body_a']
    cy0 = L['crouch']
    parts = []

    def B(x, y):
        rx_, ry_ = _rot(x, y, ba)
        return rx_, ry_ + cy0

    if L['wing'] in ('up', 'level', 'down'):
        ang = {'up': 1.25, 'level': 0.25, 'down': -0.80}[L['wing']]
        bx, by = B(-0.02, 0.12)
        parts += _wing_set('wfar', bx, by, ang + 0.25, False, far=True)
    # tail: three overlapping tapered feathers
    tx, ty = B(-0.40, -0.02)
    ta = ba + math.pi + L['tail_a']
    for k, (da, Lk) in enumerate(((-0.10, 0.30), (0.06, 0.33), (0.0, 0.31))):
        parts.append((f'tail{k}', (lambda da=da, Lk=Lk: (lambda X, Y: _feather(X, Y, tx, ty, ta + da, Lk, 0.060, 0.65)))(),
                      _const(C_TAIL * (0.92 if k == 0 else 1.0))))
    # legs
    if L['legs'] in ('perch', 'hop'):
        ext = 0.18 if L['legs'] == 'hop' else 0.06
        for dxl in (-0.03, 0.07):
            ax, ay = B(dxl, -0.24)
            bx2, by2 = ax + 0.02, ay - 0.10 - ext
            parts.append(('leg', (lambda ax=ax, ay=ay, bx2=bx2, by2=by2: (lambda X, Y: _cap(X, Y, ax, ay, bx2, by2, 0.019)))(),
                          _const(C_LEG)))
            parts.append(('toe', (lambda bx2=bx2, by2=by2: (lambda X, Y: _cap(X, Y, bx2 - 0.05, by2, bx2 + 0.07, by2 - 0.01,
                                                                                0.015)))(), _const(C_LEG)))
        foot = (0.06, B(0.0, -0.24)[1] - 0.10 - ext - 0.02)
    else:
        foot = (0.0, B(0.0, -0.36)[1])

    def body_col(X, Y):
        x, y = _rot(X, Y - cy0, -ba)
        c = np.empty(X.shape + (3,), f32)
        c[:] = C_BACK
        c[(y > 0.10) & (x > -0.1)] = C_BACK_L
        belly = y < -0.03 + 0.10 * np.clip(x, -1, 0.5)
        c[belly] = C_BELLY
        flank = belly & (y > -0.13) & (x < 0.05)
        c[flank] = C_FLANK
        throat = (x > 0.18) & (y > -0.10) & (y < 0.16)
        c[throat] = C_THROAT
        return c
    parts.append(('body', lambda X, Y: _ell(X, Y, 0, cy0, 0.46, 0.34, ba), body_col))
    hx, hy = B(*L['head'])
    hr = L['head_r']
    ha = L['beak_a'] + ba

    def head_col(X, Y):
        x, y = _rot(X - hx, Y - hy, -ha)
        c = np.empty(X.shape + (3,), f32)
        c[:] = C_BACK
        c[(y > 0.10)] = C_BACK_L
        c[(y < -0.05) & (x > -0.06)] = C_THROAT
        return c
    parts.append(('head', lambda X, Y: np.sqrt((X - hx) ** 2 + (Y - hy) ** 2) - hr, head_col))
    bdir = ha
    bxs, bys = hx + math.cos(bdir) * (hr - 0.03), hy + math.sin(bdir) * (hr - 0.03) - 0.01
    tipx, tipy = bxs + math.cos(bdir) * L['beak_len'], bys + math.sin(bdir) * L['beak_len'] - 0.012
    nx_, ny_ = -math.sin(bdir) * 0.034, math.cos(bdir) * 0.034
    parts.append(('beak', lambda X, Y: _tri(X, Y, (bxs + nx_, bys + ny_), (bxs - nx_, bys - ny_), (tipx, tipy)),
                  _const(C_BEAK)))
    edx = L['eye_dx']
    ex_, ey_ = hx + math.cos(ha) * edx - math.sin(ha) * 0.03, hy + math.sin(ha) * edx + math.cos(ha) * 0.03
    parts.append(('ring', lambda X, Y: np.sqrt((X - ex_) ** 2 + (Y - ey_) ** 2) - 0.078, _const(C_RING)))

    def eye_col(X, Y):
        c = np.empty(X.shape + (3,), f32)
        c[:] = C_EYE
        hl = (X - (ex_ - 0.013)) ** 2 + (Y - (ey_ + 0.015)) ** 2 < 0.013 ** 2
        c[hl] = C_RING
        return c
    parts.append(('eye', lambda X, Y: np.sqrt((X - ex_) ** 2 + (Y - ey_) ** 2) - 0.044, eye_col))
    w = L['wing']
    if w == 'fold':
        wx, wy = B(-0.06, 0.03)
        parts += _wing_set('wing', wx, wy, ba - 0.18, True)
    elif w == 'lift':
        wx, wy = B(-0.04, 0.07)
        parts += _wing_set('wing', wx, wy, ba + 0.30, True)
    else:
        ang = {'up': 1.40, 'level': 0.10, 'down': -1.00}[w]
        bx, by = B(-0.04, 0.06)
        parts += _wing_set('wing', bx, by, ang, False)
    return parts, foot, (ex_, ey_), (tipx, tipy)


def draw_bird(pose='perch', size_px=90, drawing_index=0, facing=1, light=(-0.55, 0.75, 0.45),
              shadow_mult=(1.0, 1.0, 1.0), ss=3):
    """Render one drawing.  Returns (rgba (H,W,4) float32 straight alpha, info dict)."""
    parts, foot, eye, beak = _parts(pose)
    return _render(parts, foot, eye, beak, size_px, drawing_index, facing, light, shadow_mult, ss, 0.95)


def _render(parts, foot, eye, beak, size_px, drawing_index, facing, light, shadow_mult, ss, pad,
            flat_extra=()):
    from .robot import shadow_color
    S = size_px * ss
    Wt = int(math.ceil(2 * pad * size_px)) * ss
    Ht = Wt
    xs = (np.arange(Wt, dtype=f32) + 0.5) / S - pad
    ys = pad - (np.arange(Ht, dtype=f32) + 0.5) / S
    X, Y = np.meshgrid(xs, ys)
    if facing < 0:
        X = -X
    ID = np.full((Ht, Wt), -1, np.int32)
    COL = np.zeros((Ht, Wt, 3), f32)
    SH = np.zeros((Ht, Wt), f32)
    lx, ly, lz = light
    ln = math.sqrt(lx * lx + ly * ly + lz * lz)
    lx, ly, lz = lx / ln, ly / ln, lz / ln
    if facing < 0:
        lx = -lx
    flatn = ('ring', 'eye', 'beak', 'leg', 'toe') + tuple(flat_extra)
    for i, (nm, sdf, colf) in enumerate(parts):
        d = sdf(X, Y)
        m = d < 0
        if not m.any():
            continue
        ID[m] = i
        cc_ = colf(X, Y)
        COL[m] = cc_ if np.ndim(cc_) == 1 else cc_[m]
        if nm in flatn:
            SH[m] = 0.0
            continue
        r = 0.12 if nm in ('body', 'head') else 0.045
        h = np.sqrt(np.clip(-d / r, 0, 1))
        gy, gx = np.gradient(h)
        nxv, nyv = -gx * S * r * 0.6, gy * S * r * 0.6
        nn = np.sqrt(nxv ** 2 + nyv ** 2 + 1.0)
        ndl = (nxv * lx + nyv * ly + lz) / nn
        SH[m] = (ndl < 0.20)[m]
    rob = ID >= 0
    shs = gauss(SH * rob, 1.1 * ss * max(1.0, size_px / 120.0)) / np.maximum(
        gauss(rob.astype(f32), 1.1 * ss * max(1.0, size_px / 120.0)), 1e-3)
    shade = smoothstep(0.42, 0.58, shs) * rob
    nm_arr = [p[0] for p in parts]
    noshade = np.isin(ID, [i for i, n in enumerate(nm_arr) if n in ('eye', 'ring')])
    shade[noshade] = 0
    sc = shadow_color(COL) * np.asarray(shadow_mult, f32)[None, None, :]
    fill = COL * (1 - shade[..., None]) + sc * shade[..., None]
    # ink: thin, varied (about 1.3 px at 200 px)
    seed = 3100 + 7919 * int(drawing_index)
    wn = smooth_field(Ht, Wt, max(8, int(0.12 * S)), seed, 1.0)
    E = np.zeros((Ht, Wt), bool)
    for sh_ in ((0, 1), (1, 0), (0, -1), (-1, 0)):
        E |= rob & ~np.roll(rob, sh_, (0, 1))
    Ei = np.zeros((Ht, Wt), bool)
    for sh_ in ((0, 1), (1, 0)):
        In = np.roll(ID, sh_, (0, 1))
        Ei |= rob & (In >= 0) & (In != ID) & (ID > In)
    base_w = float(np.clip(1.3 * (size_px / 200.0) ** 0.55, 0.75, 2.2))
    w_sil = base_w * ss * (1 + 0.28 * wn) * (0.85 + 0.35 * shade)
    w_in = 0.72 * base_w * ss * (1 + 0.25 * wn)
    cov = np.zeros((Ht, Wt), f32)
    colr = np.zeros((Ht, Wt, 3), f32)
    for EE, ww, k in ((Ei, w_in, 0.45), (E, w_sil, 0.25)):
        if not EE.any():
            continue
        src = np.where(EE, 0, 255).astype(np.uint8)
        dist, lab = cv2.distanceTransformWithLabels(src, cv2.DIST_L2, 5, labelType=cv2.DIST_LABEL_PIXEL)
        z = np.flatnonzero(EE.ravel())
        lmap = np.zeros(int(lab.max()) + 2, np.int64)
        lmap[lab.ravel()[z]] = z
        near = lmap[lab]
        w = ww.ravel()[near.ravel()].reshape(Ht, Wt)
        c = np.clip(w * 0.5 - dist + 0.5, 0, 1)
        lc = mix(INK[None, None, :], fill.reshape(-1, 3)[near.ravel()].reshape(Ht, Wt, 3) * 0.55, k)
        na = c + cov * (1 - c)
        wnn = c / np.maximum(na, 1e-6)
        colr = colr * (1 - wnn[..., None]) + lc * wnn[..., None]
        cov = na
    amp = 0.33 * ss
    jx = np.clip(smooth_field(Ht, Wt, max(8, int(0.18 * S)), seed + 1, amp * 0.6), -amp, amp)
    jy = np.clip(smooth_field(Ht, Wt, max(8, int(0.18 * S)), seed + 2, amp * 0.6), -amp, amp)
    mx, my = np.meshgrid(np.arange(Wt, dtype=f32), np.arange(Ht, dtype=f32))
    cov = cv2.remap(cov, mx + jx, my + jy, cv2.INTER_LINEAR, borderValue=0)
    colr = cv2.remap(colr, mx + jx, my + jy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    a = np.maximum(rob.astype(f32), cov)
    rgb = fill * (1 - cov[..., None]) + colr * cov[..., None]
    pm = np.concatenate([rgb * a[..., None], a[..., None]], -1)
    out = cv2.resize(pm, (Wt // ss, Ht // ss), interpolation=cv2.INTER_AREA)
    al = out[..., 3]
    rgb1 = out[..., :3] / np.maximum(al[..., None], 1e-6)
    rgba = np.concatenate([np.clip(rgb1, 0, 1), al[..., None]], -1).astype(f32)

    def to_px(p):
        x, y = p
        if facing < 0:
            x = -x
        return ((x + pad) * size_px, (pad - y) * size_px)
    info = {'foot': to_px(foot), 'eye': to_px(eye), 'beak': to_px(beak), 'size': (Wt // ss, Ht // ss)}
    return rgba, info


# ----------------------------------------------------------------------------- chicks

C_DOWN = hexc('#A3A774')        # chick down (same as the S04 time-lapse chicks)
C_DOWN_L = hexc('#B9BB8A')
C_GAPE = hexc('#F2C24C')        # yellow gape flanges
C_MOUTH = hexc('#E0643C')       # inside of the open mouth


def _chick_parts(gape, tilt, blink):
    """Head + neck of a nestling peeking over the nest rim (units: head diameter = 1)."""
    g = float(np.clip(gape, 0, 1))
    hx, hy = 0.0, 0.10
    rh = 0.40

    def head_sdf(X, Y):
        x, y = _rot(X - hx, Y - hy, -tilt)
        ang = np.arctan2(y, x)
        fluff = 0.022 * np.sin(11 * ang + 0.7) * (y > 0.05) + 0.018 * np.sin(7 * ang + 2.1) * (y > 0.15)
        return np.sqrt((x / 1.0) ** 2 + (y / 0.94) ** 2) - rh - fluff

    def neck_sdf(X, Y):
        return _ell(X, Y, -0.04, -0.34, 0.37, 0.40)

    # beak: the hinge sits on the right side of the head, opens by `gape`
    bx, by = hx + 0.30, hy - 0.04
    a_up = 0.10 + 0.55 * g
    a_lo = -0.18 - 0.55 * g
    L = 0.30

    def mandible(a, w):
        tip = (bx + math.cos(a) * L, by + math.sin(a) * L)
        p0 = (bx - 0.05, by + w)
        p1 = (bx - 0.05, by - w)
        return lambda X, Y: _tri(X, Y, p0, p1, tip)
    up = mandible(a_up + tilt, 0.10)
    lo = mandible(a_lo + tilt, 0.09)

    def flange(X, Y):                          # fleshy yellow corner of the mouth
        return _ell(X, Y, bx - 0.02, by - 0.01, 0.085, 0.10)

    def mouth(X, Y):                           # red inside when open
        if g < 0.15:
            return np.full(X.shape, 1.0, f32)
        tip_u = (bx + math.cos(a_up + tilt) * L * 0.9, by + math.sin(a_up + tilt) * L * 0.9)
        tip_l = (bx + math.cos(a_lo + tilt) * L * 0.9, by + math.sin(a_lo + tilt) * L * 0.9)
        return _tri(X, Y, (bx, by), tip_u, tip_l)
    ex, ey = _rot(0.10, 0.12, tilt)
    ex, ey = hx + ex, hy + ey

    def eye_sdf(X, Y):
        if blink:
            return _cap(X, Y, ex - 0.07, ey - 0.005, ex + 0.06, ey - 0.02, 0.016)
        return _ell(X, Y, ex, ey, 0.055, 0.062)

    def eye_hi(X, Y):
        if blink:
            return np.full(X.shape, 1.0, f32)
        return _ell(X, Y, ex - 0.018, ey + 0.022, 0.017, 0.017)

    def down_col(X, Y):
        x, y = _rot(X - hx, Y - hy, -tilt)
        top = np.clip((y + 0.05) / 0.45, 0, 1)
        return C_DOWN[None, :] * (1 - top[..., None] * 0.35) + C_DOWN_L[None, :] * (top[..., None] * 0.35)

    parts = [
        ('body', neck_sdf, _const(C_DOWN)),
        ('head', head_sdf, down_col),
        ('beak', lo, _const(C_GAPE)),
        ('mouth', mouth, _const(C_MOUTH)),
        ('beak', up, _const(C_GAPE)),
        ('flange', flange, _const(C_GAPE)),
        ('eye', eye_sdf, _const(C_EYE)),
        ('ring', eye_hi, _const(np.array([0.95, 0.95, 0.92], f32))),
    ]
    tip = (bx + math.cos(a_up + tilt) * L, by + math.sin(a_up + tilt) * L)
    return parts, (0.0, -0.70), (ex, ey), tip


def draw_chick(size_px=60, gape=0.0, tilt=0.0, blink=False, drawing_index=0, facing=1,
               light=(-0.55, 0.75, 0.45), shadow_mult=(1.0, 1.0, 1.0), ss=3):
    """A nestling's head + neck (for the nest on the robot's head).  size_px ~ head diameter.
    gape 0..1 opens the yellow beak (begging), tilt (radians) tips the head, blink closes the eye.
    info['foot'] = bottom of the neck (hide it behind the nest rim), info['beak'] = beak tip."""
    parts, foot, eye, beak = _chick_parts(gape, tilt, blink)
    return _render(parts, foot, eye, beak, size_px, drawing_index, facing, light, shadow_mult, ss, 0.80,
                   flat_extra=('mouth', 'flange'))


def sheet(path):
    from PIL import Image, ImageDraw, ImageFont
    rows = []
    for size in (200, 60):
        tiles = []
        for k, p in enumerate(POSES):
            rgba, info = draw_bird(p, size_px=size, drawing_index=k, facing=1)
            h, w = rgba.shape[:2]
            bg = np.ones((h, w, 3), f32) * hexc('#F3EBDD')
            comp = bg * (1 - rgba[..., 3:4]) + rgba[..., :3] * rgba[..., 3:4]
            fx, fy = info['foot']
            if not p.startswith('flap'):
                comp[int(fy):int(fy) + max(1, size // 90), max(0, int(fx) - size // 3):int(fx) + size // 3] = hexc('#A08466')
            tiles.append(comp)
        rows.append(np.concatenate(tiles, 1))
    Wm = max(r.shape[1] for r in rows)
    rows = [np.pad(r, ((0, 0), (0, Wm - r.shape[1]), (0, 0)), constant_values=0.0) if r.shape[1] < Wm else r
            for r in rows]
    for i, r in enumerate(rows):
        if r.shape[1] < Wm:
            pass
    img = np.concatenate(rows, 0)
    # paper fill for padded area
    pad_mask = (img.sum(-1) == 0)
    img[pad_mask] = hexc('#F3EBDD')
    im = Image.fromarray((np.clip(img, 0, 1) * 255 + 0.5).astype(np.uint8))
    d = ImageDraw.Draw(im)
    try:
        fnt = ImageFont.truetype('/System/Library/Fonts/Helvetica.ttc', 18)
    except Exception:
        fnt = ImageFont.load_default()
    tw = int(math.ceil(2 * 0.95 * 200))
    for i, t in enumerate(POSES):
        d.text((i * tw + 10, 8), t + '  (200 px)', fill=(110, 90, 80), font=fnt)
    d.text((10, rows[0].shape[0] + 4), '60 px', fill=(110, 90, 80), font=fnt)
    im.save(path)
