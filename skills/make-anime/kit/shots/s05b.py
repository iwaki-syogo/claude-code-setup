"""S05b - the robot's point of view: the phone in two mossy mittens, 120 frames (0:31.0-0:35.0).

Real screens only (assets/ui): landing.png (headline 荷物に、予定を合わせない。) with a slow push-in;
f48-54 the right mitten's thumb taps the display (soft press highlight); f54-62 page change to
scene7_calendar-overview.png (a short iOS-like push: the new page slides in from the right);
f62-120 a slow push toward the red 「🤝2件」 badges on the 6th and 7th.

The robot is rendered from behind its own head (render(hide=...) leaves out the head and scarf),
looking down at its mittens and lap; the floor of the hall is far below, out of focus.  The UI is
warped at output resolution every frame and composited after fx.finish, so it stays crisp and
ungraded.  The moss uses the close-up surface (robot.render(moss_detail=1), and the mitten tufts
robot._paint_clump_closeup) like S05a / S06a.

    ./.venv/bin/python shots/s05b.py               # renders/S05b.mp4 + review + cues
    ./.venv/bin/python shots/s05b.py --still 20 50 58 110
"""
from __future__ import annotations

import os
import sys
import time

for _k in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "VECLIB_MAXIMUM_THREADS"):
    os.environ.setdefault(_k, "1")

import numpy as np
import cv2

P_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if P_ROOT not in sys.path:
    sys.path.insert(0, P_ROOT)

from lib import core, fx  # noqa: E402
from lib import robot as R  # noqa: E402
from shots import closeup_common as CC  # noqa: E402

SHOT = "S05b"
N = 120
GLOBAL0 = 930            # 0:31.0
PRESET = "ui"
KEY_FRAMES = (24, 51, 112)
F32 = np.float32

K = 1.15                 # robot canvas is rendered K x the base scale (for the push to the badges)
RW, RH = int(1920 * K * 1.04), int(1080 * K * 1.04)
BASE_SCALE = 4400.0
CAM_YAW, CAM_PITCH = 180.0, 58.0
PHONE = dict(kind="phone", attach="torso", offset=(0.0, 0.245, 0.300), rot=(-66.0, 180.0, 5.0),
             size=(0.044, 0.091, 0.0055))
ST = CC.end_state()
TAP0, TAP1 = 48, 54
# the robot's own head is behind the camera: leave it (and what grows on it) out of the render
HIDE = ("head", "ear_L", "ear_R", "eye_L", "eye_R", "neck", "ant_ball", "ant_rod0", "ant_rod1", "ant_socket",
        "scarf_wrap", "scarf_knot")
PAGE0, PAGE1 = 54, 62
UI_A = "landing.png"
UI_B = "scene7_calendar-overview.png"
# badge pair (🤝2件 on the 6th and 7th) in the cropped calendar image (fractions of w, h)
BADGE_UV = None


def phone_world(p):
    W = p.fk()
    Rt, tt = W["torso"]
    Rph = Rt @ R.euler(*PHONE["rot"])
    return tt + Rt @ np.array(PHONE["offset"]), Rph


def hold_pose(tap=0.0):
    """Both mittens grip the long sides of the phone; tap 0..1 brings the right thumb onto the
    display (the mitten rolls in over the screen edge)."""
    p = R.pose_sit_step(0.30)
    p.set("torso", pitch=3.0)
    p.set("neck", pitch=6.0)
    p.set("head", pitch=26.0)
    c, Rph = phone_world(p)
    hx, hy = PHONE["size"][0], PHONE["size"][1]
    W = p.fk()
    for s, sx in (("L", 1), ("R", -1)):
        # phone local +x is the robot's right when the display faces the robot (yaw 180)
        side = -sx
        grip = c + Rph @ np.array([side * (hx + 0.030), -0.010 * hy / 0.091, -0.020])
        if s == "R" and tap > 0:
            grip = grip + Rph @ np.array([-side * 0.024 * tap, 0.006 * tap, 0.016 * tap])
        p.reach(s, grip, pole=W["torso"][0] @ np.array([0.9 * sx, -0.4, -0.3]))
        p.set("wrist_" + s, pitch=-12, yaw=-50 - (18 * tap if s == "R" else 0), roll=-6)
    return p


def cam_for(p, scale):
    c, _ = phone_world(p)
    return R.Camera(scale=scale, target=tuple(c), center=(RW / 2.0, RH / 2.0), size=(RW, RH), yaw=CAM_YAW,
                    pitch=CAM_PITCH)


TABLE = [(0, 0.0), (TAP0, 0.55), (TAP0 + 2, 1.0), (TAP0 + 4, 0.45), (TAP1, 0.0)]
DFR = [r[0] for r in TABLE]


