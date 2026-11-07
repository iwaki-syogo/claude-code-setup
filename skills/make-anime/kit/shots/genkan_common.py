"""genkan_common.py - shared helpers for every shot set inside the genkan (entrance hall).

Owner: the S03/S04 shot agent.  Re-used by S05a, S06a-c, S08b-c: import, don't copy.
Everything is a pure function of its arguments (deterministic) and nothing here writes files.
The background layers, layout.json, lib/robot.py and lib/fx.py are read at call time, so a
re-render always picks up whatever the background / robot owners have published.

TWO WORLDS
----------
* BG world (tools/bg_genkan.py, cache/bg/genkan_morning/layout.json): metres, X toward the
  door wall (door wall at X=0, image right), Y up, Z into the picture.  The painter's camera
  uses right = cross(up, forward), i.e. this frame is LEFT-handed.
* Robot world (lib/robot.py): right-handed, robot root at the origin.
  `Rig.to_robot(P) = (P.x - ox, P.y, -(P.z - oz))` with (ox, oz) = where the robot sits.
  Mirroring Z is what makes the two agree; a direction (e.g. the light) maps the same way
  without the offset (`bg_dir_to_robot`).

THE ROBOT CAMERA
----------------
The background is a pinhole camera (f=1550), the robot renderer is orthographic.  `Rig` fits an
orthographic camera to the pinhole one at the robot: view direction = the real ray from the
BG camera to the robot's chest, scale = least-squares fit over points of the robot's volume,
and the seat contact point (barrel bottom on the step) lands exactly on its BG pixel.

ONE FRAME (canvas = the 2304x1296 painting; the S03 view is its centred 1920x1080 crop)
--------------------------------------------------------------------------------------
    G    = genkan()                                  # layers + layout, cached per process
    rig  = Rig(G)                                    # robot placement + fitted camera
    pose = rig.seated_pose(look_bg=G.near_door_point())
    lay  = rig.render(pose, sun_travel=G.sun_dir, face=R.Face(), drawing_index=0)
    can  = compose(G, robot=lay)                     # documented order, canvas RGB
    out  = view(G, can, zoom=1.0)                    # camera: zoom / focus / pan -> 1920x1080
    out  = fx.finish(out, 'spring_morning', global_frame)     # always the last step

compose() order (layout.json 'compose_order'):
    window view -> door glass -> room (shade/sun by sun_mask x (1 - robot cast shadow))
    -> slip -> contact shadow -> ROBOT (+ eye glow) -> light shafts (add) -> foreground
Hooks let a shot paint into the stack without copying it: outside_hook (things seen through
the glass: rain, snow, leaves), room_hook (paint on the room: ivy, clock hands, dust film),
robot_hook (adjust the robot layer), air_hook (dust motes, after the shafts).

ROBOT LAYERS ARE CACHEABLE
--------------------------
`RobotLayer` is a bbox crop (rgba, emissive, cast shadow) - small enough to keep one per
drawing index in memory and to pickle into worker processes.  Holds reuse the same object, so
they are pixel-static.  `prerender(fn, jobs, workers)` renders the unique drawings of a shot in
a process pool before the frame pass.

PARALLEL RENDERS (the background owner may rewrite cache/bg/ while you render)
-----------------------------------------------------------------------------
Load the set once in the parent (`G = genkan()`) and hand it to every worker with
`initializer=install_genkan, initargs=(G,)` (core.render_video / render_frames / prerender), so
all frames of one render see the same painting.  For a moving sun use
`tools.bg_genkan.sun_patches(make_camera(), G.face_id, G.glass_polys, travel_dir)` on that
snapshot instead of `sun_mask_for` (which re-reads the cache).  See shots/s04.py.

CAST SHADOW / CONTACT
---------------------
Rig.render(..., shadow=True) also returns the robot's shadow on the set (RobotLayer.shadow): the
robot is rendered once more from the light (ortho, alpha + depth, ss=1) and every BG pixel's
surface point (BG-camera rays traced into Genkan.boxes(): doma, step + riser, back wall, shoe
cabinet, end wall, door wall) is depth-tested in light space.  compose() uses it to block the
sun: room = lerp(room_shade, room_sun, sun_mask * (1 - shadow)) -> the shadow is the painter's
own shade colour.  Rig.contact_shadow() adds the soft AO under the barrel / at the step edge.
"""
from __future__ import annotations

import math
import os
import sys
from dataclasses import dataclass, replace, field
from typing import Callable, Optional, Sequence

import numpy as np
import cv2

P_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if P_ROOT not in sys.path:
    sys.path.insert(0, P_ROOT)

from lib import core, paint, fx  # noqa: E402
from lib import robot as R  # noqa: E402

F32 = np.float32
C = core.hex_rgb
BG_NAME = "genkan_morning"
OUT_WH = (core.W, core.H)

# colours (BIBLE colour script, spring morning)
SUN_KEY = "#FFF1C9"
SHADOW_BLUE = "#6F7FA8"
SHAFT_RGB = C("#FFE7B8")
AO_TINT = np.array([0.60, 0.62, 0.80], F32)      # contact / ambient-occlusion multiply (blue-violet)


def smooth(e0, e1, x):
    return core.smoothstep(e0, e1, x).astype(F32)


def _norm(v):
    v = np.asarray(v, np.float64)
    return v / max(np.linalg.norm(v), 1e-12)


# =========================================================================== BG camera

