"""S03 - genkan interior, spring morning, 150 frames (0:11.0-0:16.0).

The robot sits on the agari-gamachi facing the sliding door, waiting.  It glances back at the
table clock on the shoe cabinet and returns to the door.  Locked-off camera with a very slow
push-in (zoom 1.00 -> 1.03, ease in/out).  Dust motes drift in the light shafts.  The clock's
painted hands are repainted to a morning time (GC.CLOCK_MORNING, 8:15; S04 spins on from it).

Acting (drawings on twos while moving, holds pixel-static):
  f0-35   hold on the door, blink f20-22
  f36     anticipation (head dips + counter-turn, eyes flick toward the clock first)
  f38-44  head/neck/torso turn toward the clock (antenna lags), f44 key (+overshoot)
  f46-50  settle + antenna follow-through, then hold on the clock to f80
  f81     anticipation, f83-91 back to the door, f91 key, f93-97 tiny settle
  f99-150 hold on the door, blink f122-124

    ./.venv/bin/python shots/s03.py            # render renders/S03.mp4 + review + cues
    ./.venv/bin/python shots/s03.py --still 0 40 60   # just a few frames into review/
"""
from __future__ import annotations

import json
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
from shots import genkan_common as GC  # noqa: E402

SHOT = "S03"
N = 150
GLOBAL0 = 330            # 0:11.0 at 30 fps (grain seed = global frame)
PRESET = "spring_morning"
ZOOM0, ZOOM1 = 1.00, 1.03
KEY_FRAMES = (0, 60, 130)

# --------------------------------------------------------------------------- acting

# drawing frames -> (turn amount 0 door .. 1 clock (may overshoot), anticipation, eyelid, eyes)
#   turn:  0 = looking at the near door panel, 1 = looking at the clock
#   antic: anticipation drawing (head dips, tiny counter-turn)
#   lid:   eyelid 0 open .. 1 closed
#   eye:   iris blend 0 door .. 1 clock
TIMELINE = [
    (0, 0.00, 0.0, 0.00, 0.0),
    (20, 0.00, 0.0, 0.60, 0.0),     # blink
    (21, 0.00, 0.0, 1.00, 0.0),
    (22, 0.00, 0.0, 0.45, 0.0),
    (23, 0.00, 0.0, 0.00, 0.0),
    (36, -0.05, 1.0, 0.10, 0.55),   # anticipation: eyes flick first, head dips & counters
    (38, 0.10, 0.4, 0.00, 0.90),
    (40, 0.42, 0.0, 0.00, 1.00),
    (42, 0.82, 0.0, 0.00, 1.00),
    (44, 1.06, 0.0, 0.00, 1.00),    # key, a touch past
    (46, 0.985, 0.0, 0.00, 1.00),   # settle back
    (48, 1.00, 0.0, 0.00, 1.00),
    (50, 1.00, 0.0, 0.00, 1.00),    # antenna follow-through ends; hold to f80
    (81, 0.97, 0.6, 0.15, 0.45),    # anticipation: eyes back to the door first, small dip
    (83, 0.86, 0.2, 0.00, 0.05),
    (85, 0.60, 0.0, 0.00, 0.00),
    (87, 0.30, 0.0, 0.00, 0.00),
    (89, 0.09, 0.0, 0.00, 0.00),
    (91, -0.035, 0.0, 0.00, 0.00),  # key, a touch past
    (93, 0.010, 0.0, 0.00, 0.00),   # tiny settle
    (95, 0.00, 0.0, 0.00, 0.00),
    (97, 0.00, 0.0, 0.00, 0.00),
    (122, 0.00, 0.0, 0.55, 0.0),    # blink
    (123, 0.00, 0.0, 1.00, 0.0),
    (124, 0.00, 0.0, 0.45, 0.0),
    (125, 0.00, 0.0, 0.00, 0.0),
]
DRAW_FRAMES = [t[0] for t in TIMELINE]


def drawing_of(frame):
    """Index into TIMELINE of the drawing shown at `frame`."""
    k = 0
    for i, f0 in enumerate(DRAW_FRAMES):
        if frame >= f0:
            k = i
    return k


# --- pose construction -----------------------------------------------------------------

# Hands on the knees a little wider apart, clear of the phone on the lap: the same placement
# as shots/s05a.py base_pose (knee + (0.030 sx, 0.052, -0.020) in the body frame, wrists
# pitch -10 / yaw -20), so the cut S04 -> S05a matches.
HAND_ON_KNEE = (0.030, 0.052, -0.020)


