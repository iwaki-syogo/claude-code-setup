"""house_common.py - shared helpers for the house-exterior shots (S02a, S02b, S07c, S08a, S09).

Owner: the house-exterior painter/animator.  Others: read-only.
Robot lighting and cast shadows follow shots/genkan_common.py (the pilot): the BG pinhole camera
is matched at the robot by GC.Rig (fitted orthographic camera), the key light comes from the
painter's sun direction, the cast shadow is depth-tested in light space on the set's boxes.
On the exterior sets the BG is pre-lit, so the shadow darkens it by the layer 'sun_frac':
    bg *= 1 - robot_shadow * sun_frac      (only sunlit pixels go to the painter's shade colour)
"""
from __future__ import annotations

import json
import math
import os
import sys
from dataclasses import replace

for _k in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "VECLIB_MAXIMUM_THREADS"):
    os.environ.setdefault(_k, "1")

import numpy as np
import cv2

P_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if P_ROOT not in sys.path:
    sys.path.insert(0, P_ROOT)

from lib import core, paint, fx  # noqa: E402
from lib import robot as R  # noqa: E402
from lib.sets import house_ext as HX  # noqa: E402
from shots import genkan_common as GC  # noqa: E402

F32 = np.float32
C = core.hex_rgb
OUT = (1920, 1080)
REVIEW = os.path.join(P_ROOT, "review")
RENDERS = os.path.join(P_ROOT, "renders")


# ============================================================ the exterior set adapter

class ExtSet:
    """Entrance set (one light version) with the attributes GC.Rig needs."""

    def __init__(self, version):
        self.version = version
        self.name = "entrance_" + version
        self.L = paint.load_layers(self.name)
        lay = self.L["layout"]
        self.layout = lay
        c = lay["camera"]
        self.cam = GC.PerspCam(dict(pos=c["pos"], F=[0, 0, 1], R=[1, 0, 0], U=[0, 1, 0], f=c["f"], cx=c["cx"], cy=c["cy"]))
        self.canvas_wh = tuple(int(v) for v in lay["canvas"])
        self.step_h = 0.0
        self.sun_dir = GC._norm(lay["sun"]["direction_travel_world"])
        self.seat = np.array([0.0, 0.0, 4.0])

    def boxes(self):
        return [(-9.0, -2.0, -6.0, 9.0, 0.0, HX.ZW),                  # ground (lane + front strip), top y=0
                (HX.XH0, -2.0, HX.ZW, 9.0, 6.0, HX.ZW + 2.0),         # house front wall
                tuple(HX.STEP),                                       # step stone at the door
                (-9.0, -2.0, HX.ZF, HX.FEN_X1, HX.FEN_H, HX.ZF + 0.12)]   # block fence

    def surface_points(self, px, py):
        D = self.cam.rays(px, py)
        t, idx = GC.trace_boxes(self.cam.pos, D, self.boxes())
        P = self.cam.pos + D * np.where(np.isfinite(t), t, 0.0)[..., None]
        return P, idx


_SETS = {}


def ext(version):
    if version not in _SETS:
        _SETS[version] = ExtSet(version)
    return _SETS[version]


def install(sets):
    for k, v in sets.items():
        _SETS[k] = v


# ============================================================ lights

def light_for(version):
    """Robot light matched to the set's sun (key from where the sun is, rim on the sun side)."""
    S = ext(version)
    toward = -GC._norm(GC.bg_dir_to_robot(S.sun_dir))
    td = tuple(float(v) for v in toward)
    if version == "dusk":
        base = R.light_dusk()
        return replace(base, direction=td, rim_dir=td, rim_width=0.016, rim_gain=1.15)
    if version == "sunset":
        return R.Light(direction=td, key="#FFB27A", key_tint=0.9, key_gain=1.04, shadow="#4F4270", shadow_tint=0.45,
                       shadow_gain=0.88, rim_color="#FFC58A", rim_dir=td, rim_width=0.012)
    return R.Light(direction=td, key="#FFF6DC", key_tint=0.6, shadow="#5C6FA0", shadow_tint=0.3)


# ============================================================ walking with planted feet