class PerspCam:
    """The background painter's pinhole camera, rebuilt from layout.json['camera']."""

    def __init__(self, d):
        self.pos = np.asarray(d["pos"], np.float64)
        self.F = np.asarray(d["F"], np.float64)
        self.R = np.asarray(d["R"], np.float64)
        self.U = np.asarray(d["U"], np.float64)
        self.f, self.cx, self.cy = float(d["f"]), float(d["cx"]), float(d["cy"])

    def project(self, P):
        """World point(s) (...,3) -> canvas px (...,2), depth (...)."""
        P = np.asarray(P, np.float64)
        d = P - self.pos
        z = np.maximum(d @ self.F, 1e-6)
        x = self.cx + self.f * (d @ self.R) / z
        y = self.cy - self.f * (d @ self.U) / z
        return np.stack([x, y], -1), z

    def rays(self, px, py):
        """Ray directions (not normalised, forward component = 1) through canvas px."""
        px = np.asarray(px, np.float64)
        py = np.asarray(py, np.float64)
        return (self.F + self.R * ((px - self.cx) / self.f)[..., None]
                - self.U * ((py - self.cy) / self.f)[..., None])


def trace_boxes(origin, dirs, boxes):
    """First hit of rays (origin (3,), dirs (...,3)) with axis-aligned boxes.
    Returns (t (...), box index (...) or -1).  P = origin + t * dirs."""
    O = np.asarray(origin, np.float64)
    D = np.asarray(dirs, np.float64)
    inv = 1.0 / np.where(np.abs(D) < 1e-12, 1e-12, D)
    best = np.full(D.shape[:-1], np.inf)
    idx = np.full(D.shape[:-1], -1, np.int32)
    for k, b in enumerate(boxes):
        lo = np.asarray(b[:3], np.float64)
        hi = np.asarray(b[3:], np.float64)
        ta = (lo - O) * inv
        tb = (hi - O) * inv
        tmin = np.minimum(ta, tb).max(-1)
        tmax = np.maximum(ta, tb).min(-1)
        hit = (tmax >= np.maximum(tmin, 0.0)) & (tmin > 1e-6)
        t = np.where(hit, tmin, np.inf)
        better = t < best
        best = np.where(better, t, best)
        idx = np.where(better, k, idx)
    return best, idx


# ============================================================================ the set

class Genkan:
    """Cached BG layers + geometry of the genkan.  Use genkan() to get the per-process one."""

    def __init__(self, name=BG_NAME):
        self.name = name
        self.L = _load_layers_safely(name)
        lay = self.L["layout"]
        self.layout = lay
        self.cam = PerspCam(lay["camera"])
        self.canvas_wh = tuple(int(v) for v in lay.get("canvas", (2304, 1296)))
        self.crop = tuple(float(v) for v in lay.get("s03_crop", (192, 108, 1920, 1080)))
        g = lay.get("geometry", {})
        self.XS = float(g.get("XS", -1.40))
        self.XB = float(g.get("XB", -2.50))
        self.ZE = float(g.get("ZE", 5.0))
        self.step_h = float(lay.get("step_height_m", 0.30))
        dz = g.get("door_z", [1.70, 3.50])
        self.door_z = (float(dz[0]), float(dz[1]))
        self.door_h = float(g.get("door_h", 1.80))
        cab = g.get("cabinet", dict(z0=2.0, z1=3.1, depth=0.36, top=0.94))
        self.cab = {k: float(v) for k, v in cab.items()}
        win = g.get("window", dict(z0=2.2, z1=2.98, y0=1.1, y1=1.5))
        self.win = {k: float(v) for k, v in win.items()}
        self.seat = np.asarray(lay.get("seat_world_m", (-1.55, 0.30, 2.60)), np.float64)
        self.sun_dir = _norm(lay.get("light_dir_world", (-1.0, -0.5, -0.22)))   # light TRAVELS
        self.clock_px = np.asarray(lay.get("clock_point", (509.7, 365.6)), np.float64)
        self.slip_px = np.asarray(lay.get("slip_point", (475.9, 377.2)), np.float64)
        self.window_quad = np.asarray(lay.get("window_quad", [[365, 300], [601, 317], [601, 173], [365, 119]]),
                                      np.float64)
        self.glass_polys = [(n, np.asarray(q, np.float64)) for n, q in lay.get("door_glass_polys_world", [])]
        Hc, Wc = self.canvas_wh[1], self.canvas_wh[0]
        fid = self.L.get("face_id")
        self.face_id = (np.round(fid * 255).astype(np.uint8) if fid is not None and fid.ndim == 2
                        else np.zeros((Hc, Wc), np.uint8))

    # --- geometry -------------------------------------------------------------------
    def boxes(self):
        """Axis-aligned boxes (bg world) of the surfaces that can receive a shadow."""
        XS, XB, ZE, h = self.XS, self.XB, self.ZE, self.step_h
        c = self.cab
        return [
            (XS, -2.0, -6.0, 0.0, 0.0, ZE),                         # 0 doma (concrete) floor
            (XB, -2.0, -6.0, XS, h, ZE),                            # 1 step top + riser face (X=XS)
            (XB - 2.0, -2.0, -6.0, XB, 4.0, ZE),                    # 2 back wall
            (XB, h, c["z0"], XB + c["depth"], c["top"], c["z1"]),   # 3 shoe cabinet
            (-6.0, -2.0, ZE, 6.0, 6.0, ZE + 2.0),                   # 4 far end wall
            (0.0, -2.0, -6.0, 2.0, 6.0, ZE),                        # 5 door wall
        ]

    def surface_points(self, px, py):
        """World point (bg) seen at canvas px (arrays) + box index (-1 = none)."""
        D = self.cam.rays(px, py)
        t, idx = trace_boxes(self.cam.pos, D, self.boxes())
        P = self.cam.pos + D * np.where(np.isfinite(t), t, 0.0)[..., None]
        return P, idx

    def near_door_point(self, y=1.05):
        """A point on the near sliding panel's glass (what the waiting robot stares at)."""
        z0, z1 = self.door_z
        return np.array([-0.02, y, z0 + 0.25 * (z1 - z0)])

    def clock_world(self):
        """3-D centre of the table clock, back-projected from clock_point onto the plane
        X = XB + 0.16 (where bg_genkan puts it)."""
        x = self.XB + 0.16
        D = self.cam.rays(self.clock_px[0], self.clock_px[1])
        t = (x - self.cam.pos[0]) / D[0]
        return self.cam.pos + D * t

    def s03_center(self):
        x, y, w, h = self.crop
        return np.array([x + w / 2.0, y + h / 2.0])

    def canvas_to_view(self, pts, zoom=1.0, focus=None, pan=(0.0, 0.0)):
        """Canvas px -> output px for the same camera as view()."""
        c = _view_center(self, zoom, focus, pan)
        p = np.asarray(pts, np.float64)
        return (p - c) * zoom + np.array([OUT_WH[0] / 2.0, OUT_WH[1] / 2.0])


