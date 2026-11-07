"""door_common.py - shared helpers for the two door-view shots S06c (morning) and S08b (night).

Owner: the background agent (it painted tools/bg_genkan.py's 'door' view).  Built ON TOP of
shots/genkan_common.py (the pilot's S03/S04 helpers): the same pinhole->orthographic robot camera
fit, the same cast-shadow tracer (Rig.cast_shadow), RobotLayer, eye-glow and review-sheet helpers,
so all genkan shots light and shadow the robot the same way.  Nothing here writes files.

WORLDS
------
* BG world (bg_genkan): metres, door wall X=0, doma X in [XS, 0], step top Y=0.30 at X<XS, Y up,
  Z along the door wall.  The door-view camera looks along +X; image right = -Z (left-handed frame).
* Robot world (lib/robot.py, right-handed).  Here the robot at root yaw 0 faces the door:
      to_robot(P) = (P.z - oz, P.y, P.x - ox)      (+Z_r = toward the door, +X_r = robot's LEFT = +Z_bg)
  i.e. lib/robot's presets (walk forward = +Z_r, rise_from_sit moving forward) work unchanged.
  The door panel 'door_left' slides toward image right = the robot's RIGHT (-X_r).
* Each drawing is described in a LOCAL robot frame whose origin is `base_bg` (x, z) on the floor;
  place() re-centres the robot world on the robot's own root before rendering, so the fitted
  orthographic camera (scale, view ray) follows the robot as it walks (2.6 -> 2.2 m away).

ONE FRAME
---------
    G   = door_set('genkan_door_view_morning')          # or ..._night
    lay = render_drawing(G, spec)                       # spec: dict(pose, base_bg, props, light, ...)
    can = compose(G, door_open=..., sun_open=..., robot=lay, ...)    # canvas 2304x1296 RGB
    out = view(can, zoom, focus)                        # 1920x1080
    out = fx.finish(out, preset, global_frame)

compose() order: outside -> door_left (slid by door_open * open_px) -> [behind_door_hook: sleeve]
-> door_right -> room (shade/sun by sun_mask x (1 - robot shadow); night: bulb-lit room, robot
shadow tinted blue-violet) -> contact AO -> ROBOT (+ eye glow) -> [front_hook: glove fingertips]
-> light shafts (add) -> [air_hook: petals] .
"""
from __future__ import annotations

import math
import os
import sys
from dataclasses import replace

import numpy as np
import cv2

P_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if P_ROOT not in sys.path:
    sys.path.insert(0, P_ROOT)

from lib import core, paint, fx  # noqa: E402
from lib import robot as R  # noqa: E402
from shots import genkan_common as gc  # noqa: E402

F32 = np.float32
C = core.hex_rgb
OUT_WH = (core.W, core.H)

XS, ZE, ZF = -1.40, 5.0, -0.30
DZ0, DZ1, DOOR_H = 1.70, 3.50, 1.80
STEP_H = 0.30
BULB = np.array([-1.25, 2.00, 2.45])
SUN_TRAVEL = gc._norm((-1.0, -0.5, -0.22))      # the morning sun's travel direction (BG)
HANDLE = np.array([-0.03, 0.80, 3.40])          # hikite on door_left (BG), near its left stile
SHAFT_RGB = C("#FFE7B8")
NIGHT_SH_TINT = np.array([0.46, 0.42, 0.66], F32)


def to_robot_dir(d):
    d = np.asarray(d, np.float64)
    return np.stack([d[..., 2], d[..., 1], d[..., 0]], -1)


# =========================================================================== the set

class DoorSet:
    """Cached layers + geometry of the door view (duck-types genkan_common.Genkan for Rig)."""

    def __init__(self, name):
        self.name = name
        self.L = _load(name)
        lay = self.L["layout"]
        self.layout = lay
        self.night = "night" in name
        self.cam = gc.PerspCam(lay["camera"])
        self.canvas_wh = tuple(int(v) for v in lay.get("canvas", (2304, 1296)))
        self.crop = tuple(float(v) for v in lay.get("crop", (192, 108, 1920, 1080)))
        self.XS, self.ZE, self.step_h = XS, ZE, STEP_H
        ds = lay["door_slide"]
        self.open_px, self.open_m = float(ds["open_px"]), float(ds["open_m"])
        oq = np.asarray(lay["door_opening_quad"], np.float64)
        self.opening = oq
        self.open_center = oq.mean(0)

    def boxes(self):
        """Axis-aligned boxes (BG) that receive the robot's cast shadow."""
        return [
            (XS, -2.0, ZF - 1.0, -0.03, 0.0, ZE),            # 0 doma floor
            (XS - 3.0, -2.0, ZF - 1.0, XS, STEP_H, ZE),      # 1 step top + riser
            (-0.03, -2.0, ZF - 1.0, 2.0, 6.0, ZE),           # 2 door wall / door panels
            (-6.0, -2.0, ZE, 6.0, 6.0, ZE + 2.0),            # 3 end wall (image left)
            (-6.0, -2.0, ZF - 3.0, 6.0, 6.0, ZF - 1.0),      # 4 front wall (behind the camera's right)
        ]

    def surface_points(self, px, py):
        D = self.cam.rays(px, py)
        t, idx = gc.trace_boxes(self.cam.pos, D, self.boxes())
        P = self.cam.pos + D * np.where(np.isfinite(t), t, 0.0)[..., None]
        return P, idx

    def handle_at(self, door_open):
        """World point of the hikite when door_left is open by door_open (0..1)."""
        return HANDLE + np.array([0.0, 0.0, -self.open_m * door_open])


