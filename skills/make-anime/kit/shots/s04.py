"""S04 - genkan interior, time-lapse, 330 frames (0:16.0-0:27.0).

Same framing as the end of S03 (zoom 1.03), camera locked.  About one day per 30 frames:
the sun patch and shafts sweep the floor and walls (bg_genkan.sun_mask_for), each night a
short blue-dark dip where only the robot's eye lamps glow.  Seasons through the small window
and the door glass: spring f0-80 -> summer rain f80-160 -> autumn f160-240 -> winter snow
f240-300 -> early spring f300-330 (the time-lapse slows down to a stop at the end).

The robot never moves (rare blinks only) but time marks it: moss and tiny flowers
(overgrowth 0->1, f40-300), the nest (from autumn), a dust film, ivy creeping down from the
window frame, the eye glow fading 1.0 -> 0.35, eyelids lowering, antenna drooping.  The
mejiro visits in summer and autumn, sits in the nest in winter; two chicks (lib/bird.draw_chick,
placed in the nest exactly like S05a, which opens on them) push up out of it in early spring.
Summer rain also runs down the door's patterned glass (streaks, beads, sliding drops); S03's
dust motes carry on in the sun shafts by day.  The table clock reads S03's morning time at f0,
spins with the day phases and stops at 11:10; the slip fades and curls.  Deterministic per frame.

    ./.venv/bin/python shots/s04.py                 # renders/S04.mp4 + review + cues
    ./.venv/bin/python shots/s04.py --still 0 100 200 260 320
"""
from __future__ import annotations

import json
import math
import os
import sys
import time
from functools import lru_cache

for _k in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "VECLIB_MAXIMUM_THREADS"):
    os.environ.setdefault(_k, "1")

import numpy as np
import cv2

P_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if P_ROOT not in sys.path:
    sys.path.insert(0, P_ROOT)

from lib import core, fx, paint  # noqa: E402
from lib import robot as R  # noqa: E402
from shots import genkan_common as GC  # noqa: E402
from shots import s03  # noqa: E402  (same rig / pose / face as the end of S03)

SHOT = "S04"
N = 330
GLOBAL0 = 480            # 0:16.0
PRESET = "timelapse"
ZOOM = s03.ZOOM1
KEY_FRAMES = (60, 200, 320)
DAY = 30
F32 = np.float32
C = core.hex_rgb
sm = GC.smooth

# ======================================================================= time model

SEASONS = ("spring", "summer", "autumn", "winter", "spring")
BOUNDS = (80, 160, 240, 300)          # season changes (crossfade +-5 frames)


def season_weights(f):
    """Weights over SEASONS (5 entries; last = early spring) at frame f."""
    w = np.zeros(5)
    k = 0
    for i, b in enumerate(BOUNDS):
        if f >= b + 5:
            k = i + 1
    w[k] = 1.0
    for i, b in enumerate(BOUNDS):
        if b - 5 <= f < b + 5:
            t = float(core.smoothstep(b - 5, b + 5, f + 0.5))
            w[:] = 0
            w[i] = 1 - t
            w[i + 1] = t
    return w


def season_name(f):
    return SEASONS[int(np.argmax(season_weights(f)))] if f < 300 else "spring"


def day_phase(f):
    """(day index, phase 0..1).  phase 0 = the S03 morning.  After f300 the clock slows
    down and stops at a late spring morning (no last night)."""
    if f < 300:
        return f // DAY, (f % DAY) / float(DAY)
    u = (f - 300) / 29.0
    return 10, 0.30 * float(core.ease_out(u, 2.2))


# per season: (max sun elevation deg, sun strength, key colour, door glass tint, room tint)
SEASON_LOOK = {
    "spring": dict(el=44.0, sun=1.0, key="#FFF1C9", glass=(1.00, 1.00, 1.00), room=(1.00, 1.00, 1.00), sat=1.0),
    "summer": dict(el=52.0, sun=0.30, key="#E9EEEA", glass=(0.62, 0.70, 0.72), room=(0.86, 0.93, 0.92), sat=0.84),
    "autumn": dict(el=34.0, sun=1.0, key="#FFD49A", glass=(1.04, 0.86, 0.66), room=(1.05, 0.95, 0.83), sat=1.0),
    "winter": dict(el=28.0, sun=0.70, key="#EEF3FA", glass=(0.90, 0.96, 1.06), room=(0.90, 0.95, 1.05), sat=0.82),
}


def season_mix(f):
    w = season_weights(f)
    keys = ["spring", "summer", "autumn", "winter", "spring"]
    out = {}
    for name in ("el", "sun", "sat"):
        out[name] = float(sum(w[i] * SEASON_LOOK[keys[i]][name] for i in range(5)))
    for name in ("glass", "room"):
        out[name] = sum(w[i] * np.asarray(SEASON_LOOK[keys[i]][name], F32) for i in range(5))
    out["key"] = sum(w[i] * C(SEASON_LOOK[keys[i]]["key"]) for i in range(5))
    return out


def _dir(el, az):
    """Direction the light TRAVELS (bg world) for a sun at elevation/azimuth (deg).
    az = angle from +X toward +Z of the direction TOWARD the sun."""
    e, a = math.radians(el), math.radians(az)
    toward = np.array([math.cos(e) * math.cos(a), math.sin(e), math.cos(e) * math.sin(a)])
    return -toward / np.linalg.norm(toward)


EL0 = math.degrees(math.asin(0.4388))          # S03 morning (layout light_dir_world)
AZ0 = math.degrees(math.atan2(0.1931, 0.8776))