_GENKAN = {}
REQUIRED_LAYERS = ("room_shade", "room_sun", "sun_mask", "shafts", "door_glow")


def _load_layers_safely(name, tries=8, wait=1.5):
    """paint.load_layers, retried: the background owner may be rewriting the cache while a
    shot loads it (a half-written PNG reads as None / raises)."""
    import time as _t
    last = None
    for _ in range(tries):
        try:
            L = paint.load_layers(name)
            if "layout" in L and all(L.get(k) is not None for k in REQUIRED_LAYERS):
                return L
            last = RuntimeError(f"incomplete cache {name}: {sorted(k for k in L)}")
        except Exception as e:      # noqa: BLE001 - retry any read error
            last = e
        _t.sleep(wait)
    raise RuntimeError(f"could not load cache/bg/{name}: {last}")


def genkan(name=BG_NAME, reload=False) -> Genkan:
    if reload or name not in _GENKAN:
        _GENKAN[name] = Genkan(name)
    return _GENKAN[name]


def install_genkan(G: Genkan):
    """Worker initializer helper: use the parent's snapshot of the set, so every frame of one
    render sees the same background even if the cache is rewritten meanwhile."""
    _GENKAN[G.name] = G


# ===================================================================== robot placement

def bg_dir_to_robot(d):
    d = np.asarray(d, np.float64)
    return np.array([d[0], d[1], -d[2]])


def robot_light(sun_travel_bg, base: Optional[R.Light] = None, **over):
    """R.Light whose key comes from where the BG light comes from.  sun_travel_bg = the
    direction the light TRAVELS in the BG world (layout 'light_dir_world')."""
    base = base or R.light_spring()
    toward = -_norm(bg_dir_to_robot(sun_travel_bg))
    kw = dict(direction=tuple(float(v) for v in toward))
    kw.update(over)
    return replace(base, **kw)


@dataclass
class RobotLayer:
    """One finished robot drawing, cropped to its bbox (canvas px)."""
    x0: int
    y0: int
    rgba: np.ndarray            # (h,w,4) straight alpha, float16
    emissive: np.ndarray        # (h,w,3) additive glow, float16
    shadow: Optional[np.ndarray] = None   # cast shadow on the set (sh_h, sh_w) 0..1, float16
    sx0: int = 0
    sy0: int = 0
    anchors: dict = field(default_factory=dict)   # canvas px
    depth: Optional[np.ndarray] = None    # (h,w) float32 robot-camera depth (+inf = empty), keep_depth=True

    def full(self, wh):
        """Expand to full canvas arrays: (rgba (H,W,4), emissive (H,W,3), shadow (H,W))."""
        W, H = wh
        rgba = np.zeros((H, W, 4), F32)
        emi = np.zeros((H, W, 3), F32)
        _paste(rgba, self.rgba, self.x0, self.y0)
        _paste(emi, self.emissive, self.x0, self.y0)
        sh = np.zeros((H, W), F32)
        if self.shadow is not None:
            _paste(sh, self.shadow, self.sx0, self.sy0)
        return rgba, emi, sh


def _paste(dst, src, x0, y0):
    h, w = src.shape[:2]
    H, W = dst.shape[:2]
    xa, ya, xb, yb = max(0, x0), max(0, y0), min(W, x0 + w), min(H, y0 + h)
    if xb > xa and yb > ya:
        dst[ya:yb, xa:xb] = src[ya - y0:yb - y0, xa - x0:xb - x0]


