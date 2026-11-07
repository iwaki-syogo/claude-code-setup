"""fx.py - post-processing and particle effects shared by every shot.

Owner: background/compositing engineer.  Other agents: read-only.

Colour space: inputs/outputs are float32 sRGB 0..1 (H,W,3).  Bloom/halation and the
light shafts are computed in LINEAR light internally (core.srgb_to_linear) and returned
in sRGB.  Grading works on sRGB values (like a colourist on display-referred footage).

THE ONE RULE: every shot calls finish(frame, preset, frame_index) as the very last step
so grain / vignette / bloom / grade are identical across shots.

API
---
PRESETS: dict name -> grade params.  Names follow BIBLE colour script:
  'spring_morning' (S01,S03)  'evening' (S02,S08a)  'timelapse' (S04)
  'awaken_dark' / 'awaken_gold' (S06)  'summer' (S07)  'red_night' (S08b,c)
  'finale' (S09)  'ui' (real app screen inserts: grain+vignette only, no grade)
grade(img, preset) -> img
bloom(img, threshold=0.78, radius=28, strength=0.16, tint=(1.0,0.86,0.66), halation=0.06)
vignette(img, strength=0.20, inner=0.55, outer=1.25)
grain(img, frame_index, amount=0.030, size=0.65, chroma=0.25)  re-seeded per frame (finish uses 0.008, size 0.5, chroma 0.05)
chromatic_aberration(img, px=0.9)      lateral CA, ~px at the frame corners, 0 at centre
finish(frame, preset, frame_index, grain_amount=None, vignette_strength=None,
       bloom_strength=None, ca_px=None, out_uint8=False) -> finished frame
light_shafts(source, direction, length=600, steps=28, decay=0.93, scale=0.25) -> (H,W) 0..1
    directional smear of a source mask (e.g. glowing glass) = volumetric shafts.
dof_blur(rgba_or_rgb, radius) -> blurred (RGBA: premultiplied internally, straight out)

Particles (pure functions of the frame number -> deterministic, no state):
  Petals(key, n, region, wind=(1.6, 0.55), size=(7, 15), depth=(0.35, 1.0), light=..., ...)
     .draw(img, frame, offset=(0,0), zoom=1.0, near_blur=True) -> img (in place)
     fake 3-D tumble (petal plane rotated in 3-D, projected: flattens and flips, front/back
     colours), two painted tones, positions move every frame, drawing updates on twos.
  Leaves(key, n, region, palette='autumn'|'green', ...)  same engine, leaf shape
  Dust(key, n, region).draw(img, frame, light_mask=None, color=(1,.93,.78), strength=0.9)
  Rain(key, n, region, angle_deg=12, speed=38).draw(img, frame)
  Snow(key, n, region).draw(img, frame)
  draw_swallow(img, x, y, scale, drawing(0..2), heading_deg=0, color=(0.13,0.15,0.22))
     (wings up / spread / down; cycle drawings on twos or threes)
Particle `region` = (x0, y0, x1, y1) in output-frame px; particles wrap inside a margin
around it so the stream never runs dry.  offset/zoom let a moving camera carry them.
"""
from __future__ import annotations

import math

import numpy as np
import cv2

try:
    from . import core
except ImportError:  # lib/ itself on sys.path
    import core

F32 = np.float32
hexc = core.hex_rgb

# ================================================================ grading

