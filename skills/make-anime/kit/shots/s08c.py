"""S08c - the red day's night, close-up: the robot hugs the parcel, 90 frames (1:08.0-1:11.0).

Bulb light (#FFC878) from above-left, ambient #34406B, the night genkan blurred behind.  No moss
any more, scarf on.  f0 = the end of receive_box (S08b); f0-20 it settles into a tight hug
(head tilts onto the box, small overshoot); f20 happy arcs + one small bounce on twos.  f45-60 the
mejiro flies in and lands on the box top (flap -> perch); f60-90 hold, the bird turns its head,
the antenna wiggles once.

    ./.venv/bin/python shots/s08c.py               # renders/S08c.mp4 + review + cues
    ./.venv/bin/python shots/s08c.py --still 0 24 52 80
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

SHOT = "S08c"
N = 90
GLOBAL0 = 2040           # 1:08.0
PRESET = "red_night"
KEY_FRAMES = (12, 30, 70)
F32 = np.float32

RW, RH = 1980, 1120
SCALE = 1060.0
CAM_YAW, CAM_PITCH = -24.0, 6.0
TARGET = (0.0, 0.712, 0.12)                 # head + antenna + the whole parcel
BIRD_SIZE = 126
LAND = 58

# drawing keys: frame -> (hug t, bounce m, expression mix happy, antenna wiggle deg)
TABLE = [
    (0, 0.00, 0.000, 0.0, 0.0),
    (4, 0.35, 0.000, 0.0, 0.0),
    (8, 0.75, 0.000, 0.0, 0.0),
    (12, 1.05, 0.000, 0.0, 0.0),    # squeeze key (overshoot)
    (14, 1.00, 0.000, 0.0, 0.0),
    (20, 1.00, -0.006, 1.0, 0.0),   # happy arcs, anticipation down
    (22, 1.00, 0.012, 1.0, 0.0),
    (24, 1.00, 0.018, 1.0, 0.0),    # top of the bounce
    (26, 1.00, -0.005, 1.0, 0.0),   # land, tiny squash
    (28, 1.00, 0.000, 1.0, 0.0),
    (30, 1.00, 0.000, 1.0, 0.0),    # rest (antenna settled) - hold
    (76, 1.00, 0.000, 1.0, 16.0),   # antenna wiggle once
    (78, 1.00, 0.000, 1.0, -11.0),
    (80, 1.00, 0.000, 1.0, 6.0),
    (82, 1.00, 0.000, 1.0, -3.0),
    (84, 1.00, 0.000, 1.0, 0.0),
]
DFR = [r[0] for r in TABLE]


def cam():
    return R.Camera(scale=SCALE, target=TARGET, center=(RW / 2.0, RH / 2.0), size=(RW, RH), yaw=CAM_YAW,
                    pitch=CAM_PITCH)


def drawing_of(f):
    k = 0
    for i, f0 in enumerate(DFR):
        if f >= f0:
            k = i
    return k


def mat_to_euler(M):
    """R = ry(yaw) @ rx(pitch) @ rz(roll) -> (pitch, yaw, roll) degrees."""
    p = np.degrees(np.arcsin(np.clip(-M[1, 2], -1, 1)))
    y = np.degrees(np.arctan2(M[0, 2], M[2, 2]))
    r = np.degrees(np.arctan2(M[1, 0], M[1, 1]))
    return float(p), float(y), float(r)


def hug_tight():
    p = R.pose_hug_box()
    p.set("torso", pitch=1.0)
    p.set("neck", pitch=6.0)
    p.set("head", pitch=5.0, roll=13.0, yaw=-6.0)
    W = p.fk()
    Rt, tt = W["torso"]
    for s, sx in (("L", 1), ("R", -1)):
        tgt = tt + Rt @ np.array([0.135 * sx, 0.150, 0.300])
        p.reach(s, tgt, pole=Rt @ np.array([0.9 * sx, -0.3, -0.2]))
        p.set("wrist_" + s, yaw=-42, roll=-12)
    return p


HUG_OFF = np.array([0.0, 0.150, 0.292])


def pose_and_box(t, bounce):
    """t 0 = receive_box(1.0) (end of S08b) .. 1 = tight hug.  Parcel as a world prop."""
    p0, box0 = R.receive_box(1.0)
    p1 = hug_tight()
    W1 = p1.fk()
    Rt1, tt1 = W1["torso"]
    c1 = tt1 + Rt1 @ HUG_OFF
    R1 = Rt1
    c0 = np.asarray(box0.offset, np.float64)
    R0 = R.euler(*box0.rot)
    tc = float(np.clip(t, 0, 1))
    if t <= 1.0:
        p = R.lerp_pose(p0, p1, tc)
    else:
        p = p1.copy()
        p.rot["head"] = p.rot["head"] @ R.euler(3.0 * (t - 1) / 0.05, 0, 2.0 * (t - 1) / 0.05)
    c = c0 + (c1 - c0) * tc
    Rm = R.slerp_mat(R0, R1, tc)
    p.root_pos = p.root_pos + np.array([0.0, bounce, 0.0])
    c = c + np.array([0.0, bounce, 0.0])
    box = R.Prop("parcel", attach="world", offset=tuple(c), rot=mat_to_euler(Rm), size=R.HUG_PARCEL["size"])
    return p, box, c, Rm


def secondaries():
    pos, heads = [], []
    for f in range(N):
        _, t, b, _, _ = TABLE[drawing_of(f)]
        p, _, _, _ = pose_and_box(t, b)
        W = p.fk()
        pos.append(W["antenna"][1] + W["antenna"][0] @ np.array([0, 0.12, 0]))
        heads.append(W["head"][0])
    lag = R.spring_lag(np.array(pos), stiffness=60.0, damping=6.0)
    out = []
    for i, (f0, t, b, mix, wig) in enumerate(TABLE):
        if 2 <= f0 <= 28:
            sec = R.lag_to_secondary(lag[f0], heads[f0], gain_antenna=170.0, gain_scarf=3.0)
        else:
            sec = R.Secondary()
        if wig:
            ab = sec.antenna_bend
            sec = R.Secondary(antenna_bend=(ab[0] + 0.3 * wig, ab[1] + wig), scarf_wind=sec.scarf_wind)
        out.append(sec)
    return out


def light():
    """Bulb (#FFC878) above-left, blue ambient - the S08b bulb settings (door_common.light_bulb)
    seen from the front: key from above-left, a warm rim from the bulb behind/above."""
    from dataclasses import replace
    toward = np.array([-0.52, 0.60, 0.61])        # above-left and a little in front: the face is lit
    toward = toward / np.linalg.norm(toward)
    rim = np.array([-0.30, 0.80, -0.52])
    rim = rim / np.linalg.norm(rim)
    return replace(R.light_night(), direction=tuple(toward), key_tint=0.45, key_gain=0.95, rim_color="#FFC878",
                   rim_dir=tuple(rim), rim_width=0.012, rim_gain=0.9)


def draw_job(i):
    f0, t, b, mix, wig = TABLE[i]
    p, box, c, Rm = pose_and_box(t, b)
    face = R.Face("neutral", mix_to="happy", mix=mix, eye_glow=0.95, eyelid=0.0, look=(0.08, -0.25))
    fr = R.render(p, cam(), light(), face=face, sec=secondaries()[i], props=[box], overgrowth=0.0, nest=0.0,
                  drawing_index=(0 if i == 0 else 50 + i))
    d = CC.Drawing.of(fr, dust=0.0)
    top = c + Rm @ np.array([0.035, R.HUG_PARCEL["size"][1], 0.010])
    d.anchors["box_top"] = cam().project(top)
    d.anchors["_light"] = np.asarray(light().direction)
    return d


# ======================================================================== the frame

_S = {}


def _init(drawings, plate):
    _S["D"] = drawings
    _S["plate"] = plate


def bird_state(f, d_land):
    """-> None or (pose, foot xy (robot canvas px), facing, drawing idx)."""
    if f < 45:
        return None
    land = np.asarray(d_land.anchors["box_top"], np.float64)
    if f < LAND:
        u = (f - 45) / float(LAND - 45)
        u2 = float(core.ease_out(u, 2.0))
        start = land + np.array([520.0, -430.0])
        p = start + (land - start) * u2
        p = p + np.array([0.0, -60.0 * 4 * u2 * (1 - u2)])
        k = ((f - 45) // 2) % 3
        return ("flap0", "flap1", "flap2")[k], p, -1, 1 + (f - 45) // 2
    if f < LAND + 2:
        return "hop", land, -1, 9
    if 68 <= f < 76:
        return "head_turn", land, -1, 10
    return "perch", land, -1, 11


def render_frame(f):
    D = _S["D"]
    d = D[drawing_of(f)]
    rgba = d.rgba.astype(F32)
    lay = np.zeros((RH, RW, 4), F32)
    h, w = rgba.shape[:2]
    lay[d.y0:d.y0 + h, d.x0:d.x0 + w] = rgba
    rgb = lay[..., :3] * lay[..., 3:4]
    al = lay[..., 3:4].copy()
    bs = bird_state(f, D[drawing_of(max(f, 30))])
    if bs is not None:
        pose, foot, fac, di = bs
        bl = CC.screen_light_dir(cam(), np.asarray(d.anchors["_light"]))
        img, info = CC.bird(pose, BIRD_SIZE, di, fac, bl)
        img = img.copy()
        img[..., :3] = np.clip(img[..., :3] * np.array([1.0, 0.86, 0.70], F32) * 0.92, 0, 1)
        sub = np.zeros((RH, RW, 4), F32)
        CC.paste_over(sub[..., :3], img, foot[0] - info["foot"][0], foot[1] - info["foot"][1])
        ha = np.zeros((RH, RW, 3), F32)
        a4 = img.copy()
        a4[..., :3] = 1.0
        CC.paste_over(ha, a4, foot[0] - info["foot"][0], foot[1] - info["foot"][1])
        a = ha[..., :1]
        col = np.where(a > 1e-4, sub[..., :3] / np.maximum(a, 1e-4), 0)
        rgb = rgb * (1 - a) + col * a
        al = a + al * (1 - a)
    emi = np.zeros((RH, RW, 3), F32)
    emi[d.y0:d.y0 + h, d.x0:d.x0 + w] = d.emissive.astype(F32)
    z = 1.0 + 0.03 * float(core.ease_in_out(f / (N - 1.0), 2.0))
    cx, cy = RW / 2.0, RH / 2.0
    rob = core.view_crop(rgb, cx, cy, z, CC.OUT_WH, border="transparent", interp="lanczos")
    ra = core.view_crop(al[..., 0], cx, cy, z, CC.OUT_WH, border="transparent", interp="lanczos")[..., None]
    emo = core.view_crop(emi, cx, cy, z, CC.OUT_WH, border="transparent", interp="linear")
    bg = CC.plate_crop(_S["plate"], 820.0, 470.0, 2.1 * z, 18.0)
    frame = bg * (1 - ra) + np.clip(rob, 0, None)
    from shots import genkan_common as GC
    frame = GC.add_glow(frame, emo, amount=0.26, core_gain=0.10)
    return fx.finish(np.clip(frame, 0, 1), PRESET, GLOBAL0 + f, out_uint8=True)


def cues():
    return {
        "shot": SHOT, "frames": N, "fps": 30, "global_start_frame": GLOBAL0,
        "hug_squeeze": {"start": 0, "key": 12, "settle": 14},
        "happy_eyes": 20,
        "bounce": {"up": 22, "peak": 24, "land": 26},
        "bird": {"flaps": list(range(45, LAND, 2)), "lands_on_box": LAND, "head_turn": [68, 76]},
        "antenna_wiggle": [76, 86],
        "sound_hints": {"happy_chirp_electronic": 20, "box_cardboard_squeeze": 10, "soft_landing_on_box": LAND,
                        "bird_chirp": 70, "antenna_boing": 76, "night_room_tone": [0, 90]},
    }


def main(argv):
    t0 = time.time()
    workers = int(os.environ.get("CLOSEUP_WORKERS", "4"))   # <= 4; 3 while other renders run
    tj = time.time()
    jobs = list(range(len(TABLE)))
    if "--still" in argv:
        jobs = sorted({drawing_of(int(a)) for a in argv[argv.index("--still") + 1:] if a.isdigit()} | {0})
    got = CC.drawings(SHOT, draw_job, jobs, workers, reuse="--reuse" in argv,
                         redo=[int(x) for x in argv[argv.index("--redo") + 1].split(",")] if "--redo" in argv else ())
    drawings = [got.get(i, got[jobs[0]]) for i in range(len(TABLE))]
    t_draw = time.time() - tj
    plate = CC.set_plate_night()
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
          f"total {time.time() - t0:.1f}s", flush=True)


if __name__ == "__main__":
    main(sys.argv[1:])