def sun_state(f):
    """-> (travel dir (bg), sun strength 0..1, night 0..1, dusk 0..1)."""
    day, ph = day_phase(f)
    sx = season_mix(f)
    elmax = sx["el"]
    if ph < 0.42:                        # morning -> noon: patch slides toward the door and deeper
        u = ph / 0.42
        el = EL0 + (elmax - EL0) * math.sin(u * math.pi / 2)
        az = AZ0 - 46.0 * u
        k = 1.0
    elif ph < 0.52:                      # the sun leaves the door
        u = (ph - 0.42) / 0.10
        el = elmax + 4 * u
        az = AZ0 - 46.0 - 10 * u
        k = 1.0 - float(core.smoothstep(0, 1, u))
    elif ph < 0.87:
        el, az, k = elmax, AZ0 - 56.0, 0.0
    else:                                # dawn: low sun from the near side, rising to the S03 light
        u = (ph - 0.87) / 0.13
        el = 9.0 + (EL0 - 9.0) * u
        az = AZ0 + 22.0 * (1 - u)
        k = float(core.smoothstep(0.0, 0.7, u))
    night = float(core.smoothstep(0.52, 0.60, ph) * (1 - core.smoothstep(0.82, 0.90, ph)))
    dusk = float(core.smoothstep(0.40, 0.50, ph) * (1 - core.smoothstep(0.56, 0.62, ph)))
    if f == 0:
        return GC.genkan().sun_dir.copy(), 1.0, 0.0, 0.0
    return _dir(el, az), k * sx["sun"], night, dusk


# --- slow changes ------------------------------------------------------------------------

def overgrowth_at(f):
    return float(core.smoothstep(40, 300, f)) ** 1.15


def nest_at(f):
    return float(core.smoothstep(165, 245, f))


def eye_glow_at(f):
    return 1.0 - 0.65 * float(core.smoothstep(10, 300, f))


def eyelid_at(f):
    return 0.30 * float(core.smoothstep(30, 300, f))


def droop_at(f):
    return 0.85 * float(core.smoothstep(40, 290, f))


def dust_at(f):
    return float(core.smoothstep(0, 320, f))


BLINKS = (62, 185, 272, 318)


def blink_lid(f):
    for b in BLINKS:
        if f == b:
            return 0.6
        if f == b + 1:
            return 1.0
        if f == b + 2:
            return 0.45
    return None