PRESETS = {
    # lift = shadow tint & amount, gain = highlight tint & amount, sat, contrast, exposure
    "spring_morning": dict(lift="#6F7FA8", lift_amt=0.14, gain="#FFF1C9", gain_amt=0.10,
                           sat=0.96, contrast=1.04, expo=1.0, warm=0.012),
    "evening": dict(lift="#5B4E7E", lift_amt=0.16, gain="#FFC58A", gain_amt=0.16,
                    sat=0.98, contrast=1.05, expo=1.0, warm=0.02),
    "timelapse": dict(lift="#6A7090", lift_amt=0.13, gain="#FFE9C4", gain_amt=0.08,
                      sat=0.92, contrast=1.03, expo=1.0, warm=0.008),
    "awaken_dark": dict(lift="#3A3550", lift_amt=0.18, gain="#FFD98A", gain_amt=0.10,
                        sat=0.90, contrast=1.06, expo=0.96, warm=0.0),
    "awaken_gold": dict(lift="#4A4060", lift_amt=0.12, gain="#FFD98A", gain_amt=0.18,
                        sat=1.0, contrast=1.04, expo=1.02, warm=0.02),
    "summer": dict(lift="#5C6FA0", lift_amt=0.12, gain="#FFF6DC", gain_amt=0.08,
                   sat=1.03, contrast=1.06, expo=1.0, warm=0.006),
    "red_night": dict(lift="#4A3F5E", lift_amt=0.16, gain="#FFC878", gain_amt=0.14,
                      sat=0.96, contrast=1.05, expo=1.0, warm=0.012),
    "finale": dict(lift="#2C3466", lift_amt=0.16, gain="#F2A86B", gain_amt=0.12,
                   sat=0.98, contrast=1.05, expo=1.0, warm=0.012),
    "ui": dict(lift="#6F7FA8", lift_amt=0.0, gain="#FFFFFF", gain_amt=0.0,
               sat=1.0, contrast=1.0, expo=1.0, warm=0.0),
}

_LUMA = np.array([0.2126, 0.7152, 0.0722], F32)


def luma(img):
    return img[..., :3] @ _LUMA


def grade(img, preset):
    p = PRESETS[preset] if isinstance(preset, str) else preset
    x = img[..., :3].astype(F32) * p["expo"]
    y = luma(x)[..., None]
    lift_c = hexc(p["lift"]); gain_c = hexc(p["gain"]) / max(hexc(p["gain"]).max(), 1e-6)
    sh = (1.0 - np.clip(y / 0.62, 0, 1)) ** 2
    x = x + (lift_c - x) * sh * p["lift_amt"]
    hi = np.clip((y - 0.45) / 0.55, 0, 1) ** 1.5
    x = x * (1.0 + (gain_c - 1.0) * hi * p["gain_amt"] * 2.0)
    x = x + p["warm"] * np.array([1.0, 0.35, -0.8], F32)
    y = luma(x)[..., None]
    x = y + (x - y) * p["sat"]
    c = p["contrast"]
    if c != 1.0:
        x = 0.5 + (x - 0.5) * c
        x = x - 0.02 * (c - 1) * np.sin(np.clip(x, 0, 1) * 2 * np.pi)  # soft toe/shoulder
    return np.clip(x, 0, 1).astype(F32)

# ============================================================ optical fx

def _blur_small(a, sigma, scale=0.25):
    h, w = a.shape[:2]
    sw, sh = max(8, int(w * scale)), max(8, int(h * scale))
    s = cv2.resize(a, (sw, sh), interpolation=cv2.INTER_AREA)
    s = cv2.GaussianBlur(s, (0, 0), max(0.5, sigma * scale))
    return cv2.resize(s, (w, h), interpolation=cv2.INTER_LINEAR)


def bloom(img, threshold=0.78, radius=28.0, strength=0.16, tint=(1.0, 0.86, 0.66), halation=0.06):
    lin = core.srgb_to_linear(img[..., :3])
    yl = lin @ _LUMA
    t_lin = core.srgb_to_linear(np.float32(threshold))
    k = np.clip((yl - t_lin) / (1.0 - t_lin + 1e-6), 0, 1)[..., None]
    bright = lin * k
    b1 = _blur_small(bright, radius)
    out = lin + b1 * np.asarray(tint, F32) * strength
    if halation > 0:
        b2 = _blur_small(bright, radius * 2.6, 0.125)
        out += b2 * np.array([1.0, 0.45, 0.22], F32) * halation
    return core.linear_to_srgb(np.clip(out, 0, 4))


_VIG = {}


