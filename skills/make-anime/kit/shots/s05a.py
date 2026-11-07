"""S05a - genkan, close-up on the mossy robot, 120 frames (0:27.0-0:31.0).

3/4 front, camera a little below the head.  The shot opens on the head with the nest (a chick
peeps), then follows the mother bird down (nest -> shoulder -> lap, two hops on twos) to the lap
where the phone lies screen-up, leaning on the belly.  She pecks the screen 3 times, the screen
wakes (the real assets/ui/landing.png), a cool light comes up on the face and the moss from
below, the bird startles.  The eye lamps flicker on (0.35 -> 0.7, two flickers) and the head
tilts down to the phone.  Hold; dust motes drift in the door light.  The moss uses the close-up
surface (robot.render(moss_detail=1)) like S05b / S06a; the antenna stays drooped (S04's end).

    ./.venv/bin/python shots/s05a.py               # renders/S05a.mp4 + review + cues
    ./.venv/bin/python shots/s05a.py --still 10 60 72 110
"""
from __future__ import annotations

import os
import sys
import time

for _k in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "VECLIB_MAXIMUM_THREADS"):
    os.environ.setdefault(_k, "1")

import numpy as np

P_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if P_ROOT not in sys.path:
    sys.path.insert(0, P_ROOT)

from lib import core, fx  # noqa: E402
from lib import robot as R  # noqa: E402
from shots import closeup_common as CC  # noqa: E402

SHOT = "S05a"
N = 120
GLOBAL0 = 810            # 0:27.0
PRESET = "timelapse"
KEY_FRAMES = (12, 66, 104)
F32 = np.float32

# robot canvas (rendered once per drawing, the camera crops it)
RW, RH = 2050, 2050
SCALE = 1500.0
CAM_YAW, CAM_PITCH = -34.0, 12.0
TARGET = (0.0, 0.86, 0.06)
# the phone stands on the seat between the thighs, leaning back on the belly, display out
PHONE = dict(kind="phone", attach="pelvis", offset=(0.0, 0.171, 0.262), rot=(-20.0, 0.0, 3.0),
             size=(0.044, 0.091, 0.0055))
BIRD_SIZE = 182
Z0, Z1 = 0.84, 0.97
WAKE = 70


def cam():
    return R.Camera(scale=SCALE, target=TARGET, center=(RW / 2.0, RH / 2.0), size=(RW, RH), yaw=CAM_YAW,
                    pitch=CAM_PITCH)


# ============================================================================ acting

def base_pose():
    """The S04 pose (looking at the door, hands on the knees, a little wider for the phone)."""
    p = R.pose_sit_step(0.30)
    p.look_at(np.array([0.0, 1.05, 1.6]), amount=1.0)
    W = p.fk()
    for s, sx in (("L", 1), ("R", -1)):
        Rk, tk = W["knee_" + s]
        p.reach(s, tk + np.array([0.030 * sx, 0.052, -0.020]))
        p.set("wrist_" + s, pitch=-10, yaw=-20)
    return p


def phone_center(p):
    W = p.fk()
    Rp, tp = W["pelvis"]
    Rph = Rp @ R.euler(*PHONE["rot"])
    c = tp + Rp @ np.array(PHONE["offset"])
    n = Rph @ np.array([0.0, 0.0, 1.0])
    return c, n


def look_pose(t):
    """t 0 = door pose .. 1 = head bowed to the phone (overshoot allowed a little)."""
    p0 = base_pose()
    p1 = base_pose()
    p1.set("torso", pitch=8.5)
    p1.set("neck", pitch=3.0)
    p1.set("head", pitch=8.0, yaw=-4.0, roll=-3.0)       # bowed toward the phone (the eyes do the rest)
    if t <= 1.0:
        return R.lerp_pose(p0, p1, max(0.0, t))
    p = R.lerp_pose(p0, p1, 1.0)
    p.rot["head"] = p.rot["head"] @ R.euler(4.0 * (t - 1.0) / 0.05, 0, 0)
    return p


# drawing table: frame -> (screen_on, eye_glow, head t)
ST = CC.end_state()
G0 = ST["eye_glow"]
TABLE = [
    (0, False, G0, 0.0),
    (WAKE, True, G0, 0.0),
    (75, True, 0.55, 0.0),
    (77, True, 0.22, 0.0),       # flicker 1
    (79, True, 0.62, 0.12),
    (81, True, 0.28, 0.32),      # flicker 2
    (83, True, 0.70, 0.58),
    (85, True, 0.70, 0.82),
    (87, True, 0.70, 0.97),
    (89, True, 0.70, 1.04),      # overshoot
    (91, True, 0.70, 1.0),
    (93, True, 0.70, 1.0),       # settled (antenna at rest) - hold to the end
]
DFR = [r[0] for r in TABLE]