def light_frame(f):
    """The time-lapse moves on twos: light, growth and the drawing all step every 2 frames."""
    return (f // 2) * 2


def drawing_key(f):
    """Robot drawing shown at f: on twos (time moves on twos), blinks on ones."""
    lid = blink_lid(f)
    if lid is not None:
        return ("blink", f)
    return ("d", (f // 2) * 2)


# ==================================================================== robot drawings

_S = {}


def _state():
    if "G" not in _S:
        G = GC.genkan()
        rig = GC.Rig(G)
        _S.update(G=G, rig=rig, contact=rig.contact_shadow())
        door, _ = s03._poses(rig)
        _S["pose"] = door
        _S["vis0"] = _robot_sun_fraction(rig, G, G.sun_dir)
        _S["drawings"] = {}
        _S["bird_cache"] = {}
        # dust motes: S03's own particles (same key, global frames) carry on across the cut
        _S["dust"] = fx.Dust(("S03", "dust"), 170, GC.dust_region(G), size=(0.9, 2.6), drift=0.22)
        _S["shaft_max"] = float(G.L["shafts"].max())
    return _S


def _robot_sun_fraction(rig, G, travel):
    """Fraction of sample points on the robot whose ray toward the sun leaves through the door
    glass opening (not the posts / lintel / kick panel)."""
    pts = []
    for y in (0.38, 0.55, 0.72, 0.88, 1.02):
        for dz in (-0.18, 0.0, 0.18):
            for dx in (-0.08, 0.10):
                pts.append((rig.ox + dx, y, rig.oz + dz))
    P = np.array(pts)
    toward = -np.asarray(travel, np.float64)
    if toward[0] <= 1e-3:
        return 0.0
    t = (0.0 - P[:, 0]) / toward[0]
    Q = P + toward[None, :] * t[:, None]
    z0, z1 = G.door_z
    inz = (Q[:, 2] > z0 + 0.05) & (Q[:, 2] < z1 - 0.05)
    iny = ((Q[:, 1] > 0.42) & (Q[:, 1] < G.door_h - 0.05)) | ((Q[:, 1] > G.door_h + 0.15) & (Q[:, 1] < G.door_h + 0.50))
    return float(np.mean(inz & iny))


def robot_for(f):
    S = _state()
    key = drawing_key(f)
    cache = S["drawings"]
    if key in cache:
        return cache[key]
    rig, G = S["rig"], S["G"]
    fd = light_frame(f)
    travel, k, night, dusk = sun_state(fd)
    sx = season_mix(fd)
    keyhex = "#%02X%02X%02X" % tuple(int(round(float(np.clip(c, 0, 1)) * 255)) for c in sx["key"])
    light = GC.robot_light(travel, key=keyhex)
    lid = blink_lid(f) if key[0] == "blink" else 0.0
    face = s03.face_for(0.0, 0.0)
    face.eyelid = float(max(lid or 0.0, eyelid_at(fd)))
    face.eye_glow = eye_glow_at(fd)
    sec = R.Secondary(antenna_droop=droop_at(fd))
    lay = rig.render(S["pose"], sun_travel=travel, light=light, face=face, sec=sec, overgrowth=overgrowth_at(fd),
                     nest=nest_at(fd), drawing_index=0, shadow=k > 0.04, props=GC.phone_props())   # dark phone
    vis = _robot_sun_fraction(rig, G, travel) / max(S["vis0"], 1e-3)
    lay.anchors["_sun"] = float(np.clip(vis, 0, 1) * k)
    if len(cache) > 6:
        cache.pop(next(iter(cache)))
    cache[key] = lay
    return lay


# ========================================================================= set dressing

@lru_cache(maxsize=8)
def window_layer(season):
    from tools import bg_genkan as BG
    if season == "spring" and "window_spring" in GC.genkan().L:
        return GC.genkan().L["window_spring"]
    try:
        return BG.window_view_for(season).astype(F32)
    except Exception:
        return GC.genkan().L["window_spring"]


def window_mix(f):
    w = season_weights(f)
    names = ["spring", "summer", "autumn", "winter", "spring"]
    acc = None
    for i in np.nonzero(w > 1e-3)[0]:
        lay = window_layer(names[i])
        acc = lay * w[i] if acc is None else acc + lay * w[i]
    return acc


def sun_masks(travel):
    """Sun patches + shafts for a sun direction, from the in-memory snapshot of the set
    (bg_genkan.sun_patches on our face_id / glass polygons; no cache reads mid-render)."""
    from tools import bg_genkan as BG
    G = GC.genkan()
    d = tuple(float(v) for v in travel)
    try:
        m, sh, _ = BG.sun_patches(BG.make_camera(), G.face_id, G.glass_polys, np.asarray(d))
    except Exception:
        m, sh = BG.sun_mask_for(d)
    return m.astype(F32), sh.astype(F32)


def _glass_bbox(G):
    a = G.L["door_glow"][..., 3]
    ys, xs = np.nonzero(a > 0.05)
    return (int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1)


def _win_bbox(G):
    q = G.window_quad
    return (int(q[:, 0].min()) - 6, int(q[:, 1].min()) - 6, int(q[:, 0].max()) + 6, int(q[:, 1].max()) + 6)


def _rng(*k):
    return np.random.default_rng([int(v) for v in k])


def glass_water(w, h, f, ss=2):
    """Rain water on the outside of the door's patterned glass at frame f, in a (h, w) box:
    -> (dark, light, band) masks 0..1 (band = the soft wet track around streaks and trails).  Soft running streaks (rivulets that grow down and fade), small
    beads that come and go, and a few drops that slide down in stick-slip hops with a wet trail.
    Deterministic per frame (every element re-seeds per life cycle)."""
    dark = np.zeros((h * ss, w * ss), F32)
    light = np.zeros_like(dark)
    band = np.zeros_like(dark)

    def poly(m, pts, val, width):
        if len(pts) >= 2:
            cv2.polylines(m, [np.round(np.asarray(pts) * ss * 16).astype(np.int32)], False, float(val),
                          max(1, int(round(width * ss))), cv2.LINE_AA, shift=4)

    def dot(m, x, y, r, val):
        cv2.circle(m, (int(x * ss * 16), int(y * ss * 16)), max(1, int(r * ss * 16)), float(val), -1, cv2.LINE_AA,
                   shift=4)

    # rivulets: water running down in wavy lines
    for i in range(11):
        L = 44 + (i * 17) % 33
        cyc, t = divmod(f + i * 13, L)
        r = _rng(41, i, cyc)
        op = min(1.0, t / 5.0) * min(1.0, (L - t) / 9.0)
        x = r.uniform(5, w - 5)
        ya = r.uniform(-40, h * 0.55)
        yb = ya + r.uniform(220, 760)
        a1, l1, p1 = r.uniform(1.5, 3.8), r.uniform(26, 48), r.uniform(0, 6.3)
        p2 = r.uniform(0, 6.3)
        grow = ya + (yb - ya) * min(1.0, t / 9.0)
        ys = np.arange(ya, max(ya + 4, grow), 3.0)
        xs = x + a1 * np.sin(ys / l1 + p1) + 1.1 * np.sin(ys / 11.0 + p2)
        pts = np.stack([xs, ys], 1)
        poly(band, pts, 0.55 * op, 6.0)
        poly(dark, pts, 0.70 * op, 2.2)
        poly(light, pts + np.array([-1.0, 0.0]), 0.85 * op, 1.0)
        # a bead of water running down the streak
        yh = ya + ((t * 23.0 + i * 37) % max(yb - ya, 1.0))
        if yh < grow:
            xh = x + a1 * math.sin(yh / l1 + p1) + 1.1 * math.sin(yh / 11.0 + p2)
            dot(dark, xh, yh, 2.0, 0.9 * op)
            dot(light, xh - 0.6, yh - 0.8, 0.8, op)
    # beads: small drops that come and go
    for i in range(150):
        L = 46 + (i * 7) % 41
        cyc, t = divmod(f + i * 5, L)
        r = _rng(43, i, cyc)
        op = min(1.0, t / 3.0) * min(1.0, (L - t) / 6.0)
        x, y, rr = r.uniform(0, w), r.uniform(0, h), r.uniform(0.9, 2.3)
        dot(dark, x, y + 0.2 * rr, rr, 0.75 * op)
        dot(light, x - 0.35 * rr, y - 0.40 * rr, max(0.45, 0.38 * rr), 0.9 * op)
    # sliding drops: pause, slip down quickly, pause ... leaving a wet trail
    for i in range(9):
        L = 84 + (i * 23) % 52
        cyc, t = divmod(f + i * 29, L)
        r = _rng(47, i, cyc)
        x, y0 = r.uniform(8, w - 8), r.uniform(0, h * 0.40)
        rr = r.uniform(3.0, 4.4)
        ph = r.uniform(0, 6.3)
        pauses, dists, durs = r.integers(4, 15, 24), r.uniform(25, 115, 24), r.integers(2, 6, 24)
        y, tc = y0, 0.0
        for kk in range(24):
            if t < tc + pauses[kk]:
                break
            tc += pauses[kk]
            if t < tc + durs[kk]:
                u = (t - tc) / float(durs[kk])
                y += dists[kk] * u * u * (3 - 2 * u)
                break
            tc += durs[kk]
            y += dists[kk]
        if y > h + 8:
            continue
        op = min(1.0, t / 3.0)
        fade = max(0.25, 1.0 - t / float(L))
        ys = np.arange(y0, y, 3.0)
        if len(ys) >= 2:
            xs = x + 1.6 * np.sin(ys / 31.0 + ph)
            poly(band, np.stack([xs, ys], 1), 0.70 * op * fade, 4.5)
            poly(dark, np.stack([xs, ys], 1), 0.45 * op * fade, 1.6)
            poly(light, np.stack([xs - 0.8, ys], 1), 0.55 * op * fade, 0.8)
        xd = x + 1.6 * math.sin(y / 31.0 + ph)
        cv2.ellipse(dark, (int(xd * ss * 16), int((y + 0.3 * rr) * ss * 16)),
                    (int(rr * ss * 16), int(1.22 * rr * ss * 16)), 0, 0, 360, float(0.95 * op), -1, cv2.LINE_AA,
                    shift=4)
        dot(light, xd - 0.33 * rr, y - 0.35 * rr, 0.42 * rr, op)
        dot(light, xd + 0.15 * rr, y + 0.95 * rr, 0.30 * rr, 0.5 * op)
    dark = cv2.resize(dark, (w, h), interpolation=cv2.INTER_AREA)
    light = cv2.resize(light, (w, h), interpolation=cv2.INTER_AREA)
    band = cv2.resize(band, (w, h), interpolation=cv2.INTER_AREA)
    return np.clip(dark, 0, 1), np.clip(light, 0, 1), np.clip(band, 0, 1)


def wet_glass(G, f, canvas, amt):
    """Rain water on the door glass (outside surface, seen softly through the pattern)."""
    x0, y0, x1, y1 = _glass_bbox(G)
    dark, light, band = glass_water(x1 - x0, y1 - y0, f)
    dark = cv2.GaussianBlur(dark, (0, 0), 1.0)
    light = cv2.GaussianBlur(light, (0, 0), 0.7)
    band = cv2.GaussianBlur(band, (0, 0), 2.2)
    ga = G.L["door_glow"][y0:y1, x0:x1, 3]
    sub = canvas[y0:y1, x0:x1]
    d = (dark * ga * amt)[..., None]
    b = (band * ga * amt)[..., None]
    li = (light * ga * amt)[..., None]
    sub[...] = sub * (1 - 0.28 * d - 0.10 * b) + (1 - sub) * (0.55 * li)
    return canvas


def outside_fx(G, f, canvas):
    """Weather seen through the small window (crisp) and the frosted door glass (soft)."""
    w = season_weights(f)
    rain, leaves, snow = w[1], w[2], w[3]
    wb = _win_bbox(G)
    gb = _glass_bbox(G)
    if rain > 0.01:
        for key, box, blur, st in (("win", wb, 0.0, 0.60), ("door", gb, 1.5, 0.55)):
            x0, y0, x1, y1 = box
            sub = canvas[y0:y1, x0:x1].copy()
            n = int((x1 - x0) * (y1 - y0) / 900)
            fx.Rain((SHOT, "rain", key), max(20, n), (0, 0, x1 - x0, y1 - y0), angle_deg=10, speed=46,
                    length=(14, 40)).draw(sub, GLOBAL0 + f, color=(0.80, 0.85, 0.90), strength=st)
            if blur > 0:
                sub = cv2.GaussianBlur(sub, (0, 0), blur)
            canvas[y0:y1, x0:x1] += (sub - canvas[y0:y1, x0:x1]) * rain
        canvas = wet_glass(G, f, canvas, rain)
    if leaves > 0.01:
        x0, y0, x1, y1 = wb
        sub = canvas[y0:y1, x0:x1].copy()
        fx.Leaves((SHOT, "leaves"), 10, (0, 0, x1 - x0, y1 - y0), size=(6, 11), wind=(1.4, 2.4)).draw(
            sub, GLOBAL0 + f, near_blur=False)
        canvas[y0:y1, x0:x1] += (sub - canvas[y0:y1, x0:x1]) * leaves
        # a few leaves blowing past the door, soft shapes through the patterned glass
        x0, y0, x1, y1 = gb
        sub = canvas[y0:y1, x0:x1].copy()
        fx.Leaves((SHOT, "leaves", "door"), 6, (0, 0, x1 - x0, y1 - y0), size=(10, 17), wind=(1.2, 2.2)).draw(
            sub, GLOBAL0 + f, near_blur=False)
        sub = cv2.GaussianBlur(sub, (0, 0), 2.6)
        canvas[y0:y1, x0:x1] += (sub - canvas[y0:y1, x0:x1]) * (0.55 * leaves)
    if snow > 0.01:
        for key, box, blur, st, n in (("win", wb, 0.0, 0.9, 70), ("door", gb, 2.6, 0.55, 220)):
            x0, y0, x1, y1 = box
            sub = canvas[y0:y1, x0:x1].copy()
            fx.Snow((SHOT, "snow", key), n, (0, 0, x1 - x0, y1 - y0), size=(1.4, 4.5), speed=(0.9, 2.6)).draw(
                sub, GLOBAL0 + f, strength=st)
            if blur > 0:
                sub = cv2.GaussianBlur(sub, (0, 0), blur)
            canvas[y0:y1, x0:x1] += (sub - canvas[y0:y1, x0:x1]) * snow
    return canvas


def glass_layer(G, f, light_level):
    """Door glass glow tinted by season and time of day."""
    sx = season_mix(f)
    g = G.L["door_glow"].copy()
    g[..., :3] = np.clip(g[..., :3] * sx["glass"][None, None, :] * light_level[None, None, :], 0, 1)
    return g


# --- ivy ---------------------------------------------------------------------------------

def _ivy_paths(G):
    """Polylines (canvas px) of the vine, relative to the window quad, + their growth spans."""
    q = G.window_quad          # BL, BR, TR, TL (canvas px)
    BL, BR, TR, TL = q[0], q[1], q[2], q[3]
    hgt = BL[1] - TL[1]
    wid = BR[0] - BL[0]
    A = [TL + (-4, 6), TL + (-6, 0.35 * hgt), BL + (-8, -0.15 * hgt), BL + (-4, 0.12 * hgt),
         BL + (6, 0.42 * hgt), BL + (-2, 0.64 * hgt)]
    B = [TL + (0.06 * wid, -6), TL + (0.40 * wid, -2 - 0.06 * hgt), TR + (-0.12 * wid, -8), TR + (8, 0.10 * hgt),
         TR + (10, 0.55 * hgt), BR + (6, 0.20 * hgt), BR + (-6, 0.50 * hgt)]
    Cc = [TL + (-6, 0.30 * hgt), TL + (-0.30 * wid, 0.40 * hgt), TL + (-0.48 * wid, 0.70 * hgt),
          TL + (-0.55 * wid, 1.05 * hgt)]
    Dd = [BL + (-4, -0.10 * hgt), BL + (0.22 * wid, 0.10 * hgt), BL + (0.30 * wid, 0.36 * hgt)]
    out = []
    for i, (pts, f0, f1) in enumerate(((A, 60, 210), (B, 95, 250), (Cc, 140, 280), (Dd, 175, 290))):
        pl = paint.wobble(np.array(pts, np.float64), amp=2.2, step=10, seed=("ivy", i))
        pl = paint.resample_polyline(pl, 2.0)
        out.append((pl, f0, f1))
    return out


def _leaf_poly(cx, cy, size, ang):
    t = np.linspace(0, 2 * np.pi, 18, endpoint=False)
    r = 1.0 + 0.28 * np.cos(3 * t) - 0.12 * np.cos(6 * t)        # 3-lobed ivy leaf
    x = np.cos(t) * r * size * 0.55
    y = np.sin(t) * r * size * 0.48 - size * 0.25
    ca, sa = math.cos(ang), math.sin(ang)
    return np.stack([cx + x * ca - y * sa, cy + x * sa + y * ca], 1)


def ivy_layer(G, f):
    """RGBA patch (x0, y0, rgba) of the vine at frame f (cel leaves + ink)."""
    paths = _ivy_paths(G)
    allp = np.vstack([p for p, _, _ in paths])
    x0 = int(allp[:, 0].min()) - 24
    y0 = int(allp[:, 1].min()) - 24
    x1 = int(allp[:, 0].max()) + 24
    y1 = int(allp[:, 1].max()) + 24
    ss = 2
    Wl, Hl = (x1 - x0) * ss, (y1 - y0) * ss
    col = np.zeros((Hl, Wl, 3), F32)
    a = np.zeros((Hl, Wl), F32)
    w = season_weights(f)
    autumn, winter, spring2 = w[2], w[3], w[4]
    lit_g, sh_g = C("#7FA35A"), C("#4C7445")
    lit_r, sh_r = C("#D0663A"), C("#8E3A2C")
    ink = C("#3B2E3A")
    vine_c = C("#5A4636")
    any_drawn = False
    for pi, (pl, f0, f1) in enumerate(paths):
        g = float(core.smoothstep(f0, f1, f)) if f < f1 else 1.0
        if g <= 0:
            continue
        nseg = max(2, int(len(pl) * g))
        seg = (pl[:nseg] - [x0, y0]) * ss
        cv2.polylines(a, [np.round(seg * 16).astype(np.int32)], False, 1.0, int(2.2 * ss), cv2.LINE_AA, shift=4)
        cv2.polylines(col, [np.round(seg * 16).astype(np.int32)], False, tuple(float(c) for c in vine_c),
                      int(2.2 * ss), cv2.LINE_AA, shift=4)
        any_drawn = True
        r = core.rng(SHOT, "ivyleaf", pi)
        step = 7
        for j in range(4, len(pl) - 1, step):
            born = f0 + (f1 - f0) * (j / len(pl))
            age = f - born
            if j >= nseg or age < 0:
                continue
            side = 1 if (j // step) % 2 else -1
            size = r.uniform(7.0, 12.0) * min(1.0, age / 10.0 + 0.25)
            d = pl[min(j + 1, len(pl) - 1)] - pl[j]
            base_ang = math.atan2(d[1], d[0]) + side * r.uniform(0.9, 1.6)
            drop = r.uniform(0, 1)
            if winter > 0.5 and drop < 0.65 * winter:
                continue                                   # leaves dropped in winter
            if spring2 > 0.5 and drop < 0.3:
                size *= 0.7
            cxp = pl[j][0] + math.cos(base_ang) * size * 0.55
            cyp = pl[j][1] + math.sin(base_ang) * size * 0.55
            poly = (_leaf_poly(cxp, cyp, size, base_ang + math.pi / 2) - [x0, y0]) * ss
            red = min(1.0, autumn * (0.6 + 0.6 * r.uniform()) + winter * 0.8)
            lit = lit_g + (lit_r - lit_g) * red
            shd = sh_g + (sh_r - sh_g) * red
            pts = np.round(poly * 16).astype(np.int32)
            cv2.fillPoly(a, [pts], 1.0, cv2.LINE_AA, shift=4)
            cv2.fillPoly(col, [pts], tuple(float(c) for c in shd), cv2.LINE_AA, shift=4)
            half = np.vstack([poly[:9], poly[:1]])
            cv2.fillPoly(col, [np.round(half * 16).astype(np.int32)], tuple(float(c) for c in lit), cv2.LINE_AA,
                         shift=4)
            cv2.polylines(col, [pts], True, tuple(float(c) for c in (ink * 0.7 + shd * 0.3)), 1, cv2.LINE_AA,
                          shift=4)
    if not any_drawn:
        return None
    rgba = np.dstack([col, a])
    rgba = cv2.resize(core.premultiply(rgba), (x1 - x0, y1 - y0), interpolation=cv2.INTER_AREA)
    return x0, y0, core.unpremultiply(rgba)


# --- clock + slip --------------------------------------------------------------------------

# clock hours after S03's morning at each day phase (morning -> noon -> dusk -> night -> dawn), so the
# hands agree with the light; the end (day 10, phase 0.30) reads 11:10 as before (S05a / S06b)
CLOCK_END = 11.0 + 10.0 / 60.0
_MORNING_RATE = (CLOCK_END - GC.CLOCK_MORNING) / 0.30          # clock hours per unit phase, mornings
CLOCK_KNOTS = ((0.00, 0.0), (0.42, 0.42 * _MORNING_RATE), (0.52, 17.0 - GC.CLOCK_MORNING),
               (0.60, 19.0 - GC.CLOCK_MORNING), (0.87, 28.5 - GC.CLOCK_MORNING), (1.00, 24.0))


def hours_at(f):
    """Hours since the S03 morning shown by the table clock at frame f (0 at f0)."""
    day, ph = day_phase(f)
    xs, ys = zip(*CLOCK_KNOTS)
    return 24.0 * day + float(np.interp(ph, xs, ys))


def clock_smear(f):
    """Radians the minute hand sweeps during frame f (half-frame shutter), capped."""
    if f <= 0:
        return 0.0
    return float(min(2 * math.pi * 0.9, math.pi * (hours_at(f) - hours_at(f - 1))))


def paint_clock(G, room, f):
    """The table clock: f0 is S03's morning time exactly, then the hands spin (minute hand
    smeared) and slow down to 11:10 at the end."""
    return GC.paint_clock(G, room, GC.CLOCK_MORNING + hours_at(f), smear=clock_smear(f),
                          smear_amt=0.55 if f < 300 else 0.9)


def slip_layer(G, f):
    """The delivery slip: yellows / fades and its top edge curls a little."""
    s = G.L["slip"]
    k = float(core.smoothstep(20, 300, f))
    if k <= 0:
        return s
    a = s[..., 3]
    ys, xs = np.nonzero(a > 0.02)
    x0, y0, x1, y1 = xs.min() - 4, ys.min() - 6, xs.max() + 5, ys.max() + 5
    sub = s[y0:y1, x0:x1].copy()
    paper = C("#E8DDBE")
    sub[..., :3] = sub[..., :3] + (paper - sub[..., :3]) * (0.55 * k)
    h, w = sub.shape[:2]
    yy, xx = np.mgrid[0:h, 0:w].astype(F32)
    v = 1.0 - yy / max(h - 1, 1)                    # 1 at the top
    curl = 3.2 * k * v ** 3
    mapx = xx + curl * 0.6 * (xx / max(w - 1, 1) - 0.5) * 2
    mapy = yy - curl
    sub = cv2.remap(sub, mapx, mapy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=0)
    out = s.copy()
    out[y0:y1, x0:x1] = sub
    return out


# --- bird / chicks --------------------------------------------------------------------------

BIRD_EVENTS = [  # (f0, f1, poses cycled on twos, facing)
    (121, 129, ("perch", "head_turn", "peck", "perch"), -1),
    (183, 191, ("hop", "peck", "peck", "perch"), 1),
    (212, 219, ("perch", "peck", "head_turn", "perch"), -1),
]
NEST_SIT = (243, 330)


def bird_draw(S, pose, facing, di, size):
    key = (pose, facing, di, size)
    bc = S["bird_cache"]
    if key not in bc:
        from lib import bird as B
        bc[key] = B.draw_bird(pose, size_px=size, drawing_index=di, facing=facing, light=(0.65, 0.55, 0.5))
    return bc[key]


def paste_rgba(dst_rgba, src, x, y):
    h, w = src.shape[:2]
    xi, yi = int(round(x)), int(round(y))
    H, W = dst_rgba.shape[:2]
    xa, ya, xb, yb = max(0, xi), max(0, yi), min(W, xi + w), min(H, yi + h)
    if xb <= xa or yb <= ya:
        return
    s = src[ya - yi:yb - yi, xa - xi:xb - xi]
    d = dst_rgba[ya:yb, xa:xb]
    sa = s[..., 3:4]
    da = d[..., 3:4]
    oa = sa + da * (1 - sa)
    d[..., :3] = (s[..., :3] * sa + d[..., :3] * da * (1 - sa)) / np.maximum(oa, 1e-6)
    d[..., 3:4] = oa


# The nestlings are lib/bird.draw_chick placed exactly like S05a (closeup_common.paste_chicks with
# s05a.chicks_at), which opens on them: (u across the nest rim, head size, rise above the front
# rim, tilt, drawing index), in S05a px at its 1500 px/m.  B sits left, A right of it, the mother
# right of both.  S04's last frame = S05a's f0 (both beaks shut, A a little lower).
S05A_PX_PER_M = 1500.0
CHICKS = ((-0.95, 104.0, 100.0, 0.10, 1), (-0.42, 118.0, 88.0, -0.05, 0))
CHICKS_F0 = 306
CHICK_PEEPS = {1: {316: 0.80, 317: 0.90, 318: 0.50, 322: 0.6, 323: 0.4}, 0: {320: 0.5, 321: 0.35}}


def chick_img(S, size, gape, tilt, blink, di, facing=1):
    key = ("chick", int(size), round(float(gape), 2), round(float(tilt), 2), bool(blink), int(di), int(facing))
    bc = S["bird_cache"]
    if key not in bc:
        from lib import bird as B
        bc[key] = B.draw_chick(int(size), gape=float(gape), tilt=float(tilt), blink=bool(blink), drawing_index=di,
                               facing=facing, light=(0.65, 0.55, 0.5))
    return bc[key]


def chicks_at(f):
    """[(u, size, rise, gape, tilt, blink, di, facing)] (S05a px) of the nestlings at S04 frame f:
    they push up out of the nest from f306 (on twos), A begs twice, B once, then both settle."""
    out = []
    for i, (u, size, rise, tilt, di) in enumerate(CHICKS):
        t0 = CHICKS_F0 + 4 * i
        pop = float(core.smoothstep(t0, t0 + 8, light_frame(f)))
        if pop <= 0:
            continue
        g = CHICK_PEEPS[i].get(f, 0.0)
        r = rise - (1.0 - pop) * (rise + 0.6 * size) + (3.0 if g > 0.6 else 0.0)
        out.append((u, size, r, g, tilt + (0.08 if g > 0 else 0.0), False, (2 + (f // 2) % 2) if g > 0 else di, 1))
    return out


def nest_chicks(S, rgba, anchors, chicks, px_per_m, overlap=3.0):
    """Paste nestlings into the nest on the robot's head (straight-alpha RGBA, in place), like
    closeup_common.paste_chicks: chicks in S05a px are scaled to px_per_m, and what is below the
    nest's front rim (anchors['nest_rim']) is hidden - the twigs in front.  Back to front order."""
    rim = np.asarray(anchors.get("nest_rim", ()), np.float64)
    if rim.ndim != 2 or len(rim) < 8:
        return rgba
    k = float(px_per_m) / S05A_PX_PER_M
    c = rim.mean(0)
    lower = rim[rim[:, 1] >= c[1] - 1e-6]
    o = np.argsort(lower[:, 0])
    xs, ys = lower[o, 0], lower[o, 1]
    half = 0.5 * (rim[:, 0].max() - rim[:, 0].min())
    for (u, size, rise, gape, tilt, blink, di, facing) in chicks:
        sz = max(8, int(round(size * k)))
        img, info = chick_img(S, sz, gape, tilt, blink, di, facing)
        cx = c[0] + u * half * 0.62
        yfront = float(np.interp(cx, xs, ys))
        x0 = int(round(cx - info["foot"][0]))
        y0 = int(round(yfront - rise * k - info["eye"][1] + 0.18 * sz))
        h, w = img.shape[:2]
        yy = (np.arange(h, dtype=F32) + y0 + 0.5)[:, None]
        xx = (np.arange(w, dtype=F32) + x0 + 0.5)[None, :]
        yf = np.interp(xx, xs, ys).astype(F32)
        inside = (xx >= xs.min()) & (xx <= xs.max())
        vis = np.clip((yf - overlap * k - yy) / max(0.75, 1.5 * k), 0, 1) * inside
        im2 = img.astype(F32).copy()
        im2[..., 3] *= vis
        paste_rgba(rgba, im2, x0, y0)
    return rgba


def add_birds(S, f, rgba, anchors):
    if "nest" not in anchors:
        return rgba
    nx, ny = anchors["nest"][:2]
    size = 64
    ev = None
    for (f0, f1, poses, facing) in BIRD_EVENTS:
        if f0 <= f < f1:
            ev = (poses[min(len(poses) - 1, (f - f0) // 2)], facing, (f - f0) // 2)
    if ev is None and NEST_SIT[0] <= f < NEST_SIT[1]:
        cyc = ("perch", "perch", "head_turn", "perch", "perch", "perch")
        k = ((f - NEST_SIT[0]) // 16) % len(cyc)
        ev = (cyc[k], -1 if ((f - NEST_SIT[0]) // 48) % 2 == 0 else 1, k)
    # chicks first (they sit inside the nest, behind the mother)
    if f >= CHICKS_F0:
        nest_chicks(S, rgba, anchors, chicks_at(f), S["rig"].cam.scale)
    if ev is not None:
        pose, facing, di = ev
        img, info = bird_draw(S, pose, facing, di, size)
        fx_, fy_ = info["foot"]
        dx = 35.0 * float(core.smoothstep(300, 308, light_frame(f)))     # to S05a's spot (+92 px there)
        paste_rgba(rgba, img, nx - fx_ + dx, ny - fy_ - (2 if f >= NEST_SIT[0] else 0))
    return rgba


# ====================================================================== the frame

def light_level(f):
    """Overall exposure multiplier (RGB) for time of day (night = blue-dark dip)."""
    _, k, night, dusk = sun_state(f)
    lv = np.ones(3, F32)
    lv = lv * (1 - dusk * 0.30) + dusk * 0.70 * np.array([1.10, 0.82, 0.62], F32)
    night_m = np.array([0.20, 0.24, 0.42], F32)
    return lv * (1 - night) + night_m * night


def env_grade(img, f):
    """Season + time-of-day + 'the room slowly grows dusty and dim' on the whole canvas."""
    sx = season_mix(f)
    lv = light_level(f)
    out = img * (sx["room"] * lv)[None, None, :]
    y = out @ np.array([0.2126, 0.7152, 0.0722], F32)
    sat = sx["sat"] * (1.0 - 0.10 * dust_at(f))
    out = y[..., None] + (out - y[..., None]) * sat
    d = dust_at(f)
    haze = np.array([0.60, 0.58, 0.56], F32) * float(lv.mean())
    out = out * (1 - 0.10 * d) + haze * (0.06 * d)
    return out


def render_frame(f):
    S = _state()
    G, rig = S["G"], S["rig"]
    fl = light_frame(f)
    travel, k, night, dusk = sun_state(fl)
    _, _, night, dusk = sun_state(f)          # exposure / night dip stay smooth (per frame)
    lay = robot_for(f)
    if fl == 0:
        smask, shafts = G.L["sun_mask"], G.L["shafts"]
    else:
        smask, shafts = sun_masks(travel)
    lv = light_level(f)
    d = dust_at(f)
    rsun = float(lay.anchors.get("_sun", 1.0))
    sx = season_mix(f)

    def outside(canvas):
        return outside_fx(G, f, canvas)

    def room_hook(room):
        room = paint_clock(G, room, f)
        iv = ivy_layer(G, f)
        if iv is not None:
            x0, y0, rg = iv
            sub = room[y0:y0 + rg.shape[0], x0:x0 + rg.shape[1]]
            a = rg[..., 3:4]
            sub[..., :3] = sub[..., :3] * (1 - a) + rg[..., :3] * a
        if d > 0:
            fl = np.isin(G.face_id, (5, 6, 9, 22)).astype(F32)
            dustc = np.array([0.66, 0.63, 0.59], F32)
            room[..., :3] += (dustc - room[..., :3]) * (fl * 0.14 * d)[..., None]
        return room

    def robot_hook(rgba, emi):
        # 1) dust film: on the robot only (the visiting bird is clean)
        if d > 0:
            y = rgba[..., :3] @ np.array([0.2126, 0.7152, 0.0722], F32)
            film = np.array([0.70, 0.68, 0.64], F32)
            rgba[..., :3] = rgba[..., :3] + (y[..., None] * 0.35 + film * 0.65 - rgba[..., :3]) * (0.20 * d)
        # 2) the bird / chicks join the character layer ...
        rgba = add_birds(S, f, rgba, lay.anchors)
        # 3) ... and both sit in the same light: out of the sun patch -> ambient (blue-violet) only
        amb = np.array([0.70, 0.73, 0.90], F32)
        mult = amb + (1 - amb) * rsun
        rgba[..., :3] *= mult[None, None, :]
        return rgba, emi * 0.0          # glow is added after the time-of-day grade

    def air(canvas):
        # dust motes drifting in the shafts while the sun is in (S03's motes at f0), gone at night
        if k <= 0.02 or shafts is None:
            return canvas
        lm = np.clip(shafts / max(S["shaft_max"], 1e-4), 0, 1) * min(1.0, k)
        col = np.array([1.0, 0.94, 0.80], F32) * (sx["key"] / C(GC.SUN_KEY))
        return S["dust"].draw(canvas, GLOBAL0 + f, light_mask=lm, color=tuple(np.clip(col, 0, 1)), strength=0.75)

    can = GC.compose(G, robot=lay, sun_mask=smask, shafts=shafts, shafts_amt=0.22 * k, sun_strength=k,
                     window=window_mix(f), glass=glass_layer(G, f, np.ones(3, F32)), contact=S["contact"],
                     contact_amt=0.75 + 0.25 * k, glow=0.0, outside_hook=outside, room_hook=room_hook,
                     robot_hook=robot_hook, air_hook=air, slip=slip_layer(G, f))
    can = env_grade(can, f)
    # eye lamps: faint glow on top of the dark (grows relatively stronger at night)
    _, emi, _ = lay.full(G.canvas_wh)
    g = eye_glow_at(f)
    can = GC.add_glow(can, emi * g, amount=0.30 + 0.85 * night, core_gain=0.12 + 0.40 * night)
    out = GC.view(G, np.clip(can, 0, 1), zoom=ZOOM, focus=s03_focus(S))
    return fx.finish(out, PRESET, GLOBAL0 + f, out_uint8=True)


def s03_focus(S):
    if "focus" not in S:
        door, _ = s03._poses(S["rig"])
        lay = S["rig"].render(door, face=s03.face_for(0, 0), drawing_index=0, shadow=False, props=GC.phone_props())
        a = lay.anchors
        S["focus"] = 0.5 * (np.asarray(a["head_top"][:2]) + np.asarray(a["mouth"][:2]))
    return S["focus"]


# ============================================================================== cues

def cues():
    days, nights = [], []
    for dd in range(10):
        f0 = dd * DAY
        nights.append({"dusk": f0 + 13, "dark": [f0 + 18, f0 + 24], "dawn": f0 + 26})
        days.append({"morning": f0, "sun_patch_sweep": [f0, f0 + 13]})
    days.append({"morning": 300, "sun_patch_sweep": [300, 329], "note": "time-lapse slows to a stop"})
    return {
        "shot": SHOT, "frames": N, "fps": 30, "global_start_frame": GLOBAL0,
        "seasons": [{"name": "spring", "frames": [0, 80]}, {"name": "summer_rain", "frames": [80, 160]},
                    {"name": "autumn", "frames": [160, 240]}, {"name": "winter_snow", "frames": [240, 300]},
                    {"name": "early_spring", "frames": [300, 330]}],
        "season_crossfades": [[b - 5, b + 5] for b in BOUNDS],
        "days": days, "nights": nights,
        "blinks": [{"close": b, "closed": b + 1, "open": b + 3} for b in BLINKS],
        "bird": [{"visit": [a, b], "poses": list(p)} for a, b, p, _ in BIRD_EVENTS]
        + [{"sits_in_nest": list(NEST_SIT)}, {"chicks_peek": [CHICKS_F0, CHICKS_F0 + 12]},
           {"chick_peeps": sorted(f for d in CHICK_PEEPS.values() for f, g in d.items() if g >= 0.6)}],
        "growth": {"moss": [40, 300], "nest": [165, 245], "ivy": [60, 290], "eye_glow": [10, 300, 1.0, 0.35]},
        "clock": "reads 8:15 at f0 (= S03), hands spin with the day phases (minute hand smeared), "
                 "slow down after f300 and stop at 11:10",
        "sound_hints": {"rain": [80, 160], "rain_on_glass": [80, 160], "cicadas": [95, 150], "insects": [160, 240], "wind_snow": [240, 300],
                        "clock_ticks_accelerate": [0, 300], "ticks_slow_to_normal": [300, 329]},
    }


def main(argv):
    t0 = time.time()
    workers = 3                           # ~1.6 GB per worker: 3 stays under ~5 GB (shared Mac)
    outdir = os.path.join(P_ROOT, "review")
    if "--outdir" in argv:                 # stills elsewhere (tests): --outdir DIR --still 0 120
        outdir = argv[argv.index("--outdir") + 1]
    if "--still" in argv:
        fs = [int(a) for a in argv[argv.index("--still") + 1:]]
        G = GC.genkan()
        imgs = dict(zip(fs, core.render_frames(render_frame, fs, workers=min(workers, len(fs)),
                                               initializer=GC.install_genkan, initargs=(G,))))
        for f in fs:
            core.save_image(os.path.join(outdir, f"{SHOT}_f{f:04d}.png"), imgs[f])
        print(f"[{SHOT}] stills {fs} in {time.time() - t0:.1f}s")
        return
    if GC.phone_matches_s05a() is False:
        print(f"[{SHOT}] WARNING: GC.PHONE_ON_LAP differs from shots/s05a.py PHONE (the cut to S05a will jump)",
              flush=True)
    keep = set(core.sample_indices(N, 12)) | set(KEY_FRAMES)
    out = os.path.join(P_ROOT, "renders", f"{SHOT}.mp4")
    G = GC.genkan()                       # one snapshot of the set for the whole render
    kept = core.render_video(render_frame, list(range(N)), out, workers=workers, keep=keep,
                             initializer=GC.install_genkan, initargs=(G,), chunksize=2)   # drawings on twos
    GC.sheet_and_keys(kept, N, SHOT, KEY_FRAMES)
    with open(os.path.join(P_ROOT, "renders", f"{SHOT}_cues.json"), "w") as fh:
        json.dump(cues(), fh, indent=1, ensure_ascii=False)
    print(f"[{SHOT}] wrote {out} ({N} frames) in {time.time() - t0:.1f}s", flush=True)


if __name__ == "__main__":
    main(sys.argv[1:])