class Rig:
    """Where and how the robot sits in the genkan, and the orthographic camera that matches
    the background's pinhole camera at that spot.

    origin_bg: (x, z) of the robot root in the BG world (default: layout seat_world_m nudged
    `door_nudge` m toward the door so the shins hang just clear of the riser when the body is
    turned toward the near door panel)."""

    def __init__(self, G: Genkan, origin_bg=None, door_nudge=0.025, chest_h=0.62):
        self.G = G
        if origin_bg is None:
            origin_bg = (G.seat[0] + door_nudge, G.seat[2])
        self.ox, self.oz = float(origin_bg[0]), float(origin_bg[1])
        h = G.step_h
        C3 = np.array([self.ox, h + chest_h - 0.30, self.oz])
        back = bg_dir_to_robot(_norm(G.cam.pos - C3))
        yaw = math.degrees(math.atan2(back[0], back[2]))
        pitch = math.degrees(math.asin(float(np.clip(back[1], -1, 1))))
        anchor = np.array([self.ox, h, self.oz])
        cpx, _ = G.cam.project(anchor)
        cam0 = R.Camera(scale=1.0, target=(0.0, h, 0.0), center=(0.0, 0.0), size=G.canvas_wh, yaw=yaw, pitch=pitch)
        # least-squares scale over the robot's volume (seated: 0..1.25 m high, +-0.35 m around)
        gx, gy, gz = np.meshgrid(np.linspace(-0.3, 0.4, 5), np.linspace(0.05, 1.25, 7), np.linspace(-0.35, 0.35, 5),
                                 indexing="ij")
        Pbg = np.stack([self.ox + gx.ravel(), gy.ravel(), self.oz + gz.ravel()], 1)
        pp, _ = G.cam.project(Pbg)
        q = cam0.project(self.to_robot(Pbg))
        dpp = pp - cpx
        scale = float((dpp * q).sum() / max((q * q).sum(), 1e-9))
        self.cam = R.Camera(scale=scale, target=(0.0, h, 0.0), center=(float(cpx[0]), float(cpx[1])),
                            size=G.canvas_wh, yaw=yaw, pitch=pitch)
        err = np.linalg.norm(self.cam.project(self.to_robot(Pbg)) - pp, axis=1)
        self.fit_err_px = (float(err.mean()), float(err.max()))
        self.yaw, self.pitch, self.scale = yaw, pitch, scale

    def camera_at(self, anchor_q, up=0.32, half=0.35, height=1.2):
        """Orthographic camera fitted to the BG camera around robot-world point `anchor_q`
        (exact there): use the point that carries the robot's weight (seat on the step, the
        feet on the doma) so a robot that moves across the set stays planted.  The default Rig
        camera equals camera_at((0, step_h, 0)) up to the sample volume."""
        G = self.G
        A = np.asarray(anchor_q, np.float64)
        A_bg = self.to_bg(A)
        back = bg_dir_to_robot(_norm(G.cam.pos - (A_bg + np.array([0.0, up, 0.0]))))
        yaw = math.degrees(math.atan2(back[0], back[2]))
        pitch = math.degrees(math.asin(float(np.clip(back[1], -1, 1))))
        cpx, _ = G.cam.project(A_bg)
        cam0 = R.Camera(scale=1.0, target=tuple(A), center=(0.0, 0.0), size=G.canvas_wh, yaw=yaw, pitch=pitch)
        gx, gy, gz = np.meshgrid(np.linspace(-half, half, 5), np.linspace(0.0, height, 7), np.linspace(-half, half, 5),
                                 indexing="ij")
        Q = np.stack([A[0] + gx.ravel(), A[1] + gy.ravel(), A[2] + gz.ravel()], 1)
        pp, _ = G.cam.project(self.to_bg(Q))
        q = cam0.project(Q)
        scale = float(((pp - cpx) * q).sum() / max((q * q).sum(), 1e-9))
        return R.Camera(scale=scale, target=tuple(float(v) for v in A), center=(float(cpx[0]), float(cpx[1])),
                        size=G.canvas_wh, yaw=yaw, pitch=pitch)

    # --- frames -------------------------------------------------------------------------
    def to_robot(self, P):
        P = np.asarray(P, np.float64)
        return np.stack([P[..., 0] - self.ox, P[..., 1], -(P[..., 2] - self.oz)], -1)

    def to_bg(self, Q):
        Q = np.asarray(Q, np.float64)
        return np.stack([Q[..., 0] + self.ox, Q[..., 1], self.oz - Q[..., 2]], -1)

    def project_robot_point(self, Q):
        """Robot-world point -> canvas px through the fitted ortho camera."""
        return self.cam.project(np.asarray(Q, np.float64))

    def facing_yaw(self, look_bg):
        """Root yaw (robot convention, degrees) that turns the body toward a BG point."""
        d = self.to_robot(np.asarray(look_bg, np.float64))
        return math.degrees(math.atan2(d[0], d[2]))

    def seated_pose(self, look_bg=None, body_yaw=None, look_amount=1.0, step_height=None):
        """pose_sit_step on the agari-gamachi, body turned toward look_bg (BG point; default
        the near door panel), head looking at it.  Returns an R.Pose."""
        G = self.G
        look_bg = G.near_door_point() if look_bg is None else look_bg
        p = R.pose_sit_step(G.step_h if step_height is None else step_height)
        yaw = self.facing_yaw(look_bg) if body_yaw is None else body_yaw
        p.root_rot = (yaw, p.root_rot[1], p.root_rot[2])
        if look_amount > 0:
            p.look_at(self.to_robot(look_bg), amount=look_amount)
        return p

    # --- rendering ----------------------------------------------------------------------
    def render(self, pose, sun_travel=None, light: Optional[R.Light] = None, face=None, sec=None, props=(),
               overgrowth=0.0, nest=0.0, drawing_index=0, shadow=True, shadow_res=0.5, line_scale=1.0,
               keep_depth=False, cam: Optional[R.Camera] = None):
        """Render one robot drawing in canvas px + its cast shadow on the set.
        Returns a RobotLayer (float16 crops).  keep_depth=True also keeps the depth crop (to put
        particles / props in front of or behind the robot: compare with self.cam.depth_of)."""
        G = self.G
        sun_travel = G.sun_dir if sun_travel is None else sun_travel
        light = light or robot_light(sun_travel)
        fr = R.render(pose, self.cam if cam is None else cam, light, face=face, sec=sec, props=props,
                      overgrowth=overgrowth, nest=nest, drawing_index=drawing_index, line_scale=line_scale)
        x0, y0, x1, y1 = fr.bbox
        if x1 <= x0 or y1 <= y0:
            x0, y0, x1, y1 = 0, 0, 1, 1
        anchors = {k: (np.asarray(v).tolist() if not isinstance(v, float) else v) for k, v in fr.anchors.items()}
        lay = RobotLayer(int(x0), int(y0), fr.rgba[y0:y1, x0:x1].astype(np.float16),
                         fr.emissive[y0:y1, x0:x1].astype(np.float16), anchors=anchors)
        if keep_depth:
            lay.depth = fr.depth[y0:y1, x0:x1].astype(np.float32)
        del fr
        if shadow:
            sh, sx0, sy0 = self.cast_shadow(pose, light, face=face, sec=sec, props=props, overgrowth=overgrowth,
                                            nest=nest, sun_travel=sun_travel, res=shadow_res)
            lay.shadow, lay.sx0, lay.sy0 = (sh.astype(np.float16) if sh is not None else None), sx0, sy0
        return lay

    def light_camera(self, light, px_per_m=380.0, half=1.5):
        Ld = _norm(light.direction)              # robot world, toward the light
        yaw = math.degrees(math.atan2(Ld[0], Ld[2]))
        pitch = math.degrees(math.asin(float(np.clip(Ld[1], -1, 1))))
        n = int(2 * half * px_per_m)
        return R.Camera(scale=px_per_m, target=(0.0, 0.62, 0.0), center=(n / 2.0, n / 2.0), size=(n, n),
                        yaw=yaw, pitch=pitch)

    def cast_shadow(self, pose, light, face=None, sec=None, props=(), overgrowth=0.0, nest=0.0, sun_travel=None,
                    res=0.5, bias=0.03):
        """Shadow of the robot on the set's surfaces, as seen by the BG camera.
        Renders the robot from the light (orthographic, alpha + depth), traces the BG camera
        rays to the room's boxes and depth-tests those points in light space.
        Returns (mask (h,w) 0..1, x0, y0) - a crop of the canvas."""
        G = self.G
        lc = self.light_camera(light)
        fl = R.render(pose, lc, replace(light, cast=False), face=face, sec=sec, props=props, overgrowth=overgrowth,
                      nest=nest, drawing_index=0, ss=1)
        A = fl.alpha.astype(F32)
        D = np.where(np.isfinite(fl.depth), fl.depth, 1e6).astype(F32)
        if A.max() <= 0:
            return None, 0, 0
        travel = _norm(sun_travel if sun_travel is not None else G.sun_dir)
        # where can the shadow land?  march the robot's bbox corners along the light
        cs = np.array([[x, y, z] for x in (-0.45, 0.45) for y in (0.0, 1.35) for z in (-0.45, 0.45)])
        cb = self.to_bg(cs)
        hits = []
        for p in cb:
            tt, ii = trace_boxes(p, travel[None, :], G.boxes())
            if np.isfinite(tt[0]):
                hits.append(p + travel * tt[0])
            hits.append(p)
        hp, _ = G.cam.project(np.array(hits))
        Wc, Hc = G.canvas_wh
        m = 24
        x0 = int(max(0, np.floor(hp[:, 0].min()) - m))
        y0 = int(max(0, np.floor(hp[:, 1].min()) - m))
        x1 = int(min(Wc, np.ceil(hp[:, 0].max()) + m))
        y1 = int(min(Hc, np.ceil(hp[:, 1].max()) + m))
        if x1 - x0 < 4 or y1 - y0 < 4:
            return None, 0, 0
        k = max(1, int(round(1.0 / res)))
        xs = np.arange(x0, x1, k, dtype=np.float64) + 0.5 * k
        ys = np.arange(y0, y1, k, dtype=np.float64) + 0.5 * k
        PX, PY = np.meshgrid(xs, ys)
        Pbg, bidx = G.surface_points(PX, PY)
        ok = bidx >= 0
        Q = self.to_robot(Pbg)
        uv = lc.project(Q)
        dep = lc.depth_of(Q)
        u = uv[..., 0].astype(F32) - 0.5
        v = uv[..., 1].astype(F32) - 0.5
        a = cv2.remap(A, u, v, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=0)
        # conservative depth: min over a 3x3 neighbourhood of the light-view depth
        Dm = cv2.erode(D, np.ones((3, 3), np.uint8))
        dr = cv2.remap(Dm, u, v, cv2.INTER_NEAREST, borderMode=cv2.BORDER_CONSTANT, borderValue=1e6)
        sh = a * (dep > dr + bias) * ok
        sh = sh.astype(F32)
        # soft-but-designed edge: small blur, then a gentle smoothstep
        sh = cv2.GaussianBlur(sh, (0, 0), 1.1)
        sh = smooth(0.28, 0.72, sh)
        full = cv2.resize(sh, (len(xs) * k, len(ys) * k), interpolation=cv2.INTER_LINEAR)
        full = cv2.GaussianBlur(full, (0, 0), 1.2)
        full = full[: y1 - y0, : x1 - x0]
        return np.clip(full, 0, 1).astype(F32), x0, y0

    def contact_shadow(self, strength=1.0, seat_r=0.19, feet=True):
        """Ambient-occlusion under the robot (canvas (H,W) 0..1): a soft pool under the
        barrel on the step top, a dark seam where the thighs cross the step edge, and a
        faint pool on the doma under the dangling feet."""
        G = self.G
        Wc, Hc = G.canvas_wh
        out = np.zeros((Hc, Wc), F32)
        h = G.step_h
        tt = np.linspace(0, 2 * np.pi, 40, endpoint=False)

        def disk(cx, cz, rx, rz, y, blur, amt, ang=0.0):
            ca, sa = math.cos(ang), math.sin(ang)
            pts = np.stack([cx + rx * np.cos(tt) * ca - rz * np.sin(tt) * sa, np.full_like(tt, y),
                            cz + rx * np.cos(tt) * sa + rz * np.sin(tt) * ca], 1)
            q, _ = G.cam.project(pts)
            mk, bb = paint.poly_mask_local([q], pad=int(3 * blur) + 4, clip_hw=(Hc, Wc))
            if mk is None:
                return
            mk = cv2.GaussianBlur(mk, (0, 0), blur)
            x0, y0, x1, y1 = bb
            out[y0:y1, x0:x1] = np.maximum(out[y0:y1, x0:x1], mk * amt)

        # pool under the barrel (slightly toward the back, where the barrel's rim meets the boards)
        disk(self.ox - 0.01, self.oz, seat_r, seat_r * 1.05, h, 9.0, 0.55)
        disk(self.ox - 0.01, self.oz, seat_r * 0.72, seat_r * 0.8, h, 5.0, 0.75)
        # seam on the step edge under the thighs: a short band on the kamachi face just below the edge
        zc = self.oz
        q, _ = G.cam.project(np.array([[G.XS + 0.002, h - 0.004, zc - 0.17], [G.XS + 0.002, h - 0.004, zc + 0.16],
                                       [G.XS + 0.002, h - 0.075, zc + 0.15], [G.XS + 0.002, h - 0.075, zc - 0.16]]))
        mk, bb = paint.poly_mask_local([q], pad=12, clip_hw=(Hc, Wc))
        if mk is not None:
            mk = cv2.GaussianBlur(mk, (0, 0), 5.0)
            x0, y0, x1, y1 = bb
            out[y0:y1, x0:x1] = np.maximum(out[y0:y1, x0:x1], mk * 0.55)
        if feet:
            disk(G.XS + 0.17, self.oz, 0.20, 0.24, 0.0, 16.0, 0.20)
        return np.clip(out * strength, 0, 1)