def plant_hands(p):
    """Put both mittens on the knees (S05a's placement), whatever the torso does."""
    Rr = p.root_matrix()
    W = p.fk()
    for s, sx in (("L", 1.0), ("R", -1.0)):
        off = np.array([HAND_ON_KNEE[0] * sx, HAND_ON_KNEE[1], HAND_ON_KNEE[2]])
        p.reach(s, W["knee_" + s][1] + Rr @ off)
        p.set("wrist_" + s, pitch=-10, yaw=-20)
    return p


def _poses(rig):
    """(door pose, clock pose) of the shot."""
    G = rig.G
    door = plant_hands(rig.seated_pose(look_bg=G.near_door_point(1.05)))
    clock = door.copy()
    # glance back over the right shoulder: a little torso twist, more neck, the head does
    # the rest (look_at with amount < 1: the eyes finish the look)
    clock.set("torso", pitch=6.5, yaw=-9.0, roll=1.5)
    clock.set("neck", pitch=0.0, yaw=-18.0)
    clock.look_at(rig.to_robot(G.clock_world()), amount=0.50)
    return door, plant_hands(clock)


def pose_for(rig, turn, antic):
    door, clock = _poses(rig)
    p = _extrapolate(door, clock, turn)
    if antic > 0:
        p.rot["head"] = p.rot["head"] @ R.euler(4.5 * antic, 3.0 * antic, -1.5 * antic)
        p.rot["neck"] = p.rot["neck"] @ R.euler(2.0 * antic, 0.0, 0.0)
    return plant_hands(p)                 # the mittens stay on the knees while the body turns


def _extrapolate(a, b, t):
    """lerp_pose that also works a little outside 0..1 (for overshoots)."""
    if 0.0 <= t <= 1.0:
        return R.lerp_pose(a, b, t)
    base, tgt, u = (b, R.lerp_pose(a, b, 0.9), (t - 1.0) / 0.1) if t > 1 else (a, R.lerp_pose(a, b, 0.1), -t / 0.1)
    p = base.copy()
    for k in R.JOINT_NAMES:
        # rotation delta from tgt to base, applied u more times (small angles)
        d = base.rot[k] @ tgt.rot[k].T
        ang = np.degrees(np.arccos(np.clip((np.trace(d) - 1) / 2, -1, 1)))
        if ang < 1e-4:
            continue
        p.rot[k] = R.slerp_mat(np.eye(3), d, u) @ base.rot[k]
    return p


def face_for(lid, eye):
    look_door = np.array([0.05, 0.18])
    look_clock = np.array([-0.70, 0.30])
    lk = look_door + (look_clock - look_door) * eye
    return R.Face("neutral", eyelid=float(lid), look=(float(lk[0]), float(lk[1])))


def antenna_secondaries(rig):
    """Spring-lagged antenna / scarf for each TIMELINE drawing (evaluated per frame on the
    held drawings, sampled at the drawing frames)."""
    pos = []
    heads = []
    for f in range(N):
        _, turn, antic, _, _ = TIMELINE[drawing_of(f)]
        p = pose_for(rig, turn, antic)
        W = p.fk()
        pos.append(W["antenna"][1] + W["antenna"][0] @ np.array([0, 0.12, 0]))
        heads.append(W["head"][0])
    lag = R.spring_lag(np.array(pos), stiffness=70.0, damping=8.0)
    out = []
    for i, f0 in enumerate(DRAW_FRAMES):
        sec = R.lag_to_secondary(lag[f0], heads[f0], gain_antenna=140.0, gain_scarf=2.5)
        if f0 >= 97 or f0 <= 36 or f0 == 50:      # static holds: no residual wobble
            sec = R.Secondary()
        out.append(sec)
    return out


# ------------------------------------------------------------------- per-process state

_S = {}


def _state():
    if "G" not in _S:
        G = GC.genkan()
        rig = GC.Rig(G)
        _S["G"], _S["rig"] = G, rig
        _S["contact"] = rig.contact_shadow()
        _S["dust"] = fx.Dust((SHOT, "dust"), 170, GC.dust_region(G), size=(0.9, 2.6), drift=0.22)
        _S["shaft_mask"] = GC.shaft_light_mask(G)
    return _S


def _draw_job(i):
    """Render TIMELINE drawing i -> RobotLayer (top-level for the process pool)."""
    S = _state()
    rig = S["rig"]
    f0, turn, antic, lid, eye = TIMELINE[i]
    secs = S.get("secs")
    if secs is None:
        secs = antenna_secondaries(rig)
        S["secs"] = secs
    pose = pose_for(rig, turn, antic)
    return rig.render(pose, face=face_for(lid, eye), sec=secs[i], drawing_index=_drawing_index(i),
                      props=GC.phone_props())          # the (dark) phone on the lap, as in S04 / S05a