def _load(name, tries=8, wait=1.5):
    import time as _t
    last = None
    for _ in range(tries):
        try:
            L = paint.load_layers(name)
            if "layout" in L and all(L.get(k) is not None for k in ("room_shade", "outside", "door_left", "door_right")):
                return L
            last = RuntimeError("incomplete cache " + name)
        except Exception as e:      # noqa: BLE001
            last = e
        _t.sleep(wait)
    raise RuntimeError(f"could not load cache/bg/{name}: {last}")


_SETS = {}


def door_set(name, reload=False) -> DoorSet:
    if reload or name not in _SETS:
        _SETS[name] = DoorSet(name)
    return _SETS[name]


def install(G: DoorSet):
    _SETS[G.name] = G


# =================================================================== robot placement

class DoorRig(gc.Rig):
    """Orthographic robot camera fitted to the door-view pinhole camera at the robot's position
    (same least-squares fit as genkan_common.Rig), with this file's robot frame."""

    def __init__(self, G, ox, oz, anchor_y=0.0, chest_h=0.62):
        self.G = G
        self.ox, self.oz = float(ox), float(oz)
        C3 = np.array([self.ox, anchor_y + chest_h, self.oz])
        back = to_robot_dir(gc._norm(G.cam.pos - C3))
        yaw = math.degrees(math.atan2(back[0], back[2]))
        pitch = math.degrees(math.asin(float(np.clip(back[1], -1, 1))))
        cpx, _ = G.cam.project(np.array([self.ox, anchor_y, self.oz]))
        cam0 = R.Camera(scale=1.0, target=(0.0, anchor_y, 0.0), center=(0.0, 0.0), size=G.canvas_wh, yaw=yaw, pitch=pitch)
        gx, gy, gz = np.meshgrid(np.linspace(-0.35, 0.35, 5), np.linspace(anchor_y + 0.05, anchor_y + 1.15, 7),
                                 np.linspace(-0.30, 0.45, 5), indexing="ij")
        Q = np.stack([gx.ravel(), gy.ravel(), gz.ravel()], 1)
        pp, _ = G.cam.project(self.to_bg(Q))
        q = cam0.project(Q)
        scale = float(((pp - cpx) * q).sum() / max((q * q).sum(), 1e-9))
        self.cam = R.Camera(scale=scale, target=(0.0, anchor_y, 0.0), center=(float(cpx[0]), float(cpx[1])),
                            size=G.canvas_wh, yaw=yaw, pitch=pitch)
        err = np.linalg.norm(self.cam.project(Q) - pp, axis=1)
        self.fit_err_px = (float(err.mean()), float(err.max()))
        self.yaw, self.pitch, self.scale = yaw, pitch, scale

    def to_robot(self, P):
        P = np.asarray(P, np.float64)
        return np.stack([P[..., 2] - self.oz, P[..., 1], P[..., 0] - self.ox], -1)

    def to_bg(self, Q):
        Q = np.asarray(Q, np.float64)
        return np.stack([Q[..., 2] + self.ox, Q[..., 1], Q[..., 0] + self.oz], -1)


def local_of(base_bg, P_bg):
    """BG point -> local robot frame with origin base_bg=(x, z)."""
    P = np.asarray(P_bg, np.float64)
    return np.array([P[2] - base_bg[1], P[1], P[0] - base_bg[0]])


def bg_of(base_bg, Q):
    Q = np.asarray(Q, np.float64)
    return np.array([Q[2] + base_bg[0], Q[1], Q[0] + base_bg[1]])


def line_of_sight_target(G, P_bg, depth_x):
    """Point on the BG camera ray through P_bg at world X = depth_x: a hand placed there is
    seen exactly over P_bg (the back view hides the depth difference)."""
    o = G.cam.pos
    s = (depth_x - o[0]) / max(P_bg[0] - o[0], 1e-6)
    return o + (np.asarray(P_bg) - o) * s