# ================================================================== composing a frame

def lerp_room(G, sun_mask, robot_shadow=None, sun_strength=1.0):
    """Room RGBA = lerp(room_shade, room_sun, sun_mask * sun_strength * (1 - robot shadow))."""
    L = G.L
    sm = sun_mask * sun_strength
    if robot_shadow is not None:
        sm = sm * (1.0 - robot_shadow)
    room = L["room_shade"].copy()
    room[..., :3] += (L["room_sun"][..., :3] - room[..., :3]) * sm[..., None]
    return room


def compose(G: Genkan, robot: Optional[RobotLayer] = None, sun_mask=None, shafts=None, shafts_amt=0.22,
            sun_strength=1.0, window=None, glass=None, contact=None, contact_amt=1.0, glow=0.30,
            fg=True, outside_hook: Optional[Callable] = None, room_hook: Optional[Callable] = None,
            robot_hook: Optional[Callable] = None, air_hook: Optional[Callable] = None,
            sky_rgb=SUN_KEY, slip=None):
    """Canvas-size RGB (float32) in the documented order (see module docstring).
    window: RGBA layer for the small window (default the cached spring view).
    glass: RGBA layer for the door glass (default the cached morning glow).
    slip: RGBA layer for the delivery slip (default the cached one).
    contact: (H,W) AO mask (e.g. Rig.contact_shadow()) multiplied in blue-violet before the robot.
    Hooks: outside_hook(canvas) after the glass; room_hook(room_rgba) before the room goes on;
    robot_hook(rgba, emissive) -> (rgba, emissive); air_hook(canvas) after the shafts."""
    L = G.L
    Wc, Hc = G.canvas_wh
    canvas = np.empty((Hc, Wc, 3), F32)
    canvas[...] = C(sky_rgb)
    win = L["window_spring"] if window is None else window
    canvas = core.over(canvas, win)
    canvas = core.over(canvas, L["door_glow"] if glass is None else glass)
    if outside_hook is not None:
        canvas = outside_hook(canvas)
    sm = L["sun_mask"] if sun_mask is None else sun_mask
    rob_rgba = rob_emi = rob_sh = None
    if robot is not None:
        rob_rgba, rob_emi, rob_sh = robot.full(G.canvas_wh)
    room = lerp_room(G, sm, rob_sh, sun_strength)
    if room_hook is not None:
        room = room_hook(room)
    canvas = core.over(canvas, room)
    slip = L.get("slip") if slip is None else slip
    if slip is not None:
        canvas = core.over(canvas, slip)
    if contact is not None:
        a = (contact * contact_amt)[..., None]
        canvas = canvas * (1.0 - a * (1.0 - AO_TINT))
    if rob_rgba is not None:
        if robot_hook is not None:
            rob_rgba, rob_emi = robot_hook(rob_rgba, rob_emi)
        a = rob_rgba[..., 3:4]
        canvas = canvas * (1 - a) + rob_rgba[..., :3] * a
    shf = L["shafts"] if shafts is None else shafts
    if shafts_amt > 0 and shf is not None:
        canvas = canvas + (shf * shafts_amt)[..., None] * SHAFT_RGB
    if rob_emi is not None and glow > 0:
        canvas = add_glow(canvas, rob_emi, glow)
    if air_hook is not None:
        canvas = air_hook(canvas)
    if fg and "fg" in L:
        canvas = core.over(canvas, L["fg"])
    return np.clip(canvas, 0, 1).astype(F32)