def drawing_of(f):
    k = 0
    for i, f0 in enumerate(DFR):
        if f >= f0:
            k = i
    return 0 if TABLE[k][1] == 0.0 else k


def draw_job(i):
    f0, tap = TABLE[i]
    p = hold_pose(tap)
    base = hold_pose(0.0)
    cm = cam_for(base, BASE_SCALE * K)
    c, Rph = phone_world(base)
    d_ph = float(cm.depth_of(c))
    L = CC.morning_light_local()
    n = Rph @ np.array([0, 0, 1.0])
    fr = R.render(p, cm, L, face=R.Face("neutral", eye_glow=0.7, screen_on=True), sec=R.Secondary(),
                  props=[R.Prop(**PHONE)], overgrowth=ST["overgrowth"], nest=0.0, drawing_index=(0 if i == 0 else 60 + i),
                  point_lights=[(c + n * 0.04, 0.16)], hide=HIDE, line_scale=0.85, moss_detail=1.0)
    near = (np.where(np.isfinite(fr.depth), fr.depth, 1e9) < d_ph + 0.05).astype(F32)
    near = cv2.GaussianBlur(near, (0, 0), 1.2) * fr.alpha
    fr.masks["near"] = np.clip(near, 0, 1)
    d = CC.Drawing.of(fr, dust=ST["dust"] * 0.8, pad=4)
    hcR = p.fk()["wrist_R"]
    tip = hcR[1] + hcR[0] @ np.array([0, -R.HAND_OFF - 0.03, 0])
    d.anchors["thumb"] = cm.project(tip)
    return d


# ======================================================================== camera

def ui_badge_uv():
    im = CC.ui_image(UI_B)
    h, w = im.shape[:2]
    r, g, b = im[..., 0], im[..., 1], im[..., 2]
    red = (r > 0.75) & (g < 0.35) & (b < 0.35)
    band = red[: int(h * 0.30)]
    ys, xs = np.nonzero(band)
    big = xs > w * 0.6
    return np.array([xs[big].mean() / w, ys[big].mean() / h])


def quad_uv(q, uv):
    """Point at (u, v) of a quad TL, TR, BR, BL (bilinear)."""
    q = np.asarray(q, np.float64)
    top = q[0] + (q[1] - q[0]) * uv[0]
    bot = q[3] + (q[2] - q[3]) * uv[0]
    return top + (bot - top) * uv[1]


def view_at(f, d0):
    """(center (robot canvas px), zoom relative to the base scale)."""
    q = np.asarray(d0.anchors["phone_screen"])
    mid = q.mean(0)
    badge = quad_uv(q, ui_badge_uv())
    z_in = 1.0 + 0.06 * float(core.ease_in_out(np.clip(f / 48.0, 0, 1), 1.6))
    u = float(core.ease_in_out(np.clip((f - 64) / 52.0, 0, 1), 2.2))
    z = z_in + (1.95 - z_in) * u
    c = mid + (badge - mid) * u
    return c, z


def to_out(pts, c, z):
    return (np.asarray(pts, np.float64) - c) * (z / K) + np.array([CC.OUT_WH[0] / 2.0, CC.OUT_WH[1] / 2.0])


# ======================================================================== the screen

def ui_frame(f):
    """The phone's page at frame f (UI px), incl. the push transition A -> B."""
    A = CC.ui_image(UI_A)
    B = CC.ui_image(UI_B)
    if f < PAGE0:
        return A
    if f >= PAGE1:
        return B
    u = (f - PAGE0 + 1) / float(PAGE1 - PAGE0)
    e = 1.0 - (1.0 - u) ** 3
    h, w = A.shape[:2]
    out = np.empty_like(A)
    sa = int(round(-0.30 * w * e))
    sb = int(round(w * (1.0 - e)))
    out[...] = A[:, np.clip(np.arange(w) - sa, 0, w - 1)] * (1.0 - 0.10 * e)
    if sb < w:
        out[:, sb:] = B[:, : w - sb]
        sh = np.clip(1.0 - (np.arange(max(0, sb - 40), sb) - (sb - 40)) / 40.0, 0, 1)
        if sb > 0:
            k = np.linspace(0.0, 0.10, len(sh))[None, :, None]
            out[:, max(0, sb - len(sh)):sb] *= (1.0 - k)
    return out


