"""Ink / cel helpers for the robot and bird drawings (owned by the robot look-dev agent).

Everything here is deterministic: noise is hash based (no global RNG state) and the
only RNG use is ``np.random.default_rng(seed)`` with explicit seeds.

Colors are sRGB float32 in 0..1 unless stated otherwise.
"""
from __future__ import annotations

import numpy as np
import cv2

INK = None  # filled below


def hexc(h: str) -> np.ndarray:
    """'#RRGGBB' -> float32 array (3,) in 0..1 (sRGB)."""
    h = h.lstrip('#')
    return np.array([int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4)], np.float32)


INK = hexc('#3B2E3A')


def mix(a, b, t):
    return a + (b - a) * t


def smoothstep(e0, e1, x):
    t = np.clip((x - e0) / (e1 - e0), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


# ----------------------------------------------------------------------------
# hash based value noise (deterministic, vectorised)
# ----------------------------------------------------------------------------
_M1 = np.uint32(0x8DA6B343)
_M2 = np.uint32(0xD8163841)
_M3 = np.uint32(0xCB1AB31F)
_M4 = np.uint32(0x165667B1)
_M5 = np.uint32(0x5BD1E995)


def _hash3(ix, iy, iz, seed):
    with np.errstate(over='ignore'):
        n = (ix.astype(np.uint32) * _M1 + iy.astype(np.uint32) * _M2
             + iz.astype(np.uint32) * _M3 + np.uint32(seed & 0xFFFFFFFF) * _M4)
        n ^= n >> np.uint32(13)
        n = n * _M5
        n ^= n >> np.uint32(15)
    return (n >> np.uint32(8)).astype(np.float32) * np.float32(1.0 / 16777216.0)


def vnoise3(x, y, z, seed=0):
    """Value noise in [0,1] at float arrays x, y, z (lattice spacing 1)."""
    x = np.asarray(x, np.float32)
    y = np.asarray(y, np.float32)
    z = np.asarray(z, np.float32)
    fx = np.floor(x)
    fy = np.floor(y)
    fz = np.floor(z)
    ix = fx.astype(np.int64)
    iy = fy.astype(np.int64)
    iz = fz.astype(np.int64)
    tx = x - fx
    ty = y - fy
    tz = z - fz
    tx = tx * tx * (3 - 2 * tx)
    ty = ty * ty * (3 - 2 * ty)
    tz = tz * tz * (3 - 2 * tz)
    c000 = _hash3(ix, iy, iz, seed)
    c100 = _hash3(ix + 1, iy, iz, seed)
    c010 = _hash3(ix, iy + 1, iz, seed)
    c110 = _hash3(ix + 1, iy + 1, iz, seed)
    c001 = _hash3(ix, iy, iz + 1, seed)
    c101 = _hash3(ix + 1, iy, iz + 1, seed)
    c011 = _hash3(ix, iy + 1, iz + 1, seed)
    c111 = _hash3(ix + 1, iy + 1, iz + 1, seed)
    a = c000 + (c100 - c000) * tx
    b = c010 + (c110 - c010) * tx
    c = c001 + (c101 - c001) * tx
    d = c011 + (c111 - c011) * tx
    e = a + (b - a) * ty
    f = c + (d - c) * ty
    return e + (f - e) * tz


def fbm3(x, y, z, seed=0, octaves=3, lac=2.03, gain=0.5):
    tot = 0.0
    amp = 1.0
    norm = 0.0
    for o in range(octaves):
        tot = tot + amp * vnoise3(x, y, z, seed + 1013 * o)
        norm += amp
        amp *= gain
        x = x * lac + 17.3
        y = y * lac + 3.1
        z = z * lac + 9.7
    return tot / norm


def vnoise2(x, y, seed=0):
    return vnoise3(x, y, np.zeros_like(np.asarray(x, np.float32)), seed)


def smooth_field(h, w, cell, seed, amp=1.0):
    """Smooth random field (approx. N(0,1)*amp) of shape (h, w), feature size ~cell px."""
    rng = np.random.default_rng(seed)
    gh = max(2, int(np.ceil(h / cell)) + 3)
    gw = max(2, int(np.ceil(w / cell)) + 3)
    g = rng.standard_normal((gh, gw)).astype(np.float32)
    big = cv2.resize(g, (int(gw * cell), int(gh * cell)), interpolation=cv2.INTER_CUBIC)
    return big[cell:cell + h, cell:cell + w] * np.float32(amp)


# ----------------------------------------------------------------------------
# 2D helpers
# ----------------------------------------------------------------------------
def sd_round_rect(x, y, hx, hy, r):
    qx = np.abs(x) - (hx - r)
    qy = np.abs(y) - (hy - r)
    out = np.sqrt(np.maximum(qx, 0) ** 2 + np.maximum(qy, 0) ** 2)
    return out + np.minimum(np.maximum(qx, qy), 0) - r


def gauss(img, sigma):
    if sigma <= 0:
        return img
    k = int(sigma * 3) * 2 + 1
    return cv2.GaussianBlur(img, (k, k), sigma, borderType=cv2.BORDER_REPLICATE)


def norm_blur(val, mask, sigma):
    """Normalised convolution: blur `val` using only pixels where mask>0."""
    m = mask.astype(np.float32)
    num = gauss(val * m, sigma)
    den = gauss(m, sigma)
    return num / np.maximum(den, 1e-4)


def downsample(img, ss):
    if ss == 1:
        return img
    h, w = img.shape[:2]
    return cv2.resize(img, (w // ss, h // ss), interpolation=cv2.INTER_AREA)


def aa_mask(draw_fn, h, w, ss=4):
    """Draw with cv2 at ss x resolution into uint8 and return an anti-aliased float mask."""
    m = np.zeros((h * ss, w * ss), np.uint8)
    draw_fn(m, ss)
    return cv2.resize(m.astype(np.float32) / 255.0, (w, h), interpolation=cv2.INTER_AREA)


def over(dst_rgb, dst_a, src_rgb, src_a):
    """Straight-alpha 'over' (in place on float arrays)."""
    a = src_a[..., None]
    out_a = src_a + dst_a * (1 - src_a)
    num = src_rgb * a + dst_rgb * (dst_a * (1 - src_a))[..., None]
    out_rgb = num / np.maximum(out_a, 1e-6)[..., None]
    return out_rgb, out_a


def paint_layer(rgb, a, color, cov):
    """Paint flat `color` with coverage `cov` over straight-alpha rgb/a (in place)."""
    c = np.asarray(color, np.float32)
    cov = np.clip(cov, 0, 1).astype(np.float32)
    na = cov + a * (1 - cov)
    w_new = cov / np.maximum(na, 1e-6)
    rgb[:] = rgb * (1 - w_new[..., None]) + c * w_new[..., None]
    a[:] = na
