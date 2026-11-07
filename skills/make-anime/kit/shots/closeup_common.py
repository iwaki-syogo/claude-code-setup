"""closeup_common.py - shared helpers for the robot close-ups S05a, S05b, S06a, S08c.

Owner: the robot agent.  Pure functions of their arguments (deterministic); nothing here writes
files except write_review() / write_cues().

The close-ups render the robot with its own orthographic camera (root yaw 0, robot faces +Z)
and rotate the set's light into that frame instead, so the key light keeps the S03/S04
direction relative to the robot's body (door light from the robot's left-front = image right).
Continuity with S04 comes from shots/s04.py (end-state functions) and shots/genkan_common.py
(set, light, eye-lamp glow) - imported, not copied.

    st  = end_state()                       # S04 frame 329: moss, nest, glow, lids, droop, dust
    L   = morning_light_local()             # S03/S04 door light in the robot's frame
    lay = Drawing.of(R.render(...), dust=st['dust'])          # bbox crop, float16, picklable
    bg  = plate_crop(plate, cx, cy, zoom, blur)               # blurred set behind the close-up
    out = lay.over(bg)                                        # + eye glow (GC.add_glow)
"""
from __future__ import annotations

import json
import math
import os
import sys
from dataclasses import dataclass, field, replace
from typing import Optional

for _k in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "VECLIB_MAXIMUM_THREADS"):
    os.environ.setdefault(_k, "1")

import numpy as np
import cv2

P_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if P_ROOT not in sys.path:
    sys.path.insert(0, P_ROOT)

from lib import core, fx, paint  # noqa: E402
from lib import robot as R  # noqa: E402
from lib import bird as B  # noqa: E402
from shots import genkan_common as GC  # noqa: E402

F32 = np.float32
C = core.hex_rgb
LUMA = np.array([0.2126, 0.7152, 0.0722], F32)
FILM = C("#B9B1A6")             # dust film on the robot's fills (coordinator spec, ~S04's film)
SCREEN_RGB = C("#DDEBFF")       # phone screen light
OUT_WH = (core.W, core.H)
UI_DIR = os.path.join(P_ROOT, "assets", "ui")
DISPLAY_ASPECT = (0.037 - 0.0045) / (0.076 - 0.0085)     # phone display w/h in lib/robot.py
PHONE_SCALE = 1.0
KEEP_MASKS = ("phone_screen", "point_lit_0", "near")      # what the close-ups use (memory)


# ======================================================================= continuity

def end_state():
    """The S04 end state (its last frame) from shots/s04.py; falls back to the values the
    coordinator gave when s04.py cannot be imported."""
    try:
        from shots import s04
        n = s04.N - 1
        return dict(overgrowth=float(s04.overgrowth_at(n)), nest=float(s04.nest_at(n)),
                    eye_glow=float(s04.eye_glow_at(n)), eyelid=float(s04.eyelid_at(n)),
                    droop=float(s04.droop_at(n)), dust=float(s04.dust_at(n)), source="shots/s04.py (f329)")
    except Exception as e:      # noqa: BLE001
        return dict(overgrowth=1.0, nest=1.0, eye_glow=0.35, eyelid=0.25, droop=0.85, dust=1.0,
                    source=f"coordinator defaults ({type(e).__name__})")


def robot_yaw_s03():
    """Root yaw of the robot in S03/S04 (facing the near door panel)."""
    G = GC.genkan()
    rig = GC.Rig(G)
    return rig.facing_yaw(G.near_door_point(1.05))


def morning_light_local(**over):
    """The S03/S04 door light (GC.robot_light of the set's sun) rotated into the frame of a
    robot at root yaw 0."""
    G = GC.genkan()
    yaw = robot_yaw_s03()
    L = GC.robot_light(G.sun_dir)
    d = R.ry(-yaw) @ np.asarray(L.direction, np.float64)
    return replace(L, direction=tuple(float(v) for v in d / np.linalg.norm(d)), **over)


# ======================================================================= robot layer