def walk_plan(p0, p1, n_draw, stride_deg, ground_y=0.0):
    """Root positions (BG x, z) for n_draw walk drawings from p0 toward p1 (BG (x, z)) with the
    stance foot planted: each drawing advances by how far the newly planted (lower) foot moved
    back in the pose.  The plan is then scaled to end exactly at p1."""
    adv = []
    prev = R.pose_walk(0.0, stride_deg)
    for k in range(1, n_draw + 1):
        cur = R.pose_walk((k % 8) / 8.0, stride_deg)
        Wp, Wc = prev.fk(), cur.fk()
        yl, yr = Wc["ankle_L"][1][1], Wc["ankle_R"][1][1]
        s = "L" if yl <= yr else "R"
        d = Wp["ankle_" + s][1][2] - Wc["ankle_" + s][1][2]
        adv.append(max(0.0, float(d)))
        prev = cur
    adv = np.array(adv)
    p0, p1 = np.asarray(p0, np.float64), np.asarray(p1, np.float64)
    L = np.linalg.norm(p1 - p0)
    adv = adv * (L / max(adv.sum(), 1e-6))
    cum = np.concatenate([[0.0], np.cumsum(adv)])
    dirv = (p1 - p0) / max(L, 1e-9)
    pos = p0[None] + dirv[None] * cum[:, None]
    heading = math.degrees(math.atan2(dirv[0], -dirv[1]))      # robot yaw (BG +X -> 90)
    return pos, heading


def yaw_toward(frm_xz, to_xz):
    d = np.asarray(to_xz, np.float64) - np.asarray(frm_xz, np.float64)
    return math.degrees(math.atan2(d[0], -d[1]))


# ============================================================ robot drawing on the set

def robot_drawing(version, root_xz, pose, face=None, sec=None, props=(), drawing_index=0, shadow=True,
                  light=None, keep_depth=False):
    """Render a robot drawing standing at BG (x, z) on entrance_<version>.  Returns a RobotLayer
    (with .cam = the fitted robot camera, so canvas pixels can be unprojected with .depth)."""
    S = ext(version)
    rig = GC.Rig(S, origin_bg=tuple(float(v) for v in root_xz), door_nudge=0.0, chest_h=0.62)
    p = pose.copy()
    p.root_pos = np.array([0.0, p.root_pos[1], 0.0])
    lay = rig.render(p, sun_travel=S.sun_dir, light=light or light_for(version), face=face, sec=sec, props=props,
                     drawing_index=drawing_index, shadow=shadow, keep_depth=keep_depth)
    lay.cam = rig.cam
    return lay


def paste_rgba(dst, lay_rgba, x0, y0):
    a = lay_rgba.astype(F32)
    h, w = a.shape[:2]
    H, W = dst.shape[:2]
    xa, ya, xb, yb = max(0, x0), max(0, y0), min(W, x0 + w), min(H, y0 + h)
    if xb <= xa or yb <= ya:
        return dst
    s = a[ya - y0:yb - y0, xa - x0:xb - x0]
    d = dst[ya:yb, xa:xb]
    d[...] = d * (1 - s[..., 3:4]) + s[..., :3] * s[..., 3:4]
    return dst


def apply_shadow(canvas, lay, sun_frac, strength=1.0, tint=None):
    """tint (RGB 0..1): the shade keeps `tint` of the removed sunlight (a painted purple shade instead
    of near-black on brightly lit walls); None = plain removal (bg *= 1 - shadow * sun_frac)."""
    if lay is None or lay.shadow is None:
        return canvas
    sh = lay.shadow.astype(F32) * strength
    h, w = sh.shape
    H, W = canvas.shape[:2]
    x0, y0 = lay.sx0, lay.sy0
    xa, ya, xb, yb = max(0, x0), max(0, y0), min(W, x0 + w), min(H, y0 + h)
    if xb <= xa or yb <= ya:
        return canvas
    s = sh[ya - y0:yb - y0, xa - x0:xb - x0][..., None]
    k = sun_frac[ya:yb, xa:xb]
    if tint is not None:
        k = k * (1 - np.asarray(tint, F32))
    canvas[ya:yb, xa:xb] *= 1 - s * k
    return canvas


def contact_pool(canvas, version, root_xz, r=0.21, amt=0.45, y=0.0):
    """Soft AO pool under the feet (painted, blue-violet) on the ground plane (or a step top at y)."""
    S = ext(version)
    X, Z = root_xz[0], root_xz[1]
    tt = np.linspace(0, 2 * np.pi, 36, endpoint=False)
    pts = np.stack([X + r * np.cos(tt), np.full_like(tt, float(y)), Z + r * 0.8 * np.sin(tt)], 1)
    q, _ = S.cam.project(pts)
    m, bb = paint.poly_mask_local([q], pad=24, clip_hw=canvas.shape[:2])
    if m is None:
        return canvas
    m = cv2.GaussianBlur(m, (0, 0), 7.0)
    x0, y0, x1, y1 = bb
    tint = np.array([0.58, 0.55, 0.78], F32)
    sub = canvas[y0:y1, x0:x1]
    sub[...] = sub * (1 - m[..., None] * amt * (1 - tint))
    return canvas