def add_glow(canvas, emissive, amount=0.30, core_gain=0.12):
    """Eye-lamp glow: the emissive core plus two soft halos (computed only around the lamps)."""
    m = emissive.max(-1)
    ys, xs = np.nonzero(m > 1e-4)
    if len(ys) == 0:
        return canvas
    pad = 60
    y0, y1 = max(0, ys.min() - pad), min(canvas.shape[0], ys.max() + pad)
    x0, x1 = max(0, xs.min() - pad), min(canvas.shape[1], xs.max() + pad)
    e = emissive[y0:y1, x0:x1]
    halo = cv2.GaussianBlur(e, (0, 0), 5.0) * 0.6 + cv2.GaussianBlur(e, (0, 0), 16.0) * 0.4
    canvas[y0:y1, x0:x1] += e * core_gain + halo * amount
    return canvas


def _view_center(G, zoom, focus, pan):
    c0 = G.s03_center()
    if focus is None:
        c = c0.copy()
    else:
        f = np.asarray(focus, np.float64)
        c = f - (f - c0) / zoom
    return c + np.asarray(pan, np.float64)


def view(G: Genkan, canvas, zoom=1.0, focus=None, pan=(0.0, 0.0)):
    """Camera on the canvas: zoom 1.0 = the S03 framing.  focus = canvas point that stays put
    while zooming (default: the frame centre); pan = extra canvas-px offset of the centre."""
    c = _view_center(G, zoom, focus, pan)
    return core.view_crop(canvas, c[0], c[1], zoom, OUT_WH)


