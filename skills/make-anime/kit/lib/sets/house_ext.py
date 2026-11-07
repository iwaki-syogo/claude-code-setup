"""house_ext.py - exterior sets of the robot's small old wooden house.

Owner: house-exterior BG painter.  Other agents: read-only.
Build everything:  .venv/bin/python tools/bg_house_ext.py   (writes cache/bg/<set>/ + review/house_ext/)

Sets (all layers are CANVAS px; RGB = opaque, RGBA = straight alpha, masks = 16-bit grey)
----------------------------------------------------------------------------------------
entrance_dusk / entrance_noon / entrance_sunset   2304x1296, identical geometry, 3 lights
    sky (RGB) < far (RGBA: tree, pole, wires, alley end) < fence (RGBA) < house (RGBA)
    < ground (RGBA) < plants (RGBA)  [< robot]  ;  mailbox_lid_035 / mailbox_lid_070 (RGBA) are
    drop-in overlays for the opened lid (composite right after 'house').
    entrance_noon also has parcel_a / parcel_b (RGBA) + parcel_a_shadow / parcel_b_shadow
    (masks: contact + cast shadow; multiply the BG by mix(1, shadow_tint, mask) BEFORE the box).
mailbox_dusk   2112x1188 close-up (S02b)
    wall (RGB) < box_back (RGBA: dark inside) < slip (RGBA) < box_front (RGBA) < lid_XX (RGBA)
    lid_000 ... lid_070 every 10 deg are pre-drawn lid drawings (hinge in layout.json);
    render_mailbox_lid(angle_deg) draws any angle.  slip_flat = the card unwarped.
veranda_dusk   2688x1512 finale plate (S09): sky < sea_town < town_lights (additive-ish RGBA)
    < garden < veranda < eaves.

All geometry is a pinhole camera (paint.Camera); layout.json stores it so the shots can project
world points.  The robot renderer is orthographic: use layout px_per_m at the robot's spot.
"""
from __future__ import annotations

import math
import os

import numpy as np
import cv2
from PIL import Image, ImageDraw, ImageFont

from lib import core, paint

F32 = np.float32
C = core.hex_rgb
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
FONT_SANS = os.path.join(ROOT, "assets", "fonts", "notosansjp", "NotoSansJP-Variable.ttf")


def nrm(v):
    v = np.asarray(v, np.float64)
    return v / np.linalg.norm(v)


# =============================================================== layer helpers

class Layer:
    """Straight-alpha RGBA accumulator that also keeps a per-pixel normal + AO for relighting."""

    def __init__(self, hw):
        self.hw = (int(hw[0]), int(hw[1]))
        self.rgb = np.zeros(self.hw + (3,), F32)
        self.a = np.zeros(self.hw, F32)
        self.n = np.zeros(self.hw + (3,), F32)
        self.n[..., 2] = -1.0
        self.ao = np.ones(self.hw, F32)

    def put(self, mask, bbox, col, normal=None, ao=None, opacity=1.0):
        if mask is None:
            return
        x0, y0, x1, y1 = bbox
        m = (mask * opacity).astype(F32)
        A = self.a[y0:y1, x0:x1]
        na = m + A * (1 - m)
        inv = 1.0 / np.maximum(na, 1e-6)
        c = np.broadcast_to(np.asarray(col, F32), (y1 - y0, x1 - x0, 3))
        self.rgb[y0:y1, x0:x1] = c * (m * inv)[..., None] + self.rgb[y0:y1, x0:x1] * (A * (1 - m) * inv)[..., None]
        self.a[y0:y1, x0:x1] = na
        k = m > 0.5
        if normal is not None:
            nn = np.broadcast_to(np.asarray(normal, F32), (y1 - y0, x1 - x0, 3))
            self.n[y0:y1, x0:x1][k] = nn[k]
        if ao is not None:
            aa = np.broadcast_to(np.asarray(ao, F32), (y1 - y0, x1 - x0))
            self.ao[y0:y1, x0:x1] += (aa - self.ao[y0:y1, x0:x1]) * m

    def rgba(self):
        return np.concatenate([self.rgb, self.a[..., None]], -1)


def fill(layer, poly, col, normal=None, ao=None, opacity=1.0):
    m, bb = paint.poly_mask_local([np.asarray(poly, np.float64)], 2, layer.hw)
    if m is None:
        return None, None
    layer.put(m, bb, col, normal, ao, opacity)
    return m, bb


def fill_line(layer, pts, width, col, opacity=1.0, taper=0.0, normal=None):
    m, bb = paint.line_mask_local([np.asarray(pts, np.float64)], width, layer.hw, taper=taper)
    if m is None:
        return None, None
    layer.put(m, bb, col, normal, None, opacity)
    return m, bb


_BRUSHES = {}


def brush(length, width, seed=0, dry=0.45):
    k = (round(length, 1), round(width, 1), seed, dry)
    if k not in _BRUSHES:
        _BRUSHES[k] = paint.Brush(length, width, seed=("hx", seed), variants=5, angles=24, dry=dry)
    return _BRUSHES[k]


def strokes(img, mask, seed, length, width, angle, density=0.7, val=0.03, temp=0.012, op=(0.35, 0.6),
            jit=0.08, dry=0.45, bbox=None, sat=0.03):
    """Gouache strokes sampled from img itself, clipped to `mask` (crisp edges stay crisp)."""
    if bbox is None:
        ys, xs = np.nonzero(mask > 0.02)
        if len(ys) == 0:
            return img
        bbox = (xs.min(), ys.min(), xs.max() + 1, ys.max() + 1)
    x0, y0, x1, y1 = [int(v) for v in bbox]
    sub = img[y0:y1, x0:x1]
    m = mask[y0:y1, x0:x1] if mask.shape[:2] == img.shape[:2] else mask
    work = sub.copy()
    paint.brush_pass(work, sub.copy(), m, brush(length, width, seed % 7 if isinstance(seed, int) else 3, dry),
                     ("st", seed), density=density, angle=angle, angle_jitter=jit, val_jitter=val,
                     temp_jitter=temp, sat_jitter=sat, opacity=op)
    img[y0:y1, x0:x1] = sub + (work - sub) * m[..., None]
    return img


def band_stroke(layer, p0, p1, w0, col, opacity, seed, bend=0.25):
    """One broad brush stroke (a soft-ended band) from p0 to p1, ~w0 px wide."""
    r = core.rng("band", seed)
    p0, p1 = np.asarray(p0, np.float64), np.asarray(p1, np.float64)
    d = p1 - p0
    L = np.linalg.norm(d) + 1e-6
    t = np.linspace(0, 1, 14)
    nrmv = np.array([-d[1], d[0]]) / L
    off = np.sin(t * np.pi) * bend * w0 * r.uniform(-1, 1)
    w = w0 * (0.55 + 0.45 * np.sin(np.clip(t * 1.15, 0, 1) * np.pi) ** 0.5) * (1 + r.uniform(-0.12, 0.12, len(t)))
    c = p0[None] + d[None] * t[:, None] + nrmv[None] * off[:, None]
    up = c + nrmv[None] * w[:, None] / 2
    dn = c - nrmv[None] * w[:, None] / 2
    poly = np.vstack([up, dn[::-1]])
    m, bb = paint.poly_mask_local([poly], 2, layer.hw)
    if m is None:
        return
    m = cv2.GaussianBlur(m, (0, 0), max(0.6, w0 * 0.06))
    layer.rgb[bb[1]:bb[3], bb[0]:bb[2]] += (np.asarray(col, F32) - layer.rgb[bb[1]:bb[3], bb[0]:bb[2]]) * (m * opacity * (layer.a[bb[1]:bb[3], bb[0]:bb[2]] > 0.5))[..., None]


def text_image(text, size, color=(0, 0, 0), weight=700, pad=4):
    f = ImageFont.truetype(FONT_SANS, int(size))
    try:
        f.set_variation_by_axes([weight])
    except Exception:
        pass
    x0, y0, x1, y1 = f.getbbox(text)
    im = Image.new("L", (x1 - x0 + 2 * pad, y1 - y0 + 2 * pad), 0)
    ImageDraw.Draw(im).text((pad - x0, pad - y0), text, fill=255, font=f)
    a = np.asarray(im, F32) / 255.0
    rgb = np.empty(a.shape + (3,), F32)
    rgb[...] = np.asarray(color, F32)
    return np.concatenate([rgb, a[..., None]], -1)


def warp_rgba_to_quad(src, quad, hw):
    """Perspective-warp an RGBA image onto a 4-point quad (TL, TR, BR, BL) in a canvas of hw."""
    h, w = src.shape[:2]
    S = np.array([[0, 0], [w, 0], [w, h], [0, h]], np.float32)
    M = cv2.getPerspectiveTransform(S, np.asarray(quad, np.float32))
    pm = core.premultiply(src)
    out = cv2.warpPerspective(pm, M, (hw[1], hw[0]), flags=cv2.INTER_LINEAR,
                              borderMode=cv2.BORDER_CONSTANT, borderValue=0)
    return core.unpremultiply(out)


def over_layer(dst_rgb, rgba):
    return core.over(dst_rgb, rgba)


def convex(points):
    p = np.asarray(points, np.float32).reshape(-1, 1, 2)
    return cv2.convexHull(p).reshape(-1, 2).astype(np.float64)


def clip_poly_halfplane(poly, a, b, c):
    """Keep the part of a polygon with a*x + b*y + c >= 0 (Sutherland-Hodgman)."""
    out = []
    n = len(poly)
    for i in range(n):
        P, Q = poly[i], poly[(i + 1) % n]
        fp, fq = a * P[0] + b * P[1] + c, a * Q[0] + b * Q[1] + c
        if fp >= 0:
            out.append(P)
        if (fp >= 0) != (fq >= 0):
            t = fp / (fp - fq)
            out.append(P + (Q - P) * t)
    return np.array(out) if out else np.zeros((0, 2))


def box_corners(b):
    x0, y0, z0, x1, y1, z1 = b
    return np.array([(x, y, z) for x in (x0, x1) for y in (y0, y1) for z in (z0, z1)], np.float64)


# ===================================================================== lights

E_LIGHTS = {
    # L = direction the light TRAVELS (world).  sky/bounce/sun are light multipliers.
    "dusk": dict(L=nrm((0.92, -0.33, -0.20)), sun=np.array([1.55, 1.04, 0.66], F32),
                 sky=np.array([0.70, 0.62, 0.92], F32), bounce=np.array([0.80, 0.60, 0.56], F32),
                 shadow_tint="#5B4E7E", preset="evening"),
    "noon": dict(L=nrm((-0.45, -0.80, 0.40)), sun=np.array([1.06, 1.00, 0.88], F32),
                 sky=np.array([0.56, 0.66, 0.92], F32), bounce=np.array([0.74, 0.72, 0.68], F32),
                 shadow_tint="#5C6FA0", preset="summer"),
    "sunset": dict(L=nrm((0.70, -0.16, 0.70)), sun=np.array([1.50, 0.84, 0.50], F32),
                   sky=np.array([0.62, 0.62, 1.16], F32), bounce=np.array([0.56, 0.50, 0.80], F32),
                   shadow_tint="#4C4474", preset="evening"),
}


def relight(layer, lt, vis=None, rim=None):
    n = layer.n
    up = n[..., 1:2]
    amb = lt["sky"][None, None, :] * (0.55 + 0.45 * up) + lt["bounce"][None, None, :] * (0.45 - 0.45 * up)
    L = np.asarray(lt["L"], F32)
    ndl = np.clip(-(n @ L), 0, 1)
    if vis is not None:
        ndl = ndl * vis
    out = layer.rgb * (amb * layer.ao[..., None] + lt["sun"][None, None, :] * ndl[..., None])
    return np.clip(out, 0, 1).astype(F32)


# Sunset (S08a): the low sun from the front-left is cut by the houses across the lane.  Their roofline
# (H at Z0, behind the camera) puts the street and the lower facade in cool shade; a gap between two of
# them (x in `slot` on the caster plane) lets one warm shaft through onto the door's left panel, where
# the robot stops.  Everything above the shade line still catches the last orange light.
SUNSET_SHADE = dict(H=2.60, Z0=-1.5, slot=(-5.20, -4.35), soft0=0.012, soft_k=0.0025)
_VIOLET = np.array([0.86, 0.80, 1.30], F32) / F32(0.2126 * 0.86 + 0.7152 * 0.80 + 0.0722 * 1.30)


def sunset_vis(X, Y, Z, lt=None):
    """Sun visibility 0..1 (1 = lit) of BG points at sunset: trace each point back along the light to
    the caster plane Z0 and test the roofline / the gap.  Soft edge grows with the distance."""
    L = np.asarray((lt or E_LIGHTS["sunset"])["L"], F32)
    sh = SUNSET_SHADE
    Z = np.asarray(Z, F32)
    t = np.maximum((Z - F32(sh["Z0"])) / L[2], 0.0)
    yg = np.asarray(Y, F32) - t * L[1]
    xg = np.asarray(X, F32) - t * L[0]
    w = F32(sh["soft0"]) + F32(sh["soft_k"]) * t
    above = core.smoothstep(-w, w, yg - F32(sh["H"]))
    a, b = sh["slot"]
    gap = core.smoothstep(-w, w, xg - F32(a)) * core.smoothstep(-w, w, F32(b) - xg)
    return np.clip(np.maximum(above, gap), 0.0, 1.0).astype(F32)


def plane_points(kind, v, hw=None):
    """World (X, Y, Z) of every canvas pixel on the plane z = v ('z') or y = v ('y')."""
    hw = hw or (EH, EW)
    yy, xx = np.mgrid[0:hw[0], 0:hw[1]].astype(F32)
    if kind == "z":
        Z = np.full(hw, v, F32)
        return (xx - ECX) / EF * Z, ECAMY - (yy - ECY) / EF * Z, Z
    Z = np.where(yy > ECY + 2, EF * (ECAMY - v) / np.maximum(yy - ECY, 1e-3), 1e4).astype(F32)
    return (xx - ECX) / EF * Z, np.full(hw, v, F32), Z


def sunset_shade_grade(img, vis, amt=0.34):
    """Shade = only the cool sky: pull it further toward violet at the same luminance (anime shade)."""
    y = (img[..., :3] @ np.array([0.2126, 0.7152, 0.0722], F32))[..., None]
    sh = (1.0 - np.clip(vis, 0, 1))[..., None] * amt
    return np.clip(img + sh * (y * _VIOLET - img), 0, 1).astype(F32)


def light_img_dir(lt):
    """Direction TO the light in image coords (x right, y down, z toward viewer) for clump shading."""
    L = lt["L"]
    return (-float(L[0]), float(L[1]), float(L[2]) + 0.0)


# ============================================================ ENTRANCE (S02a / S07c / S08a)

EW, EH = 2304, 1296
EF, ECX, ECY, ECAMY = 1750.0, 1152.0, 590.0, 1.10
ZW, ZF = 4.40, 3.78                 # house front wall plane / lane edge + block-fence face
XH0 = -0.80                         # house front-left corner
FEN_X1, FEN_RET, FEN_H = -1.43, -1.43, 1.45
DOOR = (0.58, 0.06, 2.30, 1.82)     # opening x0, y0, x1, y1 (m)
POSTS = ((0.48, 0.58), (2.30, 2.40))
MB = dict(x0=0.10, x1=0.38, y0=0.42, y1=0.66, d=0.12)
HIS = dict(x0=0.30, x1=2.66, y0=1.97, y1=2.07, d=0.55)
EAVE_Y, EAVE_D = 2.44, 0.62
WALL_Y0 = 0.40
STEP = (0.95, 0.0, 4.02, 2.05, 0.12, 4.36)          # x0, y0, z0, x1, y1, z1 (沓脱石)
STONES = [((1.22, 3.88), 0.20, 0.13), ((0.62, 3.70), 0.19, 0.12)]
STOP_XZ = (-0.13, 4.02)
WALK_Z = 3.62
PARCELS = {"parcel_a": (1.55, 0.12, 4.00, 1.97, 0.42, 4.30), "parcel_b": (1.10, 0.12, 4.04, 1.44, 0.34, 4.28)}
PLANT_SPOTS = {"geranium": (-0.42, 4.24), "bonsai": (0.80, 4.20), "asagao": (2.56, 4.22)}


def ecam():
    return paint.Camera((0.0, ECAMY, 0.0), 0.0, 0.0, EF, ECX, ECY)


def P2(X, Y, Z):
    return np.array([ECX + EF * X / Z, ECY - EF * (Y - ECAMY) / Z], np.float64)


def frect(x0, y0, x1, y1, Z):
    return np.array([P2(x0, y1, Z), P2(x1, y1, Z), P2(x1, y0, Z), P2(x0, y0, Z)])


def gpt(X, Z, Y=0.0):
    return P2(X, Y, Z)


def pxm_at(Z):
    return EF / Z


def ground_y(Z):
    return ECY + EF * ECAMY / Z


def e_shadow_boxes(boxes, L, receiver, hw=(EH, EW), exclude_self=True, blur=0.9):
    m = np.zeros(hw, F32)
    for b in boxes:
        Pc = box_corners(b)
        if receiver[0] == "y":
            y0 = receiver[1]
            t = np.maximum((y0 - Pc[:, 1]) / L[1], 0)
            Q = Pc + t[:, None] * L
            hull = convex(Q[:, [0, 2]])
            hull = clip_poly_halfplane(hull, 0, 1, -1.3)
            if len(hull) < 3:
                continue
            scr = np.stack([ECX + EF * hull[:, 0] / hull[:, 1], ECY - EF * (y0 - ECAMY) / hull[:, 1]], 1)
        else:
            z0 = receiver[1]
            if L[2] <= 1e-3:
                continue
            t = np.maximum((z0 - Pc[:, 2]) / L[2], 0)
            Q = Pc + t[:, None] * L
            hull = convex(Q[:, [0, 1]])
            scr = np.stack([ECX + EF * hull[:, 0] / z0, ECY - EF * (hull[:, 1] - ECAMY) / z0], 1)
        sm = paint.poly_mask(hw, [scr])
        if exclude_self:
            q = np.array([P2(*p) for p in Pc])
            sm = sm * (1 - paint.poly_mask(hw, [convex(q)]))
        m = np.maximum(m, sm)
    if blur:
        m = cv2.GaussianBlur(m, (0, 0), blur)
    return m


def e_billboard_shadow(alpha, zc, L, receiver, hw=(EH, EW)):
    yy, xx = np.mgrid[0:hw[0], 0:hw[1]].astype(F32)
    if receiver[0] == "z":
        Z = np.full(hw, receiver[1], F32)
        X = (xx - ECX) / EF * Z
        Y = ECAMY - (yy - ECY) / EF * Z
    else:
        y0 = receiver[1]
        Z = np.where(yy > ECY + 2, EF * (ECAMY - y0) / np.maximum(yy - ECY, 1e-3), 1e6).astype(F32)
        X = (xx - ECX) / EF * Z
        Y = np.full(hw, y0, F32)
    if abs(L[2]) < 1e-4:
        return np.zeros(hw, F32)
    s = (Z - zc) / F32(L[2])
    Qx = X - s * F32(L[0])
    Qy = Y - s * F32(L[1])
    qx = (ECX + EF * Qx / zc).astype(F32)
    qy = (ECY - EF * (Qy - ECAMY) / zc).astype(F32)
    sh = cv2.remap(alpha.astype(F32), qx, qy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=0)
    return (sh * (s > 0)).astype(F32)


# ------------------------------------------------------------- albedo painting

def _boards_frontal(layer, X0, X1, Y0, Y1, Z, seed, base, row_h=0.19, joint_every=(1.6, 3.4), ao_top=None):
    """Horizontal clapboards (下見板): flat colour per board, 2-3 broad strokes, sparse grain lines,
    a dark overlap line under each board."""
    r = core.rng("boards", seed)
    base = np.asarray(base, F32)
    rows = []
    y = Y0
    while y < Y1 - 1e-6:
        rows.append((y, min(Y1, y + row_h)))
        y += row_h
    for i, (ya, yb) in enumerate(rows):
        x = X0 - r.uniform(0, 1.4)
        while x < X1:
            seg = r.uniform(*joint_every)
            xa, xb = max(X0, x), min(X1, x + seg)
            if xb - xa > 0.02:
                tint = base * (1 + r.normal(0, 0.045)) + r.normal(0, 0.008, 3).astype(F32)
                fill(layer, frect(xa, ya, xb, yb, Z), tint, (0, 0, -1))
                pa, pb = P2(xa, 0.5 * (ya + yb), Z), P2(xb, 0.5 * (ya + yb), Z)
                hpx = (yb - ya) * EF / Z
                for k in range(r.integers(2, 4)):
                    u0 = r.uniform(0.0, 0.55); u1 = u0 + r.uniform(0.25, 0.6)
                    yo = r.uniform(-0.25, 0.25) * hpx
                    c = tint * (1 + r.choice([-1, 1]) * r.uniform(0.035, 0.08))
                    band_stroke(layer, pa + (pb - pa) * u0 + [0, yo], pa + (pb - pa) * min(u1, 1.0) + [0, yo],
                                hpx * r.uniform(0.35, 0.6), c, r.uniform(0.35, 0.6), (seed, i, x, k))
                for k in range(r.integers(0, 3)):
                    u0 = r.uniform(0, 0.7); u1 = u0 + r.uniform(0.1, 0.3)
                    yy = r.uniform(0.25, 0.8)
                    p0 = P2(xa + (xb - xa) * u0, ya + (yb - ya) * yy, Z)
                    p1 = P2(xa + (xb - xa) * min(u1, 1), ya + (yb - ya) * (yy + r.uniform(-0.12, 0.12)), Z)
                    pts = paint.wobble(np.array([p0, p1]), 0.5, 30, (seed, "g", i, k, x))
                    fill_line(layer, pts, r.uniform(0.9, 1.4), tint * 0.78, r.uniform(0.35, 0.6), taper=0.6)
                # butt joint
                if xb < X1:
                    fill(layer, frect(xb - 0.004, ya, xb + 0.004, yb, Z), tint * 0.5, (0, 0, -1))
            x += seg
        # overlap: dark lip line at the board's lower edge + soft AO just under it
        fill(layer, frect(X0, ya, X1, ya + 0.008, Z), base * 0.42, (0, 0, -1))
        fill(layer, frect(X0, ya + 0.008, X1, ya + 0.014, Z), base * 1.18, (0, 0, -1), opacity=0.5)
    return rows