def place(G, spec):
    """spec['pose'] in the local frame of spec['base_bg'] -> (DoorRig at the robot, pose, props)."""
    pose = spec["pose"]
    base = spec["base_bg"]
    rxl, _, rzl = pose.root_pos
    ox, oz = base[0] + rzl, base[1] + rxl
    p = pose.copy()
    p.root_pos = np.array([0.0, pose.root_pos[1], 0.0])
    props = []
    for pr in spec.get("props", ()):
        if pr.attach == "world":
            o = pr.offset
            pr = replace(pr, offset=(o[0] - rxl, o[1], o[2] - rzl))
        props.append(pr)
    rig = DoorRig(G, ox, oz, anchor_y=spec.get("anchor_y", 0.0))
    return rig, p, props


def render_drawing(G, spec, shadow=True):
    """Render one robot drawing: returns a genkan_common.RobotLayer (+ .depth crop, .rig info)."""
    rig, pose, props = place(G, spec)
    light = spec["light"](rig) if callable(spec["light"]) else spec["light"]
    fr = R.render(pose, rig.cam, light, face=spec.get("face"), sec=spec.get("sec"), props=props,
                  overgrowth=spec.get("overgrowth", 0.0), nest=0.0, drawing_index=spec.get("drawing_index", 0))
    x0, y0, x1, y1 = fr.bbox
    if x1 <= x0 or y1 <= y0:
        x0, y0, x1, y1 = 0, 0, 1, 1
    lay = gc.RobotLayer(int(x0), int(y0), fr.rgba[y0:y1, x0:x1].astype(np.float16),
                        fr.emissive[y0:y1, x0:x1].astype(np.float16), anchors={})
    lay.depth = np.where(np.isfinite(fr.depth[y0:y1, x0:x1]), fr.depth[y0:y1, x0:x1], 1e4).astype(F32)
    lay.cam = rig.cam
    lay.origin = (rig.ox, rig.oz)
    del fr
    if shadow:
        travel = spec.get("shadow_travel")
        if travel is None:
            travel = SUN_TRAVEL
        sh, sx0, sy0 = rig.cast_shadow(pose, spec.get("shadow_light") or light, face=spec.get("face"), sec=spec.get("sec"), props=props,
                                       overgrowth=spec.get("overgrowth", 0.0), sun_travel=travel, res=0.5)
        lay.shadow, lay.sx0, lay.sy0 = (sh.astype(np.float16) if sh is not None else None), sx0, sy0
    return lay


# =========================================================================== lights

def _hexmix(a, b, t):
    ca, cb = C(a), C(b)
    c = np.clip(ca + (cb - ca) * t, 0, 1)
    return "#%02X%02X%02X" % tuple(int(round(v * 255)) for v in c)


def mix_light(a: R.Light, b: R.Light, t: float) -> R.Light:
    t = float(np.clip(t, 0, 1))
    d = gc._norm(np.asarray(a.direction) * (1 - t) + np.asarray(b.direction) * t)
    rd = gc._norm(np.asarray(a.rim_dir) * (1 - t) + np.asarray(b.rim_dir) * t)
    num = {k: getattr(a, k) * (1 - t) + getattr(b, k) * t
           for k in ("key_tint", "key_gain", "shadow_tint", "shadow_gain", "dark_gain", "threshold",
                     "head_threshold", "rim_width", "rim_gain")}
    rim = _hexmix(a.rim_color or b.rim_color or "#FFFFFF", b.rim_color or a.rim_color or "#FFFFFF", t)
    return replace(a, direction=tuple(d), key=_hexmix(a.key, b.key, t), shadow=_hexmix(a.shadow, b.shadow, t),
                   rim_color=rim if (a.rim_color or b.rim_color) else None, rim_dir=tuple(rd), **num)


def light_door_closed():
    """Morning, door shut: the frosted glass in front of the robot is the light; the back we see
    is in the cool shade with a soft warm rim."""
    toward = to_robot_dir(gc._norm(np.array([1.0, 0.45, -0.55])))
    return replace(R.light_spring(), direction=tuple(toward), rim_color="#FFE7B8", rim_dir=tuple(toward),
                   rim_width=0.010, rim_gain=0.8)


def light_door_open():
    """Door thrown open: low gold sun straight in -> backlit silhouette with a strong gold rim."""
    toward = to_robot_dir(-SUN_TRAVEL)
    return R.Light(direction=tuple(toward), key="#FFD98A", key_tint=0.85, key_gain=1.04,
                   shadow="#4A4060", shadow_tint=0.42, shadow_gain=0.80, dark_gain=0.9,
                   rim_color="#FFD98A", rim_dir=tuple(toward), rim_width=0.026, rim_gain=1.7)