def _drawing_index(i):
    """Ink jitter seed: identical drawings (same args) share it so holds/repeats are identical."""
    f0, turn, antic, lid, eye = TIMELINE[i]
    key = (round(turn, 4), round(antic, 3), round(lid, 3), round(eye, 3))
    if key == (0.0, 0.0, 0.0, 0.0):
        return 0
    return 1 + i


def _init_frames(drawings, G=None):
    if G is not None:
        GC.install_genkan(G)
    S = _state()
    S["drawings"] = drawings


def zoom_at(f):
    t = f / float(N - 1)
    return ZOOM0 + (ZOOM1 - ZOOM0) * float(core.ease_in_out(t, 2.0))


def focus_point(S):
    """Canvas point the push-in closes on: the robot's face (between head top and mouth)."""
    a = S["drawings"][0].anchors
    if "head_top" in a and "mouth" in a:
        return 0.5 * (np.asarray(a["head_top"][:2], np.float64) + np.asarray(a["mouth"][:2], np.float64))
    lay = S["drawings"][0]
    h, w = lay.rgba.shape[:2]
    return np.array([lay.x0 + w * 0.5, lay.y0 + h * 0.35])


def render_frame(f):
    S = _state()
    G = S["G"]
    lay = S["drawings"][drawing_of(f)]
    dust = S["dust"]
    sm = S["shaft_mask"]

    def air(canvas):
        return dust.draw(canvas, GLOBAL0 + f, light_mask=sm, color=(1.0, 0.94, 0.80), strength=0.75)

    def room(rm):
        return GC.paint_clock(G, rm, GC.CLOCK_MORNING)      # the table clock reads 8:10 (morning)

    can = GC.compose(G, robot=lay, contact=S["contact"], room_hook=room, air_hook=air)
    out = GC.view(G, can, zoom=zoom_at(f), focus=focus_point(S))
    return fx.finish(out, PRESET, GLOBAL0 + f, out_uint8=True)


# ---------------------------------------------------------------------------- driver

def cues():
    return {
        "shot": SHOT, "frames": N, "fps": 30, "global_start_frame": GLOBAL0,
        "blinks": [{"close": 20, "closed": 21, "open": 23}, {"close": 122, "closed": 123, "open": 125}],
        "head_turns": [
            {"to": "clock", "anticipation": 36, "start": 38, "key": 44, "settle_end": 50,
             "note": "eyes flick at 36, head swings 38-44 (fastest ~40-42), antenna follow-through to 50"},
            {"to": "door", "anticipation": 81, "start": 83, "key": 91, "settle_end": 97},
        ],
        "holds": [[0, 35, "door"], [50, 80, "clock"], [97, 149, "door"]],
        "camera": {"push_in": [0, 149], "zoom": [ZOOM0, ZOOM1]},
        "clock_reads": "%d:%02d" % (int(GC.CLOCK_MORNING), round(GC.CLOCK_MORNING % 1 * 60)),
        "sound_hints": {"clock_tick": "audible during the clock look 44-80",
                        "outside": "birds; distant school chime may sit under 100-150"},
    }


def main(argv):
    t0 = time.time()
    stills = None
    if "--still" in argv:
        stills = [int(a) for a in argv[argv.index("--still") + 1:]]
    workers = 4
    jobs = list(range(len(TIMELINE)))
    if stills is not None:
        need = sorted({drawing_of(f) for f in stills} | {0})
        jobs = need
    G = GC.genkan()                       # one snapshot of the set for the whole render
    print(f"[{SHOT}] rendering {len(jobs)} robot drawings ...", flush=True)
    drawings = GC.prerender(_draw_job, jobs, workers=workers, initializer=GC.install_genkan, initargs=(G,))
    if stills is not None:
        _init_frames(drawings)
        for f in stills:
            img = render_frame(f)
            core.save_image(os.path.join(P_ROOT, "review", f"{SHOT}_f{f:04d}.png"), img)
            print("wrote still", f, flush=True)
        print(f"[{SHOT}] stills done in {time.time() - t0:.1f}s")
        return
    print(f"[{SHOT}] drawings done in {time.time() - t0:.1f}s; frames ...", flush=True)
    keep = set(core.sample_indices(N, 12)) | set(KEY_FRAMES)
    out = os.path.join(P_ROOT, "renders", f"{SHOT}.mp4")
    kept = core.render_video(render_frame, list(range(N)), out, workers=workers, initializer=_init_frames,
                             initargs=(drawings, G), keep=keep)
    GC.sheet_and_keys(kept, N, SHOT, KEY_FRAMES)
    with open(os.path.join(P_ROOT, "renders", f"{SHOT}_cues.json"), "w") as fh:
        json.dump(cues(), fh, indent=1, ensure_ascii=False)
    print(f"[{SHOT}] wrote {out} ({N} frames) in {time.time() - t0:.1f}s", flush=True)


if __name__ == "__main__":
    main(sys.argv[1:])
