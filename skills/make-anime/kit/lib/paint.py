"""paint.py - painterly (gouache / opaque watercolour) background toolkit.

Owner: background/compositing engineer.  Other agents: read-only.

Conventions
-----------
* All images: float32 0..1 sRGB, (H, W, 3) colour or (H, W) masks.  RGBA layers are
  straight alpha (see core.py).  Pixel coords (x right, y down).
* Everything is deterministic: functions take a `seed` (any hashable) that is fed to
  core.rng(...).
* Painting model (how a BG painter works, in code):
    1. design the big shapes as masks (poly_mask / blob heightfields) and their
       value/colour "design" fill (gradients, lighting) -> a `src` image;
    2. brush_pass() stamps many elongated opaque strokes whose colour is sampled from
       `src` (+ jitter + low-frequency colour variation) and whose direction follows a
       flow (constant angle, angle field, or towards a vanishing point);
    3. composite the painted region through a roughened mask (roughen_mask) so the
       edges are broken / irregular, then apply_paper() once at the end.
* Cache convention: backgrounds live in cache/bg/<name>/<layer>.png (RGB or RGBA,
  8-bit; masks as 16-bit grey) plus layout.json.  save_layers()/load_layers().

API (main entry points)
-----------------------
noise(hw, scale, seed, octaves=4, persistence=0.5, aniso=(1,1)) -> (H,W) ~N(0,0.3) fBm
streaks(hw, length, width, angle_deg, seed, octaves=2) -> (H,W) directional noise
paper(hw, seed) -> (H,W) zero-mean paper tooth texture (std ~1)
apply_paper(img, tex, amount=0.0105)       value modulation (multiplicative) by paper (keep it light)
poly_mask(hw, polys, ss=4) -> (H,W) anti-aliased mask; polys = list of (N,2) float px
line_mask(hw, polylines, width=1.5, ss=4, taper=0.0) -> (H,W) AA stroke mask
wobble(pts, amp=0.8, step=24, seed=0, closed=False) -> hand-wobbled resampled polyline
roughen_mask(mask, amp=4, scale=18, seed=0, dry=0.0, dry_angle=0) -> broken-edge mask
Brush(length, width, seed, variants=6, angles=36, dry=0.45, taper=0.35, bend=0.12)
brush_pass(layer, src, mask, brush, seed, density=1.0, angle=0.0 | (H,W) radians |
           ('vp', (x, y)), angle_jitter=0.12, val_jitter=0.035, temp_jitter=0.02,
           sat_jitter=0.04, var_field=None, var_amount=0.0, opacity=(0.8, 1.0),
           bbox=None, max_strokes=400000, sample_blur=0)     in place on `layer`
lin_grad(hw, p0, p1, c0, c1, ease=None) / vgrad(hw, y0, y1, c0, c1)
ramp(t, stops, colors, soft=0.04, noise=None, noise_amt=0.0) -> (H,W,3) stepped tones
blob_heightfield(hw, blobs, bbox=None) -> (h, idx) ; blobs = (N,4) [x, y, r, z]
shade_heightfield(h, light=(0.55,-0.65,0.52), cavity_sigma=6) -> (lambert, cavity)
crown_blobs(cx, cy, rx, ry, seed, n=40, rmin=0.12, rmax=0.3, flat_bottom=0.25)
clump_layer(hw, blobs, palette, seed, light=..., tone_noise=0.07, ...) -> (rgb, mask, tone)
clump_local(blobs, palette, seed, ...) -> (rgb, mask, tone, bbox)     same, bbox-local (fast)
cloud_mass(cx, cy, rx, ry, seed, palette, light, lumps=0.55, flat=0.35) -> (rgb, mask, tone, bbox)
poly_mask_local(polys, pad, clip_hw) / line_mask_local(polylines, width, clip_hw) -> (mask, bbox)
paint_local(img, mask, bbox, colour_or_image, alpha=1.0, alpha_img=None)   composite in a bbox
Camera(pos, yaw_deg=0, pitch_deg=0, f=1500, cx, cy) .project(P)->(N,2), depth
face_homography(cam, quad3d, tex_wh) -> 3x3 (texture px -> canvas px)
warp_texture(tex, Hm, canvas_hw) -> warped texture (no alpha); face mask via poly_mask
wood_grain(hw, seed, ...) / boards_tex / plaster_tex / concrete_tex / frosted_glass_tex   (no roof-tile texture here)
atmos(img, amount(H,W)|scalar, haze_rgb) -> lerp toward haze
save_layers(name, layers: dict, layout: dict|None)  (atomic per file); load_layers(name, names) -> dict
"""
from __future__ import annotations

import json
import math
import os

import numpy as np
import cv2

try:
    from . import core
except ImportError:  # lib/ itself on sys.path
    import core
rng, hex_rgb = core.rng, core.hex_rgb

F32 = np.float32
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE_BG = os.path.join(_ROOT, "cache", "bg")

# ============================================================== noise / paper

def noise(hw, scale, seed, octaves=4, persistence=0.5, lacunarity=2.0, aniso=(1.0, 1.0)):
    """Smooth fBm value noise.  `scale` = feature size (px) of the first octave.
    aniso=(sx, sy) stretches features (sx>1 -> longer along x)."""
    Hh, Ww = int(hw[0]), int(hw[1])
    r = rng("noise", seed)
    out = np.zeros((Hh, Ww), F32)
    amp, tot, s = 1.0, 0.0, float(scale)
    for _ in range(octaves):
        if s < 0.6:
            break
        sx, sy = s * aniso[0], s * aniso[1]
        gw, gh = int(Ww / sx) + 4, int(Hh / sy) + 4
        g = r.standard_normal((gh, gw)).astype(F32)
        up = cv2.resize(g, (max(Ww + 1, int(gw * sx)), max(Hh + 1, int(gh * sy))),
                        interpolation=cv2.INTER_CUBIC)
        oy = int(r.integers(0, max(1, up.shape[0] - Hh)))
        ox = int(r.integers(0, max(1, up.shape[1] - Ww)))
        out += amp * up[oy:oy + Hh, ox:ox + Ww]
        tot += amp
        amp *= persistence
        s /= lacunarity
    return out / max(tot, 1e-6) * 0.6