def _vig_mask(h, w, inner, outer):
    key = (h, w, inner, outer)
    if key not in _VIG:
        yy, xx = np.mgrid[0:h, 0:w].astype(F32)
        nx = (xx / (w - 1) * 2 - 1)
        ny = (yy / (h - 1) * 2 - 1)
        r = np.sqrt(nx * nx * 0.82 + ny * ny * 1.0)
        _VIG[key] = np.clip((r - inner) / (outer - inner), 0, 1) ** 1.6
    return _VIG[key]


def vignette(img, strength=0.20, inner=0.55, outer=1.25):
    m = _vig_mask(img.shape[0], img.shape[1], inner, outer)[..., None]
    tint = np.array([0.93, 0.92, 1.0], F32)  # corners fall off slightly cool, not grey-black
    return (img[..., :3] * (1.0 - strength * m * (2 - tint))).astype(F32)


def grain(img, frame_index, amount=0.030, size=0.65, chroma=0.25):
    h, w = img.shape[:2]
    r = core.rng("grain", int(frame_index))
    n = r.standard_normal((h, w), dtype=F32)
    if size > 0:
        n = cv2.GaussianBlur(n, (0, 0), size)
        n *= 1.0 / max(0.3, (0.28 / size))  # keep roughly unit variance after blur
    y = luma(img)
    amp = amount * (0.35 + 2.2 * y * (1.0 - y))  # strongest in the mid tones
    out = img[..., :3] + (n * amp)[..., None]
    if chroma > 0:
        c = r.standard_normal((h // 2, w // 2, 3), dtype=F32)
        c = cv2.resize(c, (w, h), interpolation=cv2.INTER_LINEAR)
        out += c * (amp * chroma * 0.6)[..., None]
    return np.clip(out, 0, 1).astype(F32)


def chromatic_aberration(img, px=0.9):
    h, w = img.shape[:2]
    rad = math.hypot(w / 2, h / 2)
    s = px / rad
    out = img[..., :3].copy()
    for ch, k in ((0, 1 + s), (2, 1 - s)):
        M = np.array([[k, 0, (1 - k) * w / 2], [0, k, (1 - k) * h / 2]], np.float64)
        out[..., ch] = cv2.warpAffine(img[..., ch], M, (w, h), flags=cv2.INTER_LINEAR,
                                      borderMode=cv2.BORDER_REFLECT101)
    return out


def finish(frame, preset, frame_index, grain_amount=None, vignette_strength=None,
           bloom_strength=None, ca_px=None, out_uint8=False):
    """Final look: grade -> bloom -> lateral CA -> vignette -> grain.  Same for all shots.
    NaN / inf pixels are zeroed first (one NaN would otherwise spread through the bloom blur)."""
    x = np.clip(np.nan_to_num(frame[..., :3].astype(F32), nan=0.0, posinf=1.0, neginf=0.0), 0.0, 1.0)
    if preset != "ui":
        x = grade(x, preset)
    x = bloom(x, strength=0.14 if bloom_strength is None else bloom_strength)
    x = chromatic_aberration(x, 0.9 if ca_px is None else ca_px)
    x = vignette(x, 0.20 if vignette_strength is None else vignette_strength)
    x = grain(x, frame_index, 0.008 if grain_amount is None else grain_amount, size=0.5, chroma=0.05)
    return core.to_uint8(x) if out_uint8 else x


def light_shafts(source, direction, length=600.0, steps=28, decay=0.93, scale=0.25):
    """Volumetric shafts by smearing `source` (H,W 0..1, e.g. glass glow) along `direction`
    (dx, dy, any length) for `length` px.  Returns (H,W) normalised 0..1-ish (linear)."""
    h, w = source.shape
    sw, sh = max(8, int(w * scale)), max(8, int(h * scale))
    s = cv2.resize(source.astype(F32), (sw, sh), interpolation=cv2.INTER_AREA)
    d = np.asarray(direction, np.float64); d = d / (np.linalg.norm(d) + 1e-9)
    step = length * scale / steps
    acc = np.zeros_like(s); wsum = 0.0; wt = 1.0
    for i in range(steps):
        M = np.array([[1, 0, d[0] * step * i], [0, 1, d[1] * step * i]], np.float64)
        acc += cv2.warpAffine(s, M, (sw, sh), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT) * wt
        wsum += wt; wt *= decay
    acc /= wsum
    acc = cv2.GaussianBlur(acc, (0, 0), 1.2)
    return cv2.resize(acc, (w, h), interpolation=cv2.INTER_LINEAR)


def dof_blur(img, radius):
    if radius <= 0.3:
        return img
    if img.shape[-1] == 4:
        pm = core.premultiply(img)
        b = _blur_small(pm, radius, 0.5 if radius < 10 else 0.25)
        return core.unpremultiply(b)
    return _blur_small(img, radius, 0.5 if radius < 10 else 0.25)

# ============================================================== particles

def _wrap(v, lo, hi):
    return lo + np.mod(v - lo, hi - lo)


def _rot3(a, b, c):
    ca, sa, cb, sb, cc, sc = np.cos(a), np.sin(a), np.cos(b), np.sin(b), np.cos(c), np.sin(c)
    # R = Rz(c) @ Ry(b) @ Rx(a), vectorised over leading dims
    R = np.empty(a.shape + (3, 3))
    R[..., 0, 0] = cc * cb; R[..., 0, 1] = cc * sb * sa - sc * ca; R[..., 0, 2] = cc * sb * ca + sc * sa
    R[..., 1, 0] = sc * cb; R[..., 1, 1] = sc * sb * sa + cc * ca; R[..., 1, 2] = sc * sb * ca - cc * sa
    R[..., 2, 0] = -sb; R[..., 2, 1] = cb * sa; R[..., 2, 2] = cb * ca
    return R


def _petal_outline(n=16, notch=0.18, width=0.62):
    """Cherry petal in its own plane: base at x=-0.5, notched tip at x=+0.5."""
    t = np.linspace(0, np.pi, n)
    xs = -0.5 + (1 - np.cos(t)) * 0.5
    half = width * 0.5 * np.sin(t) ** 0.8 * (0.55 + 0.45 * (xs + 0.5))
    top = np.stack([xs, half], 1)
    bot = np.stack([xs[::-1], -half[::-1]], 1)
    tip = np.array([[0.5 - notch * 0.9, 0.0]])
    pts = np.vstack([top[:-1], tip, bot[1:]])
    return pts


def _leaf_outline(n=14, width=0.36):
    t = np.linspace(0, np.pi, n)
    xs = -0.5 + (1 - np.cos(t)) * 0.5
    half = width * 0.5 * np.sin(t) ** 1.1
    return np.vstack([np.stack([xs, half], 1), np.stack([xs[::-1][1:-1], -half[::-1][1:-1]], 1)])


class _Flyers:
    """Shared engine for tumbling flat particles (petals, leaves)."""

    shape = "petal"

    def __init__(self, key, n, region, wind=(1.6, 0.55), size=(7.0, 15.0), depth=(0.35, 1.0),
                 light=(0.4, -0.7, 0.6), colors=None, sway=18.0, spin=(0.05, 0.16), margin=80,
                 draw_step=2):
        self.key, self.n = key, int(n)
        x0, y0, x1, y1 = region
        self.box = (x0 - margin, y0 - margin, x1 + margin, y1 + margin)
        r = core.rng("flyers", key)
        self.px = r.uniform(self.box[0], self.box[2], n)
        self.py = r.uniform(self.box[1], self.box[3], n)
        self.depth = r.uniform(depth[0], depth[1], n)             # 1 = nearest
        dsz = self.depth ** 1.2
        self.size = (size[0] + (size[1] - size[0]) * dsz) * r.uniform(0.85, 1.15, n)
        sp = 0.45 + 0.75 * self.depth
        self.vx = wind[0] * sp * r.uniform(0.7, 1.3, n)
        self.vy = wind[1] * sp * r.uniform(0.6, 1.4, n)
        self.sway_a = sway * self.depth * r.uniform(0.5, 1.2, n)
        self.sway_w = r.uniform(0.025, 0.07, n)
        self.sway_p = r.uniform(0, 2 * np.pi, n)
        self.rot0 = r.uniform(0, 2 * np.pi, (3, n))
        self.rotw = r.uniform(spin[0], spin[1], (3, n)) * r.choice([-1, 1], (3, n))
        self.light = np.asarray(light, np.float64) / np.linalg.norm(light)
        self.draw_step = draw_step
        self.colors = colors or self.default_colors()
        self.tone_jit = r.normal(0, 0.03, n)

    def default_colors(self):
        return dict(front=hexc("#F7D3DB"), front_sh=hexc("#E79AB0"), back=hexc("#FBE6EA"),
                    back_sh=hexc("#E5B3C4"), base=hexc("#E08AA6"))

    def outline(self):
        return _petal_outline()

    def state(self, frame):
        t = float(frame)
        x = self.px + self.vx * t + self.sway_a * np.sin(self.sway_w * t + self.sway_p)
        y = self.py + self.vy * t + self.sway_a * 0.35 * np.sin(2 * self.sway_w * t + self.sway_p * 1.7)
        x = _wrap(x, self.box[0], self.box[2]); y = _wrap(y, self.box[1], self.box[3])
        td = float(core.hold_frame(frame, self.draw_step))
        ang = self.rot0 + self.rotw * td
        return x, y, _rot3(ang[0], ang[1], ang[2])

    def draw(self, img, frame, offset=(0.0, 0.0), zoom=1.0, near_blur=True, min_depth=0.0,
             max_depth=1.01, haze=None, haze_amt=0.0):
        x, y, R = self.state(frame)
        Hh, Ww = img.shape[:2]
        base_pts = self.outline()
        pts3 = np.concatenate([base_pts, np.zeros((len(base_pts), 1))], 1)
        cup = 0.12 * (base_pts[:, 1:2] ** 2) * 4
        pts3[:, 2:3] = cup
        order = np.argsort(self.depth)
        for i in order:
            d = self.depth[i]
            if d < min_depth or d >= max_depth:
                continue
            sx = (x[i] - offset[0]) * zoom; sy = (y[i] - offset[1]) * zoom
            sz = self.size[i] * zoom
            if sx < -40 or sy < -40 or sx > Ww + 40 or sy > Hh + 40:
                continue
            Ri = R[i]
            q = pts3 @ Ri.T
            nrm = Ri[:, 2]
            facing = nrm[2]
            lit = float(np.dot(nrm if facing >= 0 else -nrm, self.light))
            front = facing >= 0
            c_main = self.colors["front"] if front else self.colors["back"]
            c_sh = self.colors["front_sh"] if front else self.colors["back_sh"]
            col = c_main if lit > 0.25 else c_sh
            col = np.clip(col * (1 + self.tone_jit[i]), 0, 1)
            if haze is not None and haze_amt > 0:
                col = col + (np.asarray(haze, F32) - col) * haze_amt * (1 - d)
            poly = q[:, :2] * sz + [sx, sy]
            base_poly = None
            if self.shape == "petal":
                bp = pts3[:, 0] < -0.15
                bq = np.vstack([q[bp, :2], q[bp, :2][:1]]) if bp.sum() >= 3 else None
                if bq is not None:
                    base_poly = bq * sz + [sx, sy]
            blur = 0.0
            if near_blur and d > 0.88:
                blur = (d - 0.88) / 0.12 * 2.2 * zoom
            _fill_poly_patch(img, poly, col, blur, alpha=0.96)
            if base_poly is not None and sz > 5:
                cb = self.colors["base"] if lit > 0.25 else self.colors["front_sh"] * 0.92
                _fill_poly_patch(img, base_poly, np.clip(cb, 0, 1), blur, alpha=0.55)
            if self.shape == "leaf" and sz > 9:
                mid = np.array([q[0, :2], q[len(q) // 2, :2]]) * sz + [sx, sy]
                _line_patch(img, mid, col * 0.72, max(0.8, sz * 0.05))
        return img


def _fill_poly_patch(img, poly, col, blur=0.0, alpha=1.0):
    Hh, Ww = img.shape[:2]
    pad = int(3 + blur * 3)
    x0 = int(np.floor(poly[:, 0].min())) - pad; y0 = int(np.floor(poly[:, 1].min())) - pad
    x1 = int(np.ceil(poly[:, 0].max())) + pad + 1; y1 = int(np.ceil(poly[:, 1].max())) + pad + 1
    if x1 <= 0 or y1 <= 0 or x0 >= Ww or y0 >= Hh:
        return
    m = np.zeros((y1 - y0, x1 - x0), np.uint8)
    p = np.round((poly - [x0, y0]) * 16).astype(np.int32)
    cv2.fillPoly(m, [p], 255, cv2.LINE_AA, shift=4)
    a = m.astype(F32) * (alpha / 255.0)
    if blur > 0.3:
        a = cv2.GaussianBlur(a, (0, 0), blur)
    cx0, cy0, cx1, cy1 = max(0, x0), max(0, y0), min(Ww, x1), min(Hh, y1)
    a = a[cy0 - y0:cy1 - y0, cx0 - x0:cx1 - x0][..., None]
    sub = img[cy0:cy1, cx0:cx1, :3]
    sub += (np.asarray(col, F32) - sub) * a


def _line_patch(img, pts, col, width):
    Hh, Ww = img.shape[:2]
    x0 = int(pts[:, 0].min()) - 3; y0 = int(pts[:, 1].min()) - 3
    x1 = int(pts[:, 0].max()) + 4; y1 = int(pts[:, 1].max()) + 4
    if x1 <= 0 or y1 <= 0 or x0 >= Ww or y0 >= Hh:
        return
    m = np.zeros((y1 - y0, x1 - x0), np.uint8)
    p = np.round((pts - [x0, y0]) * 16).astype(np.int32)
    cv2.line(m, tuple(p[0]), tuple(p[1]), 255, max(1, int(round(width))), cv2.LINE_AA, shift=4)
    cx0, cy0, cx1, cy1 = max(0, x0), max(0, y0), min(Ww, x1), min(Hh, y1)
    a = (m.astype(F32) / 255.0 * 0.7)[cy0 - y0:cy1 - y0, cx0 - x0:cx1 - x0][..., None]
    sub = img[cy0:cy1, cx0:cx1, :3]
    sub += (np.asarray(col, F32) - sub) * a


class Petals(_Flyers):
    shape = "petal"


class Leaves(_Flyers):
    shape = "leaf"

    def __init__(self, key, n, region, palette="autumn", **kw):
        self.palette = palette
        kw.setdefault("size", (9.0, 20.0))
        kw.setdefault("wind", (1.2, 1.1))
        super().__init__(key, n, region, **kw)
        r = core.rng("leafcol", key)
        self.choice = r.integers(0, 3, self.n)

    def default_colors(self):
        if getattr(self, "palette", "autumn") == "green":
            return dict(front=hexc("#8DB062"), front_sh=hexc("#5E8F4A"), back=hexc("#A9C27A"),
                        back_sh=hexc("#6E9256"), base=hexc("#5E8F4A"))
        return dict(front=hexc("#E0A050"), front_sh=hexc("#C46A3A"), back=hexc("#E8B878"),
                    back_sh=hexc("#B86A44"), base=hexc("#C46A3A"))

    def outline(self):
        return _leaf_outline()


class Dust:
    """Floating motes, visible only where light_mask (H,W 0..1) is bright."""

    def __init__(self, key, n, region, size=(0.8, 2.4), drift=0.25):
        r = core.rng("dust", key)
        x0, y0, x1, y1 = region
        self.box = region
        self.n = n
        self.x0 = r.uniform(x0, x1, n); self.y0 = r.uniform(y0, y1, n)
        self.sz = r.uniform(size[0], size[1], n)
        self.w = r.uniform(0.004, 0.015, (4, n)); self.p = r.uniform(0, 2 * np.pi, (4, n))
        self.amp = r.uniform(10, 40, (2, n))
        self.v = r.normal(0, drift, (2, n)); self.v[1] -= 0.05
        self.tw = r.uniform(0.02, 0.06, n)

    def draw(self, img, frame, light_mask=None, color=(1.0, 0.93, 0.78), strength=0.9,
             offset=(0.0, 0.0), zoom=1.0):
        t = float(frame)
        x0, y0, x1, y1 = self.box
        x = self.x0 + self.v[0] * t + self.amp[0] * np.sin(self.w[0] * t + self.p[0]) + 6 * np.sin(self.w[2] * t * 3 + self.p[2])
        y = self.y0 + self.v[1] * t + self.amp[1] * np.sin(self.w[1] * t + self.p[1]) + 6 * np.sin(self.w[3] * t * 3 + self.p[3])
        x = _wrap(x, x0, x1); y = _wrap(y, y0, y1)
        x = (x - offset[0]) * zoom; y = (y - offset[1]) * zoom
        Hh, Ww = img.shape[:2]
        acc = np.zeros((Hh, Ww), F32)
        ok = (x >= 1) & (y >= 1) & (x < Ww - 2) & (y < Hh - 2)
        xi = x[ok].astype(int); yi = y[ok].astype(int)
        tw = 0.6 + 0.4 * np.sin(self.tw[ok] * t * 6.0 + self.p[0][ok])
        wgt = (self.sz[ok] ** 2) * tw
        np.add.at(acc, (yi, xi), wgt)
        acc = cv2.GaussianBlur(acc, (0, 0), 1.1 * max(zoom, 0.6))
        if light_mask is not None:
            acc *= np.clip(light_mask, 0, 1)
        acc = np.clip(acc * 0.55, 0, 1) * strength
        img[..., :3] += (np.asarray(color, F32) - img[..., :3]) * acc[..., None]
        return img


class Rain:
    def __init__(self, key, n, region, angle_deg=12.0, speed=38.0, length=(18, 46)):
        r = core.rng("rain", key)
        self.box = region; self.n = n
        x0, y0, x1, y1 = region
        self.x0 = r.uniform(x0, x1, n); self.y0 = r.uniform(y0, y1, n)
        self.depth = r.uniform(0.3, 1.0, n)
        a = math.radians(angle_deg)
        self.dx, self.dy = math.sin(a), math.cos(a)
        self.speed = speed * (0.5 + 0.7 * self.depth)
        self.len = length[0] + (length[1] - length[0]) * self.depth

    def draw(self, img, frame, color=(0.82, 0.86, 0.92), strength=0.38):
        x0, y0, x1, y1 = self.box
        t = float(frame)
        x = _wrap(self.x0 + self.dx * self.speed * t, x0, x1)
        y = _wrap(self.y0 + self.dy * self.speed * t, y0, y1)
        Hh, Ww = img.shape[:2]
        m = np.zeros((Hh, Ww), np.uint8)
        for i in range(self.n):
            p0 = (int(x[i] * 16), int(y[i] * 16))
            p1 = (int((x[i] - self.dx * self.len[i]) * 16), int((y[i] - self.dy * self.len[i]) * 16))
            cv2.line(m, p0, p1, int(90 + 140 * self.depth[i]), 1, cv2.LINE_AA, shift=4)
        a = cv2.GaussianBlur(m.astype(F32) / 255.0, (0, 0), 0.5) * strength
        img[..., :3] += (np.asarray(color, F32) - img[..., :3]) * a[..., None]
        return img


class Snow:
    def __init__(self, key, n, region, size=(1.2, 5.5), speed=(0.6, 2.2)):
        r = core.rng("snow", key)
        self.box = region; self.n = n
        x0, y0, x1, y1 = region
        self.x0 = r.uniform(x0, x1, n); self.y0 = r.uniform(y0, y1, n)
        self.depth = r.uniform(0, 1, n)
        self.sz = size[0] + (size[1] - size[0]) * self.depth ** 1.5
        self.vy = speed[0] + (speed[1] - speed[0]) * self.depth
        self.sw = r.uniform(0.02, 0.05, n); self.sp = r.uniform(0, 2 * np.pi, n)
        self.sa = r.uniform(6, 22, n) * (0.4 + self.depth)

    def draw(self, img, frame, color=(0.957, 0.965, 0.98), strength=0.92):
        x0, y0, x1, y1 = self.box
        t = float(frame)
        x = _wrap(self.x0 + self.sa * np.sin(self.sw * t + self.sp) + 0.3 * t, x0, x1)
        y = _wrap(self.y0 + self.vy * t, y0, y1)
        Hh, Ww = img.shape[:2]
        far = np.zeros((Hh, Ww), np.uint8); near = np.zeros((Hh, Ww), np.uint8)
        for i in range(self.n):
            tgt = near if self.depth[i] > 0.8 else far
            cv2.circle(tgt, (int(x[i] * 16), int(y[i] * 16)), int(self.sz[i] * 16 / 2),
                       int(150 + 105 * self.depth[i]), -1, cv2.LINE_AA, shift=4)
        a = cv2.GaussianBlur(far.astype(F32) / 255.0, (0, 0), 0.6)
        a += cv2.GaussianBlur(near.astype(F32) / 255.0, (0, 0), 2.2)
        a = np.clip(a, 0, 1) * strength
        img[..., :3] += (np.asarray(color, F32) - img[..., :3]) * a[..., None]
        return img

# =================================================================== swallow

def _swallow_polys(drawing):
    """Swallow silhouette in local units (body length ~1, heading +x)."""
    body = np.array([[0.55, 0.0], [0.42, -0.07], [0.15, -0.09], [-0.18, -0.06], [-0.32, -0.03],
                     [-0.32, 0.03], [-0.18, 0.06], [0.15, 0.09], [0.42, 0.07]])
    tail = np.array([[-0.25, -0.03], [-0.78, -0.2], [-0.48, -0.02], [-0.48, 0.02], [-0.78, 0.2], [-0.25, 0.03]])
    if drawing == 0:     # wings up (seen from the side/below: narrow V)
        wl = np.array([[0.2, -0.05], [-0.05, -0.62], [-0.28, -0.72], [-0.08, -0.05]])
        wr = np.array([[0.2, 0.05], [0.1, 0.26], [-0.12, 0.30], [-0.08, 0.05]])
    elif drawing == 1:   # spread, swept back (the classic swallow shape)
        wl = np.array([[0.22, -0.06], [0.05, -0.55], [-0.45, -0.95], [-0.12, -0.36], [-0.1, -0.05]])
        wr = np.array([[0.22, 0.06], [0.05, 0.55], [-0.45, 0.95], [-0.12, 0.36], [-0.1, 0.05]])
    else:                # wings down
        wl = np.array([[0.2, -0.05], [0.1, -0.26], [-0.12, -0.30], [-0.08, -0.05]])
        wr = np.array([[0.2, 0.05], [-0.05, 0.62], [-0.28, 0.72], [-0.08, 0.05]])
    return [body, tail, wl, wr]


def draw_swallow(img, x, y, scale, drawing, heading_deg=0.0, color=(0.13, 0.15, 0.22), alpha=1.0, blur=0.0):
    a = math.radians(heading_deg)
    Rm = np.array([[math.cos(a), -math.sin(a)], [math.sin(a), math.cos(a)]])
    for poly in _swallow_polys(int(drawing) % 3):
        p = poly @ Rm.T * scale + [x, y]
        _fill_poly_patch(img, p, np.asarray(color, F32), blur, alpha)
    return img