def _foliage(layer, blobs, palette, seed, light, edge=2.0, stops=(0.3, 0.52, 0.74), opacity=1.0):
    rgb, mask, tone, bb = paint.clump_local(np.asarray(blobs, F32), palette, seed, light=light,
                                            edge_rough=edge, edge_scale=6.0, stops=stops)
    x0, y0, x1, y1 = bb
    H, W = layer.hw
    cx0, cy0, cx1, cy1 = max(0, x0), max(0, y0), min(W, x1), min(H, y1)
    if cx1 <= cx0 or cy1 <= cy0:
        return
    sub_rgb = rgb[cy0 - y0:cy1 - y0, cx0 - x0:cx1 - x0]
    sub_m = mask[cy0 - y0:cy1 - y0, cx0 - x0:cx1 - x0]
    layer.put(sub_m, (cx0, cy0, cx1, cy1), sub_rgb, None, None, opacity)


def _leaf_cluster_blobs(cx, cy, rx, ry, seed, n, rmin, rmax, flat=0.2):
    return paint.crown_blobs(cx, cy, rx, ry, seed, n=n, rmin=rmin, rmax=rmax, flat_bottom=flat)


def e_paint_house():
    """House front: albedo + normals (light-independent)."""
    H = Layer((EH, EW))
    XR = 3.4
    # foundation (mortar)
    fq = frect(XH0, 0.0, XR, WALL_Y0, ZW)
    m, bb = fill(H, fq, C("#8D877F"), (0, 0, -1))
    H.rgb[bb[1]:bb[3], bb[0]:bb[2]] *= 1.0
    strokes(H.rgb, H.a * (1.0), 11, 40, 10, 0.0, density=0.6, val=0.03, op=(0.3, 0.5), bbox=bb)
    fill(H, frect(XH0, 0.0, XR, 0.10, ZW), C("#6F6A66"), (0, 0, -1), opacity=0.55)          # splash/dirt band
    fill(H, frect(XH0, WALL_Y0 - 0.05, XR, WALL_Y0, ZW), C("#77716C"), (0, 0, -1), opacity=0.5)
    # under-floor vent with bars
    fill(H, frect(-0.50, 0.13, -0.16, 0.27, ZW), C("#2E2A2E"), (0, 0, -1))
    for k in range(7):
        xx = -0.48 + k * 0.05
        fill(H, frect(xx, 0.13, xx + 0.018, 0.27, ZW), C("#5D5A58"), (0, 0, -1))
    fill(H, frect(-0.52, 0.27, -0.14, 0.285, ZW), C("#A39D94"), (0, 0, -1))
    # drip board (水切り)
    fill(H, frect(XH0, WALL_Y0, XR, WALL_Y0 + 0.03, ZW - 0.02), C("#5B4A3E"), (0, 0, -1))
    fill(H, frect(XH0, WALL_Y0 + 0.028, XR, WALL_Y0 + 0.034, ZW - 0.02), C("#8B7462"), (0, 0, -1))
    # clapboards
    _boards_frontal(H, XH0 + 0.10, XR, WALL_Y0 + 0.03, 2.62, ZW, "wall", C("#5A4334"))
    # battens (押縁)
    bx = XH0 + 0.10 + 0.40
    battens = []
    while bx < XR:
        battens.append(bx)
        fill(H, frect(bx, WALL_Y0 + 0.03, bx + 0.028, 2.62, ZW - 0.012), C("#4E3A2D"), (0, 0, -1))
        fill(H, frect(bx + 0.006, WALL_Y0 + 0.03, bx + 0.012, 2.62, ZW - 0.012), C("#6B5444"), (0, 0, -1), opacity=0.5)
        bx += 0.455
    # corner post
    fill(H, frect(XH0, WALL_Y0 + 0.03, XH0 + 0.10, 2.62, ZW - 0.01), C("#6E5644"), (0, 0, -1))
    band_stroke(H, P2(XH0 + 0.05, 0.7, ZW), P2(XH0 + 0.05, 2.2, ZW), 0.05 * EF / ZW, C("#7C6450"), 0.5, "cp1")
    fill(H, frect(XH0 + 0.085, WALL_Y0 + 0.03, XH0 + 0.10, 2.62, ZW - 0.01), C("#4A382C"), (0, 0, -1))
    # --- lattice window (格子窓) left of the mailbox
    wx0, wx1, wy0, wy1 = -0.64, -0.08, 1.12, 1.74
    fill(H, frect(wx0 - 0.04, wy0 - 0.05, wx1 + 0.04, wy1 + 0.04, ZW - 0.02), C("#4C3829"), (0, 0, -1))
    glass = frect(wx0, wy0, wx1, wy1, ZW + 0.01)
    fill(H, glass, C("#6E6A7A"), (0, 0, -1))
    gm_win = paint.poly_mask((EH, EW), [glass])
    k = 0
    xx = wx0 + 0.012
    while xx < wx1 - 0.01:
        fill(H, frect(xx, wy0, xx + 0.022, wy1, ZW - 0.035), C("#5B4433"), (0, 0, -1))
        fill(H, frect(xx + 0.017, wy0, xx + 0.022, wy1, ZW - 0.035), C("#3F2F24"), (0, 0, -1))
        xx += 0.052
        k += 1
    fill(H, frect(wx0 - 0.06, wy0 - 0.07, wx1 + 0.06, wy0 - 0.04, ZW - 0.05), C("#5E4736"), (0, 0, -1))  # sill
    fill(H, frect(wx0 - 0.06, wy0 - 0.05, wx1 + 0.06, wy0 - 0.04, ZW - 0.05), C("#3A2B22"), (0, 0, -1))
    # --- door posts, threshold, lintel, door panels
    fill(H, frect(DOOR[0] - 0.02, 0.0, DOOR[2] + 0.02, 0.06, ZW - 0.03), C("#8F8A84"), (0, 0, -1))   # stone sill
    fill(H, frect(DOOR[0] - 0.02, 0.05, DOOR[2] + 0.02, 0.06, ZW - 0.03), C("#B3ADA4"), (0, 0, -1))
    glass_masks = []
    panels = [(DOOR[0], 0.5 * (DOOR[0] + DOOR[2]) + 0.03, ZW + 0.03), (0.5 * (DOOR[0] + DOOR[2]) - 0.03, DOOR[2], ZW + 0.06)]
    wood_door = C("#6B4A33")
    house_layer = H
    Dp = Layer((EH, EW))
    door_glass = []
    for pi, (z0, z1, zd) in enumerate(panels[::-1]):
        H = Dp if pi == 1 else house_layer
        st, rail, kick = 0.055, 0.05, 0.42
        y0d, y1d = DOOR[1], DOOR[3]
        fill(H, frect(z0, y0d, z1, y1d, zd), wood_door * 0.92, (0, 0, -1))
        zm = 0.5 * (z0 + z1)
        rows = [(y0d + kick, y0d + kick + 0.42), (y0d + kick + 0.45, y0d + kick + 0.86), (y0d + kick + 0.89, y1d - rail)]
        for (ya, yb) in rows:
            for (xa, xb) in ((z0 + st, zm - 0.014), (zm + 0.014, z1 - st)):
                q = frect(xa, ya, xb, yb, zd + 0.004)
                gm, gbb = fill(H, q, C("#77738A"), (0, 0, -1))
                (door_glass if pi == 1 else glass_masks).append((gm, gbb))
                # shadow line under the upper rail (the glass sits deeper than the frame)
                fill(H, frect(xa, yb - 0.012, xb, yb, zd + 0.004), C("#3C3030"), (0, 0, -1), opacity=0.55)
                fill(H, frect(xa, ya, xa + 0.008, yb, zd + 0.004), C("#3C3030"), (0, 0, -1), opacity=0.4)
        # kick panel: two boards + a centre stile line
        fill(H, frect(z0 + st, y0d + 0.04, z1 - st, y0d + kick - 0.02, zd - 0.002), wood_door * 1.04, (0, 0, -1))
        band_stroke(H, P2(z0 + 0.1, y0d + 0.22, zd), P2(z1 - 0.12, y0d + 0.24, zd), 0.12 * EF / zd, wood_door * 1.1, 0.4, ("kick", pi))
        fill(H, frect(zm - 0.006, y0d + 0.04, zm + 0.006, y0d + kick - 0.02, zd - 0.003), wood_door * 0.62, (0, 0, -1))
        fill(H, frect(z0, y0d, z0 + 0.008, y1d, zd - 0.004), wood_door * 1.25, (0, 0, -1), opacity=0.6)  # lit stile edge
        # finger pull (引手)
        fx_ = z1 - 0.10 if pi == 1 else z0 + 0.10
        fill(H, frect(fx_ - 0.014, 0.88, fx_ + 0.014, 0.98, zd - 0.006), C("#2C2420"), (0, 0, -1))
    H = house_layer
    for (x0p, x1p) in POSTS:
        fill(H, frect(x0p, 0.0, x1p, 2.62, ZW - 0.04), C("#705642"), (0, 0, -1))
        band_stroke(H, P2(x0p + 0.03, 0.2, ZW - 0.04), P2(x0p + 0.035, 1.9, ZW - 0.04), 0.045 * EF / ZW, C("#7F6550"), 0.45, ("post", x0p))
        band_stroke(H, P2(x0p + 0.07, 0.6, ZW - 0.04), P2(x0p + 0.065, 2.4, ZW - 0.04), 0.03 * EF / ZW, C("#644C3A"), 0.4, ("post2", x0p))
        fill(H, frect(x1p - 0.012, 0.0, x1p, 2.62, ZW - 0.04), C("#4B392C"), (0, 0, -1))
    fill(H, frect(POSTS[0][0], DOOR[3], POSTS[1][1], DOOR[3] + 0.10, ZW - 0.035), C("#6A503D"), (0, 0, -1))   # lintel
    fill(H, frect(POSTS[0][0], DOOR[3] + 0.088, POSTS[1][1], DOOR[3] + 0.10, ZW - 0.035), C("#87705A"), (0, 0, -1))
    fill(H, frect(POSTS[0][0], DOOR[3], POSTS[1][1], DOOR[3] + 0.012, ZW - 0.035), C("#3A2B22"), (0, 0, -1))
    # name plate (blank) + doorbell on the left post
    npq = frect(0.493, 1.38, 0.567, 1.64, ZW - 0.05)
    fill(H, npq, C("#C9B48E"), (0, 0, -1))
    fill(H, frect(0.493, 1.38, 0.567, 1.39, ZW - 0.05), C("#5C4634"), (0, 0, -1))
    fill(H, frect(0.556, 1.38, 0.567, 1.64, ZW - 0.05), C("#8C7658"), (0, 0, -1))
    band_stroke(H, P2(0.51, 1.43, ZW - 0.05), P2(0.515, 1.60, ZW - 0.05), 0.02 * EF / ZW, C("#D8C6A2"), 0.5, "np")
    fill(H, frect(0.502, 1.16, 0.558, 1.26, ZW - 0.055), C("#E2DCCB"), (0, 0, -1))
    fill(H, frect(0.548, 1.16, 0.558, 1.26, ZW - 0.055), C("#A9A293"), (0, 0, -1))
    c = P2(0.530, 1.205, ZW - 0.06)
    rr = 0.014 * EF / ZW
    th = np.linspace(0, 2 * np.pi, 24)
    fill(H, np.stack([c[0] + np.cos(th) * rr, c[1] + np.sin(th) * rr], 1), C("#C5BCA8"), (0, 0, -1))
    fill(H, np.stack([c[0] + np.cos(th) * rr * 0.6 - 1, c[1] + np.sin(th) * rr * 0.6 - 1], 1), C("#F2EDE0"), (0, 0, -1))
    # --- mailbox (closed): body, lid, shading lines
    mx0, mx1, my0, my1, md = MB["x0"], MB["x1"], MB["y0"], MB["y1"], MB["d"]
    zf = ZW - md
    red = C("#C23B2F")
    fill(H, np.array([P2(mx0, my1, zf), P2(mx0, my1, ZW), P2(mx0, my0, ZW), P2(mx0, my0, zf)]), red * 0.62, (-1, 0, 0))
    fill(H, frect(mx0, my0, mx1, my1, zf), red, (0, 0, -1))
    fill(H, frect(mx0, my0, mx1, my0 + 0.012, zf), red * 0.7, (0, 0, -1))
    # lid (slightly larger, overhanging) : top face + front lip
    fill(H, np.array([P2(mx0 - 0.006, my1 + 0.02, zf - 0.01), P2(mx1 + 0.006, my1 + 0.02, zf - 0.01),
                      P2(mx1 + 0.006, my1 + 0.02, ZW), P2(mx0 - 0.006, my1 + 0.02, ZW)]), red * 1.12, (0, 1, 0))
    fill(H, frect(mx0 - 0.006, my1 - 0.005, mx1 + 0.006, my1 + 0.02, zf - 0.01), red * 0.96, (0, 0, -1))
    fill(H, frect(mx0 - 0.006, my1 - 0.005, mx1 + 0.006, my1 + 0.0, zf - 0.01), red * 0.55, (0, 0, -1))
    # name-card holder + latch
    fill(H, frect(mx0 + 0.07, my0 + 0.10, mx1 - 0.07, my0 + 0.15, zf - 0.003), C("#D9D2C2"), (0, 0, -1))
    fill(H, frect(mx0 + 0.07, my0 + 0.10, mx1 - 0.07, my0 + 0.106, zf - 0.003), C("#7E2A22"), (0, 0, -1))
    fill(H, frect(0.5 * (mx0 + mx1) - 0.01, my0 + 0.03, 0.5 * (mx0 + mx1) + 0.01, my0 + 0.06, zf - 0.003), C("#5E2019"), (0, 0, -1))
    band_stroke(H, P2(mx0 + 0.03, my1 - 0.05, zf), P2(mx1 - 0.05, my1 - 0.06, zf), 0.05 * EF / ZW, red * 1.1, 0.45, "mbx")
    # chipped paint dots near the corners (fixed design, few)
    for (cxm, cym, rm) in ((mx0 + 0.02, my0 + 0.03, 0.006), (mx1 - 0.03, my1 - 0.04, 0.004), (mx1 - 0.015, my0 + 0.08, 0.005)):
        cc = P2(cxm, cym, zf)
        rr = rm * EF / zf
        fill(H, np.stack([cc[0] + np.cos(th) * rr * 1.3, cc[1] + np.sin(th) * rr], 1), C("#8E8A86"), (0, 0, -1))
    # --- hisashi over the door: underside + fascia + brackets
    hx0, hx1, hy0, hy1, hd = HIS["x0"], HIS["x1"], HIS["y0"], HIS["y1"], HIS["d"]
    soff = np.array([P2(hx0, hy0, ZW - hd), P2(hx1, hy0, ZW - hd), P2(hx1, hy0 + 0.03, ZW), P2(hx0, hy0 + 0.03, ZW)])
    fill(H, soff, C("#4A372B"), (0, -1, 0))
    for k in range(9):
        xx = hx0 + 0.08 + k * (hx1 - hx0 - 0.16) / 8
        q = np.array([P2(xx, hy0 - 0.002, ZW - hd), P2(xx + 0.035, hy0 - 0.002, ZW - hd), P2(xx + 0.035, hy0 + 0.028, ZW), P2(xx, hy0 + 0.028, ZW)])
        fill(H, q, C("#3A2B22"), (0, -1, 0))
    fill(H, frect(hx0, hy0, hx1, hy1, ZW - hd), C("#5A4231"), (0, 0, -1))
    fill(H, frect(hx0, hy1 - 0.025, hx1, hy1, ZW - hd - 0.01), C("#7A8C7E"), (0, 0, -1))      # copper drip edge (patina)
    fill(H, frect(hx0, hy0, hx1, hy0 + 0.008, ZW - hd), C("#35281F"), (0, 0, -1))
    band_stroke(H, P2(hx0 + 0.2, hy0 + 0.045, ZW - hd), P2(hx1 - 0.3, hy0 + 0.05, ZW - hd), 0.04 * EF / ZW, C("#6A5040"), 0.45, "fas")
    for xb in (POSTS[0][0] + 0.02, POSTS[1][0] + 0.02):
        q = [P2(xb, 1.80, ZW - 0.04), P2(xb + 0.06, 1.80, ZW - 0.04), P2(xb + 0.06, hy0, ZW - hd + 0.05), P2(xb, hy0, ZW - hd + 0.05)]
        fill(H, np.array(q), C("#5E4736"), (0, 0, -1))
        fill(H, np.array([q[1], q[2], P2(xb + 0.06, hy0, ZW - hd + 0.07), P2(xb + 0.06, 1.80, ZW - 0.02)]), C("#3E2F25"), (1, 0, 0))
    # --- downspout + brackets
    for (x0s, x1s) in ((3.02, 3.08),):
        fill(H, frect(x0s, 0.0, x1s, 2.62, ZW - 0.10), C("#6B625A"), (0, 0, -1))
        fill(H, frect(x0s + 0.008, 0.0, x0s + 0.018, 2.62, ZW - 0.10), C("#9A9086"), (0, 0, -1), opacity=0.7)
        for yb in (0.6, 1.5, 2.3):
            fill(H, frect(x0s - 0.01, yb, x1s + 0.01, yb + 0.025, ZW - 0.105), C("#4F4842"), (0, 0, -1))
    # --- main eave soffit (top of frame) with rafters
    ez = ZW - EAVE_D
    sq = np.array([P2(-1.25, EAVE_Y - 0.04, ez), P2(4.5, EAVE_Y - 0.04, ez), P2(4.5, EAVE_Y, ZW), P2(-1.25, EAVE_Y, ZW)])
    fill(H, sq, C("#3E3028"), (0, -1, 0))
    xx = -1.20
    while xx < 4.5:
        q = np.array([P2(xx, EAVE_Y - 0.10, ez), P2(xx + 0.045, EAVE_Y - 0.10, ez), P2(xx + 0.045, EAVE_Y - 0.06, ZW), P2(xx, EAVE_Y - 0.06, ZW)])
        fill(H, q, C("#4C3A2E"), (0, -1, 0))
        fill(H, np.array([q[1], P2(xx + 0.045, EAVE_Y - 0.04, ez), P2(xx + 0.045, EAVE_Y, ZW), q[2]]), C("#2E241E"), (1, 0, 0))
        xx += 0.30
    fill(H, np.array([P2(-1.25, EAVE_Y - 0.11, ez), P2(4.5, EAVE_Y - 0.11, ez), P2(4.5, EAVE_Y + 0.3, ez), P2(-1.25, EAVE_Y + 0.3, ez)]), C("#2C221D"), (0, 0, -1))
    fill(H, frect(XH0 - 0.01, EAVE_Y - 0.13, 4.5, EAVE_Y - 0.04, ZW - 0.01), C("#4D3B2F"), (0, 0, -1))   # wall plate
    opening = paint.poly_mask((EH, EW), [frect(DOOR[0], DOOR[1], DOOR[2], DOOR[3], ZW + 0.03)])
    zr = 0.5 * (DOOR[0] + DOOR[2]) - 0.03
    right_panel = paint.poly_mask((EH, EW), [frect(zr, DOOR[1], DOOR[2], DOOR[3], ZW + 0.06)])
    H.a *= (1 - np.clip(opening * (1 - right_panel), 0, 1))
    _E_CACHE["door_panel"] = (Dp, door_glass)
    return H, gm_win, glass_masks, battens


def e_house_casters():
    b = []
    mx0, mx1, my0, my1, md = MB["x0"], MB["x1"], MB["y0"], MB["y1"], MB["d"]
    b.append((mx0 - 0.006, my0, ZW - md - 0.01, mx1 + 0.006, my1 + 0.02, ZW))
    b.append((HIS["x0"], HIS["y0"], ZW - HIS["d"], HIS["x1"], HIS["y1"] + 0.05, ZW))
    b.append((-1.25, EAVE_Y - 0.11, ZW - EAVE_D, 4.5, EAVE_Y + 0.3, ZW))
    for (x0p, x1p) in POSTS:
        b.append((x0p, 0.0, ZW - 0.04, x1p, 2.62, ZW))
    b.append((POSTS[0][0], DOOR[3], ZW - 0.035, POSTS[1][1], DOOR[3] + 0.10, ZW))
    b.append((-0.70, 1.05, ZW - 0.05, -0.02, 1.08, ZW))
    b.append((-0.68, 1.07, ZW - 0.035, -0.04, 1.78, ZW - 0.02))
    b.append((0.493, 1.38, ZW - 0.05, 0.567, 1.64, ZW))
    b.append((3.02, 0.0, ZW - 0.10, 3.08, 2.62, ZW - 0.04))
    b.append((XH0, WALL_Y0, ZW - 0.02, 3.4, WALL_Y0 + 0.034, ZW))
    return b