def streaks(hw, length, width, angle_deg, seed, octaves=2):
    """Directional noise: features `length` long along angle_deg, `width` across."""
    Hh, Ww = hw
    d = int(math.ceil(math.hypot(Hh, Ww))) + 8
    n = noise((d, d), width, seed, octaves=octaves, aniso=(length / max(width, 1e-3), 1.0))
    M = cv2.getRotationMatrix2D((d / 2, d / 2), -angle_deg, 1.0)
    rot = cv2.warpAffine(n, M, (d, d), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)
    y0, x0 = (d - Hh) // 2, (d - Ww) // 2
    return rot[y0:y0 + Hh, x0:x0 + Ww].copy()


def paper(hw, seed):
    """Paper tooth: fine grain + fibres + soft blotches, zero mean, std ~1."""
    Hh, Ww = hw
    r = rng("paper", seed)
    fine = r.standard_normal((Hh, Ww)).astype(F32)
    fine = cv2.GaussianBlur(fine, (0, 0), 0.7)
    fib = streaks(hw, 26, 1.6, 12.0, (seed, "f1"), 1) + 0.7 * streaks(hw, 20, 1.4, -63.0, (seed, "f2"), 1)
    blot = noise(hw, 90, (seed, "b"), 3)
    t = fine / (fine.std() + 1e-6) * 0.55 + fib / (fib.std() + 1e-6) * 0.35 + blot / (blot.std() + 1e-6) * 0.25
    return (t / (t.std() + 1e-6)).astype(F32)


def apply_paper(img, tex, amount=0.0105):
    k = 1.0 + amount * tex[..., None]
    out = img.copy()
    out[..., :3] = np.clip(img[..., :3] * k, 0, 1)
    return out

# ====================================================================== masks

def poly_mask(hw, polys, ss=4, value=1.0):
    """Anti-aliased union of polygons (list of (N,2) float px)."""
    Hh, Ww = hw
    m = np.zeros((Hh, Ww), np.uint8)
    shift = 4
    pts = [np.round(np.asarray(p, np.float64) * (1 << shift)).astype(np.int32) for p in polys if len(p) >= 3]
    if pts:
        cv2.fillPoly(m, pts, 255, lineType=cv2.LINE_AA, shift=shift)
    return m.astype(F32) * (value / 255.0)


def poly_mask_local(polys, pad=2, clip_hw=None):
    """AA mask of polygons rasterised only inside their bounding box.
    Returns (mask, (x0, y0, x1, y1)) or (None, None) if empty/clipped away."""
    allp = np.vstack([np.asarray(p, np.float64) for p in polys])
    x0 = int(np.floor(allp[:, 0].min())) - pad; y0 = int(np.floor(allp[:, 1].min())) - pad
    x1 = int(np.ceil(allp[:, 0].max())) + pad + 1; y1 = int(np.ceil(allp[:, 1].max())) + pad + 1
    if clip_hw is not None:
        x0, y0 = max(0, x0), max(0, y0)
        x1, y1 = min(clip_hw[1], x1), min(clip_hw[0], y1)
    if x1 <= x0 or y1 <= y0:
        return None, None
    m = poly_mask((y1 - y0, x1 - x0), [np.asarray(p, np.float64) - [x0, y0] for p in polys])
    return m, (x0, y0, x1, y1)


def line_mask_local(polylines, width=1.5, clip_hw=None, taper=0.0, widths=None):
    allp = np.vstack([np.asarray(p, np.float64) for p in polylines])
    wmax = width if widths is None else max(np.max(w) for w in widths)
    pad = int(math.ceil(wmax)) + 3
    x0 = int(np.floor(allp[:, 0].min())) - pad; y0 = int(np.floor(allp[:, 1].min())) - pad
    x1 = int(np.ceil(allp[:, 0].max())) + pad + 1; y1 = int(np.ceil(allp[:, 1].max())) + pad + 1
    if clip_hw is not None:
        x0, y0 = max(0, x0), max(0, y0)
        x1, y1 = min(clip_hw[1], x1), min(clip_hw[0], y1)
    if x1 <= x0 or y1 <= y0:
        return None, None
    m = line_mask((y1 - y0, x1 - x0), [np.asarray(p, np.float64) - [x0, y0] for p in polylines],
                  width=width, taper=taper, widths=widths)
    return m, (x0, y0, x1, y1)


def paint_local(img, mask, bbox, col, alpha=1.0, alpha_img=None):
    """Composite a solid colour (or a same-bbox image) through a local mask, in place."""
    if mask is None:
        return
    x0, y0, x1, y1 = bbox
    m = mask[..., None] * alpha
    c = col if not (isinstance(col, np.ndarray) and col.ndim == 3) else col
    img[y0:y1, x0:x1] += (np.asarray(c, F32) - img[y0:y1, x0:x1]) * m
    if alpha_img is not None:
        alpha_img[y0:y1, x0:x1] = np.maximum(alpha_img[y0:y1, x0:x1], mask * alpha)