def light_bulb(rig_or_xyz, chest_h=0.62):
    """Night: warm bulb from above (direction from the robot's chest to the bulb), blue ambient."""
    if hasattr(rig_or_xyz, "ox"):
        c = np.array([rig_or_xyz.ox, rig_or_xyz.cam.target[1] + chest_h, rig_or_xyz.oz])
    else:
        c = np.asarray(rig_or_xyz, np.float64)
    toward = to_robot_dir(gc._norm(BULB - c))
    return replace(R.light_night(), direction=tuple(toward), key_tint=0.45, key_gain=0.95, rim_color="#FFC878",
                   rim_dir=tuple(toward), rim_width=0.012, rim_gain=0.9)


def bulb_travel(chest_bg):
    return gc._norm(np.asarray(chest_bg, np.float64) - BULB)


# =========================================================================== compose

def _shift_layer(rgba, dx):
    if abs(dx) < 1e-3:
        return rgba
    pm = core.premultiply(rgba)
    M = np.array([[1, 0, dx], [0, 1, 0]], np.float64)
    pm = cv2.warpAffine(pm, M, (rgba.shape[1], rgba.shape[0]), flags=cv2.INTER_LINEAR,
                        borderMode=cv2.BORDER_CONSTANT, borderValue=0)
    return core.unpremultiply(pm)


def foot_ao(G, ox, oz, strength=0.55):
    """Soft blue-violet contact pool under a standing robot's boots on the doma."""
    Wc, Hc = G.canvas_wh
    out = np.zeros((Hc, Wc), F32)
    tt = np.linspace(0, 2 * np.pi, 40, endpoint=False)
    for rx_, rz_, blur, amt in ((0.21, 0.26, 10.0, 0.5), (0.13, 0.19, 4.0, 0.7)):
        pts = np.stack([ox + 0.01 + rx_ * np.cos(tt), np.zeros_like(tt), oz + rz_ * np.sin(tt)], 1)
        q, _ = G.cam.project(pts)
        mk, bb = paint.poly_mask_local([q], pad=int(3 * blur) + 4, clip_hw=(Hc, Wc))
        if mk is None:
            continue
        mk = cv2.GaussianBlur(mk, (0, 0), blur)
        x0, y0, x1, y1 = bb
        out[y0:y1, x0:x1] = np.maximum(out[y0:y1, x0:x1], mk * amt)
    return np.clip(out * strength, 0, 1)


def compose(G: DoorSet, door_open=0.0, sun_open=0.0, sun_strength=1.0, robot=None, contact=None,
            shafts_amt=0.22, shafts_open_amt=None, behind_door_hook=None, front_hook=None, air_hook=None,
            glow=0.30, night_shadow=0.62, outside_hook=None, room_dim=0.0, dim_rgb="#6E6890", room_warm=0.0):
    L = G.L
    Wc, Hc = G.canvas_wh
    canvas = np.empty((Hc, Wc, 3), F32)
    canvas[...] = C("#34406B") if G.night else C("#FFF4D6")
    canvas = core.over(canvas, L["outside"])
    if outside_hook is not None:         # things beyond the door plane (the delivery person's sleeve)
        canvas = outside_hook(canvas)
    canvas = core.over(canvas, _shift_layer(L["door_left"], door_open * G.open_px))
    if behind_door_hook is not None:
        canvas = behind_door_hook(canvas)
    canvas = core.over(canvas, L["door_right"])
    rob_rgba = rob_emi = rob_sh = None
    if robot is not None:
        rob_rgba, rob_emi, rob_sh = robot.full(G.canvas_wh)
    room = L["room_shade"].copy()
    if not G.night and "room_sun" in L:
        sm = L["sun_mask"] * (1 - sun_open) + L.get("sun_mask_open", L["sun_mask"]) * sun_open
        sm = np.clip(sm * sun_strength, 0, 1.6)
        if rob_sh is not None:
            sm = sm * (1.0 - rob_sh)
        room[..., :3] += (L["room_sun"][..., :3] - room[..., :3]) * sm[..., None]
    elif rob_sh is not None:
        k = (rob_sh * night_shadow)[..., None]
        room[..., :3] = room[..., :3] * (1 - k) + room[..., :3] * NIGHT_SH_TINT * k
    if room_dim > 0:                     # dim interior (S06: #3A3550 dark before the door opens)
        room[..., :3] = room[..., :3] * (1 - room_dim) + room[..., :3] * C(dim_rgb) * room_dim
    if room_warm > 0:                    # bounce of the flood of gold light on floor and walls
        room[..., :3] = room[..., :3] + (C("#FFE2B0") - room[..., :3]) * room_warm
    canvas = core.over(canvas, room)
    if contact is not None:
        a = contact[..., None]
        canvas = canvas * (1.0 - a * (1.0 - gc.AO_TINT))
    if rob_rgba is not None:
        a = rob_rgba[..., 3:4]
        canvas = canvas * (1 - a) + rob_rgba[..., :3] * a
    if front_hook is not None:
        canvas = front_hook(canvas)
    if not G.night and "shafts" in L:
        sh0 = L["shafts"] * shafts_amt
        if "shafts_open" in L and sun_open > 0:
            amt_o = shafts_amt if shafts_open_amt is None else shafts_open_amt
            sh0 = sh0 * (1 - sun_open) + L["shafts_open"] * amt_o * sun_open
        canvas = canvas + sh0[..., None] * SHAFT_RGB
    if rob_emi is not None and glow > 0:
        canvas = gc.add_glow(canvas, rob_emi, glow)
    if air_hook is not None:
        canvas = air_hook(canvas)
    return np.clip(canvas, 0, None).astype(F32)