def press_highlight(img, f, d, c, z, mask):
    """Soft touch feedback under the thumb (f48-56)."""
    if not (TAP0 + 1 <= f <= TAP1 + 2):
        return img
    t = f - (TAP0 + 1)
    a = float(np.exp(-0.5 * ((t - 2.0) / 1.6) ** 2)) * 0.22
    q = to_out(d.anchors["phone_screen"], c, z)
    pt = quad_uv(q, (0.80, 0.46))
    rad = 0.14 * np.linalg.norm(q[1] - q[0])
    yy, xx = np.mgrid[0:img.shape[0], 0:img.shape[1]].astype(F32)
    g = np.exp(-(((xx - pt[0]) ** 2 + (yy - pt[1]) ** 2) / (2 * rad * rad))).astype(F32) * a * mask
    return img * (1 - g[..., None]) + np.array([0.86, 0.86, 0.88], F32) * g[..., None]


# ======================================================================== moss on the mittens

_MOSS = {}


def mitten_moss(size):
    """Two painted moss tufts per mitten (lib/robot's clump painter, fixed seeds) -> RGBA tiles,
    painted once large and scaled per frame (no re-painting while the camera pushes in)."""
    key = int(size)
    if key not in _MOSS:
        big = _moss_big()
        out = []
        for t in big:
            T = int(round(t.shape[0] * size / 280.0))
            pm = np.dstack([t[..., :3] * t[..., 3:4], t[..., 3:4]])
            pm = cv2.resize(pm, (max(4, T), max(4, T)), interpolation=cv2.INTER_AREA)
            al = pm[..., 3:4]
            out.append(np.dstack([np.where(al > 1e-4, pm[..., :3] / np.maximum(al, 1e-4), 0), al]).astype(F32))
        if len(_MOSS) > 8:
            _MOSS.pop(next(iter(_MOSS)))
        _MOSS[key] = out
    return _MOSS[key]


_MOSS_BIG = {}


def _moss_big():
    key = "big"
    size = 280
    if key not in _MOSS_BIG:
        light2 = (-0.50, -0.62, 0.60)
        tiles = []
        for seed, fl in ((7101, False), (7102, True), (7103, False), (7104, False)):
            rgb, a, lit, hh = R._paint_clump_closeup(size, seed, light2, fl, 1.0, 1.0)   # close-up moss surface
            rgb = rgb * (0.86 + 0.14 * lit[..., None]).astype(F32)
            y = rgb @ CC.LUMA
            film = y[..., None] * 0.35 + CC.FILM[None, None, :] * 0.65
            rgb = rgb + (film - rgb) * 0.20
            tiles.append(np.dstack([np.clip(rgb, 0, 1), a]).astype(F32))
        _MOSS_BIG[key] = tiles
    return _MOSS_BIG[key]


# offsets (fractions of the mitten radius) from the mitten centre, on the back / outer side of each
# mitten (L mitten = image left), and the tuft tile index
MOSS_SPOTS = {"hand_L": ((-0.62, 0.05, 0), (-0.22, -0.52, 1)), "hand_R": ((0.62, 0.02, 2), (0.26, -0.55, 3))}


# ======================================================================== the frame

_S = {}


def _init(drawings, plate):
    _S["D"] = drawings
    _S["plate"] = plate


def render_frame(f):
    D = _S["D"]
    d = D[drawing_of(f)]
    c, z = view_at(f, D[0])
    zc = z / K
    rgba = d.rgba.astype(F32)
    lit = d.masks.get("point_lit_0")
    if lit is not None:
        rgba = CC.screen_light(rgba, lit, 0.22)
    lay = np.zeros((RH, RW, 4), F32)
    h, w = rgba.shape[:2]
    lay[d.y0:d.y0 + h, d.x0:d.x0 + w] = rgba
    near = d.full("near")
    rgb_p = lay[..., :3] * lay[..., 3:4]
    a = lay[..., 3]
    near_a = np.minimum(near, a)
    far_a = np.clip(a - near_a, 0, 1)
    # far part of the body (lap, belly) a little out of focus
    far_rgba = np.dstack([np.where(a[..., None] > 1e-4, rgb_p / np.maximum(a[..., None], 1e-4), 0), far_a])
    near_rgba = np.dstack([np.where(a[..., None] > 1e-4, rgb_p / np.maximum(a[..., None], 1e-4), 0), near_a])

    def crop(img, interp="lanczos"):
        return core.view_crop(img, c[0], c[1], zc, CC.OUT_WH, border="transparent", interp=interp)
    far_o = fx.dof_blur(np.clip(crop(far_rgba), 0, None), 5.0 * zc)
    near_o = crop(near_rgba)
    bg = CC.plate_crop(_S["plate"], 1180.0, 980.0, 1.7 * zc, 26.0)
    bg = bg * np.array([0.92, 0.92, 0.95], F32)
    frame = bg * (1 - far_o[..., 3:4]) + far_o[..., :3] * far_o[..., 3:4]
    frame = frame * (1 - near_o[..., 3:4]) + near_o[..., :3] * near_o[..., 3:4]
    rad = 0.050 * BASE_SCALE * z                    # mitten radius in output px
    msz = rad * 0.26                                 # tuft radius
    tiles = mitten_moss(int(round(msz)))
    for hk, spots in MOSS_SPOTS.items():
        if hk not in d.anchors:
            continue
        hp = to_out(d.anchors[hk], c, z)
        for (ox, oy, ti) in spots:
            t = tiles[ti]
            th, tw = t.shape[:2]
            CC.paste_over(frame, t, hp[0] + ox * rad - tw / 2.0, hp[1] + oy * rad - th / 2.0)
    frame = CC.end_grade(np.clip(frame, 0, 1))
    # screen: warp the real page into the display quad, clipped by the visible-display mask
    q = to_out(d.anchors["phone_screen"], c, z)
    m = crop(d.full("phone_screen"), "linear")
    page = ui_frame(f)
    ui_layer = frame.copy()
    ui_layer, sm = CC.paint_screen(ui_layer, d, page, quad=q, mask=np.clip(m, 0, 1))
    ui_layer = press_highlight(ui_layer, f, d, c, z, sm)
    # glow of the screen onto the surroundings (outside the display)
    halo = fx.dof_blur(np.dstack([sm, sm, sm]).astype(F32), 30.0)
    frame = frame + halo * CC.SCREEN_RGB[None, None, :] * 0.10 * (1 - sm[..., None])
    frame = frame * (1 - sm[..., None]) + ui_layer * sm[..., None]
    fin = fx.finish(np.clip(frame, 0, 1), PRESET, GLOBAL0 + f)
    # keep the UI pixel-exact: the screen is not graded, grained or bloomed
    keep = np.clip(sm * 1.0, 0, 1)[..., None]
    out = fin * (1 - keep) + np.clip(ui_layer, 0, 1) * keep
    return core.to_uint8(out)