def line_mask(hw, polylines, width=1.5, ss=4, taper=0.0, widths=None):
    """AA stroke mask.  width in px (float ok, supersampled).  `widths` = per-polyline
    list of per-vertex widths (pressure).  taper (0..1) thins both ends."""
    Hh, Ww = hw
    out = np.zeros((Hh, Ww), F32)
    for li, pl in enumerate(polylines):
        pl = np.asarray(pl, np.float64)
        if len(pl) < 2:
            continue
        wv = None if widths is None else np.asarray(widths[li], np.float64)
        pad = int(math.ceil((wv.max() if wv is not None else width) + 3))
        x0 = max(0, int(pl[:, 0].min()) - pad); x1 = min(Ww, int(pl[:, 0].max()) + pad + 1)
        y0 = max(0, int(pl[:, 1].min()) - pad); y1 = min(Hh, int(pl[:, 1].max()) + pad + 1)
        if x1 <= x0 or y1 <= y0:
            continue
        buf = np.zeros(((y1 - y0) * ss, (x1 - x0) * ss), np.uint8)
        q = (pl - [x0, y0]) * ss
        n = len(q)
        for i in range(n - 1):
            t = i / max(1, n - 2)
            w = width if wv is None else 0.5 * (wv[i] + wv[i + 1])
            if taper > 0:
                w *= 1.0 - taper * (abs(2 * t - 1) ** 2)
            th = max(1, int(round(w * ss)))
            p0 = tuple(np.round(q[i] * 16).astype(int)); p1 = tuple(np.round(q[i + 1] * 16).astype(int))
            cv2.line(buf, p0, p1, 255, th, cv2.LINE_AA, shift=4)
        small = cv2.resize(buf, (x1 - x0, y1 - y0), interpolation=cv2.INTER_AREA).astype(F32) / 255.0
        out[y0:y1, x0:x1] = np.maximum(out[y0:y1, x0:x1], small)
    return out


def resample_polyline(pts, step, closed=False):
    p = np.asarray(pts, np.float64)
    if closed:
        p = np.vstack([p, p[:1]])
    seg = np.hypot(*np.diff(p, axis=0).T)
    L = np.concatenate([[0], np.cumsum(seg)])
    n = max(2, int(L[-1] / step) + 1)
    s = np.linspace(0, L[-1], n)
    x = np.interp(s, L, p[:, 0]); y = np.interp(s, L, p[:, 1])
    q = np.stack([x, y], 1)
    return q[:-1] if closed else q


