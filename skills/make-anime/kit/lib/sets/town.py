"""town.py - the hillside sea town, second version (owner: town BG painter).

Sets
----
town2_spring   (S01)  2880x1620 canvas, spring morning, "sea of roofs" seen from the top of a
               stone stairway; push-in with multiplane parallax that ends on the robot's house.
stairs_summer  (S07a) high summer, SIDE view of a long stone stairway descending from the upper
               left to the lower right (zigzag steps, fence, pole, trees), the town, the sea
               and a huge cumulonimbus behind; 3 parallax layers (see build_stairs_summer()).

API
---
build_town2_spring() -> (layers, layout)       paint + save cache/bg/town2_spring/
render_view(layers, layout, t, out_wh=(1920,1080)) -> float32 RGB   S01 camera, t in 0..1
view_params(layout, t) -> (cx, cy, zoom, dolly_m)
build_stairs_summer() -> (layers, layout)      paint + save cache/bg/stairs_summer/
render_view_stairs(layers, layout, t, out_wh=(1920,1080), near_hook=None) -> RGB   S07a pan, t 0..1
stairs_pan(layout, t) -> near-canvas point at the frame centre
near_to_screen(layout, pts, t) -> (N,2)        near-canvas px -> frame px
s7_px(x, y, z) -> near-canvas px of a stair-world point (same projection as the robot camera)
load(name) -> (layers, layout)

How it is painted
-----------------
Big shapes are placed with a pinhole camera (paint.Camera) so roofs, terraces and stairs share
one believable perspective; every face is then *painted* in its own texture space (kawara tile
rolls with lit/shadow lips, ishigaki stones, boards, windows) and warped onto the face, so the
man-made edges stay crisp and anti-aliased while foliage, clouds and ground get broken edges and
gouache dabs.  Light: sun from the upper-left, warm highlights, blue-violet shadows.
"""
from __future__ import annotations

import math
import os
import time

import numpy as np
import cv2

from .. import core, paint, fx

F32 = np.float32
C = core.hex_rgb


def nz(v):
    v = np.asarray(v, np.float64)
    return v / (np.linalg.norm(v) + 1e-12)


# ============================================================ drawing primitives

class Layer:
    """RGB + coverage alpha painted in place (straight alpha)."""

    def __init__(self, H, W):
        self.H, self.W = H, W
        self.rgb = np.zeros((H, W, 3), F32)
        self.a = np.zeros((H, W), F32)

    def rgba(self):
        return np.dstack([self.rgb, self.a]).astype(F32)


def fill(L, poly, col, alpha=1.0, blur=0.0, cover=True):
    poly = np.asarray(poly, np.float64)
    if len(poly) < 3 or not np.all(np.isfinite(poly)):
        return None
    m, bb = paint.poly_mask_local([poly], pad=int(4 + blur * 3), clip_hw=(L.H, L.W))
    if m is None or m.max() <= 0:
        return None
    if blur > 0.3:
        m = cv2.GaussianBlur(m, (0, 0), blur)
    paint.paint_local(L.rgb, m, bb, np.asarray(col, F32), alpha, L.a if cover else None)
    return bb


def shade_poly(L, poly, mul, amount=1.0, blur=0.0):
    """Multiply (darken/tint) inside a polygon - for cast shadows."""
    poly = np.asarray(poly, np.float64)
    if len(poly) < 3 or not np.all(np.isfinite(poly)):
        return
    m, bb = paint.poly_mask_local([poly], pad=int(4 + blur * 3), clip_hw=(L.H, L.W))
    if m is None:
        return
    if blur > 0.3:
        m = cv2.GaussianBlur(m, (0, 0), blur)
    x0, y0, x1, y1 = bb
    k = (m * amount)[..., None]
    L.rgb[y0:y1, x0:x1] *= (1.0 - k + k * np.asarray(mul, F32))


def stroke(L, lines, width, col, alpha=1.0, widths=None, cover=True):
    lines = [np.asarray(p, np.float64) for p in lines if len(p) >= 2]
    if not lines:
        return
    m, bb = paint.line_mask_local(lines, width=width, clip_hw=(L.H, L.W), widths=widths)
    if m is None:
        return
    paint.paint_local(L.rgb, m, bb, np.asarray(col, F32), alpha, L.a if cover else None)


def quad_tex(L, cam, quad3d, tex, clip3d=None, alpha=1.0):
    """Warp texture `tex` onto the 3-D quad (tl, tr, br, bl as seen from outside) and
    composite it through the projected polygon (or the projected clip3d polygon)."""
    q3 = np.asarray(quad3d, np.float64)
    q2, dep = cam.project(q3)
    if dep.min() < 0.05:
        return None
    if clip3d is not None:
        poly, dd = cam.project(np.asarray(clip3d, np.float64))
        if dd.min() < 0.05:
            return None
    else:
        poly = q2
    m, bb = paint.poly_mask_local([poly], pad=3, clip_hw=(L.H, L.W))
    if m is None or m.max() <= 0:
        return None
    x0, y0, x1, y1 = bb
    th, tw = tex.shape[:2]
    src = np.float32([[0, 0], [tw, 0], [tw, th], [0, th]])
    Hm = cv2.getPerspectiveTransform(src, (q2 - [x0, y0]).astype(np.float32))
    wt = cv2.warpPerspective(tex, Hm, (x1 - x0, y1 - y0), flags=cv2.INTER_LINEAR,
                             borderMode=cv2.BORDER_REPLICATE)
    paint.paint_local(L.rgb, m, bb, wt, alpha, L.a)
    return bb


def proj_ppm(cam, q3):
    """Largest projected pixels-per-metre along the quad edges."""
    q3 = np.asarray(q3, np.float64)
    q2, _ = cam.project(q3)
    best = 0.0
    for i in range(len(q3)):
        j = (i + 1) % len(q3)
        dm = np.linalg.norm(q3[j] - q3[i])
        if dm > 1e-6:
            best = max(best, np.linalg.norm(q2[j] - q2[i]) / dm)
    return best


def composite_local(L, rgb, mask, bb):
    """Paste a bbox-local rgb through mask into a Layer (clipped)."""
    x0, y0, x1, y1 = bb
    cx0, cy0, cx1, cy1 = max(0, x0), max(0, y0), min(L.W, x1), min(L.H, y1)
    if cx1 <= cx0 or cy1 <= cy0:
        return
    sm = mask[cy0 - y0:cy1 - y0, cx0 - x0:cx1 - x0]
    sc = rgb[cy0 - y0:cy1 - y0, cx0 - x0:cx1 - x0]
    L.rgb[cy0:cy1, cx0:cx1] += (sc - L.rgb[cy0:cy1, cx0:cx1]) * sm[..., None]
    L.a[cy0:cy1, cx0:cx1] = np.maximum(L.a[cy0:cy1, cx0:cx1], sm)


# ============================================================ light model

class Light:
    """Sun + sky ambient.  `L` points toward the sun (world)."""

    def __init__(self, L, sun="#FFF1C9", shadow=(0.56, 0.61, 0.82), sun_gain=1.0,
                 haze="#E4ECEE", haze_dist=900.0, haze_max=0.88):
        self.L = nz(L)
        self.sun = C(sun)
        self.sh = np.asarray(shadow, F32)
        self.gain = sun_gain
        self.haze = C(haze)
        self.hd = haze_dist
        self.hmax = haze_max

    def ndl(self, n):
        return float(np.dot(nz(n), self.L))

    def col(self, alb, n, dist=0.0, occl=1.0, extra_haze=0.0):
        n = nz(n)
        k = max(0.0, float(np.dot(n, self.L))) * occl
        sky = 0.5 + 0.5 * max(0.0, n[1])
        amb = self.sh * (0.70 + 0.34 * sky)
        c = np.asarray(alb, F32) * (amb + self.sun * F32(0.98 * self.gain * k))
        return self.fog(np.clip(c, 0, 1), dist, extra_haze)

    def hazek(self, dist):
        return float(np.clip(1.0 - math.exp(-max(0.0, dist) / self.hd), 0, self.hmax))

    def fog(self, c, dist, extra=0.0):
        k = min(self.hmax, self.hazek(dist) + extra)
        return (np.asarray(c, F32) + (self.haze - np.asarray(c, F32)) * F32(k)).astype(F32)


# ============================================================ painted textures

def _cells(n_u, n_v, seed, amp, odd=0.02, odd_amp=0.08):
    r = core.rng("cells", seed)
    j = r.normal(0, amp, (n_v + 2, n_u + 2)).astype(F32)
    o = r.uniform(0, 1, (n_v + 2, n_u + 2)) < odd
    j[o] += r.choice([-1.0, 1.0], int(o.sum())) * odd_amp
    return j


def kawara_tex(wm, hm, ppm, base, seed, side=1.0, hi=None, lo=None, eave=True, detail=1.0,
               moss=0.0):
    """Sangawara roof plane.  Texture rows: 0 = ridge ... last = eave; columns along the eave.
    base = lit colour of the plane; hi/lo = lip highlight / overlap shadow colours."""
    tw = int(np.clip(wm * ppm, 4, 2400))
    th = int(np.clip(hm * ppm, 4, 2400))
    ppu, ppv = tw / wm, th / hm
    base = np.asarray(base, F32)
    hi = np.clip(base * 1.32 + 0.05, 0, 1) if hi is None else np.asarray(hi, F32)
    lo = base * 0.62 if lo is None else np.asarray(lo, F32)
    r = core.rng("kawara", seed)
    P, CO = 0.275, 0.235
    off = r.uniform(0, P)
    u = (np.arange(tw, dtype=F32) + 0.5) / ppu
    v = (np.arange(th, dtype=F32) + 0.5) / ppv
    img = np.empty((th, tw, 3), F32)
    img[:] = base
    if tw * th > 100:
        mot = paint.noise((th, tw), max(3.0, 1.4 * ppu), (seed, "mot"), 3)
        stv = paint.streaks((th, tw), max(5.0, 1.6 * ppv), max(1.2, 0.10 * ppu), 90.0, (seed, "st"), 2)
        k = 1.0 + mot * 0.06 + stv / (stv.std() + 1e-6) * 0.010
        img *= k[..., None]
    pitch_px = P * ppu
    if pitch_px >= 3.0 and detail > 0:
        ph = ((u + off) / P) % 1.0
        iu = np.floor((u + off) / P).astype(int)
        vf = (hm - v) / CO                      # courses counted from the eave
        iv = np.floor(vf).astype(int)
        pv = vf % 1.0
        J = _cells(int(iu.max()) + 2, int(iv.max()) + 2, (seed, "j"), 0.022, 0.025, 0.07)
        cell = J[np.clip(iv, 0, J.shape[0] - 1)][:, np.clip(iu, 0, J.shape[1] - 1)]
        prof = np.cos(2 * np.pi * (ph - 0.30))
        slope = -np.sin(2 * np.pi * (ph - 0.30))
        mod = 1.0 + 0.06 * side * slope + 0.025 * prof
        img *= (mod[None, :] * (1.0 + cell))[..., None]
        fade = float(np.clip((pitch_px - 3.0) / 3.0, 0.35, 1.0)) * detail

        def band(center, width_px):
            d = np.abs(((ph - center + 0.5) % 1.0) - 0.5) * pitch_px
            return np.clip(1.0 - (d - width_px * 0.5) / 0.9, 0, 1).astype(F32)
        lw = max(0.75, 0.026 * ppu)
        hl = band(0.30 - side * 0.13, lw) * 0.85 * fade
        dk = band(0.80 + side * 0.15, lw * 1.25) * 0.80 * fade
        img += (hi - img) * hl[None, :, None]
        img += (lo - img) * dk[None, :, None]
        cpx = CO * ppv
        if cpx >= 3.0:
            d_edge = (1.0 - pv) * cpx                       # px below each course edge
            sh = np.clip(1.0 - d_edge / max(0.9, 0.035 * ppv), 0, 1) * 0.45 * fade
            lip = np.clip(1.0 - (pv * cpx) / max(0.7, 0.018 * ppv), 0, 1) * 0.30 * fade
            img += (lo - img) * sh[:, None, None]
            img += (hi - img) * lip[:, None, None]
    if moss > 0 and tw * th > 100:
        mz = paint.noise((th, tw), max(3.0, 0.8 * ppu), (seed, "moss"), 3)
        mm = np.clip((mz * 2.4 - 0.25), 0, 1) * np.clip((v / hm - 0.55) / 0.45, 0, 1)[:, None] * moss
        img += (np.array([0.42, 0.47, 0.34], F32) * base.mean() * 2.0 - img) * (mm * 0.5)[..., None]
    if eave:
        eb = int(max(1, 0.12 * ppv))
        if th > eb + 2:
            e = img[th - eb:]
            e *= 1.10
            if pitch_px >= 3.0:
                ph = ((u + off) / P) % 1.0
                gap = np.abs(((ph - 0.80 + 0.5) % 1.0) - 0.5) < 0.12
                e[:, gap] *= 0.55
            img[th - eb - max(1, int(0.03 * ppv)):th - eb] *= 0.62
    return np.clip(img, 0, 1).astype(F32)


def boards_h(wm, hm, ppm, base, seed, board=0.18, batten=0.9, var=0.05):
    """Old lapped cedar boards (shitami-ita): horizontal laps + vertical battens."""
    tw = int(np.clip(wm * ppm, 4, 2400)); th = int(np.clip(hm * ppm, 4, 2400))
    ppu, ppv = tw / wm, th / hm
    base = np.asarray(base, F32)
    r = core.rng("bh", seed)
    img = np.empty((th, tw, 3), F32); img[:] = base
    if tw * th > 100:
        g = paint.streaks((th, tw), max(8.0, 1.5 * ppu), max(1.0, 0.03 * ppv), 0.0, (seed, "g"), 2)
        img *= (1.0 + g / (g.std() + 1e-6) * 0.035)[..., None]
        bl = paint.noise((th, tw), max(4.0, 0.9 * ppu), (seed, "bl"), 3)
        img *= (1.0 + bl * 0.10)[..., None]
    v = (np.arange(th) + 0.5) / ppv
    bi = np.floor(v / board).astype(int)
    tint = 1.0 + r.normal(0, var, bi.max() + 2)
    img *= tint[bi][:, None, None]
    if board * ppv >= 2.5:
        pv = (v / board) % 1.0
        sh = np.clip(1.0 - pv * board * ppv / max(0.9, 0.03 * ppv), 0, 1) * 0.55
        img *= (1.0 - sh)[:, None, None]
    if batten * ppu >= 5:
        u = (np.arange(tw) + 0.5) / ppu
        pu = ((u + r.uniform(0, batten)) / batten) % 1.0
        bw = 0.05 / batten
        m = (pu < bw).astype(F32)
        img = img * (1 - 0.25 * m[None, :, None]) + base * 0.75 * 0.25 * m[None, :, None]
        e = ((pu >= bw) & (pu < bw + 0.012 / batten)).astype(F32)
        img *= (1.0 - 0.35 * e)[None, :, None]
    return np.clip(img, 0, 1).astype(F32)


def plaster_wall(wm, hm, ppm, base, seed, stain=0.5):
    tw = int(np.clip(wm * ppm, 4, 2400)); th = int(np.clip(hm * ppm, 4, 2400))
    base = np.asarray(base, F32)
    img = np.empty((th, tw, 3), F32); img[:] = base
    if tw * th > 100:
        n1 = paint.noise((th, tw), max(4.0, 1.2 * tw / wm), (seed, 1), 3)
        st = paint.streaks((th, tw), max(6.0, 0.9 * th / hm), max(1.2, 0.08 * tw / wm), 90.0, (seed, 2), 2)
        st = np.clip(st / (st.std() + 1e-6), -1.5, 3.0)
        img *= (1.0 + n1 * 0.05)[..., None]
        top = np.clip(1.0 - np.arange(th, dtype=F32) / max(1, th * 0.6), 0, 1)[:, None]
        img *= (1.0 - np.clip(st, 0, None) * 0.035 * stain * (0.4 + top))[..., None]
    return np.clip(img, 0, 1).astype(F32)


def tin_wall(wm, hm, ppm, base, seed):
    """Corrugated tin siding (vertical ribs), faded paint with rust bleeding."""
    tw = int(np.clip(wm * ppm, 4, 2400)); th = int(np.clip(hm * ppm, 4, 2400))
    ppu = tw / wm
    base = np.asarray(base, F32)
    img = np.empty((th, tw, 3), F32); img[:] = base
    u = (np.arange(tw) + 0.5) / ppu
    if 0.076 * ppu >= 2.2:
        rib = np.cos(2 * np.pi * u / 0.076)
        img *= (1.0 + 0.07 * rib)[None, :, None]
    if tw * th > 100:
        rs = paint.streaks((th, tw), max(6.0, 0.8 * th / hm), max(1.0, 0.05 * ppu), 90.0, (seed, "r"), 2)
        rs = np.clip(rs / (rs.std() + 1e-6) - 0.8, 0, 2.5)
        rust = C("#9A5A3C")
        img += (rust - img) * (rs * 0.18)[..., None]
    return np.clip(img, 0, 1).astype(F32)