def drawing_of(f):
    k = 0
    for i, f0 in enumerate(DFR):
        if f >= f0:
            k = i
    return k


def lid_for(glow):
    return float(np.clip(ST["eyelid"] - 0.22 * (glow - G0) / 0.35, 0.06, ST["eyelid"]))


def antenna_secs():
    """Spring-lagged antenna for the head tilt (sampled at the drawings)."""
    pos, heads = [], []
    for f in range(N):
        _, _, _, t = TABLE[drawing_of(f)]
        W = look_pose(t).fk()
        pos.append(W["antenna"][1] + W["antenna"][0] @ np.array([0, 0.12, 0]))
        heads.append(W["head"][0])
    lag = R.spring_lag(np.array(pos), stiffness=60.0, damping=7.0)
    out = []
    for i, f0 in enumerate(DFR):
        base = R.Secondary(antenna_droop=ST["droop"])
        if f0 < 79 or f0 >= 93:
            out.append(base)
        else:
            out.append(R.lag_to_secondary(lag[f0], heads[f0], gain_antenna=160.0, gain_scarf=2.0, base=base))
    return out


def draw_job(i):
    """Render drawing i of TABLE -> CC.Drawing (top-level for the pool)."""
    f0, scr, glow, t = TABLE[i]
    p = look_pose(t)
    c, n = phone_center(p)
    face = R.Face("neutral", eye_glow=glow, eyelid=lid_for(glow), look=(0.05 - 0.10 * min(t, 1.0), 0.10 - 0.85 * min(t, 1.0)),
                  screen_on=scr)
    L = CC.morning_light_local()
    fr = R.render(p, cam(), L, face=face, sec=antenna_secs()[i], props=[R.Prop(**PHONE)],
                  overgrowth=ST["overgrowth"], nest=ST["nest"], drawing_index=(0 if i == 0 else 10 + i),
                  point_lights=[(c + n * 0.03, 0.36)], moss_detail=1.0)
    d = CC.Drawing.of(fr, dust=ST["dust"])
    d.anchors["_light"] = np.asarray(L.direction)
    W = p.fk()
    cm = cam()
    d.anchors["shoulder_top"] = cm.project(W["shoulder_L"][1] + np.array([0.0, 0.085, 0.01]))
    hc = W["wrist_L"][1] + W["wrist_L"][0] @ np.array([0, -R.HAND_OFF, 0])
    d.anchors["mitten_top"] = cm.project(hc + np.array([0.0, 0.048, 0.0]))
    return d


# ======================================================================== camera move

def view_at(f, D):
    """(center x, center y, zoom) of the output camera on the robot canvas."""
    a0 = D[0].anchors
    head = 0.5 * (np.asarray(a0["head_top"]) + np.asarray(a0["mouth"]))
    lap = np.asarray(a0["phone"])
    top = np.array([head[0] - 10, head[1] - 40.0])
    low = 0.45 * head + 0.55 * lap
    low = np.array([low[0], low[1] + 10.0])
    u = float(core.smoothstep(18, 47, f + 0.5))
    u = u * u * (3 - 2 * u)
    c = top + (low - top) * u
    z = Z0 + (Z1 - Z0) * u
    z = z * (1.0 + 0.05 * float(core.ease_in_out(np.clip((f - 72) / 40.0, 0, 1), 2.0)))
    return c, z


# ======================================================================== the bird