def e_paint_ground():
    G = Layer((EH, EW))
    r = core.rng("lane")
    # lane setts (石畳), running bond rows parallel to the wall
    z = 2.55
    row = 0
    while z < ZF - 0.02:
        dz = 0.20 * (1 + r.uniform(-0.08, 0.08))
        za, zb = z, min(ZF - 0.08, z + dz)
        if zb - za < 0.03:
            break
        xl, xr = (0 - ECX) / EF * zb - 0.6, (EW - ECX) / EF * zb + 0.6
        x = xl - r.uniform(0, 0.35)
        while x < xr:
            w = r.uniform(0.28, 0.46)
            j = 0.011
            q = np.array([gpt(x + j, zb - j), gpt(x + w - j, zb - j), gpt(x + w - j, za + j), gpt(x + j, za + j)])
            q = paint.wobble(q, 0.35, 60, ("st", row, x), closed=True)
            base = C("#958E83") * (1 + r.normal(0, 0.05)) + np.array([r.normal(0, 0.012), 0, r.normal(0, 0.014)], F32)
            fill(G, q, base, (0, 1, 0))
            # worn lighter top + darker lower edge (stone thickness reads)
            qq = np.array([gpt(x + j + 0.02, zb - j - 0.01), gpt(x + w - j - 0.03, zb - j - 0.01), gpt(x + w - j - 0.04, za + j + 0.05), gpt(x + j + 0.03, za + j + 0.04)])
            fill(G, paint.wobble(qq, 0.8, 50, ("st2", row, x), closed=True), base * 1.06, (0, 1, 0), opacity=0.55)
            fill(G, np.array([gpt(x + j, za + j + 0.012), gpt(x + w - j, za + j + 0.012), gpt(x + w - j, za + j), gpt(x + j, za + j)]), base * 0.72, (0, 1, 0), opacity=0.8)
            x += w
        z = zb
        row += 1
    # joints/dirt underneath: paint first? -> background colour of the lane
    lane_q = np.array([gpt(-4, ZF), gpt(4, ZF), gpt(4, 2.4), gpt(-4, 2.4)])
    bg = Layer((EH, EW))
    fill(bg, lane_q, C("#5E574F"), (0, 1, 0))
    # curb / gutter lid strip between lane and the house strip
    fill(bg, np.array([gpt(FEN_X1, ZF + 0.10), gpt(4, ZF + 0.10), gpt(4, ZF - 0.08), gpt(FEN_X1, ZF - 0.08)]), C("#9C978D"), (0, 1, 0))
    for k in range(-1, 14):
        xx = -1.30 + k * 0.50
        fill(bg, np.array([gpt(xx, ZF + 0.10), gpt(xx + 0.012, ZF + 0.10), gpt(xx + 0.012, ZF - 0.08), gpt(xx, ZF - 0.08)]), C("#5C5852"), (0, 1, 0))
    # front strip: gravel
    gq = np.array([gpt(XH0 - 0.02, ZW), gpt(4, ZW), gpt(4, ZF + 0.10), gpt(XH0 - 0.02, ZF + 0.10)])
    gm, gbb = fill(bg, gq, C("#9E968A"), (0, 1, 0))
    # alley floor (packed earth, goes deep)
    aq = np.array([gpt(-6.0, 8.0), gpt(XH0, 8.0), gpt(XH0, ZF + 0.10), gpt(-6.0, ZF + 0.10)])
    fill(bg, aq, C("#6E6656"), (0, 1, 0))
    rr0 = core.rng("sidegarden")
    for k, (X, Z) in enumerate(((-1.05, 4.3), (-1.25, 5.0), (-1.1, 5.8), (-1.3, 6.7))):
        th = np.linspace(0, 2 * np.pi, 18, endpoint=False)
        q = np.array([gpt(X + np.cos(t) * 0.2, Z + np.sin(t) * 0.14, 0.02) for t in th])
        fill(bg, q, C("#8A857E"), (0, 1, 0))
    for i in range(60):
        X = rr0.uniform(-2.6, XH0 - 0.05); Z = rr0.uniform(ZF + 0.2, 7.9)
        p = gpt(X, Z); s_ = EF / Z
        band_stroke(bg, p - [0.12 * s_, 0], p + [0.12 * s_, 0], 0.04 * s_, C("#5F7046") * rr0.uniform(0.85, 1.1), 0.7, ("sg", i))
    # composite: bg under lane stones
    out = Layer((EH, EW))
    out.rgb[:] = bg.rgb; out.a[:] = bg.a; out.n[:] = bg.n
    k = G.a[..., None]
    out.rgb = out.rgb * (1 - k) + G.rgb * k
    out.a = np.maximum(out.a, G.a)
    # gravel: sparse dabs (not noise)
    rr = core.rng("gravel")
    for i in range(900):
        X = rr.uniform(XH0, 3.4); Z = rr.uniform(ZF + 0.12, ZW - 0.01)
        p = gpt(X, Z)
        s = rr.uniform(0.012, 0.03) * EF / Z
        th = np.linspace(0, 2 * np.pi, 10)
        q = np.stack([p[0] + np.cos(th) * s * rr.uniform(0.8, 1.2), p[1] + np.sin(th) * s * 0.45], 1)
        col = C("#B5AD9F") * rr.uniform(0.85, 1.12)
        fill(out, q, col, (0, 1, 0), opacity=0.85)
        fill(out, q + [0, s * 0.22], col * 0.62, (0, 1, 0), opacity=0.5)
    strokes(out.rgb, out.a, 21, 34, 8, 0.0, density=0.55, val=0.03, op=(0.3, 0.55), bbox=(0, int(ground_y(ZW)) - 4, EW, EH))
    # stepping stones (flat, irregular) + the big step stone at the door
    for i, ((X, Z), rx, rz) in enumerate(STONES):
        th = np.linspace(0, 2 * np.pi, 22, endpoint=False)
        rad = 1 + 0.12 * np.sin(th * 3 + i) + 0.06 * np.cos(th * 5 + 2 * i)
        top = np.array([gpt(X + np.cos(t) * rx * k, Z + np.sin(t) * rz * k, 0.035) for t, k in zip(th, rad)])
        side = np.array([gpt(X + np.cos(t) * rx * k, Z + np.sin(t) * rz * k, 0.0) for t, k in zip(th, rad)])
        fill(out, convex(np.vstack([top, side])), C("#77716B"), (0, 0, -1))
        fill(out, top, C("#9C978F") * (1 + 0.04 * i), (0, 1, 0))
        band_stroke(out, top.mean(0) - [rx * EF / Z * 0.5, 0], top.mean(0) + [rx * EF / Z * 0.4, -2], rz * EF / Z * 0.5, C("#A29D95"), 0.5, ("ss", i))
    x0, y0, z0, x1, y1, z1 = STEP
    fill(out, np.array([P2(x0, y1, z0), P2(x1, y1, z0), P2(x1, y0, z0), P2(x0, y0, z0)]), C("#6E6A66"), (0, 0, -1))
    fill(out, np.array([P2(x0, y1, z0), P2(x1, y1, z0), P2(x1 + 0.0, y1, z1), P2(x0, y1, z1)]), C("#9A958E"), (0, 1, 0))
    fill(out, np.array([P2(x0, y1, z0), P2(x0, y1, z1), P2(x0, y0, z1), P2(x0, y0, z0)]), C("#5A5652"), (-1, 0, 0))
    band_stroke(out, P2(x0 + 0.1, y1, z0 + 0.12), P2(x1 - 0.2, y1, z0 + 0.15), 0.08 * EF / z0, C("#ABA59D"), 0.5, "stp")
    band_stroke(out, P2(x0 + 0.15, 0.06, z0), P2(x1 - 0.1, 0.07, z0), 0.05 * EF / z0, C("#7C7772"), 0.5, "stp2")
    # weeds along the wall base and the alley edge (small tufts, not noise)
    rr = core.rng("weeds")
    for i in range(70):
        X = rr.uniform(XH0, 3.3)
        if DOOR[0] - 0.1 < X < DOOR[2] + 0.1 and rr.uniform() < 0.8:
            continue
        Z = ZW - rr.uniform(0.0, 0.06)
        p = gpt(X, Z)
        s = EF / Z
        for b in range(rr.integers(3, 7)):
            a = rr.uniform(-1.0, 1.0)
            L = rr.uniform(0.03, 0.09) * s
            pts = np.array([p, p + [np.sin(a) * L * 0.5, -L * 0.6], p + [np.sin(a) * L, -L]])
            fill_line(out, pts, rr.uniform(1.4, 2.6), C("#5E7A3E") * rr.uniform(0.8, 1.15), 0.95, taper=0.7, normal=(0, 1, 0))
    return out


def e_paint_fence():
    Fn = Layer((EH, EW))
    r = core.rng("fence")
    xl = (0 - ECX) / EF * ZF - 0.3
    fill(Fn, frect(xl, 0.0, FEN_X1, FEN_H, ZF + 0.005), C("#6F6A64"), (0, 0, -1))   # mortar underlay
    # front face, block by block
    for course in range(7):
        ya, yb = course * 0.2, course * 0.2 + 0.19
        off = 0.2 if course % 2 else 0.0
        x = xl - off
        while x < FEN_X1:
            xa, xb = x, min(FEN_X1, x + 0.39)
            tint = C("#9A958D") * (1 + r.normal(0, 0.035))
            fill(Fn, frect(xa, ya, xb, yb, ZF), tint, (0, 0, -1))
            band_stroke(Fn, P2(xa + 0.05, ya + 0.1, ZF), P2(xb - 0.06, ya + 0.09, ZF), 0.08 * EF / ZF, tint * (1 + r.uniform(-0.05, 0.05)), 0.45, ("blk", course, x))
            if course == 5:   # 透かしブロック: decorative pierced blocks
                cx_, cy_ = 0.5 * (xa + xb), 0.5 * (ya + yb)
                for (dx, dy) in ((-0.085, 0), (0.085, 0)):
                    th = np.linspace(0, 2 * np.pi, 28)
                    c = P2(cx_ + dx, cy_ + dy, ZF)
                    rr_ = 0.062 * EF / ZF
                    hole = np.stack([c[0] + np.cos(th) * rr_, c[1] + np.sin(th) * rr_], 1)
                    fill(Fn, hole, C("#3E3A3E"), (0, 0, -1))
                    fill(Fn, np.stack([c[0] + np.cos(th) * rr_ * 0.45, c[1] + np.sin(th) * rr_ * 0.45], 1), tint * 0.95, (0, 0, -1))
                    for a in (0, np.pi / 2):
                        p0 = c + rr_ * np.array([np.cos(a), np.sin(a)]); p1 = c - rr_ * np.array([np.cos(a), np.sin(a)])
                        fill_line(Fn, np.array([p0, p1]), 0.012 * EF / ZF, tint * 0.95, 1.0)
            x += 0.40
        fill(Fn, frect(xl, yb, FEN_X1, yb + 0.01, ZF), C("#6F6A64"), (0, 0, -1))
    fill(Fn, frect(FEN_X1 - 0.20, 0.0, FEN_X1, FEN_H, ZF - 0.01), C("#A39E96"), (0, 0, -1))
    fill(Fn, frect(FEN_X1 - 0.012, 0.0, FEN_X1, FEN_H, ZF - 0.01), C("#77726B"), (0, 0, -1))
    # cap
    fill(Fn, frect(xl, FEN_H - 0.04, FEN_X1 + 0.012, FEN_H + 0.04, ZF - 0.012), C("#B0AAA1"), (0, 0, -1))
    fill(Fn, np.array([P2(xl, FEN_H + 0.04, ZF - 0.012), P2(FEN_X1 + 0.012, FEN_H + 0.04, ZF - 0.012), P2(FEN_X1 + 0.012, FEN_H + 0.04, ZF + 0.13), P2(xl, FEN_H + 0.04, ZF + 0.13)]), C("#BDB7AE"), (0, 1, 0))
    # rain streaks under the cap (a few broad vertical strokes)
    for i in range(9):
        X = r.uniform(xl + 0.1, FEN_X1 - 0.05)
        band_stroke(Fn, P2(X, FEN_H - 0.05, ZF), P2(X + r.uniform(-0.02, 0.02), FEN_H - r.uniform(0.3, 0.9), ZF), r.uniform(0.03, 0.07) * EF / ZF, C("#77736C"), 0.35, ("rain", i), bend=0.1)
    # moss at the foot
    for i in range(14):
        X = r.uniform(xl, FEN_X1)
        band_stroke(Fn, P2(X, 0.02, ZF), P2(X + r.uniform(0.1, 0.3), 0.03, ZF), r.uniform(0.02, 0.05) * EF / ZF, C("#6C7A4E"), 0.5, ("moss", i))
    return Fn


def e_paint_ivy(lt, seed="ivy"):
    """Ivy (ツタ) draping over the fence: leaf clusters along a few hanging vines."""
    Iv = Layer((EH, EW))
    r = core.rng(seed)
    light = light_img_dir(lt)
    pal = [C("#22381F"), C("#355730"), C("#557E3E"), C("#86A956")]
    for v in range(7):
        X0 = r.uniform(-2.45, FEN_X1 - 0.15)
        length = r.uniform(0.35, 1.2)
        n = int(length / 0.06)
        pts = []
        X, Y = X0, FEN_H + 0.05
        for i in range(n):
            pts.append((X, Y))
            X += r.normal(0, 0.02); Y -= 0.06
        pts = np.array(pts)
        scr = np.array([P2(x, y, ZF - 0.03) for x, y in pts])
        fill_line(Iv, scr, 1.6, C("#4A3A2A"), 0.9, taper=0.3)
        blobs = []
        for i, (x, y) in enumerate(scr):
            s = EF / ZF * r.uniform(0.028, 0.05) * (1.0 - 0.35 * i / max(1, n))
            blobs.append([x + r.normal(0, s * 0.8), y + r.normal(0, s * 0.5), s, r.uniform(0, s * 0.6)])
            if r.uniform() < 0.6:
                blobs.append([x + r.normal(0, s * 1.4), y + r.normal(0, s * 0.8), s * 0.8, r.uniform(0, s * 0.4)])
        _foliage(Iv, blobs, pal, (seed, v), light, edge=1.6)
    # a mat along the top of the fence
    blobs = []
    for i in range(60):
        X = r.uniform(-2.5, FEN_X1 - 0.05)
        p = P2(X, FEN_H + 0.05 + r.uniform(-0.03, 0.06), ZF - 0.02)
        s = EF / ZF * r.uniform(0.03, 0.06)
        blobs.append([p[0], p[1], s, r.uniform(0, s)])
    _foliage(Iv, blobs, pal, (seed, "top"), light, edge=1.8)
    return Iv


# ------------------------------------------------------------- per-light pieces

E_SKY = {
    "dusk": dict(stops=[(0, "#A97FA6"), (260, "#E28A84"), (470, "#F2A673"), (600, "#F6B870")], glow=(-300, 520, "#FFD9A0", 0.55)),
    "noon": dict(stops=[(0, "#4C9DDD"), (330, "#86C3EC"), (600, "#C4E5F4")], glow=None),
    "sunset": dict(stops=[(0, "#7C5C92"), (250, "#D2735F"), (470, "#EE8F4C"), (600, "#F7A955")], glow=(-200, 560, "#FFC27A", 0.6)),
}


def e_paint_sky(version):
    cfg = E_SKY[version]
    yy = np.arange(EH, dtype=F32)
    ys = np.array([s[0] for s in cfg["stops"]], F32)
    cols = np.array([C(s[1]) for s in cfg["stops"]], F32)
    col = np.stack([np.interp(yy, ys, cols[:, k]) for k in range(3)], 1)
    sky = np.broadcast_to(col[:, None, :], (EH, EW, 3)).copy()
    if cfg["glow"] is not None:
        gx, gy, gc, ga = cfg["glow"]
        Y, X = np.mgrid[0:EH, 0:EW].astype(F32)
        d = np.hypot((X - gx) / 900.0, (Y - gy) / 520.0)
        sky = paint.mix(sky, C(gc), np.clip(1 - d, 0, 1) ** 1.6 * ga)
    r = core.rng("esky", version)
    if version == "noon":
        pal = [C("#A9B8D8"), C("#C9D3E6"), C("#F3F5F8"), C("#FFFFFF")]
        for i, (cx, cy, rx, ry) in enumerate(((420, 170, 330, 150), (640, 120, 190, 110), (250, 260, 260, 90))):
            rgb, m, _, bb = paint.cloud_mass(cx, cy, rx, ry, ("ec", version, i), pal, light=(0.6, -0.7, 0.4), lumps=0.6)
            _put_local(sky, rgb, m, bb)
    else:
        if version == "dusk":
            pal = [C("#8E6E9A"), C("#C98A98"), C("#F2B48E"), C("#FFDDB0")]
        else:
            pal = [C("#6A4A78"), C("#A35A6A"), C("#E88A5C"), C("#FFC07A")]
        for i, (cx, cy, rx, ry) in enumerate(((560, 170, 460, 46), (260, 330, 360, 34), (800, 400, 260, 26))):
            rgb, m, _, bb = paint.cloud_mass(cx, cy, rx, ry, ("ec", version, i), pal, light=(-0.7, 0.6, 0.35), lumps=0.28, flat=0.55)
            m = cv2.GaussianBlur(m, (0, 0), 1.2)
            _put_local(sky, rgb, m * 0.9, bb)
    strokes(sky, np.ones((EH, EW), F32), 31, 70, 18, 0.0, density=0.5, val=0.012, temp=0.006, op=(0.25, 0.45), bbox=(0, 0, 1100, 700))
    return sky


def _put_local(img, rgb, m, bb):
    x0, y0, x1, y1 = bb
    H, W = img.shape[:2]
    cx0, cy0, cx1, cy1 = max(0, x0), max(0, y0), min(W, x1), min(H, y1)
    if cx1 <= cx0 or cy1 <= cy0:
        return
    sub = img[cy0:cy1, cx0:cx1]
    mm = m[cy0 - y0:cy1 - y0, cx0 - x0:cx1 - x0][..., None]
    sub += (rgb[cy0 - y0:cy1 - y0, cx0 - x0:cx1 - x0] - sub) * mm