# ======================================================================== small helpers

def shaft_light_mask(G, shafts=None):
    s = G.L["shafts"] if shafts is None else shafts
    mx = float(s.max()) if s is not None else 0.0
    return np.clip(s / max(mx, 1e-4), 0, 1) if s is not None else None


def dust_region(G):
    """Canvas region for floating dust motes (the air between the door and the step)."""
    Wc, Hc = G.canvas_wh
    return (int(0.18 * Wc), int(0.05 * Hc), int(0.97 * Wc), int(0.92 * Hc))


# ===================================================================== the phone on the lap

# The phone stands on the seat between the thighs, leaning back on the belly, display out (dark:
# Face.screen_on stays False).  On the robot from S03 on, so it is already there when S05a's bird
# pecks it awake.  must match shots/s05a.py PHONE (copied, not imported: s05a runs code on import;
# phone_matches_s05a() compares them).
PHONE_ON_LAP = dict(kind="phone", attach="pelvis", offset=(0.0, 0.171, 0.262), rot=(-20.0, 0.0, 3.0),
                    size=(0.044, 0.091, 0.0055))


def phone_props():
    return [R.Prop(**PHONE_ON_LAP)]


def phone_matches_s05a():
    """True / False when shots/s05a.py's PHONE literal equals PHONE_ON_LAP (None if not found).
    Reads the source with ast - does not import s05a."""
    import ast
    path = os.path.join(P_ROOT, "shots", "s05a.py")
    try:
        tree = ast.parse(open(path, encoding="utf-8").read())
    except OSError:
        return None
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", "") == "PHONE" for t in node.targets):
            try:
                kw = {k.arg: ast.literal_eval(k.value) for k in node.value.keywords}
            except (ValueError, AttributeError):
                return None
            norm = {k: (tuple(float(x) for x in v) if isinstance(v, (tuple, list)) else v) for k, v in kw.items()}
            mine = {k: (tuple(float(x) for x in v) if isinstance(v, (tuple, list)) else v)
                    for k, v in PHONE_ON_LAP.items()}
            return norm == mine
    return None


# ===================================================================== the table clock

# S03's morning: the table clock reads 8:15 (asked: about 8:10 - at 8:10 the two hands make one straight
# line at this size; 8:15 reads as a time).  S04 spins on from it.
CLOCK_MORNING = 8.0 + 15.0 / 60.0


def clock_face(G):
    """The painted table clock in canvas px: dict(cx, cy, rx, ry, hand, face, width) from the
    layout's 'clock' entry (face ellipse; angles on the painted ellipse = clock angles)."""
    c = G.layout.get("clock") if isinstance(getattr(G, "layout", None), dict) else None
    if c and "face_center_px" in c:
        cx, cy = (float(v) for v in c["face_center_px"])
        return dict(cx=cx, cy=cy, rx=float(c["face_rx_px"]), ry=float(c["face_ry_px"]),
                    width=float(c.get("hand_width_px", 2.5)), hand=C(c.get("hand_color", "#3A2E28")),
                    face=C(c.get("face_color", "#F1E6CC")))
    P = G.clock_world()                   # older layouts: clock_point + a 0.075 m face
    _, d = G.cam.project(P[None, :])
    rr = G.cam.f * 0.075 / float(d[0])
    return dict(cx=float(G.clock_px[0]) - 0.02 * rr, cy=float(G.clock_px[1]), rx=0.62 * rr, ry=0.78 * rr,
                width=0.075 * rr, hand=C("#3A2E28"), face=C("#F1E6CC"))