def bird_state(f, D):
    """-> (pose, foot xy (robot canvas px), facing, lift px, drawing idx).
    nest (left rim, facing her chicks) -> far shoulder -> far mitten beside the phone, pecks the
    right part of the display (facing left)."""
    a = D[0].anchors
    nest = np.asarray(a["nest"]) + np.array([112.0, 4.0])
    sh = np.asarray(a["shoulder_top"])
    stand = np.asarray(a["mitten_top"]) + np.array([4.0, 0.0])

    def arc(p0, p1, u, h):
        u = float(np.clip(u, 0, 1))
        p = p0 + (p1 - p0) * u
        return np.array([p[0], p[1] - h * 4 * u * (1 - u)])
    if f < 20:
        pose = "head_turn" if 8 <= f < 14 else "perch"
        return pose, nest, 1, 0.0, 0
    if f < 24:                                   # anticipation crouch
        return ("peck" if f >= 22 else "perch"), nest + [0, 3], 1, 0.0, 1
    if f < 30:                                   # hop 1: nest -> shoulder (flap on twos)
        k = (f - 24) // 2
        u = (k * 2 + 1) / 6.0
        return ("flap0", "flap1", "flap2")[k % 3], arc(nest, sh, u, 80), 1, 0.0, 2 + k
    if f < 35:
        return ("hop" if f < 32 else ("perch" if f < 34 else "head_turn")), sh, (1 if f < 33 else -1), 0.0, 6
    if f < 42:                                   # hop 2: shoulder -> mitten
        k = (f - 35) // 2
        u = (k * 2 + 1) / 7.0
        return ("flap2", "flap0", "flap1", "flap2")[k % 4], arc(sh, stand, u, 50), -1, 0.0, 7 + k
    if f < 46:
        return ("hop" if f < 44 else "perch"), stand, -1, 0.0, 11
    for pf in (50, 58, 67):
        if pf - 1 <= f <= pf + 1:
            return "peck", stand, -1, 0.0, 12
    if f < WAKE:
        return ("head_turn" if 61 <= f < 64 else "perch"), stand, -1, 0.0, 13
    # startle: jump up with a flap, land on the outer side of the mitten
    land = stand + np.array([34.0, 4.0])
    if f < 80:
        k = (f - WAKE) // 2
        lifts = (16, 40, 48, 32, 10)
        poses = ("flap0", "flap1", "flap2", "flap0", "hop")
        u = (f - WAKE + 1) / 10.0
        p = stand + (land - stand) * u
        return poses[min(k, 4)], p, -1, float(lifts[min(k, 4)]), 14 + k
    if 100 <= f < 108:
        return "head_turn", land, -1, 0.0, 20
    return "perch", land, -1, 0.0, 21


CHICK_EVENTS = {6: 0.85, 7: 0.9, 8: 0.5, 12: 0.8, 13: 0.9, 14: 0.4}