@dataclass
class Drawing:
    """A finished robot drawing cropped to its bbox (output px), float16, picklable."""
    x0: int
    y0: int
    rgba: np.ndarray                    # (h,w,4) straight alpha (dust film already applied)
    emissive: np.ndarray                # (h,w,3)
    masks: dict = field(default_factory=dict)      # name -> (h,w) crops (phone_screen, point_lit_0)
    anchors: dict = field(default_factory=dict)    # output px
    size: tuple = OUT_WH

    @staticmethod
    def of(fr, dust=0.0, film_amount=0.28, pad=2):
        x0, y0, x1, y1 = fr.bbox
        x0, y0 = max(0, x0 - pad), max(0, y0 - pad)
        x1, y1 = min(fr.rgba.shape[1], x1 + pad), min(fr.rgba.shape[0], y1 + pad)
        rgba = fr.rgba[y0:y1, x0:x1].copy()
        if dust > 0:
            dust_film(rgba, fr.line[y0:y1, x0:x1, 3], fr.emissive[y0:y1, x0:x1], film_amount * dust)
        masks = {k: v[y0:y1, x0:x1].astype(np.float16) for k, v in fr.masks.items() if k in KEEP_MASKS}
        anchors = {k: (np.asarray(v, np.float64) if not isinstance(v, float) else v) for k, v in fr.anchors.items()}
        H, W = fr.rgba.shape[:2]
        return Drawing(int(x0), int(y0), rgba.astype(np.float16), fr.emissive[y0:y1, x0:x1].astype(np.float16),
                       masks, anchors, (W, H))

    def full(self, key=None):
        W, H = self.size
        if key is None:
            out = np.zeros((H, W, 4), F32)
            src = self.rgba
        elif key == "emissive":
            out = np.zeros((H, W, 3), F32)
            src = self.emissive
        else:
            out = np.zeros((H, W), F32)
            src = self.masks.get(key)
            if src is None:
                return out
        h, w = src.shape[:2]
        out[self.y0:self.y0 + h, self.x0:self.x0 + w] = src
        return out


def dust_film(rgba, line_a, emissive, amount):
    """Grey dust on the fills (not on the ink, not on lit lamps): lerp toward a mix of the
    pixel's own luminance and #B9B1A6 (S04: 0.35 Y + 0.65 film)."""
    y = rgba[..., :3] @ LUMA
    tgt = y[..., None] * 0.35 + FILM[None, None, :] * 0.65
    em = np.clip(emissive.max(-1) * 2.0, 0, 1)
    k = (amount * (1.0 - np.clip(line_a, 0, 1)) * (1.0 - em))[..., None]
    rgba[..., :3] += (tgt - rgba[..., :3]) * k


def paste_over(canvas, rgba, x, y, opacity=1.0):
    """Straight-alpha rgba tile over an RGB canvas at integer-rounded (x, y)."""
    h, w = rgba.shape[:2]
    H, W = canvas.shape[:2]
    xi, yi = int(round(x)), int(round(y))
    xa, ya, xb, yb = max(0, xi), max(0, yi), min(W, xi + w), min(H, yi + h)
    if xb <= xa or yb <= ya:
        return canvas
    s = rgba[ya - yi:yb - yi, xa - xi:xb - xi].astype(F32)
    a = s[..., 3:4] * opacity
    canvas[ya:yb, xa:xb] = canvas[ya:yb, xa:xb] * (1 - a) + s[..., :3] * a
    return canvas


def robot_over(canvas, d: Drawing, dx=0.0, dy=0.0, rgba=None):
    """Robot drawing over the canvas; (dx, dy) integer shake offsets."""
    src = d.rgba if rgba is None else rgba
    return paste_over(canvas, src, d.x0 + dx, d.y0 + dy)


def lamp_glow(canvas, d: Drawing, gain=1.0, amount=0.30, core_gain=0.12, dx=0, dy=0):
    emi = np.zeros(canvas.shape[:2] + (3,), F32)
    h, w = d.emissive.shape[:2]
    xa, ya = d.x0 + int(dx), d.y0 + int(dy)
    H, W = canvas.shape[:2]
    x0, y0, x1, y1 = max(0, xa), max(0, ya), min(W, xa + w), min(H, ya + h)
    if x1 > x0 and y1 > y0:
        emi[y0:y1, x0:x1] = d.emissive[y0 - ya:y1 - ya, x0 - xa:x1 - xa].astype(F32) * gain
    return GC.add_glow(canvas, emi, amount=amount, core_gain=core_gain)


def screen_light(rgba, lit_mask, amount, line_a=None, color=SCREEN_RGB):
    """Cool light from the phone on a robot tile: rgb += amount * lit * color * (0.14 + 0.86 rgb)."""
    k = np.clip(lit_mask.astype(F32), 0, 1) * float(amount)
    if line_a is not None:
        k = k * (1.0 - 0.8 * np.clip(line_a, 0, 1))
    rgb = rgba[..., :3].astype(F32)
    rgb = rgb + k[..., None] * color[None, None, :] * (0.14 + 0.86 * rgb)
    out = rgba.astype(F32).copy()
    out[..., :3] = np.clip(rgb, 0, 1)
    return out