def e_paint_far(version, lt):
    Fr = Layer((EH, EW))
    light = light_img_dir(lt)
    if version == "noon":
        tree_pal = [C("#24452E"), C("#3B6B3C"), C("#5C9246"), C("#8DBE5E")]
        pole_c, wire_c = C("#8F949A"), C("#3A3F48")
    elif version == "dusk":
        tree_pal = [C("#2A2838"), C("#343646"), C("#454C4A"), C("#C9925E")]
        pole_c, wire_c = C("#6E6680"), C("#3A3046")
    else:
        tree_pal = [C("#2A2630"), C("#34383A"), C("#4E5A3E"), C("#D98A4A")]
        pole_c, wire_c = C("#7A5E6A"), C("#3A2A36")
    # utility pole far behind the fence + transformer + wires
    zp, xp = 12.0, -3.4
    px_ = P2(xp, 0, zp)[0]
    wpx = 0.22 * EF / zp
    fill(Fr, np.array([[px_ - wpx / 2, -10], [px_ + wpx / 2, -10], [px_ + wpx * 0.56, 900], [px_ - wpx * 0.56, 900]]), pole_c)
    fill(Fr, np.array([[px_ - wpx / 2, -10], [px_ - wpx * 0.2, -10], [px_ - wpx * 0.25, 900], [px_ - wpx * 0.56, 900]]), pole_c * 0.8)
    for k in range(18):
        yb = 80 + k * 26
        fill(Fr, np.array([[px_ - wpx * 0.5 - 6, yb], [px_ - wpx * 0.5, yb], [px_ - wpx * 0.5, yb + 3], [px_ - wpx * 0.5 - 6, yb + 3]]) + [[(k % 2) * (wpx + 6), 0]], pole_c * 0.6)
    fill(Fr, np.array([[px_ + wpx * 0.12, -10], [px_ + wpx * 0.28, -10], [px_ + wpx * 0.3, 900], [px_ + wpx * 0.13, 900]]), np.clip(pole_c * 1.12, 0, 1), opacity=0.6)
    tb = P2(xp + 0.2, 5.8, zp)
    fill(Fr, np.array([tb + [-4, -60], tb + [44, -60], tb + [44, 30], tb + [-4, 30]]), pole_c * 0.92)
    fill(Fr, np.array([tb + [-14, -66], tb + [54, -66], tb + [54, -58], tb + [-14, -58]]), pole_c * 0.7)
    arm = P2(xp, 7.2, zp)
    fill(Fr, np.array([arm + [-120, 0], arm + [120, 0], arm + [120, 7], arm + [-120, 7]]), pole_c * 0.75)
    for k, (yy0, sag) in enumerate(((arm[1] + 4, 60), (arm[1] + 4, 75), (tb[1] - 40, 45))):
        xs = np.linspace(-200, px_, 30)
        t = (xs - (-200)) / (px_ + 200)
        ys = yy0 + 70 * (1 - t) - sag * np.sin(np.pi * t) * 0.6 + k * 6
        fill_line(Fr, np.stack([xs, ys], 1), 1.6, wire_c, 0.95)
        xs = np.linspace(px_, 1200, 40)
        t = (xs - px_) / (1200 - px_)
        ys = yy0 - 120 * t + sag * np.sin(np.pi * t) + k * 5
        fill_line(Fr, np.stack([xs, ys], 1), 1.5, wire_c, 0.95)
    # distant sea + far headland seen over the side garden (the town drops away downhill)
    sea_c = {"dusk": "#C98E8A", "noon": "#3F86C4", "sunset": "#C77A5A"}[version]
    hill_c = {"dusk": "#9C7A92", "noon": "#8FAFC8", "sunset": "#8E6070"}[version]
    fill(Fr, np.array([[0, ECY - 26], [1100, ECY - 26], [1100, ECY + 30], [0, ECY + 30]]), C(sea_c))
    fill(Fr, np.array([[0, ECY - 10], [1100, ECY - 10], [1100, ECY - 7], [0, ECY - 7]]), C(sea_c) * 1.12, opacity=0.6)
    hx = np.linspace(-20, 1120, 30)
    hy = ECY - 26 - 22 * np.exp(-((hx - 700) / 260) ** 2) - 8 * np.sin(hx / 90)
    fill(Fr, np.vstack([np.stack([hx, hy], 1), [[1120, ECY - 24], [-20, ECY - 24]]]), C(hill_c))
    # hedge at the back of the side garden (Z=8), its top near the horizon
    hed = [C("#22302A"), C("#30443A"), C("#4A5E44"), C("#7E8A5A")] if version != "noon" else [C("#20402A"), C("#2F5A34"), C("#4C8040"), C("#7FAE58")]
    hb = []
    rh = core.rng("hedge")
    for i in range(46):
        X = rh.uniform(-3.4, -0.6)
        p = P2(X, rh.uniform(0.55, 0.85), 8.0)
        hb.append([p[0], p[1], rh.uniform(0.16, 0.26) * EF / 8.0, rh.uniform(0, 20)])
    hb = np.array(hb, F32)
    _foliage(Fr, hb, hed, ("hedge", version), light, edge=2.0)
    fill(Fr, np.array([P2(-3.6, 0.6, 8.0), P2(-0.5, 0.6, 8.0), P2(-0.5, 0.0, 8.0), P2(-3.6, 0.0, 8.0)]), hed[1])
    # persimmon tree behind the fence, partly out of frame left
    r = core.rng("ptree")
    base = P2(-3.9, 1.0, 7.0)
    tr = [base + [0, 120], base + [6, 0], base + [24, -120], base + [60, -210]]
    fill_line(Fr, np.array(tr), 22, tree_pal[1] * 0.8, 1.0, taper=0.3)
    for b in range(5):
        a = r.uniform(-2.4, -0.5)
        p0 = np.array(tr[r.integers(1, 4)])
        p1 = p0 + np.array([np.cos(a), np.sin(a)]) * r.uniform(80, 170)
        fill_line(Fr, np.array([p0, (p0 + p1) / 2 + r.normal(0, 8, 2), p1]), r.uniform(5, 9), tree_pal[1] * 0.8, 1.0, taper=0.5)
    blobs = []
    for (cx, cy, rx, ry, n) in ((150, 140, 230, 160, 34), (330, 220, 130, 100, 16), (40, 320, 140, 100, 14)):
        blobs.append(paint.crown_blobs(cx, cy, rx, ry, ("pc", cx), n=n, rmin=0.2, rmax=0.42, flat_bottom=0.3))
    _foliage(Fr, np.vstack(blobs), tree_pal, ("ptree", version), light, edge=2.2, stops=(0.22, 0.45, 0.72))
    # a few persimmons (late) for life - only small orange dots
    if version != "noon":
        for i in range(6):
            p = np.array([r.uniform(60, 380), r.uniform(120, 360)])
            th = np.linspace(0, 2 * np.pi, 14)
            fill(Fr, np.stack([p[0] + np.cos(th) * 7, p[1] + np.sin(th) * 6.5], 1), C("#D9773A") * (0.75 if version == "dusk" else 0.9))
    return Fr


def e_paint_plants(version, lt):
    Pl = Layer((EH, EW))
    light = light_img_dir(lt)
    dark = version != "noon"
    leaf = [C("#203A24"), C("#355E32"), C("#58893F"), C("#8DB65A")]
    if version == "dusk":
        leaf = [C("#1F2E2A"), C("#2E4636"), C("#4A6A42"), C("#C0A45E")]
    elif version == "sunset":
        leaf = [C("#2A2A26"), C("#3E4A30"), C("#6E7038"), C("#E0A050")]
    amb = lt["sky"] * 0.55 + lt["bounce"] * 0.45
    sunk = lt["sun"] * max(0.0, float(lt["L"][2])) * 0.8
    def litc(hexcol, side=1.0):
        a = C(hexcol)
        return np.clip(a * (amb + sunk * side), 0, 1)
    out_alpha = {}
    # --- geranium in a terracotta pot (under the window)
    X, Z = PLANT_SPOTS["geranium"]
    s = EF / Z
    p = P2(X, 0.0, Z)
    pw, ph = 0.21 * s, 0.17 * s
    fill(Pl, np.array([p + [-pw / 2, -ph], p + [pw / 2, -ph], p + [pw * 0.38, 0], p + [-pw * 0.38, 0]]), litc("#A8644A"))
    fill(Pl, np.array([p + [-pw * 0.55, -ph - 0.035 * s], p + [pw * 0.55, -ph - 0.035 * s], p + [pw * 0.52, -ph], p + [-pw * 0.52, -ph]]), litc("#C97A50"))
    fill(Pl, np.array([p + [-pw * 0.1, -ph], p + [pw * 0.5, -ph], p + [pw * 0.38, 0], p + [pw * 0.05, 0]]), litc("#8F4A30", 0.3), opacity=0.6)
    blobs = paint.crown_blobs(p[0], p[1] - ph - 0.09 * s, 0.17 * s, 0.10 * s, ("ger", 1), n=40, rmin=0.2, rmax=0.4, flat_bottom=0.4)
    _foliage(Pl, blobs, leaf, ("ger", version), light, edge=2.0)
    r = core.rng("gerflow")
    red = [C("#7A2028"), C("#B0323A"), C("#D9483E"), C("#F07A62")]
    if version == "dusk":
        red = [C("#5A2234"), C("#7E2C3C"), C("#A63A40"), C("#E07A5C")]
    for k in range(5):
        fx0 = p[0] + r.uniform(-0.16, 0.16) * s
        fy0 = p[1] - ph - r.uniform(0.17, 0.25) * s
        fill_line(Pl, np.array([[fx0, fy0], [fx0 + r.normal(0, 3), p[1] - ph - 0.12 * s]]), 2.2, leaf[1], 1.0)
        fb = paint.crown_blobs(fx0, fy0, 0.05 * s, 0.04 * s, ("gf", k), n=9, rmin=0.25, rmax=0.45, flat_bottom=0.1)
        _foliage(Pl, fb, red, ("gf", k, version), light, edge=1.0)
    out_alpha["geranium"] = Pl.a.copy()
    # --- pine bonsai on a low stand by the left door post
    X, Z = PLANT_SPOTS["bonsai"]
    s = EF / Z
    p = P2(X, 0.0, Z)
    # stand
    fill(Pl, np.array([p + [-0.20 * s, -0.16 * s], p + [0.20 * s, -0.16 * s], p + [0.20 * s, -0.13 * s], p + [-0.20 * s, -0.13 * s]]), litc("#6A4C36"))
    for lx in (-0.17, 0.14):
        fill(Pl, np.array([p + [lx * s, -0.13 * s], p + [(lx + 0.03) * s, -0.13 * s], p + [(lx + 0.03) * s, 0], p + [lx * s, 0]]), litc("#4E3828"))
    # pot (blue glaze, shallow rectangle)
    q0 = p + [0, -0.16 * s]
    fill(Pl, np.array([q0 + [-0.15 * s, -0.08 * s], q0 + [0.15 * s, -0.08 * s], q0 + [0.13 * s, 0], q0 + [-0.13 * s, 0]]), litc("#3F5E7A"))
    fill(Pl, np.array([q0 + [-0.16 * s, -0.095 * s], q0 + [0.16 * s, -0.095 * s], q0 + [0.155 * s, -0.08 * s], q0 + [-0.155 * s, -0.08 * s]]), litc("#5A7C96"))
    band_stroke(Pl, q0 + [-0.11 * s, -0.045 * s], q0 + [0.08 * s, -0.04 * s], 0.025 * s, litc("#6E90A8"), 0.5, "pot")
    # trunk + foliage pads
    t0 = q0 + [0, -0.09 * s]
    trunk = np.array([t0 + [0, 0], t0 + [-0.05 * s, -0.10 * s], t0 + [0.02 * s, -0.20 * s], t0 + [-0.04 * s, -0.30 * s], t0 + [0.03 * s, -0.38 * s]])
    fill_line(Pl, trunk, 0.035 * s, litc("#5A4436"), 1.0, taper=0.45)
    pine = [C("#14281E"), C("#21402C"), C("#3A603C"), C("#6A8A4E")]
    if version == "dusk":
        pine = [C("#18222A"), C("#22343A"), C("#355040"), C("#A88E58")]
    elif version == "sunset":
        pine = [C("#1E2024"), C("#2E3A2E"), C("#526038"), C("#D09048")]
    for k, (dx, dy, rx, ry) in enumerate(((-0.12, -0.12, 0.13, 0.055), (0.10, -0.22, 0.12, 0.05), (-0.07, -0.32, 0.11, 0.05), (0.04, -0.41, 0.085, 0.045))):
        c = t0 + [dx * s, dy * s]
        fill_line(Pl, np.array([trunk[min(4, k + 1)], c]), 0.012 * s, litc("#5A4436"), 1.0, taper=0.4)
        fb = paint.crown_blobs(c[0], c[1], rx * s, ry * s, ("pine", k), n=30, rmin=0.25, rmax=0.5, flat_bottom=0.5)
        _foliage(Pl, fb, pine, ("pine", k, version), light, edge=1.4)
    a_b = Pl.a.copy()
    out_alpha["bonsai"] = np.clip(a_b - out_alpha["geranium"], 0, 1)
    # --- morning glory (朝顔) in an andon trellis, right of the door; flowers closed (afternoon)
    X, Z = PLANT_SPOTS["asagao"]
    s = EF / Z
    p = P2(X, 0.0, Z)
    pw, ph = 0.22 * s, 0.18 * s
    fill(Pl, np.array([p + [-pw / 2, -ph], p + [pw / 2, -ph], p + [pw * 0.4, 0], p + [-pw * 0.4, 0]]), litc("#34405A"))
    fill(Pl, np.array([p + [-pw * 0.54, -ph - 0.03 * s], p + [pw * 0.54, -ph - 0.03 * s], p + [pw * 0.5, -ph], p + [-pw * 0.5, -ph]]), litc("#4C5A74"))
    top = p[1] - ph - 0.55 * s
    bamboo = litc("#C4B27A")
    for dx in (-0.08, -0.025, 0.03, 0.085):
        fill_line(Pl, np.array([[p[0] + dx * s, p[1] - ph], [p[0] + dx * s * 1.05, top]]), 2.4, bamboo, 1.0)
    for k, yy in enumerate((0.20, 0.38, 0.55)):
        cy = p[1] - ph - yy * s
        th = np.linspace(0, 2 * np.pi, 40)
        ring = np.stack([p[0] + np.cos(th) * 0.095 * s, cy + np.sin(th) * 0.02 * s], 1)
        fill_line(Pl, ring, 1.8, bamboo * 0.9, 0.95)
    r = core.rng("asagao")
    vine = []
    for i in range(70):
        t = i / 69.0
        a = t * 5.5 * np.pi
        vine.append([p[0] + np.cos(a) * 0.095 * s, p[1] - ph - (0.02 + 0.55 * t) * s + np.sin(a) * 0.02 * s])
    vine = np.array(vine)
    fill_line(Pl, vine, 1.4, leaf[1], 0.9)
    lpal = leaf
    for i in range(26):
        v = vine[r.integers(2, len(vine) - 1)]
        sz = r.uniform(0.028, 0.045) * s
        ang = r.uniform(-0.8, 0.8)
        th = np.linspace(0, 2 * np.pi, 20)
        heart = np.stack([np.sin(th) ** 3, -(0.8 * np.cos(th) - 0.3 * np.cos(2 * th) - 0.1 * np.cos(3 * th))], 1)
        R = np.array([[np.cos(ang), -np.sin(ang)], [np.sin(ang), np.cos(ang)]])
        q = v + (heart @ R.T) * sz
        tone = lpal[r.integers(1, 4)]
        fill(Pl, q, tone)
        fill_line(Pl, np.array([v, v + R @ np.array([0, -0.6]) * sz]), 1.0, tone * 0.7, 0.8)
    for i in range(4):
        v = vine[r.integers(10, len(vine) - 2)]
        q = np.array([v, v + [3, -12], v + [7, -14], v + [5, 0]])
        fill(Pl, q, C("#6A4C9A") if version == "noon" else C("#5A3E78"))
    out_alpha["asagao"] = np.clip(Pl.a - a_b, 0, 1)
    if version == "sunset":          # the bonsai is not by the door that day (the robot walks in there)
        Pl.a = np.clip(Pl.a - out_alpha["bonsai"], 0, 1)
        out_alpha["bonsai"] = np.zeros_like(Pl.a)
    # contact shadows (AO) under pots, painted on the plants layer itself as soft dark ellipses
    return Pl, out_alpha


def e_paint_parcel(name, lt, hw=(EH, EW)):
    """A kraft box (brand colours) with tape, label and a 「置き配」 tag; perspective, lit by lt."""
    x0, y0, z0, x1, y1, z1 = PARCELS[name]
    Lr = Layer(hw)
    kraft = C("#C8894B")
    tape = C("#ECC896")
    amb = lt["sky"] * 0.55 + lt["bounce"] * 0.45
    def shade(col, n):
        ndl = max(0.0, float(-(np.asarray(n, F32) @ lt["L"])))
        up = n[1]
        a = lt["sky"] * (0.55 + 0.45 * up) + lt["bounce"] * (0.45 - 0.45 * up)
        return np.clip(np.asarray(col, F32) * (a + lt["sun"] * ndl), 0, 1)
    front = np.array([P2(x0, y1, z0), P2(x1, y1, z0), P2(x1, y0, z0), P2(x0, y0, z0)])
    topq = np.array([P2(x0, y1, z1), P2(x1, y1, z1), P2(x1, y1, z0), P2(x0, y1, z0)])
    side = np.array([P2(x0, y1, z1), P2(x0, y1, z0), P2(x0, y0, z0), P2(x0, y0, z1)])
    fill(Lr, side, shade(kraft * 0.96, (-1, 0, 0)))
    fill(Lr, front, shade(kraft, (0, 0, -1)))
    fill(Lr, topq, shade(kraft * 1.03, (0, 1, 0)))
    # flap seam on top (along x, middle of z) + tape along it and down the front
    zm = 0.5 * (z0 + z1)
    tw = 0.05
    fill(Lr, np.array([P2(x0, y1, zm + tw / 2), P2(x1, y1, zm + tw / 2), P2(x1, y1, zm - tw / 2), P2(x0, y1, zm - tw / 2)]), shade(tape, (0, 1, 0)))
    fill_line(Lr, np.array([P2(x0, y1, zm), P2(x1, y1, zm)]), 1.1, shade(kraft * 0.6, (0, 1, 0)), 0.8)
    xm = 0.5 * (x0 + x1)
    # tape over the front edge (H-seal look): a short strip down the front at the flap end
    fill(Lr, np.array([P2(x0, y1, z0), P2(x0 + 0.06, y1, z0), P2(x0 + 0.06, y1 - 0.07, z0), P2(x0, y1 - 0.07, z0)]), shade(tape, (0, 0, -1)), opacity=0.0)
    fill(Lr, np.array([P2(x0, y1, z0 + 0.0), P2(x1, y1, z0), P2(x1, y1 - 0.05, z0), P2(x0, y1 - 0.05, z0)]), shade(tape, (0, 0, -1)))
    # broad strokes (cardboard isn't flat-perfect)
    m = paint.poly_mask(hw, [front])
    band_stroke(Lr, P2(x0 + 0.05, y0 + 0.12, z0), P2(x1 - 0.07, y0 + 0.13, z0), 0.09 * EF / z0, shade(kraft * 1.06, (0, 0, -1)), 0.45, (name, "s1"))
    band_stroke(Lr, P2(x0 + 0.08, y0 + 0.05, z0), P2(x1 - 0.12, y0 + 0.06, z0), 0.04 * EF / z0, shade(kraft * 0.92, (0, 0, -1)), 0.4, (name, "s2"))
    # edge lines (crisp, a touch darker) so the box reads as cut cardboard
    for a, b in ((front[0], front[3]), (front[1], front[2]), (front[0], front[1])):
        fill_line(Lr, np.array([a, b]), 1.2, shade(kraft * 0.62, (0, 0, -1)), 0.7)
    # shipping label (white with a red line) on the top face, near the front-right
    lx0, lx1 = x1 - 0.17, x1 - 0.04
    lz0, lz1 = z0 + 0.03, z0 + 0.12
    lab = np.array([P2(lx0, y1 + 0.001, lz1), P2(lx1, y1 + 0.001, lz1), P2(lx1, y1 + 0.001, lz0), P2(lx0, y1 + 0.001, lz0)])
    fill(Lr, lab, shade(C("#F4F1EA"), (0, 1, 0)))
    fill(Lr, np.array([P2(lx0 + 0.01, y1 + 0.002, lz0 + 0.066), P2(lx1 - 0.01, y1 + 0.002, lz0 + 0.066), P2(lx1 - 0.01, y1 + 0.002, lz0 + 0.056), P2(lx0 + 0.01, y1 + 0.002, lz0 + 0.056)]), shade(C("#DC2626"), (0, 1, 0)))
    for k in range(3):
        zz = lz0 + 0.018 + k * 0.012
        fill_line(Lr, np.array([P2(lx0 + 0.015, y1 + 0.002, zz), P2(lx1 - 0.03, y1 + 0.002, zz)]), 1.0, shade(C("#8A857C"), (0, 1, 0)), 0.8)
    # 「置き配」 tag on the front face (a small white card, red border, dark text)
    tw_, th_ = 0.16, 0.075
    tx0 = xm - tw_ / 2 + (0.05 if name == "parcel_a" else -0.02)
    ty0 = y0 + (y1 - y0) * 0.38
    tag = np.ones((120, 252, 4), F32)
    tag[..., :3] = C("#FBF8F1")
    tag[:6, :, :3] = C("#DC2626"); tag[-6:, :, :3] = C("#DC2626"); tag[:, :6, :3] = C("#DC2626"); tag[:, -6:, :3] = C("#DC2626")
    tx = text_image("置き配", 76, C("#2A2522"), weight=800)
    hh, ww = tx.shape[:2]
    oy, ox = (120 - hh) // 2, (252 - ww) // 2
    sub = tag[oy:oy + hh, ox:ox + ww]
    sub[..., :3] = sub[..., :3] * (1 - tx[..., 3:4]) + tx[..., :3] * tx[..., 3:4]
    quad = np.array([P2(tx0, ty0 + th_, z0 - 0.001), P2(tx0 + tw_, ty0 + th_, z0 - 0.001), P2(tx0 + tw_, ty0, z0 - 0.001), P2(tx0, ty0, z0 - 0.001)])
    tagw = warp_rgba_to_quad(tag, quad, hw)
    tagw[..., :3] = np.clip(tagw[..., :3] * (amb + lt["sun"] * max(0.0, float(lt["L"][2])))[None, None, :], 0, 1)
    k = tagw[..., 3]
    ys, xs = np.nonzero(k > 0.003)
    bb = (xs.min(), ys.min(), xs.max() + 1, ys.max() + 1)
    Lr.put(k[bb[1]:bb[3], bb[0]:bb[2]], bb, tagw[bb[1]:bb[3], bb[0]:bb[2], :3])
    return Lr


def e_parcel_shadow(name, lt, hw=(EH, EW)):
    lt = dict(lt)
    x0, y0, z0, x1, y1, z1 = PARCELS[name]
    cast = e_shadow_boxes([(x0, y0, z0, x1, y1, z1)], lt["L"], ("y", y0), hw, exclude_self=True, blur=1.4)
    # contact: a soft dark band hugging the base (front edge + left side)
    con = np.zeros(hw, F32)
    q = np.array([P2(x0 - 0.02, y0, z0 - 0.025), P2(x1 + 0.02, y0, z0 - 0.025), P2(x1 + 0.01, y0, z1), P2(x0 - 0.03, y0, z1)])
    con = np.maximum(con, paint.poly_mask(hw, [q]))
    con = cv2.GaussianBlur(con, (0, 0), 3.0)
    return np.clip(np.maximum(cast * 0.85, con * 0.9), 0, 1).astype(F32)