def wobble(pts, amp=0.8, step=24, seed=0, closed=False, keep_ends=True):
    """Hand wobble: resample every ~step/3 px and displace along the normal with smooth noise."""
    q = resample_polyline(pts, max(2.0, step / 3.0), closed)
    n = len(q)
    r = rng("wobble", seed)
    k = max(2, n // 3 + 2)
    ctrl = r.standard_normal(k)
    d = np.interp(np.linspace(0, k - 1, n), np.arange(k), ctrl) * amp
    if keep_ends and not closed:
        d *= np.minimum(1.0, np.minimum(np.arange(n), np.arange(n)[::-1]) / 2.0)
    tang = np.gradient(q, axis=0)
    nrm = np.stack([-tang[:, 1], tang[:, 0]], 1)
    nrm /= np.maximum(np.linalg.norm(nrm, axis=1, keepdims=True), 1e-9)
    return q + nrm * d[:, None]


def roughen_mask(mask, amp=4.0, scale=18.0, seed=0, dry=0.0, dry_angle=0.0, dry_len=30.0):
    """Displace the mask boundary with smooth noise (irregular painted edge).  `dry` (0..1)
    adds dry-brush breakup of the edge band along dry_angle (deg)."""
    Hh, Ww = mask.shape
    dx = (noise((Hh, Ww), scale, (seed, "rx"), 3) * F32(amp / 0.25)).astype(F32)
    dy = (noise((Hh, Ww), scale, (seed, "ry"), 3) * F32(amp / 0.25)).astype(F32)
    gx, gy = np.meshgrid(np.arange(Ww, dtype=F32), np.arange(Hh, dtype=F32))
    m = cv2.remap(mask.astype(F32), gx + dx, gy + dy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    if dry > 0:
        band = np.clip(1.0 - np.abs(m - 0.5) * 2.0, 0, 1)
        band = cv2.GaussianBlur(band, (0, 0), 2.0)
        st = streaks((Hh, Ww), dry_len, 1.6, dry_angle, (seed, "dry"), 2)
        st = st / (st.std() + 1e-6)
        brk = np.clip(0.5 + st * 0.9, 0, 1)
        m = m * (1.0 - dry * band * (1.0 - brk) * 1.6)
    return np.clip(m, 0, 1).astype(F32)

# ===================================================================== brushes

class Brush:
    """Library of pre-rotated stroke stamps (alpha 0..1) of a given size."""

    def __init__(self, length, width, seed=0, variants=6, angles=36, dry=0.45, taper=0.35,
                 bend=0.12, softness=0.6):
        self.length, self.width = float(length), float(width)
        self.angles = angles
        ss = 3
        r = rng("brush", seed, length, width)
        L, Wd = self.length * ss, self.width * ss
        pad = int(max(L, Wd) * 0.15 + 4 * ss)
        size = int(math.ceil(max(L, Wd) * 1.25)) + 2 * pad
        size += size % 2
        self.stamps = []
        yy, xx = np.mgrid[0:size, 0:size].astype(F32)
        c = size / 2.0
        for v in range(variants):
            t = (xx - (c - L / 2)) / L  # 0..1 along stroke
            bendv = r.uniform(-bend, bend) * Wd
            yc = c + bendv * np.sin(np.pi * np.clip(t, 0, 1)) - bendv * 0.5
            wob = np.interp(np.clip(t, 0, 1).ravel(), np.linspace(0, 1, 9),
                            1 + r.uniform(-0.12, 0.12, 9)).reshape(t.shape)
            prof = np.where(t < 0.12, np.sqrt(np.clip(t / 0.12, 0, 1)) * 0.25 + 0.75, 1.0)
            prof = prof * np.where(t > 1 - taper, np.clip((1 - t) / taper, 0, 1) ** 0.6 * 0.55 + 0.45, 1.0)
            half = Wd / 2 * prof * wob
            d = np.abs(yy - yc) / np.maximum(half, 1e-3)
            inside = (t >= -0.02) & (t <= 1.02)
            body = np.clip((1.0 - d) / (softness * 0.35 + 1e-3), 0, 1) * inside
            # rounded caps
            capd0 = np.hypot((xx - (c - L / 2)) / (Wd * 0.5), (yy - yc) / (Wd * 0.5))
            body = np.where(t < 0, np.clip((1 - capd0) / 0.3, 0, 1), body)
            # bristles: noise across width, stretched along length
            nb = int(max(6, Wd / ss * 1.5))
            bv = r.uniform(0.0, 1.0, nb)
            across = np.clip((yy - yc) / np.maximum(half, 1e-3) * 0.5 + 0.5, 0, 1)
            bri = np.interp(across.ravel(), np.linspace(0, 1, nb), bv).reshape(t.shape)
            thr = np.clip((t - (1 - taper * 1.6)) / (taper * 1.6 + 1e-3), 0, 1) * dry
            keep = np.clip((bri - thr * 1.1) / 0.18 + 0.5, 0, 1)
            dens = 0.86 + 0.14 * bri
            a = body * keep * dens
            a = cv2.GaussianBlur(a.astype(F32), (0, 0), 0.6 * ss)
            rots = []
            for k in range(angles):
                ang = 360.0 * k / angles
                M = cv2.getRotationMatrix2D((c, c), -ang, 1.0)
                ar = cv2.warpAffine(a, M, (size, size), flags=cv2.INTER_LINEAR)
                sm = cv2.resize(ar, (size // ss, size // ss), interpolation=cv2.INTER_AREA)
                ys, xs = np.nonzero(sm > 0.004)
                if len(ys) == 0:
                    rots.append((np.zeros((1, 1), F32), 0, 0)); continue
                y0, y1, x0, x1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
                cy0 = size // ss / 2.0
                rots.append((np.ascontiguousarray(sm[y0:y1, x0:x1]), x0 - cy0, y0 - cy0))
            self.stamps.append(rots)
        self.variants = variants


def _angle_at(angle, xs, ys):
    if isinstance(angle, tuple) and len(angle) == 2 and angle[0] == "vp":
        vx, vy = angle[1]
        return np.arctan2(vy - ys, vx - xs)
    if isinstance(angle, np.ndarray) and angle.ndim == 2:
        yi = np.clip(ys.astype(int), 0, angle.shape[0] - 1)
        xi = np.clip(xs.astype(int), 0, angle.shape[1] - 1)
        return angle[yi, xi]
    return np.full(len(xs), float(angle))


def brush_pass(layer, src, mask, brush, seed, density=1.0, angle=0.0, angle_jitter=0.12,
               val_jitter=0.035, temp_jitter=0.02, sat_jitter=0.04, var_field=None, var_amount=0.0,
               opacity=(0.8, 1.0), bbox=None, max_strokes=400000, sample_blur=0.0,
               sample_offset=0.0, color_fn=None):
    """Stamp strokes on `layer` (H,W,3, in place).  Stroke colour = src at the stroke centre.
    mask (H,W) decides where strokes start (probability).  angle: radians (scalar/field) or
    ('vp', (x, y)) to aim strokes at a vanishing point (perspective flow).
    var_field (H,W) ~N(0,1): low-frequency warm/cool + value variation shared by strokes.
    color_fn(cols, xs, ys) -> cols lets callers recolour strokes (e.g. lit tips)."""
    Hh, Ww = layer.shape[:2]
    r = rng("bpass", seed)
    if bbox is None:
        ys_, xs_ = np.nonzero(mask > 0.02)
        if len(ys_) == 0:
            return layer
        bbox = (xs_.min(), ys_.min(), xs_.max() + 1, ys_.max() + 1)
    x0, y0, x1, y1 = [int(v) for v in bbox]
    area = float((mask[y0:y1, x0:x1] > 0.02).sum())
    n = int(min(max_strokes, density * area / max(1.0, brush.length * brush.width * 0.55)))
    if n <= 0:
        return layer
    xs = r.uniform(x0, x1, int(n * 1.6)); ys = r.uniform(y0, y1, int(n * 1.6))
    mv = mask[np.clip(ys.astype(int), 0, Hh - 1), np.clip(xs.astype(int), 0, Ww - 1)]
    keep = r.uniform(0, 1, len(xs)) < mv
    xs, ys = xs[keep][:n], ys[keep][:n]
    n = len(xs)
    if n == 0:
        return layer
    s = src if sample_blur <= 0 else cv2.GaussianBlur(src, (0, 0), sample_blur)
    ang = _angle_at(angle, xs, ys) + r.normal(0, angle_jitter, n)
    if sample_offset:
        sx = xs + np.cos(ang) * brush.length * sample_offset
        sy = ys + np.sin(ang) * brush.length * sample_offset
    else:
        sx, sy = xs, ys
    cols = s[np.clip(sy.astype(int), 0, Hh - 1), np.clip(sx.astype(int), 0, Ww - 1)].astype(F32).copy()
    vj = r.normal(0, val_jitter, n).astype(F32)
    tj = r.normal(0, temp_jitter, n).astype(F32)
    sj = r.normal(0, sat_jitter, n).astype(F32)
    if var_field is not None and var_amount:
        vf = var_field[np.clip(ys.astype(int), 0, Hh - 1), np.clip(xs.astype(int), 0, Ww - 1)].astype(F32)
        tj = tj + vf * var_amount
        vj = vj + vf * var_amount * 0.5
    lum = cols @ np.array([0.3, 0.55, 0.15], F32)
    cols = lum[:, None] + (cols - lum[:, None]) * (1 + sj[:, None])
    cols = cols * (1 + vj[:, None])
    cols = cols + tj[:, None] * np.array([1.0, 0.25, -0.9], F32)
    if color_fn is not None:
        cols = color_fn(cols, xs, ys)
    cols = np.clip(cols, 0, 1)
    ops = r.uniform(opacity[0], opacity[1], n).astype(F32)
    var = r.integers(0, brush.variants, n)
    ai = (np.round((np.degrees(ang) % 360.0) / 360.0 * brush.angles).astype(int)) % brush.angles
    for i in range(n):
        st, ox, oy = brush.stamps[var[i]][ai[i]]
        h, w = st.shape
        px = int(xs[i] + ox); py = int(ys[i] + oy)
        qx0, qy0 = max(0, px), max(0, py)
        qx1, qy1 = min(Ww, px + w), min(Hh, py + h)
        if qx1 <= qx0 or qy1 <= qy0:
            continue
        a = st[qy0 - py:qy1 - py, qx0 - px:qx1 - px] * ops[i]
        sub = layer[qy0:qy1, qx0:qx1]
        sub += a[..., None] * (cols[i] - sub)
    return layer

# ================================================================== gradients

def lin_grad(hw, p0, p1, c0, c1, ease=None):
    Hh, Ww = hw
    yy, xx = np.mgrid[0:Hh, 0:Ww].astype(F32)
    d = np.array(p1, F32) - np.array(p0, F32)
    t = ((xx - p0[0]) * d[0] + (yy - p0[1]) * d[1]) / float(d @ d)
    t = np.clip(t, 0, 1)
    if ease is not None:
        t = ease(t)
    c0 = np.asarray(c0, F32); c1 = np.asarray(c1, F32)
    return (c0 + (c1 - c0) * t[..., None]).astype(F32)


def vgrad(hw, y0, y1, c0, c1, ease=None):
    return lin_grad(hw, (0, y0), (0, y1), c0, c1, ease)


def ramp(t, stops, colors, soft=0.04, noise_field=None, noise_amt=0.0):
    """Stepped tone map: t (H,W) -> colours.  stops = thresholds (ascending, len(colors)-1).
    soft = transition width; noise breaks the boundaries (painted, not vector)."""
    tt = t if noise_field is None else t + noise_field * noise_amt
    cols = [np.asarray(c, F32) for c in colors]
    out = np.empty(t.shape + (3,), F32)
    out[...] = cols[0]
    for s, c in zip(stops, cols[1:]):
        k = np.clip((tt - s) / max(soft, 1e-4) + 0.5, 0, 1)[..., None]
        out += (c - out) * k
    return out


def mix(a, b, t):
    t = np.asarray(t, F32)
    if t.ndim == 2:
        t = t[..., None]
    return (a + (np.asarray(b, F32) - a) * t).astype(F32)


def atmos(img, amount, haze_rgb):
    """Atmospheric perspective: blend toward haze colour by amount (scalar or (H,W))."""
    return mix(img, np.asarray(haze_rgb, F32), np.clip(amount, 0, 1))

# ========================================================== blobs / foliage

def blob_heightfield(hw, blobs, bbox=None):
    """blobs (N,4): x, y, r, z (z = how far the blob sits toward the viewer).
    Returns (h, idx): h = max over sphere caps (0 outside), idx = winning blob."""
    Hh, Ww = hw
    h = np.full((Hh, Ww), -1.0, F32)
    idx = np.full((Hh, Ww), -1, np.int32)
    for i, (x, y, rr, z) in enumerate(np.asarray(blobs, F32)):
        xa, xb = max(0, int(x - rr - 1)), min(Ww, int(x + rr + 2))
        ya, yb = max(0, int(y - rr - 1)), min(Hh, int(y + rr + 2))
        if xb <= xa or yb <= ya:
            continue
        yy, xx = np.mgrid[ya:yb, xa:xb].astype(F32)
        d2 = (xx - x) ** 2 + (yy - y) ** 2
        cap = np.sqrt(np.maximum(rr * rr - d2, 0)) + z
        cap = np.where(d2 < rr * rr, cap, -1.0)
        sub = h[ya:yb, xa:xb]
        win = cap > sub
        sub[win] = cap[win]
        idx[ya:yb, xa:xb][win] = i
    return h, idx


def shade_heightfield(h, light=(0.55, -0.65, 0.52), cavity_sigma=6.0, smooth=1.2):
    """Lambert from a heightfield (image coords, z toward viewer) + cavity term (0..1)."""
    m = h > -0.5
    hz = np.where(m, h, 0).astype(F32)
    if smooth > 0:
        hz = cv2.GaussianBlur(hz, (0, 0), smooth)
    gy, gx = np.gradient(hz)
    nx, ny, nz = -gx, -gy, np.ones_like(gx)
    nl = np.sqrt(nx * nx + ny * ny + nz * nz)
    L = np.asarray(light, F32); L = L / np.linalg.norm(L)
    lam = np.clip((nx * L[0] + ny * L[1] + nz * L[2]) / nl, 0, 1)
    cav = np.zeros_like(hz)
    if cavity_sigma > 0:
        bl = cv2.GaussianBlur(hz, (0, 0), cavity_sigma)
        cav = np.clip((bl - hz) / (cavity_sigma * 0.8), 0, 1)
    return lam.astype(F32), cav.astype(F32)


def crown_blobs(cx, cy, rx, ry, seed, n=40, rmin=0.12, rmax=0.30, flat_bottom=0.25, zscale=0.6,
                top_bias=0.0):
    """Blob set for a tree crown / bush / cloud puff cluster inside an ellipse.
    Bigger blobs inside, smaller on the rim -> scalloped silhouette."""
    r = rng("crown", seed)
    out = []
    R = min(rx, ry)
    for i in range(n):
        a = r.uniform(0, 2 * np.pi)
        d = np.sqrt(r.uniform(0, 1)) ** 0.8
        x = cx + np.cos(a) * d * rx * 0.85
        y = cy + np.sin(a) * d * ry * 0.85
        if y > cy + ry * (1 - flat_bottom):
            y = cy + ry * (1 - flat_bottom) - r.uniform(0, ry * 0.1)
        rad = R * (rmax - (rmax - rmin) * d) * r.uniform(0.75, 1.25)
        z = (1 - d) * R * zscale + r.uniform(0, R * 0.08) - (y - cy) / ry * R * top_bias
        out.append([x, y, rad, z])
    return np.array(out, F32)


def clump_local(blobs, palette, seed, light=(0.55, -0.65, 0.52), tone_noise=0.06,
                stops=(0.28, 0.5, 0.74), soft=0.05, cavity=0.55, edge_rough=2.5, edge_scale=7.0, pad=12):
    """Like clump_layer but only inside the blobs' bbox.  Returns (rgb, mask, tone, bbox)."""
    b = np.asarray(blobs, F32).copy()
    x0 = int(np.floor((b[:, 0] - b[:, 2]).min())) - pad; y0 = int(np.floor((b[:, 1] - b[:, 2]).min())) - pad
    x1 = int(np.ceil((b[:, 0] + b[:, 2]).max())) + pad; y1 = int(np.ceil((b[:, 1] + b[:, 2]).max())) + pad
    b[:, 0] -= x0; b[:, 1] -= y0
    hw = (y1 - y0, x1 - x0)
    h, _ = blob_heightfield(hw, b)
    mask = (h > -0.5).astype(F32)
    lam, cav = shade_heightfield(h, light, cavity_sigma=max(2.0, float(np.median(b[:, 2])) * 0.35))
    nz = noise(hw, max(3.0, float(np.median(b[:, 2])) * 0.5), (seed, "tn"), 3)
    tone = np.clip(lam * 1.05 - cav * cavity, 0, 1)
    rgb = ramp(tone, stops, palette, soft=soft, noise_field=nz, noise_amt=tone_noise / 0.18)
    if edge_rough > 0:
        mask = roughen_mask(mask, edge_rough, edge_scale, (seed, "edge"))
    return rgb, mask, tone, (x0, y0, x1, y1)


def clump_layer(hw, blobs, palette, seed, light=(0.55, -0.65, 0.52), tone_noise=0.06,
                stops=(0.28, 0.5, 0.74), soft=0.05, cavity=0.55, edge_rough=2.5, edge_scale=7.0,
                rim=0.0, bbox=None):
    """Shade a blob heightfield into stepped gouache tones.
    palette = [deep, shadow, mid, light] (4 colours).  Returns rgb, mask, tone(0..1)."""
    h, _ = blob_heightfield(hw, blobs, bbox)
    mask = (h > -0.5).astype(F32)
    if mask.sum() == 0:
        return np.zeros(hw + (3,), F32), mask, mask
    ys, xs = np.nonzero(mask)
    pad = 24
    x0, x1 = max(0, xs.min() - pad), min(hw[1], xs.max() + pad)
    y0, y1 = max(0, ys.min() - pad), min(hw[0], ys.max() + pad)
    hs = h[y0:y1, x0:x1]
    lam, cav = shade_heightfield(hs, light, cavity_sigma=max(3.0, np.median(blobs[:, 2]) * 0.35))
    nz = noise(hs.shape, 9.0, (seed, "tn"), 3)
    tone = np.clip(lam * 1.05 - cav * cavity, 0, 1)
    rgb_s = ramp(tone, stops, palette, soft=soft, noise_field=nz, noise_amt=tone_noise / 0.18)
    m_s = mask[y0:y1, x0:x1]
    if edge_rough > 0:
        m_s = roughen_mask(m_s, edge_rough, edge_scale, (seed, "edge"))
    rgb = np.zeros(hw + (3,), F32); rgb[y0:y1, x0:x1] = rgb_s
    mk = np.zeros(hw, F32); mk[y0:y1, x0:x1] = m_s
    tn = np.zeros(hw, F32); tn[y0:y1, x0:x1] = tone
    return rgb, mk, tn

def cloud_mass(cx, cy, rx, ry, seed, palette, light=(0.55, -0.75, 0.42), lumps=0.55, flat=0.35,
               soft_bottom=0.6, pad=40):
    """Painterly cloud mass (local bbox).  An elongated envelope broken up by fBm gives one
    merged mass with lumpy, irregular tops and a flatter, softer base (no 'row of balls').
    palette = [shadow, mid-shadow, light, highlight].  Returns (rgb, mask, tone, bbox)."""
    x0, x1 = int(cx - rx * 1.6) - pad, int(cx + rx * 1.6) + pad
    y0, y1 = int(cy - ry * 2.6) - pad, int(cy + ry * 1.6) + pad
    hw = (y1 - y0, x1 - x0)
    yy, xx = np.mgrid[y0:y1, x0:x1].astype(F32)
    u = (xx - cx) / rx; v = (yy - cy) / ry
    env = np.exp(-(u * u) * 1.2 - np.where(v < 0, (v * 0.55) ** 2, (v * 1.6) ** 2))
    n1 = noise(hw, ry * 0.9, (seed, "c1"), 4, aniso=(1.8, 1.0))
    n2 = noise(hw, ry * 0.35, (seed, "c2"), 3)
    f = env + lumps * (n1 * 1.4 + n2 * 0.5) * np.clip(1.2 - v, 0.3, 1.5)
    base_cut = np.clip((flat - v) / 0.25, 0, 1)            # flatter base
    f = f * (0.35 + 0.65 * base_cut)
    mask = np.clip((f - 0.42) / 0.06, 0, 1).astype(F32)
    h = cv2.GaussianBlur(mask, (0, 0), max(2.0, ry * 0.28)) * ry * 0.9
    h = h + n2 * ry * 0.10
    gy, gx = np.gradient(h)
    nx, ny, nz = -gx, -gy, np.ones_like(gx)
    nl = np.sqrt(nx * nx + ny * ny + nz * nz)
    L = np.asarray(light, F32); L = L / np.linalg.norm(L)
    lam = np.clip((nx * L[0] + ny * L[1] + nz * L[2]) / nl, 0, 1)
    under = np.clip((v + 0.15) / 0.9, 0, 1)
    tone = np.clip(lam * 0.9 + 0.25 - under * 0.45, 0, 1)
    rgb = ramp(tone, (0.30, 0.52, 0.76), palette, soft=0.12, noise_field=n2, noise_amt=0.3)
    bot = np.clip((v - flat + 0.4) / 0.6, 0, 1)
    mask = mask * (1 - soft_bottom * bot ** 1.5)
    mask = roughen_mask(mask, max(1.5, ry * 0.05), max(6.0, ry * 0.25), (seed, "ce"))
    return rgb.astype(F32), mask, tone.astype(F32), (x0, y0, x1, y1)


# ===================================================================== camera

class Camera:
    """Pinhole camera, world: X right, Y up, Z forward (into the picture).
    yaw > 0 turns right, pitch > 0 looks up.  pitch=0 + cy above centre = shift lens
    (verticals stay vertical: the 2-point layout BG painters use)."""

    def __init__(self, pos, yaw_deg=0.0, pitch_deg=0.0, f=1500.0, cx=960.0, cy=540.0):
        self.pos = np.asarray(pos, np.float64)
        y, p = math.radians(yaw_deg), math.radians(pitch_deg)
        Fw = np.array([math.sin(y) * math.cos(p), math.sin(p), math.cos(y) * math.cos(p)])
        Uw = np.array([0.0, 1.0, 0.0])
        R = np.cross(Uw, Fw); R /= np.linalg.norm(R)
        U = np.cross(Fw, R)
        self.F, self.R, self.U = Fw, R, U
        self.f, self.cx, self.cy = float(f), float(cx), float(cy)

    def to_cam(self, P):
        d = np.atleast_2d(np.asarray(P, np.float64)) - self.pos
        return np.stack([d @ self.R, d @ self.U, d @ self.F], 1)

    def project(self, P):
        c = self.to_cam(P)
        z = np.maximum(c[:, 2], 1e-6)
        x = self.cx + self.f * c[:, 0] / z
        y = self.cy - self.f * c[:, 1] / z
        return np.stack([x, y], 1), c[:, 2]

    def vp(self, direction):
        """Vanishing point (px) of a world direction."""
        d = np.asarray(direction, np.float64)
        c = np.array([d @ self.R, d @ self.U, d @ self.F])
        if c[2] <= 1e-9:
            return None
        return np.array([self.cx + self.f * c[0] / c[2], self.cy - self.f * c[1] / c[2]])

    def ray(self, px, py):
        """World direction of the ray through pixel (px, py)."""
        d = self.F + self.R * (px - self.cx) / self.f - self.U * (py - self.cy) / self.f
        return d / np.linalg.norm(d)

    def to_dict(self):
        return dict(pos=self.pos.tolist(), F=self.F.tolist(), R=self.R.tolist(), U=self.U.tolist(),
                    f=self.f, cx=self.cx, cy=self.cy)


def face_homography(cam, quad3d, tex_wh):
    """3x3 homography mapping texture pixels (0..tw, 0..th) onto the projected quad.
    quad3d order: (u0,v0) (u1,v0) (u1,v1) (u0,v1) in world coords."""
    tw, th = tex_wh
    src = np.array([[0, 0], [tw, 0], [tw, th], [0, th]], np.float32)
    dst, _ = cam.project(quad3d)
    return cv2.getPerspectiveTransform(src, dst.astype(np.float32))


def warp_texture(tex, Hm, canvas_hw, interp=cv2.INTER_LINEAR):
    Hh, Ww = canvas_hw
    return cv2.warpPerspective(tex, Hm, (Ww, Hh), flags=interp, borderMode=cv2.BORDER_REPLICATE)

# ============================================================ material textures

def wood_grain(hw, seed, ring_scale=1.0, along_x=True):
    """Zero-mean wood grain field: long wavy rings + pores (texture space, grain along x)."""
    Hh, Ww = hw
    yy, xx = np.mgrid[0:Hh, 0:Ww].astype(F32)
    warp = noise(hw, 60 * ring_scale, (seed, "w"), 3, aniso=(6, 1)) * 30 * ring_scale
    knot = noise(hw, 140 * ring_scale, (seed, "k"), 2) * 12 * ring_scale
    v = (yy + warp + knot) / (5.5 * ring_scale)
    rings = np.sin(v * 2 * np.pi + noise(hw, 30, (seed, "p"), 2) * 2) * 0.5
    rings = np.sign(rings) * np.abs(rings) ** 0.6
    pores = streaks(hw, 40, 0.9, 0.0, (seed, "po"), 1)
    g = rings * 0.7 + pores / (pores.std() + 1e-6) * 0.25
    if not along_x:
        g = g.T.copy()
    return g.astype(F32)


def boards_tex(hw, board_w, seed, base, var=0.06, seam_rgb=None, seam_w=1.4, grain_amt=0.05):
    """Floor/wall boards running along x, each board a slightly different tone + grain."""
    Hh, Ww = hw
    r = rng("boards", seed)
    out = np.empty((Hh, Ww, 3), F32)
    base = np.asarray(base, F32)
    g = wood_grain(hw, (seed, "g"))
    y = 0.0
    seams = []
    i = 0
    while y < Hh:
        bw = board_w * r.uniform(0.85, 1.15)
        ya, yb = int(y), int(min(Hh, y + bw))
        tint = base * (1 + r.normal(0, var)) + r.normal(0, var * 0.3, 3)
        out[ya:yb] = tint
        seams.append(y)
        y += bw
        i += 1
    out *= (1 + g[..., None] * grain_amt)
    if seam_rgb is not None:
        m = np.zeros((Hh, Ww), F32)
        for s in seams[1:]:
            a, b = int(s - seam_w / 2), int(math.ceil(s + seam_w / 2))
            m[max(0, a):min(Hh, b)] = 1.0
        m = cv2.GaussianBlur(m, (0, 0), 0.6)
        out = mix(out, seam_rgb, m * 0.85)
    return np.clip(out, 0, 1).astype(F32)


def plaster_tex(hw, seed, base, amt=0.05):
    """Hand-troweled plaster: soft blotches + faint sweeping trowel strokes."""
    n1 = noise(hw, 120, (seed, 1), 4)
    n2 = streaks(hw, 90, 18, 25.0, (seed, 2), 2)
    n3 = noise(hw, 3, (seed, 3), 2)
    t = n1 / (n1.std() + 1e-6) * 0.6 + n2 / (n2.std() + 1e-6) * 0.3 + n3 / (n3.std() + 1e-6) * 0.25
    base = np.asarray(base, F32)
    return np.clip(base * (1 + t[..., None] * amt) + t[..., None] * np.array([0.01, 0.0, -0.01], F32), 0, 1)


def concrete_tex(hw, seed, base, amt=0.06):
    """Tataki / concrete: mottling, aggregate specks, worn smoother paths."""
    Hh, Ww = hw
    r = rng("concrete", seed)
    n1 = noise(hw, 80, (seed, 1), 4)
    n2 = noise(hw, 10, (seed, 2), 2)
    sp = r.uniform(0, 1, (Hh, Ww)).astype(F32)
    specks = (sp > 0.985).astype(F32) * r.choice([-1.0, 1.0], (Hh, Ww)).astype(F32)
    specks = cv2.GaussianBlur(specks, (0, 0), 0.8) * 3.0
    t = n1 / (n1.std() + 1e-6) * 0.6 + n2 / (n2.std() + 1e-6) * 0.3 + specks * 0.5
    base = np.asarray(base, F32)
    return np.clip(base * (1 + t[..., None] * amt), 0, 1).astype(F32)


def frosted_glass_tex(hw, seed, cell=22.0):
    """型板ガラス pattern (zero-mean): a regular diamond/flower lattice, slightly irregular."""
    Hh, Ww = hw
    yy, xx = np.mgrid[0:Hh, 0:Ww].astype(F32)
    jit = noise(hw, cell * 2.5, (seed, "j"), 2) * cell * 0.25
    u = (xx + jit) / cell; v = (yy - jit) / cell
    a = np.cos(2 * np.pi * (u + v) * 0.5) * np.cos(2 * np.pi * (u - v) * 0.5)
    petals = np.cos(4 * np.pi * u) * np.cos(4 * np.pi * v)
    t = 0.65 * np.sign(a) * np.abs(a) ** 0.5 + 0.35 * petals
    t += noise(hw, 4, (seed, "n"), 2) * 0.6
    return (t / (t.std() + 1e-6)).astype(F32)

# ===================================================================== cache

def save_layers(name, layers, layout=None):
    """Write cache/bg/<name>/<layer>.png (+ layout.json).  Every file is written to a temporary
    name in <name>/.tmp_write/ and then os.replace()d into place, so a reader never sees a
    half-written file (other shots may be loading the cache while it is rebuilt)."""
    d = os.path.join(CACHE_BG, name)
    tmpd = os.path.join(d, ".tmp_write")
    os.makedirs(tmpd, exist_ok=True)
    tag = "%d" % os.getpid()
    for k, v in layers.items():
        tmp = os.path.join(tmpd, "%s.%s.png" % (k, tag))
        if v.ndim == 2:
            core.save_image(tmp, v, bits=16)
        else:
            core.save_image(tmp, v)
        os.replace(tmp, os.path.join(d, k + ".png"))
    if layout is not None:
        tmp = os.path.join(tmpd, "layout.%s.json" % tag)
        with open(tmp, "w") as fh:
            json.dump(layout, fh, indent=1, ensure_ascii=False)
        os.replace(tmp, os.path.join(d, "layout.json"))
    return d


def load_layers(name, names=None):
    d = os.path.join(CACHE_BG, name)
    out = {}
    for fn in sorted(os.listdir(d)):
        if not fn.endswith(".png"):
            continue
        k = fn[:-4]
        if names is not None and k not in names:
            continue
        im = cv2.imread(os.path.join(d, fn), cv2.IMREAD_UNCHANGED)
        if im.dtype == np.uint16:
            out[k] = im.astype(F32) / 65535.0 if im.ndim == 2 else None
            if out[k] is None:
                im = im.astype(F32) / 65535.0
                out[k] = cv2.cvtColor(im, cv2.COLOR_BGRA2RGBA if im.shape[2] == 4 else cv2.COLOR_BGR2RGB)
        else:
            im = im.astype(F32) / 255.0
            if im.ndim == 3:
                im = cv2.cvtColor(im, cv2.COLOR_BGRA2RGBA if im.shape[2] == 4 else cv2.COLOR_BGR2RGB)
            out[k] = im
    p = os.path.join(d, "layout.json")
    if os.path.exists(p):
        with open(p) as fh:
            out["layout"] = json.load(fh)
    return out