def compose_entrance(version, robots=(), door_shift_m=0.0, lid=None, robot_behind_house=False, extra_ground=None,
                     parcels=(), pre_robot_hook=None, shadow_tint=None):
    """Canvas RGB for one frame.  robots = [(RobotLayer, root_xz), ...]."""
    L = ext(version).L
    can = L["sky"][..., :3].copy()
    for k in ("far", "fence", "interior"):
        can = core.over(can, L[k])
    house_stack = [L["house"]]
    if door_shift_m:
        px = door_shift_m * HX.EF / (HX.ZW + 0.03)
        M = np.float32([[1, 0, px], [0, 1, 0]])
        dp = core.unpremultiply(cv2.warpAffine(core.premultiply(L["door_panel"]), M, (L["door_panel"].shape[1], L["door_panel"].shape[0])))
        # the slid panel passes behind the right post: clip it to the opening + right panel region
        house_stack.append(dp)
    else:
        house_stack.append(L["door_panel"])
    if lid is not None:
        house_stack.append(L["mailbox_lid_%03d" % lid])
    if not robot_behind_house:
        for h in house_stack:
            can = core.over(can, h)
    can = core.over(can, L["ground"])
    if extra_ground is not None:
        can = extra_ground(can)
    for nm in parcels:
        sm = L[nm + "_shadow"][..., None]
        tint = C(HX.E_LIGHTS["noon"]["shadow_tint"])
        can = can * (1 - sm) + can * tint * 1.05 * sm
    can = core.over(can, L["plants"])
    for nm in parcels:
        can = core.over(can, L[nm])
    if pre_robot_hook is not None:
        can = pre_robot_hook(can)
    sf = np.clip(L["sun_frac"][..., :3] * 1.7, 0, 0.82)     # designed (anime) shadow: a touch deeper than physics
    for lay, root in robots:
        apply_shadow(can, lay, sf, tint=shadow_tint)
        contact_pool(can, version, root, y=root[2] if len(root) > 2 else 0.0)
    for lay, root in robots:
        rgba = lay.rgba.astype(F32)
        paste_rgba(can, rgba, lay.x0, lay.y0)
        emi = lay.emissive.astype(F32)
        h, w = emi.shape[:2]
        sub = can[max(0, lay.y0):lay.y0 + h, max(0, lay.x0):lay.x0 + w]
        e = emi[max(0, -lay.y0):max(0, -lay.y0) + sub.shape[0], max(0, -lay.x0):max(0, -lay.x0) + sub.shape[1]]
        sub[...] = np.clip(sub + e * 0.12, 0, 1)
    if robot_behind_house:
        for h in house_stack:
            can = core.over(can, h)
    return np.clip(can, 0, 1)


def view(canvas, cx, cy, zoom):
    return core.view_crop(canvas, float(cx), float(cy), float(zoom), OUT)


# ============================================================ output helpers

def write_review(shot, frames_u8, n_total, keys):
    """review/<ID>_sheet.png (12 evenly spaced) + key frames (already in frames_u8)."""
    os.makedirs(REVIEW, exist_ok=True)
    idx = core.sample_indices(n_total, 12)
    thumbs = [frames_u8[i].astype(F32) / 255.0 for i in idx if i in frames_u8]
    sheet = core.contact_sheet(thumbs, cols=4, thumb_w=480, labels=[f"{shot} f{i}" for i in idx if i in frames_u8])
    core.save_image(os.path.join(REVIEW, f"{shot}_sheet.png"), sheet)
    for k in keys:
        if k in frames_u8:
            core.save_image(os.path.join(REVIEW, f"{shot}_f{k:04d}.png"), frames_u8[k])


def write_cues(shot, events, extra=None):
    os.makedirs(RENDERS, exist_ok=True)
    d = {"shot": shot, "fps": 30, "events": sorted(events, key=lambda e: e["frame"])}
    if extra:
        d.update(extra)
    with open(os.path.join(RENDERS, f"{shot}_cues.json"), "w") as fh:
        json.dump(d, fh, indent=1, ensure_ascii=False)


def ease_io(t, p=2.0):
    return float(core.ease_in_out(min(1.0, max(0.0, t)), p))