def paint_clock(G, room, hours, smear=0.0, smear_amt=0.55):
    """Repaint the table clock's hands on the room layer (RGBA, in place) to read `hours`
    (12-h dial, any float: 8.1667 = 8:10).  The painted hands are filled from the face around
    them (the tick marks at the rim stay), the new hands take the face's local light.
    smear = radians the minute hand sweeps during the frame (time-lapse motion blur)."""
    cf = clock_face(G)
    cx, cy, rx, ry = cf["cx"], cf["cy"], cf["rx"], cf["ry"]
    x0, y0 = int(cx - rx - 3), int(cy - ry - 3)
    x1, y1 = int(cx + rx + 4), int(cy + ry + 4)
    sub = room[y0:y1, x0:x1]
    rgb = sub[..., :3]
    yy, xx = np.mgrid[y0:y1, x0:x1].astype(F32) + 0.5
    e = ((xx - cx) / rx) ** 2 + ((yy - cy) / ry) ** 2
    inner = e < 0.70 ** 2                                 # hands only; the ticks sit at ~0.75-0.92
    lum = rgb @ np.array([0.2126, 0.7152, 0.0722], F32)
    face_lum = float(np.percentile(lum[inner], 80)) if inner.any() else 0.8
    hands = (inner & (lum < 0.86 * face_lum)).astype(np.uint8)
    hands = cv2.dilate(hands, np.ones((3, 3), np.uint8)).astype(F32) * inner
    keep = (1.0 - hands) * (e < 0.74 ** 2)
    num = cv2.GaussianBlur(rgb * keep[..., None], (0, 0), 2.2)
    den = cv2.GaussianBlur(keep, (0, 0), 2.2)[..., None]
    fill = num / np.maximum(den, 1e-4)
    rgb[...] = rgb * (1 - hands[..., None]) + fill * hands[..., None]
    # new hands, in the face's light
    lit = face_lum / max(float(cf["face"] @ np.array([0.2126, 0.7152, 0.0722], F32)), 1e-3)
    hand_c = np.clip(cf["hand"] * lit, 0, 1)
    ss = 4
    h, w = sub.shape[:2]
    c0 = ((cx - x0) * ss, (cy - y0) * ss)

    def stroke(m, ang, L, width, val=1.0):
        p = (c0[0] + math.sin(ang) * L * rx * ss, c0[1] - math.cos(ang) * L * ry * ss)
        cv2.line(m, (int(c0[0] * 16), int(c0[1] * 16)), (int(p[0] * 16), int(p[1] * 16)), float(val),
                 max(1, int(round(width * ss))), cv2.LINE_AA, shift=4)

    ah = (hours % 12.0) / 12.0 * 2 * math.pi
    am = (hours % 1.0) * 2 * math.pi
    HL, HW, ML, MW = 0.44, 1.35 * cf["width"], 0.70, 0.85 * cf["width"]     # short thick / long thin
    m = np.zeros((h * ss, w * ss), F32)
    stroke(m, ah, HL, HW)
    cv2.circle(m, (int(c0[0] * 16), int(c0[1] * 16)), int(0.9 * cf["width"] * ss * 16), 1.0, -1, cv2.LINE_AA,
               shift=4)
    if smear > 0.05:                     # spinning: a smeared sector fading behind the hand
        sm_ = np.zeros_like(m)
        n = max(10, int(math.ceil(smear / 0.06)))
        for k in range(n - 1, -1, -1):
            stroke(sm_, am - smear * k / (n - 1), ML, MW, val=1.0 - 0.75 * k / (n - 1))
        sm_ = cv2.GaussianBlur(sm_, (0, 0), 1.5 * ss) * smear_amt
        crisp = float(np.clip(1.0 - smear / 0.8, 0.0, 1.0))      # none while it spins fast (no strobe)
        if crisp > 0.02:
            hand = np.zeros_like(m)
            stroke(hand, am, ML, MW, val=crisp)
            sm_ = np.maximum(sm_, hand)
        m = np.maximum(m, sm_)
    else:
        stroke(m, am, ML, MW)
    mm = np.clip(cv2.resize(m, (w, h), interpolation=cv2.INTER_AREA), 0, 1)[..., None]
    rgb[...] = rgb * (1 - mm) + hand_c * mm
    return room


def prerender(fn, jobs, workers=4, initializer=None, initargs=()):
    """Render robot drawings in a pool: returns {job: fn(job)} (fn must be top-level)."""
    jobs = list(jobs)
    out = {}
    for j, res in zip(jobs, core.render_frames(fn, jobs, workers=workers, initializer=initializer,
                                               initargs=initargs)):
        out[j] = res
    return out


def sheet_and_keys(kept, n_frames, prefix, key_frames):
    """Write review/<prefix>_sheet.png (12 evenly spaced frames) and full-size key frames."""
    idx = core.sample_indices(n_frames, 12)
    frames = [kept[i] for i in idx]
    sheet = core.contact_sheet(frames, cols=4, thumb_w=480, labels=[f"f{i}" for i in idx])
    rv = os.path.join(P_ROOT, "review")
    core.save_image(os.path.join(rv, f"{prefix}_sheet.png"), sheet)
    for k in key_frames:
        core.save_image(os.path.join(rv, f"{prefix}_f{k:04d}.png"), kept[k])
    return idx
