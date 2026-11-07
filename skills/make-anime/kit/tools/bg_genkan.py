"""bg_genkan.py - the genkan (entrance hall) set of the robot's house, painted from code.

ONE set, two camera views, three light rigs (all painted in the same pass, so they match):
  views : 's03'  - S03/S04/S05a/S06b framing: camera on the doma by the door wall, looking into the hall
          'door' - reverse angle for S06c/S08b: camera in the hall behind the seat, looking at the door
  rigs  : 'shade' spring morning, ambient/bounce only      'sun' same + direct sun through the door glass
          'night' warm bulb #FFC878 under a shade over the step (light pools downward), outside #34406B,
                  blue-violet ambient (#4A3F5E family); the bulb itself is just above both frames (bulb_px)
Caches written by build_all()  (cache/bg/<name>/, same conventions as paint.save_layers):
  genkan_morning            room_shade, room_sun, sun_mask, shafts, door_glow, window_spring, slip, fg (empty in v2), face_id
  genkan_night              room_shade (= night room), door_glow (night glass), window_night, slip, fg, face_id
  genkan_door_view_morning  room_shade, room_sun, sun_mask, shafts, sun_mask_open, shafts_open, door_left, door_right, outside, face_id
  genkan_door_view_night    room_shade, door_left, door_right, outside, face_id
  + layout.json in each (camera, seat/step/door/bulb/slide-axis coordinates; *_s03 keys = inside the 1920x1080 crop)

World (metres): X right (the door wall is X=0), Y up, Z forward in the S03 view.
  doma (concrete) floor Y=0, X in [XS, 0];  step (agari-gamachi) edge at X=XS, top Y=0.30;
  hallway floor Y=0.30, X in [XB, XS];  back wall X=XB;  far end wall Z=ZE;  front end wall Z=ZF;
  two-panel sliding door in the X=0 wall, Z in [DZ0, DZ1], straight across from the robot's seat.

Public helpers for shot scripts:
  compose(L, sun_mask=None, shafts_amt=0.22, window=None, with_fg=True, glass=None, shafts=None, door_open=0.0)
  sun_mask_for(sun_dir, name='genkan_morning') -> (sun_mask, shafts)      (~0.3 s, S04 moving sun)
  window_view_for(season) -> RGBA   season in spring|summer|autumn|winter|night  (v2: tools/bg_window_cherry.py)
  make_camera() / make_door_camera() -> paint.Camera of each view
"""
from __future__ import annotations

import math
import os
import sys

import numpy as np
import cv2

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from lib import core, paint, fx  # noqa: E402

F32 = np.float32
C = core.hex_rgb
CW, CH = 2304, 1296
CROP = (192, 108, 1920, 1080)          # the 1920x1080 framing inside each canvas
XS, XB, ZE, ZN, ZF = -1.40, -2.50, 5.0, 0.35, -0.30
DZ0, DZ1, DOOR_H, CEIL = 1.70, 3.50, 1.80, 2.35
SEAT = (-1.55, 0.30, 2.60)
CAB = dict(z0=2.00, z1=3.10, depth=0.36, top=0.94)
WIN = dict(z0=2.20, z1=2.98, y0=1.10, y1=1.50)
SUN_DIR = np.array([-1.0, -0.50, -0.22]); SUN_DIR = SUN_DIR / np.linalg.norm(SUN_DIR)
BULB = np.array([-1.25, 2.00, 2.45])     # pendant bulb over the step, between cabinet and door
RIGS = ("shade", "sun", "night")
SUN_RGB = C("#FFF1C9") * np.array([1.04, 1.03, 1.0], F32)
BULB_RGB = C("#FFC878")
NIGHT_OUT = C("#34406B")
PAPER_AMT = 0.008                        # paper tooth (director: ~30% of the first pass)


def make_camera():
    cam = paint.Camera((-0.55, 1.0, 0.0), -14.0, 0.0, 1550.0, 0.0, 0.0)
    p, _ = cam.project([SEAT])
    tx, ty = CROP[0] + 0.40 * 1920, CROP[1] + 0.62 * 1080
    return paint.Camera((-0.55, 1.0, 0.0), -14.0, 0.0, 1550.0, tx - p[0, 0], ty - p[0, 1])


def make_door_camera():
    """Reverse angle: ~1.6 m behind the seat (inside the 'removed' back wall, the usual 4th-wall
    cheat), 0.9 m high, square on to the door; door centre at 0.55 W of the 1920 crop."""
    pos, f = (-3.15, 0.90, 2.92), 1300.0
    cam = paint.Camera(pos, 90.0, 0.0, f, 0.0, 0.0)
    p, _ = cam.project([(0.0, 0.90, 0.5 * (DZ0 + DZ1))])
    tx, ty = CROP[0] + 0.55 * 1920, CROP[1] + 590
    return paint.Camera(pos, 90.0, 0.0, f, tx - p[0, 0], ty - p[0, 1])

# ------------------------------------------------------------------ helpers

def face_maps(cam, O, eu, ev, U, V):
    """Per-pixel plane coords (u, v) [m] + world points for the quad O + [0,U]eu + [0,V]ev.
    Returns (mask(H,W), bbox, u, v, P) - u, v, P cover the bbox only."""
    O, eu, ev = (np.asarray(a, np.float64) for a in (O, eu, ev))
    quad = np.array([O, O + eu * U, O + eu * U + ev * V, O + ev * V])
    q, d = cam.project(quad)
    if d.min() < 0.02:
        return np.zeros((CH, CW), F32), None, None, None, None
    mask = paint.poly_mask((CH, CW), [q])
    ys, xs = np.nonzero(mask > 0)
    if len(ys) == 0:
        return mask, None, None, None, None
    x0, x1, y0, y1 = xs.min(), xs.max() + 1, ys.min(), ys.max() + 1
    yy, xx = np.mgrid[y0:y1, x0:x1].astype(np.float64)
    dirs = (cam.F[None, None, :] + cam.R[None, None, :] * ((xx - cam.cx) / cam.f)[..., None]
            - cam.U[None, None, :] * ((yy - cam.cy) / cam.f)[..., None])
    n = np.cross(eu, ev)
    denom = dirs @ n
    t = ((O - cam.pos) @ n) / np.where(np.abs(denom) < 1e-9, 1e-9, denom)
    P = cam.pos + dirs * t[..., None]
    return mask, (x0, y0, x1, y1), ((P - O) @ eu).astype(F32), ((P - O) @ ev).astype(F32), P.astype(F32)


def sample_tex(tex, u, v, tpm, P, cam):
    """Sample a UV texture (texels per metre) with a cheap 2-level mip chosen by distance."""
    mx = (u * tpm).astype(F32); my = (v * tpm).astype(F32)
    hi = cv2.remap(tex, mx, my, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)
    lo = cv2.remap(cv2.GaussianBlur(tex, (0, 0), 1.3), mx, my, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)
    foot = tpm * np.linalg.norm(P - cam.pos.astype(F32), axis=-1) / cam.f
    k = np.clip((foot - 1.4) / 1.5, 0, 1)[..., None]
    return hi + (lo - hi) * k


def desat(c, k=0.15):
    c = np.asarray(c, F32)
    y = float(c @ np.array([0.3, 0.55, 0.15], F32))
    return (c + (y - c) * k).astype(F32)


def ao_edge(v, lo, hi, width=0.10, amt=0.35):
    a = np.exp(-np.maximum(v - lo, 0) / width) + np.exp(-np.maximum(hi - v, 0) / width)
    return 1.0 - amt * np.clip(a, 0, 1)

# ------------------------------------------------------------- light rigs

def ambient_day(P, normal, kind):
    door_c = np.array([0.0, 1.0, 0.5 * (DZ0 + DZ1)], F32)
    d = np.linalg.norm(P - door_c, axis=-1)
    to_door = (door_c - P) / np.maximum(d[..., None], 1e-3)
    facing = np.clip(to_door @ np.asarray(normal, F32), 0, 1)
    b = np.exp(-d / 2.4) * (0.35 + 0.75 * facing)
    if kind == "floor":
        b = b * 0.9 + 0.05
    shadow = np.array([0.44, 0.47, 0.66], F32)
    bounce = np.array([1.02, 0.92, 0.78], F32)
    k = np.clip(b * 1.3, 0, 1)[..., None]
    return shadow + (bounce - shadow) * k


def light(rig, P, normal, kind="wall"):
    """RGB light multiplier of a rig at world points P (...,3) for a surface normal."""
    n = np.asarray(normal, F32); n = n / (np.linalg.norm(n) + 1e-9)
    if rig == "night":
        d = P - BULB.astype(F32)
        dist = np.linalg.norm(d, axis=-1)
        ldir = -d / np.maximum(dist[..., None], 1e-3)
        ndl = np.clip(ldir @ n, 0, 1)
        down = np.clip(-d[..., 1] / np.maximum(dist, 1e-3), 0, 1)
        lobe = 0.16 + 0.84 * down ** 1.5                     # pendant shade: the light pools downward
        fall = 1.0 / (1.0 + (dist / 1.5) ** 2)
        amb = np.array([0.19, 0.16, 0.32], F32)              # blue-violet night ambient (#4A3F5E family)
        cool = np.array([0.04, 0.06, 0.13], F32) * np.exp(-np.abs(P[..., 0:1]) / 1.2)  # faint blue from the glass
        return amb + cool + BULB_RGB * (3.0 * fall * lobe * (0.12 + 0.88 * ndl))[..., None]
    amb = ambient_day(P, n, kind)
    if rig == "shade":
        return amb
    ndl = max(0.0, float(-SUN_DIR @ n))
    return amb + SUN_RGB * (0.25 + 1.05 * ndl)

# --------------------------------------------------------- textures (UV)

def tex_concrete(U, V, tpm, seed):
    h, w = int(V * tpm), int(U * tpm)
    t = paint.concrete_tex((h, w), seed, C("#9A938A"), amt=0.03)
    t *= (1 + paint.noise((h, w), 220, (seed, "wear"), 3)[..., None] * 0.05)
    return t


def tex_plaster(U, V, tpm, seed, base="#E3D6BE", stains=()):
    """Calm hand-trowelled plaster: very subtle large-scale value variation + faint stains."""
    h, w = int(V * tpm), int(U * tpm)
    t = paint.plaster_tex((h, w), seed, C(base), amt=0.008)
    big = paint.noise((h, w), 0.9 * tpm, (seed, "big"), 2)
    t *= (1 + big[..., None] * 0.06)
    for i, (su, sv, sr, st) in enumerate(stains):        # (u m, v m, radius m, strength)
        yy, xx = np.mgrid[0:h, 0:w].astype(F32)
        dd = np.hypot((xx - su * tpm) / (sr * tpm), (yy - sv * tpm) / (sr * tpm * 0.8))
        dd = dd + paint.noise((h, w), sr * tpm * 0.4, (seed, "st", i), 2) * 0.9
        m = np.clip(1.2 - dd, 0, 1) ** 1.5
        t *= (1 - st * m[..., None] * np.array([0.9, 1.0, 1.15], F32))
    return t