def add_window(tex, wm, hm, x0m, y0m, w, h, frame, glass, kind="sash", seed=0, lattice=False):
    """Draw a window/door into a wall texture (metres from the wall's top-left)."""
    th, tw = tex.shape[:2]
    ppu, ppv = tw / wm, th / hm
    xa, xb = int(round(x0m * ppu)), int(round((x0m + w) * ppu))
    ya, yb = int(round(y0m * ppv)), int(round((y0m + h) * ppv))
    xa, ya = max(0, xa), max(0, ya)
    xb, yb = min(tw, xb), min(th, yb)
    if xb - xa < 2 or yb - ya < 2:
        if xb > xa and yb > ya:
            tex[ya:yb, xa:xb] = glass * 0.8 + frame * 0.2
        return
    fw = max(1, int(round(0.045 * ppu)))
    tex[ya:yb, xa:xb] = frame
    gy = np.linspace(0, 1, yb - ya - 2 * fw, dtype=F32)[:, None, None]
    if yb - ya - 2 * fw > 0 and xb - xa - 2 * fw > 0:
        g = np.asarray(glass, F32) * (1.06 - 0.12 * gy)
        tex[ya + fw:yb - fw, xa + fw:xb - fw] = g
    if kind == "sash" and xb - xa > 6:      # two sliding panes: centre stile
        xm = (xa + xb) // 2
        tex[ya:yb, max(xa, xm - fw // 2 - 1):xm + fw // 2 + 1] = frame
    if lattice and xb - xa > 8 and 0.11 * ppu >= 2.5:
        step = max(2, int(round(0.11 * ppu)))
        for xx in range(xa + fw, xb - fw, step):
            tex[ya + fw:yb - fw, xx:xx + max(1, fw // 2)] = np.asarray(frame, F32) * 0.85
    # sill shadow line
    sb = min(th, yb + max(1, int(0.04 * ppv)))
    tex[yb:sb, xa:xb] *= 0.72


def ishigaki_tex(wm, hm, ppm, base, seed, lit=1.0, moss=0.35, tani=True, u0=None, v0=0.0, stone=0.42):
    """Stone retaining wall.  tani=True: tani-zumi (diagonal net of squared stones)."""
    tw = int(np.clip(wm * ppm, 4, 2600)); th = int(np.clip(hm * ppm, 4, 2600))
    ppu, ppv = tw / wm, th / hm
    base = np.asarray(base, F32)
    r = core.rng("ishi", seed)
    yy, xx = np.mgrid[0:th, 0:tw].astype(F32)
    um, vm = xx / ppu, yy / ppv
    S = stone * r.uniform(0.9, 1.1)
    cont = u0 is not None
    if cont:
        um = um + F32(u0); vm = vm + F32(v0)
        S = stone
    if tani:
        a = (um + vm) / S
        b = (um - vm) / S
    else:
        a = um / (S * 1.3)
        b = vm / (S * 0.75)
    if cont:
        jit = (0.10 * np.sin(um * 2.3 + vm * 1.1) + 0.08 * np.sin(um * 6.1 - vm * 3.7 + 1.3)).astype(F32)
        if tw * th > 64:
            jit = jit + paint.noise((th, tw), max(3.0, 0.35 * ppu), (seed, "cj", round(float(u0), 2)), 2) * 0.28
    else:
        jit = paint.noise((th, tw), max(3.0, 0.6 * ppu), (seed, "jit"), 2) * 0.35 if tw * th > 64 else 0.0
    a = a + jit
    b = b - jit * 0.7
    ia, ib = np.floor(a), np.floor(b)
    if not tani:
        a = a + (ib % 2) * 0.5
        ia = np.floor(a)
    fa, fb = a - ia, b - ib
    edge = np.minimum(np.minimum(fa, 1 - fa), np.minimum(fb, 1 - fb))
    key = (ia * 73856093.0 + ib * 19349663.0) % 1000.0
    tone = 1.0 + ((key * 0.6180339) % 1.0 - 0.5) * 0.22
    warm = ((key * 0.414) % 1.0 - 0.5) * 0.06
    img = base * tone[..., None] + warm[..., None] * np.array([1.0, 0.5, -0.6], F32)
    # each stone: lit upper-left bevel, darker lower-right, dark joints
    bev = np.clip((fa - fb) * 0.5 + 0.5, 0, 1) if tani else np.clip(1 - fb, 0, 1)
    img *= (0.92 + 0.16 * bev * lit)[..., None]
    jw = max(0.06, 1.1 / max(1.0, S * ppu))
    joint = np.clip(1.0 - edge / jw, 0, 1)
    img *= (1.0 - 0.58 * joint)[..., None]
    if moss > 0 and tw * th > 64:
        mz = paint.noise((th, tw), max(3.0, 0.9 * ppu), (seed, "mz"), 3)
        low = np.clip(((vm - (v0 if cont else 0.0)) / hm - 0.35) / 0.65, 0, 1)
        mm = np.clip(mz * 2.2 + 0.1, 0, 1) * (joint * 0.7 + 0.3) * (0.35 + 0.65 * low) * moss
        mossc = np.array([0.36, 0.44, 0.27], F32) * (0.75 + 0.5 * lit)
        img += (mossc - img) * mm[..., None]
        stn = paint.streaks((th, tw), max(6.0, 0.7 * ppv), max(1.0, 0.06 * ppu), 90.0, (seed, "stn"), 2)
        stn = np.clip(stn / (stn.std() + 1e-6) - 0.6, 0, 2)
        img *= (1.0 - stn * 0.05)[..., None]
    return np.clip(img, 0, 1).astype(F32)


# ============================================================ foliage

PAL_CHERRY = [C("#B0778F"), C("#DE95AB"), C("#F2C2CD"), C("#FCE6EA")]
PAL_CHERRY_SH = [C("#9C7090"), C("#C890AA"), C("#E8B6C6"), C("#F7DCE3")]
PAL_SPRING = [C("#3F5E46"), C("#5D8150"), C("#86A95E"), C("#BBD283")]
PAL_EVER = [C("#25403A"), C("#365A47"), C("#557B4F"), C("#86A566")]
PAL_DARK = [C("#1F3534"), C("#2E4C42"), C("#46694C"), C("#6F9160")]
PAL_PINE = [C("#1E3433"), C("#2C4A40"), C("#43664A"), C("#6A8A5C")]


def tree_clump(L, x, y, rad, pal, seed, light=(-0.65, -0.62, 0.45), haze=None, haze_k=0.0,
               dabs=True, n=None, flat=0.28, squash=0.85, rough=None):
    """Painted tree crown centred at (x, y) (px).  Returns bbox."""
    if rad < 1.2:
        return None
    pal = [np.asarray(c, F32) for c in pal]
    if haze is not None and haze_k > 0:
        pal = [c + (np.asarray(haze, F32) - c) * F32(haze_k) for c in pal]
    n = n or int(np.clip(rad * 0.7, 8, 70))
    bl = paint.crown_blobs(x, y, rad * 1.08, rad * squash, seed, n=n, rmin=0.15, rmax=0.36,
                           flat_bottom=flat)
    ro = rough if rough is not None else max(0.8, rad * 0.045)
    rgb, mk, tone, bb = paint.clump_local(bl, pal, (seed, "cl"), light=light, tone_noise=0.07,
                                          edge_rough=ro, edge_scale=max(3.0, rad * 0.11))
    if dabs and rad > 9:
        lay = rgb.copy()
        dab = paint.Brush(max(4.0, rad * 0.20), max(2.5, rad * 0.12), seed=("dab", int(rad // 5) % 7),
                          dry=0.3, taper=0.3)
        paint.brush_pass(lay, rgb, (mk > 0.3).astype(F32), dab, (seed, "dp"), density=1.15,
                         angle=-0.8, angle_jitter=0.9, val_jitter=0.045, temp_jitter=0.02,
                         opacity=(0.75, 1.0))
        rgb = lay
    composite_local(L, rgb, mk, bb)
    return bb


def cherry_tree(L, x, y, rad, seed, light=(-0.65, -0.62, 0.45), haze=None, haze_k=0.0,
                trunk_h=None, trunk_col="#4A3A3E"):
    """Cherry in full bloom: dark trunk + a few branches, airy pink puffs over them."""
    r = core.rng("cherry", seed)
    th_ = trunk_h if trunk_h is not None else rad * 0.9
    tc = C(trunk_col)
    if haze is not None:
        tc = tc + (np.asarray(haze, F32) - tc) * F32(haze_k)
    if rad > 6:
        base = np.array([x + r.uniform(-0.1, 0.1) * rad, y + th_])
        lines, wid = [], []
        for k in range(int(np.clip(rad / 12, 2, 6))):
            ang = -math.pi / 2 + r.uniform(-0.9, 0.9)
            ln = rad * r.uniform(0.5, 0.95)
            mid = base + np.array([math.cos(ang) * ln * 0.45, -th_ * 0.55])
            tip = mid + np.array([math.cos(ang) * ln * 0.6, math.sin(ang) * ln * 0.45])
            lines.append(paint.wobble(np.array([base, mid, tip]), rad * 0.02, max(8, rad * 0.3), (seed, "br", k)))
            wid.append(np.linspace(max(1.2, rad * 0.10), max(0.7, rad * 0.025), len(lines[-1])))
        stroke(L, lines, 1.0, tc, 1.0, widths=wid)
    puffs = int(np.clip(rad / 14, 3, 9))
    for k in range(puffs):
        a = r.uniform(0, 2 * np.pi)
        d = r.uniform(0.15, 0.55) * rad
        px_, py_ = x + math.cos(a) * d * 1.15, y + math.sin(a) * d * 0.7 - rad * 0.05
        pr = rad * r.uniform(0.42, 0.62)
        tree_clump(L, px_, py_, pr, PAL_CHERRY, (seed, "p", k), light=light, haze=haze, haze_k=haze_k,
                   n=int(np.clip(pr * 0.8, 8, 50)), flat=0.15, squash=0.8)
    # loose blossom flecks on the rim (lit side brighter)
    if rad > 14:
        nfl = int(rad * 0.6)
        fx_ = x + r.normal(0, rad * 0.62, nfl)
        fy_ = y + r.normal(0, rad * 0.42, nfl) - rad * 0.05
        for i in range(nfl):
            s = r.uniform(0.7, 1.3) * max(1.0, rad / 60)
            col = PAL_CHERRY[3] if fx_[i] < x else PAL_CHERRY[2]
            if haze is not None:
                col = col + (np.asarray(haze, F32) - col) * F32(haze_k)
            pts = np.array([[fx_[i] - s, fy_[i]], [fx_[i], fy_[i] - s * 0.8], [fx_[i] + s, fy_[i]],
                            [fx_[i], fy_[i] + s * 0.8]])
            fill(L, pts, col, 0.9)


def pine_tree(L, x, y, rad, seed, light=(-0.65, -0.62, 0.45), haze=None, haze_k=0.0):
    """Japanese black pine: crooked trunk + flat layered pads."""
    r = core.rng("pine", seed)
    tc = C("#4B3B35")
    if haze is not None:
        tc = tc + (np.asarray(haze, F32) - tc) * F32(haze_k)
    trunk = paint.wobble(np.array([[x, y + rad * 1.1], [x - rad * 0.25, y + rad * 0.4],
                                   [x + rad * 0.15, y - rad * 0.2], [x + rad * 0.35, y - rad * 0.6]]),
                         rad * 0.04, max(8, rad * 0.3), (seed, "t"))
    stroke(L, [trunk], 1.0, tc, 1.0, widths=[np.linspace(max(1.5, rad * 0.16), max(0.8, rad * 0.06), len(trunk))])
    for k in range(int(np.clip(rad / 10, 3, 7))):
        t = k / max(1, int(np.clip(rad / 10, 3, 7)) - 1)
        px_ = x + r.uniform(-0.7, 0.7) * rad
        py_ = y + rad * (0.5 - t * 1.1)
        pr = rad * r.uniform(0.32, 0.5) * (1.1 - 0.4 * t)
        tree_clump(L, px_, py_, pr, PAL_PINE, (seed, "pad", k), light=light, haze=haze, haze_k=haze_k,
                   flat=0.45, squash=0.45, n=int(np.clip(pr * 0.7, 7, 40)))


# ============================================================ sky and clouds

def cumulus(sky, cx, cy, w, h, seed, pal, light=(-0.72, -0.62, 0.42), haze=None, haze_k=0.0,
            soft=2.2, base_soft=0.5, lobes=None):
    """Anime cumulus: a few big lobes on a flat base, lit tops, lavender undersides,
    soft-but-defined scalloped edges, gentle brush texture.  Paints into `sky` in place."""
    Hh, Ww = sky.shape[:2]
    r = core.rng("cumulus", seed)
    pad = int(0.18 * w) + 40
    x0, y0 = int(cx - w / 2 - pad), int(cy - h * 1.15 - pad)
    x1, y1 = int(cx + w / 2 + pad), int(cy + h * 0.30 + pad)
    bh, bw = y1 - y0, x1 - x0
    if lobes is None:
        lobes = []
        nb = int(r.integers(5, 8))
        for i in range(nb):
            t = (i + 0.5) / nb
            env = math.sin(math.pi * min(1.0, max(0.0, t * 1.08 - 0.04))) ** 0.8
            rr = (0.32 + 0.55 * env) * h * r.uniform(0.85, 1.15)
            lx = cx - w * 0.5 + t * w + r.uniform(-0.03, 0.03) * w
            ly = cy - rr * 0.55 - env * h * 0.25 * r.uniform(0.6, 1.2)
            lobes.append((lx, ly, rr))
        for i in range(int(r.integers(5, 10))):
            j = int(r.integers(0, nb))
            lx, ly, rr = lobes[j]
            a = r.uniform(-2.6, -0.5)
            rs = rr * r.uniform(0.32, 0.55)
            lobes.append((lx + math.cos(a) * rr * 0.78, ly + math.sin(a) * rr * 0.78, rs))
    yy, xx = np.mgrid[y0:y1, x0:x1].astype(F32)
    hgt = np.full((bh, bw), -1.0, F32)
    for (lx, ly, rr) in lobes:
        d2 = (xx - lx) ** 2 + (yy - ly) ** 2
        cap = np.sqrt(np.maximum(rr * rr - d2, 0)) + rr * 0.15
        hgt = np.where(d2 < rr * rr, np.maximum(hgt, cap), hgt)
    inside = (hgt > 0).astype(F32)
    # flat base with a little wobble
    wob = paint.noise((1, bw), w * 0.08, (seed, "base"), 3)[0] * h * 0.10
    base_y = cy + wob[None, :]
    below = np.clip((yy - base_y) / max(2.0, h * 0.05), 0, 1)
    inside *= (1.0 - below)
    m = cv2.GaussianBlur(inside, (0, 0), soft)
    hz = cv2.GaussianBlur(np.where(hgt > 0, hgt, 0), (0, 0), max(2.0, h * 0.04))
    gy, gx = np.gradient(hz)
    Lv = np.asarray(light, F32); Lv = Lv / np.linalg.norm(Lv)
    lam = np.clip((-gx * Lv[0] - gy * Lv[1] + Lv[2]) / np.sqrt(gx * gx + gy * gy + 1.0), 0, 1)
    v = (yy - (cy - h)) / max(1.0, h)                      # 0 top .. 1 base
    tone = np.clip(lam * 0.95 + 0.18 - np.clip(v - 0.35, 0, 1) * 0.55, 0, 1)
    tn = paint.noise((bh, bw), max(6.0, h * 0.12), (seed, "tn"), 3)
    rgb = paint.ramp(tone, (0.34, 0.55, 0.78), pal, soft=0.09, noise_field=tn, noise_amt=0.35)
    # brush texture: short strokes along the lobe contours
    ang = np.arctan2(gy, gx) + np.pi / 2
    lay = rgb.copy()
    br = paint.Brush(max(10.0, h * 0.16), max(4.0, h * 0.045), seed=("cub", seed), dry=0.55, taper=0.5)
    paint.brush_pass(lay, rgb, (m > 0.5).astype(F32), br, ("cubp", seed), density=0.9, angle=ang,
                     angle_jitter=0.25, val_jitter=0.018, temp_jitter=0.01, opacity=(0.35, 0.7),
                     sample_blur=1.5)
    rgb = lay
    if haze is not None and haze_k > 0:
        rgb = rgb + (np.asarray(haze, F32) - rgb) * F32(haze_k)
    # soft base: fade the bottom edge
    fadeb = np.clip((yy - (base_y - h * 0.22)) / max(1.0, h * 0.25), 0, 1) * base_soft
    m = m * (1.0 - fadeb)
    cx0, cy0, cx1, cy1 = max(0, x0), max(0, y0), min(Ww, x1), min(Hh, y1)
    if cx1 <= cx0 or cy1 <= cy0:
        return
    sl = (slice(cy0 - y0, cy1 - y0), slice(cx0 - x0, cx1 - x0))
    sky[cy0:cy1, cx0:cx1] += (rgb[sl] - sky[cy0:cy1, cx0:cx1]) * m[sl][..., None]


def sky_base(hw, horizon, top, bottom, seed, glow=None):
    Hh, Ww = hw
    yy = np.arange(Hh, dtype=F32)[:, None] * np.ones((1, Ww), F32)
    t = np.clip(yy / max(1.0, horizon), 0, 1)
    sky = paint.mix(np.broadcast_to(C(top), (Hh, Ww, 3)).copy(), C(bottom), t ** 1.35)
    if glow is not None:
        gx, gy, gr, gc, ga = glow
        xx = np.arange(Ww, dtype=F32)[None, :]
        g = np.exp(-(((xx - gx) / gr) ** 2 + ((yy - gy) / (gr * 0.8)) ** 2))
        sky += (C(gc) - sky) * (g * ga)[..., None]
    var = paint.noise(hw, 380, (seed, "skyvar"), 2)
    var /= var.std() + 1e-6
    b1 = paint.Brush(170, 10, seed=(seed, "skyb1"), dry=0.6, taper=0.45)
    paint.brush_pass(sky, sky.copy(), np.ones(hw, F32), b1, (seed, "sky1"), density=1.0, angle=0.0,
                     angle_jitter=0.03, val_jitter=0.008, temp_jitter=0.006, sat_jitter=0.015,
                     opacity=(0.3, 0.6), var_field=var, var_amount=0.006, sample_blur=3)
    return np.clip(sky, 0, 1)


# ============================================================ town2_spring (S01)

CW, CH = 2880, 1620
HOR = 560.0
FOC = 1900.0
SEA_Y = -59.5
S01_L = Light((-0.70, 0.60, 0.20), sun="#FFF1C9", shadow=(0.55, 0.61, 0.84), haze="#E2EBEE",
              haze_dist=850.0)
LIGHT2D = (-0.70, -0.62, 0.42)          # for heightfield shading (image coords)
ROBOT_HOUSE = dict(X=19.5, Z=68.0, w=8.6, d=6.2, yaw_deg=90.0 + 6.0)


def s01_cam():
    return paint.Camera((0, 0, 0), 0.0, 0.0, FOC, CW / 2, HOR)


_PZ = np.array([0, 10, 25, 40, 56, 70, 90, 110, 140, 170, 205, 260, 330, 420, 520, 620, 700, 900],
               np.float64)
_PY = np.array([-2, -6, -14, -22, -27, -28.5, -30.5, -32.8, -35.4, -38.2, -42, -45.0, -48.2, -51.2,
                -54.0, -56.4, -58.0, -59.5])


def terrain_y(X, Z):
    X = np.asarray(X, np.float64); Z = np.asarray(Z, np.float64)
    base = np.interp(np.clip(Z, 0, 900), _PZ, _PY)
    # the bowl: land rises toward the right-hand hill and a little toward the left spur
    rx = X - (0.30 * Z + 8.0)
    right = 0.16 * np.maximum(rx, 0) * np.exp(-np.maximum(Z - 120, 0) / 260.0)
    lx = -X - (0.42 * Z + 12.0)
    left = 0.10 * np.maximum(lx, 0) * np.exp(-np.maximum(Z - 150, 0) / 300.0)
    wav = 0.6 * np.sin(X / 17.0 + Z / 31.0) * np.exp(-Z / 400.0)
    return base + right + left + wav


def spring_clouds(sky):
    """Soft, flat spring cumulus: long low banks of small bubbles (lib/sets/summer.py sphere
    painter, imported read-only) lit from the upper left, lavender-grey undersides, soft broken
    edges, a little warmth on the lit tops; the farther banks sink into the horizon haze."""
    from . import summer as SU
    light = (-0.62, -0.58, 0.52)                       # image space: from the upper left
    pal = [C("#A7ADC6"), C("#C3C3D4"), C("#E9E6E4"), C("#FFF7EA")]
    pal_far = [C("#BAC1D3"), C("#CDD1DD"), C("#E8EAEA"), C("#F8F6EF")]
    hz = C("#E6EEEF")
    banks = [   # (seed, [(x, base, top, wb, wt, n, lean)...], palette, haze_from_offset, brush)
        ("bankA", [(1460, 395, 300, 170, 120, 5, 10), (1720, 392, 262, 230, 150, 6, -15), (2010, 398, 250, 250, 170, 6, 20),
                   (2300, 392, 278, 210, 140, 6, -10), (2560, 396, 300, 170, 110, 5, 0), (2780, 400, 330, 130, 90, 4, 0)],
         pal, 70, (26, 9)),
        ("bankB", [(330, 300, 228, 150, 100, 5, 10), (560, 296, 200, 190, 130, 5, -10), (820, 300, 222, 170, 110, 5, 15),
                   (1040, 304, 252, 120, 80, 4, 0)], pal, 55, (22, 8)),
        ("bankC", [(1030, 492, 462, 120, 80, 3, 0), (1230, 490, 455, 150, 90, 4, 0), (1450, 494, 466, 120, 70, 3, 0)],
         pal_far, 25, (16, 6)),
    ]
    for seed, towers, pl, hzo, brush in banks:
        tw = [dict(x=x, base=b, top=t, wb=wb, wt=wt, n=n, lean=ln) for (x, b, t, wb, wt, n, ln) in towers]
        S = SU.cumulus_spheres(("spring", seed), tw, kids=((0.44, 0.30, 4),), under=0.10)
        S[:, 1] = S[:, 1] + (S[:, 1] - np.mean([t[1] for t in towers])) * -0.38      # flatten vertically
        top_y = min(t[2] for t in towers); base_y = max(t[1] for t in towers)
        rgb, a, (x0, y0) = SU.paint_cumulus(S, ("springp", seed), light, pl, top_y=top_y, base_y=base_y,
                                            haze_rgb=hz, haze_from=base_y - hzo, brush=brush, edge_soft=3.4)
        # soft broken edges: erode the alpha with a gentle dry-brush break-up on the shadow side
        bn = paint.noise(a.shape, 9.0, ("cbrk", seed), 3)
        a = a * np.clip(1.0 - np.clip(-bn * 2.2, 0, 1) * (a < 0.98) * 0.6, 0, 1)
        SU._paste(sky, rgb, a * 0.97, x0, y0)
    return sky


def raycast_depth(cam, hw, terrain, step=3, zmax=1200.0, nst=420):
    Hh, Ww = hw
    ys = np.arange(0, Hh, step, dtype=np.float64) + step / 2
    xs = np.arange(0, Ww, step, dtype=np.float64) + step / 2
    dx = (xs - cam.cx) / cam.f
    dy = -(ys - cam.cy) / cam.f
    DX, DY = np.meshgrid(dx, dy)
    hit = np.full(DX.shape, np.inf)
    for z in np.geomspace(1.0, zmax, nst):
        below = (DY * z) <= terrain(DX * z, z)
        new = below & ~np.isfinite(hit)
        hit[new] = z
    small = np.where(np.isfinite(hit), hit, zmax * 2).astype(F32)
    return cv2.resize(small, (Ww, Hh), interpolation=cv2.INTER_LINEAR)


# --------------------------------------------------------------- the houses

ROOFS = {
    "blue": "#46536A", "blue2": "#525F76", "navy": "#3E4A60", "silver": "#757B86",
    "rust": "#9E5A45", "terra": "#A5604A", "tin_red": "#8E4A40", "tin_teal": "#4F7479",
}
WALLS = {
    "yakisugi": "#3E3330", "cedar": "#6A5040", "plaster": "#D9CDBA", "mortar": "#ADA493",
    "tin_blue": "#7F98A6", "tin_cream": "#CFC5AE",
}


class HouseSpec(dict):
    pass


def house_world(h):
    X, Y0, Z, yaw = h["X"], h["Y"], h["Z"], math.radians(h["yaw_deg"])
    c, s = math.cos(yaw), math.sin(yaw)

    def P(x, y, z):
        return np.array([X + x * c + z * s, Y0 + y, Z - x * s + z * c])

    def N(nx_, ny_, nz_):
        return np.array([nx_ * c + nz_ * s, ny_, -nx_ * s + nz_ * c])
    return P, N


def _visible(cam, center, n):
    return float(np.dot(n, cam.pos - center)) > 1e-6


def wall_texture(h, wm, hm, ppm, alb_lit, seed, windows=True, eave_band=0.7, floors=1, kind=None,
                 door=None):
    kind = kind or h["wall"]
    if kind in ("yakisugi", "cedar"):
        tex = boards_h(wm, hm, ppm, alb_lit, seed)
        if h.get("plaster_top") and hm > 2.0:
            pt = plaster_wall(wm, hm, ppm, alb_lit * 0 + h["_plaster_col"], (seed, "pt"))
            cut = int(pt.shape[0] * 0.32)
            tex[:cut] = pt[:cut]
            tex[cut:cut + max(1, int(0.05 * ppm))] *= 0.7
    elif kind.startswith("tin"):
        tex = tin_wall(wm, hm, ppm, alb_lit, seed)
    else:
        tex = plaster_wall(wm, hm, ppm, alb_lit, seed)
    th, tw = tex.shape[:2]
    r = core.rng("win", seed)
    if windows and tw >= 6 and th >= 6:
        frame = np.asarray(h["_frame_col"], F32)
        for fl in range(floors):
            ytop = 0.55 + fl * 2.8 if floors > 1 else 0.6
            if floors > 1:
                ytop = (hm - 2.8 * (floors - fl)) + 0.7
            n = max(1, int(wm // 2.3))
            for k in range(n):
                if r.uniform() < 0.28:
                    continue
                ww = r.uniform(0.75, 1.6)
                x0 = (k + 0.5) * wm / n - ww / 2 + r.uniform(-0.2, 0.2)
                hh_ = r.uniform(0.85, 1.15)
                glass = h["_glass_cols"][int(r.integers(0, len(h["_glass_cols"])))]
                add_window(tex, wm, hm, x0, ytop, ww, hh_, frame, glass, seed=(seed, fl, k),
                           lattice=r.uniform() < 0.25)
    if door is not None:
        x0, w_, h_, col = door
        add_window(tex, wm, hm, x0, hm - h_, w_, h_, np.asarray(h["_frame_col"], F32) * 0.8, col,
                   kind="sash")
    # eave shadow band (cool, darker) at the top
    if eave_band > 0:
        eb = int(min(th, eave_band / hm * th))
        if eb > 0:
            g = np.linspace(1.0, 0.0, eb, dtype=F32) ** 0.6
            tex[:eb] *= (1.0 - 0.42 * g)[:, None, None] * np.array([0.98, 0.98, 1.04], F32)
    return tex


def draw_ridge(L, cam, p0, p1, width_m, col, light, dist, hi=True, end_caps=True):
    q, d = cam.project(np.array([p0, p1]))
    if d.min() < 0.1:
        return
    ppm = cam.f / max(1.0, float(d.mean()))
    wpx = max(1.0, width_m * ppm)
    col = np.asarray(col, F32)
    stroke(L, [q], wpx, col * 0.78, 1.0)
    if wpx > 2.5:
        off = np.array([0, -wpx * 0.22])
        stroke(L, [q + off], max(0.8, wpx * 0.35), np.clip(col * 1.35 + 0.04, 0, 1), 0.9)
        stroke(L, [q + np.array([0, wpx * 0.38])], max(0.7, wpx * 0.18), col * 0.5, 0.8)
    if end_caps and wpx > 3.0:
        for p in (q[0], q[1]):
            cap = np.array([[p[0] - wpx * 0.55, p[1] + wpx * 0.4], [p[0] - wpx * 0.45, p[1] - wpx * 0.75],
                            [p[0] + wpx * 0.45, p[1] - wpx * 0.75], [p[0] + wpx * 0.55, p[1] + wpx * 0.4]])
            fill(L, cap, col * 0.72)
            fill(L, cap[1:3].tolist() + [[p[0], p[1] - wpx * 0.2]], np.clip(col * 1.25, 0, 1), 0.8)


def house_shadow(L, cam, h, light, ground_y, amount=0.55, blur=None):
    """Cast shadow of the house volume on the ground plane y = ground_y (world)."""
    P, _ = house_world(h)
    w, d, hw_ = h["w"], h["d"], h["hw"]
    pts = []
    yr = hw_ + (d / 2 + 0.6) * h["pitch"]
    for x in (-w / 2 - 0.6, w / 2 + 0.6):
        for z in (-d / 2 - 0.6, d / 2 + 0.6):
            pts.append(P(x, 0, z))
            pts.append(P(x, hw_, z))
        pts.append(P(x * 0.9, yr, 0))
    pts = np.array(pts)
    Lv = light.L
    t = (pts[:, 1] - ground_y) / max(1e-3, Lv[1])
    sp = pts - Lv[None, :] * t[:, None]
    sp[:, 1] = ground_y
    allp = np.vstack([pts[pts[:, 1] <= ground_y + 0.05], sp])
    q, dd = cam.project(allp)
    if dd.min() < 0.5:
        return
    hull = cv2.convexHull(q.astype(np.float32)).reshape(-1, 2)
    ppm = cam.f / float(dd.mean())
    shade_poly(L, hull, np.array([0.52, 0.56, 0.80], F32), amount, blur if blur is not None else max(0.8, ppm * 0.25))


def draw_house(L, cam, h, light, detail=1.0):
    """A small old Japanese house: walls (boards/plaster/tin, windows, eave shadow), a gable or
    hip kawara roof with tile rolls, fascia, ridge with end tiles; optional lean-to."""
    P, N = house_world(h)
    w, d, hw_, pitch = h["w"], h["d"], h["hw"], h["pitch"]
    ov, og = h.get("ov", 0.6), h.get("og", 0.45)
    dist = float(np.linalg.norm(P(0, 0, 0) - cam.pos))
    seed = h["seed"]
    roof_alb = C(ROOFS[h["roof"]]) * F32(h.get("roof_k", 1.0))
    wall_alb = C(WALLS[h["wall"]]) * F32(h.get("wall_k", 1.0))
    h.setdefault("_plaster_col", light.col(C("#E3D8C6"), (0, 0, 1), 0))
    h.setdefault("_frame_col", C("#CFC9BD") if h["wall"] not in ("plaster",) else C("#6E5646"))
    floors = 2 if hw_ > 4.2 else 1
    ppm_cap = 150.0 * detail + 12.0

    def wall_face(x0_, x1_, z0_, z1_, y0_, y1_, nrm_local, door=None, eave_band=0.7, kind=None):
        quad = None
        nx_, ny_, nz_ = nrm_local
        if nz_ < 0:
            quad = [P(x0_, y1_, z0_), P(x1_, y1_, z0_), P(x1_, y0_, z0_), P(x0_, y0_, z0_)]
        elif nz_ > 0:
            quad = [P(x1_, y1_, z1_), P(x0_, y1_, z1_), P(x0_, y0_, z1_), P(x1_, y0_, z1_)]
        elif nx_ > 0:
            quad = [P(x1_, y1_, z0_), P(x1_, y1_, z1_), P(x1_, y0_, z1_), P(x1_, y0_, z0_)]
        else:
            quad = [P(x0_, y1_, z1_), P(x0_, y1_, z0_), P(x0_, y0_, z0_), P(x0_, y0_, z1_)]
        quad = np.array(quad)
        n = N(*nrm_local)
        if not _visible(cam, quad.mean(0), n):
            return
        wm = float(np.linalg.norm(quad[1] - quad[0])); hm = float(np.linalg.norm(quad[3] - quad[0]))
        ppm = min(ppm_cap, proj_ppm(cam, quad) * 1.3)
        if ppm * min(wm, hm) < 1.5:
            fill(L, cam.project(quad)[0], light.col(wall_alb, n, dist))
            return
        alb_l = light.col(wall_alb, n, dist)
        tex = wall_texture(h, wm, hm, ppm, alb_l, (seed, tuple(nrm_local), round(y0_, 1)),
                           windows=detail > 0.2, floors=floors if y1_ - y0_ > 4 else 1,
                           door=door, eave_band=eave_band, kind=kind)
        quad_tex(L, cam, quad, tex)

    def gable_tri(xs, z0_, z1_, y0_, ytop):
        n = N(1 if xs > 0 else -1, 0, 0)
        tri = np.array([P(xs, y0_, z0_), P(xs, y0_, z1_), P(xs, ytop, 0.5 * (z0_ + z1_))])
        if not _visible(cam, tri.mean(0), n):
            return
        if xs > 0:
            quad = np.array([P(xs, ytop, z0_), P(xs, ytop, z1_), P(xs, y0_, z1_), P(xs, y0_, z0_)])
        else:
            quad = np.array([P(xs, ytop, z1_), P(xs, ytop, z0_), P(xs, y0_, z0_), P(xs, y0_, z1_)])
        wm = float(np.linalg.norm(quad[1] - quad[0])); hm = float(np.linalg.norm(quad[3] - quad[0]))
        ppm = min(ppm_cap, proj_ppm(cam, quad) * 1.3)
        col = light.col(C("#E2D7C4") if h.get("gable_plaster", True) else wall_alb, n, dist)
        if ppm * min(wm, hm) < 2:
            fill(L, cam.project(tri)[0], col)
            return
        tex = plaster_wall(wm, hm, ppm, col, (seed, "gab", xs)) if h.get("gable_plaster", True) \
            else boards_h(wm, hm, ppm, col, (seed, "gab", xs))
        quad_tex(L, cam, quad, tex, clip3d=tri)

    def roof_plane(quad, clip, n, side, key):
        if not _visible(cam, np.asarray(quad).mean(0), n):
            return False
        quad = np.asarray(quad)
        wm = float(np.linalg.norm(quad[1] - quad[0])); hm = float(np.linalg.norm(quad[3] - quad[0]))
        k = light.ndl(n)
        base = light.col(roof_alb, n, dist)
        # glazed tiles pick up the sky on the planes facing up and away from the sun
        skyc = light.fog(C("#B9CCE0"), dist)
        base = base + (skyc - base) * F32(0.10 + 0.10 * max(0.0, n[1]))
        hi = np.clip(base * (1.25 + 0.25 * max(k, 0)) + F32(0.05) * light.sun, 0, 1)
        lo = base * 0.60 * np.array([0.95, 0.97, 1.06], F32)
        ppm = min(ppm_cap, proj_ppm(cam, quad) * 1.3)
        q2 = cam.project(quad)[0]
        if ppm * min(wm, hm) < 2.5:
            fill(L, cam.project(clip if clip is not None else quad)[0], base)
            return True
        side_sign = 1.0 if float(np.dot(N(1, 0, 0) if key in ("f", "b") else N(0, 0, 1), light.L)) > 0 else -1.0
        if key == "b":
            side_sign = -side_sign
        tex = kawara_tex(wm, hm, ppm, base, (seed, key), side=side_sign, hi=hi, lo=lo,
                         detail=detail, moss=h.get("moss", 0.25))
        quad_tex(L, cam, quad, tex, clip3d=clip)
        return True

    # ---------------- lean-to (front, ground floor) for two-storey houses
    lean = h.get("lean")
    if lean:
        de = lean
        h1 = 2.7
        xa, xb = -w / 2 + 0.3, w / 2 - 0.3
        for nl in ((0, 0, -1), (-1, 0, 0), (1, 0, 0)):
            wall_face(xa, xb, -d / 2 - de, -d / 2, 0.0, h1, nl, eave_band=0.5)
        ly1, ly0 = h1 + 0.45, h1 - 0.55 * pitch
        q = [P(xa - 0.35, ly1, -d / 2), P(xb + 0.35, ly1, -d / 2), P(xb + 0.35, ly0, -d / 2 - de - 0.5),
             P(xa - 0.35, ly0, -d / 2 - de - 0.5)]
        n = nz(N(0, de + 0.5, -(ly1 - ly0)))
        roof_plane(q, None, n, 1, "lean")
        draw_ridge(L, cam, P(xa - 0.35, ly1, -d / 2 + 0.05), P(xb + 0.35, ly1, -d / 2 + 0.05), 0.16,
                   light.col(roof_alb, (0, 1, 0), dist), light, dist, end_caps=False)
    # ---------------- walls
    for nl in ((0, 0, -1), (0, 0, 1), (-1, 0, 0), (1, 0, 0)):
        door = None
        if h.get("door") and nl == tuple(h["door"][0]):
            door = h["door"][1]
        wall_face(-w / 2, w / 2, -d / 2, d / 2, 0.0, hw_, nl, door=door)
    yr = hw_ + (d / 2) * pitch
    ye = hw_ - ov * pitch
    yr_r = yr + 0.0
    planes = []
    if h["type"] == "gable":
        gable_tri(w / 2, -d / 2, d / 2, hw_, yr)
        gable_tri(-w / 2, -d / 2, d / 2, hw_, yr)
        qf = [P(-w / 2 - og, yr_r, 0), P(w / 2 + og, yr_r, 0), P(w / 2 + og, ye, -d / 2 - ov), P(-w / 2 - og, ye, -d / 2 - ov)]
        qb = [P(w / 2 + og, yr_r, 0), P(-w / 2 - og, yr_r, 0), P(-w / 2 - og, ye, d / 2 + ov), P(w / 2 + og, ye, d / 2 + ov)]
        nf = nz(N(0, d / 2 + ov, -(yr_r - ye))); nb = nz(N(0, d / 2 + ov, (yr_r - ye)))
        planes = [(qb, None, nb, "b"), (qf, None, nf, "f")]
    else:
        a = max(0.3, (w - d) / 2)
        ex, ez = w / 2 + ov, d / 2 + ov
        qf = [P(-ex, yr_r, 0), P(ex, yr_r, 0), P(ex, ye, -ez), P(-ex, ye, -ez)]
        cf = [P(-a, yr_r, 0), P(a, yr_r, 0), P(ex, ye, -ez), P(-ex, ye, -ez)]
        qb = [P(ex, yr_r, 0), P(-ex, yr_r, 0), P(-ex, ye, ez), P(ex, ye, ez)]
        cb = [P(a, yr_r, 0), P(-a, yr_r, 0), P(-ex, ye, ez), P(ex, ye, ez)]
        qr = [P(a, yr_r, -ez), P(a, yr_r, ez), P(ex, ye, ez), P(ex, ye, -ez)]
        cr = [P(a, yr_r, 0), P(ex, ye, ez), P(ex, ye, -ez)]
        ql = [P(-a, yr_r, ez), P(-a, yr_r, -ez), P(-ex, ye, -ez), P(-ex, ye, ez)]
        cl = [P(-a, yr_r, 0), P(-ex, ye, -ez), P(-ex, ye, ez)]
        nf = nz(N(0, ez, -(yr_r - ye))); nb = nz(N(0, ez, (yr_r - ye)))
        nr = nz(N((yr_r - ye), ex - a, 0)); nl_ = nz(N(-(yr_r - ye), ex - a, 0))
        planes = [(qb, cb, nb, "b"), (qr, cr, nr, "r"), (ql, cl, nl_, "l"), (qf, cf, nf, "f")]
    # draw far planes first
    planes.sort(key=lambda p: -float(np.linalg.norm(np.asarray(p[0]).mean(0) - cam.pos)))
    for q, cpoly, n, key in planes:
        roof_plane(q, cpoly, n, 1, key)
    # fascia boards under the visible eaves + barge boards on gables
    fas = light.col(C(h.get("fascia", "#D9D2C4")), N(0, 0, -1), dist)
    ft = 0.16
    if h["type"] == "gable":
        for zs in (-1, 1):
            q = np.array([P(-w / 2 - og, ye, zs * (d / 2 + ov)), P(w / 2 + og, ye, zs * (d / 2 + ov)),
                          P(w / 2 + og, ye - ft, zs * (d / 2 + ov)), P(-w / 2 - og, ye - ft, zs * (d / 2 + ov))])
            n = N(0, 0, zs)
            if _visible(cam, q.mean(0), n):
                fill(L, cam.project(q)[0], light.col(C(h.get("fascia", "#D9D2C4")), n, dist))
        for xs in (-1, 1):
            xg = xs * (w / 2 + og)
            for zs in (-1, 1):
                q = np.array([P(xg, yr_r, 0), P(xg, ye, zs * (d / 2 + ov)), P(xg, ye - ft, zs * (d / 2 + ov)),
                              P(xg, yr_r - ft, 0)])
                n = N(xs, 0, 0)
                if _visible(cam, q.mean(0), n):
                    fill(L, cam.project(q)[0], light.col(C("#5B4A40"), n, dist) * 1.0)
    else:
        ex, ez = w / 2 + ov, d / 2 + ov
        for (qa, qb_, n) in ((P(-ex, ye, -ez), P(ex, ye, -ez), N(0, 0, -1)), (P(ex, ye, ez), P(-ex, ye, ez), N(0, 0, 1)),
                             (P(ex, ye, -ez), P(ex, ye, ez), N(1, 0, 0)), (P(-ex, ye, ez), P(-ex, ye, -ez), N(-1, 0, 0))):
            q = np.array([qa, qb_, qb_ + [0, -ft, 0], qa + [0, -ft, 0]])
            if _visible(cam, q.mean(0), n):
                fill(L, cam.project(q)[0], light.col(C(h.get("fascia", "#D9D2C4")), n, dist))
    # ridges
    rcol = light.col(roof_alb * 0.95, (0, 1, 0), dist)
    rw = 0.30
    if h["type"] == "gable":
        draw_ridge(L, cam, P(-w / 2 - og + 0.1, yr_r + 0.12, 0), P(w / 2 + og - 0.1, yr_r + 0.12, 0), rw, rcol, light, dist)
    else:
        a = max(0.3, (w - d) / 2)
        ex, ez = w / 2 + ov, d / 2 + ov
        for (p0, p1) in ((P(-a, yr_r + 0.1, 0), P(-ex + 0.15, ye + 0.08, -ez + 0.15)), (P(-a, yr_r + 0.1, 0), P(-ex + 0.15, ye + 0.08, ez - 0.15)),
                         (P(a, yr_r + 0.1, 0), P(ex - 0.15, ye + 0.08, -ez + 0.15)), (P(a, yr_r + 0.1, 0), P(ex - 0.15, ye + 0.08, ez - 0.15))):
            draw_ridge(L, cam, p0, p1, rw * 0.8, rcol, light, dist, end_caps=False)
        draw_ridge(L, cam, P(-a, yr_r + 0.12, 0), P(a, yr_r + 0.12, 0), rw, rcol, light, dist)
    # antenna
    if h.get("antenna") and detail > 0.3:
        base = P(h["antenna"], yr_r + 0.2, 0)
        top = base + np.array([0, 2.6, 0])
        q, dd = cam.project(np.array([base, top]))
        ppm = cam.f / float(dd.mean())
        col = light.fog(C("#5A5E66"), dist)
        stroke(L, [q], max(0.8, 0.05 * ppm), col, 0.95)
        yaw = math.radians(h["yaw_deg"] + 35)
        for k, hh in enumerate((2.45, 2.2, 1.95)):
            c0 = base + np.array([0, hh, 0])
            dvec = np.array([math.cos(yaw), 0, -math.sin(yaw)]) * (0.9 - k * 0.15)
            q2, _ = cam.project(np.array([c0 - dvec, c0 + dvec]))
            stroke(L, [q2], max(0.7, 0.035 * ppm), col, 0.9)
            pv = np.array([-math.sin(yaw), 0, -math.cos(yaw)]) * 0.35
            for t in np.linspace(-0.8, 0.8, 5):
                e = c0 + dvec * t
                q3, _ = cam.project(np.array([e - pv, e + pv]))
                stroke(L, [q3], max(0.6, 0.025 * ppm), col, 0.8)


# --------------------------------------------------------------- plots (terraces)

def draw_plot(L, cam, pl, light, detail=1.0):
    """A terrace plot: a box whose visible side faces are ishigaki and whose top is garden."""
    X, Z, w, d, yaw, Yt, depth = pl["X"], pl["Z"], pl["w"], pl["d"], math.radians(pl["yaw_deg"]), pl["Y"], pl["fill"]
    c, s = math.cos(yaw), math.sin(yaw)

    def P(x, y, z):
        return np.array([X + x * c + z * s, y, Z - x * s + z * c])

    def N(nx_, nz_):
        return np.array([nx_ * c + nz_ * s, 0.0, -nx_ * s + nz_ * c])
    dist = float(np.linalg.norm(P(0, Yt, 0) - cam.pos))
    stone = C(pl.get("stone", "#A79F92"))
    yb = Yt - depth
    faces = [((0, -1), [P(-w / 2, Yt, -d / 2), P(w / 2, Yt, -d / 2), P(w / 2, yb, -d / 2), P(-w / 2, yb, -d / 2)]),
             ((1, 0), [P(w / 2, Yt, -d / 2), P(w / 2, Yt, d / 2), P(w / 2, yb, d / 2), P(w / 2, yb, -d / 2)]),
             ((0, 1), [P(w / 2, Yt, d / 2), P(-w / 2, Yt, d / 2), P(-w / 2, yb, d / 2), P(w / 2, yb, d / 2)]),
             ((-1, 0), [P(-w / 2, Yt, d / 2), P(-w / 2, Yt, -d / 2), P(-w / 2, yb, -d / 2), P(-w / 2, yb, d / 2)])]
    for (nx_, nz_), q in faces:
        q = np.array(q)
        n = N(nx_, nz_)
        if not _visible(cam, q.mean(0), n):
            continue
        fc = q.mean(0) + n * 0.8
        g = float(terrain_y(fc[0], fc[2])) if pl.get("clip_ground", True) else yb
        ybf = max(yb, min(Yt - 0.25, g - 0.2))
        if Yt - ybf < 0.3:
            continue
        q[2, 1] = q[3, 1] = ybf
        wm = float(np.linalg.norm(q[1] - q[0])); hm = Yt - ybf
        ppm = min(160.0, proj_ppm(cam, q) * 1.3)
        k = max(0.0, light.ndl(n))
        alb = light.col(stone, n, dist)
        if ppm * min(wm, hm) < 3:
            fill(L, cam.project(q)[0], alb)
            continue
        tex = ishigaki_tex(wm, hm, ppm, alb, (pl["seed"], nx_, nz_), lit=0.4 + k, moss=0.35,
                           tani=pl.get("tani", True))
        # cap stones along the top edge
        cb = max(1, int(0.18 * ppm))
        tex[:cb] = np.clip(tex[:cb] * 1.12, 0, 1)
        tex[cb:cb + max(1, int(0.05 * ppm))] *= 0.6
        quad_tex(L, cam, q, tex)
    # top: garden ground (packed earth + low greens), lit
    top = np.array([P(-w / 2, Yt, -d / 2), P(w / 2, Yt, -d / 2), P(w / 2, Yt, d / 2), P(-w / 2, Yt, d / 2)])
    q2 = cam.project(top)[0]
    gcol = light.col(C(pl.get("ground", "#8E8A6E")), (0, 1, 0), dist)
    bb = fill(L, q2, gcol)
    if bb is not None and detail > 0.3:
        x0, y0, x1, y1 = bb
        hh_, ww_ = y1 - y0, x1 - x0
        if hh_ * ww_ > 200:
            n1 = paint.noise((hh_, ww_), max(3.0, (x1 - x0) / 14), (pl["seed"], "gn"), 3)
            m = paint.poly_mask((hh_, ww_), [q2 - [x0, y0]])
            green = light.col(C("#58703F"), (0, 1, 0), dist)
            gm = np.clip(n1 * 2.0 - 0.1, 0, 1) * m * 0.65
            L.rgb[y0:y1, x0:x1] += (green - L.rgb[y0:y1, x0:x1]) * gm[..., None]


# --------------------------------------------------------------- the town plan

def _house(X, Z, Y, typ, w, d, yaw, roof, wall, hw=2.8, seed=0, **kw):
    h = HouseSpec(X=X, Z=Z, Y=Y, type=typ, w=w, d=d, yaw_deg=yaw, roof=roof, wall=wall, hw=hw,
                  pitch=kw.pop("pitch", 0.46), seed=seed)
    h.update(kw)
    h["_glass_cols"] = [C("#BFD0DA"), C("#9FB4C4"), C("#3E3D48"), C("#D7DED9")]
    return h


def town_plan():
    """Mid/near town: dense terrace rows of detailed old houses (sea of roofs), each on its own
    plot (ishigaki where a plot steps above its neighbour), lanes, gardens; + the robot's house."""
    r = core.rng("plan2")
    rh = ROBOT_HOUSE
    rows = [58, 79, 90, 102, 115, 129, 144, 160, 177, 194]
    mids = []
    idx = 0
    lanes = [lambda z: -14.0 + 0.10 * z, lambda z: 44.0 + 0.32 * z, lambda z: -52.0 - 0.25 * z]
    for ri, z in enumerate(rows):
        half = z * 0.80 + 14
        x = -half + r.uniform(0, 7)
        step_base = r.uniform(-0.5, 0.5)
        while x < half:
            w = r.uniform(7.0, 11.0); d = r.uniform(5.6, 7.6)
            gap = r.uniform(0.5, 2.6)
            xc = x + w / 2
            zz = z + r.uniform(-1.2, 1.2) + d / 2
            # keep lanes open
            if any(abs(xc - ln(zz)) < (w / 2 + 1.4) for ln in lanes):
                x += 3.2
                continue
            # clear ground around and in front of the robot's house
            if abs(xc - rh["X"]) < 14.0 and -40 < zz - rh["Z"] < 7.0:
                x += w + gap
                continue
            u = r.uniform()
            if u < 0.10:                              # a garden instead of a house
                mids.append(("garden", dict(X=xc, Z=zz, w=w, d=d, seed=("gdn", idx))))
                x += w + gap; idx += 1
                continue
            typ = "gable" if r.uniform() < 0.66 else "hip"
            st = 2 if r.uniform() < (0.22 if z > 70 else 0.12) else 1
            yaw = (90.0 if r.uniform() < 0.33 else 0.0) + r.uniform(-7, 7)
            yaw += float(np.clip((xc - 0.35 * zz) * 0.25, -24, 24))   # follow the bowl contour
            roof = str(r.choice(["blue", "blue2", "navy", "silver", "rust", "terra", "tin_red", "tin_teal"],
                                p=[0.29, 0.18, 0.22, 0.14, 0.06, 0.05, 0.04, 0.02]))
            if z < 70 and roof in ("rust", "terra", "tin_red"):
                roof = "silver"
            wall = str(r.choice(["yakisugi", "cedar", "plaster", "mortar", "tin_blue", "tin_cream"],
                                p=[0.38, 0.24, 0.12, 0.14, 0.06, 0.06]))
            Yt = float(terrain_y(xc, zz)) + step_base + r.uniform(-0.25, 0.25)
            hw = 2.75 if st == 1 else 5.5
            ex = {}
            if st == 2 and r.uniform() < 0.45:
                ex["lean"] = r.uniform(1.3, 1.8)
            if r.uniform() < 0.07:
                ex["antenna"] = r.uniform(-1.5, 1.5)
            h = _house(xc, zz, Yt, typ, w, d, yaw, roof, wall, hw=hw, seed=("mid", idx),
                       roof_k=r.uniform(0.92, 1.08), wall_k=r.uniform(0.9, 1.06),
                       gable_plaster=r.uniform() < 0.55, moss=r.uniform(0.1, 0.45),
                       plaster_top=r.uniform() < 0.4, **ex)
            drop = float(terrain_y(xc, zz)) - float(terrain_y(xc, zz + 16)) + 1.2
            pl = dict(X=xc, Z=zz, w=w + gap * 0.9 + 0.6, d=d + r.uniform(2.0, 3.2), yaw_deg=yaw * 0.6,
                      Y=Yt, fill=max(1.6, drop), seed=("plot", idx), tani=r.uniform() < 0.7,
                      stone=["#A9A194", "#9E978C", "#B2A998", "#A39A8A"][idx % 4],
                      ground=["#666650", "#5E6648", "#6C6654"][idx % 3], row=ri)
            mids.append(("house", pl, h))
            x += w + gap; idx += 1
        # terraces step up laterally every few houses toward the bowl sides
    Yg = float(terrain_y(rh["X"], rh["Z"])) + 1.5
    robot = _house(rh["X"], rh["Z"], Yg, "gable", rh["w"], rh["d"], rh["yaw_deg"], "navy", "cedar", hw=2.75,
                   seed="robot", pitch=0.48, gable_plaster=False, moss=0.45, plaster_top=True,
                   fascia="#CFC7B6", door=((0, 0, -1), (2.2, 1.7, 1.85, C("#E2DCC4"))))
    robot_plot = dict(X=rh["X"] - 1.5, Z=rh["Z"] - 0.5, w=rh["d"] + 7.0, d=rh["w"] + 3.5, yaw_deg=rh["yaw_deg"] - 90 + 3,
                      Y=Yg, fill=3.4, seed="robotplot", tani=True, stone="#ADA595", ground="#6B6450")
    return mids, (robot_plot, robot)


def far_town(r):
    """Generated far town: rows of simplified houses toward the harbour (no tile lines)."""
    items = []
    z = 196.0
    row = 0
    while z < 640.0:
        dz = float(np.clip(z * 0.05, 9.0, 26.0))
        half = z * 0.80 + 30
        x = -half + r.uniform(0, 8)
        street = r.uniform(-10, 10)
        while x < half:
            w = r.uniform(6.5, 11.5); d = r.uniform(5.5, 8.0)
            zz = z + r.uniform(-dz * 0.25, dz * 0.25)
            gap = r.uniform(1.0, 5.0) * (1 + z / 600)
            u = r.uniform()
            if u < 0.80:
                typ = "gable" if r.uniform() < 0.55 else "hip"
                yaw = street + (90.0 if r.uniform() < 0.35 else 0.0) + r.uniform(-6, 6)
                roof = r.choice(["blue", "blue2", "navy", "silver", "rust", "terra", "blue", "navy", "tin_red"],
                                p=[0.2, 0.15, 0.15, 0.14, 0.06, 0.06, 0.12, 0.08, 0.04])
                items.append(("house", x, zz, w, d, yaw, typ, roof))
            elif u < 0.92:
                items.append(("tree", x, zz, r.uniform(3.0, 6.0), 0, 0, None, None))
            x += w + gap
        # occasional lane: a gap row
        z += dz
        row += 1
    return items


def build_town2_spring(verbose=True):
    t0 = time.time()
    cam = s01_cam()
    Lg = S01_L
    hw = (CH, CW)
    r = core.rng("town2")

    # ---------------- sky
    sky = sky_base(hw, HOR, "#9CC7E6", "#EAF2F0", "s01", glow=(-200, 80, 900, "#FFF4DA", 0.30))
    spring_clouds(sky)
    # thin stratus streaks near the horizon
    for i in range(9):
        rr = core.rng("wisp", i)
        y = HOR - rr.uniform(20, 110); x0 = rr.uniform(-200, CW - 300); Lw = rr.uniform(300, 900)
        pts = np.array([[x0, y], [x0 + Lw * 0.5, y - rr.uniform(-6, 6)], [x0 + Lw, y + rr.uniform(-4, 4)]])
        m = paint.line_mask(hw, [paint.wobble(pts, 2.5, 80, ("ws", i))], width=rr.uniform(4, 9), taper=0.85)
        m = cv2.GaussianBlur(m, (0, 0), 2.0)
        sky += (C("#F6F3EC") - sky) * (m * 0.5)[..., None]
    sky = np.clip(sky, 0, 1)
    if verbose:
        print(f"  sky {time.time() - t0:.1f}s")

    # ---------------- far: mountains, islands, sea, harbour
    far = paint_far_s01(cam, Lg)
    if verbose:
        print(f"  far {time.time() - t0:.1f}s")

    # ---------------- town layers
    depth = raycast_depth(cam, hw, terrain_y)
    mids, (rplot, rhouse) = town_plan()
    bands = dict(town_far=(205.0, 700.0), town_mid=(80.0, 205.0), town_near=(0.0, 80.0))
    layers = {}
    for name, (z0, z1) in bands.items():
        Lr = Layer(CH, CW)
        paint_ground(Lr, cam, depth, z0, z1, Lg, name, near=(name == "town_near"))
        if name == "town_far":
            paint_far_town(Lr, cam, Lg, r)
        else:
            items = []
            for it in mids:
                zc = it[1]["Z"]
                if z0 <= zc < z1:
                    items.append((zc, it))
            if name == "town_near":
                items.append((rplot["Z"], ("robot", rplot, rhouse)))
            items.sort(key=lambda it: -it[0])
            for _, it in items:
                if it[0] == "garden":
                    garden_plot(Lr, cam, it[1], Lg)
                    continue
                kind, pl, h = it
                draw_plot(Lr, cam, pl, Lg)
                gardens(Lr, cam, pl, h, Lg, kind == "robot")
                house_shadow(Lr, cam, h, Lg, pl["Y"], amount=0.45)
                draw_house(Lr, cam, h, Lg, detail=1.0 if pl["Z"] < 130 else 0.7)
                front_trees(Lr, cam, pl, h, Lg, kind == "robot")
            if name == "town_near":
                near_slope(Lr, cam, Lg)
        # gouache unifying pass: small dabs, low opacity, only where painted
        bsz = {"town_far": (12, 4, 0.5), "town_mid": (9, 4, 0.35), "town_near": (11, 5, 0.3)}[name]
        b = paint.Brush(bsz[0], bsz[1], seed=("tu", name), dry=0.45)
        src = Lr.rgb.copy()
        paint.brush_pass(Lr.rgb, src, (Lr.a > 0.9).astype(F32), b, ("tup", name), density=bsz[2],
                         angle=0.0, angle_jitter=0.35, val_jitter=0.02, temp_jitter=0.01, opacity=(0.25, 0.5),
                         sample_blur=0.8)
        layers[name] = Lr.rgba()
        if verbose:
            print(f"  {name} {time.time() - t0:.1f}s")

    fg = paint_fg_s01(cam, Lg)
    if verbose:
        print(f"  fg {time.time() - t0:.1f}s")
    pap = paint.paper(hw, "town2")
    sky = paint.apply_paper(sky, pap, 0.012)
    far[..., :3] = paint.apply_paper(far[..., :3], pap, 0.014)
    for k in ("town_far", "town_mid", "town_near"):
        layers[k][..., :3] = paint.apply_paper(layers[k][..., :3], pap, 0.014)
    out = dict(sky=sky, far=far, **layers, fg=fg, sea_glint=paint_far_s01.glint.astype(F32))
    # robot's house screen box (canvas px)
    P, _ = house_world(rhouse)
    corners = np.array([P(x, y, z) for x in (-rhouse["w"] / 2 - 0.6, rhouse["w"] / 2 + 0.6)
                        for z in (-rhouse["d"] / 2 - 0.6, rhouse["d"] / 2 + 0.6) for y in (0, rhouse["hw"] + 1.7)])
    q, _ = cam.project(corners)
    hb = [float(q[:, 0].min()), float(q[:, 1].min()), float(q[:, 0].max()), float(q[:, 1].max())]
    layout = dict(
        name="town2_spring", canvas=[CW, CH], horizon_y=HOR, focal_px=FOC,
        camera=cam.to_dict(), sun_dir_world=Lg.L.tolist(), light_2d=list(LIGHT2D),
        robot_house_bbox_px=[round(v, 1) for v in hb],
        robot_house_center_px=[round(0.5 * (hb[0] + hb[2]), 1), round(0.5 * (hb[1] + hb[3]), 1)],
        robot_house_world=dict(X=rhouse["X"], Y=rhouse["Y"], Z=rhouse["Z"], w=rhouse["w"], d=rhouse["d"]),
        layer_order=["sky", "far", "town_far", "town_mid", "town_near", "fg"],
        layer_depth_m=dict(sky=1e9, far=3000.0, town_far=380.0, town_mid=130.0, town_near=64.0, fg=9.0),
        push_in=dict(frames=150, dolly_m=2.2, start_zoom=core.W / CW, end_zoom=1.30,
                     ease="smoothstep^1.1 (slow in, slow out)"),
        note="render_view(layers, layout, t) in lib/sets/town.py; layers are straight-alpha RGBA except sky (RGB).",
    )
    paint.save_layers("town2_spring", out, layout)
    if verbose:
        print(f"town2_spring painted in {time.time() - t0:.1f}s")
    return out, layout


def paint_ground(Lr, cam, depth, z0, z1, light, name, near=False):
    """Base hillside between plots: shady greens / earth, painted by depth band."""
    hw = (CH, CW)
    sel = (depth >= z0) & (depth < z1) & (np.arange(CH)[:, None] > HOR + 2)
    if near:
        sel |= (depth < z1) & (np.arange(CH)[:, None] > HOR + 2)
    m = sel.astype(F32)
    m = cv2.GaussianBlur(m, (0, 0), 1.2)
    ys, xs = np.nonzero(m > 0.01)
    if len(ys) == 0:
        return
    y0, y1 = ys.min(), ys.max() + 1
    D = depth[y0:y1]
    n1 = paint.noise((y1 - y0, CW), 26, (name, "g1"), 3)
    n2 = paint.noise((y1 - y0, CW), 7, (name, "g2"), 2)
    t = np.clip(0.40 + n1 * 0.7 + n2 * 0.2, 0, 1)
    shade = paint.ramp(t, (0.35, 0.6, 0.82), [C("#25333A"), C("#304540"), C("#41583F"), C("#5B6A47")], soft=0.14)
    # earth / lanes showing through in places
    lane = np.clip(paint.noise((y1 - y0, CW), 60, (name, "ln"), 2) * 3 - 0.7, 0, 1)
    shade = paint.mix(shade, C("#6E6A60") * 0.8, lane * 0.35)
    hk = np.clip(1.0 - np.exp(-D / light.hd), 0, light.hmax)[..., None]
    shade = shade + (light.haze - shade) * hk
    b = paint.Brush(14, 6, seed=(name, "gb"), dry=0.45)
    paint.brush_pass(shade, shade.copy(), np.ones((y1 - y0, CW), F32), b, (name, "gbp"), density=0.9,
                     angle=0.1, angle_jitter=0.6, val_jitter=0.05, temp_jitter=0.02, opacity=(0.6, 0.95))
    sub = m[y0:y1]
    Lr.rgb[y0:y1] += (shade - Lr.rgb[y0:y1]) * sub[..., None]
    Lr.a[y0:y1] = np.maximum(Lr.a[y0:y1], sub)


def garden_plot(L, cam, g, light):
    """A plot without a house: vegetable rows / shrubs / one tree (a cherry sometimes)."""
    r = core.rng("gplot", g["seed"])
    Y = float(terrain_y(g["X"], g["Z"])) + r.uniform(-0.2, 0.4)
    pl = dict(X=g["X"], Z=g["Z"], w=g["w"] + 1.0, d=g["d"] + 2.0, yaw_deg=r.uniform(-6, 6), Y=Y,
              fill=2.2, seed=("gp", g["seed"]), tani=True, stone="#A59D90", ground="#6F7552")
    draw_plot(L, cam, pl, light)
    dist = float(np.linalg.norm([g["X"], Y, g["Z"]]))
    hk = light.hazek(dist)
    for k in range(int(r.integers(2, 4))):
        p = np.array([g["X"] + r.uniform(-0.4, 0.4) * g["w"], Y, g["Z"] + r.uniform(-0.3, 0.3) * g["d"]])
        size = r.uniform(1.6, 3.8)
        q, dd = cam.project(np.array([p + [0, size, 0], p]))
        rad = cam.f * size * 0.6 / float(dd[0])
        u = r.uniform()
        if u < 0.3 and k == 0:
            cherry_tree(L, q[0][0], q[0][1], rad * 1.2, ("gch", g["seed"]), light=LIGHT2D, haze=light.haze,
                        haze_k=hk, trunk_h=float(q[1][1] - q[0][1]))
        elif u < 0.5:
            pine_tree(L, q[0][0], q[0][1], rad, ("gpine", g["seed"], k), light=LIGHT2D, haze=light.haze, haze_k=hk)
        else:
            tree_clump(L, q[0][0], q[0][1], rad, PAL_SPRING if u < 0.8 else PAL_EVER, ("gtr", g["seed"], k),
                       light=LIGHT2D, haze=light.haze, haze_k=hk)


def gardens(L, cam, pl, h, light, is_robot):
    """Trees behind / beside the house (drawn before the house)."""
    r = core.rng("garden", pl["seed"])
    dist = float(np.linalg.norm(np.array([pl["X"], pl["Y"], pl["Z"]])))
    hk = light.hazek(dist)
    P, _ = house_world(h)
    for k in range(int(r.integers(1, 3))):
        lx = r.uniform(-1, 1) * (h["w"] / 2 + 1.5)
        lz = (h["d"] / 2 + r.uniform(1.0, 2.2))
        p = P(lx, 0, lz)
        size = r.uniform(2.4, 4.2)
        q, dd = cam.project(np.array([p + [0, size * 1.2, 0]]))
        rad = cam.f * size * 0.55 / float(dd[0])
        u = r.uniform()
        if u < 0.25:
            pine_tree(L, q[0][0], q[0][1], rad, (pl["seed"], "pine", k), light=LIGHT2D, haze=light.haze, haze_k=hk)
        else:
            pal = PAL_SPRING if u < 0.65 else PAL_EVER
            tree_clump(L, q[0][0], q[0][1], rad, pal, (pl["seed"], "bt", k), light=LIGHT2D, haze=light.haze, haze_k=hk)


def front_trees(L, cam, pl, h, light, is_robot):
    """Trees / shrubs in front of the house (after the house): cherries, hedges, laundry."""
    r = core.rng("front", pl["seed"])
    dist = float(np.linalg.norm(np.array([pl["X"], pl["Y"], pl["Z"]])))
    hk = light.hazek(dist)
    P, _ = house_world(h)
    if is_robot:
        # its own cherry tree on the sunny (left) side + a small pine and shrubs
        p = np.array([h["X"] - h["d"] / 2 - 3.2, pl["Y"], h["Z"] - 2.0])
        q, dd = cam.project(np.array([p + [0, 5.2, 0], p]))
        rad = cam.f * 3.3 / float(dd[0])
        cherry_tree(L, q[0][0], q[0][1], rad, "robo_cherry", light=LIGHT2D, haze=light.haze, haze_k=hk,
                    trunk_h=float(q[1][1] - q[0][1]))
        for k, (dx, dz, sz, pal) in enumerate(((5.5, -4.2, 0.9, PAL_EVER), (-1.2, -4.4, 0.7, PAL_SPRING),
                                                (2.0, -4.5, 0.55, PAL_SPRING))):
            p = np.array([h["X"] + dx, pl["Y"], h["Z"] + dz])
            q, dd = cam.project(np.array([p + [0, sz, 0]]))
            tree_clump(L, q[0][0], q[0][1], cam.f * sz * 0.9 / float(dd[0]), pal, ("robo_shrub", k),
                       light=LIGHT2D, haze=light.haze, haze_k=hk, flat=0.5, squash=0.6)
        # the slope below the house: low trees and shrubs, kept under the stone wall line
        rs = core.rng("robo_slope")
        P0, _ = house_world(h)
        base_y = cam.project(np.array([P0(0, 0, 0)]))[0][0][1]
        for k in range(16):
            X = h["X"] + rs.uniform(-16, 14); Z = rs.uniform(40, h["Z"] - 7)
            Y = float(terrain_y(X, Z))
            size = rs.uniform(1.4, 3.4)
            q, dd = cam.project(np.array([[X, Y + size, Z]]))
            rad = cam.f * size * 0.6 / float(dd[0])
            if q[0][1] - rad * 0.6 < base_y + 30:
                continue
            u = rs.uniform()
            pal = PAL_EVER if u < 0.45 else (PAL_DARK if u < 0.8 else PAL_SPRING)
            if u > 0.93:
                pine_tree(L, q[0][0], q[0][1], rad, ("rslp", k), light=LIGHT2D)
            else:
                tree_clump(L, q[0][0], q[0][1], rad, pal, ("rslope", k), light=LIGHT2D, flat=0.35, squash=0.72)
        return
    hz = core.rng("cherrypick", pl["seed"]).uniform()
    want_cherry = 52 < pl["Z"] < 175 and hz < 0.16
    if want_cherry:
        side = -1 if r.uniform() < 0.6 else 1
        p = P(side * (h["w"] / 2 + 1.8), 0, -h["d"] / 2 - 1.2)
        q, dd = cam.project(np.array([p + [0, 4.6, 0], p]))
        rad = cam.f * r.uniform(2.6, 3.4) / float(dd[0])
        cherry_tree(L, q[0][0], q[0][1], rad, (pl["seed"], "ch"), light=LIGHT2D, haze=light.haze, haze_k=hk,
                    trunk_h=float(q[1][1] - q[0][1]))
    if r.uniform() < 0.5:
        p = P(r.uniform(-1, 1) * h["w"] / 2, 0, -h["d"] / 2 - 1.6)
        q, dd = cam.project(np.array([p + [0, 0.8, 0]]))
        tree_clump(L, q[0][0], q[0][1], cam.f * 1.1 / float(dd[0]), PAL_EVER if r.uniform() < 0.5 else PAL_SPRING,
                   (pl["seed"], "hedge"), light=LIGHT2D, haze=light.haze, haze_k=hk, flat=0.5, squash=0.55)
    if pl["seed"][1] == 5:          # laundry pole in this garden
        laundry(L, cam, P, h, light, dist)


def laundry(L, cam, P, h, light, dist):
    z = -h["d"] / 2 - 1.4
    a, b = P(-2.2, 0, z), P(1.8, 0, z)
    col = light.fog(C("#8A8D92"), dist)
    for p in (a, b):
        q, dd = cam.project(np.array([p, p + [0, 1.9, 0]]))
        stroke(L, [q], max(0.8, cam.f * 0.05 / float(dd[0])), col)
    q, dd = cam.project(np.array([a + [0, 1.8, 0], b + [0, 1.8, 0]]))
    ppm = cam.f / float(dd.mean())
    stroke(L, [q], max(0.7, 0.035 * ppm), col)
    cols = ["#F2F0EA", "#A9C4DA", "#F0F0EC", "#E9B9C2", "#F4F2EE"]
    for k, t in enumerate(np.linspace(0.12, 0.88, 5)):
        p = a + (b - a) * t + [0, 1.8, 0]
        wd, ht = 0.45, 0.75 + 0.2 * (k % 2)
        q, _ = cam.project(np.array([p - (b - a) * (wd / 2 / np.linalg.norm(b - a)), p + (b - a) * (wd / 2 / np.linalg.norm(b - a)),
                                     p + (b - a) * (wd / 2 / np.linalg.norm(b - a)) - [0, ht, 0], p - (b - a) * (wd / 2 / np.linalg.norm(b - a)) - [0, ht, 0]]))
        fill(L, q, light.col(C(cols[k]), (0, 0.3, -1), dist))


def near_slope(L, cam, light):
    """The steep wooded slope right below the viewpoint: overlapping crowns (camellia, oak,
    a few pines, one cherry) so the hillside reads as trees, not as a lawn."""
    r = core.rng("nearslope2")
    pts = []
    for k in range(70):
        X = r.uniform(-60, 52); Z = r.uniform(26, 56)
        if abs(X - ROBOT_HOUSE["X"]) < 9 and Z > 52:
            continue
        pts.append((Z, X, k))
    pts.sort(key=lambda t: -t[0])
    for Z, X, k in pts:
        Y = float(terrain_y(X, Z))
        size = r.uniform(2.6, 5.2)
        q, dd = cam.project(np.array([[X, Y + size * 0.8, Z]]))
        if q[0][1] < 1330 or not (-150 < q[0][0] < CW + 150):
            continue
        rad = cam.f * size * 0.62 / float(dd[0])
        u = r.uniform()
        if u < 0.07:
            pine_tree(L, q[0][0], q[0][1], rad, ("nsp", k), light=LIGHT2D)
        elif u < 0.11:
            cherry_tree(L, q[0][0], q[0][1], rad, ("nsc", k), light=LIGHT2D, trunk_h=rad * 0.8)
        else:
            pal = [PAL_EVER, PAL_DARK, PAL_SPRING, PAL_EVER, PAL_DARK][k % 5]
            tree_clump(L, q[0][0], q[0][1], rad, pal, ("ns2", k), light=LIGHT2D, flat=0.25, squash=0.8)


def paint_far_town(L, cam, light, r):
    items = far_town(r)
    items.sort(key=lambda it: -it[2])
    for k, it in enumerate(items):
        kind, x, zz, w, d, yaw, typ, roof = it
        Y = float(terrain_y(x, zz))
        if kind == "tree":
            q, dd = cam.project(np.array([[x, Y + w * 0.9, zz]]))
            if not (-50 < q[0][0] < CW + 50):
                continue
            tree_clump(L, q[0][0], q[0][1], cam.f * w * 0.55 / float(dd[0]),
                       [PAL_SPRING, PAL_EVER, PAL_CHERRY][k % 3], ("ft", k), light=LIGHT2D,
                       haze=light.haze, haze_k=light.hazek(zz), dabs=False)
            continue
        q, _ = cam.project(np.array([[x, Y, zz]]))
        if not (-120 < q[0][0] < CW + 120):
            continue
        st = 2 if r.uniform() < 0.25 else 1
        h = _house(x, zz, Y, typ, w, d, yaw, roof, ["plaster", "mortar", "yakisugi", "cedar", "tin_cream"][k % 5],
                   hw=2.75 if st == 1 else 5.4, seed=("far", k), roof_k=r.uniform(0.92, 1.08))
        house_shadow(L, cam, h, light, Y, amount=0.35)
        draw_house(L, cam, h, light, detail=0.0)
    # a temple roof and a shrine grove in the far town (landmarks)
    shrine = dict(X=-150.0, Z=300.0)
    Y = float(terrain_y(shrine["X"], shrine["Z"]))
    q, dd = cam.project(np.array([[shrine["X"], Y + 9, shrine["Z"]]]))
    for k in range(5):
        tree_clump(L, q[0][0] + (k - 2) * 26, q[0][1] + (k % 2) * 10, cam.f * 7.0 / float(dd[0]), PAL_DARK,
                   ("grove", k), light=LIGHT2D, haze=light.haze, haze_k=light.hazek(300), dabs=False)
    t = _house(-60.0, 260.0, float(terrain_y(-60, 260)) + 0.5, "hip", 20.0, 14.0, 4, "navy", "plaster",
               hw=4.5, seed="temple", pitch=0.62, ov=1.4)
    house_shadow(L, cam, t, light, t["Y"], amount=0.35)
    draw_house(L, cam, t, light, detail=0.0)


def paint_far_s01(cam, light):
    """Mountains, islands, the bay (sparkle path), harbour with breakwater and boats."""
    hw = (CH, CW)
    rgba = np.zeros((CH, CW, 4), F32)
    yy = np.arange(CH, dtype=F32)[:, None] * np.ones((1, CW), F32)
    xx = np.ones((CH, 1), F32) * np.arange(CW, dtype=F32)[None, :]
    # ---- sea
    shore_y = HOR + FOC * (-SEA_Y) / 700.0       # ~ the harbour
    d = np.clip((yy - HOR) / max(1.0, shore_y - HOR), 0, 1)
    sea = paint.mix(np.broadcast_to(C("#D5E2E7"), hw + (3,)).copy(), C("#86AFCB"), d ** 0.55)
    sea = paint.mix(sea, C("#6E9DC0"), np.clip((d - 0.6) / 0.4, 0, 1) * 0.6)
    # sparkle path toward the sun side (left of centre), widening toward the shore
    cx = 760 + (yy - HOR) * 1.2
    wpath = 260 + np.maximum(yy - HOR, 0) * 4.0
    path = np.exp(-((xx - cx) / wpath) ** 2) * (yy > HOR)
    sea += (C("#EEF2EC") - sea) * (path * 0.32)[..., None]
    bs = paint.Brush(80, 3.5, seed="seab", dry=0.6, taper=0.5)
    sm = (yy >= HOR).astype(F32)
    paint.brush_pass(sea, sea.copy(), sm, bs, "seap", density=1.2, angle=0.0, angle_jitter=0.015,
                     val_jitter=0.02, temp_jitter=0.008, opacity=(0.35, 0.7), bbox=(0, int(HOR), CW, int(shore_y + 40)))
    # gentle wave lines: thin light and dark horizontal dashes, spaced with depth
    rr = core.rng("waves")
    wm_l = np.zeros(hw, np.uint8); wm_d = np.zeros(hw, np.uint8)
    for i in range(520):
        y = HOR + 3 + rr.uniform(0, 1) ** 1.3 * (shore_y - HOR + 30)
        x = rr.uniform(-50, CW)
        Lw = 6 + (y - HOR) * rr.uniform(0.12, 0.35)
        tgt = wm_l if rr.uniform() < 0.55 else wm_d
        cv2.line(tgt, (int(x * 16), int(y * 16)), (int((x + Lw) * 16), int(y * 16)), 255, 1, cv2.LINE_AA, shift=4)
    sea += (C("#F2F4EE") - sea) * (wm_l.astype(F32) / 255.0 * 0.22)[..., None]
    sea += (C("#5E8DB2") - sea) * (wm_d.astype(F32) / 255.0 * 0.18)[..., None]
    # glints on the sparkle path: tiny bright dashes (never a glow)
    gm = np.zeros(hw, np.uint8)
    for i in range(650):
        y = HOR + 2 + rr.uniform(0, 1) ** 1.6 * (shore_y - HOR)
        x = rr.normal(760 + (y - HOR) * 1.2, 120 + (y - HOR) * 1.6)
        Lg = 2 + (y - HOR) * 0.05 * rr.uniform(0.5, 1.6)
        cv2.line(gm, (int(x * 16), int(y * 16)), (int((x + Lg) * 16), int(y * 16)), 255, 1, cv2.LINE_AA, shift=4)
    glint = gm.astype(F32) / 255.0
    sea += (C("#FFF8E8") - sea) * (glint * 0.40)[..., None]
    rgba[..., :3] = sea
    rgba[..., 3] = (yy >= HOR - 0.5).astype(F32)

    # ---- mountains / islands (designed silhouettes, layered by distance)
    def ridge(x0, x1, peak, seed, rough=0.45, skew=0.0):
        xs = np.arange(CW, dtype=F32)
        t = np.clip((xs - x0) / (x1 - x0), 0, 1)
        env = np.maximum(np.sin(np.pi * t), 0) ** 0.65 * (1 + skew * (t - 0.5))
        n1 = paint.noise((1, CW), 150, (seed, "r1"), 4)[0] * rough
        n2 = paint.noise((1, CW), 40, (seed, "r2"), 2)[0] * rough * 0.3
        h = peak * env * (1 + n1 + n2)
        return np.where((xs > x0) & (xs < x1), np.maximum(h, 0), 0)
    mts = [  # x0, x1, peak, top col, base col, seed, haze
        (-400, 1250, 165, "#93A7BF", "#B9C8D5", "m1", 0.10, 0.35),
        (-300, 640, 92, "#8199B3", "#A9BCCD", "m2", 0.0, 0.45),
        (1950, 3300, 78, "#A9BACC", "#C8D4DD", "m3", 0.0, -0.3),
        (2350, 3100, 42, "#98ADC2", "#BBCAD6", "m4", 0.0, 0.0),
        (1260, 1470, 30, "#9DB0C4", "#BFCDD8", "i1", 0.0, 0.0),
        (1530, 1600, 13, "#A4B6C8", "#C3D0DB", "i2", 0.0, 0.0),
        (1690, 1880, 22, "#A1B3C5", "#C2CFDA", "i3", 0.0, 0.2),
    ]
    for (x0, x1, pk, ct, cb, sd, _hz, skew) in mts:
        hgt = ridge(x0, x1, pk, sd, skew=skew)
        top = HOR + 1 - hgt
        m = ((yy >= top[None, :]) & (yy <= HOR + 1.5)).astype(F32)
        m = cv2.GaussianBlur(m, (0, 0), 0.7)
        rel = np.clip((HOR - yy) / max(pk, 1), 0, 1)
        col = paint.mix(np.broadcast_to(C(cb), hw + (3,)).copy(), C(ct), rel ** 0.7)
        slope = np.gradient(top)
        lit = np.clip(slope * 1.2, -1, 1)[None, :] * np.ones((CH, 1), F32)   # rising to the right = facing left = lit
        lit = cv2.GaussianBlur(lit.astype(F32), (0, 0), 6)
        col = col + (C("#F2EAD8") - col) * (np.clip(lit, 0, 1) * 0.22)[..., None]
        col = col * (1 - np.clip(-lit, 0, 1) * 0.06)[..., None]
        # valleys / folds: soft darker streaks running down the slopes
        fold = paint.streaks(hw, 60, 6, 75.0, (sd, "fold"), 2)
        col *= (1 + fold / (fold.std() + 1e-6) * 0.015)[..., None]
        bm = paint.Brush(26, 8, seed=("mb", sd), dry=0.5)
        bb = (max(0, int(x0)), int(top.min()) - 4, min(CW, int(x1)), int(HOR + 3))
        if bb[2] > bb[0] and bb[3] > bb[1]:
            paint.brush_pass(col, col.copy(), m, bm, ("mbp", sd), density=1.1, angle=-0.2, angle_jitter=0.3,
                             val_jitter=0.015, temp_jitter=0.008, opacity=(0.5, 0.85), bbox=bb, sample_blur=2)
        # base mist
        mist = np.exp(-((yy - HOR) / 14.0) ** 2)
        col = col + (C("#E6EDEE") - col) * (mist * 0.55)[..., None]
        rgba[..., :3] += (col - rgba[..., :3]) * m[..., None]
        rgba[..., 3] = np.maximum(rgba[..., 3], m)
    # horizon haze line
    hb = np.exp(-((yy - HOR - 2) / 7.0) ** 2)
    rgba[..., :3] += (C("#EDF2F0") - rgba[..., :3]) * (hb * 0.45)[..., None]
    # island reflections (soft, darker, broken horizontally)
    # ---- harbour: shore band, breakwater + lighthouse, quay, boats
    Lr = Layer(CH, CW)
    Lr.rgb[:] = rgba[..., :3]; Lr.a[:] = rgba[..., 3]
    zsh = 690.0
    shore_line = []
    for x in np.linspace(-60, CW + 60, 60):
        X = (x - CW / 2) * zsh / FOC
        zz = zsh - 40 * math.sin(x / 300.0) - (25 if 900 < x < 1600 else 0)
        shore_line.append(cam.project(np.array([[X, SEA_Y + 0.6, zz]]))[0][0])
    shore_line = np.array(shore_line)
    land = np.vstack([shore_line, [[CW + 60, CH], [-60, CH]]])
    fill(Lr, land, light.fog(C("#8F9A82"), 700))
    stroke(Lr, [shore_line + [0, 0.6]], 1.6, C("#F1F1EA"), 0.85)
    # breakwater (concrete) with a red lighthouse
    bw0 = np.array([-160.0, SEA_Y + 1.0, 655.0]); bw1 = np.array([-20.0, SEA_Y + 1.0, 820.0])
    q, _ = cam.project(np.array([bw0, bw1]))
    stroke(Lr, [q], 3.2, light.fog(C("#C9C6BC"), 750), 1.0)
    stroke(Lr, [q + [0, 1.8]], 1.2, light.fog(C("#7E8890"), 750), 0.9)
    lh = cam.project(np.array([bw1 + [0, 0, 0], bw1 + [0, 7.0, 0]]))[0]
    stroke(Lr, [lh], 3.4, light.fog(C("#D2503E"), 820), 1.0)
    stroke(Lr, [lh[[1]] + [[0, -1.5]], lh[[1]] + [[0, 1.5]]], 4.2, light.fog(C("#F0ECE2"), 820), 1.0)
    # second breakwater from the right
    q, _ = cam.project(np.array([[150.0, SEA_Y + 1.0, 700.0], [40.0, SEA_Y + 1.0, 840.0]]))
    stroke(Lr, [q], 2.6, light.fog(C("#C6C3B9"), 780), 1.0)
    # boats: small hulls with cabins + wakes
    rb = core.rng("boats")
    for k in range(11):
        X = rb.uniform(-140, 120); Zb = rb.uniform(640, 1100)
        if Zb > 860 and abs(X) < 60:
            Zb += 120
        p = np.array([X, SEA_Y, Zb])
        q, dd = cam.project(np.array([p]))
        ppm = FOC / float(dd[0])
        L_ = rb.uniform(7, 14) * ppm; H_ = max(1.2, 1.4 * ppm)
        x, y = q[0]
        hull = np.array([[x - L_ / 2, y - H_ * 0.2], [x + L_ / 2, y - H_ * 0.35], [x + L_ * 0.38, y + H_ * 0.45], [x - L_ * 0.42, y + H_ * 0.45]])
        fill(Lr, hull, light.fog(C("#F4F2EC") if k % 3 else C("#E3E8EC"), Zb))
        fill(Lr, hull[2:].tolist() + [[x - L_ * 0.42, y + H_ * 0.15]], light.fog(C("#5D6F86"), Zb), 0.8)
        cab = np.array([[x - L_ * 0.05, y - H_ * 0.25], [x + L_ * 0.2, y - H_ * 0.3], [x + L_ * 0.2, y - H_ * 1.15], [x - L_ * 0.05, y - H_ * 1.1]])
        fill(Lr, cab, light.fog(C("#EDEAE2"), Zb))
        if k % 2 == 0:
            wk = np.array([[x - L_ * 0.5, y + H_ * 0.5], [x - L_ * 2.4, y + H_ * 0.9]])
            stroke(Lr, [wk], max(0.8, H_ * 0.35), C("#F1F4F0"), 0.55)
    out = Lr.rgba()
    paint_far_s01.glint = glint
    return out


def paint_fg_s01(cam, light):
    """Foreground: top of the stone stairway + old handrail (bottom-left), wooden power pole
    with wires (right), out-of-focus blossoming cherry branch (top-left)."""
    hw = (CH, CW)
    L = Layer(CH, CW)
    # ---- stairway top (own steep camera: painted foreground, looking down the flight)
    fcam = paint.Camera((0, 0.5, -0.3), -14.0, -44.0, 1050.0, 430.0, 1180.0)
    stone = C("#8F887B")
    steps = []
    for k in range(-2, 16):
        z0 = 1.4 + k * 0.34; y = -1.45 - max(0, k) * 0.17 if k >= 0 else -1.45
        steps.append((k, z0, y))
    x_l, x_r = -0.85, 0.85
    for k, z0, y in reversed(steps):
        if k < 0:
            continue
        tread = np.array([[x_l, y, z0], [x_r, y, z0], [x_r, y, z0 + 0.34], [x_l, y, z0 + 0.34]])
        riser = np.array([[x_l, y + 0.17, z0], [x_r, y + 0.17, z0], [x_r, y, z0], [x_l, y, z0]])
        q, dd = fcam.project(tread)
        if dd.min() < 0.2:
            continue
        rk = core.rng("stp", k)
        ppm = proj_ppm(fcam, tread) * 1.2
        tcol = light.col(stone * rk.uniform(0.92, 1.06), (0, 1, 0), 0)
        tex = concrete_like(1.7, 0.34, ppm, tcol, ("tread", k))
        nr = max(1, int(0.025 * ppm))
        tex[:nr] = np.clip(tex[:nr] * 1.22 + 0.03, 0, 1)            # worn, lit nosing
        ao = np.clip((np.arange(tex.shape[0], dtype=F32) / tex.shape[0] - 0.45) / 0.55, 0, 1) ** 1.3
        tex *= (1.0 - 0.62 * ao)[:, None, None] * np.array([0.95, 0.97, 1.06], F32)
        jx = int(tex.shape[1] * rk.uniform(0.35, 0.65))
        tex[:, max(0, jx - 1):jx + 1] *= 0.55
        quad_tex(L, fcam, [tread[3], tread[2], tread[1], tread[0]], tex)
        if k > 0:
            rq = fcam.project(riser)[0]
            fill(L, rq, light.col(stone * 0.85, (0, 0, -1), 0) * 0.9)
            stroke(L, [rq[[0, 1]]], max(1.0, ppm * 0.012), np.clip(tcol * 1.18, 0, 1), 0.9)
    # side walls of the flight (low stone walls)
    for xs in (x_l - 0.02, x_r + 0.02):
        top0 = np.array([xs, -1.45 + 0.35, 1.4]); top1 = np.array([xs, -1.45 - 15 * 0.17 + 0.35, 1.4 + 16 * 0.34])
        bot0 = np.array([xs, -1.45 - 0.2, 1.4]); bot1 = np.array([xs, -1.45 - 15 * 0.17 - 0.2, 1.4 + 16 * 0.34])
        q, dd = fcam.project(np.array([top0, top1, bot1, bot0]))
        n = np.array([1.0 if xs < 0 else -1.0, 0, 0])
        tex = ishigaki_tex(5.6, 0.55, 60, light.col(stone * 0.95, n, 0), ("fgwall", xs), lit=0.6 if xs < 0 else 1.2,
                           moss=0.5, tani=False)
        quad_tex(L, fcam, [top0, top1, bot1, bot0] if xs > 0 else [top1, top0, bot0, bot1], tex)
    # handrail: old painted pipe on posts, along the right side of the flight
    rail_c = C("#7F9C8E"); rust = C("#9A5E40")
    posts = []
    for k in range(0, 16, 3):
        z = 1.55 + k * 0.34; y = -1.45 - k * 0.17
        posts.append((np.array([0.78, y, z]), np.array([0.78, y + 0.88, z])))
    for p0, p1 in posts:
        q, dd = fcam.project(np.array([p0, p1]))
        if dd.min() < 0.2:
            continue
        ppm = fcam.f / float(dd.mean())
        stroke(L, [q], max(1.2, 0.045 * ppm), light.col(rail_c, (-1, 0, 0), 0), 1.0)
        stroke(L, [q + [max(0.6, 0.012 * ppm), 0]], max(0.8, 0.014 * ppm), light.col(rust, (1, 0, 0), 0), 0.7)
    top_pts = np.array([[0.78, 0.92 - 1.45 - max(0, k) * 0.17, 1.2 + k * 0.34] for k in range(-1, 17)])
    q, dd = fcam.project(top_pts)
    ok = dd > 0.2
    q = q[ok]
    if len(q) > 2:
        ppm = fcam.f / float(dd[ok].mean())
        wv = np.linspace(0.06 * fcam.f / float(dd[ok][0]), 0.06 * fcam.f / float(dd[ok][-1]), len(q))
        stroke(L, [q], 1.0, light.col(rail_c * 0.8, (0, 1, 0), 0), 1.0, widths=[wv])
        stroke(L, [q + [0, -0.3]], 1.0, np.clip(light.col(rail_c, (-0.5, 1, 0), 0) * 1.25, 0, 1), 0.9, widths=[wv * 0.35])
    # weeds / dandelions along the wall foot
    rw = core.rng("weeds")
    for k in range(26):
        z = rw.uniform(1.5, 5.0); y = -1.45 - max(0, (z - 1.4) / 0.34) * 0.17
        x = rw.choice([x_l + 0.05, x_r - 0.05]) + rw.normal(0, 0.03)
        q, dd = fcam.project(np.array([[x, y, z], [x + rw.normal(0, 0.03), y + rw.uniform(0.05, 0.12), z]]))
        if dd.min() < 0.2:
            continue
        ppm = fcam.f / float(dd.mean())
        stroke(L, [q], max(0.7, 0.007 * ppm), light.col(C("#5E8048"), (0, 1, 0), 0), 0.85)
        if rw.uniform() < 0.25:
            c = q[1]; s = max(1.2, 0.02 * ppm)
            fill(L, np.array([[c[0] - s, c[1]], [c[0], c[1] - s], [c[0] + s, c[1]], [c[0], c[1] + s]]),
                 C("#F2D04E"), 1.0)
    # clip the stairway painting to the bottom-left corner region with a soft edge
    yy, xx = np.mgrid[0:CH, 0:CW].astype(F32)
    corner = np.clip((1060 - xx) / 140.0, 0, 1) * np.clip((yy - 1230) / 60.0, 0, 1)
    L.a *= corner
    stair = L.rgba()
    stair = fx.dof_blur(stair, 1.6)

    # ---- the wooden power pole + wires (right)
    P = Layer(CH, CW)
    px0, px1 = 2588.0, 2560.0      # bottom/top x (slight lean)
    top_y = -40.0
    pw0, pw1 = 64.0, 46.0
    ys = np.linspace(CH + 20, top_y, 60)
    xs = np.interp(ys, [top_y, CH + 20], [px1, px0])
    wv = np.interp(ys, [top_y, CH + 20], [pw1, pw0])
    poly = np.vstack([np.stack([xs - wv / 2, ys], 1), np.stack([xs + wv / 2, ys], 1)[::-1]])
    wood = C("#5B4B42")
    bb = fill(P, poly, light.col(wood, (0, 0, -1), 0) * 1.05)
    if bb is not None:
        x0, y0, x1, y1 = bb
        hh_, ww_ = y1 - y0, x1 - x0
        g = paint.streaks((hh_, ww_), 160, 2.2, 90.0, "polegrain", 2)
        m = paint.poly_mask((hh_, ww_), [poly - [x0, y0]])
        rel = np.clip(((np.arange(x0, x1, dtype=F32)[None, :]) - (np.interp(np.arange(y0, y1), ys[::-1], xs[::-1])[:, None] - np.interp(np.arange(y0, y1), ys[::-1], wv[::-1])[:, None] / 2))
                      / np.interp(np.arange(y0, y1), ys[::-1], wv[::-1])[:, None], 0, 1)
        lit = light.col(wood * 1.25, (-1, 0, -0.2), 0)
        dark = light.col(wood * 0.75, (1, 0, 0), 0)
        col = paint.mix(np.broadcast_to(lit, (hh_, ww_, 3)).copy(), dark, np.clip((rel - 0.35) / 0.25, 0, 1))
        col *= (1 + g / (g.std() + 1e-6) * 0.06)[..., None]
        P.rgb[y0:y1, x0:x1] += (col - P.rgb[y0:y1, x0:x1]) * m[..., None]
        # metal bands, a number plate, step bolts
        for yb in (320.0, 980.0):
            xb = float(np.interp(yb, ys[::-1], xs[::-1])); wb = float(np.interp(yb, ys[::-1], wv[::-1]))
            fill(P, np.array([[xb - wb / 2 - 1, yb], [xb + wb / 2 + 1, yb], [xb + wb / 2 + 1, yb + 9], [xb - wb / 2 - 1, yb + 9]]),
                 light.col(C("#7C7F84"), (-0.5, 0, -1), 0))
        xb = float(np.interp(760, ys[::-1], xs[::-1]))
        fill(P, np.array([[xb - 18, 740], [xb + 14, 740], [xb + 14, 800], [xb - 18, 800]]), light.col(C("#D8D4C8"), (0, 0, -1), 0))
        fill(P, np.array([[xb - 14, 748], [xb + 10, 748], [xb + 10, 754], [xb - 14, 754]]), C("#3F4A5E"), 0.8)
        for k, yb in enumerate(np.arange(560, 1500, 95)):
            xb = float(np.interp(yb, ys[::-1], xs[::-1])); wb = float(np.interp(yb, ys[::-1], wv[::-1]))
            sx = xb + (wb / 2 + 10) * (1 if k % 2 else -1)
            stroke(P, [np.array([[xb, yb], [sx, yb + 2]])], 4.0, light.col(C("#6E7074"), (0, 0, -1), 0))
    # cross-arms + insulators near the top
    tops = []
    for k, (yb, half) in enumerate(((150.0, 230.0), (250.0, 190.0))):
        xb = float(np.interp(yb, ys[::-1], xs[::-1]))
        arm = np.array([[xb - half, yb - 8], [xb + half * 0.55, yb - 10], [xb + half * 0.55, yb + 8], [xb - half, yb + 10]])
        fill(P, arm, light.col(C("#5E5148"), (0, 0, -1), 0))
        stroke(P, [arm[[0, 1]]], 2.0, light.col(C("#8A7A6C"), (0, 1, 0), 0), 0.9)
        tt = []
        for sxf in (-0.92, -0.55, -0.18, 0.4):
            ix = xb + half * sxf if sxf < 0 else xb + half * 0.55 * 0.8
            ins = np.array([[ix - 7, yb - 10], [ix + 7, yb - 10], [ix + 6, yb - 34], [ix - 6, yb - 34]])
            fill(P, ins, light.col(C("#E6E2D8"), (-0.6, 0.2, -1), 0))
            stroke(P, [np.array([[ix - 7, yb - 22], [ix + 7, yb - 22]])], 2.0, C("#A9A69E"), 0.8)
            tt.append((ix, yb - 34))
        tops.append(tt)
    # wires: sag across the sky to a far pole in the mid town, and out of frame
    far_pole = cam.project(np.array([[-8.0, float(terrain_y(-8, 96)) + 11.0, 96.0]]))[0][0]
    wires = []
    for k, (x, y) in enumerate(tops[0]):
        tgt = far_pole + [(k - 1.5) * 5.0, 0]
        wires.append(catenary((x, y), tgt, 120 + 18 * k))
        wires.append(catenary((x, y), (CW + 300, y - 140 + 25 * k), 60))
    for k, (x, y) in enumerate(tops[1]):
        wires.append(catenary((x, y), (-500, 120 + 30 * k), 260 + 25 * k))
    for w_ in wires:
        stroke(P, [w_], 2.2, C("#3B3F4C"), 0.92)
    # far pole (tiny, in the mid town) so the wires land somewhere
    fp_base = cam.project(np.array([[-8.0, float(terrain_y(-8, 96)) + 0.5, 96.0]]))[0][0]
    stroke(P, [np.array([fp_base, far_pole])], 3.0, light.fog(C("#6A625C"), 96), 1.0)
    stroke(P, [np.array([far_pole + [-14, 4], far_pole + [14, 4]])], 2.0, light.fog(C("#6A625C"), 96), 1.0)
    pole = P.rgba()
    pole = fx.dof_blur(pole, 0.8)

    # ---- cherry branch (top-left), out of focus
    B = Layer(CH, CW)
    br = paint.wobble(np.array([[-90, 60], [180, 150], [430, 205], [700, 190], [900, 150]]), 7, 120, "fgb2")
    stroke(B, [br], 1.0, C("#3A2C31"), 1.0, widths=[np.linspace(36, 10, len(br))])
    tw_ = [paint.wobble(np.array([[250, 165], [330, 290], [380, 380]]), 4, 60, "t1"),
           paint.wobble(np.array([[520, 205], [620, 120], [680, 40]]), 4, 60, "t2"),
           paint.wobble(np.array([[690, 190], [790, 280], [860, 315]]), 4, 60, "t3"),
           paint.wobble(np.array([[110, 120], [150, 240], [128, 320]]), 4, 60, "t4")]
    stroke(B, tw_, 11, C("#43343A"), 1.0)
    clumps = [(150, 120, 92), (330, 265, 76), (390, 390, 58), (600, 185, 90), (690, 70, 66), (95, 300, 66),
              (860, 300, 60), (790, 175, 56), (250, 45, 58), (480, 300, 44)]
    for i, (x, y, rad) in enumerate(clumps):
        bl = paint.crown_blobs(x, y, rad, rad * 0.8, ("fgc2", i), n=34, rmin=0.14, rmax=0.30, flat_bottom=0.1)
        trgb, mk, tone, bb = paint.clump_local(bl, PAL_CHERRY, ("fgc2", i), light=LIGHT2D, edge_rough=3, edge_scale=6)
        dab = paint.Brush(13, 8, seed=("fgd2", i), dry=0.3)
        lay = trgb.copy()
        paint.brush_pass(lay, trgb, (mk > 0.3).astype(F32), dab, ("fgdp2", i), density=1.3, angle=-0.6, angle_jitter=1.2,
                         val_jitter=0.05, temp_jitter=0.02, opacity=(0.85, 1.0))
        composite_local(B, lay, mk, bb)
    rfl = core.rng("fgfl2")
    for k in range(46):
        i = int(rfl.integers(0, len(clumps))); x, y, rad = clumps[i]
        a = rfl.uniform(0, 2 * np.pi); dd_ = rad * rfl.uniform(0.75, 1.05)
        fx_, fy_ = x + math.cos(a) * dd_, y + math.sin(a) * dd_ * 0.8
        fr = rfl.uniform(7, 12)
        tt = np.linspace(0, 2 * np.pi, 40)
        rr_ = fr * (0.75 + 0.25 * np.abs(np.cos(2.5 * tt)))
        fill(B, np.stack([fx_ + np.cos(tt) * rr_, fy_ + np.sin(tt) * rr_], 1), PAL_CHERRY[3] if rfl.uniform() < 0.6 else PAL_CHERRY[2])
        fill(B, np.stack([fx_ + np.cos(tt) * fr * 0.25, fy_ + np.sin(tt) * fr * 0.25], 1), C("#C96A86"), 0.9, cover=False)
    branch = fx.dof_blur(B.rgba(), 6.0)
    out = core.over(np.zeros((CH, CW, 4), F32), pole)
    out = core.over(out, branch)
    return out


def concrete_like(wm, hm, ppm, base, seed):
    tw = int(np.clip(wm * ppm, 4, 2400)); th = int(np.clip(hm * ppm, 4, 2400))
    t = paint.concrete_tex((th, tw), seed, base, amt=0.05)
    wear = np.clip(1.0 - np.abs(np.linspace(-1, 1, tw, dtype=F32)) * 1.2, 0, 1)[None, :]
    t = t * (1.0 + 0.05 * wear)[..., None]
    t[:max(1, int(0.03 * ppm))] *= 1.12
    return np.clip(t, 0, 1).astype(F32)


def catenary(p0, p1, sag, n=70):
    t = np.linspace(0, 1, n)
    x = p0[0] + (p1[0] - p0[0]) * t
    y = p0[1] + (p1[1] - p0[1]) * t + sag * 4 * t * (1 - t)
    return np.stack([x, y], 1)


# --------------------------------------------------------------- S01 camera

def view_params(layout, t):
    """t 0..1 -> (cx, cy, zoom, dolly_m).  Slow in / slow out push toward the robot's house
    with a slight downward drift (BIBLE S01: 寄り＋少し下へ振る)."""
    t = float(np.clip(t, 0, 1))
    e = t * t * (3 - 2 * t)
    e = e ** 1.1 if e > 0 else 0.0
    pi = layout["push_in"]
    hc = layout["robot_house_center_px"]
    W0, H0 = layout["canvas"]
    z0, z1 = pi["start_zoom"], pi["end_zoom"]
    zoom = z0 * (z1 / z0) ** e
    D = pi["dolly_m"] * e
    # end framing: house a little right of centre, a little below centre
    s_near = layout["layer_depth_m"]["town_near"] / (layout["layer_depth_m"]["town_near"] - pi["dolly_m"])
    ppx, ppy = W0 / 2, layout["horizon_y"]
    hx = ppx + (hc[0] - ppx) * s_near
    hy = ppy + (hc[1] - ppy) * s_near
    ex = hx - 0.08 * core.W / z1
    ey = hy - 0.06 * core.H / z1
    cx = W0 / 2 + (ex - W0 / 2) * e
    cy = H0 / 2 + (ey - H0 / 2) * e
    # keep the view inside the canvas
    hwv, hhv = core.W / zoom / 2, core.H / zoom / 2
    cx = float(np.clip(cx, hwv, W0 - hwv)); cy = float(np.clip(cy, hhv, H0 - hhv))
    return cx, cy, zoom, D


def render_view(L, layout, t, out_wh=(core.W, core.H), override=None):
    """override: {layer_name: replacement array} for this frame (e.g. the far layer with the
    animated sea shimmer added)."""
    cx, cy, zoom, D = view_params(layout, t)
    W0 = layout["canvas"][0]
    ppx, ppy = W0 / 2, layout["horizon_y"]
    V = np.vstack([core.view_matrix(cx, cy, zoom, out_wh), [0, 0, 1]])
    out = None
    for name in layout["layer_order"]:
        lay = L[name] if not override or name not in override else override[name]
        Zl = layout["layer_depth_m"][name]
        s = Zl / max(Zl - D, 1e-3) if Zl < 1e8 else 1.0
        M1 = np.array([[s, 0, ppx * (1 - s)], [0, s, ppy * (1 - s)], [0, 0, 1]])
        M = (V @ M1)[:2]
        if lay.shape[-1] == 3:
            out = core.warp_affine(lay, M, out_wh, "linear", "edge")
        else:
            w = core.warp_affine(lay, M, out_wh, "linear", "transparent")
            out = core.over(out, w)
    return out


def load(name):
    L = paint.load_layers(name)
    layout = L.pop("layout")
    return L, layout




# ============================================================ stairs_summer (S07a, side view)
#
# The stone stairway is seen from the side: the camera stands level with it (slightly above,
# pitch 9 deg) and looks across it, so the steps descend from the upper left to the lower right
# as a zigzag.  Near layer = a near-orthographic painting with exactly the projection of
# lib.robot.Camera(yaw=0, pitch=9, scale=360):
#     canvas = (OX + S*x, OY - S*(y*cos p - z*sin p)),  x along the stairs (m), y up, z toward
#     the camera,
# so the robot drops onto the treads without any fitting.  Behind the fence: the town (mid,
# pinhole, Z < 150 m) and far town + sea + sky + cumulonimbus (far).  Sun: upper right and a
# little behind the stairs -> lit tread tops, camera-facing faces in shade, hard shadows of the
# fence boards / pole / tree falling left and toward the camera.

PAL_SUMMER = [C("#1C3A2C"), C("#2D5C34"), C("#4F873E"), C("#97C257")]
PAL_SUMMER_D = [C("#17302C"), C("#244A36"), C("#3B6D3E"), C("#719F4C")]
NW_, NH_ = 3360, 1720                 # near canvas
S7_S = 360.0                          # px per metre (robot 1.14 m -> ~410 px)
S7_P = 9.0                            # camera pitch (deg, looking down)
S7_CP, S7_SP = math.cos(math.radians(S7_P)), math.sin(math.radians(S7_P))
S7_OX, S7_OY = 60.0, 700.0            # canvas px of world (0, 0, 0)
S7_T, S7_R, S7_W = 0.32, 0.10, 1.5    # tread, rise, width (m): low old steps (the robot's legs are 0.2 m)
S7_ZN, S7_ZF = 0.75, -0.75            # near / far edge of the treads
S7_ZFE = -0.80                        # fence plane
S7_N = 34
S7_SUN = nz((0.66, 0.70, -0.28))      # toward the sun (world)
S7_SH = np.array([-S7_SUN[0] / S7_SUN[1], -S7_SUN[2] / S7_SUN[1]])   # shadow (dx, dz) per m of height
S7_LIGHT2D = (0.70, -0.66, 0.10)      # image-space light for painted foliage
MW_, MH_ = 2400, 1460                 # mid canvas (town Z < 150)
FW_, FH_ = 2200, 1300                 # far canvas (sky, sea, far town)
S7_PAR = dict(far=0.06, mid=0.30, near=1.0)
S7_BASE = dict(far=(1060.0, 650.0), mid=(1000.0, 650.0))       # layer canvas point at the frame centre, t=0
S7_PAN = ((960.0, 593.0), (2260.0, 1107.0))                     # near canvas point at the frame centre
S7_HOR_SCREEN = 400.0                 # horizon on screen at t=0
S7_TOWN_F = 1400.0
S7_TOWN_CX_SCREEN = 1100.0
S7_POLE = dict(x=3.9, z=-1.30, w=0.28, top_above=9.0)
S7_TREES = [dict(x=1.05, z=-2.6, cy=1.18, r=1.45, trunk_w=0.30, seed="tA"),
            dict(x=8.0, z=-3.6, cy=-0.50, r=1.55, trunk_w=0.32, seed="tB")]
SKY7_TOP, SKY7_HOR, SEA7 = "#4FA3E0", "#BFE3F5", "#3F86C4"


def s7_px(x, y, z=0.0):
    """World (m) -> near canvas px.  Scalars -> (2,), arrays -> (..., 2)."""
    x = np.asarray(x, np.float64); y = np.asarray(y, np.float64); z = np.asarray(z, np.float64)
    X, Y = np.broadcast_arrays(S7_OX + S7_S * x, S7_OY - S7_S * (y * S7_CP - z * S7_SP))
    return np.stack([X, Y], -1)


def s7_tread(k):
    """(x0, x1, y_top) of tread k (k = 0 at world x 0; negative k continue up to the left)."""
    return k * S7_T, (k + 1) * S7_T, -k * S7_R


def s7_yt(x):
    return -np.floor(np.asarray(x, np.float64) / S7_T) * S7_R


def s7_rail_y(x, h):
    """Height of a line parallel to the stair slope, h above the middle of each tread."""
    return -(np.asarray(x, np.float64) / S7_T - 0.5) * S7_R + h


def s7_sun_ratio(light, n):
    a = np.array([0.7, 0.7, 0.7], F32)
    return (light.col(a, n, 0.0, occl=0.0) / np.maximum(light.col(a, n, 0.0), 1e-4)).astype(F32)


def s7_fence():
    boards, posts = [], []
    for k in range(-2, S7_N + 2):
        x0, x1, yt = s7_tread(k)
        rb = core.rng("fboard", k)
        for j in range(2):
            if rb.uniform() < 0.08:
                continue                          # a missing board
            bx = x0 + (j + 0.5) * S7_T / 2 + rb.uniform(-0.015, 0.015)
            top = float(s7_rail_y(bx, 0.80)) + rb.uniform(-0.035, 0.02)
            if rb.uniform() < 0.07:
                top -= rb.uniform(0.12, 0.28)     # a broken board
            boards.append(dict(x=bx, w=0.078 * rb.uniform(0.9, 1.1), y0=yt - 0.05, y1=top,
                               tone=rb.uniform(0.84, 1.12), seed=(k, j)))
        if k % 5 == 0:
            px = x0 + 0.03
            posts.append(dict(x=px, w=0.11, y0=yt - 0.08, y1=float(s7_rail_y(px, 0.93)), tone=0.8, seed=(k, 9)))
    rails = [dict(h=0.34, t=0.055), dict(h=0.70, t=0.06)]
    return boards, posts, rails


def _vseg_shadow(xc, w, ya, yb, z, yt):
    """Shadow of a thin vertical board (width along x) from height ya..yb onto the plane y=yt."""
    dx, dz = S7_SH
    h0, h1 = max(ya, yt) - yt, yb - yt
    if h1 <= 0.0:
        return None
    return np.array([[xc - w / 2 + dx * h0, z + dz * h0], [xc + w / 2 + dx * h0, z + dz * h0],
                     [xc + w / 2 + dx * h1, z + dz * h1], [xc - w / 2 + dx * h1, z + dz * h1]])


def s7_tread_shadows(k, fence):
    """World (x, z) polygons of the cast shadows on tread k (fence, pole) + crown ellipses."""
    x0, x1, yt = s7_tread(k)
    dx, dz = S7_SH
    boards, posts, rails = fence
    polys = []
    for b in boards + posts:
        if x0 - 0.1 < b["x"] < x1 + 1.4:
            p = _vseg_shadow(b["x"], b["w"], b["y0"], b["y1"], S7_ZFE, yt)
            if p is not None:
                polys.append(p)
    for r in rails:
        xs = np.array([x0 - 0.3, x1 + 1.4])
        ya = s7_rail_y(xs, r["h"] - r["t"] / 2) - yt
        yb = s7_rail_y(xs, r["h"] + r["t"] / 2) - yt
        z = S7_ZFE + 0.03
        polys.append(np.array([[xs[0] + dx * ya[0], z + dz * ya[0]], [xs[1] + dx * ya[1], z + dz * ya[1]],
                               [xs[1] + dx * yb[1], z + dz * yb[1]], [xs[0] + dx * yb[0], z + dz * yb[0]]]))
    # the pole (round: base edge perpendicular to the shadow direction)
    pl = S7_POLE
    d = np.array([dx, dz]); L = np.linalg.norm(d); u = d / L; perp = np.array([-u[1], u[0]])
    h1 = (s7_yt(pl["x"]) + pl["top_above"]) - yt
    if h1 > 0:
        b0 = np.array([pl["x"], pl["z"]])
        polys.append(np.array([b0 - perp * pl["w"] / 2, b0 + perp * pl["w"] / 2,
                               b0 + perp * pl["w"] / 2 + d * h1, b0 - perp * pl["w"] / 2 + d * h1]))
    crowns = []
    for tr in S7_TREES:
        h = tr["cy"] - yt
        if h <= 0:
            continue
        crowns.append((tr["x"] + dx * h, tr["z"] + dz * h, tr["r"], tr["seed"]))
    return polys, crowns


def _crown_shadow_mask(hw, X0, Y0, yt, crowns):
    """Raster (local) of tree crown shadows on a tread plane: lumpy ellipses with sun flecks."""
    m = np.zeros(hw, F32)
    if not crowns:
        return m
    yy, xx = np.mgrid[0:hw[0], 0:hw[1]].astype(F32)
    xw = (xx + X0 + 0.5 - S7_OX) / S7_S
    zw = ((yy + Y0 + 0.5 - S7_OY) / S7_S + yt * S7_CP) / S7_SP
    dx, dz = S7_SH
    u = np.array([dx, dz]) / np.hypot(dx, dz)
    el = 1.0 / S7_SUN[1]
    for (cx, cz, r, sd) in crowns:
        ax = (xw - cx) * u[0] + (zw - cz) * u[1]
        ay = -(xw - cx) * u[1] + (zw - cz) * u[0]
        rr = np.sqrt((ax / (r * el)) ** 2 + (ay / r) ** 2)
        n1 = paint.noise(hw, 26, ("cshn", sd, int(Y0)), 3)
        m = np.maximum(m, np.clip((1.0 - rr + n1 * 0.22) * 9.0, 0, 1))
    fl = paint.noise(hw, 7.0, ("fleck", int(X0), int(Y0)), 2)
    flecks = np.clip((fl - 0.36) * 9.0, 0, 1)
    return m * (1 - flecks)


def _voronoi_stones(hw, cell, seed, jitter=0.45, squash=0.62):
    """Field stones (nozura-zumi): cell id, distance to the joint, position inside the stone."""
    from scipy.spatial import cKDTree
    Hh, Ww = hw
    r = core.rng("vstones", seed)
    gy = np.arange(-cell, Hh + cell, cell * squash)
    pts = []
    for i, yv in enumerate(gy):
        off = (i % 2) * 0.5 * cell
        for xv in np.arange(-cell + off, Ww + cell, cell):
            pts.append((xv + r.uniform(-jitter, jitter) * cell * r.uniform(0.6, 1.4),
                        yv + r.uniform(-jitter, jitter) * cell * squash))
    pts = np.array(pts, np.float64)
    tree = cKDTree(pts * np.array([1.0, 1.0 / squash]))
    out_c = np.empty(hw, np.int32); out_j = np.empty(hw, F32); out_r = np.empty(hw, F32)
    for y0 in range(0, Hh, 256):
        y1 = min(Hh, y0 + 256)
        yy, xx = np.mgrid[y0:y1, 0:Ww]
        q = np.stack([xx.ravel() + 0.5, (yy.ravel() + 0.5) / squash], 1)
        d, idx = tree.query(q, k=2)
        out_c[y0:y1] = idx[:, 0].reshape(y1 - y0, Ww)
        out_j[y0:y1] = (d[:, 1] - d[:, 0]).reshape(y1 - y0, Ww) * squash
        out_r[y0:y1] = ((yy + 0.5) - pts[idx[:, 0], 1].reshape(y1 - y0, Ww)) / (cell * squash)
    return out_c, out_j, out_r, len(pts)


def paint_stairs_near(light, verbose=True):
    """Near layer.  Back to front: trees + pole behind the fence, fence, treads (+ cast shadows),
    step ends (zigzag), field-stone wall, grass verge, weeds.  Returns (rgba, tread_sun, info)."""
    H_, W_ = NH_, NW_
    Lr = Layer(H_, W_)
    from . import summer as SU
    rg = core.rng("s7near")
    zN, zF = S7_ZN, S7_ZF
    up_ratio = s7_sun_ratio(light, (0, 1, 0))

    def lit(alb, n):
        return light.col(C(alb) if isinstance(alb, str) else np.asarray(alb, F32), n, 0.0)

    # ---------------------------------------------- trees (behind the fence)
    trunk_pal = [C("#25242C"), C("#3E3638"), C("#5E5048"), C("#9A8468")]
    for tr in S7_TREES:
        gy = float(s7_yt(tr["x"])) - 0.7
        base = s7_px(tr["x"], gy, tr["z"])
        top = s7_px(tr["x"] + 0.25, tr["cy"], tr["z"])
        mid = base + (top - base) * 0.55 + np.array([-18.0, 0.0])
        w0 = tr["trunk_w"] * S7_S
        SU.paint_tubes((H_, W_), [(np.array([base, mid, top]), np.array([w0, w0 * 0.82, w0 * 0.6]))],
                       (0.66, -0.70, -0.20), trunk_pal, seed=("s7trunk", tr["seed"]), rgb=Lr.rgb, alpha=Lr.a)
        # two limbs into the crown
        for j, (ang, ln) in enumerate(((-0.9, 0.55), (0.8, 0.5))):
            p0 = base + (top - base) * 0.75
            p1 = p0 + np.array([math.sin(ang), -math.cos(ang)]) * ln * S7_S
            SU.paint_tubes((H_, W_), [(np.array([p0, (p0 + p1) / 2 + [0, -10], p1]), np.array([w0 * 0.45, w0 * 0.34, w0 * 0.22]))],
                           (0.66, -0.70, -0.20), trunk_pal, seed=("s7limb", tr["seed"], j), rgb=Lr.rgb, alpha=Lr.a)
        cpx = s7_px(tr["x"] + 0.25, tr["cy"], tr["z"])
        R_ = tr["r"] * S7_S
        rt = core.rng("s7crown", tr["seed"])
        for j in range(9):
            ang = 2 * math.pi * j / 9 + rt.uniform(-0.3, 0.3)
            dd = R_ * rt.uniform(0.35, 0.62)
            tree_clump(Lr, cpx[0] + math.cos(ang) * dd * 1.15, cpx[1] + math.sin(ang) * dd * 0.62,
                       R_ * rt.uniform(0.40, 0.55), PAL_SUMMER_D if math.sin(ang) > 0.2 else PAL_SUMMER,
                       ("s7cr", tr["seed"], j), light=S7_LIGHT2D, flat=0.15, squash=0.8)
        tree_clump(Lr, cpx[0] + R_ * 0.08, cpx[1] - R_ * 0.12, R_ * 0.62, PAL_SUMMER, ("s7crc", tr["seed"]),
                   light=S7_LIGHT2D, flat=0.2, squash=0.82)
    # ---------------------------------------------- utility pole (behind the fence) + wires
    pl = S7_POLE
    gy = float(s7_yt(pl["x"])) - 1.0
    pb = s7_px(pl["x"], gy, pl["z"])
    ptop = s7_px(pl["x"], float(s7_yt(pl["x"])) + pl["top_above"], pl["z"])
    pw = pl["w"] * S7_S
    wood = C("#6A5848")
    poly = np.array([pb + [-pw / 2, 0], ptop + [-pw * 0.40, 0], ptop + [pw * 0.40, 0], pb + [pw / 2, 0]])
    bb = fill(Lr, poly, lit(wood, (0, 0, 1)))
    if bb is not None:
        x0, y0, x1, y1 = bb
        m = paint.poly_mask((y1 - y0, x1 - x0), [poly - [x0, y0]])
        xs = np.arange(x0, x1, dtype=F32)[None, :] + 0.5
        ys = np.arange(y0, y1, dtype=F32)[:, None] + 0.5
        tt = np.clip((ys - pb[1]) / (ptop[1] - pb[1]), 0, 1)
        cxl = pb[0] + (ptop[0] - pb[0]) * tt
        wl = (pw / 2) + (pw * 0.40 - pw / 2) * tt
        rel = np.clip((xs - cxl) / np.maximum(wl, 1), -1, 1)
        sh_c = lit(wood, (0, 0, 1))
        rim = np.clip(lit(wood * 1.25, (1, 0.25, -0.3)), 0, 1)
        col = sh_c[None, None, :] * (1 + 0.10 * (rel[..., None] < -0.6))
        col = np.where((rel > 0.55)[..., None], rim[None, None, :], col)
        g = paint.streaks((y1 - y0, x1 - x0), 260, 2.5, 90.0, "s7pole", 2)
        col = col * (1 + g / (g.std() + 1e-6) * 0.04)[..., None]
        # a tin plate with the pole number + a rusty band
        Lr.rgb[y0:y1, x0:x1] += (col - Lr.rgb[y0:y1, x0:x1]) * m[..., None]
    plate_y = s7_px(pl["x"], float(s7_yt(pl["x"])) + 1.9, pl["z"])
    fill(Lr, np.array([plate_y + [-pw * 0.42, -26], plate_y + [pw * 0.42, -26], plate_y + [pw * 0.42, 26], plate_y + [-pw * 0.42, 26]]),
         lit(C("#C8C2AE"), (0, 0, 1)) * 1.2)
    for yy_ in (-12, 0, 12):
        stroke(Lr, [np.array([plate_y + [-pw * 0.28, yy_], plate_y + [pw * 0.2, yy_]])], 3.0, C("#3A4A6A"), 0.8)
    arm_y = ptop[1] + 120
    arm = np.array([[ptop[0] - 250, arm_y - 12], [ptop[0] + 240, arm_y - 14], [ptop[0] + 240, arm_y + 12], [ptop[0] - 250, arm_y + 14]])
    fill(Lr, arm, lit(C("#4A3C34"), (0, 0, 1)))
    stroke(Lr, [arm[[0, 1]] + [0, -1]], 3.0, np.clip(lit(C("#9A8670"), (0, 1, 0)), 0, 1), 0.9)
    tips = []
    for sx in (-210, -80, 70, 200):
        ins = np.array([[ptop[0] + sx - 9, arm_y - 12], [ptop[0] + sx + 9, arm_y - 12], [ptop[0] + sx + 7, arm_y - 42], [ptop[0] + sx - 7, arm_y - 42]])
        fill(Lr, ins, lit(C("#E6E2D8"), (0.5, 0.4, -0.2)) * 1.1)
        stroke(Lr, [ins[[1, 2]]], 2.0, np.clip(lit(C("#FFFFFF"), (1, 0.3, 0)), 0, 1), 0.9)
        tips.append((ptop[0] + sx, arm_y - 42))
    for k_, (x, y) in enumerate(tips):
        stroke(Lr, [catenary((x, y), (-500, y + 330 + 24 * k_), 110 + 18 * k_)], 2.6, C("#2F3440"), 0.92)
        stroke(Lr, [catenary((x, y), (W_ + 500, y + 700 + 30 * k_), 150 + 12 * k_)], 2.6, C("#2F3440"), 0.92)

    # ---------------------------------------------- the old fence along the far edge
    fence = s7_fence()
    boards, posts, rails = fence
    fwood = C("#8C8170")
    for b in boards:
        q = s7_px(np.array([b["x"], b["x"]]), np.array([b["y0"], b["y1"]]), S7_ZFE)
        bw = b["w"] * S7_S
        base_c = lit(fwood * b["tone"], (0, 0, 1))
        poly = np.array([q[0] + [-bw / 2, 0], q[1] + [-bw / 2, 0], q[1] + [bw / 2, 0], q[0] + [bw / 2, 0]])
        bb = fill(Lr, poly, base_c)
        if bb is not None:
            x0, y0, x1, y1 = bb
            m = paint.poly_mask((y1 - y0, x1 - x0), [poly - [x0, y0]])
            g = paint.streaks((y1 - y0, x1 - x0), 90, 1.6, 90.0, ("fb", b["seed"]), 2)
            vv = (np.arange(y1 - y0, dtype=F32)[:, None] / max(1, y1 - y0))
            col = base_c * (1 + g[..., None] / (g.std() + 1e-6) * 0.06) * (0.94 + 0.10 * vv)[..., None]
            col = col + (lit(C("#5D6B43"), (0, 0, 1)) - col) * (np.clip(vv * 3 - 2.2, 0, 1) * 0.5)[..., None]   # damp, green foot
            Lr.rgb[y0:y1, x0:x1] += (col - Lr.rgb[y0:y1, x0:x1]) * m[..., None]
        stroke(Lr, [np.array([q[0] + [bw * 0.42, 0], q[1] + [bw * 0.42, 0]])], max(1.6, bw * 0.13),
               np.clip(lit(fwood * 1.35, (1, 0.3, -0.2)), 0, 1), 0.9)             # sunlit right edge
        stroke(Lr, [np.array([q[1] + [-bw / 2, 0], q[1] + [bw / 2, 0]])], 2.4,
               np.clip(lit(fwood * 1.3, (0.3, 1, 0)), 0, 1), 0.95)                 # end grain catching the sun
    for r in rails:
        xs = np.linspace(-1.0, S7_N * S7_T + 1.0, 60)
        q = s7_px(xs, s7_rail_y(xs, r["h"]), S7_ZFE + 0.03)
        stroke(Lr, [paint.wobble(q, 0.8, 200, ("rail", r["h"]))], r["t"] * S7_S * 0.9, lit(fwood * 0.82, (0, 0, 1)), 1.0)
        stroke(Lr, [q + [0, -r["t"] * S7_S * 0.38]], 2.6, np.clip(lit(fwood * 1.35, (0.2, 1, 0)), 0, 1), 0.95)
    for p_ in posts:
        q = s7_px(np.array([p_["x"], p_["x"]]), np.array([p_["y0"], p_["y1"]]), S7_ZFE + 0.05)
        pw_ = p_["w"] * S7_S
        stroke(Lr, [q], pw_, lit(fwood * 0.72, (0, 0, 1)), 1.0)
        stroke(Lr, [q + [pw_ * 0.40, 0]], pw_ * 0.18, np.clip(lit(fwood * 1.3, (1, 0.3, -0.2)), 0, 1), 0.9)
        cap = np.array([q[1] + [-pw_ * 0.6, 4], q[1] + [pw_ * 0.6, 4], q[1] + [pw_ * 0.5, -10], q[1] + [-pw_ * 0.5, -10]])
        fill(Lr, cap, np.clip(lit(fwood * 1.1, (0.2, 1, 0)), 0, 1))

    # ---------------------------------------------- treads + their cast shadows
    tread_sun = np.zeros((H_, W_), F32)
    tread_alb = C("#A89A80")
    for k in range(-2, S7_N):
        x0_, x1_, yt = s7_tread(k)
        q = s7_px(np.array([x0_, x1_, x1_, x0_]), np.full(4, yt), np.array([zF, zF, zN, zN]))
        rk = core.rng("tread7", k)
        base = lit(tread_alb * rk.uniform(0.93, 1.05) + np.array([rk.normal(0, 0.012), 0, rk.normal(0, 0.012)], F32), (0, 1, 0))
        X0, Y0 = int(math.floor(q[:, 0].min())), int(math.floor(q[:, 1].min()))
        X1, Y1 = int(math.ceil(q[:, 0].max())) + 1, int(math.ceil(q[:, 1].max())) + 1
        xa, ya, xb, yb = max(0, X0), max(0, Y0), min(W_, X1), min(H_, Y1)
        if xb <= xa or yb <= ya:
            continue
        hh_, ww_ = Y1 - Y0, X1 - X0
        m = paint.poly_mask((hh_, ww_), [q - [X0, Y0]])
        n1 = paint.noise((hh_, ww_), 12, ("tn7", k), 3)
        n2 = paint.noise((hh_, ww_), 4, ("tn7b", k), 2)
        vv = (np.arange(hh_, dtype=F32)[:, None] + 0.5) / hh_          # 0 far edge .. 1 near edge
        uu = (np.arange(ww_, dtype=F32)[None, :] + 0.5) / ww_          # 0 back (riser above) .. 1 nosing
        spk = core.rng("spk", k).normal(0, 1, (hh_, ww_)).astype(F32)
        spk = cv2.GaussianBlur(spk, (0, 0), 0.7)
        col = base * (1 + (n1 * 0.06 + n2 * 0.035 + spk * 0.05))[..., None]
        worn = np.exp(-((vv - 0.52) / 0.22) ** 2) * 0.05               # foot-worn, lighter middle
        col = col * (1 + worn)[..., None]
        dirt = np.clip(1 - vv * 4.0, 0, 1) * np.clip(n1 + 0.6, 0, 1)    # dirt + moss at the fence foot
        col += (lit(C("#6F7F4A"), (0, 1, 0)) - col) * (dirt * 0.45)[..., None]
        back = np.clip(1 - uu * 7.0, 0, 1) * 0.10                       # dark joint against the riser above
        col *= (1 - back)[..., None]
        # one crack with a little moss on some treads
        cr = np.zeros((hh_, ww_), np.uint8)
        if rk.uniform() < 0.45:
            c0 = np.array([rk.uniform(0.2, 0.8) * ww_, 0.0])
            pts = [c0]
            for i in range(5):
                pts.append(pts[-1] + np.array([rk.normal(0, ww_ * 0.08), hh_ / 5.0]))
            cv2.polylines(cr, [np.array(pts, np.float64).astype(np.int32)], False, 255, 1, cv2.LINE_AA)
            crf = cr.astype(F32) / 255.0
            col = col * (1 - 0.45 * crf)[..., None]
            mossc = cv2.GaussianBlur(crf, (0, 0), 2.0) * np.clip(n2 + 0.3, 0, 1)
            col += (lit(C("#5A7A3A"), (0, 1, 0)) - col) * (np.clip(mossc * 2.5, 0, 1) * 0.6)[..., None]
        # cast shadows
        polys, crowns = s7_tread_shadows(k, fence)
        sm = np.zeros((hh_, ww_), np.uint8)
        for pz in polys:
            cpx_ = s7_px(pz[:, 0], np.full(len(pz), yt), pz[:, 1]) - [X0, Y0]
            cv2.fillPoly(sm, [np.round(cpx_ * 16).astype(np.int32)], 255, cv2.LINE_AA, shift=4)
        smf = sm.astype(F32) / 255.0
        smf = np.maximum(smf, _crown_shadow_mask((hh_, ww_), X0, Y0, yt, crowns))
        smf = cv2.GaussianBlur(smf, (0, 0), 0.6)
        col = col * (1 - smf[..., None] * (1 - up_ratio))
        sl = (slice(ya - Y0, yb - Y0), slice(xa - X0, xb - X0))
        Lr.rgb[ya:yb, xa:xb] += (col[sl] - Lr.rgb[ya:yb, xa:xb]) * m[sl][..., None]
        Lr.a[ya:yb, xa:xb] = np.maximum(Lr.a[ya:yb, xa:xb], m[sl])
        tread_sun[ya:yb, xa:xb] = np.maximum(tread_sun[ya:yb, xa:xb], (m * (1 - smf))[sl])
        # nosing highlight along the near edge (chipped)
        ne = s7_px(np.linspace(x0_ + 0.01, x1_ - 0.005, 8), np.full(8, yt), np.full(8, zN))
        stroke(Lr, [paint.wobble(ne, 0.5, 30, ("nose", k))], 3.2,
               np.clip(lit(tread_alb * 1.22, (0.2, 1, 0.4)) + 0.02, 0, 1), 0.95)
    # ---------------------------------------------- step ends (the zigzag profile)
    end_alb = C("#A9A08E")
    for k in range(-2, S7_N):
        x0_, x1_, yt = s7_tread(k)
        rk = core.rng("blk7", k)
        bot_ = yt - S7_R - 0.06
        q = s7_px(np.array([x0_, x1_, x1_, x0_]), np.array([yt, yt, bot_, bot_]), np.full(4, zN))
        sh_c = light.col(end_alb * rk.uniform(0.9, 1.06), (0, 0, 1), 0.0)
        bb = fill(Lr, q, sh_c)
        if bb is not None:
            x0, y0, x1, y1 = bb
            hh_, ww_ = y1 - y0, x1 - x0
            m = paint.poly_mask((hh_, ww_), [q - [x0, y0]])
            n1 = paint.noise((hh_, ww_), 9, ("bk7", k), 3)
            vv = (np.arange(hh_, dtype=F32)[:, None] + 0.5) / hh_
            uu = (np.arange(ww_, dtype=F32)[None, :] + 0.5) / ww_
            col = sh_c * (1 + n1[..., None] * 0.07)
            col = col * (0.90 + 0.10 * vv)[..., None] + np.array([0.030, 0.016, -0.004], F32) * (vv ** 2)[..., None]  # warm bounce
            mz = np.clip(paint.noise((hh_, ww_), 5, ("bm7", k), 2) * 2.5 + 0.1, 0, 1)
            corner = np.clip(1 - uu * 2.0, 0, 1) * np.clip(vv * 1.8 - 0.6, 0, 1)
            col += (light.col(C("#4C6A36"), (0, 0, 1), 0) - col) * (corner * mz * 0.75)[..., None]
            Lr.rgb[y0:y1, x0:x1] += (col - Lr.rgb[y0:y1, x0:x1]) * m[..., None]
        for j in range(int(rk.integers(0, 3))):
            sx = x0_ + rk.uniform(0.05, S7_T - 0.05)
            crk = np.array([[sx, yt - 0.01], [sx + rk.uniform(-0.03, 0.03), yt - S7_R * rk.uniform(0.3, 0.6)],
                            [sx + rk.uniform(-0.05, 0.05), bot_ + 0.02]])
            stroke(Lr, [paint.wobble(s7_px(crk[:, 0], crk[:, 1], zN), 1.0, 10, ("crk", k, j))], 1.3, sh_c * 0.55, 0.85)
        # the riser corner catches the sun (the riser faces +x)
        rq = s7_px(np.array([x1_ - 0.004, x1_ - 0.004]), np.array([yt - 0.01, yt - S7_R + 0.01]), np.full(2, zN))
        stroke(Lr, [rq], 2.4, np.clip(lit(end_alb * 1.15, (1, 0, 0)), 0, 1), 0.9)
        cc = s7_px(np.array([x1_ - 0.035, x1_, x1_]), np.array([yt, yt, yt - 0.045]), np.full(3, zN))
        fill(Lr, cc, np.clip(lit(tread_alb, (0.6, 0.8, 0.0)), 0, 1), 0.85)
        jq = s7_px(np.array([x0_, x1_]), np.array([yt - 0.014, yt - 0.014]), np.full(2, zN))
        stroke(Lr, [jq], 2.0, sh_c * 0.62, 0.7)
    # ---------------------------------------------- field-stone wall under the steps
    yy, xx = np.mgrid[0:H_, 0:W_].astype(F32)
    xw = (xx + 0.5 - S7_OX) / S7_S
    top_y = s7_yt(xw) - S7_R - 0.05
    ytop_px = (S7_OY - S7_S * (top_y * S7_CP - zN * S7_SP)).astype(F32)
    base_w = s7_rail_y(xw, -1.50) + 0.07 * np.sin(xw * 1.3) + 0.04 * np.sin(xw * 3.1 + 1.0)
    ybase_px = (S7_OY - S7_S * (base_w * S7_CP - zN * S7_SP)).astype(F32)
    wall_m = np.clip(yy - ytop_px + 1.0, 0, 1) * np.clip(ybase_px - yy, 0, 1)
    cid, joint, rel_y, nst = _voronoi_stones((H_, W_), 0.23 * S7_S, "s7wall", jitter=0.42, squash=0.64)
    rs_ = core.rng("wtone")
    stone_pal = np.array([C("#B4AA95"), C("#A69E90"), C("#B9A68A"), C("#9FA39F"), C("#ABA08C")], F32)
    pick = rs_.choice(len(stone_pal), nst, p=[0.32, 0.24, 0.16, 0.14, 0.14])
    alb = stone_pal[pick] * (1.0 + rs_.normal(0, 0.075, nst)).astype(F32)[:, None]
    w_k = light.col(np.ones(3, F32), (0, 0, 1), 0.0)
    w_u = light.col(np.ones(3, F32), (0, 0.5, 0.87), 0.0)
    upper = np.clip(-rel_y * 1.6 + 0.1, 0, 1)
    pillow = np.clip(joint / (0.065 * S7_S), 0, 1) ** 0.6
    lightf = w_k[None, None, :] + (w_u - w_k)[None, None, :] * (upper * 0.85)[..., None]
    wcol = alb[cid] * lightf * (0.80 + 0.20 * pillow)[..., None]
    del cid
    jw = 0.018 * S7_S
    jt = np.clip(1.0 - joint / jw, 0, 1)
    under_j = jt * np.clip(rel_y * 2.0, 0, 1)                 # the joint under a stone is in its shade
    wcol = wcol * (1 - 0.50 * jt - 0.18 * under_j)[..., None]
    sn = paint.noise((H_, W_), 3.0, "wgrain", 2)
    wcol = wcol * (1 + 0.035 * sn)[..., None]
    mz = paint.noise((H_, W_), 20, "wmoss", 3)
    mm = np.clip(mz * 2.3 - 0.15, 0, 1) * (0.30 + 0.70 * jt)
    wcol += (light.col(C("#4E6E3A"), (0, 0.3, 1), 0) - wcol) * (mm * 0.55)[..., None]
    rel_d = np.clip((yy - ytop_px) / np.maximum(ybase_px - ytop_px, 1.0), 0, 1)
    wcol *= (1 - 0.10 * rel_d)[..., None]
    under = np.clip(1 - (yy - ytop_px) / 22.0, 0, 1)
    wcol *= (1 - 0.30 * under)[..., None]
    Lr.rgb += (wcol - Lr.rgb) * wall_m[..., None]
    Lr.a = np.maximum(Lr.a, wall_m)
    del wcol, joint, rel_y
    # ---------------------------------------------- grass verge at the wall foot (lit, faces up)
    verge = np.clip(yy - ybase_px + 1.0, 0, 1)
    g_lit = light.col(C("#6E9A44"), (0, 1, 0.1), 0.0)
    gn = paint.noise((H_, W_), 16, "verge", 3)
    gcol = g_lit[None, None, :] * (1 + 0.10 * gn)[..., None]
    dd = np.clip((yy - ybase_px) / 90.0, 0, 1)
    gcol = gcol * (0.78 + 0.22 * dd)[..., None]            # the wall's own shade line at the foot
    Lr.rgb += (gcol - Lr.rgb) * verge[..., None]
    Lr.a = np.maximum(Lr.a, verge)
    del verge, gcol, gn, dd, yy, xx
    rw = core.rng("s7weed")
    # summer grass tufts along the foot, overlapping the wall
    for j in range(520):
        x = rw.uniform(-0.3, (W_ - S7_OX) / S7_S + 0.3)
        yb_ = float(s7_rail_y(x, -1.50) + 0.07 * math.sin(x * 1.3) + 0.04 * math.sin(x * 3.1 + 1.0))
        p = s7_px(x, yb_ - rw.uniform(-0.02, 0.25), zN + 0.15)
        if not (-50 < p[1] < H_ + 50):
            continue
        for i in range(int(rw.integers(4, 9))):
            ang = -math.pi / 2 + rw.uniform(-0.7, 0.7)
            ln = rw.uniform(24, 70)
            tip = p + np.array([math.cos(ang) * ln, math.sin(ang) * ln])
            bend = (p + tip) / 2 + np.array([rw.normal(0, 6), 0.0])
            gtone = rw.uniform(0.75, 1.25)
            nrm = (0.4, 0.8, 0.2) if rw.uniform() < 0.6 else (0.0, 0.2, 1.0)
            stroke(Lr, [np.array([p, bend, tip])], rw.uniform(1.6, 3.2), np.clip(lit(C("#5E8C3C") * gtone, nrm), 0, 1), 0.95)
    for j in range(46):
        x = rw.uniform(-0.4, (W_ - S7_OX) / S7_S + 0.4)
        yb_ = float(s7_rail_y(x, -1.50))
        p = s7_px(x, yb_ + rw.uniform(-0.05, 0.25), zN + 0.4)
        tree_clump(Lr, p[0], p[1], rw.uniform(55, 120), PAL_SUMMER if j % 3 else PAL_SUMMER_D, ("s7bush", j),
                   light=S7_LIGHT2D, flat=0.35, squash=0.62)
    # weeds and small ferns in the wall joints
    for j in range(70):
        x = rw.uniform(-0.2, (W_ - S7_OX) / S7_S)
        yt = float(s7_yt(x)) - S7_R - 0.08
        y = yt - rw.uniform(0.0, 1.25) ** 1.4
        p = s7_px(x, y, zN)
        if not (0 <= p[1] < H_):
            continue
        hang = y > yt - 0.12 and rw.uniform() < 0.6               # grass hanging over the wall top
        nb = int(rw.integers(6, 13))
        for i in range(nb):
            if hang:
                ang = math.pi / 2 + rw.uniform(-0.9, 0.9)
                ln = rw.uniform(18, 46)
            else:
                ang = -math.pi / 2 + rw.uniform(-1.0, 1.0)
                ln = rw.uniform(14, 44) * (1.0 - 0.5 * abs(ang + math.pi / 2))
            tip = p + np.array([math.cos(ang) * ln, math.sin(ang) * ln])
            bend = p + (tip - p) * 0.55 + np.array([math.cos(ang) * 0, 0.0]) + np.array([rw.normal(0, 3), -abs(rw.normal(0, 4))])
            tone_ = rw.uniform(0.75, 1.25)
            nrm = (0.6, 0.6, 0.3) if rw.uniform() < 0.35 else (0.0, 0.2, 1.0)
            stroke(Lr, [np.array([p + [rw.normal(0, 3), 0], bend, tip])], rw.uniform(1.4, 2.8),
                   np.clip(lit(C("#5C8A3C") * tone_, nrm), 0, 1), 0.92)
    # gouache unifying pass
    b = paint.Brush(9, 4, seed="s7near_u", dry=0.45)
    paint.brush_pass(Lr.rgb, Lr.rgb.copy(), (Lr.a > 0.9).astype(F32), b, "s7near_up", density=0.35, angle=0.0,
                     angle_jitter=0.6, val_jitter=0.018, temp_jitter=0.01, opacity=(0.2, 0.45), sample_blur=0.8)
    info = dict(fence_h_m=0.80, pole=S7_POLE, trees=S7_TREES)
    return Lr.rgba(), tread_sun, info


def _s7_town_cam(canvas, layer):
    """Pinhole camera of the town for the far / mid canvas, aligned on screen at t=0."""
    bx, by = S7_BASE[layer]
    W0, H0 = canvas
    cx = S7_TOWN_CX_SCREEN + (bx - core.W / 2)
    cy = S7_HOR_SCREEN + (by - core.H / 2)
    return paint.Camera((0, 0, 0), 0.0, 0.0, S7_TOWN_F, cx, cy)


def _s7_gy(X, Z):
    return -30.0 - (np.asarray(Z, np.float64) - 40.0) * 0.036 + 0.8 * np.sin(np.asarray(X, np.float64) / 23.0)


S7_SHORE_Z = 560.0


def paint_town7(L, cam, light, z_from, z_to, seed, ground=True):
    W0 = L.rgb.shape[1]
    rf = core.rng("s7town", seed)
    if ground:
        for z0 in np.arange(z_from, z_to, 4.0):
            z1 = min(z_to, z0 + 4.6)
            q = np.array([[-2000, _s7_gy(0, z1), z1], [2000, _s7_gy(0, z1), z1], [2000, _s7_gy(0, z0), z0], [-2000, _s7_gy(0, z0), z0]])
            pq, de = cam.project(q)
            fill(L, pq, light.fog(C("#46603C") * 0.82, z0))
    items = []
    z = z_from + 2.0
    while z < z_to - 2:
        dz = float(np.clip(z * 0.065, 7.0, 22.0))
        xl = (0 - cam.cx - 60) * z / cam.f; xr = (W0 - cam.cx + 60) * z / cam.f
        x = xl + rf.uniform(0, 6)
        while x < xr:
            w = rf.uniform(6.5, 11.0); d = rf.uniform(5.5, 7.8)
            r_ = rf.uniform()
            if r_ < 0.83:
                items.append(("h", x + w / 2, z + rf.uniform(-dz * 0.3, dz * 0.3), w, d))
            elif r_ < 0.97:
                items.append(("t", x + w / 2, z + rf.uniform(-dz * 0.2, dz * 0.2), rf.uniform(3, 6), 0))
            x += w + rf.uniform(0.6, 3.2)
        z += dz
    items.sort(key=lambda it: -it[2])
    for k, (kind, X, Z, w, d) in enumerate(items):
        Y = float(_s7_gy(X, Z))
        if kind == "t":
            q, de = cam.project(np.array([[X, Y + w * 0.8, Z]]))
            tree_clump(L, q[0][0], q[0][1], cam.f * w * 0.5 / float(de[0]), PAL_SUMMER, ("s7mt", seed, k), light=S7_LIGHT2D,
                       haze=light.haze, haze_k=light.hazek(Z), dabs=Z < 150)
            continue
        h = _house(X, Z, Y, "gable" if rf.uniform() < 0.62 else "hip", w, d,
                   (90.0 if rf.uniform() < 0.35 else 0.0) + rf.uniform(-6, 6),
                   str(rf.choice(["blue", "blue2", "navy", "silver", "rust", "terra", "tin_red"],
                                 p=[0.28, 0.18, 0.2, 0.14, 0.08, 0.08, 0.04])),
                   str(rf.choice(["yakisugi", "cedar", "plaster", "mortar", "tin_blue"], p=[0.32, 0.22, 0.18, 0.18, 0.1])),
                   hw=2.75 if rf.uniform() < 0.75 else 5.4, seed=("s7m", seed, k), roof_k=rf.uniform(0.92, 1.08))
        house_shadow(L, cam, h, light, Y, amount=0.5)
        draw_house(L, cam, h, light, detail=1.0 if Z < 110 else 0.0)
    return L


def paint_far7(light):
    """Deep summer sky + cumulonimbus + sea + far town (Z >= 150)."""
    from . import summer as SU
    hw = (FH_, FW_)
    cam = _s7_town_cam((FW_, FH_), "far")
    hor = cam.cy
    yy, xx = np.mgrid[0:FH_, 0:FW_].astype(F32)
    t = np.clip(yy / hor, 0, 1) ** 1.6
    sky = C(SKY7_TOP) + (C(SKY7_HOR) - C(SKY7_TOP)) * t[..., None]
    sky = paint.mix(sky, C("#D9EEF8"), np.exp(-(((xx - 2150) / 900.0) ** 2 + ((yy + 100) / 700.0) ** 2)) * 0.35)
    br = paint.Brush(140, 26, "s7skyb", variants=5, angles=36, dry=0.25, taper=0.5, bend=0.06, softness=0.9)
    paint.brush_pass(sky, sky.copy(), (yy < hor + 20).astype(F32), br, "s7skyp", density=0.55, angle=-0.03,
                     angle_jitter=0.05, val_jitter=0.008, temp_jitter=0.004, sat_jitter=0.015, opacity=(0.4, 0.7), sample_blur=3)
    pal = [C("#93A3CB"), C("#A9B8D8"), C("#DCE2EF"), C("#FBF8EF")]
    base = hor - 8
    towers = [dict(x=1440, base=base, top=95, wb=250, wt=175, n=9, lean=35),
              dict(x=1690, base=base + 2, top=250, wb=190, wt=135, n=6, lean=45),
              dict(x=1190, base=base + 2, top=315, wb=165, wt=110, n=5, lean=-25),
              dict(x=1930, base=base + 3, top=370, wb=140, wt=95, n=4, lean=15),
              dict(x=850, base=base + 3, top=420, wb=130, wt=85, n=3, lean=0)]
    S = SU.cumulus_spheres("s7cb", towers, kids=((0.52, 0.36, 7), (0.50, 0.36, 3)))
    rgb, a, (x0, y0) = SU.paint_cumulus(S, "s7cbp", (0.70, -0.66, 0.05), pal, top_y=95, base_y=base,
                                        haze_rgb=C("#CFE8F4"), haze_from=base - 110, brush=(26, 10))
    SU._paste(sky, rgb, a, x0, y0)
    # a few flat fair-weather cumulus (wide and low, so they never read as balls)
    for i, (cx, cy, wd, ht) in enumerate([(250, 395, 230, 30), (560, 430, 150, 22), (2060, 175, 210, 34)]):
        tw = [dict(x=cx + dx_, base=cy + ht * 0.4, top=cy - ht * 0.6, wb=wd * 0.42, wt=wd * 0.3, n=2, lean=0)
              for dx_ in (-wd * 0.45, 0.0, wd * 0.45)]
        Sx = SU.cumulus_spheres(("s7sm", i), tw, kids=((0.5, 0.32, 5),), under=0.1)
        Sx[:, 1] = cy + (Sx[:, 1] - cy) * 0.55
        rgb, a, (x0, y0) = SU.paint_cumulus(Sx, ("s7smp", i), (0.70, -0.66, 0.05), pal, top_y=cy - ht, base_y=cy + ht * 0.5,
                                            haze_rgb=C("#CFE8F4"), haze_from=cy - ht * 0.2, brush=(18, 7))
        SU._paste(sky, rgb, a * 0.9, x0, y0)
    # sea
    d = np.clip((yy - hor) / 260.0, 0, 1)
    sea = paint.mix(np.broadcast_to(C("#93C2DE"), hw + (3,)).copy(), C(SEA7), d ** 0.45)
    sea = paint.mix(sea, C("#3478B5"), np.clip((d - 0.5) / 0.5, 0, 1) * 0.4)
    bs = paint.Brush(70, 3, seed="s7seab2", dry=0.6, taper=0.5)
    paint.brush_pass(sea, sea.copy(), (yy >= hor).astype(F32), bs, "s7seap2", density=1.2, angle=0.0,
                     angle_jitter=0.015, val_jitter=0.025, temp_jitter=0.008, opacity=(0.35, 0.7))
    rr = core.rng("s7gl")
    gm = np.zeros(hw, np.uint8)
    for i in range(1500):
        y = hor + 2 + rr.uniform(0, 1) ** 1.3 * 200
        x = rr.normal(1550, 330 + (y - hor) * 1.2)
        Lg = 2 + (y - hor) * 0.08 * rr.uniform(0.5, 1.6)
        cv2.line(gm, (int(x * 16), int(y * 16)), (int((x + Lg) * 16), int(y * 16)), 255, 1, cv2.LINE_AA, shift=4)
    glint = gm.astype(F32) / 255.0
    sea += (C("#FFFBEF") - sea) * (glint * 0.5)[..., None]
    img = np.where((yy >= hor)[..., None], sea, sky).astype(F32)
    for (x0_, x1_, pk, sd) in ((-150, 520, 34, "s7i1b"), (1840, 2350, 22, "s7i2b")):
        xs = np.arange(FW_, dtype=F32)
        tt = np.clip((xs - x0_) / (x1_ - x0_), 0, 1)
        hgt = pk * np.maximum(np.sin(np.pi * tt), 0) ** 0.7 * (1 + paint.noise((1, FW_), 90, sd, 3)[0] * 0.4)
        m = ((yy >= hor - hgt[None, :]) & (yy <= hor + 1)).astype(F32)
        img += (C("#8BB0CB") - img) * (m * 0.9)[..., None]
    # far town on the shore and below
    L = Layer(FH_, FW_)
    zs = S7_SHORE_Z
    sl, _ = cam.project(np.array([[-3000, _s7_gy(0, zs) + 0.4, zs], [3000, _s7_gy(0, zs) + 0.4, zs]]))
    fill(L, np.array([sl[0], sl[1], [sl[1][0], FH_ + 10], [sl[0][0], FH_ + 10]]), light.fog(C("#46603C") * 0.82, zs))
    stroke(L, [sl], 3.0, light.fog(C("#ECE8DC"), zs), 1.0)
    paint_town7(L, cam, light, 140.0, zs, "far", ground=True)
    b = paint.Brush(8, 3, seed="s7far_u", dry=0.45)
    paint.brush_pass(L.rgb, L.rgb.copy(), (L.a > 0.9).astype(F32), b, "s7far_up", density=0.35, angle=0.0,
                     angle_jitter=0.5, val_jitter=0.018, temp_jitter=0.01, opacity=(0.2, 0.45), sample_blur=0.8)
    img = img * (1 - L.a[..., None]) + L.rgb * L.a[..., None]
    gl = glint * (1 - L.a)
    return np.clip(img, 0, 1).astype(F32), gl.astype(F32), dict(horizon_y=float(hor), shore_y=float(sl[:, 1].mean()))


def paint_mid7(light):
    cam = _s7_town_cam((MW_, MH_), "mid")
    L = Layer(MH_, MW_)
    paint_town7(L, cam, light, 38.0, 150.0, "mid", ground=False)
    # ground only in front (Z < 100): gaps further back show the far town through
    Lg = Layer(MH_, MW_)
    for z0 in np.arange(38.0, 100.0, 3.0):
        z1 = z0 + 3.4
        q = np.array([[-900, _s7_gy(0, z1), z1], [900, _s7_gy(0, z1), z1], [900, _s7_gy(0, z0), z0], [-900, _s7_gy(0, z0), z0]])
        pq, de = cam.project(q)
        fill(Lg, pq, light.fog(C("#46603C") * 0.82, z0))
    a = L.a + Lg.a * (1 - L.a)
    rgb = (L.rgb * L.a[..., None] + Lg.rgb * (Lg.a * (1 - L.a))[..., None]) / np.maximum(a, 1e-4)[..., None]
    L.rgb, L.a = rgb.astype(F32), a.astype(F32)
    b = paint.Brush(9, 4, seed="s7mid_u", dry=0.45)
    paint.brush_pass(L.rgb, L.rgb.copy(), (L.a > 0.9).astype(F32), b, "s7mid_up", density=0.35, angle=0.0,
                     angle_jitter=0.5, val_jitter=0.018, temp_jitter=0.01, opacity=(0.2, 0.45), sample_blur=0.8)
    return L.rgba()


def build_stairs_summer(verbose=True):
    t0 = time.time()
    light = Light(tuple(S7_SUN), sun="#FFF6DC", shadow=(0.52, 0.59, 0.86), sun_gain=1.0,
                  haze="#CFE6F2", haze_dist=1300.0, haze_max=0.8)
    # the town painter's world has Z into the picture (= -z of the stair world)
    tlight = Light((S7_SUN[0], S7_SUN[1], -S7_SUN[2]), sun="#FFF6DC", shadow=(0.52, 0.59, 0.86), sun_gain=1.0,
                   haze="#CFE6F2", haze_dist=1300.0, haze_max=0.8)
    near, tread_sun, info = paint_stairs_near(light, verbose)
    if verbose:
        print(f"  near {time.time() - t0:.1f}s", flush=True)
    mid = paint_mid7(tlight)
    if verbose:
        print(f"  mid {time.time() - t0:.1f}s", flush=True)
    far, glint, finfo = paint_far7(tlight)
    if verbose:
        print(f"  far {time.time() - t0:.1f}s", flush=True)
    pap = paint.paper((NH_, NW_), "s07n")
    near[..., :3] = paint.apply_paper(near[..., :3], pap, 0.012)
    mid[..., :3] = paint.apply_paper(mid[..., :3], pap[:MH_, :MW_], 0.012)
    far = paint.apply_paper(far, pap[:FH_, :FW_], 0.010)
    treads = []
    for k in range(0, S7_N):
        x0_, x1_, yt = s7_tread(k)
        c = s7_px(0.5 * (x0_ + x1_), yt, 0.0)
        e = s7_px(x1_, yt, 0.0)
        treads.append(dict(k=k, x0_m=round(x0_, 3), x1_m=round(x1_, 3), y_m=round(yt, 3),
                           contact_canvas=[round(float(c[0]), 1), round(float(c[1]), 1)],
                           nosing_canvas=[round(float(e[0]), 1), round(float(e[1]), 1)],
                           receiver_box=[round(x0_, 3), round(yt - 1.0, 3), S7_ZF, round(x1_, 3), round(yt, 3), S7_ZN]))
    layout = dict(
        name="stairs_summer", version=2, view="side",
        near=dict(canvas=[NW_, NH_], px_per_m=S7_S, pitch_deg=S7_P, origin_px=[S7_OX, S7_OY],
                  mapping="canvas = (OX + S*x, OY - S*(y*cos(p) - z*sin(p))); x along the stairs (m, right = down), "
                          "y up, z toward the camera; treads span z in [-0.75, 0.75], fence at z=-0.80",
                  robot_camera=dict(scale=S7_S, pitch=S7_P, yaw=0.0,
                                    note="lib.robot.Camera(scale=360, pitch=9, yaw=0, target=<world pt>, center=<its "
                                         "canvas px from s7_px>) is exactly the near-canvas projection")),
        mid=dict(canvas=[MW_, MH_], base_center=list(S7_BASE["mid"])),
        far=dict(canvas=[FW_, FH_], base_center=list(S7_BASE["far"]), horizon_y=finfo["horizon_y"],
                 shore_y=round(finfo["shore_y"], 1)),
        parallax=S7_PAR,
        stair=dict(tread_m=S7_T, rise_m=S7_R, width_m=S7_W, n=S7_N, fence_h_m=info["fence_h_m"]),
        treads=treads,
        sun_dir_world=[round(float(v), 4) for v in S7_SUN],
        shadow_offset_per_m=[round(float(S7_SH[0]), 4), round(float(S7_SH[1]), 4)],
        tread_shade_ratio=[round(float(v), 4) for v in s7_sun_ratio(light, (0, 1, 0))],
        robot=dict(height_px=round(1.14 * S7_S), z_m=0.0, faces="+x (screen right): root yaw +90",
                   note="the robot is 1.14 m tall with 0.2 m legs; steps are 0.32 x 0.10 m, one tread per step"),
        pan=dict(frames=135, start_center=list(S7_PAN[0]), end_center=list(S7_PAN[1]),
                 note="near-canvas point at the frame centre, eased; mid/far: base_center + parallax*(pan - start)"),
        layer_order=["far", "mid", "near"],
        extra_layers=dict(sea_glint="far-canvas glitter mask", tread_sun="near-canvas: 1 = sunlit tread top"),
    )
    layers = dict(far=far, mid=mid, near=near, sea_glint=glint, tread_sun=tread_sun)
    d = os.path.join(paint.CACHE_BG, "stairs_summer")
    if os.path.isdir(d):
        for fn in ("sky_sea.png", "far_town.png", "walls_left.png", "walls_right.png", "steps.png"):
            if os.path.exists(os.path.join(d, fn)):
                os.remove(os.path.join(d, fn))
    paint.save_layers("stairs_summer", layers, layout)
    if verbose:
        print(f"stairs_summer (side) painted in {time.time() - t0:.1f}s", flush=True)
    return layers, layout


def stairs_pan(layout, t):
    """Near-canvas point at the frame centre for t in 0..1 (slow in / out)."""
    t = float(np.clip(t, 0, 1))
    e = t * t * (3 - 2 * t)
    e = 0.80 * e + 0.20 * t
    a = np.array(layout["pan"]["start_center"], np.float64); b = np.array(layout["pan"]["end_center"], np.float64)
    return a + (b - a) * e


def near_to_screen(layout, pts, t, out_wh=(core.W, core.H)):
    c = stairs_pan(layout, t)
    return np.asarray(pts, np.float64).reshape(-1, 2) - c + np.array([out_wh[0] / 2, out_wh[1] / 2])


def layer_center(layout, name, t):
    c = stairs_pan(layout, t)
    if name == "near":
        return c
    c0 = np.array(layout["pan"]["start_center"], np.float64)
    return np.array(layout[name]["base_center"], np.float64) + (c - c0) * layout["parallax"][name]


def render_view_stairs(L, layout, t, out_wh=(core.W, core.H), override=None, near_hook=None):
    """far -> mid -> near with parallax.  override: {name: replacement layer array};
    near_hook(near_view_rgba, t) may paint into the near view (frame space) before it is laid
    over (the robot runs ON the near layer: shadow on the treads first, then the robot)."""
    out = None
    for name in layout["layer_order"]:
        lay = L[name] if not override or name not in override else override[name]
        cc = layer_center(layout, name, t)
        img = core.view_crop(lay, float(cc[0]), float(cc[1]), 1.0, out_wh,
                             border="edge" if lay.shape[-1] == 3 else "transparent", interp="linear")
        if name == "near" and near_hook is not None:
            img = near_hook(img, t)
        out = img if out is None else core.over(out, img)
    return out