def e_glass(img, glass_masks, win_mask, version, lt, seed="glass", vis=None):
    """Patterned frosted glass (型板ガラス): dull interior + sky reflection + broad sheen strokes.
    vis (sunset only): sun visibility per canvas pixel -> lit panes glow warm, shaded ones go violet."""
    if version == "sunset" and vis is not None:
        tmp_l, tmp_s = img.copy(), img.copy()
        allm = _glass_paint(tmp_l, glass_masks, win_mask, version, seed, (C("#E39A6E"), C("#FFD6A8"), C("#FFF3DC")), 0.34)
        _glass_paint(tmp_s, glass_masks, win_mask, version, seed, (C("#4A4466"), C("#8A84B2"), C("#B2ACD6")), 0.16)
        v = np.clip(vis, 0, 1)[..., None]
        m = allm[..., None]
        img[...] = img * (1 - m) + (tmp_l * v + tmp_s * (1 - v)) * m
        return allm
    r = core.rng(seed, version)
    if version == "dusk":
        base, refl, sheen = C("#5E5670"), C("#B79AB0"), C("#E9B9A4")
    elif version == "noon":
        base, refl, sheen = C("#5F6878"), C("#B9D2E6"), C("#F4F8FB")
    else:
        base, refl, sheen = C("#6A4E58"), C("#F0A870"), C("#FFD7A0")
    allm = np.zeros(img.shape[:2], F32)
    for (m, bb) in glass_masks:
        allm[bb[1]:bb[3], bb[0]:bb[2]] = np.maximum(allm[bb[1]:bb[3], bb[0]:bb[2]], m)
    allm = np.maximum(allm, win_mask * 0.0)
    ys, xs = np.nonzero(allm > 0.01)
    x0, y0, x1, y1 = xs.min(), ys.min(), xs.max() + 1, ys.max() + 1
    hw = (y1 - y0, x1 - x0)
    pat = paint.frosted_glass_tex(hw, seed, cell=15.0)
    pat = cv2.GaussianBlur(pat, (0, 0), 1.6)
    yy, xx = np.mgrid[y0:y1, x0:x1].astype(F32)
    t = np.clip((yy - y0) / (y1 - y0), 0, 1)
    col = paint.mix(np.broadcast_to(refl, hw + (3,)).copy(), base, t[..., None] ** 0.7 * 0.85)
    if version == "noon":
        # hisashi shadow covers the upper glass: keep it deep and cool there
        col = paint.mix(col, C("#56607A"), np.clip(1.0 - (yy - y0) / (0.55 * (y1 - y0)), 0, 1) * 0.55)
    col = col * (1 + pat[..., None] * (0.022 if version != "sunset" else 0.035))
    sub = Layer(hw)
    sub.rgb[:] = col
    sub.a[:] = 1.0
    # 2-3 broad diagonal sheen strokes
    for k in range(3 if version == "sunset" else 2):
        cxk = r.uniform(0.1, 0.9) * (x1 - x0)
        band_stroke(sub, (cxk - 160, (y1 - y0) * 0.98), (cxk + 260, (y1 - y0) * 0.02), r.uniform(90, 160), sheen,
                    0.13 if version != "sunset" else 0.30, (seed, version, k), bend=0.12)
    m = allm[y0:y1, x0:x1][..., None]
    img[y0:y1, x0:x1] = img[y0:y1, x0:x1] * (1 - m) + sub.rgb * m
    return allm


def _glass_paint(img, glass_masks, win_mask, version, seed, cols, sheen_op):
    """One look of the sunset glass (base, reflection, sheen) painted into img; returns the mask."""
    r = core.rng(seed, version)
    base, refl, sheen = cols
    allm = np.zeros(img.shape[:2], F32)
    for (m, bb) in glass_masks:
        allm[bb[1]:bb[3], bb[0]:bb[2]] = np.maximum(allm[bb[1]:bb[3], bb[0]:bb[2]], m)
    ys, xs = np.nonzero(allm > 0.01)
    x0, y0, x1, y1 = xs.min(), ys.min(), xs.max() + 1, ys.max() + 1
    hw = (y1 - y0, x1 - x0)
    pat = cv2.GaussianBlur(paint.frosted_glass_tex(hw, seed, cell=15.0), (0, 0), 1.6)
    yy = np.mgrid[y0:y1, x0:x1][0].astype(F32)
    t = np.clip((yy - y0) / (y1 - y0), 0, 1)
    col = paint.mix(np.broadcast_to(refl, hw + (3,)).copy(), base, t[..., None] ** 0.7 * 0.85)
    col = col * (1 + pat[..., None] * 0.035)
    sub = Layer(hw)
    sub.rgb[:] = col
    sub.a[:] = 1.0
    for k in range(3):
        cxk = r.uniform(0.1, 0.9) * (x1 - x0)
        band_stroke(sub, (cxk - 160, (y1 - y0) * 0.98), (cxk + 260, (y1 - y0) * 0.02), r.uniform(90, 160), sheen,
                    sheen_op, (seed, version, k), bend=0.12)
    m = allm[y0:y1, x0:x1][..., None]
    img[y0:y1, x0:x1] = img[y0:y1, x0:x1] * (1 - m) + sub.rgb * m
    return allm


_E_CACHE = {}


def e_geometry():
    if "geo" not in _E_CACHE:
        house, win_m, glass_masks, battens = e_paint_house()
        ground = e_paint_ground()
        fence = e_paint_fence()
        _E_CACHE["geo"] = (house, win_m, glass_masks, battens, ground, fence)
    return _E_CACHE["geo"]


def build_entrance(version, L=None):
    """Returns (layers dict, layout dict) for 'dusk' | 'noon' | 'sunset'.  L overrides the sun
    direction (S07c time-lapse states)."""
    lt = dict(E_LIGHTS[version])
    if L is not None:
        lt["L"] = nrm(L)
    L = lt["L"]
    house, win_m, glass_masks, battens, ground, fence = e_geometry()
    plants, palpha = e_paint_plants(version, lt)
    sunset = version == "sunset"
    if sunset:
        amb_v = lt["sky"] * 0.55 + lt["bounce"] * 0.45
        ratio = amb_v / (amb_v + lt["sun"] * max(0.0, float(L[2])) * 0.8)
        for nm, (X, Z) in PLANT_SPOTS.items():
            if nm not in palpha or float(palpha[nm].max()) <= 0:
                continue
            sv = sunset_vis(*plane_points("z", Z), lt)
            reg = np.clip(palpha[nm] * 4.0, 0, 1)[..., None]
            f = sv[..., None] + (1 - sv[..., None]) * ratio[None, None, :]
            plants.rgb = plants.rgb * (1 - reg + reg * f)
            plants.rgb = plants.rgb * (1 - reg) + sunset_shade_grade(plants.rgb, sv) * reg
    # --- shadows on the wall plane
    casters = e_house_casters() + [(bx, WALL_Y0 + 0.03, ZW - 0.012, bx + 0.028, 2.62, ZW) for bx in battens]
    rows = np.arange(WALL_Y0 + 0.03, 2.62, 0.19)
    casters += [(XH0, y, ZW - 0.012, 3.4, y + 0.008, ZW) for y in rows]
    sh_wall = e_shadow_boxes(casters, L, ("z", ZW))
    for nm, (X, Z) in PLANT_SPOTS.items():
        sh_wall = np.maximum(sh_wall, cv2.GaussianBlur(e_billboard_shadow(palpha[nm], Z, L, ("z", ZW)), (0, 0), 1.5))
    vis_wall = 1.0 - np.clip(sh_wall, 0, 1)
    if sunset:
        vis_wall = vis_wall * sunset_vis(*plane_points("z", ZW), lt)
    house_lit = relight(house, lt, vis_wall)
    if sunset:
        house_lit = sunset_shade_grade(house_lit, vis_wall)
    e_glass(house_lit, glass_masks, win_m, version, lt, vis=vis_wall if sunset else None)
    # window glass: dark interior with faint reflection
    wcol = {"dusk": C("#4A4458"), "noon": C("#4C5262"), "sunset": C("#7A5A58")}[version]
    house_lit = house_lit * (1 - win_m[..., None] * 0.0)
    gm = win_m * (house.rgb[..., 2] > 0.4)  # glass pixels (the lattice bars are darker albedo)
    if sunset:
        wv = np.clip(vis_wall, 0, 1)[..., None]
        wcol = C("#A8705E") * wv + C("#463F5E") * (1 - wv)
    house_lit = paint.mix(house_lit, wcol, gm[..., None] * 0.75)
    # --- ground
    gboxes = [STEP, (MB["x0"], MB["y0"], ZW - MB["d"], MB["x1"], MB["y1"], ZW),
              (HIS["x0"], HIS["y0"], ZW - HIS["d"], HIS["x1"], HIS["y1"], ZW)]
    if L[2] < 0:   # backlit: the house, the fence and the neighbour's house shade the street
        gboxes += [(XH0, 0.0, ZW, 9.0, 3.3, 14.0), (-9.0, 0.0, ZF, FEN_X1, FEN_H + 0.04, ZF + 0.12)]
    sh_g = e_shadow_boxes(gboxes, L, ("y", 0.0))
    for nm, (X, Z) in PLANT_SPOTS.items():
        sh_g = np.maximum(sh_g, cv2.GaussianBlur(e_billboard_shadow(palpha[nm], Z, L, ("y", 0.0)), (0, 0), 1.5))
    if version == "noon":
        for nm in PARCELS:
            pass  # parcel shadows are separate masks (the parcels are animated in)
    vis_g = 1.0 - np.clip(sh_g, 0, 1)
    if sunset:
        vis_g = vis_g * sunset_vis(*plane_points("y", 0.0), lt)
    # contact AO at the wall base and around the step stone
    ground_lit = relight(ground, lt, vis_g)
    if sunset:
        ground_lit = sunset_shade_grade(ground_lit, vis_g)
    gy_w = ground_y(ZW)
    yy = np.arange(EH, dtype=F32)[:, None]
    ao = 1.0 - 0.28 * np.exp(-np.maximum(yy - gy_w, 0) / 10.0) * (yy > gy_w - 2)
    ground_lit *= ao[..., None]
    # pot contact shadows
    for nm, (X, Z) in PLANT_SPOTS.items():
        p = P2(X, 0, Z)
        s = EF / Z
        q = np.array([p + [-0.17 * s, -3], p + [0.17 * s, -3], p + [0.2 * s, 0.03 * s], p + [-0.2 * s, 0.03 * s]])
        m = cv2.GaussianBlur(paint.poly_mask((EH, EW), [q]), (0, 0), 4)
        ground_lit = paint.mix(ground_lit, ground_lit * C(lt["shadow_tint"]) * 1.2, m[..., None] * 0.6)
    vis_f = sunset_vis(*plane_points("z", ZF), lt) if sunset else None
    fence_lit = relight(fence, lt, vis_f)
    ivy = e_paint_ivy(lt)
    if sunset:
        fence_lit = sunset_shade_grade(fence_lit, vis_f)
        amb_f = lt["sky"] * 0.55 + lt["bounce"] * 0.45
        rf = amb_f / (amb_f + lt["sun"] * max(0.0, float(L[2])) * 0.8)
        ivy.rgb = sunset_shade_grade(ivy.rgb * (vis_f[..., None] + (1 - vis_f[..., None]) * rf), vis_f)
    fence_rgba = core.over(np.concatenate([fence_lit, fence.a[..., None]], -1), ivy.rgba())
    sky = e_paint_sky(version)
    far = e_paint_far(version, lt)
    gy_f = ground_y(ZF)
    yyc = np.arange(EH, dtype=F32)[:, None]
    ga = ground.a * (1 - fence.a * (yyc < gy_f + 1)) * (1 - house.a * (yyc < ground_y(ZW) + 1))
    layers = {
        "sky": sky,
        "far": far.rgba(),
        "fence": fence_rgba,
        "house": np.concatenate([house_lit, house.a[..., None]], -1),
        "ground": np.concatenate([ground_lit, ga[..., None]], -1),
        "plants": plants.rgba(),
    }
    layers.update(e_mailbox_lid_overlays(lt, house_lit))
    # door: the front (left) panel separately + the interior behind it (S08a slides it open)
    Dp, dglass = _E_CACHE["door_panel"]
    zero = np.zeros((EH, EW), F32)
    panel_lit = relight(Dp, lt, vis_wall)
    if sunset:
        panel_lit = sunset_shade_grade(panel_lit, vis_wall)
    if dglass:
        e_glass(panel_lit, dglass, zero, version, lt, seed="glass_l", vis=vis_wall if sunset else None)
    layers["door_panel"] = np.concatenate([panel_lit, Dp.a[..., None]], -1)
    if sunset:
        # the panel slides while its light stays put: a fully lit and a fully shaded pass + the static
        # visibility on the door plane (composite: shift both, then lit * vis + shade * (1 - vis))
        one = np.ones((EH, EW), F32)
        p_l = relight(Dp, lt, one)
        p_s = sunset_shade_grade(relight(Dp, lt, zero), zero)
        if dglass:
            e_glass(p_l, dglass, zero, version, lt, seed="glass_l", vis=one)
            e_glass(p_s, dglass, zero, version, lt, seed="glass_l", vis=zero)
        layers["door_panel_lit"] = np.concatenate([p_l, Dp.a[..., None]], -1)
        layers["door_panel_shade"] = np.concatenate([p_s, Dp.a[..., None]], -1)
        layers["door_vis"] = np.clip(vis_wall, 0, 1).astype(F32)
    layers["interior"] = e_paint_interior(version, lt)
    # sun_frac: share of each BG pixel's light that comes from the sun -> robot cast shadow =
    # BG * (1 - shadow * sun_frac)   (only sunlit pixels darken, to the painter's shade colour)
    def _frac(layer, vis):
        n = layer.n
        up = n[..., 1:2]
        amb = (lt["sky"][None, None, :] * (0.55 + 0.45 * up) + lt["bounce"][None, None, :] * (0.45 - 0.45 * up)) * layer.ao[..., None]
        ndl = np.clip(-(n @ np.asarray(lt["L"], F32)), 0, 1) * vis
        sunc = lt["sun"][None, None, :] * ndl[..., None]
        return (sunc / np.maximum(amb + sunc, 1e-4)).astype(F32)
    fr_h = _frac(house, vis_wall) * house.a[..., None]
    if sunset:
        fr_h = np.maximum(fr_h, _frac(Dp, vis_wall) * Dp.a[..., None])
    fr_g = _frac(ground, vis_g) * ga[..., None]
    layers["sun_frac"] = np.clip(np.maximum(fr_h * (1 - ga[..., None]), fr_g), 0, 1)
    if version == "noon":
        for nm in PARCELS:
            layers[nm] = e_paint_parcel(nm, lt).rgba()
            layers[nm + "_shadow"] = e_parcel_shadow(nm, lt)
    return layers, e_layout(version)


def e_paint_interior(version, lt):
    """What is seen through the open door: the dim doma, the step and, at sunset, a warm patch of
    low sun spilling in.  Canvas RGBA limited to the door opening."""
    I = Layer((EH, EW))
    q = frect(DOOR[0], DOOR[1], DOOR[2], DOOR[3], ZW + 0.03)
    base = {"dusk": "#2A2434", "noon": "#2E2C38", "sunset": "#33283A"}[version]
    fill(I, q, C(base))
    x0, y0, x1, y1 = q[:, 0].min(), q[:, 1].min(), q[:, 0].max(), q[:, 1].max()
    # doma floor (lighter band at the bottom), the step edge and a faint far shoji glow
    zd = ZW + 1.4
    fill(I, np.array([P2(DOOR[0], 0.0, ZW + 0.04), P2(DOOR[2], 0.0, ZW + 0.04), P2(DOOR[2], 0.0, zd), P2(DOOR[0], 0.0, zd)]), C("#4A4048"))
    fill(I, np.array([P2(DOOR[0], 0.30, zd), P2(DOOR[2], 0.30, zd), P2(DOOR[2], 0.0, zd), P2(DOOR[0], 0.0, zd)]), C("#3A2C2A"))
    fill(I, np.array([P2(DOOR[0], 0.30, zd), P2(DOOR[2], 0.30, zd), P2(DOOR[2], 0.30, zd + 0.02), P2(DOOR[0], 0.30, zd + 0.02)]), C("#7A5A44"))
    fill(I, np.array([P2(1.0, 0.45, ZW + 3.2), P2(1.6, 0.45, ZW + 3.2), P2(1.6, 1.6, ZW + 3.2), P2(1.0, 1.6, ZW + 3.2)]), C("#6E5E5A"), opacity=0.6)
    if version == "sunset":
        L = lt["L"]
        pts = []
        for (X, Y) in ((DOOR[0], DOOR[3]), (DOOR[2], DOOR[3]), (DOOR[2], 0.0), (DOOR[0], 0.0)):
            t = -Y / L[1]
            pts.append((X + L[0] * t, 0.0, ZW + L[2] * t))
        patch = np.array([P2(*pp) for pp in pts])
        m = paint.poly_mask((EH, EW), [patch]) * paint.poly_mask((EH, EW), [q])
        m = m * sunset_vis(*plane_points("y", 0.0), lt)
        I.rgb = paint.mix(I.rgb, C("#E59A62"), (cv2.GaussianBlur(m, (0, 0), 2.0) * 0.85)[..., None])
    return I.rgba()


def e_mailbox_lid_overlays(lt, house_lit):
    """Drop-in RGBA overlays for the wide shot: the lid opened 35 and 70 degrees (with the dark
    opening it reveals).  Composite right after 'house'."""
    out = {}
    mx0, mx1, my0, my1, md = MB["x0"], MB["x1"], MB["y0"], MB["y1"], MB["d"]
    red = C("#C23B2F")
    amb = lt["sky"] * 0.55 + lt["bounce"] * 0.45
    yh, zh, D, T = my1 + 0.02, ZW, md + 0.01, 0.022
    for ang in (35, 70):
        Ly = Layer((EH, EW))
        # cover the closed lid: rim of the box + dark opening
        fill(Ly, np.array([P2(mx0 - 0.006, my1 + 0.021, ZW - md - 0.012), P2(mx1 + 0.006, my1 + 0.021, ZW - md - 0.012),
                           P2(mx1 + 0.006, my1 - 0.006, ZW - md - 0.012), P2(mx0 - 0.006, my1 - 0.006, ZW - md - 0.012)]), house_lit[0, 0] * 0 + np.clip(red * amb * 0.95, 0, 1))
        fill(Ly, np.array([P2(mx0 + 0.012, my1, ZW - md + 0.012), P2(mx1 - 0.012, my1, ZW - md + 0.012),
                           P2(mx1 - 0.012, my1, ZW - 0.012), P2(mx0 + 0.012, my1, ZW - 0.012)]), C("#1E1620"))
        a = math.radians(ang)
        fe = (yh + D * math.sin(a), zh - D * math.cos(a))
        under = np.array([P2(mx0 - 0.006, fe[0], fe[1]), P2(mx1 + 0.006, fe[0], fe[1]), P2(mx1 + 0.006, yh, zh), P2(mx0 - 0.006, yh, zh)])
        fill(Ly, under, np.clip(C("#8E3A30") * amb * 0.9, 0, 1))
        # front edge of the lid (thickness) above its underside
        en = (fe[0] + T * math.cos(a), fe[1] + T * math.sin(a))
        fill(Ly, np.array([P2(mx0 - 0.006, en[0], en[1]), P2(mx1 + 0.006, en[0], en[1]), P2(mx1 + 0.006, fe[0], fe[1]), P2(mx0 - 0.006, fe[0], fe[1])]),
             np.clip(red * (amb + lt["sun"] * max(0, float(lt["L"][2])) * 0.6), 0, 1))
        out[f"mailbox_lid_{ang:03d}"] = Ly.rgba()
    return out