# ======================================================================= the set behind

def set_plate_morning(grade=True):
    """The genkan as at the end of S04 (late spring morning, dusty), canvas RGB, no robot.
    grade=False leaves out S04's env_grade (apply end_grade() to the whole composite instead)."""
    G = GC.genkan()
    try:
        from shots import s04
        f = s04.N - 1
        travel, k, _, _ = s04.sun_state(s04.light_frame(f))
        try:
            smask, shafts = s04.sun_masks(travel)
        except Exception:      # noqa: BLE001
            smask, shafts = G.L["sun_mask"], G.L["shafts"]
        d = s04.dust_at(f)

        def room_hook(room):
            room = s04.paint_clock(G, room, f)
            iv = s04.ivy_layer(G, f)
            if iv is not None:
                x0, y0, rg = iv
                sub = room[y0:y0 + rg.shape[0], x0:x0 + rg.shape[1]]
                a = rg[..., 3:4]
                sub[..., :3] = sub[..., :3] * (1 - a) + rg[..., :3] * a
            flm = np.isin(G.face_id, (5, 6, 9, 22)).astype(F32)
            room[..., :3] += (np.array([0.66, 0.63, 0.59], F32) - room[..., :3]) * (flm * 0.14 * d)[..., None]
            return room
        can = GC.compose(G, robot=None, sun_mask=smask, shafts=shafts, shafts_amt=0.22 * k, sun_strength=k,
                         window=s04.window_mix(f), glass=s04.glass_layer(G, f, np.ones(3, F32)), room_hook=room_hook,
                         slip=s04.slip_layer(G, f))
        if grade:
            can = s04.env_grade(can, f)
        return np.clip(can, 0, 1).astype(F32), shafts
    except Exception:          # noqa: BLE001
        return GC.compose(G, robot=None), G.L.get("shafts")


def end_grade(img):
    """S04's 'dusty room' grade at its last frame (saturation, haze) for a whole composite."""
    try:
        from shots import s04
        return np.clip(s04.env_grade(img, s04.N - 1), 0, 1).astype(F32)
    except Exception:      # noqa: BLE001
        y = img @ LUMA
        out = y[..., None] + (img - y[..., None]) * 0.90
        return np.clip(out * 0.90 + np.array([0.60, 0.58, 0.56], F32) * 0.06, 0, 1).astype(F32)


def set_plate_night():
    """The genkan at night (bulb on): canvas RGB from cache/bg/genkan_night."""
    L = paint.load_layers("genkan_night")
    Wc, Hc = L["layout"]["canvas"]
    can = np.empty((Hc, Wc, 3), F32)
    can[...] = C(L["layout"].get("night_outside", "#34406B"))
    for k in ("window_night", "door_glow", "room_shade", "slip", "fg"):
        if L.get(k) is not None:
            can = core.over(can, L[k])
    return np.clip(can, 0, 1).astype(F32)


def plate_crop(plate, cx, cy, zoom, blur, out_wh=OUT_WH):
    """Camera on the canvas plate (zoom 1 = 1:1 canvas px) + depth-of-field blur."""
    v = core.view_crop(plate, cx, cy, zoom, out_wh, interp="linear")
    return fx.dof_blur(np.clip(v, 0, 1).astype(F32), blur)


# ======================================================================= the phone screen

_UI = {}


def ui_image(name):
    """Real screenshot from assets/ui, cropped to the phone display aspect (no stretching)."""
    if name not in _UI:
        im = core.load_image(os.path.join(UI_DIR, name))[..., :3].astype(F32)
        h, w = im.shape[:2]
        th = int(round(w / DISPLAY_ASPECT))
        if th < h:
            cut = h - th
            top = int(round(cut * (0.9 if "calendar" in name else 0.0)))
            im = im[top:top + th]
        _UI[name] = np.ascontiguousarray(im)
    return _UI[name]