def tex_planks(U, V, tpm, seed, base, plank_w=0.12, along="u", var=0.03, strokes=(2, 3), grain=(1, 2),
               gap=True, sat=0.15):
    """Painted planks: per-plank flat base colour, 2-3 broad tonal strokes along the length,
    1-2 thin sparse grain lines, crisp thin dark gaps between planks."""
    if along == "v":
        t = tex_planks(V, U, tpm, seed, base, plank_w, "u", var, strokes, grain, gap, sat)
        return np.ascontiguousarray(t.transpose(1, 0, 2))
    h, w = max(4, int(round(V * tpm))), max(4, int(round(U * tpm)))
    r = core.rng("planks", seed)
    base = desat(C(base) if isinstance(base, str) else base, sat)
    out = np.empty((h, w, 3), F32)
    xs = np.arange(w, dtype=F32)[None, :]
    y, seams = 0.0, []
    while y < h - 0.5:
        pw = plank_w * tpm * r.uniform(0.9, 1.1)
        ya, yb = int(round(y)), int(round(min(h, y + pw)))
        if yb <= ya:
            break
        c = base * (1 + r.normal(0, var)) + r.normal(0, var * 0.2, 3).astype(F32)
        sub = np.empty((yb - ya, w, 3), F32); sub[...] = c
        vv = (np.arange(yb - ya, dtype=F32)[:, None] + 0.5) / (yb - ya)
        for k in range(int(r.integers(strokes[0], strokes[1] + 1))):
            vc = r.uniform(0.25, 0.75); vw = r.uniform(0.25, 0.5)
            u0 = r.uniform(-0.3, 0.55) * w; ln = r.uniform(0.45, 1.3) * w
            amp = r.uniform(0.03, 0.06) * r.choice([-1.0, 1.0])
            ctrl = r.normal(0, 0.05, 7)
            vcx = vc + np.interp(xs[0], np.linspace(0, w, 7), ctrl)[None, :]
            across = np.clip((1 - np.abs(vv - vcx) / (vw * 0.5)) / 0.3, 0, 1)
            tt = (xs - u0) / ln
            along_p = np.clip(tt / 0.05, 0, 1) * np.clip((1 - tt) / 0.12, 0, 1)
            sub *= (1 + amp * across * along_p)[..., None]
        for k in range(int(r.integers(grain[0], grain[1] + 1))):
            n_pts = max(6, w // 90)
            gx = np.linspace(-5, w + 5, n_pts)
            gy = (yb - ya) * r.uniform(0.3, 0.7) + np.cumsum(r.normal(0, 0.12, n_pts)) * (yb - ya) * 0.15
            gy = np.clip(gy, 1.5, yb - ya - 1.5)
            segs = []
            i0 = 0
            while i0 < n_pts - 1:                        # broken: a few separate runs
                i1 = min(n_pts, i0 + int(r.integers(2, 6)))
                if r.uniform() < 0.75:
                    segs.append(np.stack([gx[i0:i1], gy[i0:i1]], 1))
                i0 = i1
            segs = [s_ for s_ in segs if len(s_) >= 2]
            if segs:
                gm = paint.line_mask((yb - ya, w), segs, width=max(0.8, tpm * 0.0022))
                sub += (c * 0.74 - sub) * (gm * r.uniform(0.35, 0.55))[..., None]
        out[ya:yb] = sub
        seams.append(yb)
        y += pw
    if gap:
        gw = max(1.2, tpm * 0.0035)
        m = np.zeros((h, 1), F32)
        rows = np.arange(h, dtype=F32)[:, None]
        for s_ in seams[:-1]:
            m = np.maximum(m, np.clip(gw / 2 + 0.5 - np.abs(rows - s_), 0, 1))
        out = out + (base * 0.36 - out) * m[..., None]
    return np.clip(out, 0, 1).astype(F32)

# ------------------------------------------------------------- the painter

class Painter:
    """Accumulates the room for every rig at once (same geometry/strokes for all rigs)."""

    def __init__(self, cam):
        self.cam = cam
        self.img = {r: np.zeros((CH, CW, 3), F32) for r in RIGS}
        self.alpha = np.zeros((CH, CW), F32)
        self.fid = np.zeros((CH, CW), np.uint8)

    def put(self, fid, mask, bb, rgbs, alpha=True):
        x0, y0, x1, y1 = bb
        m = mask[y0:y1, x0:x1]
        for r in RIGS:
            sub = self.img[r][y0:y1, x0:x1]
            sub += (np.clip(rgbs[r], 0, 1.6) - sub) * m[..., None]
        if alpha:
            self.alpha[y0:y1, x0:x1] = np.maximum(self.alpha[y0:y1, x0:x1], m)
        self.fid[y0:y1, x0:x1][m > 0.5] = fid

    def surface(self, fid, O, eu, ev, U, V, tex, tpm, normal, kind, ao=None):
        mask, bb, u, v, P = face_maps(self.cam, O, eu, ev, U, V)
        if bb is None:
            return None
        alb = sample_tex(tex, u, v, tpm, P, self.cam)
        aof = ao(u, v, P)[..., None] if ao is not None else 1.0
        self.put(fid, mask, bb, {r: alb * light(r, P, normal, kind) * aof for r in RIGS})
        return mask, bb, u, v, P

    def wood(self, fid, O, eu, ev, U, V, base, normal, seed, along="u", plank_w=None, kind="wall"):
        """A wooden part painted as planks (plank_w None = one board)."""
        tpm = 700 if max(U, V) < 1.2 else 520
        pw = plank_w if plank_w is not None else (V if along == "u" else U) + 0.01
        tex = tex_planks(U, V, tpm, seed, base, plank_w=pw, along=along, strokes=(1, 2) if plank_w is None else (2, 3),
                         grain=(0, 1) if plank_w is None else (1, 2), gap=plank_w is not None)
        return self.surface(fid, O, eu, ev, U, V, tex, tpm, normal, kind)

    def flat(self, fid, mask, bb, rgb, P0, normal, kind="wall"):
        """Constant albedo (or bbox image) lit by each rig at a single point P0."""
        P0 = np.asarray(P0, F32)[None, None, :]
        self.put(fid, mask, bb, {r: np.asarray(rgb, F32) * light(r, P0, normal, kind) for r in RIGS})

    def prop(self, items, P0, normal, fid=40):
        """items = [(mask_local, bbox, colour, alpha)] painted in order, lit at P0."""
        P0 = np.asarray(P0, F32)[None, None, :]
        Lm = {r: light(r, P0, normal, "wall")[0, 0] for r in RIGS}
        for m, bb, col, a in items:
            if m is None:
                continue
            for r in RIGS:
                paint.paint_local(self.img[r], m, bb, np.clip(np.asarray(col, F32) * Lm[r], 0, 1.4), a)
            x0, y0, x1, y1 = bb
            self.alpha[y0:y1, x0:x1] = np.maximum(self.alpha[y0:y1, x0:x1], m * a)
            self.fid[y0:y1, x0:x1][m * a > 0.5] = fid

    def strokes(self, clip, strokes, P0, normal):
        """Brush strokes on a prop: strokes = [(pts (N,2), width, colour, alpha)], clipped to clip=(mask,bbox)."""
        m0, bb = clip
        if m0 is None:
            return
        x0, y0, x1, y1 = bb
        P0 = np.asarray(P0, F32)[None, None, :]
        Lm = {r: light(r, P0, normal, "wall")[0, 0] for r in RIGS}
        for pts, wd, col, a in strokes:
            lm = paint.line_mask((y1 - y0, x1 - x0), [np.asarray(pts, np.float64) - [x0, y0]], width=wd, taper=0.55)
            lm = lm * m0
            for r in RIGS:
                paint.paint_local(self.img[r], lm, bb, np.clip(np.asarray(col, F32) * Lm[r], 0, 1.4), a)

# ---------------------------------------------------------------- the set

def door_parts():
    """World geometry of the door: frame parts (room) and the two sliding panels.
    Panel 'left' (as seen from the hall = +Z side, Z 2.57..3.50) runs in the OUTER track and slides
    toward -Z behind panel 'right' (Z 1.70..2.63, inner track)."""
    frame = []
    for zc in (DZ0 - 0.06, DZ1 + 0.06):
        frame.append(((-0.06, 0.0, zc - 0.06), (0, 0, 1), (0, 1, 0), 0.12, 2.5, "#5C3F2C", (-1, 0, 0), ("post", zc), "v"))
        frame.append(((-0.06, 0.0, zc - 0.06), (1, 0, 0), (0, 1, 0), 0.06, 2.5, "#4E3424", (0, 0, -1), ("posts", zc), "v"))
        frame.append(((-0.06, 0.0, zc + 0.06), (1, 0, 0), (0, 1, 0), 0.06, 2.5, "#4E3424", (0, 0, 1), ("postn", zc), "v"))
    frame.append(((-0.05, DOOR_H, DZ0 - 0.06), (0, 0, 1), (0, 1, 0), DZ1 - DZ0 + 0.12, 0.11, "#5C3F2C", (-1, 0, 0), "lintel", "u"))
    frame.append(((-0.04, DOOR_H + 0.11, DZ0 - 0.06), (0, 0, 1), (0, 1, 0), DZ1 - DZ0 + 0.12, 0.04, "#5C3F2C", (-1, 0, 0), "trb", "u"))
    frame.append(((-0.04, DOOR_H + 0.50, DZ0 - 0.06), (0, 0, 1), (0, 1, 0), DZ1 - DZ0 + 0.12, 0.06, "#5C3F2C", (-1, 0, 0), "trt", "u"))
    transom = np.array([(-0.01, DOOR_H + 0.15, DZ0 + 0.02), (-0.01, DOOR_H + 0.15, DZ1 - 0.02),
                        (-0.01, DOOR_H + 0.50, DZ1 - 0.02), (-0.01, DOOR_H + 0.50, DZ0 + 0.02)])
    panels = {}
    zm = 0.5 * (DZ0 + DZ1)
    for name, (z0, z1, xoff) in (("right", (DZ0, zm + 0.03, -0.035)), ("left", (zm - 0.03, DZ1, -0.012))):
        st, rail = 0.055, 0.05
        wood = [((z0, 0.0), (st, DOOR_H), "v"), ((z1 - st, 0.0), (st, DOOR_H), "v"), ((z0, DOOR_H - rail), (z1 - z0, rail), "u"),
                ((z0, 0.0), (z1 - z0, 0.42), "u"), ((z0, 0.86), (z1 - z0, 0.028), "u"), ((z0, 1.30), (z1 - z0, 0.028), "u"),
                ((0.5 * (z0 + z1) - 0.014, 0.42), (0.028, DOOR_H - rail - 0.42), "v")]
        wq = []
        for (zz, yy), (dz, dy), al in wood:
            wq.append(((xoff, yy, zz), (0, 0, 1), (0, 1, 0), dz, dy, al))
        glass = []
        zmid = 0.5 * (z0 + z1)
        for (ya, yb) in ((0.42, 0.86), (0.888, 1.30), (1.328, DOOR_H - rail)):
            for (za, zb) in ((z0 + st, zmid - 0.014), (zmid + 0.014, z1 - st)):
                glass.append(np.array([(xoff + 0.005, ya, za), (xoff + 0.005, ya, zb), (xoff + 0.005, yb, zb), (xoff + 0.005, yb, za)]))
        panels[name] = dict(z=(z0, z1), x=xoff, wood=wq, glass=glass)
    return frame, transom, panels


def glow_glass(cam, quads, mode, seed="door"):
    """RGBA of patterned frosted glass seen from inside: mode 'day' (warm glow) or 'night' (#34406B)."""
    m_all = np.zeros((CH, CW), F32)
    for q3 in quads:
        q, _ = cam.project(q3)
        m_all = np.maximum(m_all, paint.poly_mask((CH, CW), [q]))
    yy = np.linspace(0, 1, CH, dtype=F32)[:, None] * np.ones((1, CW), F32)
    col = np.empty((CH, CW, 3), F32)
    pat = paint.frosted_glass_tex((CH, CW), seed, cell=9)
    if mode == "day":
        col[...] = C("#FFF1C9")
        col *= (1.0 + 0.05 * (1 - yy))[..., None]
        sil = np.zeros((CH, CW), F32)    # blurred silhouettes through the glass: shrub, eave, mailbox post
        pq, pd = cam.project([(0.35, 0.55, 2.05)])
        rr = cam.f * 0.32 / max(pd[0], 0.1)
        t = np.linspace(0, 2 * np.pi, 40)
        bush = np.stack([pq[0][0] + np.cos(t) * rr * 0.35 * (1 + 0.2 * np.sin(5 * t)), pq[0][1] + np.sin(t) * rr * (1 + 0.15 * np.cos(7 * t))], 1)
        sil = np.maximum(sil, paint.poly_mask((CH, CW), [bush]))
        eq, _ = cam.project([(0.3, 1.70, DZ0), (0.3, 1.70, DZ1), (0.3, 1.82, DZ1), (0.3, 1.82, DZ0)])
        sil = np.maximum(sil, paint.poly_mask((CH, CW), [eq]) * 0.7)
        sil = cv2.GaussianBlur(sil, (0, 0), 9)
        col += (C("#B9B58E") - col) * (sil * 0.45)[..., None]
        col *= (1 + 0.035 * np.tanh(pat))[..., None]
    else:
        col[...] = NIGHT_OUT
        col *= (0.85 + 0.25 * (1 - yy))[..., None]
        bq, bd = cam.project([BULB * np.array([0.0, 1, 1]) + np.array([0.0, -0.4, 0.0])])
        gx = np.arange(CW, dtype=F32)[None, :]
        sheen = np.exp(-(((gx - bq[0][0]) / 260.0) ** 2 + ((yy * CH - bq[0][1]) / 380.0) ** 2))
        col += (C("#8E7A78") - col) * (sheen * 0.35)[..., None]
        col *= (1 + 0.05 * np.tanh(pat))[..., None]
    er = cv2.erode((m_all > 0.5).astype(np.uint8), np.ones((5, 5), np.uint8)).astype(F32)
    col *= (0.93 + 0.07 * cv2.GaussianBlur(er, (0, 0), 1.5))[..., None]
    return np.dstack([np.clip(col, 0, 1), m_all]).astype(F32)


def paint_window_view(cam, win_glass, season="spring"):
    """View through the small window, v2: one cherry tree all year (tools/bg_window_cherry.py)."""
    from tools import bg_window_cherry
    return bg_window_cherry.paint_window_season(cam, win_glass, season, (CW, CH))


def paint_window_view_v1(cam, win_glass, season="spring"):
    """v1 (until 2026-11-06): crown_blobs / clump_layer masses on a per-season branch.  Kept for comparison."""
    q, _ = cam.project(win_glass)
    x0, y0 = np.floor(q.min(0)).astype(int) - 12
    x1, y1 = np.ceil(q.max(0)).astype(int) + 12
    w, h = x1 - x0, y1 - y0
    pal = dict(spring=("#BFDDF0", "#EAF2F0", ["#B77C93", "#E79AB0", "#F4C6D0", "#FBE3E6"], "#4E3A3E"),
               summer=("#8FA3B0", "#C6D0D4", ["#2F5A3A", "#4F7F45", "#5E8F4A", "#86AE62"], "#3E3A34"),
               autumn=("#A9C3D6", "#EDE6D6", ["#7A3E2A", "#C46A3A", "#E0A050", "#F0C27A"], "#4A3830"),
               winter=("#C9D6E4", "#EEF2F6", ["#8A96A8", "#C3CCDA", "#E6ECF4", "#F4F6FA"], "#5A5660"),
               night=("#28305A", "#3C4876", ["#15172C", "#1C1E36", "#252740", "#30304C"], "#111226"))[season]
    img = paint.vgrad((h, w), 0, h, C(pal[0]), C(pal[1]))
    hill = np.clip((np.linspace(0, 1, h)[:, None] - (0.78 + 0.05 * np.sin(np.linspace(0, 3, w)[None, :]))) * 30, 0, 1)
    img += ((C("#9FB3B8") if season != "night" else C("#20243A")) - img) * (hill * 0.6)[..., None]
    br = paint.wobble(np.array([[-0.1 * w, 0.25 * h], [0.35 * w, 0.32 * h], [0.7 * w, 0.18 * h], [1.1 * w, 0.22 * h]]), 2.0, 40, ("wb", season))
    m_br = paint.line_mask((h, w), [br], width=max(2.5, h * 0.035), taper=0.3)
    tw = [np.array([[0.35 * w, 0.32 * h], [0.45 * w, 0.55 * h], [0.5 * w, 0.62 * h]]), np.array([[0.62 * w, 0.21 * h], [0.66 * w, 0.05 * h]])]
    m_br = np.maximum(m_br, paint.line_mask((h, w), tw, width=max(1.5, h * 0.02), taper=0.5))
    img += (C(pal[3]) - img) * m_br[..., None]
    blobs = [paint.crown_blobs(cxr * w, cyr * h, rr * h * 1.4, rr * h, ("wcl", season, cxr), n=14, rmin=0.25, rmax=0.5)
             for cxr, cyr, rr in ((0.18, 0.28, 0.16), (0.42, 0.40, 0.20), (0.62, 0.20, 0.17), (0.86, 0.22, 0.15), (0.5, 0.62, 0.12))]
    rgb, mk, _ = paint.clump_layer((h, w), np.vstack(blobs), [C(c) for c in pal[2]], ("wcl", season), light=(0.6, -0.7, 0.5),
                                   edge_rough=1.5, edge_scale=4)
    img += (rgb - img) * (mk * (0.5 if season == "winter" else 0.85))[..., None]
    out = np.zeros((CH, CW, 4), F32)
    xa, ya = max(0, x0), max(0, y0)
    xb, yb = min(CW, x1), min(CH, y1)
    out[ya:yb, xa:xb, :3] = img[ya - y0:yb - y0, xa - x0:xb - x0]
    out[..., 3] = cv2.dilate(paint.poly_mask((CH, CW), [q]), np.ones((5, 5), np.uint8))
    out[..., :3] = out[..., :3] * 0.94 + (C("#E9D9BC") if season != "night" else C("#6A5A50")) * 0.06
    return out


def win_glass_world():
    wz0, wz1, wy0, wy1 = WIN["z0"], WIN["z1"], WIN["y0"], WIN["y1"]
    fr = 0.045
    return np.array([(XB + 0.005, wy0 + fr, wz0 + fr), (XB + 0.005, wy0 + fr, wz1 - fr),
                     (XB + 0.005, wy1 - fr, wz1 - fr), (XB + 0.005, wy1 - fr, wz0 + fr)])


def _ell(cx, cy, rx, ry, rot=0.0, n=48, wob=0.0, seed=0):
    t = np.linspace(0, 2 * np.pi, n, endpoint=False)
    r = 1 + (wob * np.interp(t, np.linspace(0, 2 * np.pi, 9), core.rng("ell", seed).normal(0, 1, 9)) if wob else 0)
    x = np.cos(t) * rx * r; y = np.sin(t) * ry * r
    c, s = math.cos(rot), math.sin(rot)
    return np.stack([cx + x * c - y * s, cy + x * s + y * c], 1)


def paint_set(view):
    """Paint the set for one camera view.  Returns a dict of results (painter, extra layers, info)."""
    cam = make_camera() if view == "s03" else make_door_camera()
    S = Painter(cam)
    tpm = 520
    out = dict(cam=cam, view=view)
    # ---- far end wall (Z=ZE) + doorway into the house with a plain indigo noren -----------
    S.surface(1, (XB, 0.0, ZE), (1, 0, 0), (0, 1, 0), -XB, 2.5,
              tex_plaster(2.6, 2.5, tpm * 0.8, "end", base="#D9CCB4", stains=((1.95, 0.55, 0.22, 0.05),)),
              tpm * 0.8, (0, 0, -1), "wall", ao=lambda u, v, P: ao_edge(v, 0.0, 2.5, 0.12, 0.3))
    op = face_maps(cam, (-2.36, 0.30, ZE - 0.01), (1, 0, 0), (0, 1, 0), 0.76, 1.78)
    if op[1] is not None:
        mask, bb, ou, ov, oP = op
        dark = np.empty(ou.shape + (3,), F32); dark[...] = C("#2F2B3C")
        e_ = 320.0
        rect = (np.clip((ou - 0.30) * e_, 0, 1) * np.clip((0.68 - ou) * e_, 0, 1) *
                np.clip((ov - 0.10) * e_, 0, 1) * np.clip((1.62 - ov) * e_, 0, 1))
        ku = np.abs(((ou - 0.30) / 0.095 + 0.5) % 1.0 - 0.5) * 0.095
        kv = np.abs(((ov - 0.10) / 0.19 + 0.5) % 1.0 - 0.5) * 0.19
        kum = np.clip(1 - (np.minimum(ku, kv) - 0.002) * e_, 0, 1)
        paper_c = C("#B9A78A") * (0.88 + 0.12 * np.clip((ov - 0.1) / 1.5, 0, 1))[..., None]
        dark += (paper_c - dark) * (rect * (0.32 - 0.16 * kum))[..., None]
        S.put(2, mask, bb, {"shade": dark, "sun": dark, "night": dark * np.array([0.55, 0.5, 0.6], F32)})
    for k, (u0, u1) in enumerate(((-2.36, -1.99), (-1.97, -1.60))):
        nq = np.array([(u0, 2.06, ZE - 0.03), (u1, 2.06, ZE - 0.03), (u1 - 0.01, 1.36, ZE - 0.03), (u0 + 0.01, 1.38, ZE - 0.03)])
        q, d = cam.project(nq)
        if d.min() < 0.05:
            continue
        m = paint.poly_mask((CH, CW), [paint.wobble(q, 0.5, 20, ("noren", k), closed=True)])
        ys, xs = np.nonzero(m > 0)
        if len(ys) == 0:
            continue
        bb = (xs.min(), ys.min(), xs.max() + 1, ys.max() + 1)
        col = np.empty((bb[3] - bb[1], bb[2] - bb[0], 3), F32); col[...] = C("#2E3F6A")
        xx = np.arange(bb[0], bb[2], dtype=F32)[None, :]
        col *= (0.94 + 0.06 * np.sin((xx - bb[0]) / 11.0))[..., None]          # soft cloth folds
        if k == 1:   # a small, subtle white line near the bottom corner
            lq, _ = cam.project(np.array([(u1 - 0.13, 1.47, ZE - 0.035), (u1 - 0.04, 1.47, ZE - 0.035)]))
            lm = paint.line_mask((bb[3] - bb[1], bb[2] - bb[0]), [lq - [bb[0], bb[1]]], width=2.0)
            col += (C("#D9D4C6") - col) * (lm * 0.55)[..., None]
        S.flat(2, m, bb, col, (0.5 * (u0 + u1), 1.7, ZE), (0, 0, -1))
    for (x0_, w_) in ((-2.42, 0.07), (-1.60, 0.07)):
        S.wood(2, (x0_, 0.30, ZE - 0.02), (1, 0, 0), (0, 1, 0), w_, 1.85, "#4E3828", (0, 0, -1), ("dwp", x0_), along="v")
    S.wood(2, (-2.45, 2.06, ZE - 0.02), (1, 0, 0), (0, 1, 0), 0.95, 0.09, "#4E3828", (0, 0, -1), "dwl")
    # ---- back wall (s03 only: behind the door-view camera) ---------------------------
    if view == "s03":
        S.surface(3, (XB, 0.30, ZN), (0, 0, 1), (0, 1, 0), ZE - ZN, 2.2,
                  tex_plaster(ZE - ZN, 2.2, tpm, "back", stains=((3.55, 0.25, 0.30, 0.06), (1.0, 1.7, 0.25, 0.03))),
                  tpm, (1, 0, 0), "wall",
                  ao=lambda u, v, P: ao_edge(v, 0.0, 9.0, 0.10, 0.35) * ao_edge(u, -9, ZE - ZN, 0.15, 0.3))
    # ---- door wall (X=0) ----------------------------------------------------------------
    z_start = ZF if view == "door" else ZN
    S.surface(4, (0.0, 0.0, z_start), (0, 0, 1), (0, 1, 0), ZE - z_start, CEIL,
              tex_plaster(ZE - z_start, CEIL, tpm * 0.7, "dwall", base="#DCCFB7", stains=((1.0, 1.0, 0.18, 0.035),)),
              tpm * 0.7, (-1, 0, 0), "wall", ao=lambda u, v, P: ao_edge(v, 0.0, CEIL, 0.12, 0.3))
    if view == "door":
        S.surface(15, (XB - 1.2, 0.0, ZF), (1, 0, 0), (0, 1, 0), -XB + 1.2, CEIL,
                  tex_plaster(-XB + 1.2, CEIL, tpm * 0.7, "fwall", base="#D8CBB3"), tpm * 0.7, (0, 0, 1), "wall")
        S.wood(16, (XB - 1.2, CEIL, ZF), (0, 0, 1), (1, 0, 0), ZE - ZF, -XB + 1.2, "#5A4334", (0, -1, 0), "ceil",
               along="u", plank_w=0.30, kind="floor")
    # ---- wall trim on the door wall: baseboards, nageshi rail at the lintel height, corner post ----
    S.wood(17, (-0.012, 0.0, z_start), (0, 0, 1), (0, 1, 0), DZ0 - 0.12 - z_start, 0.07, "#4E3828", (-1, 0, 0), "bb1")
    S.wood(17, (-0.012, 0.0, DZ1 + 0.12), (0, 0, 1), (0, 1, 0), ZE - 0.11 - DZ1 - 0.12, 0.07, "#4E3828", (-1, 0, 0), "bb2")
    S.wood(17, (-0.018, DOOR_H, z_start), (0, 0, 1), (0, 1, 0), DZ0 - 0.12 - z_start, 0.11, "#5C3F2C", (-1, 0, 0), "nag1")
    S.wood(17, (-0.018, DOOR_H, DZ1 + 0.12), (0, 0, 1), (0, 1, 0), ZE - 0.11 - DZ1 - 0.12, 0.11, "#5C3F2C", (-1, 0, 0), "nag2")
    S.wood(17, (-0.03, 0.0, ZE - 0.11), (0, 0, 1), (0, 1, 0), 0.11, CEIL, "#5C3F2C", (-1, 0, 0), "cpost", along="v")
    # ---- floors + step ------------------------------------------------------------------------
    S.surface(5, (XB - (1.2 if view == "door" else 0.0), 0.30, z_start), (0, 0, 1), (1, 0, 0), ZE - z_start,
              XS - 0.12 - XB + (1.2 if view == "door" else 0.0),
              tex_planks(ZE - z_start, XS - 0.12 - XB + 1.2, tpm, "hall", "#8A715C", plank_w=0.12),
              tpm, (0, 1, 0), "floor", ao=lambda u, v, P: ao_edge(v, 0.0, 99, 0.10, 0.25))
    S.surface(6, (XS - 0.06, 0.0, z_start), (0, 0, 1), (1, 0, 0), ZE - z_start, -XS + 0.06, tex_concrete(ZE - z_start, -XS + 0.06, tpm, "doma"),
              tpm, (0, 1, 0), "floor", ao=lambda u, v, P: ao_edge(v, 0.06, -XS + 0.06, 0.12, 0.45))
    S.surface(7, (XS - 0.025, 0.0, z_start), (0, 0, 1), (0, 1, 0), ZE - z_start, 0.175,
              tex_planks(ZE - z_start, 0.175, tpm, "riser", "#4A3729", plank_w=0.18, strokes=(1, 2), grain=(0, 1), gap=False),
              tpm, (1, 0, 0), "wall", ao=lambda u, v, P: ao_edge(v, 0.0, 0.175, 0.06, 0.55))
    S.surface(8, (XS, 0.16, z_start), (0, 0, 1), (0, 1, 0), ZE - z_start, 0.14,
              tex_planks(ZE - z_start, 0.14, tpm, "kface", "#5C4232", plank_w=0.15, strokes=(2, 3), grain=(1, 1), gap=False),
              tpm, (1, 0, 0), "wall")
    S.surface(9, (XS - 0.12, 0.30, z_start), (0, 0, 1), (1, 0, 0), ZE - z_start, 0.12,
              tex_planks(ZE - z_start, 0.12, tpm, "ktop", "#66493A", plank_w=0.13, strokes=(2, 3), grain=(1, 1), gap=False),
              tpm, (0, 1, 0), "floor")
    # ---- door frame + panels --------------------------------------------------------------
    frame, transom, panels = door_parts()
    for (O, eu, ev, U, V, col, nrm, sd, al) in frame:
        S.wood(10, O, eu, ev, U, V, col, nrm, sd, along=al)
    glass_quads = [transom]
    panel_layers = {}
    if view == "s03":
        for pi, name in enumerate(("right", "left")):
            p = panels[name]
            for (O, eu, ev, U, V, al) in p["wood"]:
                S.wood(11 + pi, O, eu, ev, U, V, "#6B4D38", (-1, 0, 0), ("dp", name, O), along=al)
            glass_quads += p["glass"]
    else:
        for name in ("right", "left"):
            p = panels[name]
            Pn = Painter(cam)
            for (O, eu, ev, U, V, al) in p["wood"]:
                Pn.wood(11, O, eu, ev, U, V, "#6B4D38", (-1, 0, 0), ("dp", name, O), along=al)
            panel_layers[name] = (Pn, p["glass"])
        glass_quads.append(transom)
    # ---- cabinet + window + objects (s03) ---------------------------------------------------
    if view == "s03":
        cz0, cz1, cd, ct = CAB["z0"], CAB["z1"], CAB["depth"], CAB["top"]
        cx = XB + cd
        S.wood(20, (XB, 0.30, cz0), (1, 0, 0), (0, 1, 0), cd, ct - 0.30, "#5E4534", (0, 0, -1), "cabside", along="v", plank_w=0.12)
        S.wood(21, (cx, 0.30, cz0), (0, 0, 1), (0, 1, 0), cz1 - cz0, ct - 0.30, "#6A4F3B", (1, 0, 0), "cabfront", along="v",
               plank_w=(cz1 - cz0) / 4.0)
        S.wood(22, (XB, ct, cz0 - 0.02), (0, 0, 1), (1, 0, 0), cz1 - cz0 + 0.04, cd + 0.025, "#77583F", (0, 1, 0), "cabtop", kind="floor")
        S.wood(23, (cx + 0.025, ct - 0.035, cz0 - 0.02), (0, 0, 1), (0, 1, 0), cz1 - cz0 + 0.04, 0.035, "#6A4A31", (1, 0, 0), "cabedge")
        wq3 = win_glass_world()
        wq, _ = cam.project(wq3)
        win_mask = paint.poly_mask((CH, CW), [wq])
        wz0, wz1, wy0, wy1 = WIN["z0"], WIN["z1"], WIN["y0"], WIN["y1"]
        fr = 0.045
        S.flat(24, *face_maps(cam, (XB, wy0, wz1), (-1, 0, 0), (0, 1, 0), 0.10, wy1 - wy0)[:2], C("#C9BBA2"), (XB, 1.3, wz1), (0, 0, -1))
        for (zz, yy), (dz, dy), al in [((wz0, wy0), (wz1 - wz0, fr), "u"), ((wz0, wy1 - fr), (wz1 - wz0, fr), "u"),
                                       ((wz0, wy0), (fr, wy1 - wy0), "v"), ((wz1 - fr, wy0), (fr, wy1 - wy0), "v"),
                                       ((0.5 * (wz0 + wz1) - 0.016, wy0), (0.032, wy1 - wy0), "v"),
                                       ((wz0, 0.5 * (wy0 + wy1) - 0.012), (wz1 - wz0, 0.024), "u")]:
            S.wood(25, (XB + 0.012, yy, zz), (0, 0, 1), (0, 1, 0), dz, dy, "#6B4A33", (1, 0, 0), ("wf", zz, yy), along=al)
        S.wood(26, (XB, wy0 - 0.03, wz0 - 0.03), (0, 0, 1), (1, 0, 0), wz1 - wz0 + 0.06, 0.05, "#7C583C", (0, 1, 0), "sill", kind="floor")
        out["win_mask"] = win_mask
        out["win_quad"] = wq
        out.update(paint_cabinet_objects(S, cam))
    # ---- glass holes / door opening -----------------------------------------------------------
    gm = np.zeros((CH, CW), F32)
    for q3 in glass_quads:
        q, d = cam.project(q3)
        if d.min() > 0.05:
            gm = np.maximum(gm, paint.poly_mask((CH, CW), [q]))
    keep = np.isin(S.fid, (10, 11, 12, 25, 40))       # 40 = vase + camellia, in front of the window glass
    if view == "s03":
        hole = np.clip(gm + out["win_mask"], 0, 1) * (~keep)
    else:
        oq, _ = cam.project(np.array([(0.0, 0.0, DZ0), (0.0, 0.0, DZ1), (0.0, DOOR_H, DZ1), (0.0, DOOR_H, DZ0)]))
        opening = paint.poly_mask((CH, CW), [oq])
        hole = np.clip(gm + opening, 0, 1) * (~np.isin(S.fid, (10,)))
        out["opening_quad"] = oq
    # ---- sandals, hat + shoehorn, umbrella stand ---------------------------------------
    paint_small_props(S, cam, view)
    # ---- screen-space brushwork: plaster + concrete only, clipped EXACTLY to each face -----
    vpz = cam.vp((0, 0, 1)) if view == "s03" else cam.vp((1, 0, 0))
    groups = [((6,), 40, 12, ("vp", tuple(vpz)), 0.45, 1.0, (0.32, 0.6), 0.022, 0.013),
              ((3, 4, 1, 15), 52, 18, -1.45, 0.16, 0.7, (0.25, 0.45), 0.014, 0.008)]
    var = paint.noise((CH, CW), 240, "gvar", 2); var /= var.std() + 1e-6
    for gi, (fids, Ls, Ws, ang, jit, dens, op_, vj, tj) in enumerate(groups):
        gmask = np.isin(S.fid, fids).astype(F32)
        if gmask.sum() < 10:
            continue
        ys, xs = np.nonzero(gmask)
        x0, y0, x1, y1 = max(0, xs.min() - 30), max(0, ys.min() - 30), min(CW, xs.max() + 31), min(CH, ys.max() + 31)
        exact = gmask[y0:y1, x0:x1]
        br = paint.Brush(Ls, Ws, seed=("gkb", gi), dry=0.5, taper=0.4)
        a2 = ang if not isinstance(ang, tuple) else ("vp", (ang[1][0] - x0, ang[1][1] - y0))
        for r in RIGS:
            sub = S.img[r][y0:y1, x0:x1]
            work = sub.copy()
            paint.brush_pass(work, sub.copy(), exact, br, ("gkp", gi), density=dens, angle=a2, angle_jitter=jit,
                             val_jitter=vj, temp_jitter=tj, sat_jitter=0.03, opacity=op_,
                             var_field=var[y0:y1, x0:x1], var_amount=0.01)
            sub += (work - sub) * exact[..., None]
    # ---- thin warm-dark lines on architectural details ------------------------------------
    lines = []
    def L3(a, b, fids):
        q, d = cam.project([a, b])
        if d.min() > 0.05:
            lines.append((q, fids))
    zs = z_start + (0.6 if view == "s03" else 0.0)
    L3((XS, 0.30, zs), (XS, 0.30, ZE), (8, 9)); L3((XS, 0.16, zs), (XS, 0.16, ZE), (7, 8))
    L3((XS - 0.12, 0.30, zs), (XS - 0.12, 0.30, ZE), (5, 9))
    L3((0, 0, zs), (0, 0, ZE), (4, 6, 10, 11, 12, 17)); L3((XS, 0, ZE), (0, 0, ZE), (1, 6))
    if view == "s03":
        L3((XB, 0.30, ZN), (XB, 0.30, ZE), (3, 5)); L3((XB, 0.30, ZE), (XS - 0.12, 0.30, ZE), (1, 2, 5))
        cx = XB + CAB["depth"]
        L3((cx, 0.30, CAB["z0"]), (cx, CAB["top"], CAB["z0"]), (20, 21))
        L3((cx, CAB["top"], CAB["z0"]), (cx, CAB["top"], CAB["z1"]), (21, 22, 23))
        L3((cx, 0.30, 0.5 * (CAB["z0"] + CAB["z1"])), (cx, CAB["top"] - 0.04, 0.5 * (CAB["z0"] + CAB["z1"])), (21,))
    else:
        L3((0, DOOR_H, DZ0), (0, DOOR_H, DZ1), (10,)); L3((0, 0.0, DZ0), (0, 0.0, DZ1), (6, 10))
    for zc in (DZ0 - 0.12, DZ1 + 0.12):
        L3((-0.06, 0, zc), (-0.06, 2.5, zc), (4, 10, 17))
    lm = np.zeros((CH, CW), F32)
    k5 = np.ones((5, 5), np.uint8)
    for i, (q, fids) in enumerate(lines):
        m_ = paint.line_mask((CH, CW), [paint.wobble(q, 0.5, 30, ("ln", view, i))], width=1.5, taper=0.4)
        ok_ = cv2.dilate(np.isin(S.fid, fids).astype(np.uint8), k5).astype(F32)
        lm = np.maximum(lm, m_ * ok_)
    lm *= np.clip(0.88 + paint.noise((CH, CW), 40, "lnbrk", 2) * 0.5, 0.7, 1.0)
    for r in RIGS:
        S.img[r] += (C("#3E2A22") - S.img[r]) * (lm * 0.5)[..., None]
    # ---- the polished edge of the step catches the light: crisp painted highlight ------------
    q, d = cam.project([(XS - 0.01, 0.299, max(z_start, 0.2) + (0.8 if view == "s03" else 0.0)), (XS - 0.01, 0.299, ZE)])
    if d.min() > 0.05:
        hl = paint.line_mask((CH, CW), [paint.wobble(q, 0.4, 40, "khl")], width=2.6 if view == "s03" else 2.2, taper=0.7)
        for r, col, a in (("shade", "#E9C99A", 0.55), ("sun", "#FFF1D2", 0.85), ("night", "#FFD9A0", 0.7)):
            S.img[r] += (C(col) - S.img[r]) * (hl * a)[..., None]
    # ---- night: soft glow in the air around the pendant bulb (just above the frame) ------------
    qb, db = cam.project([BULB])
    if db[0] > 0.1:
        yy_, xx_ = np.mgrid[0:CH, 0:CW].astype(F32)
        rr_ = np.hypot(xx_ - qb[0][0], (yy_ - qb[0][1]) * 1.15)
        glow = np.exp(-(rr_ / (cam.f * 0.30)) ** 2) * 0.22
        S.img["night"] += (BULB_RGB * 1.05 - S.img["night"]) * glow[..., None]
    # ---- paper (very light) ------------------------------------------------------------------
    pap = paint.paper((CH, CW), "genkan")
    for r in RIGS:
        S.img[r][:] = paint.apply_paper(S.img[r], pap, PAPER_AMT)
    out.update(painter=S, hole=hole, glass_quads=glass_quads, panels=panels, panel_layers=panel_layers)
    return out


def paint_cabinet_objects(S, cam):
    """Table clock, one-flower vase and the delivery slip (own layer) on the cabinet top."""
    ct = CAB["top"]
    res = {}
    t = np.linspace(0, 2 * np.pi, 60)
    # --- clock --------------------------------------------------------------------------------
    cc = np.array([XB + 0.16, ct + 0.095, 2.42])
    pc, dc = cam.project([cc])
    rr = cam.f * 0.075 / dc[0]
    cx_, cy_ = pc[0]
    hw_ = (CH, CW)
    L = lambda polys: paint.poly_mask_local(polys, clip_hw=hw_)
    m_body = L([_ell(cx_, cy_, rr * 0.80, rr)])
    m_side = L([_ell(cx_ + 0.10 * rr, cy_, rr * 0.80, rr)])
    m_face = L([_ell(cx_ - 0.02 * rr, cy_, rr * 0.62, rr * 0.78)])
    m_legs = L([np.array([[cx_ - rr * 0.45, cy_ + rr * 0.82], [cx_ - rr * 0.30, cy_ + rr * 0.82], [cx_ - rr * 0.42, cy_ + rr * 1.18], [cx_ - rr * 0.55, cy_ + rr * 1.18]]),
                np.array([[cx_ + rr * 0.35, cy_ + rr * 0.82], [cx_ + rr * 0.50, cy_ + rr * 0.82], [cx_ + rr * 0.58, cy_ + rr * 1.16], [cx_ + rr * 0.44, cy_ + rr * 1.16]])])
    m_bell = L([_ell(cx_, cy_ - rr * 1.05, rr * 0.22, rr * 0.16)])
    hands = paint.line_mask_local([np.array([[cx_ - 0.02 * rr, cy_], [cx_ - 0.12 * rr, cy_ - rr * 0.48]]),
                                   np.array([[cx_ - 0.02 * rr, cy_], [cx_ + 0.32 * rr, cy_ + rr * 0.10]])], width=max(1.4, rr * 0.06), clip_hw=hw_)
    ticks = paint.line_mask_local([np.array([[cx_ - 0.02 * rr + np.sin(a) * rr * 0.52, cy_ - np.cos(a) * rr * 0.66],
                                             [cx_ - 0.02 * rr + np.sin(a) * rr * 0.58, cy_ - np.cos(a) * rr * 0.73]])
                                   for a in np.arange(12) / 12 * 2 * np.pi], width=max(1.0, rr * 0.035), clip_hw=hw_)
    Pc, nc = cc, (1, 0, 0)
    S.prop([(m_legs[0], m_legs[1], C("#8C6A3A"), 1.0), (m_side[0], m_side[1], C("#8A6A36"), 1.0),
            (m_body[0], m_body[1], C("#B38B45"), 1.0), (m_bell[0], m_bell[1], C("#B38B45"), 1.0),
            (m_face[0], m_face[1], C("#F1E6CC"), 1.0), (ticks[0], ticks[1], C("#5A4A3A"), 1.0),
            (hands[0], hands[1], C("#3A2E28"), 1.0)], Pc, nc)
    S.strokes(m_body, [(np.stack([cx_ + np.cos(a_) * rr * 0.74, cy_ + np.sin(a_) * rr * 0.93], 1), max(1.5, rr * 0.10), C("#F4DCA0"), 0.75)
                       for a_ in [np.linspace(-1.3, 0.0, 10)]] +
              [(np.stack([cx_ + np.cos(a_) * rr * 0.72, cy_ + np.sin(a_) * rr * 0.9], 1), max(1.5, rr * 0.12), C("#7A5A2A"), 0.55)
               for a_ in [np.linspace(1.6, 3.0, 10)]], Pc, nc)
    S.strokes(m_face, [(np.array([[cx_ - rr * 0.42, cy_ - rr * 0.1], [cx_ - rr * 0.3, cy_ + rr * 0.5]]), max(1.5, rr * 0.16), C("#D9CBB0"), 0.5)], Pc, nc)
    res["clock_center"] = (cx_, cy_)
    def _hand(dx, dy):     # angle clockwise from 12 o'clock on the (elliptical) painted face + length
        return dict(angle_deg=round(math.degrees(math.atan2(dx / 0.62, -dy / 0.78)), 1), length_px=round(float(math.hypot(dx, dy) * rr), 1))
    res["clock"] = dict(world_center=[round(float(v), 4) for v in cc], radius_m=0.075, face_normal_world=[1.0, 0.0, 0.0],
                        face_center_px=[round(float(cx_ - 0.02 * rr), 1), round(float(cy_), 1)],
                        face_rx_px=round(float(rr * 0.62), 1), face_ry_px=round(float(rr * 0.78), 1),
                        minute_hand=_hand(-0.10, -0.48), hour_hand=_hand(0.34, 0.10),
                        hand_width_px=round(float(max(1.4, rr * 0.06)), 2), hand_color="#3A2E28", face_color="#F1E6CC",
                        note="canvas px (2304x1296); subtract s03_crop x,y for the S03 frame; angles on the painted ellipse")
    # --- vase + camellia ---------------------------------------------------------------------
    vc = np.array([XB + 0.15, ct, 2.86])
    pv, dv = cam.project([vc, vc + [0, 0.20, 0]])
    vx, vy = pv[0]; top_y = pv[1][1]
    hpx = vy - top_y
    wpx = cam.f * 0.045 / dv[0]
    pt = np.linspace(0, 1, 30)
    pw = wpx * (0.55 + 0.45 * np.sin(np.clip(pt * 1.4, 0, np.pi)) ** 0.8) * np.where(pt > 0.75, 0.45, 1.0)
    left = np.stack([vx - pw, vy - pt * hpx], 1); right = np.stack([vx + pw, vy - pt * hpx], 1)[::-1]
    m_vase = L([np.vstack([left, right])])
    m_vsh = L([np.vstack([left, np.stack([vx + pw * 0.15, vy - pt * hpx], 1)[::-1]])])
    stem = np.array([[vx, top_y], [vx - wpx * 0.3, top_y - hpx * 0.45], [vx - wpx * 1.2, top_y - hpx * 0.85]])
    m_stem = paint.line_mask_local([stem], width=max(1.2, wpx * 0.12), clip_hw=hw_)
    fl = stem[-1]
    tt = np.linspace(0, 2 * np.pi, 40)
    m_fl = L([np.stack([fl[0] + np.cos(tt) * wpx * 1.1 * (1 + 0.15 * np.cos(5 * tt)), fl[1] + np.sin(tt) * wpx * 0.85 * (1 + 0.15 * np.cos(5 * tt))], 1)])
    m_fc = L([_ell(fl[0], fl[1], wpx * 0.3, wpx * 0.25)])
    leaf = np.array([stem[1], stem[1] + [wpx * 1.6, -wpx * 0.6], stem[1] + [wpx * 2.2, -wpx * 0.2], stem[1] + [wpx * 1.4, wpx * 0.25]])
    m_leaf = L([leaf])
    Pv, nv = vc + [0, 0.12, 0], (1, 0, 0)
    S.prop([(m_vase[0], m_vase[1], C("#9DB8A8"), 1.0), (m_vsh[0], m_vsh[1], C("#6F8E86"), 1.0),
            (m_stem[0], m_stem[1], C("#4F5E3A"), 1.0), (m_leaf[0], m_leaf[1], C("#4E7A46"), 1.0),
            (m_fl[0], m_fl[1], C("#D9445A"), 1.0), (m_fc[0], m_fc[1], C("#F2D16B"), 1.0)], Pv, nv)
    S.strokes(m_vase, [(np.array([[vx - wpx * 0.25, vy - hpx * 0.15], [vx - wpx * 0.3, vy - hpx * 0.62]]), max(1.4, wpx * 0.22), C("#D2E4D6"), 0.6),
                       (np.array([[vx + wpx * 0.55, vy - hpx * 0.1], [vx + wpx * 0.5, vy - hpx * 0.55]]), max(1.4, wpx * 0.25), C("#55716C"), 0.5)], Pv, nv)
    S.strokes(m_fl, [(np.array([fl + [-wpx * 0.8, -wpx * 0.2], fl + [-wpx * 0.1, -wpx * 0.6]]), max(1.4, wpx * 0.35), C("#F07A86"), 0.65),
                     (np.array([fl + [wpx * 0.2, wpx * 0.5], fl + [wpx * 0.9, wpx * 0.1]]), max(1.4, wpx * 0.3), C("#A92E44"), 0.55)], Pv, nv)
    S.strokes(m_leaf, [(np.array([stem[1] + [wpx * 0.3, -wpx * 0.05], stem[1] + [wpx * 1.9, -wpx * 0.3]]), max(1.0, wpx * 0.12), C("#8DB06A"), 0.6)], Pv, nv)
    # --- slip, leaning against the clock (own layer; lit per rig at its position) ------------------
    lean = math.radians(18)
    up = np.array([-math.sin(lean), math.cos(lean), 0.0]); along = np.array([0.0, 0.0, 1.0])
    base = np.array([XB + 0.25, ct + 0.003, 2.19])
    sw, sh = 0.105, 0.148
    SP = lambda a_, b_: base + along * a_ + up * b_
    qs, _ = cam.project(np.array([SP(0, 0), SP(sw, 0), SP(sw, sh), SP(0, sh)]))
    m_slip = paint.poly_mask((CH, CW), [paint.wobble(qs, 0.3, 12, "slipw", closed=True)])
    col = np.empty((CH, CW, 3), F32); col[...] = C("#F4EFE3")
    hq, _ = cam.project(np.array([SP(0, sh * 0.78), SP(sw, sh * 0.78), SP(sw, sh), SP(0, sh)]))
    col += (C("#E07F95") - col) * paint.poly_mask((CH, CW), [hq])[..., None]
    ln = []
    for k in range(4):
        yy_ = sh * (0.62 - k * 0.13)
        q, _ = cam.project(np.array([SP(sw * 0.12, yy_), SP(sw * (0.88 - 0.2 * (k == 3)), yy_)]))
        ln.append(q)
    col += (C("#8E8079") - col) * (paint.line_mask((CH, CW), ln, width=1.1) * 0.7)[..., None]
    sq, _ = cam.project(np.array([SP(sw * 0.62, sh * 0.08), SP(sw * 0.88, sh * 0.08), SP(sw * 0.88, sh * 0.26), SP(sw * 0.62, sh * 0.26)]))
    col += (C("#C2413A") - col) * (paint.line_mask((CH, CW), [np.vstack([sq, sq[:1]])], width=1.0) * 0.8)[..., None]
    # two brush strokes: a soft shadow down the right edge, a paper-light stroke near the top
    col += (C("#CFC6B6") - col) * (paint.line_mask((CH, CW), [np.array([qs[1] + (qs[2] - qs[1]) * 0.1, qs[1] + (qs[2] - qs[1]) * 0.85]) - [1.5, 0]], width=3.0, taper=0.6) * 0.5)[..., None]
    col += (C("#FFFDF6") - col) * (paint.line_mask((CH, CW), [np.array([qs[3] + (qs[2] - qs[3]) * 0.15 + [0, 3], qs[3] + (qs[2] - qs[3]) * 0.7 + [0, 3]])], width=2.0, taper=0.6) * 0.45)[..., None]
    Ps = base + up * sh * 0.5
    slip = {}
    for r in RIGS:
        Lm = light(r, Ps.astype(F32)[None, None, :], (1, 0.2, 0), "wall")[0, 0]
        slip[r] = np.dstack([np.clip(col * Lm, 0, 1), m_slip]).astype(F32)
    res["slip"] = slip
    sc = qs.mean(0)
    res["slip_center"] = (sc[0], sc[1])
    return res


def paint_small_props(S, cam, view):
    """Sandals on the doma, straw hat on a hook + shoehorn on a nail (end wall), umbrella stand."""
    hw_ = (CH, CW)
    def sandal(cx_, cz_, ang, sole_c, strap_c, seed_):
        ca, sa = math.cos(ang), math.sin(ang)
        tt = np.linspace(0, 2 * np.pi, 28)
        for side in (-1, 1):
            ox = side * 0.065
            pts = np.array([(cx_ + (0.05 * math.cos(a) * (1 + 0.12 * math.sin(a)) + ox) * ca - 0.125 * math.sin(a) * sa, 0.012,
                             cz_ + (0.05 * math.cos(a) * (1 + 0.12 * math.sin(a)) + ox) * sa + 0.125 * math.sin(a) * ca) for a in tt])
            q, d = cam.project(pts)
            if d.min() < 0.05:
                continue
            m = paint.poly_mask_local([q], clip_hw=hw_)
            if m[0] is None:
                continue
            shq, _ = cam.project(pts + np.array([-0.012, -0.011, 0.0]))
            ms = paint.poly_mask_local([shq], pad=4, clip_hw=hw_)
            if ms[0] is not None:
                for r in RIGS:
                    x0, y0, x1, y1 = ms[1]
                    paint.paint_local(S.img[r], cv2.GaussianBlur(ms[0], (0, 0), 1.2), ms[1], S.img[r][y0:y1, x0:x1] * 0.6, 0.6)
            sp = np.array([(cx_ + (ox + 0.04 * u) * ca - (0.035 - 0.03 * u * u) * sa, 0.035 - 0.01 * u * u,
                            cz_ + (ox + 0.04 * u) * sa + (0.035 - 0.03 * u * u) * ca) for u in np.linspace(-0.8, 0.8, 9)])
            q2, _ = cam.project(sp)
            P0 = (cx_, 0.02, cz_)
            S.prop([(m[0], m[1], sole_c, 1.0)], P0, (0, 1, 0), fid=41)
            # two strokes: worn lighter heel, darker toe shadow
            S.strokes(m, [(np.array([q.mean(0) + (q[7] - q.mean(0)) * 0.5, q.mean(0) + (q[7] - q.mean(0)) * 0.05]), 3.0, sole_c * 1.25, 0.55),
                          (np.array([q.mean(0) + (q[21] - q.mean(0)) * 0.6, q.mean(0) + (q[21] - q.mean(0)) * 0.1]), 3.0, sole_c * 0.7, 0.45)], P0, (0, 1, 0))
            lmk = paint.line_mask_local([q2], width=3.0, clip_hw=hw_)
            S.prop([(lmk[0], lmk[1], strap_c, 0.95)], P0, (0, 1, 0), fid=41)
    if view == "s03":
        sandal(-1.02, 3.30, 0.30, C("#9A7650"), C("#B8323A"), "s1")
        sandal(-0.62, 3.95, -0.12, C("#56627A"), C("#2E3550"), "s2")
    # ---- straw hat hanging on a hook (end wall, doma side), seen from the front ----------------
    hc = np.array([-0.62, 1.52, ZE - 0.04])
    qh, dh = cam.project([hc, hc + [0, 0.25, 0]])
    if dh.min() > 0.3 and -50 < qh[0][0] < CW + 50:
        rp = cam.f * 0.19 / dh[0]
        hx, hy = qh[0]
        rot = math.radians(-9)
        nail = (hx, hy - rp * 0.80)
        shadow = paint.poly_mask_local([_ell(hx - rp * 0.10, hy + rp * 0.10, rp * 1.0, rp * 0.82, rot)], pad=8, clip_hw=hw_)
        brim = paint.poly_mask_local([_ell(hx, hy, rp, rp * 0.80, rot, wob=0.025, seed=3)], clip_hw=hw_)
        crown = paint.poly_mask_local([_ell(hx + rp * 0.05, hy - rp * 0.12, rp * 0.50, rp * 0.40, rot)], clip_hw=hw_)
        cord = paint.line_mask_local([np.array([nail, (hx - rp * 0.42, hy - rp * 0.30)]), np.array([nail, (hx + rp * 0.46, hy - rp * 0.36)])],
                                     width=1.4, clip_hw=hw_)
        nailm = paint.poly_mask_local([_ell(nail[0], nail[1], 2.6, 2.6)], clip_hw=hw_)
        P0, n0 = hc, (0, 0, -1)
        if shadow[0] is not None:
            for r in RIGS:
                x0, y0, x1, y1 = shadow[1]
                paint.paint_local(S.img[r], cv2.GaussianBlur(shadow[0], (0, 0), 3.0), shadow[1], S.img[r][y0:y1, x0:x1] * 0.72, 0.85)
        S.prop([(brim[0], brim[1], C("#D6B97E"), 1.0), (crown[0], crown[1], C("#CBAA6C"), 1.0)], P0, n0, fid=42)
        # woven rings on the brim + crown shading + ribbon band with a bow + painted lights
        rings = [_ell(hx, hy, rp * f_, rp * 0.80 * f_, rot) for f_ in (0.66, 0.78, 0.9)]
        S.strokes(brim, [(np.vstack([r_, r_[:1]]), 1.0, C("#A98A55"), 0.5) for r_ in rings], P0, n0)
        S.strokes(crown, [(np.array([(hx - rp * 0.30, hy - rp * 0.30), (hx + rp * 0.15, hy - rp * 0.42)]), max(2.0, rp * 0.10), C("#EAD3A0"), 0.7),
                          (np.array([(hx - rp * 0.1, hy + rp * 0.12), (hx + rp * 0.42, hy - rp * 0.02)]), max(2.0, rp * 0.10), C("#9E7E48"), 0.55)], P0, n0)
        band = _ell(hx + rp * 0.05, hy - rp * 0.12, rp * 0.50, rp * 0.40, rot, n=60)
        bandm = paint.line_mask_local([np.vstack([band, band[:1]])], width=max(2.5, rp * 0.10), clip_hw=hw_)
        bow = paint.poly_mask_local([np.array([(hx + rp * 0.45, hy + rp * 0.06), (hx + rp * 0.62, hy + rp * 0.30), (hx + rp * 0.50, hy + rp * 0.34)]),
                                     np.array([(hx + rp * 0.40, hy + rp * 0.08), (hx + rp * 0.40, hy + rp * 0.40), (hx + rp * 0.30, hy + rp * 0.36)])], clip_hw=hw_)
        S.prop([(bandm[0], bandm[1], C("#2F3C66"), 0.95), (bow[0], bow[1], C("#2F3C66"), 0.95),
                (cord[0], cord[1], C("#6E5A40"), 0.9), (nailm[0], nailm[1], C("#3A2E28"), 1.0)], P0, n0, fid=42)
        # shoehorn on a nail: long lacquered horn with a string loop
        sx_, sy_ = hx + rp * 1.65, hy - rp * 0.55
        ln_ = rp * 2.0
        tt_ = np.linspace(0, 1, 16)
        half = rp * (0.045 + 0.035 * tt_ + 0.14 * np.clip((tt_ - 0.55) / 0.45, 0, 1) ** 1.3)
        side_l = np.stack([sx_ - half, sy_ + tt_ * ln_ * 0.86], 1)
        side_r = np.stack([sx_ + half, sy_ + tt_ * ln_ * 0.86], 1)
        arc_ = np.linspace(0, np.pi, 10)
        bottom = np.stack([sx_ + np.cos(arc_) * half[-1], sy_ + ln_ * 0.86 + np.sin(arc_) * half[-1] * 0.8], 1)
        horn = np.vstack([side_r, bottom, side_l[::-1]])
        hm = paint.poly_mask_local([horn], clip_hw=hw_)
        loop = paint.line_mask_local([np.array([(sx_, sy_ + 2), (sx_ - rp * 0.08, sy_ - rp * 0.18), (sx_, sy_ - rp * 0.28),
                                                (sx_ + rp * 0.08, sy_ - rp * 0.18), (sx_, sy_ + 2)])], width=1.2, clip_hw=hw_)
        n2 = paint.poly_mask_local([_ell(sx_, sy_ - rp * 0.28, 2.4, 2.4)], clip_hw=hw_)
        S.prop([(hm[0], hm[1], C("#8E3A30"), 1.0), (loop[0], loop[1], C("#6E5A40"), 0.9), (n2[0], n2[1], C("#3A2E28"), 1.0)], P0, n0, fid=42)
        S.strokes(hm, [(np.array([(sx_ - rp * 0.01, sy_ + ln_ * 0.08), (sx_ - rp * 0.05, sy_ + ln_ * 0.92)]), max(1.4, rp * 0.05), C("#D9876E"), 0.65),
                       (np.array([(sx_ + rp * 0.08, sy_ + ln_ * 0.62), (sx_ + rp * 0.12, sy_ + ln_ * 0.95)]), max(1.4, rp * 0.06), C("#5E2420"), 0.5)], P0, n0)
    # ---- umbrella stand (door view: a real prop right of the door; s03: separate blurred fg) ----
    if view == "door":
        S.wood(18, (-0.20, 1.36, 0.62), (0, 0, 1), (1, 0, 0), 0.62, 0.20, "#7A5A40", (0, 1, 0), "shelf_t", kind="floor")
        S.wood(18, (-0.20, 1.33, 0.62), (0, 0, 1), (0, 1, 0), 0.62, 0.03, "#5E4432", (-1, 0, 0), "shelf_f")
        for zb in (0.70, 1.16):
            bq, _ = cam.project(np.array([(-0.01, 1.33, zb), (-0.01, 1.33, zb + 0.03), (-0.01, 1.20, zb + 0.03), (-0.19, 1.33, zb + 0.03)]))
            bm = paint.poly_mask_local([bq], clip_hw=hw_)
            S.prop([(bm[0], bm[1], C("#4E3828"), 1.0)], (-0.1, 1.28, zb), (-1, 0, 0), fid=18)
        pot_c = np.array([-0.10, 1.36, 0.80])
        q, d = cam.project([pot_c, pot_c + [0, 0.11, 0], pot_c + [0, 0, 0.06]])
        pw_ = abs(q[2][0] - q[0][0]); ph = q[0][1] - q[1][1]
        pot = paint.poly_mask_local([np.array([[q[0][0] - pw_, q[1][1]], [q[0][0] + pw_, q[1][1]], [q[0][0] + pw_ * 0.75, q[0][1]], [q[0][0] - pw_ * 0.75, q[0][1]]])], clip_hw=hw_)
        S.prop([(pot[0], pot[1], C("#B0643F"), 1.0)], pot_c + [0, 0.05, 0], (-1, 0, 0), fid=18)
        S.strokes(pot, [(np.array([[q[0][0] - pw_ * 0.6, q[1][1] + 3], [q[0][0] - pw_ * 0.5, q[0][1] - 3]]), max(1.5, pw_ * 0.25), C("#D98A60"), 0.6)], pot_c, (-1, 0, 0))
        leaves = []
        rl = core.rng("potleaves")
        for k in range(9):
            a0 = -np.pi / 2 + rl.uniform(-1.3, 1.3)
            L_ = ph * rl.uniform(0.9, 1.7)
            tip = (q[1][0] + np.cos(a0) * L_ * 0.8, q[1][1] + np.sin(a0) * L_)
            leaves.append(np.array([[q[1][0] - pw_ * 0.15, q[1][1]], [0.5 * (q[1][0] + tip[0]) - pw_ * 0.35, 0.5 * (q[1][1] + tip[1])], tip,
                                    [0.5 * (q[1][0] + tip[0]) + pw_ * 0.35, 0.5 * (q[1][1] + tip[1])], [q[1][0] + pw_ * 0.15, q[1][1]]]))
        lv = paint.poly_mask_local(leaves, clip_hw=hw_)
        S.prop([(lv[0], lv[1], C("#5E8F4A"), 1.0)], pot_c + [0, 0.2, 0], (-1, 0.3, 0), fid=18)
        S.strokes(lv, [(np.array([[q[1][0], q[1][1]], [q[1][0] + np.cos(a_) * ph, q[1][1] - abs(np.sin(a_)) * ph * 1.2]]), max(1.2, pw_ * 0.12), C("#9DC274"), 0.6)
                       for a_ in (-1.2, -0.3, 0.6)], pot_c + [0, 0.2, 0], (-1, 0.3, 0))
        base = np.array([-0.24, 0.0, 1.22])
        q, d = cam.project([base, base + [0, 0.48, 0], base + [0, 0, 0.11]])
        cxs, cys = q[0]; top = q[1][1]; rad = abs(q[2][0] - q[0][0])
        body = paint.poly_mask_local([np.array([[cxs - rad, top], [cxs + rad, top], [cxs + rad * 0.95, cys], [cxs - rad * 0.95, cys]])], clip_hw=hw_)
        rim = paint.line_mask_local([np.array([[cxs - rad, top], [cxs + rad, top]])], width=max(2.0, rad * 0.12), clip_hw=hw_)
        ppm_ = rad / 0.11
        P0 = base + [0, 0.3, 0]
        for (dx_, lean_, ccol, fcol, hd) in ((-0.30, -0.10, "#33405E", "#5A6A8C", -1), (0.30, 0.13, "#7A3A30", "#A55A48", 1)):
            hs = np.array([0.0, 0.07, 0.15, 0.23, 0.27]) * ppm_; ws = np.array([0.022, 0.032, 0.037, 0.022, 0.007]) * ppm_
            bx = cxs + dx_ * rad
            lp = [(bx + lean_ * hh - ww, top + 6 - hh) for hh, ww in zip(hs, ws)]
            rp_ = [(bx + lean_ * hh + ww, top + 6 - hh) for hh, ww in zip(hs, ws)]
            can = paint.poly_mask_local([np.array(rp_ + lp[::-1])], clip_hw=hw_)
            sh0 = (bx + lean_ * hs[-1], top + 6 - hs[-1]); htop = 0.35 * ppm_
            sh1 = (bx + lean_ * htop, top + 6 - htop)
            rH = 0.032 * ppm_
            hc_ = (sh1[0] + hd * rH, sh1[1])
            arc_ = np.linspace(np.pi, 0, 14) if hd > 0 else np.linspace(0, np.pi, 14)
            hook = [sh0, sh1] + [(hc_[0] + np.cos(a_) * rH, hc_[1] - np.sin(a_) * rH) for a_ in arc_]
            hook.append((hook[-1][0], hook[-1][1] + 0.6 * rH))
            hk = paint.line_mask_local([np.array(hook)], width=max(2.0, 0.011 * ppm_), clip_hw=hw_)
            S.prop([(can[0], can[1], C(ccol), 1.0), (hk[0], hk[1], C("#6B4A33"), 1.0)], P0 + [0, 0.25, 0], (-1, 0, 0), fid=43)
            S.strokes(can, [(np.array([lp[1], lp[3]]) + [ws[2] * 0.45, 0], max(1.5, ws[2] * 0.35), C(fcol), 0.6),
                            (np.array([(bx + lean_ * hs[0], top + 4), (bx + lean_ * hs[3] + ws[3] * 0.2, top + 6 - hs[3])]), 1.2, C("#1E2433"), 0.45)],
                      P0 + [0, 0.25, 0], (-1, 0, 0))
        S.prop([(body[0], body[1], C("#3F5568"), 1.0), (rim[0], rim[1], C("#7C93A6"), 1.0)], P0, (-1, 0, 0), fid=43)
        S.strokes(body, [(np.array([[cxs - rad * 0.6, top + 4], [cxs - rad * 0.55, cys - 4]]), max(2.0, rad * 0.2), C("#6A8296"), 0.6)], P0, (-1, 0, 0))


def paint_foreground_umbrella(cam):
    """S03: out-of-focus umbrella stand near the camera at the lower right (one RGBA per rig)."""
    base = np.array([-0.22, 0.0, 1.22])
    q, d = cam.project([base, base + [0, 0.48, 0], base + [0.11, 0, 0]])
    cx_, cy_ = q[0]; top = q[1][1]; rad = abs(q[2][0] - q[0][0]) + 8
    m = paint.poly_mask((CH, CW), [np.array([[cx_ - rad, top], [cx_ + rad, top], [cx_ + rad * 0.95, cy_], [cx_ - rad * 0.95, cy_]])])
    col = np.empty((CH, CW, 3), F32); col[...] = C("#3F5568")
    xx = np.linspace(0, 1, CW, dtype=F32)[None, :]
    col *= (0.75 + 0.5 * np.clip((xx * CW - (cx_ - rad)) / (2 * rad), 0, 1))[..., None]
    rim = paint.line_mask((CH, CW), [np.array([[cx_ - rad, top], [cx_ + rad, top]])], width=10)
    col += (C("#7C93A6") - col) * rim[..., None]
    sh = paint.line_mask((CH, CW), [np.array([[cx_ - rad * 0.3, top], [cx_ - rad * 0.5, top - 320]]),
                                    np.array([[cx_ + rad * 0.25, top], [cx_ + rad * 0.45, top - 260]])], width=16)
    hook = paint.line_mask((CH, CW), [np.array([[cx_ + rad * 0.45, top - 260], [cx_ + rad * 0.62, top - 300], [cx_ + rad * 0.78, top - 270]])], width=14)
    col += (C("#7A3A30") - col) * np.clip(sh + hook, 0, 1)[..., None]
    a = np.clip(m + sh + hook, 0, 1)
    out = {}
    for r in RIGS:
        Lm = light(r, (base + [0, 0.3, 0]).astype(F32)[None, None, :], (-1, 0, 0), "wall")[0, 0]
        out[r] = fx.dof_blur(np.dstack([np.clip(col * Lm, 0, 1), a]).astype(F32), 9.0)
    return out


def paint_outside(cam, oq, mode, open_frac=0.483):
    """What is seen through the open door: 'day' = overexposed golden spring morning with blossoms
    (open_frac = share of the doorway width left open by door_left; the cherry branch lives there),
    'night' = deep blue street with a faint porch light (centre kept clean for the sleeve/hand)."""
    x0 = int(oq[:, 0].min()) - 80; x1 = int(oq[:, 0].max()) + 80
    y0 = max(0, int(oq[:, 1].min()) - 260); y1 = min(CH, int(oq[:, 1].max()) + 40)
    x0, x1 = max(0, x0), min(CW, x1)
    h, w = y1 - y0, x1 - x0
    yy = np.linspace(0, 1, h, dtype=F32)[:, None] * np.ones((1, w), F32)
    xx = np.ones((h, 1), F32) * np.linspace(0, 1, w, dtype=F32)[None, :]
    ground_y = 0.80 + 0.02 * np.sin(xx * 3)
    if mode == "day":
        zc_ = 0.5 * (DZ0 + DZ1)
        def row(yw, xw):
            return (cam.project([(xw, yw, zc_)])[0][0][1] - y0) / h
        def band(t, b_=None, soft=1.3):
            m = np.clip((yy - t) * h / soft, 0, 1)
            return m if b_ is None else m * np.clip((b_ - yy) * h / soft, 0, 1)
        r_roof, r_eave, r_hedge = row(3.7, 9.0), row(2.75, 7.2), row(1.62, 5.6)
        r_wall, r_base, r_porch = row(1.0, 5.5), row(0.0, 5.5), row(-0.03, 0.95)
        img = paint.vgrad((h, w), 0, h, C("#FFF8E4"), C("#FFEDC2"))                      # golden haze, toward the sun
        img += (C("#E9D9C0") - img) * (band(r_roof, r_eave) * 0.85)[..., None]           # neighbour's roof (back-lit)
        img += (C("#D7C3A6") - img) * (band(r_eave - 0.004, r_eave + 0.004) * 0.9)[..., None]
        wall_ = band(r_eave + 0.004, r_wall)
        img += (C("#F6E6C9") - img) * (wall_ * 0.9)[..., None]                          # neighbour's wall
        win_ = band(r_eave + 0.05, r_eave + 0.13) * np.clip((xx - 0.18) * w / 1.3, 0, 1) * np.clip((0.33 - xx) * w / 1.3, 0, 1)
        img += (C("#E8D4B2") - img) * (win_ * 0.8)[..., None]
        hn = paint.noise((h, w), 18, "hedge", 2)
        htop = r_hedge + 0.012 * np.sin(xx * 31) + hn * 0.02
        hedge = np.clip((yy - htop) * h / 2.0, 0, 1) * band(0, r_wall + 0.002)
        img += (C("#E3D596") - img) * (hedge * 0.9)[..., None]                           # hedge, golden green
        rim_ = np.clip(1 - np.abs(yy - htop - 0.006) * h / 2.5, 0, 1) * band(0, r_wall)
        img += (C("#FFF4CC") - img) * (rim_ * 0.6)[..., None]                            # sun rim on the hedge top
        stone = band(r_wall, r_base)
        img += (C("#EEDDB8") - img) * (stone * 0.9)[..., None]                           # stone wall
        joints = np.clip(1 - np.abs(((xx * w / 46.0) + np.floor((yy - r_wall) / max(1e-3, (r_base - r_wall) / 2)) * 0.5) % 1.0 - 0.5) * 46.0 / 1.2, 0, 1)
        joints = np.maximum(joints, np.clip(1 - np.abs(yy - 0.5 * (r_wall + r_base)) * h / 1.0, 0, 1)) * stone
        img += (C("#E0CBA2") - img) * (joints * 0.5)[..., None]
        lane = band(r_base, r_porch)
        img += (paint.vgrad((h, w), int(r_base * h), int(r_porch * h), C("#FFF1D0"), C("#FBE4B8")) - img) * lane[..., None]
        img += (C("#EFD8AC") - img) * (band(r_base, r_base + 0.03) * 0.6)[..., None]  # soft shadow of the wall (back-lit)
        porch = band(r_porch)
        img += (C("#F7E2B8") - img) * porch[..., None]
        img += (C("#E2C694") - img) * (band(r_porch - 0.002, r_porch + 0.003) * 0.8)[..., None]
        # cherry branch from the upper right, just outside the door: back-lit v2 painter (tools/bg_window_cherry.py)
        from tools import bg_window_cherry
        oxa, oya = oq[:, 0].min() - x0, oq[:, 1].min() - y0
        oxb = oxa + (oq[:, 0].max() - oq[:, 0].min()) * open_frac
        t_rgb, t_a, (tbx, tby) = bg_window_cherry.paint_doorway_cherry((h, w), (oxa, oya, oxb, oq[:, 1].max() - oq[:, 1].min()))
        sub = img[tby:tby + t_a.shape[0], tbx:tbx + t_a.shape[1]]
        sub[...] = sub * (1.0 - t_a[..., None]) + t_rgb
        # fallen petals on the lane and the porch
        rp_ = core.rng("opetals")
        pet = []
        for k in range(46):
            py = rp_.uniform(r_base + 0.01, 1.0); px = rp_.uniform(0, 1)
            sz = 1.5 + 5.0 * (py - r_base) / max(1e-3, 1 - r_base)
            pet.append(_ell(px * w, py * h, sz, sz * 0.55, rp_.uniform(0, 3.1), n=10))
        pm = paint.poly_mask((h, w), pet)
        img += (C("#F6CFD4") - img) * (pm * 0.8)[..., None]
        img += (C("#FFFBEA") - img) * (np.clip(1 - yy / max(1e-3, r_hedge), 0, 1) ** 1.5 * 0.35)[..., None]   # haze glow
        img = np.clip(img * 1.04 + 0.02, 0, 1)                               # overexposed: blooms in fx.finish
    else:
        img = paint.vgrad((h, w), 0, h, C("#232B4E"), NIGHT_OUT)
        far = np.clip((yy - (0.60 + 0.03 * np.sin(xx * 4))) * 18, 0, 1)
        img += (C("#1C2240") - img) * (far * 0.8)[..., None]                 # neighbour wall in the dark
        g = np.clip((yy - ground_y) * 30, 0, 1)
        img += (C("#2C3456") - img) * g[..., None]
        lamp = np.exp(-(((xx - 0.86) / 0.05) ** 2 + ((yy - 0.42) / 0.06) ** 2))
        img += (C("#FFD9A0") - img) * (lamp * 0.7)[..., None]                # far street lamp
        porch = np.exp(-(((xx - 0.5) / 0.6) ** 2 + ((yy - 1.0) / 0.25) ** 2)) * g
        img += (C("#B08A66") - img) * (porch * 0.35)[..., None]              # warm spill from the open door
    out = np.zeros((CH, CW, 4), F32)
    out[y0:y1, x0:x1, :3] = img; out[y0:y1, x0:x1, 3] = 1.0
    return out


def sun_patches(cam, face_id, glass_polys, sun_dir):
    """Project every glass pane along sun_dir onto the receiving planes -> screen mask (0..1),
    crisp near the door, softer far away, plus a faint light-shaft mask.  ~0.3 s per call."""
    sun_dir = np.asarray(sun_dir, np.float64) / np.linalg.norm(sun_dir)
    planes = [((6,), np.array([0, 0.0, 0]), np.array([0, 1.0, 0])), ((7, 8), np.array([XS, 0, 0]), np.array([1.0, 0, 0])),
              ((5, 9), np.array([0, 0.30, 0]), np.array([0, 1.0, 0])), ((3,), np.array([XB, 0, 0]), np.array([1.0, 0, 0])),
              ((21,), np.array([XB + CAB["depth"], 0, 0]), np.array([1.0, 0, 0])), ((22,), np.array([0, CAB["top"], 0]), np.array([0, 1.0, 0])),
              ((1,), np.array([0, 0, ZE]), np.array([0, 0, 1.0])), ((41, 42), np.array([0, 0.012, 0]), np.array([0, 1.0, 0]))]
    mask = np.zeros((CH, CW), F32)
    shafts = np.zeros((CH, CW), F32)
    sels = {fids: cv2.GaussianBlur(np.isin(face_id, fids).astype(F32), (0, 0), 0.6) for fids, _, _ in planes}
    for name, q3 in glass_polys:
        q3 = np.asarray(q3, np.float64)
        gain = 1.0 if name.startswith("pane") else 0.8
        qg, dg = cam.project(q3)
        for fids, p0, n in planes:
            den = sun_dir @ n
            if abs(den) < 1e-6:
                continue
            t = ((p0 - q3) @ n) / den
            if np.any(t <= 0):
                continue
            P = q3 + sun_dir[None, :] * t[:, None]
            q, d = cam.project(P)
            if d.min() < 0.05:
                continue
            sig = 0.6 + 2.6 * float(t.mean())
            m, bb = paint.poly_mask_local([q], pad=int(3 * sig) + 3, clip_hw=(CH, CW))
            if m is None or m.max() <= 0:
                continue
            m = cv2.GaussianBlur(m, (0, 0), sig)
            x0, y0, x1, y1 = bb
            mask[y0:y1, x0:x1] = np.maximum(mask[y0:y1, x0:x1], m * sels[fids][y0:y1, x0:x1] * gain)
            if dg.min() > 0.05:
                hull = cv2.convexHull(np.vstack([qg, q]).astype(np.float32)).reshape(-1, 2)
                hm, hb = paint.poly_mask_local([hull], clip_hw=(CH, CW))
                if hm is not None:
                    x0, y0, x1, y1 = hb
                    shafts[y0:y1, x0:x1] = np.maximum(shafts[y0:y1, x0:x1], hm * 0.5 * gain)
    pat = cv2.GaussianBlur(paint.frosted_glass_tex((CH, CW), "caus", cell=34), (0, 0), 2.5)
    mask = np.clip(mask * (0.965 + 0.035 * np.tanh(pat)), 0, 1)
    shafts = cv2.GaussianBlur(shafts, (0, 0), 18)
    l0 = cam.project([(0, 1.0, 2.6), np.array((0, 1.0, 2.6)) + sun_dir])[0]
    ang = float(np.degrees(np.arctan2(l0[1][1] - l0[0][1], l0[1][0] - l0[0][0])))
    gx = np.linspace(0, 1, CW, dtype=F32)[None, :]
    shafts = shafts * ((0.25 + 0.75 * gx ** 1.5) if cam.F[0] < 0.5 else 0.6)
    st = paint.streaks((CH, CW), 260, 26, ang, "shst", 2)
    return mask.astype(F32), np.clip(shafts * (0.8 + 0.4 * np.tanh(st * 3)), 0, 1).astype(F32), None


def _glass_named(glass_quads):
    named = [("transom", glass_quads[0])]
    named += [(f"pane{i}", q) for i, q in enumerate(glass_quads[1:])]
    return named

# ------------------------------------------------------------------ build all

def _rgba(img, alpha):
    return np.dstack([np.clip(img, 0, 1), alpha]).astype(F32)


def _layout_common(cam, view):
    sp = cam.project([SEAT])[0][0]
    bq, bd = cam.project([BULB])
    lay = dict(canvas=[CW, CH], crop=list(CROP), s03_crop=list(CROP), camera=cam.to_dict(),
               note="px are CANVAS px unless the key ends with _s03/_crop (inside the 1920x1080 crop at 'crop').",
               light_dir_world=[round(float(v), 4) for v in SUN_DIR], bulb_world=BULB.tolist(),
               bulb_px=[round(float(bq[0][0]), 1), round(float(bq[0][1]), 1)] if bd[0] > 0 else None,
               bulb_colour="#FFC878", night_outside="#34406B",
               geometry=dict(XS=XS, XB=XB, ZE=ZE, ZF=ZF, ceiling=CEIL, door_z=[DZ0, DZ1], door_h=DOOR_H, cabinet=CAB, window=WIN),
               seat_world_m=list(SEAT), seat_point=[round(float(sp[0]), 1), round(float(sp[1]), 1)])
    return lay


def build_all(names=("genkan_morning", "genkan_night", "genkan_door_view_morning", "genkan_door_view_night")):
    """Paint both views with all rigs and write the four caches.  Returns {name: (layers, layout)}."""
    res = {}
    # =============== S03 view =====================================================
    A = paint_set("s03")
    cam, S = A["cam"], A["painter"]
    room_alpha = np.clip(S.alpha - A["hole"], 0, 1)
    named = _glass_named(A["glass_quads"])
    sun_mask, shafts, _ = sun_patches(cam, S.fid, named, SUN_DIR)
    fgu = {r: np.zeros((CH, CW, 4), F32) for r in RIGS}     # v2: empty (kept for the API)
    wq3 = win_glass_world()
    lay = _layout_common(cam, "s03")
    e0 = cam.project([(XS, 0.30, 1.2)])[0][0]; e1 = cam.project([(XS, 0.30, 4.6)])[0][0]
    l2 = cam.project([(0, 1.0, 2.6), np.array((0, 1.0, 2.6)) + SUN_DIR])[0]
    dc = cam.project([(0, 1.0, 2.6)])[0][0]
    ppm = cam.f / np.linalg.norm(np.asarray(SEAT) - cam.pos)
    lay.update(
        seat_point_s03=[round(float(lay["seat_point"][0] - CROP[0]), 1), round(float(lay["seat_point"][1] - CROP[1]), 1)],
        step_edge_line=[[round(float(e0[0]), 1), round(float(e0[1]), 1)], [round(float(e1[0]), 1), round(float(e1[1]), 1)]],
        step_edge_line_s03=[[round(float(e0[0] - CROP[0]), 1), round(float(e0[1] - CROP[1]), 1)], [round(float(e1[0] - CROP[0]), 1), round(float(e1[1] - CROP[1]), 1)]],
        step_height_m=0.30, px_per_m_at_seat=round(float(ppm), 1), px_per_m_at_seat_s03=round(float(ppm), 1),
        robot_facing_hint="robot faces +X (door wall, image right); looking at the near door panel (Z~2.1) gives a 3/4 view",
        door_center=[round(float(dc[0]), 1), round(float(dc[1]), 1)],
        light_dir_image=[round(float(l2[1][0] - l2[0][0]), 2), round(float(l2[1][1] - l2[0][1]), 2)],
        clock_point=[round(float(v), 1) for v in A["clock_center"]], slip_point=[round(float(v), 1) for v in A["slip_center"]],
        clock=A["clock"],
        window_quad=[[round(float(a), 1), round(float(b), 1)] for a, b in A["win_quad"]],
        door_glass_polys_world=[[n, np.asarray(q).round(4).tolist()] for n, q in named])
    if "genkan_morning" in names:
        L = dict(room_shade=_rgba(S.img["shade"], room_alpha), room_sun=_rgba(S.img["sun"], room_alpha),
                 sun_mask=sun_mask, shafts=shafts, door_glow=glow_glass(cam, A["glass_quads"], "day"),
                 window_spring=paint_window_view(cam, wq3, "spring"), slip=A["slip"]["shade"], fg=fgu["shade"],
                 face_id=S.fid.astype(F32) / 255.0)
        lo = dict(lay, name="genkan_morning", rig="morning",
                  layers={"window_spring": "RGBA behind the room (swap: window_view_for(season))",
                          "door_glow": "RGBA behind the room: patterned glass of the door (light source)",
                          "room_shade": "RGBA, ambient/bounce only (glass = alpha 0)", "room_sun": "RGBA, same + direct sun",
                          "sun_mask": "16-bit, morning sun patches (sun_mask_for() for other times)", "shafts": "16-bit, add as rgb += shafts*#FFE7B8*k",
                          "slip": "RGBA delivery slip on the cabinet, propped against the clock", "fg": "RGBA foreground (empty in v2; kept for the API)",
                          "face_id": "16-bit, value*255 = surface id"},
                  compose_order=["window_spring", "door_glow", "room (lerp shade/sun by sun_mask)", "slip", "[robot]", "shafts (add)", "fg", "fx.finish"])
        paint.save_layers("genkan_morning", L, lo)
        res["genkan_morning"] = (L, lo)
    if "genkan_night" in names:
        L = dict(room_shade=_rgba(S.img["night"], room_alpha), door_glow=glow_glass(cam, A["glass_quads"], "night"),
                 window_night=paint_window_view(cam, wq3, "night"), slip=A["slip"]["night"], fg=fgu["night"],
                 face_id=S.fid.astype(F32) / 255.0)
        lo = dict(lay, name="genkan_night", rig="night", preset_hint="fx preset 'red_night'",
                  light_note="key light = pendant bulb at bulb_world (above the step, off-frame top); warm pool on the step/hallway, blue-violet elsewhere",
                  layers={"window_night": "RGBA behind the room", "door_glow": "RGBA night glass #34406B behind the room",
                          "room_shade": "RGBA, the room lit by the bulb", "slip": "RGBA", "fg": "RGBA", "face_id": "16-bit"},
                  compose_order=["window_night", "door_glow", "room_shade", "slip", "[robot]", "fg", "fx.finish('red_night')"])
        paint.save_layers("genkan_night", L, lo)
        res["genkan_night"] = (L, lo)
    # =============== door view ====================================================
    if not any(n.startswith("genkan_door_view") for n in names):
        return res
    B = paint_set("door")
    camd, Sd = B["cam"], B["painter"]
    room_alpha = np.clip(Sd.alpha - B["hole"], 0, 1)
    named_d = _glass_named(B["glass_quads"])
    panel_glass_all = []
    for nm in ("right", "left"):
        panel_glass_all += B["panels"][nm]["glass"]
    sun_d, shafts_d, _ = sun_patches(camd, Sd.fid, [("transom", B["glass_quads"][0])] + [(f"pane{i}", q) for i, q in enumerate(panel_glass_all)], SUN_DIR)
    oq = B["opening_quad"]
    layd = _layout_common(camd, "door")
    zc = 0.5 * (DZ0 + DZ1)
    dist = float(np.linalg.norm(np.array([0.0, 0.9, zc]) - camd.pos))
    p_a, _ = camd.project([(0.0, 0.9, zc), (0.0, 0.9, zc - 1.0)])
    slide_px_per_m = float(p_a[1][0] - p_a[0][0])
    left_z = B["panels"]["left"]["z"]
    open_m = left_z[1] - left_z[0] - 0.06
    fl0, _ = camd.project([(-1.0, 0.0, zc - 0.6)])
    fl1, _ = camd.project([(-1.0, 1.1, zc - 0.6)])
    st0 = camd.project([(XS, 0.30, 1.0)])[0][0]; st1 = camd.project([(XS, 0.30, 4.6)])[0][0]
    layd.update(
        door_opening_quad=[[round(float(a), 1), round(float(b), 1)] for a, b in oq],
        door_opening_quad_crop=[[round(float(a - CROP[0]), 1), round(float(b - CROP[1]), 1)] for a, b in oq],
        door_slide=dict(panel="door_left", axis_world=[0.0, 0.0, -1.0], axis_image=[1.0, 0.0],
                        px_per_m=round(slide_px_per_m, 2), open_m=round(open_m, 3), open_px=round(slide_px_per_m * open_m, 1),
                        note="door_left slides toward image right behind door_right; door_open in compose_door() is 0..1"),
        step_edge_line=[[round(float(st0[0]), 1), round(float(st0[1]), 1)], [round(float(st1[0]), 1), round(float(st1[1]), 1)]],
        robot_hint=dict(stand_world_m=[-1.0, 0.0, zc + 0.75], px_per_m_at_stand=round(float(camd.f / np.linalg.norm(np.array([-1.0, 0.55, zc + 0.75]) - camd.pos)), 1),
                        note="robot on the doma, foreground-left, seen from behind; feet hidden behind the step edge; "
                             "1.1 m tall = ~%d px" % int(round(1.1 * camd.f / np.linalg.norm(np.array([-1.0, 0.55, zc + 0.75]) - camd.pos)))),
        floor_px_example=dict(doma_world=[-1.0, 0.0, zc - 0.6], px=[round(float(fl0[0][0]), 1), round(float(fl0[0][1]), 1)],
                              head_1p1m_px=[round(float(fl1[0][0]), 1), round(float(fl1[0][1]), 1)]),
        distance_to_door_m=round(dist, 3))
    for mode, rigs_used, name in (("day", ("shade", "sun"), "genkan_door_view_morning"), ("night", ("night",), "genkan_door_view_night")):
        if name not in names:
            continue
        panels_out = {}
        for nm in ("right", "left"):
            Pn, glass = B["panel_layers"][nm]
            g = glow_glass(camd, glass, mode, seed=("dv", nm))
            r = "shade" if mode == "day" else "night"
            img = Pn.img[r].copy()
            a = np.clip(Pn.alpha + g[..., 3], 0, 1)
            img = img * (1 - g[..., 3:4]) + g[..., :3] * g[..., 3:4]
            # the inner face of a door lit from outside: a thin rim of light on the wood edges (day)
            panels_out["door_" + nm] = _rgba(img, a)
        outside = paint_outside(camd, oq, mode, open_frac=open_m / (DZ1 - DZ0))
        if mode == "day":
            open_q = np.array([(0.0, 0.0, DZ1 - open_m - 0.03), (0.0, 0.0, DZ1 - 0.03), (0.0, DOOR_H, DZ1 - 0.03), (0.0, DOOR_H, DZ1 - open_m - 0.03)])
            sun_o, shafts_o, _ = sun_patches(camd, Sd.fid, [("pane_open", open_q)], SUN_DIR)
            L = dict(room_shade=_rgba(Sd.img["shade"], room_alpha), room_sun=_rgba(Sd.img["sun"], room_alpha),
                     sun_mask=sun_d, shafts=shafts_d, sun_mask_open=np.maximum(sun_d, sun_o), shafts_open=np.maximum(shafts_d, shafts_o),
                     outside=outside, face_id=Sd.fid.astype(F32) / 255.0, **panels_out)
        else:
            L = dict(room_shade=_rgba(Sd.img["night"], room_alpha), outside=outside, face_id=Sd.fid.astype(F32) / 255.0, **panels_out)
        lo = dict(layd, name=name, rig="morning" if mode == "day" else "night",
                  preset_hint="fx preset 'awaken_gold' (S06c) / 'red_night' (S08b)",
                  layers={"outside": "RGBA, seen through the opening (day: overexposed golden spring; night: #34406B street)",
                          "door_left": "RGBA sliding panel (moves, see door_slide)", "door_right": "RGBA fixed panel",
                          "room_shade": "RGBA room (door opening = alpha 0)" + ("" if mode == "night" else "; room_sun + sun_mask as in genkan_morning"),
                          **({} if mode == "night" else {
                              "sun_mask_open": "16-bit, sun patches with door_left fully open (blend with sun_mask by door_open)",
                              "shafts_open": "16-bit, shafts with the door open"})},
                  compose_order=["outside", "door_left (shifted by door_open*open_px)", "door_right", "room", "[robot, sleeve/hand]", "fx.finish"])
        paint.save_layers(name, L, lo)
        res[name] = (L, lo)
    return res


def build(out_name="genkan_morning", debug=False):
    """Back-compat: paints the S03 sets (morning + night).  Returns (layers, layout, camera)."""
    r = build_all(("genkan_morning", "genkan_night"))
    L, lo = r["genkan_morning"]
    return L, lo, make_camera()

# ------------------------------------------------------------ for shot scripts

def compose(L, sun_mask=None, shafts_amt=0.22, window=None, with_fg=True, glass=None, shafts=None, door_open=0.0):
    """Composite cached genkan layers -> canvas-size float RGB (before fx.finish).
    Works for every genkan cache.  window: layer name or RGBA (default: the cache's window_*).
    door_open (door views): 0 closed .. 1 fully open (door_left slides behind door_right)."""
    H_, W_ = L["room_shade"].shape[:2]
    canvas = np.zeros((H_, W_, 3), F32); canvas[...] = C("#FFF1C9")
    if "outside" in L:
        canvas = core.over(canvas, L["outside"])
    if window is None:
        wk = [k for k in L if k.startswith("window_")]
        window = wk[0] if wk else None
    if window is not None:
        canvas = core.over(canvas, L[window] if isinstance(window, str) else window)
    if glass is not None or "door_glow" in L:
        canvas = core.over(canvas, L["door_glow"] if glass is None else glass)
    if "door_left" in L:
        ds = L["layout"]["door_slide"] if "layout" in L else None
        dx = float(door_open) * (ds["open_px"] if ds else 0.0)
        left = L["door_left"] if dx == 0 else core.warp_affine(L["door_left"], np.array([[1, 0, dx], [0, 1, 0]]), (W_, H_), "linear", "transparent")
        canvas = core.over(canvas, left)
        canvas = core.over(canvas, L["door_right"])
    room = L["room_shade"].copy()
    if "room_sun" in L:
        sm = L.get("sun_mask") if sun_mask is None else sun_mask
        if sm is not None:
            room[..., :3] = room[..., :3] + (L["room_sun"][..., :3] - room[..., :3]) * sm[..., None]
    canvas = core.over(canvas, room)
    if "slip" in L:
        canvas = core.over(canvas, L["slip"])
    shf = L.get("shafts") if shafts is None else shafts
    if shf is not None and "room_sun" in L:
        canvas = canvas + (shf * shafts_amt)[..., None] * C("#FFE7B8")
    if with_fg and "fg" in L:
        canvas = core.over(canvas, L["fg"])
    return np.clip(canvas, 0, 1).astype(F32)


def compose_door(L, door_open=0.0, **kw):
    return compose(L, door_open=door_open, **kw)


def sun_mask_for(sun_dir, name="genkan_morning"):
    """Re-make the sun-patch + shaft masks for another sun direction (world direction the light
    TRAVELS, e.g. (-1, -0.5, -0.22) = morning).  Uses the cached face_id + layout of `name`."""
    L = paint.load_layers(name, ["face_id"])
    lay = L["layout"]
    f = L["face_id"]
    fid = np.round((f if f.ndim == 2 else f[..., 0]) * 255).astype(np.uint8)
    cam = make_camera() if not name.startswith("genkan_door_view") else make_door_camera()
    polys = [(n, np.array(q)) for n, q in lay["door_glass_polys_world"]] if "door_glass_polys_world" in lay else \
        [("transom", door_parts()[1])] + [(f"pane{i}", q) for i, q in enumerate(sum([p["glass"] for p in door_parts()[2].values()], []))]
    m, sh, _ = sun_patches(cam, fid, polys, sun_dir)
    return m, sh


def window_view_for(season):
    """RGBA canvas layer (S03 view) of the small window: spring|summer|autumn|winter|night."""
    return paint_window_view(make_camera(), win_glass_world(), season)


if __name__ == "__main__":
    build_all()