def e_layout(version):
    lt = E_LIGHTS[version]
    cam = ecam()
    def g(X, Z):
        return [float(v) for v in P2(X, 0.0, Z)]
    walk = []
    for X, Z in ((-3.0, WALK_Z), (-1.0, WALK_Z), (-0.45, WALK_Z + 0.12), (STOP_XZ[0], STOP_XZ[1])):
        p = P2(X, 0.0, Z)
        walk.append(dict(x=float(p[0]), y_ground=float(p[1]), px_per_m=float(EF / Z), world=[X, 0.0, Z]))
    door_px = frect(DOOR[0], DOOR[1], DOOR[2], DOOR[3], ZW)
    mb = frect(MB["x0"], MB["y0"], MB["x1"], MB["y1"] + 0.02, ZW - MB["d"])
    lay = dict(
        canvas=[EW, EH], version=version, fx_preset=lt["preset"],
        note="CANVAS px. World metres: X right, Y up, Z away from camera; camera at (0,1.1,0) looking +Z, pinhole f/cx/cy. "
             "Robot is orthographic: use px_per_m of its spot (walk_path) and put its feet at y_ground.",
        camera=dict(pos=[0.0, ECAMY, 0.0], f=EF, cx=ECX, cy=ECY, yaw=0.0, pitch=0.0, horizon_y=ECY),
        crop_center=[(EW - 1920) // 2, (EH - 1080) // 2, 1920, 1080],
        layer_order=["sky", "far", "fence", "(interior)", "house", "(door_panel)", "(mailbox_lid_035|070)", "ground", "(parcel shadows: multiply)", "plants", "(parcels)", "(robot)"],
        door_note="'house' has a hole where the front (left) sliding panel is: always composite 'interior' under it and "
                  "'door_panel' over it (shift door_panel right by up to %.0f px = 0.80 m to open it)." % (0.80 * EF / ZW),
        sun_frac_note="robot cast shadow: bg *= 1 - shadow * sun_frac (RGB)",
        layer_depth_m=dict(sky=1e9, far=9.0, fence=ZF, house=ZW, ground="plane y=0", plants=4.22),
        wall_plane_z=ZW, lane_edge_z=ZF,
        ground_line=dict(y_at_wall=float(ground_y(ZW)), y_at_walk=float(ground_y(WALK_Z)), y_at_stop=float(ground_y(STOP_XZ[1])),
                         px_per_m_at_door=float(EF / STOP_XZ[1]), px_per_m_left_edge=float(EF / WALK_Z),
                         formula="y(Z) = cy + f*1.1/Z ; px_per_m(Z) = f/Z"),
        walk_path=walk,
        robot_stop=dict(x=float(P2(STOP_XZ[0], 0, STOP_XZ[1])[0]), y_ground=float(ground_y(STOP_XZ[1])), px_per_m=float(EF / STOP_XZ[1]),
                        world=[STOP_XZ[0], 0.0, STOP_XZ[1]], note="in front of the mailbox; robot height ~1.14 m -> ~%d px" % int(1.14 * EF / STOP_XZ[1])),
        door=dict(rect_px=[float(door_px[:, 0].min()), float(door_px[:, 1].min()), float(door_px[:, 0].max()), float(door_px[:, 1].max())],
                  world=dict(x0=DOOR[0], x1=DOOR[2], y0=DOOR[1], y1=DOOR[3], z=ZW), center_x=float(P2(0.5 * (DOOR[0] + DOOR[2]), 0, ZW)[0]),
                  threshold_y=float(P2(0, 0.06, ZW)[1]), panels="two sliding panels; right panel slides behind the left one (it sits 3 cm deeper)"),
        mailbox=dict(rect_px=[float(mb[:, 0].min()), float(mb[:, 1].min()), float(mb[:, 0].max()), float(mb[:, 1].max())],
                     world=MB, lid_hinge_world=dict(y=MB["y1"] + 0.02, z=ZW, x0=MB["x0"] - 0.006, x1=MB["x1"] + 0.006),
                     lid_hinge_px=[[float(v) for v in P2(MB["x0"], MB["y1"] + 0.02, ZW)], [float(v) for v in P2(MB["x1"], MB["y1"] + 0.02, ZW)]],
                     lid_overlays=["mailbox_lid_035", "mailbox_lid_070"],
                     note="lid flips up around the back-top edge; overlays replace the closed lid"),
        doorbell_px=[float(v) for v in P2(0.53, 1.205, ZW - 0.06)],
        nameplate_px=[float(v) for v in np.r_[P2(0.493, 1.64, ZW), P2(0.567, 1.38, ZW)]],
        step_stone=dict(box=list(STEP), top_y_px=float(P2(1.5, STEP[4], STEP[2])[1])),
        sun=dict(direction_travel_world=[float(v) for v in lt["L"]], color=[float(v) for v in lt["sun"]],
                 light_to_dir_image=list(light_img_dir(lt)), shadow_tint=lt["shadow_tint"],
                 ambient_sky=[float(v) for v in lt["sky"]], ambient_bounce=[float(v) for v in lt["bounce"]],
                 note="direction_travel = where light goes. Shadow of a point P on the ground: P + L*(P.y/-L.y)."),
        receivers=dict(ground="Y=0 for Z<%.2f" % ZW, wall="Z=%.2f" % ZW, step_stone=list(STEP)),
    )
    if version == "noon":
        lay["parcels"] = {}
        for nm, b in PARCELS.items():
            q = np.array([P2(*c) for c in box_corners(b)])
            lay["parcels"][nm] = dict(world_box=list(b), bbox_px=[float(q[:, 0].min()), float(q[:, 1].min()), float(q[:, 0].max()), float(q[:, 1].max())],
                                      base_center_px=[float(v) for v in P2(0.5 * (b[0] + b[3]), b[1], 0.5 * (b[2] + b[5]))])
        lay["parcels"]["order"] = "parcel_b is set down first (left), then parcel_a (right)."
    return lay


# ============================================================ MAILBOX close-up (S02b, dusk)

MW, MH = 2112, 1188
MBOX = dict(x0=0.0, x1=0.28, y0=0.66, y1=0.94, d=0.12, t=0.008)    # box local coords; wall plane z=0
MLID = dict(D=0.134, T=0.022, lip=0.03, over=0.007)
M_SHADE = np.array([0.60, 0.52, 0.80], F32)       # cool sky ambient (wall in the house's shadow)
M_SKYTOP = np.array([0.98, 0.76, 0.86], F32)      # up-facing: warm dusk sky
M_SIDE = np.array([0.84, 0.66, 0.80], F32)        # left-facing: toward the bright sky
M_BOUNCE = np.array([1.12, 0.86, 0.70], F32)      # warm bounce from the sunlit lane below/front


def mcam():
    pos = (-0.09, 1.16, -0.93)
    tgt = np.array([0.15, 0.86, -0.06])
    d = tgt - np.array(pos)
    yaw = math.degrees(math.atan2(d[0], d[2]))
    pitch = math.degrees(math.atan2(d[1], math.hypot(d[0], d[2])))
    return paint.Camera(pos, yaw, pitch, 1950.0, 1230.0, 610.0)


def _mproj(cam, pts):
    q, _ = cam.project(np.asarray(pts, np.float64))
    return q


def _mvisible(cam, quad3, normal):
    c = np.asarray(quad3, np.float64).mean(0)
    return float(np.dot(np.asarray(normal, np.float64), cam.pos - c)) > 0


def m_wall_texture(tpm=2000):
    """Frontal texture of the wall (x -0.7..1.1 m, y 0.3..1.45 m), boards + battens, shaded."""
    X0, X1, Y0, Y1 = -0.7, 1.1, 0.30, 1.45
    w, h = int((X1 - X0) * tpm), int((Y1 - Y0) * tpm)
    T = Layer((h, w))
    r = core.rng("mwall")
    base = C("#5A4334")
    def tq(x0, y0, x1, y1):
        return np.array([[(x0 - X0) * tpm, (Y1 - y1) * tpm], [(x1 - X0) * tpm, (Y1 - y1) * tpm],
                         [(x1 - X0) * tpm, (Y1 - y0) * tpm], [(x0 - X0) * tpm, (Y1 - y0) * tpm]])
    y = 0.43 - 0.19 * 2
    i = 0
    while y < Y1:
        ya, yb = y, y + 0.19
        x = X0 - r.uniform(0, 1.0)
        while x < X1:
            seg = r.uniform(1.4, 2.6)
            tint = base * (1 + r.normal(0, 0.04))
            fill(T, tq(max(X0, x), ya, min(X1, x + seg), yb), tint)
            for k in range(3):
                u0 = r.uniform(0, 0.5); u1 = u0 + r.uniform(0.3, 0.5)
                yo = r.uniform(0.3, 0.7)
                p0 = np.array([(x + seg * u0 - X0) * tpm, (Y1 - (ya + 0.19 * yo)) * tpm])
                p1 = np.array([(x + seg * min(u1, 1) - X0) * tpm, (Y1 - (ya + 0.19 * yo)) * tpm + r.normal(0, 3)])
                band_stroke(T, p0, p1, 0.19 * tpm * r.uniform(0.3, 0.5), tint * (1 + r.choice([-1, 1]) * r.uniform(0.04, 0.08)), r.uniform(0.35, 0.55), ("mw", i, x, k))
            for kk in range(r.integers(0, 2)):
                kx = x + seg * r.uniform(0.1, 0.9); ky = ya + 0.19 * r.uniform(0.3, 0.7)
                c0 = np.array([(kx - X0) * tpm, (Y1 - ky) * tpm])
                th = np.linspace(0, 2 * np.pi, 16)
                fill(T, np.stack([c0[0] + np.cos(th) * 0.012 * tpm, c0[1] + np.sin(th) * 0.006 * tpm], 1), tint * 0.62, opacity=0.8)
                fill_line(T, np.array([c0 - [0.05 * tpm, 0.004 * tpm], c0 - [0.012 * tpm, 0], c0 + [0.012 * tpm, 0], c0 + [0.06 * tpm, 0.003 * tpm]]), 1.6, tint * 0.7, 0.5)
            for k in range(r.integers(3, 6)):
                u0 = r.uniform(0, 0.8)
                yy = ya + 0.19 * r.uniform(0.15, 0.85)
                pts = np.array([[(x + seg * u0 - X0) * tpm, (Y1 - yy) * tpm], [(x + seg * min(1, u0 + r.uniform(0.1, 0.25)) - X0) * tpm, (Y1 - yy) * tpm + r.normal(0, 4)]])
                fill_line(T, paint.wobble(pts, 1.2, 40, ("mg", i, k, x)), r.uniform(1.4, 2.2), tint * 0.76, 0.5, taper=0.6)
            if x + seg < X1:
                fill(T, tq(x + seg - 0.003, ya, x + seg + 0.003, yb), tint * 0.5)
            x += seg
        fill(T, tq(X0, ya, X1, ya + 0.007), base * 0.40)
        fill(T, tq(X0, ya + 0.007, X1, ya + 0.013), base * 1.18, opacity=0.5)
        y += 0.19
        i += 1
    for bx in (-0.33, 0.58):
        fill(T, tq(bx, Y0, bx + 0.028, Y1), C("#4E3A2D"))
        fill(T, tq(bx + 0.005, Y0, bx + 0.011, Y1), C("#6B5444"), opacity=0.5)
        fill(T, tq(bx + 0.028, Y0, bx + 0.034, Y1), C("#2E221C"), opacity=0.55)
    return T, (X0, X1, Y0, Y1, tpm)


def m_box_faces(cam):
    """3-D faces of the box (exterior + interior), each (name, quad3d, normal)."""
    x0, x1, y0, y1, d, t = MBOX["x0"], MBOX["x1"], MBOX["y0"], MBOX["y1"], MBOX["d"], MBOX["t"]
    zf = -d
    F = {}
    F["front"] = ([(x0, y1, zf), (x1, y1, zf), (x1, y0, zf), (x0, y0, zf)], (0, 0, -1))
    F["left"] = ([(x0, y1, 0.0), (x0, y1, zf), (x0, y0, zf), (x0, y0, 0.0)], (-1, 0, 0))
    F["rim_front"] = ([(x0, y1, zf + t), (x1, y1, zf + t), (x1, y1, zf), (x0, y1, zf)], (0, 1, 0))
    F["rim_left"] = ([(x0, y1, 0.0), (x0 + t, y1, 0.0), (x0 + t, y1, zf), (x0, y1, zf)], (0, 1, 0))
    F["rim_right"] = ([(x1 - t, y1, 0.0), (x1, y1, 0.0), (x1, y1, zf), (x1 - t, y1, zf)], (0, 1, 0))
    F["rim_back"] = ([(x0, y1, 0.0), (x1, y1, 0.0), (x1, y1, -t), (x0, y1, -t)], (0, 1, 0))
    F["opening"] = ([(x0 + t, y1, -t), (x1 - t, y1, -t), (x1 - t, y1, zf + t), (x0 + t, y1, zf + t)], (0, 1, 0))
    F["in_back"] = ([(x0 + t, y1, -t), (x1 - t, y1, -t), (x1 - t, y0 + t, -t), (x0 + t, y0 + t, -t)], (0, 0, -1))
    F["in_right"] = ([(x1 - t, y1, -t), (x1 - t, y1, zf + t), (x1 - t, y0 + t, zf + t), (x1 - t, y0 + t, -t)], (-1, 0, 0))
    return F


def m_paint_box(cam, hw=(MH, MW)):
    F = m_box_faces(cam)
    red = C("#C23B2F")
    back = Layer(hw)
    front = Layer(hw)
    # interior seen through the opening (dark, a little sky light on the top of the back wall)
    op = _mproj(cam, F["opening"][0])
    m_op, bb_op = paint.poly_mask_local([op], 2, hw)
    back.put(m_op, bb_op, C("#1C1520"))
    ib = _mproj(cam, F["in_back"][0])
    yy = np.mgrid[bb_op[1]:bb_op[3], bb_op[0]:bb_op[2]][0].astype(F32)
    t = np.clip((yy - op[:, 1].min()) / max(1.0, op[:, 1].max() - op[:, 1].min()), 0, 1)
    grad = paint.mix(np.broadcast_to(C("#5A3438") * 0.9, t.shape + (3,)).copy(), C("#170F16"), t[..., None] ** 0.6)
    back.put(m_op, bb_op, grad, opacity=0.9)
    ir = _mproj(cam, F["in_right"][0])
    m_ir, bb_ir = paint.poly_mask_local([ir], 2, hw)
    if m_ir is not None:
        m_ir = m_ir * m_op[max(0, bb_ir[1] - bb_op[1]):, :][:0].sum() if False else m_ir
    # inside of the right wall (a sliver, a bit lighter red-brown)
    q = np.array([op[1], op[2], op[2] + [0, 60], op[1] + [0, 60]])
    m_q, bb_q = paint.poly_mask_local([q], 2, hw)
    if m_q is not None:
        clipm = paint.poly_mask(hw, [op])[bb_q[1]:bb_q[3], bb_q[0]:bb_q[2]]
        back.put(m_q * clipm, bb_q, C("#3A2026"), opacity=0.9)
    # back rim (behind the slip)
    fill(back, _mproj(cam, F["rim_back"][0]), np.clip(red * M_SKYTOP, 0, 1))
    # exterior faces (in front of the slip)
    fq = _mproj(cam, F["front"][0])
    m_f, bb_f = paint.poly_mask_local([fq], 2, hw)
    yy, xx = np.mgrid[bb_f[1]:bb_f[3], bb_f[0]:bb_f[2]].astype(F32)
    tb = np.clip((yy - fq[:, 1].min()) / (fq[:, 1].max() - fq[:, 1].min()), 0, 1)
    light = M_SHADE[None, None, :] + (M_BOUNCE - M_SHADE)[None, None, :] * (tb[..., None] ** 2.2) * 0.30
    front.put(m_f, bb_f, np.clip(red * 0.92 * light, 0, 1))
    strokes(front.rgb, front.a, 51, 46, 16, 0.25, density=0.9, val=0.05, temp=0.012, op=(0.35, 0.6), bbox=bb_f, sat=0.05)
    lq = _mproj(cam, F["left"][0])
    fill(front, lq, np.clip(red * M_SIDE, 0, 1))
    for k in ("rim_front", "rim_left", "rim_right"):
        fill(front, _mproj(cam, F[k][0]), np.clip(red * M_SKYTOP * 1.05, 0, 1))
    # crisp edge accents: lit top-left edge, dark bottom edge
    rim_c = C("#FFB98A")
    fill_line(front, np.array([lq[0], lq[1]]), 2.2, np.clip(red * M_SKYTOP * 1.15, 0, 1), 0.9)
    fill_line(front, np.array([fq[0], fq[1]]), 2.0, np.clip(red * M_SKYTOP * 1.12, 0, 1), 0.8)
    # warm dusk rim along the left edges (the open, bright side of the street)
    fill_line(front, paint.wobble(np.array([lq[0], lq[3]]), 0.5, 40, "rimL"), 4.0, rim_c, 0.85, taper=0.25)
    fill_line(front, paint.wobble(np.array([fq[0], fq[3]]), 0.5, 40, "rimF"), 2.6, np.clip(rim_c * 0.95, 0, 1), 0.55, taper=0.35)
    fill_line(front, np.array([fq[3], fq[2]]), 2.4, np.clip(red * 0.35, 0, 1), 0.9)
    # broad strokes on the front (enamel paint, not flat vector)
    band_stroke(front, fq[0] * 0.9 + fq[3] * 0.1 + [20, 14], fq[1] * 0.9 + fq[2] * 0.1 + [-20, 14], 40, np.clip(red * M_SHADE * 0.72, 0, 1), 0.55, "mbf0")
    band_stroke(front, fq[0] * 0.75 + fq[2] * 0.25 + [0, 30], fq[1] * 0.7 + fq[3] * 0.3 + [0, 20], 70, np.clip(red * M_SHADE * 1.08, 0, 1), 0.4, "mbf1")
    band_stroke(front, fq[3] * 0.8 + fq[1] * 0.2, fq[2] * 0.8 + fq[0] * 0.2, 60, np.clip(red * light[-1, -1] * 1.05, 0, 1), 0.35, "mbf2")
    # name-card holder (blank card), latch, screws, chipped paint, rust bloom at a screw
    def fpt(u, v):  # u: 0..1 across, v: 0..1 down on the front face
        return fq[0] + (fq[1] - fq[0]) * u + (fq[3] - fq[0]) * v
    hold = np.array([fpt(0.25, 0.42), fpt(0.75, 0.42), fpt(0.75, 0.58), fpt(0.25, 0.58)])
    fill(front, hold, np.clip(C("#9A948C") * M_SHADE, 0, 1))
    fill(front, np.array([fpt(0.27, 0.45), fpt(0.73, 0.45), fpt(0.73, 0.56), fpt(0.27, 0.56)]), np.clip(C("#D8D0C2") * M_SHADE, 0, 1))
    fill_line(front, np.array([fpt(0.25, 0.42), fpt(0.75, 0.42)]), 2.0, np.clip(C("#6E2A24") * 0.8, 0, 1), 0.9)
    lat = np.array([fpt(0.46, 0.78), fpt(0.54, 0.78), fpt(0.54, 0.88), fpt(0.46, 0.88)])
    fill(front, lat, np.clip(C("#7A7672") * M_SHADE, 0, 1))
    fill(front, np.array([fpt(0.485, 0.80), fpt(0.515, 0.80), fpt(0.515, 0.86), fpt(0.485, 0.86)]), C("#201A1C"))
    th = np.linspace(0, 2 * np.pi, 20)
    rr_ = core.rng("mbwear")
    for (u, v) in ((0.08, 0.10), (0.92, 0.10), (0.08, 0.92), (0.92, 0.92)):
        c = fpt(u, v)
        # faint rust streak running down from the screw (a few tapered strokes)
        for k in range(2):
            p0 = c + [rr_.uniform(-3, 3), 6]
            p1 = p0 + [rr_.uniform(-4, 4), rr_.uniform(30, 70) * (0.5 if v > 0.5 else 1.0)]
            fill_line(front, np.array([p0, (p0 + p1) / 2 + [rr_.uniform(-2, 2), 0], p1]), rr_.uniform(2.5, 4.5),
                      np.clip(C("#8A4A30") * M_SHADE * 1.25, 0, 1), rr_.uniform(0.25, 0.4), taper=0.8)
        fill(front, np.stack([c[0] + np.cos(th) * 8, c[1] + np.sin(th) * 7], 1), np.clip(C("#8A4E3A") * M_SHADE * 1.2, 0, 1), opacity=0.55)
        fill(front, np.stack([c[0] + np.cos(th) * 6, c[1] + np.sin(th) * 5.2], 1), np.clip(C("#8E8A86") * M_SHADE * 1.1, 0, 1))
        fill(front, np.stack([c[0] + np.cos(th) * 2.4, c[1] + np.sin(th) * 2.1], 1) + [-1.5, -1.5], np.clip(C("#CFCAC2") * M_SHADE * 1.25, 0, 1))
        fill_line(front, np.array([c + [-4, 3], c + [4, -3]]), 1.2, C("#3A3436"), 0.6)
    # chipped paint: small irregular flakes along the edges and corners (primer grey + dark rim)
    for k in range(14):
        edge = rr_.integers(0, 4)
        t = rr_.uniform(0.05, 0.95)
        u, v = [(t, 0.02), (t, 0.97), (0.02, t), (0.97, t)][edge]
        c = fpt(u, v)
        n = rr_.integers(5, 8)
        ang = np.sort(rr_.uniform(0, 2 * np.pi, n))
        rad = rr_.uniform(3, 9) * rr_.uniform(0.5, 1.0, n)
        q = np.stack([c[0] + np.cos(ang) * rad * 1.4, c[1] + np.sin(ang) * rad], 1)
        fill(front, q + [1.2, 1.2], np.clip(C("#5A2620") * M_SHADE, 0, 1), opacity=0.8)
        fill(front, q, np.clip(C("#A7ACAE") * M_SHADE * 1.2, 0, 1))
    # worn paint: a few lighter dry-brush streaks (rubbed by hands) near the top front edge
    for k in range(4):
        a = fpt(rr_.uniform(0.15, 0.5), rr_.uniform(0.05, 0.2)); b = a + [rr_.uniform(60, 160), rr_.uniform(-6, 6)]
        band_stroke(front, a, b, rr_.uniform(6, 12), np.clip(red * M_SKYTOP * 1.05, 0, 1), 0.28, ("worn", k), bend=0.1)
    # contact AO where the box meets the wall + soft shadow under the box on the wall
    return back, front, fq, lq, op


def m_lid_geometry(angle_deg):
    x0, x1, y1 = MBOX["x0"], MBOX["x1"], MBOX["y1"]
    D, T, lip, ov = MLID["D"], MLID["T"], MLID["lip"], MLID["over"]
    a = math.radians(angle_deg)
    yh = y1 + 0.002
    def rot(dy, dz):
        return (yh + dy * math.cos(a) - dz * math.sin(a), dz * math.cos(a) + dy * math.sin(a))
    xa, xb = x0 - ov, x1 + ov
    def P(x, dy, dz):
        y, z = rot(dy, dz)
        return (x, y, z)
    # slab: dy 0..T, dz -D..0 ; lip: front strip dy -lip..T at dz -D..-D+0.008
    faces = []
    nt = (0.0, math.cos(a), math.sin(a))
    nu = (0.0, -math.cos(a), -math.sin(a))
    nf = (0.0, -math.sin(a), -math.cos(a)) if False else (0.0, math.sin(a) * -1.0 * -1.0 * 0 - math.sin(a), -math.cos(a))
    faces.append(("top", [P(xa, T, 0), P(xb, T, 0), P(xb, T, -D), P(xa, T, -D)], nt))
    faces.append(("under", [P(xa, 0, -D + 0.008), P(xb, 0, -D + 0.008), P(xb, 0, 0), P(xa, 0, 0)], nu))
    faces.append(("lip_in", [P(xa, -lip, -D + 0.008), P(xb, -lip, -D + 0.008), P(xb, T, -D + 0.008), P(xa, T, -D + 0.008)], (0.0, math.sin(a), math.cos(a))))
    faces.append(("front", [P(xa, T, -D), P(xb, T, -D), P(xb, -lip, -D), P(xa, -lip, -D)], (0.0, -math.sin(a), -math.cos(a))))
    faces.append(("lip_bottom", [P(xa, -lip, -D), P(xb, -lip, -D), P(xb, -lip, -D + 0.008), P(xa, -lip, -D + 0.008)], nu))
    faces.append(("left", [P(xa, T, 0), P(xa, T, -D), P(xa, -lip, -D), P(xa, 0, 0)], (-1.0, 0.0, 0.0)))
    return faces


def render_mailbox_lid(angle_deg, cam=None, hw=(MH, MW)):
    """RGBA drawing of the lid opened by angle_deg (0 = closed, ~70 = open), hinge at the back-top edge."""
    cam = mcam() if cam is None else cam
    red = C("#C23B2F")
    Ly = Layer(hw)
    faces = m_lid_geometry(angle_deg)
    vis = [(f, q, n) for (f, q, n) in faces if _mvisible(cam, q, n)]
    # painter's order by depth (far first)
    vis.sort(key=lambda fqn: -float(np.mean(cam.to_cam(np.asarray(fqn[1]))[:, 2])))
    for f, q, n in vis:
        n = np.asarray(n, np.float64)
        up = n[1]
        lightc = M_SHADE * (0.62 + 0.38 * max(0, -n[2])) + M_SKYTOP * max(0.0, up) * 0.42 + M_SIDE * max(0.0, -n[0]) * 0.35
        base = red * 0.9 if f in ("top", "front", "left", "lip_bottom") else C("#9C3329")
        col = np.clip(base * lightc * (0.82 if f in ("under", "lip_in") else 1.0), 0, 1)
        qq = _mproj(cam, q)
        m_, bb_ = fill(Ly, qq, col)
        if f in ("top", "front") and m_ is not None and m_.sum() > 50:
            strokes(Ly.rgb, m_, 7, 30, 10, 0.0, density=0.8, val=0.04, op=(0.3, 0.5), bbox=bb_)
        if f == "left":
            fill_line(Ly, np.array([qq[0], qq[1]]), 3.0, C("#FFB98A"), 0.8)
        if f == "front":
            fill_line(Ly, np.array([qq[0], qq[1]]), 2.0, np.clip(red * M_SKYTOP * 1.2, 0, 1), 0.85)
            fill_line(Ly, np.array([qq[0], qq[3]]), 3.0, C("#FFB98A"), 0.75)
            fill_line(Ly, np.array([qq[3], qq[2]]), 2.0, np.clip(red * 0.4, 0, 1), 0.8)
        if f == "top":
            band_stroke(Ly, qq[0] * 0.6 + qq[2] * 0.4, qq[1] * 0.6 + qq[3] * 0.4, 26, np.clip(col * 1.08, 0, 1), 0.4, ("lidtop", angle_deg))
        if f == "under":
            fill_line(Ly, np.array([qq[2], qq[3]]), 2.0, C("#2A1A1E"), 0.7)
    return Ly.rgba()


def m_slip_texture(w=520, h=1040):
    """The fictional delivery notice: pale card, pink band, ruled lines, red stamp frame."""
    tex = np.ones((h, w, 4), F32)
    tex[..., :3] = C("#F3EEE4")
    T = Layer((h, w))
    T.rgb[:] = C("#F3EEE4"); T.a[:] = 1.0
    band = int(h * 0.17)
    fill(T, np.array([[0, 0], [w, 0], [w, band], [0, band]]), C("#D66F8E"))
    fill(T, np.array([[0, band], [w, band], [w, band + 6], [0, band + 6]]), C("#B85574"))
    tx = text_image("ご不在連絡票", int(w * 0.150), C("#FFFFFF"), weight=900)
    th_, tw_ = tx.shape[:2]
    oy, ox = (band - th_) // 2 + 2, (w - tw_) // 2
    sub = T.rgb[oy:oy + th_, ox:ox + tw_]
    sub[...] = sub * (1 - tx[..., 3:4]) + tx[..., :3] * tx[..., 3:4]
    # small print line under the band
    for k, yy in enumerate(range(band + 60, int(h * 0.80), 62)):
        x1 = w - 40 if k % 3 else w - 160
        fill(T, np.array([[36, yy], [x1, yy], [x1, yy + 3], [36, yy + 3]]), C("#B9B2A8"))
        if k in (1, 3, 5):
            fill(T, np.array([[36, yy - 34], [62, yy - 34], [62, yy - 8], [36, yy - 8]]), C("#9B948A"))
            fill(T, np.array([[40, yy - 30], [58, yy - 30], [58, yy - 12], [40, yy - 12]]), C("#F3EEE4"))
    # date / time boxes
    for k in range(4):
        x0b = 36 + k * 112
        fill(T, np.array([[x0b, int(h * 0.80)], [x0b + 96, int(h * 0.80)], [x0b + 96, int(h * 0.80) + 4], [x0b, int(h * 0.80) + 4]]), C("#B9B2A8"))
    # red stamp frame (lower right)
    sx0, sy0, s = w - 170, h - 190, 130
    for (a, b, c, d) in ((sx0, sy0, sx0 + s, sy0 + 7), (sx0, sy0 + s - 7, sx0 + s, sy0 + s), (sx0, sy0, sx0 + 7, sy0 + s), (sx0 + s - 7, sy0, sx0 + s, sy0 + s)):
        fill(T, np.array([[a, b], [c, b], [c, d], [a, d]]), C("#D23B2E"))
    # paper: a faint fold line and slight warm edge
    fill(T, np.array([[0, int(h * 0.5)], [w, int(h * 0.5) + 4], [w, int(h * 0.5) + 7], [0, int(h * 0.5) + 3]]), C("#E2DBCE"), opacity=0.8)
    out = np.concatenate([T.rgb, np.ones((h, w, 1), F32)], -1)
    return out


M_SLIP = dict(w=0.108, h=0.212, x0=0.07, base_y=MBOX["y0"] + 0.012, base_z=-0.045, top_z=-0.018, top_y=0.928)


def m_slip_quad3(lift=0.0):
    s = M_SLIP
    bl = np.array([s["x0"], s["base_y"], s["base_z"]])
    tl = np.array([s["x0"], s["top_y"], s["top_z"]])
    up = (tl - bl) / np.linalg.norm(tl - bl)
    bl, tl = bl + up * lift, tl + up * lift
    br, tr = bl + [s["w"], 0, 0], tl + [s["w"], 0, 0]
    return np.array([tl, tr, br, bl]), up


def build_mailbox():
    cam = mcam()
    hw = (MH, MW)
    # wall
    T, (X0, X1, Y0, Y1, tpm) = m_wall_texture()
    th, tw = T.rgb.shape[:2]
    quad = [(X0, Y1, 0.0), (X1, Y1, 0.0), (X1, Y0, 0.0), (X0, Y0, 0.0)]
    Hm = paint.face_homography(cam, np.array(quad), (tw, th))
    wall = paint.warp_texture(T.rgb, Hm, hw)
    yy, xx = np.mgrid[0:MH, 0:MW].astype(F32)
    tb = np.clip(yy / MH, 0, 1)
    light = M_SHADE[None, None, :] + (M_BOUNCE - M_SHADE)[None, None, :] * (tb[..., None] ** 2.5) * 0.45
    wall = np.clip(wall * light, 0, 1)
    # sky glow from the left edge (open side) on the wall
    wall = wall * (1 + 0.10 * np.clip(1 - xx / 900, 0, 1)[..., None] * np.array([1.0, 0.7, 0.75], F32))
    back, front, fq, lq, op = m_paint_box(cam, hw)
    # soft shadow of the box on the wall (sky light blocked) + contact line
    bx = np.vstack([fq, lq])
    sil = np.vstack([fq, lq])
    occ = paint.poly_mask(hw, [convex(np.vstack([sil + [38, 46], _mproj(cam, [(MBOX["x0"], MBOX["y0"], 0.0), (MBOX["x1"], MBOX["y0"], 0.0), (MBOX["x1"], MBOX["y1"], 0.0)])]))])
    occ = cv2.GaussianBlur(occ, (0, 0), 9)
    wall = wall * (1 - 0.42 * occ[..., None] * np.array([1.0, 1.0, 0.75], F32))
    wq = _mproj(cam, [(MBOX["x0"], MBOX["y1"], 0.0), (MBOX["x1"], MBOX["y1"], 0.0), (MBOX["x1"], MBOX["y0"], 0.0), (MBOX["x0"], MBOX["y0"], 0.0)])
    con = cv2.GaussianBlur(paint.poly_mask(hw, [wq + [[-6, -6], [6, -6], [6, 6], [-6, 6]]]), (0, 0), 6)
    wall = wall * (1 - 0.35 * con[..., None])
    strokes(wall, np.ones(hw, F32), 41, 60, 14, 0.0, density=0.35, val=0.015, temp=0.006, op=(0.2, 0.35), bbox=(0, 0, MW, MH))
    # slip
    stex = m_slip_texture()
    q3, up = m_slip_quad3(0.0)
    sq = _mproj(cam, q3)
    slip = warp_rgba_to_quad(stex, sq, hw)
    slip[..., :3] = np.clip(slip[..., :3] * (M_SHADE * 1.15)[None, None, :], 0, 1)
    # light gradient on the slip: darker deeper in the box
    yy0 = sq[:, 1].min(); yy1 = sq[:, 1].max()
    k = np.clip((yy - yy0) / max(1, yy1 - yy0), 0, 1)
    slip[..., :3] *= (1 - 0.35 * k)[..., None]
    p1 = _mproj(cam, [q3[0] + up * 0.01])[0] - _mproj(cam, [q3[0]])[0]
    lids = {f"lid_{a:03d}": render_mailbox_lid(a, cam, hw) for a in range(0, 80, 10)}
    layers = dict(wall=wall, box_back=back.rgba(), slip=slip, box_front=front.rgba(), slip_flat=stex)
    layers.update(lids)
    hinge = _mproj(cam, [(MBOX["x0"] - MLID["over"], MBOX["y1"] + 0.002, 0.0), (MBOX["x1"] + MLID["over"], MBOX["y1"] + 0.002, 0.0)])
    layout = dict(
        canvas=[MW, MH], fx_preset="evening", crop_center=[(MW - 1920) // 2, (MH - 1080) // 2, 1920, 1080],
        note="CANVAS px. Local metres: wall plane z=0, box protrudes to z=-0.12, x right, y up. Pinhole camera below.",
        camera=cam.to_dict(),
        layer_order=["wall", "box_back", "(lid_XX if angle >= 40: behind the slip)", "slip", "box_front", "(lid_XX if angle < 40)", "(robot mitten)"],
        lid=dict(drawings=sorted(lids.keys()), hinge_px=[[float(v) for v in hinge[0]], [float(v) for v in hinge[1]]],
                 hinge_world=dict(y=MBOX["y1"] + 0.002, z=0.0, x0=MBOX["x0"] - MLID["over"], x1=MBOX["x1"] + MLID["over"]),
                 note="3-D flip around the back-top edge: use the pre-drawn lid_000..lid_070 (2s timing: 0,20,40,60,70,70...) "
                      "or house_ext.render_mailbox_lid(angle) for any angle.  Lid opening is NOT a 2-D rotation."),
        opening_px=[[float(a), float(b)] for a, b in op],
        box_front_px=[[float(a), float(b)] for a, b in fq],
        slip=dict(rest_quad_px=[[float(a), float(b)] for a, b in sq], pull_px_per_cm=[float(p1[0]), float(p1[1])],
                  pull_note="translate the 'slip' layer by pull_px_per_cm * cm to pull it out (straight up its own plane); "
                            "after ~14 cm it clears the box.  slip_flat.png = the card face (520x1040) for re-warping."),
        mitten_space="left half of the frame (x < 1000) is clear wall for the robot's mitten entering from the left",
        lights=dict(ambient_wall=M_SHADE.tolist(), sky_top=M_SKYTOP.tolist(), bounce_below=M_BOUNCE.tolist(),
                    note="the box is in the house's shadow (backlit dusk): cool ambient, warm sky on up-faces, warm bounce from the sunlit lane"),
    )
    return layers, layout, cam


def run_mailbox(rev_dir):
    from lib import fx
    layers, layout, cam = build_mailbox()
    paint.save_layers("mailbox_dusk", {k: v for k, v in layers.items()}, layout)
    def compose(angle, lift_cm=0.0, lid_behind=None):
        img = layers["wall"].copy()
        img = core.over(img, layers["box_back"])
        lid = layers.get(f"lid_{angle:03d}") if angle % 10 == 0 else render_mailbox_lid(angle, cam)
        behind = angle >= 40 if lid_behind is None else lid_behind
        if behind:
            img = core.over(img, lid)
        sl = layers["slip"]
        if lift_cm:
            d = np.array(layout["slip"]["pull_px_per_cm"]) * lift_cm
            M = np.float32([[1, 0, d[0]], [0, 1, d[1]]])
            sl = core.unpremultiply(cv2.warpAffine(core.premultiply(sl), M, (MW, MH)))
        img = core.over(img, sl)
        img = core.over(img, layers["box_front"])
        if not behind:
            img = core.over(img, lid)
        return img
    for nm, ang, lift in (("mailbox_dusk_closed", 0, 0.0), ("mailbox_dusk_open", 70, 4.0)):
        img = compose(ang, lift)
        x0, y0 = layout["crop_center"][:2]
        fin = fx.finish(img[y0:y0 + 1080, x0:x0 + 1920], "evening", 3)
        core.save_image(os.path.join(rev_dir, nm + ".png"), fin)
    print("mailbox done", flush=True)


# ============================================================ VERANDA finale (S09, magic hour)

VW, VH = 2688, 1512
V_HOR = 905                     # sea horizon (canvas y)
V_VP = (5200.0, 905.0)          # vanishing point of the engawa edge (off canvas right)
V_SEAT = (930.0, 1290.0)        # robot barrel-bottom on the engawa edge
V_PXM = 495.0                   # px per metre at the seat


def _edge_y(x, x0=-200.0, y0=1372.0):
    return y0 + (V_VP[1] - y0) * (x - x0) / (V_VP[0] - x0)


def v_sky():
    yy = np.arange(VH, dtype=F32)
    stops = [(0, "#26305E"), (300, "#3A3C72"), (560, "#6A5490"), (760, "#A9779E"), (850, "#E39A7E"), (V_HOR, "#F2A86B")]
    ys = np.array([s[0] for s in stops], F32); cols = np.array([C(s[1]) for s in stops], F32)
    col = np.stack([np.interp(yy, ys, cols[:, k]) for k in range(3)], 1)
    sky = np.broadcast_to(col[:, None, :], (VH, VW, 3)).copy()
    Y, X = np.mgrid[0:VH, 0:VW].astype(F32)
    d = np.hypot((X - 1150) / 1300.0, (Y - V_HOR) / 260.0)
    sky = paint.mix(sky, C("#FFC48A"), np.clip(1 - d, 0, 1) ** 1.8 * 0.55 * (Y < V_HOR + 2))
    # a few long, soft cloud streaks low in the glow (the upper 40% stays clean)
    Lc = Layer((VH, VW)); Lc.rgb[:] = sky; Lc.a[:] = 1.0
    rc = core.rng("vclouds")
    for i, (cx, cy, L, w, col) in enumerate(((620, 790, 900, 16, "#B07A9C"), (1950, 748, 760, 13, "#A6749A"), (1350, 842, 1100, 11, "#F0A684"), (300, 860, 700, 9, "#E99A82"))):
        for j in range(3):
            dx = rc.uniform(-0.15, 0.15) * L
            band_stroke(Lc, (cx - L / 2 + dx, cy + j * w * 0.8), (cx + L / 2 + dx, cy + j * w * 0.8 + rc.uniform(-4, 4)), w * rc.uniform(0.7, 1.2),
                        C(col) * rc.uniform(0.95, 1.05), 0.55, ("vcl", i, j), bend=0.05)
        band_stroke(Lc, (cx - L * 0.35, cy + w * 1.6), (cx + L * 0.3, cy + w * 1.6), w * 0.5, C("#FFC896"), 0.5, ("vclr", i), bend=0.04)
    sky = Lc.rgb
    strokes(sky, np.ones((VH, VW), F32), 61, 110, 26, 0.0, density=0.45, val=0.01, temp=0.005, op=(0.2, 0.4), bbox=(0, 0, VW, V_HOR))
    # first star (一番星) + thin crescent moon low in the west glow
    for (sx, sy, rr, a) in ((1790, 330, 2.6, 1.0),):
        g = np.exp(-((X - sx) ** 2 + (Y - sy) ** 2) / (2 * (rr * 3.5) ** 2))
        sky = paint.mix(sky, C("#FFF6E2"), (np.clip(g * 0.55, 0, 1) + np.exp(-((X - sx) ** 2 + (Y - sy) ** 2) / (2 * rr ** 2)) * 0.9)[..., None] * a)
    mx, my, mr = 2160.0, 660.0, 22.0
    outer = np.hypot(X - mx, Y - my) < mr
    inner = np.hypot(X - (mx + 8), Y - (my - 7)) < mr * 0.93
    cres = (outer & ~inner).astype(F32)
    cres = cv2.GaussianBlur(cres, (0, 0), 0.8)
    sky = paint.mix(sky, C("#FFF0D2"), cres[..., None] * 0.95)
    return sky


def v_sea_town():
    S = Layer((VH, VW))
    r = core.rng("vtown")
    # distant headlands at the horizon
    for (x0, x1, h, col) in ((-50, 760, 46, "#4E4472"), (1950, 2750, 60, "#4A4070"), (2300, 2750, 96, "#3E365F")):
        xs = np.linspace(x0, x1, 40)
        ys = V_HOR - h * np.sin(np.clip((xs - x0) / (x1 - x0), 0, 1) * np.pi) ** 0.6 - 6 * np.sin(xs / 60)
        fill(S, np.vstack([np.stack([xs, ys], 1), [[x1, V_HOR + 2], [x0, V_HOR + 2]]]), C(col))
    # sea: darkening toward us, faint glow column + horizontal glints
    sea_q = np.array([[0, V_HOR], [VW, V_HOR], [VW, 1200], [0, 1200]])
    m, bb = paint.poly_mask_local([sea_q], 2, (VH, VW))
    yy, xx = np.mgrid[bb[1]:bb[3], bb[0]:bb[2]].astype(F32)
    t = np.clip((yy - V_HOR) / 160.0, 0, 1)
    sea = paint.mix(np.broadcast_to(C("#C98A86"), t.shape + (3,)).copy(), C("#3A3A6A"), t[..., None] ** 0.55)
    col = np.exp(-((xx - 1150) / 260.0) ** 2) * np.exp(-(yy - V_HOR) / 120.0)
    sea = paint.mix(sea, C("#F7B27A"), col[..., None] * 0.55)
    S.put(m, bb, sea)
    for i in range(70):
        y = V_HOR + 4 + (r.uniform(0, 1) ** 1.8) * 150
        cx = 1150 + r.normal(0, 260)
        w = r.uniform(30, 160) * (1 - (y - V_HOR) / 260)
        fill(S, np.array([[cx - w, y], [cx + w, y], [cx + w, y + 1.6], [cx - w, y + 1.6]]), C("#FFD3A0"), opacity=r.uniform(0.25, 0.6) * np.exp(-((cx - 1150) / 420) ** 2))
    strokes(S.rgb, S.a, 62, 90, 6, 0.0, density=0.6, val=0.02, temp=0.008, op=(0.3, 0.5), bbox=(0, V_HOR, VW, 1200))
    # town on the slope: rows of roofs, darker and larger as they come closer
    lights = []
    rows = [(948, 0.30, "#4A4472", "#4E4878"), (985, 0.45, "#423D68", "#46406C"), (1030, 0.62, "#3A365E", "#3E3962"), (1085, 0.85, "#322F53", "#36325A")]
    for ri, (yb, sc, roof, wallc) in enumerate(rows):
        x = -60 + r.uniform(0, 80)
        while x < VW + 60:
            if r.uniform() < 0.16:      # a gap with trees instead of a house
                tb = paint.crown_blobs(x + 40 * sc, yb - 20 * sc, 60 * sc, 34 * sc, ("vt", ri, int(x)), n=10, rmin=0.3, rmax=0.5)
                _foliage(S, tb, [C("#26243E"), C("#2E2C48"), C("#36345A"), C("#6C5C7E")], ("vtf", ri, int(x)), (-0.3, -0.8, 0.3), edge=1.4)
                x += 90 * sc + r.uniform(0, 40) * sc
                continue
            w = r.uniform(60, 190) * sc * 1.4
            hgt = r.uniform(14, 40) * sc * 1.4
            roof_h = hgt * r.uniform(0.45, 0.85)
            yt = yb - r.uniform(-10, 30) * sc
            body = np.array([[x, yt - hgt], [x + w, yt - hgt], [x + w, yt + 60 * sc], [x, yt + 60 * sc]])
            fill(S, body, C(wallc) * r.uniform(0.94, 1.04))
            kind = r.uniform()
            if kind < 0.5:
                roofq = np.array([[x - 6 * sc, yt - hgt], [x + w * r.uniform(0.35, 0.65), yt - hgt - roof_h], [x + w + 6 * sc, yt - hgt]])
            elif kind < 0.85:
                roofq = np.array([[x - 5 * sc, yt - hgt], [x + w * 0.22, yt - hgt - roof_h], [x + w * 0.78, yt - hgt - roof_h], [x + w + 5 * sc, yt - hgt]])
            else:   # flat-roofed building, a little taller
                roofq = np.array([[x, yt - hgt], [x, yt - hgt - roof_h * 1.6], [x + w, yt - hgt - roof_h * 1.6], [x + w, yt - hgt]])
            fill(S, roofq, C(roof) * r.uniform(0.9, 1.05))
            fill_line(S, np.array([roofq[0], roofq[1]]), 1.4 * sc + 0.5, C("#D69A80"), 0.45)
            nwin = r.choice([0, 0, 1, 1, 2, 3])
            for k in range(nwin):
                wx = x + r.uniform(0.1, 0.85) * w
                wy = yt - hgt * r.uniform(0.15, 0.7)
                lights.append((float(wx), float(wy), float(max(2.0, r.uniform(4, 8) * sc)), float(max(1.6, r.uniform(3, 5) * sc))))
            x += w * r.uniform(0.55, 1.0) + r.uniform(-10, 20) * sc
    # a road with street lamps along the shore
    for k in range(12):
        lights.append((float(80 + k * 220 + r.uniform(-40, 40)), float(1112 + r.uniform(-8, 8)), 3.2, 3.2))
    return S, lights


def v_town_lights(lights):
    Lr = Layer((VH, VW))
    glow = np.zeros((VH, VW), F32)
    for i, (x, y, w, h) in enumerate(lights):
        q = np.array([[x - w / 2, y - h / 2], [x + w / 2, y - h / 2], [x + w / 2, y + h / 2], [x - w / 2, y + h / 2]])
        fill(Lr, q, C("#FFD27A"))
        glow[int(np.clip(y, 0, VH - 1)), int(np.clip(x, 0, VW - 1))] += 1.0
    g = cv2.GaussianBlur(glow, (0, 0), 7) * 60
    gl = np.clip(g, 0, 0.55)
    Lr.rgb = np.where(Lr.a[..., None] > 0.01, Lr.rgb, C("#FFC870"))
    Lr.a = np.maximum(Lr.a, gl)
    return Lr


def v_garden():
    G = Layer((VH, VW))
    r = core.rng("vgarden")
    # hedge at the garden edge (dark, warm rim on top)
    hb = []
    for i in range(80):
        x = r.uniform(-40, VW + 40)
        y = 1150 + r.uniform(-14, 10) + (x / VW) * -20
        hb.append([x, y, r.uniform(28, 46), r.uniform(0, 20)])
    pal = [C("#1C1A2A"), C("#24233A"), C("#2E2E45"), C("#B8866E")]
    _foliage(G, np.array(hb, F32), pal, "vhedge", (-0.1, -0.9, -0.4), edge=2.4, stops=(0.3, 0.6, 0.86))
    fill(G, np.array([[-40, 1160], [VW + 40, 1135], [VW + 40, 1400], [-40, 1400]]), C("#1E1C2C"))
    # stone lantern (石灯籠) silhouette in the garden, right-centre
    cx, by = 1720.0, 1196.0
    st = C("#3A3650"); st2 = C("#4A4560"); rim = C("#C99478")
    parts = [((cx - 26, by - 150), (cx + 26, by)), ((cx - 46, by - 172), (cx + 46, by - 150)), ((cx - 34, by - 230), (cx + 34, by - 172))]
    for (a, b) in parts:
        fill(G, np.array([[a[0], a[1]], [b[0], a[1]], [b[0], b[1]], [a[0], b[1]]]), st)
    fill(G, np.array([[cx - 16, by - 222], [cx + 16, by - 222], [cx + 16, by - 182], [cx - 16, by - 182]]), C("#E8A060"))   # light box opening (unlit? warm sky through)
    fill(G, np.array([[cx - 86, by - 236], [cx + 86, by - 236], [cx + 40, by - 272], [cx - 40, by - 272]]), st2)          # roof
    fill(G, np.array([[cx - 92, by - 236], [cx + 92, by - 236], [cx + 92, by - 230], [cx - 92, by - 230]]), st)
    fill(G, np.array([[cx - 10, by - 272], [cx + 10, by - 272], [cx + 6, by - 300], [cx - 6, by - 300]]), st2)             # finial
    fill_line(G, np.array([[cx - 86, by - 236], [cx - 40, by - 272], [cx + 40, by - 272]]), 2.2, rim, 0.8)
    fill_line(G, np.array([[cx - 46, by - 172], [cx + 46, by - 172]]), 1.8, rim, 0.6)
    # small persimmon tree, right side: trunk, branches, sparse leaves, a few fruits
    tr = np.array([[2380, 1250], [2392, 1160], [2370, 1060], [2400, 940], [2440, 840]])
    fill_line(G, tr, 30, C("#221E2C"), 1.0, taper=0.35)
    bl = []
    for k in range(14):
        p0 = tr[r.integers(1, 5)]
        a = r.uniform(-2.9, -0.2)
        L = r.uniform(120, 280)
        p1 = p0 + np.array([np.cos(a), np.sin(a)]) * L
        pm = (p0 + p1) / 2 + r.normal(0, 14, 2)
        fill_line(G, np.array([p0, pm, p1]), r.uniform(5, 11), C("#221E2C"), 1.0, taper=0.6)
        for j in range(3):
            tw0 = p0 + (p1 - p0) * r.uniform(0.5, 1.0)
            tw1 = tw0 + r.normal(0, 40, 2) + [0, -25]
            fill_line(G, np.array([tw0, tw1]), 2.4, C("#221E2C"), 1.0, taper=0.7)
            q = tw1 + r.normal(0, 8, 2)
            bl.append([q[0], q[1], r.uniform(10, 18), r.uniform(0, 8)])
    _foliage(G, np.array(bl, F32), [C("#1A1A28"), C("#23243A"), C("#30304A"), C("#B07E6A")], "vtree", (-0.2, -0.6, -0.8), edge=2.0, stops=(0.3, 0.62, 0.86))
    th = np.linspace(0, 2 * np.pi, 16)
    for k in range(7):
        q = np.array(bl[r.integers(0, len(bl))][:2])
        fill(G, np.stack([q[0] + np.cos(th) * 9, q[1] + np.sin(th) * 8.5], 1), C("#C0603A"))
        fill(G, np.stack([q[0] - 2 + np.cos(th) * 3, q[1] - 3 + np.sin(th) * 2.6], 1), C("#F0A070"), opacity=0.8)
    return G


def v_veranda():
    Vr = Layer((VH, VW))
    r = core.rng("vveranda")
    # floor boards along the edge, converging to the VP
    x0 = -200.0
    edge0 = 1372.0
    base = C("#5C463A")
    offs = [0, 30, 64, 104, 150, 204, 266, 338, 420, 516, 630, 770]
    for k in range(len(offs) - 1):
        a0, a1 = edge0 + offs[k], edge0 + offs[k + 1]
        q = np.array([[x0, a0], V_VP, [x0, a1]])
        # clip polygon to the canvas by drawing a quad toward VP
        qa = np.array([[x0, a0], [VW + 200, _edge_y(VW + 200, x0, a0)], [VW + 200, _edge_y(VW + 200, x0, a1)], [x0, a1]])
        tint = base * (1 + r.normal(0, 0.05))
        fill(Vr, qa, tint, (0, 1, 0))
        for j in range(2):
            u0 = r.uniform(-0.1, 0.5); u1 = u0 + r.uniform(0.3, 0.6)
            xa, xb = x0 + u0 * 3000, x0 + u1 * 3000
            fr = r.uniform(0.35, 0.65)
            pa = np.array([xa, _edge_y(xa, x0, a0 + (a1 - a0) * fr)])
            pb = np.array([xb, _edge_y(xb, x0, a0 + (a1 - a0) * fr)])
            band_stroke(Vr, pa, pb, (a1 - a0) * r.uniform(0.3, 0.5), tint * (1 + r.choice([-1, 1]) * r.uniform(0.05, 0.1)), 0.45, ("vb", k, j))
        xa = r.uniform(0, 1800)
        fr = r.uniform(0.3, 0.7)
        pts = np.array([[xa, _edge_y(xa, x0, a0 + (a1 - a0) * fr)], [xa + 500, _edge_y(xa + 500, x0, a0 + (a1 - a0) * fr) + r.normal(0, 2)]])
        fill_line(Vr, pts, 1.3, tint * 0.75, 0.5, taper=0.6)
        fill_line(Vr, np.array([[x0, a1], [VW + 200, _edge_y(VW + 200, x0, a1)]]), 1.8, base * 0.45, 0.9)
        # the lip of the next board catches the bright sky: thin warm highlight just below the seam
        fill_line(Vr, np.array([[x0, a1 + 2.2], [VW + 200, _edge_y(VW + 200, x0, a1 + 2.2)]]), 1.3, C("#C99A84"), 0.55)
    # the edge beam (縁框): a slightly lighter thick board with a warm rim of horizon light on its top edge
    qa = np.array([[x0, edge0 - 16], [VW + 200, _edge_y(VW + 200, x0, edge0 - 16)], [VW + 200, _edge_y(VW + 200, x0, edge0 + 2)], [x0, edge0 + 2]])
    fill(Vr, qa, C("#6E5444"), (0, 1, 0))
    fill_line(Vr, np.array([[x0, edge0 - 16], [VW + 200, _edge_y(VW + 200, x0, edge0 - 16)]]), 3.0, C("#E2A27A"), 0.85)
    # warm sheen of the sky on the polished boards (reflection band)
    Y, X = np.mgrid[0:VH, 0:VW].astype(F32)
    ey = _edge_y(X, x0, edge0)
    below = (Y > ey).astype(F32)
    dist = np.clip((Y - ey) / 520.0, 0, 1)
    # polished boards mirror the sky: warm glow near the edge (reflected horizon), cool lavender nearer us
    refl = paint.mix(np.broadcast_to(C("#E3A887"), (VH, VW, 3)).copy(), C("#6A5A78"), dist[..., None] ** 0.7)
    glow = np.exp(-((X - 1150) / 760.0) ** 2) * (1 - dist) ** 1.4
    Vr.rgb = paint.mix(Vr.rgb, refl, (below * (0.28 + 0.30 * glow))[..., None])
    # a soft vertical streak = reflection of the bright sky column (anime floor sheen)
    streak = np.exp(-((X - 1180 - (Y - ey) * 0.25) / 120.0) ** 2) * (1 - dist) ** 2 * below
    Vr.rgb = paint.mix(Vr.rgb, C("#F2BC92"), streak[..., None] * 0.35)
    strokes(Vr.rgb, below * Vr.a, 71, 90, 14, -0.17, density=0.6, val=0.03, temp=0.01, op=(0.3, 0.5), bbox=(0, 900, VW, VH))
    # post (柱) at the left + the sill of the glass doors behind (inside the house)
    fill(Vr, np.array([[0, -10], [118, -10], [118, VH + 10], [0, VH + 10]]), C("#3A2C28"), (0, 0, -1))
    fill(Vr, np.array([[96, -10], [118, -10], [118, VH + 10], [96, VH + 10]]), C("#6A4E40"), (0, 0, -1))
    band_stroke(Vr, (50, 100), (56, 1400), 30, C("#46362F"), 0.5, "vpost")
    return Vr


def v_eaves():
    E = Layer((VH, VW))
    x0 = -200.0
    top_l, bot_l = -40.0, 150.0
    def ey(x, y0):
        return y0 + (V_VP[1] - y0) * (x - x0) / (V_VP[0] - x0) * 0.0 + (y0 - (y0 - 0)) * 0
    # soffit wedge: thick at left, thin at right (perspective toward VP)
    poly = np.array([[x0, top_l], [VW + 200, -60], [VW + 200, 30], [x0, bot_l]])
    fill(E, poly, C("#231D26"))
    # rafter ends converging toward the VP direction
    for k in range(16):
        x = 60 + k * 150 * (1 - k * 0.025)
        t = (x - x0) / (VW + 400)
        yb = bot_l + (30 - bot_l) * t
        fill(E, np.array([[x, -10], [x + 22 * (1 - t * 0.6), -10], [x + 22 * (1 - t * 0.6), yb + 8], [x, yb + 8]]), C("#2E2630"))
        fill_line(E, np.array([[x, yb + 8], [x + 22 * (1 - t * 0.6), yb + 8]]), 1.6, C("#9C6E6E"), 0.6)
    # fascia board with a warm rim from the horizon light
    fill(E, np.array([[x0, bot_l - 6], [VW + 200, 24], [VW + 200, 36], [x0, bot_l + 12]]), C("#2A2229"))
    fill_line(E, np.array([[x0, bot_l + 12], [VW + 200, 36]]), 2.2, C("#C88A74"), 0.7)
    return E


V_FURIN = dict(hook=(560.0, 92.0), scale=1.0)


def render_furin(swing_deg=0.0, strip_deg=0.0, flutter=0.0, hw=(VH, VW), hook=None, scale=1.0):
    """Edo-style glass wind chime hanging from the eaves: string, clear glass bell with a painted
    red goldfish, glass tongue, paper strip (短冊).  swing_deg rotates the bell about the hook,
    strip_deg adds the strip's own lag swing, flutter (0..1) bends the strip.  Returns RGBA (canvas)."""
    hook = np.array(V_FURIN["hook"] if hook is None else hook, np.float64)
    s = scale
    Fl = Layer(hw)
    a = math.radians(swing_deg)
    Rm = np.array([[math.cos(a), -math.sin(a)], [math.sin(a), math.cos(a)]])
    def T(pts):
        return hook + (np.asarray(pts, np.float64) * s) @ Rm.T
    # string from the hook to the bell
    fill_line(Fl, T([[0, 0], [0, 60]]), 1.6, C("#E7DCC6"), 0.9)
    # glass bell (dome), seen slightly from below: translucent, sky colour through it
    th = np.linspace(math.pi, 2 * math.pi, 30)
    dome = np.vstack([np.stack([np.cos(th) * 44, 104 + np.sin(th) * 46], 1), [[44, 104], [41, 112], [-41, 112], [-44, 104]]])
    fill(Fl, T(dome), C("#9AA6C8"), opacity=0.55)
    fill(Fl, T(np.stack([np.cos(th) * 40, 104 + np.sin(th) * 42], 1)), C("#C7CDE2"), opacity=0.25)
    fill_line(Fl, T(np.stack([np.cos(th) * 44, 104 + np.sin(th) * 46], 1)), 2.0, C("#EDE6F2"), 0.75)
    fill_line(Fl, T([[-41, 112], [41, 112]]), 2.4, C("#F6E2D2"), 0.85)
    # painted goldfish (red body + tail) and a blue water stroke
    fish = np.array([[-18, 86], [-4, 80], [8, 84], [12, 90], [4, 96], [-10, 96]])
    fill(Fl, T(fish), C("#D23B2E"), opacity=0.9)
    fill(Fl, T([[12, 90], [22, 82], [20, 92], [24, 100]]), C("#E2584A"), opacity=0.85)
    fill_line(Fl, T([[-30, 100], [-12, 104], [10, 102], [30, 98]]), 3.0, C("#4E78B8"), 0.6)
    # highlight on the glass (shape, not gradient)
    fill_line(Fl, T([[-28, 74], [-20, 66], [-10, 62]]), 4.0, C("#FFF6EE"), 0.8)
    # glass tongue + string + paper strip (lags and flutters)
    fill_line(Fl, T([[0, 64], [0, 128]]), 1.2, C("#E7DCC6"), 0.9)
    fill(Fl, T([[-4, 118], [4, 118], [4, 132], [-4, 132]]), C("#B9C6E6"), opacity=0.85)
    b = math.radians(strip_deg)
    Rb = np.array([[math.cos(b), -math.sin(b)], [math.sin(b), math.cos(b)]])
    top = np.array([0.0, 132.0])
    fill_line(Fl, T([top, top + Rb @ np.array([0, 22])]), 1.2, C("#E7DCC6"), 0.9)
    ys = np.linspace(0, 1, 9)
    bend = flutter * 10 * np.sin(ys * math.pi * 1.2)
    left = np.stack([-11 + bend, 22 + ys * 118], 1)
    right = np.stack([11 + bend * 1.1, 22 + ys * 118], 1)
    strip = top + np.vstack([left, right[::-1]]) @ Rb.T
    fill(Fl, T(strip), C("#EAD8B8"))
    fill(Fl, T(top + np.vstack([left[:, :] + [0, 0], (left + [4, 0])[::-1]]) @ Rb.T), C("#C9B08E"), opacity=0.8)
    fill_line(Fl, T(top + (np.array([[0, 40], [0, 110]]) + [[bend[2], 0], [bend[7], 0]]) @ Rb.T), 1.6, C("#5E4E7E"), 0.45)
    return Fl.rgba()


def build_veranda():
    sky = v_sky()
    st, lights = v_sea_town()
    tl = v_town_lights(lights)
    gd = v_garden()
    vr = v_veranda()
    ev = v_eaves()
    layers = dict(sky=sky, sea_town=st.rgba(), town_lights=tl.rgba(), garden=gd.rgba(), veranda=vr.rgba(), eaves=ev.rgba(),
                  furin=render_furin(0.0, 0.0, 0.0))
    parcel_spot = (V_SEAT[0] + 0.50 * V_PXM, _edge_y(V_SEAT[0] + 0.50 * V_PXM) + 0.10 * V_PXM)
    layout = dict(
        canvas=[VW, VH], fx_preset="finale",
        note="CANVAS px.  The whole canvas is the END of the pull-back (zoom 1920/2688=0.714); start ~1.0 zoom on the robot.  "
             "Upper 40% (y < 605) is calm sky for the title.",
        layer_order=["sky", "sea_town", "town_lights", "garden", "(robot + parcel)", "veranda", "eaves"],
        robot_order_note="the robot sits ON the veranda edge: draw it after 'garden' and after 'veranda' (its legs hang past the edge); "
                         "only 'eaves' and the left post (part of 'veranda', x<120) are in front of it.",
        layer_depth_m=dict(sky=1e9, sea_town=600.0, town_lights=600.0, garden=9.0, veranda=2.2, eaves=1.6),
        parallax_hint="for the pull-back scale each layer about its own depth: s_layer = 1 + (s_cam-1) * (2.2/depth)",
        horizon_y=V_HOR, vanishing_point_edge=list(V_VP),
        seat=dict(px=list(V_SEAT), px_per_m=V_PXM, robot_height_seated_px=int(0.85 * V_PXM),
                  edge_line=dict(x0=-200.0, y0=1372.0, vp=list(V_VP), formula="y = 1372 + (905-1372)*(x+200)/(5200+200)"),
                  facing="robot faces away into the picture, toward the sea at x~1150: 3/4 back view (camera behind-left); "
                         "suggested robot yaw ~ 200 deg (back to camera, turned 20 deg to its right)"),
        parcel_spot=dict(px=[float(parcel_spot[0]), float(parcel_spot[1])], note="on the boards just right of the robot, ~0.5 m along the edge"),
        bird_note="the bird sits on the robot's head (robot anchors['nest'])",
        lights=dict(rim_from_horizon=dict(color="#F2A86B", direction_travel_world=[0.25, -0.05, -0.97], note="from beyond the robot toward the camera: warm rim on its outline, top of the head and shoulders"),
                    ambient_sky=dict(top="#2C3466", mid="#8E6AA8", note="cool fill from above; the robot's back is in cool shade"),
                    town_glow="#FFD27A"),
        town_lights=[dict(x=round(x, 1), y=round(y, 1), w=round(w, 1), h=round(h, 1)) for (x, y, w, h) in lights],
        twinkle_note="town_lights.png holds every window + a soft glow; to twinkle, multiply individual lights (positions above) by 0.6..1.0 on twos.",
        star=[1790, 330], moon=[2160, 660],
        furin=dict(hook_px=list(V_FURIN["hook"]), note="draw after 'eaves' with house_ext.render_furin(swing_deg, strip_deg, flutter); "
                   "furin.png = rest pose.  Bell ~90 px wide; strip hangs to ~y=360."),
    )
    return layers, layout


def run_veranda(rev_dir):
    from lib import fx
    layers, layout = build_veranda()
    paint.save_layers("veranda_dusk", layers, layout)
    img = layers["sky"].copy()
    for k in ("sea_town", "town_lights", "garden", "veranda", "eaves", "furin"):
        img = core.over(img, layers[k])
    # end: full canvas downscaled; start: 1920x1080 crop around the robot seat (lower-left third)
    end = cv2.resize(img, (1920, 1080), interpolation=cv2.INTER_AREA)
    sx, sy = V_SEAT
    x0 = int(np.clip(sx - 0.36 * 1920, 0, VW - 1920)); y0 = int(np.clip(sy - 0.70 * 1080, 0, VH - 1080))
    start = img[y0:y0 + 1080, x0:x0 + 1920]
    core.save_image(os.path.join(rev_dir, "veranda_dusk_start.png"), fx.finish(start, "finale", 11))
    core.save_image(os.path.join(rev_dir, "veranda_dusk_end.png"), fx.finish(end, "finale", 12))
    print("veranda done", flush=True)