def view(G: DoorSet, canvas, zoom=1.0, focus=None, shake=(0.0, 0.0)):
    """Crop the 1920x1080 view; zoom about `focus` (canvas px; default the frame centre)."""
    x, y, w, h = G.crop
    c0 = np.array([x + w / 2.0, y + h / 2.0])
    if focus is None:
        c = c0
    else:
        f = np.asarray(focus, np.float64)
        c = f - (f - c0) / zoom
    c = c + np.asarray(shake, np.float64) / zoom
    return core.view_crop(np.clip(canvas, 0, 1), c[0], c[1], zoom, OUT_WH)


def canvas_to_view(G, pts, zoom=1.0, focus=None, shake=(0.0, 0.0)):
    x, y, w, h = G.crop
    c0 = np.array([x + w / 2.0, y + h / 2.0])
    c = c0 if focus is None else np.asarray(focus, np.float64) - (np.asarray(focus, np.float64) - c0) / zoom
    c = c + np.asarray(shake, np.float64) / zoom
    return (np.asarray(pts, np.float64) - c) * zoom + np.array([OUT_WH[0] / 2.0, OUT_WH[1] / 2.0])


# ====================================================================== petals (gust)

class GustPetals:
    """Petals blown in through the door toward the camera: each petal spawns in the opening at
    the door plane and flies along a 3-D path toward the camera (grows, tumbles, drifts)."""

    def __init__(self, G, key, n, f_start, f_end, speed=(3.2, 5.0), size_m=(0.018, 0.028), burst=None,
                 swirl=0.0, near=False):
        r = core.rng("gust", key)
        self.G = G
        self.n = n
        self.f0 = r.uniform(f_start, f_end, n)
        if burst is not None:              # (f_a, f_b, share): a share of the petals arrive in the first gust
            b0, b1, share = burst
            nb = int(n * share)
            self.f0[:nb] = r.uniform(b0, b1, nb)
        zt = r.uniform(DZ1 - G.open_m - 0.02, DZ1 - 0.05, n)
        yt = r.uniform(0.15, DOOR_H - 0.1, n)
        self.P0 = np.stack([np.full(n, 0.25), yt, zt], 1)
        if near:      # big petals that pass right by the lens (out of focus)
            side = r.choice([-1.0, 1.0], n) * r.uniform(0.22, 0.48, n)
            tgt = np.stack([r.uniform(-2.78, -2.62, n), r.uniform(0.45, 1.45, n), 2.92 + side], 1)
        else:
            tgt = np.stack([r.uniform(-3.0, -2.2, n), r.uniform(0.2, 1.9, n), r.uniform(1.4, 4.2, n)], 1)
        self.swirl = swirl
        self.vel = (tgt - self.P0) / np.linalg.norm(tgt - self.P0, axis=1, keepdims=True) * r.uniform(*speed, n)[:, None]
        self.size = r.uniform(*size_m, n)
        self.rot0 = r.uniform(0, 2 * np.pi, (3, n))
        self.rotw = r.uniform(0.18, 0.45, (3, n)) * r.choice([-1, 1], (3, n))
        self.sway = r.uniform(0.04, 0.12, n)
        self.swp = r.uniform(0, 2 * np.pi, n)
        self.tone = r.normal(0, 0.03, n)
        self.outline = fx._petal_outline()
        self.cols = dict(front=C("#F7C9D4"), front_sh=C("#E79AB0"), back=C("#FBDDE4"), back_sh=C("#EBB0C2"))

    def draw(self, img, frame, zoom=1.0, focus=None, shake=(0.0, 0.0), gain=1.0):
        """Draw into an OUTPUT-space image (after view())."""
        G = self.G
        t = (float(core.hold_frame(frame, 1)) - self.f0) / core.FPS
        ok = t > 0
        if not ok.any():
            return img
        tt = np.where(ok, t, 0.0)
        P = self.P0 + self.vel * tt[:, None] * (1 - 0.12 * tt[:, None])
        P[:, 1] += -0.25 * tt ** 2 + self.sway * np.sin(5.0 * tt + self.swp)
        q, dep = G.cam.project(P)
        if self.swirl:                   # the gust curls: rotate about the opening centre in the picture
            c0 = G.open_center
            ang = self.swirl * tt * (1.0 + 0.6 * np.sin(self.swp))
            ca, sa = np.cos(ang), np.sin(ang)
            d0 = q - c0
            q = c0 + np.stack([d0[:, 0] * ca - d0[:, 1] * sa, d0[:, 0] * sa + d0[:, 1] * ca], 1)
        q = canvas_to_view(G, q, zoom, focus, shake)
        td = float(core.hold_frame(frame, 2))
        ang = self.rot0 + self.rotw * td
        Rm = fx._rot3(ang[0], ang[1], ang[2])
        pts3 = np.concatenate([self.outline, np.zeros((len(self.outline), 1))], 1)
        order = np.argsort(-dep)
        for i in order:
            if not ok[i] or dep[i] < 0.24:
                continue
            sz = G.cam.f * self.size[i] / dep[i] * zoom
            x, y = q[i]
            if x < -60 or y < -60 or x > OUT_WH[0] + 60 or y > OUT_WH[1] + 60:
                continue
            Ri = Rm[i]
            qq = pts3 @ Ri.T
            nrm = Ri[:, 2]
            front = nrm[2] >= 0
            lit = float(np.dot(nrm if front else -nrm, np.array([0.3, -0.6, 0.75]) / 1.0)) > 0.2
            col = self.cols["front" if front else "back"] if lit else self.cols["front_sh" if front else "back_sh"]
            col = np.clip(col * (1 + self.tone[i]), 0, 1)
            blur = max(0.0, (sz - 26.0) / 14.0) * 1.6
            fx._fill_poly_patch(img, qq[:, :2] * sz + [x, y], col, blur, alpha=0.95 * gain)
        return img