def warp_into_quad(img, quad, out_wh=OUT_WH, pad=3):
    """Warp img (h,w,3) onto quad (TL, TR, BR, BL output px).  Returns (x0, y0, rgb, cover)
    for the quad's bbox.  The image is pre-reduced to ~1.5x the quad size (sharp, no alias)."""
    q = np.asarray(quad, np.float64).reshape(4, 2)
    h, w = img.shape[:2]
    qw = max(np.linalg.norm(q[1] - q[0]), np.linalg.norm(q[2] - q[3]))
    qh = max(np.linalg.norm(q[3] - q[0]), np.linalg.norm(q[2] - q[1]))
    s = min(1.0, 1.5 * max(qw / w, qh / h))
    src = img
    if s < 0.999:
        src = cv2.resize(img, (max(2, int(round(w * s))), max(2, int(round(h * s)))), interpolation=cv2.INTER_AREA)
    hs, ws = src.shape[:2]
    W, H = out_wh
    x0 = int(max(0, math.floor(q[:, 0].min()) - pad))
    y0 = int(max(0, math.floor(q[:, 1].min()) - pad))
    x1 = int(min(W, math.ceil(q[:, 0].max()) + pad))
    y1 = int(min(H, math.ceil(q[:, 1].max()) + pad))
    if x1 <= x0 or y1 <= y0:
        return 0, 0, np.zeros((1, 1, 3), F32), np.zeros((1, 1), F32)
    dst = (q - [x0, y0]).astype(np.float32)
    M = cv2.getPerspectiveTransform(np.float32([[0, 0], [ws, 0], [ws, hs], [0, hs]]), dst)
    rgb = cv2.warpPerspective(src, M, (x1 - x0, y1 - y0), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    cov = cv2.warpPerspective(np.ones((hs, ws), F32), M, (x1 - x0, y1 - y0), flags=cv2.INTER_LINEAR,
                              borderMode=cv2.BORDER_CONSTANT, borderValue=0)
    return x0, y0, rgb.astype(F32), cov.astype(F32)


def paint_screen(canvas, d: Drawing, ui_rgb, brightness=1.0, dx=0, dy=0, quad=None, mask=None):
    """The real screenshot into the phone display: quad from the drawing's anchors, clipped by
    the visible display mask (mittens / bird in front).  Returns (canvas, full-frame mask)."""
    q = np.asarray(d.anchors["phone_screen"] if quad is None else quad, np.float64) + [dx, dy]
    x0, y0, rgb, cov = warp_into_quad(ui_rgb, q, (canvas.shape[1], canvas.shape[0]))
    h, w = cov.shape
    m = d.full("phone_screen") if mask is None else mask
    if dx or dy:
        m = np.roll(m, (int(dy), int(dx)), (0, 1))
    mm = np.clip(m[y0:y0 + h, x0:x0 + w], 0, 1) * cov
    sub = canvas[y0:y0 + h, x0:x0 + w]
    sub[...] = sub * (1 - mm[..., None]) + np.clip(rgb * brightness, 0, 1) * mm[..., None]
    full = np.zeros(canvas.shape[:2], F32)
    full[y0:y0 + h, x0:x0 + w] = mm
    return canvas, full


# ======================================================================= birds

_BIRD = {}


def bird(pose, size, di=0, facing=1, light=(0.65, 0.55, 0.5)):
    key = (pose, int(size), int(di), int(facing), tuple(round(v, 3) for v in light))
    if key not in _BIRD:
        if len(_BIRD) > 48:
            _BIRD.pop(next(iter(_BIRD)))
        _BIRD[key] = B.draw_bird(pose, size_px=int(size), drawing_index=di, facing=facing, light=light)
    return _BIRD[key]


def paste_bird(canvas, pose, size, foot_xy, di=0, facing=1, light=(0.65, 0.55, 0.5), tint=None, lift=0.0):
    """Bird drawing with its toes at foot_xy (output px); lift = px above (in flight)."""
    img, info = bird(pose, size, di, facing, light)
    if tint is not None:
        img = img.copy()
        img[..., :3] = np.clip(img[..., :3] * np.asarray(tint, F32)[None, None, :], 0, 1)
    fx_, fy_ = info["foot"]
    paste_over(canvas, img, foot_xy[0] - fx_, foot_xy[1] - fy_ - lift)
    return info


def beak_offset(pose, size, facing=1, light=(0.65, 0.55, 0.5)):
    """(beak tip - foot) in px for a drawing (to aim a peck)."""
    img, info = bird(pose, size, 0, facing, light)
    return np.array(info["beak"]) - np.array(info["foot"])


_CHICK = {}


def chick(size, gape, tilt, blink, di, facing, light):
    key = (int(size), round(gape, 2), round(tilt, 2), bool(blink), int(di), int(facing))
    if key not in _CHICK:
        if len(_CHICK) > 64:
            _CHICK.pop(next(iter(_CHICK)))
        _CHICK[key] = B.draw_chick(int(size), gape=gape, tilt=tilt, blink=blink, drawing_index=di, facing=facing,
                                   light=light)
    return _CHICK[key]


def nest_front(rim):
    """(xs, ys) of the nest's front rim edge in output px (the lower arc of the projected rim)."""
    rim = np.asarray(rim, np.float64)
    c = rim.mean(0)
    lower = rim[rim[:, 1] >= c[1] - 1e-6]
    o = np.argsort(lower[:, 0])
    return lower[o, 0], lower[o, 1], c


def paste_chicks(canvas, rim, chicks, light=(0.65, 0.55, 0.5), tint=None, overlap=3.0, rim_drop=0.0):
    """Nestlings inside the nest: chicks = [(u, size, rise, gape, tilt, blink, di, facing)], u in
    -1..1 across the rim, rise in px above the front rim.  Pixels below the front rim are hidden
    (the twigs in front).  Back to front order = list order."""
    xs, ys, c = nest_front(rim)
    rim = np.asarray(rim, np.float64)
    half = 0.5 * (rim[:, 0].max() - rim[:, 0].min())
    H, W = canvas.shape[:2]
    for (u, size, rise, gape, tilt, blink, di, facing) in chicks:
        img, info = chick(size, gape, tilt, blink, di, facing, light)
        if tint is not None:
            img = img.copy()
            img[..., :3] = np.clip(img[..., :3] * np.asarray(tint, F32)[None, None, :], 0, 1)
        cx = c[0] + u * half * 0.62
        yfront = float(np.interp(cx, xs, ys)) + rim_drop
        fx_, fy_ = info["foot"]
        hx, hy = info["eye"]
        # neck bottom well below the rim; the head rises `rise` px above the front edge
        top_off = fy_ - (hy - 0.25 * size)
        x0 = cx - fx_
        y0 = yfront - rise - (hy - fy_ + fy_) + 0.0
        y0 = yfront - rise - hy + 0.18 * size
        h, w = img.shape[:2]
        yy = (np.arange(h, dtype=F32) + y0)[:, None]
        xx = (np.arange(w, dtype=F32) + x0)[None, :]
        yf = np.interp(xx, xs, ys).astype(F32) + rim_drop
        inside = (xx >= xs.min()) & (xx <= xs.max())
        vis = np.clip((yf - overlap - yy) / 1.5, 0, 1) * inside
        im2 = img.copy()
        im2[..., 3] *= vis
        paste_over(canvas, im2, x0, y0)
    return canvas


# ======================================================================= output

def screen_light_dir(cam: R.Camera, world_dir):
    """World direction -> (x right, y up, z toward viewer) for the 2D bird drawings."""
    r, u, f = cam.basis()
    d = np.asarray(world_dir, np.float64)
    return (float(d @ r), float(d @ u), float(-(d @ f)))


def drawings(shot, fn, jobs, workers=4, reuse=False, redo=()):
    """Render the unique robot drawings of a shot in a pool -> {job: Drawing}.  reuse=True loads
    the last set from tmp/closeups/<shot>_drawings.pkl and renders only the missing jobs and the
    ones listed in `redo` (for 2D-only changes, or after changing a few drawings)."""
    import pickle
    path = os.path.join(P_ROOT, "tmp", "closeups", f"{shot}_drawings.pkl")
    cached = {}
    if reuse and os.path.exists(path):
        with open(path, "rb") as fh:
            cached = pickle.load(fh)
    todo = [j for j in jobs if (j not in cached) or (j in set(redo))]
    got = {j: cached[j] for j in jobs if j in cached and j not in set(redo)}
    if not todo:
        return got
    got.update(dict(zip(todo, core.render_frames(fn, list(todo), workers=min(workers, max(1, len(todo)))))))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    old = {}
    if os.path.exists(path):
        try:
            with open(path, "rb") as fh:
                old = pickle.load(fh)
        except Exception:      # noqa: BLE001
            old = {}
    if not reuse:
        old = {}
    old.update(got)
    old = {k: v for k, v in old.items() if k in set(jobs) or reuse}
    tmp = path + ".tmp"
    with open(tmp, "wb") as fh:
        pickle.dump(old, fh, protocol=pickle.HIGHEST_PROTOCOL)
    os.replace(tmp, path)
    return got


def write_review(shot, kept, n_frames, key_frames):
    return GC.sheet_and_keys(kept, n_frames, shot, key_frames)


def write_cues(shot, data):
    path = os.path.join(P_ROOT, "renders", f"{shot}_cues.json")
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=1, ensure_ascii=False)
    return path