def cues():
    return {
        "shot": SHOT, "frames": N, "fps": 30, "global_start_frame": GLOBAL0,
        "screen": {"landing": [0, PAGE0], "calendar": [PAGE1, N], "transition": [PAGE0, PAGE1]},
        "tap": {"touch_down": TAP0 + 2, "release": TAP0 + 4},
        "page_change": PAGE0,
        "push_in": [[0, 48, "slow"], [64, 116, "to the 🤝2件 badges on the 6th and 7th"]],
        "sound_hints": {"soft_tap": TAP0 + 2, "page_whoosh_soft": [PAGE0, PAGE1], "room_tone": [0, N]},
    }


def main(argv):
    t0 = time.time()
    workers = int(os.environ.get("CLOSEUP_WORKERS", "4"))   # <= 4; 3 while other renders run
    jobs = [0, 1, 2, 3]
    if "--still" in argv:
        fs = [int(a) for a in argv[argv.index("--still") + 1:] if a.isdigit() and argv[argv.index(a) - 1] != "--redo"]
        jobs = sorted({drawing_of(f) for f in fs} | {0})
    tj = time.time()
    got = CC.drawings(SHOT, draw_job, jobs, workers, reuse="--reuse" in argv,
                         redo=[int(x) for x in argv[argv.index("--redo") + 1].split(",")] if "--redo" in argv else ())
    drawings = [got.get(i, got[0]) for i in range(len(TABLE))]
    t_draw = time.time() - tj
    plate, _ = CC.set_plate_morning(grade=False)
    if "--still" in argv:
        imgs = core.render_frames(render_frame, fs, workers=min(workers, len(fs)), initializer=_init,
                                  initargs=(drawings, plate))
        for f, im in zip(fs, imgs):
            core.save_image(os.path.join(P_ROOT, "review", f"{SHOT}_f{f:04d}.png"), im)
        print(f"[{SHOT}] drawings {t_draw:.1f}s, stills {fs} in {time.time() - t0:.1f}s")
        return
    keep = set(core.sample_indices(N, 12)) | set(KEY_FRAMES)
    out = os.path.join(P_ROOT, "renders", f"{SHOT}.mp4")
    tmp = os.path.join(P_ROOT, "renders", f"{SHOT}.tmp.mp4")     # readers never see a half-written file
    tf = time.time()
    kept = core.render_video(render_frame, list(range(N)), tmp, workers=workers, keep=keep, initializer=_init,
                             initargs=(drawings, plate))
    os.replace(tmp, out)
    t_frames = time.time() - tf
    CC.write_review(SHOT, kept, N, KEY_FRAMES)
    CC.write_cues(SHOT, cues())
    print(f"[{SHOT}] wrote {out} ({N} frames): drawings {t_draw:.1f}s ({len(jobs)}), frames {t_frames:.1f}s, "
          f"total {time.time() - t0:.1f}s", flush=True)


if __name__ == "__main__":
    main(sys.argv[1:])