# ================================================================ robot layer helpers

def occlude_by_step(G: DoorSet, lay, bias=0.01):
    """Hide the parts of the robot that are behind the step (agari-gamachi) as seen by the
    painted camera: the boots of a robot standing on the doma, the shins of a seated one."""
    h, w = lay.rgba.shape[:2]
    ys, xs = np.mgrid[0:h, 0:w]
    px = xs.astype(np.float64) + lay.x0 + 0.5
    py = ys.astype(np.float64) + lay.y0 + 0.5
    a = lay.rgba[..., 3].astype(F32)
    sel = a > 0.002
    if not sel.any():
        return lay
    P, idx = G.surface_points(px[sel], py[sel])
    step = idx == 1
    if not step.any():
        return lay
    rig = DoorRig.__new__(DoorRig)
    rig.ox, rig.oz = lay.origin
    Q = rig.to_robot(P[step])
    d_step = lay.cam.depth_of(Q)
    d_rob = lay.depth[sel][step]
    hide = d_rob > d_step + bias
    m = np.zeros((h, w), F32)
    yy, xx = ys[sel][step][hide], xs[sel][step][hide]
    m[yy, xx] = 1.0
    m = cv2.GaussianBlur(m, (0, 0), 0.7)
    rg = lay.rgba.astype(F32)
    rg[..., 3] *= (1.0 - np.clip(m * 1.4, 0, 1))
    lay.rgba = rg.astype(np.float16)
    return lay