def chicks_at(f):
    """[(u, size, rise, gape, tilt, blink, di, facing)] for the two nestlings."""
    pop = float(core.smoothstep(1, 5, f))
    gA = CHICK_EVENTS.get(f, 0.0)
    tiltA = 0.18 if 5 <= f < 16 else 0.05
    riseA = 10 + 14 * pop + (3 if gA > 0.6 else 0)
    blinkB = f in (30, 31, 58)
    gB = 0.5 if f in (WAKE + 1, WAKE + 2) else 0.0
    return [(-1.05, 104, 100, gB, -0.10, blinkB, 1, -1),
            (-0.50, 118, 78 + riseA, gA, tiltA, False, 2 + (f // 2) % 2 if gA > 0 else 0, -1)]


# ======================================================================== the frame

_S = {}


def _init(drawings, plate):
    _S["D"] = drawings
    _S["plate"] = plate
    _S["dust"] = fx.Dust((SHOT, "dust"), 110, (0, 0, 2300, 1500), size=(1.0, 3.2), drift=0.20)


def _glow_amount(f):
    if f < WAKE:
        return 0.0
    if f == WAKE:
        return 0.55
    return 1.0


def render_frame(f):
    D = _S["D"]
    d = D[drawing_of(f)]
    c, z = view_at(f, D)
    # robot-canvas layer: robot + screen light + chicks + bird (straight RGB over the plate later)
    rgba = d.rgba.astype(F32)
    amt = _glow_amount(f)
    if amt > 0:
        lit = d.masks.get("point_lit_0")
        if lit is not None:
            rgba = CC.screen_light(rgba, lit, 0.55 * amt)
    lay = np.zeros((RH, RW, 4), F32)
    h, w = rgba.shape[:2]
    lay[d.y0:d.y0 + h, d.x0:d.x0 + w] = rgba
    lay_rgb = lay[..., :3] * lay[..., 3:4]           # premultiplied work canvas
    acc_a = lay[..., 3:4].copy()
    L = np.asarray(d.anchors["_light"])
    cm = cam()
    blight = CC.screen_light_dir(cm, L)
    # chicks (inside the nest) and the bird, drawn into a premultiplied layer
    tmp = np.zeros((RH, RW, 3), F32)
    tmp_a = np.zeros((RH, RW, 1), F32)

    def put(img, x, y):
        hh, ww = img.shape[:2]
        xi, yi = int(round(x)), int(round(y))
        xa, ya, xb, yb = max(0, xi), max(0, yi), min(RW, xi + ww), min(RH, yi + hh)
        if xb <= xa or yb <= ya:
            return
        s = img[ya - yi:yb - yi, xa - xi:xb - xi]
        a = s[..., 3:4]
        tmp[ya:yb, xa:xb] = tmp[ya:yb, xa:xb] * (1 - a) + s[..., :3] * a
        tmp_a[ya:yb, xa:xb] = a + tmp_a[ya:yb, xa:xb] * (1 - a)
    if "nest_rim" in d.anchors and f < 50:
        can_c = np.zeros((RH, RW, 3), F32)
        # draw chicks onto a transparent layer via a 4-channel trick
        rim = d.anchors["nest_rim"]
        for ch in chicks_at(f):
            sub = np.zeros((RH, RW, 4), F32)
            CC_paste_chick(sub, rim, ch, blight)
            a = sub[..., 3:4]
            tmp[...] = tmp * (1 - a) + sub[..., :3] * a
            tmp_a[...] = a + tmp_a * (1 - a)
    pose, foot, fac, lift, di = bird_state(f, D)
    img, info = CC.bird(pose, BIRD_SIZE, di, fac, blight)
    if f >= WAKE:
        img = img.copy()
        img[..., :3] = np.clip(img[..., :3] + 0.22 * amt * CC.SCREEN_RGB * (0.3 + 0.7 * img[..., :3]), 0, 1)
    put(img, foot[0] - info["foot"][0], foot[1] - info["foot"][1] - lift)
    lay_rgb = lay_rgb * (1 - tmp_a) + tmp * tmp_a
    acc_a = tmp_a + acc_a * (1 - tmp_a)
    # emissive (eye lamps + lit screen) on the robot canvas
    emi = np.zeros((RH, RW, 3), F32)
    emi[d.y0:d.y0 + h, d.x0:d.x0 + w] = d.emissive.astype(F32)
    # camera: crop robot canvas -> output
    rob_rgb = core.view_crop(lay_rgb, c[0], c[1], z, CC.OUT_WH, border="transparent", interp="lanczos")
    rob_a = core.view_crop(acc_a[..., 0], c[0], c[1], z, CC.OUT_WH, border="transparent", interp="lanczos")[..., None]
    emi_o = core.view_crop(emi, c[0], c[1], z, CC.OUT_WH, border="transparent", interp="lanczos")
    # background: the S04-end set, behind, with a little parallax
    pc = np.array([905.0, 470.0]) + (c - np.array([RW / 2.0, RH / 2.0])) * 0.18
    bg = CC.plate_crop(_S["plate"], pc[0], pc[1], 2.6 * z, 16.0)
    frame = bg * (1 - rob_a) + rob_rgb
    frame = CC.end_grade(frame)
    # lamp glow (eyes); the screen gets its own soft glow
    eye = emi_o.copy()
    frame = CC_add_glow(frame, eye, amount=0.32, core_gain=0.12)
    # real screen
    if f >= WAKE:
        q = (np.asarray(d.anchors["phone_screen"]) - c) * z + np.array([CC.OUT_WH[0] / 2.0, CC.OUT_WH[1] / 2.0])
        m = core.view_crop(d.full("phone_screen") if False else _mask_full(d), c[0], c[1], z, CC.OUT_WH,
                           border="transparent", interp="lanczos")
        # bird in front of the screen hides it
        frame, sm = CC.paint_screen(frame, d, CC.ui_image("landing.png"), brightness=(0.75 if f == WAKE else 1.0),
                                    quad=q, mask=np.clip(m - rob_bird_mask(tmp_a, c, z), 0, 1))
        halo = fx.dof_blur(np.dstack([sm, sm, sm]).astype(F32), 18.0)
        frame = frame + halo * CC.SCREEN_RGB[None, None, :] * 0.10 * amt
    # dust motes drifting in the door light (in front of the robot, parallax)
    lm = _door_light_mask()
    frame = _S["dust"].draw(frame, GLOBAL0 + f, light_mask=lm, color=(1.0, 0.95, 0.84), strength=0.55,
                            offset=((c[0] - RW / 2.0) * 0.35 + 150, (c[1] - RH / 2.0) * 0.35 + 200), zoom=1.0)
    return fx.finish(np.clip(frame, 0, 1), PRESET, GLOBAL0 + f, out_uint8=True)


def _mask_full(d):
    W, H = RW, RH
    out = np.zeros((H, W), F32)
    m = d.masks.get("phone_screen")
    if m is not None:
        h, w = m.shape
        out[d.y0:d.y0 + h, d.x0:d.x0 + w] = m.astype(F32)
    return out


def rob_bird_mask(tmp_a, c, z):
    return core.view_crop(tmp_a[..., 0], c[0], c[1], z, CC.OUT_WH, border="transparent", interp="lanczos")


_LM = {}


def _door_light_mask():
    if "m" not in _LM:
        yy, xx = np.mgrid[0:CC.OUT_WH[1], 0:CC.OUT_WH[0]].astype(F32)
        u = (xx / CC.OUT_WH[0]) * 0.85 - (yy / CC.OUT_WH[1]) * 0.25
        _LM["m"] = np.clip((u - 0.18) / 0.55, 0, 1) ** 1.3
    return _LM["m"]


def CC_add_glow(frame, emi, amount, core_gain):
    from shots import genkan_common as GC
    return GC.add_glow(frame, emi, amount=amount, core_gain=core_gain)


def CC_paste_chick(sub4, rim, ch, light):
    """Chick into a transparent RGBA layer (premultiplied-safe straight alpha)."""
    rgb = np.zeros(sub4.shape[:2] + (3,), F32)
    a = np.zeros(sub4.shape[:2] + (1,), F32)
    tmp = np.concatenate([rgb, a], -1)
    # paste via CC.paste_chicks on an RGB canvas twice (black / white) to recover alpha
    blk = np.zeros(sub4.shape[:2] + (3,), F32)
    wht = np.ones(sub4.shape[:2] + (3,), F32)
    CC.paste_chicks(blk, rim, [ch], light=light)
    CC.paste_chicks(wht, rim, [ch], light=light)
    al = 1.0 - (wht - blk).mean(-1, keepdims=True)
    al = np.clip(al, 0, 1)
    col = np.where(al > 1e-4, blk / np.maximum(al, 1e-4), 0)
    sub4[..., :3] = col
    sub4[..., 3:4] = al
    return sub4


# ============================================================================ cues

def cues():
    return {
        "shot": SHOT, "frames": N, "fps": 30, "global_start_frame": GLOBAL0,
        "chick_peeps": [6, 12],
        "bird_hops": [{"takeoff": 24, "land": 30, "where": "nest -> shoulder"},
                      {"takeoff": 35, "land": 42, "where": "shoulder -> left mitten on the lap, beside the phone"}],
        "wing_flaps": [24, 26, 28, 35, 37, 39, 41, 70, 72, 74],
        "pecks": [50, 58, 67],
        "screen_wake": WAKE,
        "bird_startle": {"jump": WAKE, "land": 80},
        "bird_head_turn": [100, 108],
        "eye_flickers": {"on": 75, "off": [77, 81], "full": 83, "glow": [round(G0, 2), 0.7]},
        "head_tilt": [79, 91],
        "camera": "tilts down from the nest to the lap f18-47, slow push-in f72-112",
        "sound_hints": {"room_tone_dust": [0, 120], "chick_peep": [6, 12], "tiny_feet_land": [30, 42, 80],
                        "screen_glow_hum": [70, 120], "lamp_flicker_buzz": [75, 83]},
    }


def main(argv):
    t0 = time.time()
    workers = int(os.environ.get("CLOSEUP_WORKERS", "4"))   # <= 4; 3 while other renders run
    jobs = list(range(len(TABLE)))
    if "--still" in argv:
        need = sorted({drawing_of(int(a)) for a in argv[argv.index("--still") + 1:] if a.isdigit()} | {0})
        jobs = need
    tj = time.time()
    got = CC.drawings(SHOT, draw_job, jobs, workers, reuse="--reuse" in argv,
                         redo=[int(x) for x in argv[argv.index("--redo") + 1].split(",")] if "--redo" in argv else ())
    drawings = [got.get(i, got[0]) for i in range(len(TABLE))]
    t_draw = time.time() - tj
    plate, _ = CC.set_plate_morning(grade=False)
    if "--still" in argv:
        fs = [int(a) for a in argv[argv.index("--still") + 1:] if a.isdigit() and argv[argv.index(a) - 1] != "--redo"]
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
    print(f"[{SHOT}] wrote {out} ({N} frames): drawings {t_draw:.1f}s ({len(TABLE)}), frames {t_frames:.1f}s, "
          f"total {time.time() - t0:.1f}s; end state from {ST['source']}", flush=True)


if __name__ == "__main__":
    main(sys.argv[1:])