def rim_2d(lay, light_px, width=7.0, color="#FFD98A", strength=1.0, darken=0.0, dark_col="#4A4060"):
    """Comp-level backlight on a robot layer: darken toward a silhouette and add a gold rim on
    the edges that face `light_px` (canvas point of the light source, e.g. the open door)."""
    rg = lay.rgba.astype(F32)
    a = rg[..., 3]
    if a.max() <= 0 or (strength <= 0 and darken <= 0):
        return lay
    h, w = a.shape
    cx = lay.x0 + w * 0.5
    cy = lay.y0 + h * 0.5
    d = np.array([light_px[0] - cx, light_px[1] - cy], np.float64)
    d = d / max(np.linalg.norm(d), 1e-6)
    out = rg.copy()
    if darken > 0:
        out[..., :3] = out[..., :3] * (1 - darken) + C(dark_col) * darken * (0.65 + 0.35 * out[..., :3])
    if strength > 0:
        acc = np.zeros_like(a)
        for k, s in ((0.45, 0.6), (1.0, 1.0)):
            M = np.array([[1, 0, -d[0] * width * k], [0, 1, -d[1] * width * k]], np.float64)
            sh = cv2.warpAffine(a, M, (w, h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=0)
            acc = np.maximum(acc, np.clip(a - sh, 0, 1) * s)
        er = cv2.erode(a, np.ones((3, 3), np.uint8))
        edge = np.clip(a - er, 0, 1) * 0.35
        rim = np.clip(cv2.GaussianBlur(np.maximum(acc, edge * (acc > 0.05)), (0, 0), 1.0), 0, 1) * strength
        col = C(color)
        out[..., :3] = out[..., :3] + (col * 1.15 - out[..., :3]) * np.clip(rim, 0, 1)[..., None]
    lay.rgba = np.clip(out, 0, 1.2).astype(np.float16)
    lay.rim_glow = None
    return lay


def ortho_target(G, rig, P_bg, z_ahead=0.33, y=None):
    """Point in the rig's robot frame that the ORTHO robot camera shows exactly where the painted
    camera shows P_bg, at z_ahead m in front of the robot (for hands on the door handle)."""
    pp, _ = G.cam.project(np.asarray(P_bg, np.float64))
    yy = P_bg[1] if y is None else y
    dep = rig.cam.depth_of(np.array([0.0, yy, z_ahead]))
    return np.asarray(rig.cam.unproject(pp[0], pp[1], dep), np.float64)


# ================================================================ 2-D cel shapes (sleeve, glove)

def _ink_fill(canvas, polys, base, shade=None, shade_polys=None, rim=None, rim_polys=None, ink="#161C30",
              ink_w=2.0, mask_out=None):
    """Cel-paint polygons onto canvas: base fill, a hard-edged shade shape, a rim band, ink outline.
    mask_out (H,W) multiplies the alpha (e.g. to keep the shape behind a nearer object)."""
    Hc, Wc = canvas.shape[:2]
    m, bb = paint.poly_mask_local(polys, pad=6, clip_hw=(Hc, Wc))
    if m is None:
        return canvas
    x0, y0, x1, y1 = bb
    sub = canvas[y0:y1, x0:x1]
    mo = 1.0 if mask_out is None else mask_out[y0:y1, x0:x1]
    a = m * mo
    sub += (C(base) - sub) * a[..., None]
    if shade is not None and shade_polys:
        ms, bs = paint.poly_mask_local(shade_polys, pad=6, clip_hw=(Hc, Wc))
        if ms is not None:
            full = np.zeros((Hc, Wc), F32)
            full[bs[1]:bs[3], bs[0]:bs[2]] = ms
            sub += (C(shade) - sub) * (full[y0:y1, x0:x1] * a)[..., None]
    if rim is not None and rim_polys:
        mr, br_ = paint.line_mask_local(rim_polys, width=2.6, clip_hw=(Hc, Wc))
        if mr is not None:
            full = np.zeros((Hc, Wc), F32)
            full[br_[1]:br_[3], br_[0]:br_[2]] = mr
            sub += (C(rim) - sub) * (full[y0:y1, x0:x1] * a * 0.85)[..., None]
    if ink_w > 0:
        e = cv2.dilate(m, np.ones((3, 3), np.uint8)) - cv2.erode(m, np.ones((3, 3), np.uint8))
        e = np.clip(e * (ink_w / 2.0), 0, 1)
        e = cv2.GaussianBlur(e, (0, 0), 0.5)
        sub += (C(ink) - sub) * (np.clip(e, 0, 1) * (1.0 if mask_out is None else mo))[..., None]
    return canvas


def tube_polys(pts, widths):
    """Outline polygon of a tapered tube along a 2-D polyline + its lower half (for the cel shade)
    and the upper edge polyline (for the rim)."""
    P = np.asarray(pts, np.float64)
    Wd = np.asarray(widths, np.float64)
    d = np.gradient(P, axis=0)
    d /= np.maximum(np.linalg.norm(d, axis=1, keepdims=True), 1e-6)
    n = np.stack([-d[:, 1], d[:, 0]], 1)
    n[n[:, 1] < 0] *= -1                     # normals point down (image +y)
    lo = P + n * Wd[:, None] * 0.5
    hi = P - n * Wd[:, None] * 0.5
    outline = np.vstack([hi, lo[::-1]])
    shade = np.vstack([P + n * Wd[:, None] * 0.05, lo[::-1]])
    return outline, shade, hi


# ===================================================================== S06c climax helpers

def opening_mask(G, door_open):
    """Canvas mask (H,W) of the part of the doorway left open by door_left (the bright gap)."""
    Wc, Hc = G.canvas_wh
    z1 = DZ1
    z0 = DZ1 - G.open_m * float(door_open)
    if z1 - z0 < 1e-3:
        return np.zeros((Hc, Wc), F32)
    q, _ = G.cam.project(np.array([[0.0, 0.0, z1], [0.0, 0.0, z0], [0.0, DOOR_H, z0], [0.0, DOOR_H, z1]]))
    return paint.poly_mask((Hc, Wc), [q])


def rim_backlit(lay, bright_canvas, width=6.0, strength=1.0, color="#FFD98A", darken=0.0, dark_col="#3A3550",
                light_px=None):
    """Backlit silhouette: darken the robot toward dark_col and draw a CRISP gold rim on the edge
    pixels that sit in front of the bright opening (bright_canvas, canvas mask)."""
    rg = lay.rgba.astype(F32)
    a = rg[..., 3]
    h, w = a.shape
    out = rg.copy()
    if darken > 0:
        lum = out[..., :3].mean(-1, keepdims=True)
        out[..., :3] = out[..., :3] * (1 - darken) + C(dark_col) * (0.75 + 0.5 * lum) * darken
    if strength > 0:
        Hc, Wc = bright_canvas.shape
        x0, y0 = lay.x0, lay.y0
        br = np.zeros((h, w), F32)
        xa, ya, xb, yb = max(0, x0), max(0, y0), min(Wc, x0 + w), min(Hc, y0 + h)
        if xb > xa and yb > ya:
            br[ya - y0:yb - y0, xa - x0:xb - x0] = bright_canvas[ya:yb, xa:xb]
        k = max(3, int(round(width)) | 1)
        br = cv2.dilate(br, np.ones((k, k), np.uint8))
        er = cv2.erode(a, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))
        edge = np.clip(a - er, 0, 1)
        if light_px is not None:           # a little stronger on the side facing the light
            d = np.array([light_px[0] - (x0 + w * 0.5), light_px[1] - (y0 + h * 0.5)], np.float64)
            d /= max(np.linalg.norm(d), 1e-6)
            M = np.array([[1, 0, -d[0] * width], [0, 1, -d[1] * width]], np.float64)
            sh = cv2.warpAffine(a, M, (w, h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=0)
            edge = np.clip(edge * 0.7 + np.clip(a - sh, 0, 1) * 0.6, 0, 1)
        rim = np.clip(edge * br * strength, 0, 1)
        rim = cv2.GaussianBlur(rim, (0, 0), 0.45)
        core_ = np.clip((rim - 0.55) * 3.0, 0, 1)
        col = C(color)
        out[..., :3] = out[..., :3] + (col * 1.1 - out[..., :3]) * rim[..., None]
        out[..., :3] = out[..., :3] + (C("#FFF4D2") - out[..., :3]) * (core_ * 0.6)[..., None]
    lay.rgba = np.clip(out, 0, 1.2).astype(np.float16)
    return lay


def ray_fan(source, center, n_rays=7, phase=0.4, reach=0.30, steps=28, scale=0.5, falloff=1100.0):
    """Soft radial god-rays (H,W): `source` (bright gap minus occluders) smeared outward from
    `center`, broken into n_rays broad rays.  Output space; computed at `scale` resolution."""
    H, W = source.shape
    sw, sh = max(8, int(W * scale)), max(8, int(H * scale))
    s = cv2.resize(source.astype(F32), (sw, sh), interpolation=cv2.INTER_AREA)
    cx, cy = center[0] * scale, center[1] * scale
    yy, xx = np.mgrid[0:sh, 0:sw].astype(F32)
    th = np.arctan2(yy - cy, xx - cx)
    stripes = (0.5 + 0.5 * np.cos(n_rays * th + phase)) ** 1.6
    acc = np.zeros_like(s)
    wsum = 0.0
    for i in range(steps):
        k = 1.0 - (1.0 - reach) * i / (steps - 1)        # sample nearer the centre = rays grow outward
        M = np.array([[k, 0, cx * (1 - k)], [0, k, cy * (1 - k)]], np.float64)
        acc += cv2.warpAffine(s, M, (sw, sh), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP,
                              borderMode=cv2.BORDER_CONSTANT) * (0.97 ** i)
        wsum += 0.97 ** i
    acc /= wsum
    r = np.hypot(xx - cx, yy - cy) / scale
    acc = acc * (0.45 + 0.55 * stripes) * np.exp(-r / falloff)
    acc = cv2.GaussianBlur(acc, (0, 0), 3.0)
    return cv2.resize(acc, (W, H), interpolation=cv2.INTER_LINEAR)
