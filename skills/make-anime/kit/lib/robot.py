"""ロボ — deterministic 2.5D toon renderer for the main character of 「まちぼうけロボ」.

Owner: robot look-dev agent.  Pure numpy / OpenCV, no network, no external images.

QUICK START
-----------
    from lib import robot as R
    pose = R.pose_stand()                       # or R.pose_sit_step(), R.pose_walk(phase) ...
    cam  = R.Camera(scale=520, target=(0, 0.55, 0), center=(960, 600), size=(1920, 1080))
    fr   = R.render(pose, cam, R.light_spring(), face=R.Face('happy'), drawing_index=3)
    comp = fr.over(background_rgb)              # straight-alpha composite helper

COORDINATES / UNITS
-------------------
* World: meters, right handed, +Y up, ground at y=0.  At root yaw 0 the robot faces +Z
  (toward a yaw-0 camera).  The robot's own LEFT side is +X ('_L' joints / props on 'hand_L').
* Robot size: feet at y=0 .. head dome top ~0.995 m .. antenna ball top ~1.14 m (standing).
  Head = 0.556 m wide, ~39 % of body height.
* Camera (orthographic): `scale` = output px per meter; world point `target` lands on output
  pixel `center` (x right, y down, origin top-left, pixel centers at +0.5).  `yaw` orbits the
  camera around world +Y (positive = camera moves toward +X), `pitch` > 0 = camera above
  looking down.  So "put the robot's seat on the step edge at pixel (x, y)" is simply
  Camera(target=<seat point in world>, center=(x, y), scale=...).
* Joint angles: degrees, Euler order R = Ry(yaw) * Rx(pitch) * Rz(roll) in the parent frame.
  +pitch tilts a joint's +Z (forward) axis down: head nods down, torso leans forward, a hanging
  arm/leg swings BACK (so raise an arm forward with negative pitch, bend an elbow with negative
  pitch, bend a knee with positive pitch).  For '_R' joints yaw and roll are mirrored by
  `Pose.set`, so the same numbers give a symmetric pose; +roll = abduct (away from the body).
  IK helpers (`Pose.reach`) write matrices directly.

OUTPUT (RobotFrame)
-------------------
All images are full frame (H, W) at the camera's output size, float32:
  rgba      (H,W,4) sRGB 0..1, STRAIGHT (non-premultiplied) alpha.  Fills + ink lines.
  line      (H,W,4) line layer only (straight alpha) — already contained in rgba.
  emissive  (H,W,3) additive light (eye lamps, lit phone screen) already multiplied by its
            coverage — add it (optionally blurred) on top of the composite for glow.
  alpha     (H,W)   coverage of the robot (incl. props / moss).
  depth     (H,W)   meters along the camera forward axis (larger = farther), +inf = empty.
            Compare with your own foreground depths (cam.depth_of(world_point)).
  shadow    (H,W)   cast shadow of robot+props on the `receivers` boxes (0..1) or None.
  masks     dict:   'phone_screen' (H,W) visible display area of the phone prop;
                    'key_shade' (H,W) the key light's cel shadow (1 = shadow, incl. cast shadow,
                    premultiplied by coverage) - tint lit / shadow areas per frame with it;
                    'point_lit_<i>' for render(point_lights=...).
  anchors   dict:   name -> np.array([x, y]) output pixels; 'phone_screen' -> (4,2) corners
            TL, TR, BR, BL as seen when reading the display; plus '<name>_depth' floats.
  bbox      (x0, y0, x1, y1) region that contains everything non-empty.

Determinism: identical arguments (incl. drawing_index) => pixel identical output.  The
`drawing_index` seeds only the hand-drawn micro jitter of the ink (<= 0.35 px).

NOTES FOR SHOT SCRIPTS
----------------------
* Hold drawings: render once per drawing (on twos = every 2nd frame, key poses 8-20 frames)
  and reuse the RobotFrame; for camera moves during a hold, translate the finished layer
  instead of re-rendering (re-rendering at a sub-pixel offset changes the ink slightly).
* Sitting on the 30 cm step: pose_sit_step(step_height=0.30) puts the barrel bottom on
  y=0.30 with the knees just past z~0.24 (root at x=z=0).  Build the camera from the seat:
  Camera(scale=s, target=(0, 0.30, 0.16), center=<pixel of the step edge under the robot>).
  Pass the step as receivers=[(-2,-1,-2, 2,0.30,0.16), (-2,-1,0.16, 2,0.0,3)] to get its
  cast shadow in RobotFrame.shadow (multiply your background by the light's shadow tint).
* Placing in the world: set pose.root_pos / pose.root_rot (yaw turns the whole robot) or
  move the camera; pose.stand_on(y) drops the feet onto a floor height.
* Props: Prop('phone'|'parcel'|'shopping_bag', attach='hand_L'|'hand_R'|'torso'|'head'|'world',
  offset=, rot=).  Ready-made: Prop(**PHONE_HOLD) with pose_sit_hold_phone(), Prop(**HUG_PARCEL)
  with pose_hug_box(), Prop('shopping_bag', attach='hand_R') (always hangs vertically).
  The phone display corners come back in anchors['phone_screen'] and the visible display
  pixels in masks['phone_screen']: warp the real screenshot into that quad and multiply by
  the mask.  Face(screen_on=True) makes the display bright + emissive.
* New poses: start from a named pose, then Pose.set(joint, pitch, yaw, roll) /
  Pose.reach(side, world_target, pole) (2-bone IK to the mitten center) / Pose.look_at(p),
  and lerp_pose(a, b, t) for in-betweens (ease the t yourself; add anticipation/overshoot).
  Joints: pelvis torso neck head antenna shoulder_L/R elbow_L/R wrist_L/R hip_L/R knee_L/R
  ankle_L/R; Pose.leg_shift slides both hips forward under the barrel (used for sitting).
* Secondary motion: positions = [pose_f.fk()['head'][1] for each frame f]; lag =
  spring_lag(positions); sec_f = lag_to_secondary(lag[f], pose_f.fk()['head'][0],
  base=Secondary(...)) -> antenna bend + scarf wind with overshoot.  Expressions:
  Face(expression, mix_to=..., mix=t) blends two lamp shapes for an in-between; sad also
  wants Secondary(antenna_droop~0.9) and eyelid~0.15.
* Overgrowth: render(..., overgrowth=0..1, nest=0..1) - moss clumps, flowers and the twig
  nest are anchored to fixed body points (MOSS_ANCHORS) and grow monotonically (each mark has
  its own fixed random stream, so a time-lapse never reshuffles them).  anchors['nest'] is where
  the bird (lib/bird.py, info['foot']) should stand.

REVISION 2 (director review, 2026-11-06)
----------------------------------------
* Shadow tone = shadow_color(base): HSV V x0.80, S +0.05 (less when already saturated), hue
  ~11 deg toward blue-violet, lavender lift for pale colors (cream -> #C4B4C0, mint -> #72A5A5,
  red -> #A82432); the Light's `shadow` color is only a gentle multiply (shadow_tint 0.2-0.55).
  The deep-crease tone is shadow_color applied twice and only in deep occlusion.  The head uses
  Light.head_threshold (N.L < 0.05) so the face stays mostly lit.  Use shadow_color() for
  anything you paint that must sit in the same light (the bird already does).
* Scarf: thick ribbed ring (0.072 m tall, r 0.22 m) under the head rim, knot front-left, tails
  0.30 / 0.18 m x 0.09 m, tassels are thin ink strokes (8 per tail).  Legs: bellows tubes
  #4E5866 (ring lines every 3 cm) + cream enamel boots with a dark sole.  Forehead dent removed.
* New poses: pose_sit_hold_phone_up() + Prop(**PHONE_UP) (phone at chest height, display cheated
  toward a front camera), pose_phone_on_lap() + Prop(**PHONE_ON_LAP) (landscape across the knees,
  for S05a), pose_lie_on_grass(), pose_run(phase) (8 drawings, hop), relaxed pose_stand().
* Motion presets (drawings on twos): d, t = drawing_t(frame, n_frames); then
  rise_from_sit(t) (keys: sit / anticipation -2 cm / push up / +1.5 cm overshoot / settle, see
  rise_keys()), open_sliding_door(t, handle_world_point) (right mitten to the handle, slides +X),
  receive_box(t, box_from) -> (pose, parcel Prop in world space), key_interp(keys, t) for your
  own key lists (ease in/out per segment = hand-drawn spacing).  Render with drawing_index=d.

REVISION 3 (close-ups S05a-S08c, 2026-11-06)
-------------------------------------------
* render(..., point_lights=((world_pos, r0_m), ...)) -> masks['point_lit_<i>']: cel-shaped lit mask
  from a point light (N.L to the point, same group blur as the key light, no occlusion) x falloff
  1/(1+(d/r0)^2).  Tint it yourself (the lit phone screen: shots/closeup_common.screen_light).
* masks['key_shade'] (H,W): the key light's cel shadow (1 = shadow, incl. cast shadow) - tint lit /
  shadow areas per frame without re-rendering.
* render(..., clip_near=depth) hides surfaces nearer than `depth` (Camera.depth_of units): a
  point-of-view camera behind the robot's own head (S05b).
* anchors['nest_rim'] (40, 2): the projected rim of the nest (nestlings sit inside: hide what is
  below the front arc).  Face(glow_max=1.6) lets eye_glow go above 1 (ignition); the default
  clip stays 1.0, so shots that pass e.g. 1.35 look exactly as before.
* No more inf-inf RuntimeWarnings from the depth-gap edges.
* lib/bird.py: draw_chick(size_px, gape, tilt, blink, ...) - a nestling's head + neck.

REVISION 4 (S06a close-up fixes, 2026-11-06) - all opt-in, defaults unchanged
-------------------------------------------------------------------------------
* render(..., moss_detail=1.0): close-up surface for the moss clumps (_paint_clump_closeup):
  same masses / colors / positions / flowers, painted as soft cushions with a cooler dark base,
  fine feathery dabs, fuzzy broken edges, a warm top rim, a few sporophytes, fewer thinner tapered
  blades with light tips; thinner moss outlines.  Default 0 = the look every other shot uses.
* render(..., antenna_part=0..1) (with moss_detail): parts the moss, blades and the nest twigs in
  front of the antenna at rest from 40 % of the stem up, so the stem and ball read above the moss.
* Secondary(antenna_bend_tip=(fwd, side)): extra bend of the tip rod only - lagging wobbles.
* antenna_rest_points(W): world points of the antenna at rest (socket .. ball) for a pose.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field, replace
from typing import Callable, Optional, Sequence

import numpy as np
import cv2

from .ink import (INK, hexc, mix, smoothstep, vnoise3, fbm3, vnoise2, smooth_field,
                  sd_round_rect, gauss, norm_blur, paint_layer)

f32 = np.float32

# ----------------------------------------------------------------------------
# palette (BIBLE §3)
# ----------------------------------------------------------------------------
C_CREAM = hexc('#EFE7D2')
C_CREAM_D = hexc('#DCD2B9')
C_MINT = hexc('#93CDB9')
C_BRASS = hexc('#C9A45C')
C_BRASS_L = hexc('#E5CB8C')
C_BRASS_D = hexc('#98773D')
C_SLATE = hexc('#5E6E7E')
C_FOOT = hexc('#4F5C6B')
C_LEG = hexc('#4E5866')
C_BOOT = C_CREAM
C_SOLE = hexc('#4A4048')
C_BELLOWS = hexc('#3E4656')
C_RED = hexc('#D23B2E')
C_PRIMER = hexc('#9AA3A8')
C_RUST = hexc('#A0623A')
C_AMBER = hexc('#FFC24A')
C_AMBER_HOT = hexc('#FFE9A8')
C_AMBER_DIM = hexc('#5C4630')
C_GLASS = hexc('#283245')
C_GLASS_HALO = hexc('#4B3E3A')
C_CHROME_L = hexc('#EEF1F2')
C_CHROME_M = hexc('#B6BEC8')
C_CHROME_D = hexc('#6C7682')
C_WHITE_HI = hexc('#FFFDF5')
C_IVORY = hexc('#F3EAD3')
C_NEEDLE = hexc('#8E2F24')
C_ROD = hexc('#A9B1BA')
C_KRAFT = hexc('#C8894B')
C_TAPE = hexc('#ECC896')
C_LABEL = hexc('#FAF7F0')
C_LOGO_RED = hexc('#DC2626')
C_LOGO_GREY = hexc('#A8A29E')
C_PHONE = hexc('#2A2F3A')
C_SCREEN_OFF = hexc('#1B2230')
C_PAPER_BAG = hexc('#EDE2CB')
C_LEEK_W = hexc('#F1EFE2')
C_LEEK_G = hexc('#5E8F3C')
C_LEEK_G2 = hexc('#7FA35A')

# flag bits in the G-buffer
FL_EMIS = 1
FL_HI = 2
FL_CHROME = 4
FL_FORCE_SH = 8
FL_PAINT = 16
FL_SCREEN = 32
FL_NOSH = 64
FL_NORIM = 128

# ----------------------------------------------------------------------------
# dimensions (meters)
# ----------------------------------------------------------------------------
PELVIS_STAND_Y = 0.238
TOR_YC, TOR_HH, TOR_R0, TOR_B, TOR_RB = 0.135, 0.175, 0.205, 0.022, 0.06
NECK_Y = 0.305
HEAD_Y = 0.062
SHO = (0.245, 0.242, 0.05)
UA, FA, HAND_OFF = 0.14, 0.13, 0.055
HIP = (0.10, 0.02, 0.02)
THIGH, SHIN = 0.10, 0.10
HB_AX, HB_AZ = 0.278, 0.248        # head band ellipse
HD_AX, HD_AY, HD_AZ, HD_YC = 0.285, 0.19, 0.255, 0.205   # head dome ellipsoid
EYE_R = 0.0615
EYE_Y = 0.125
EYE_X = 0.123
GLASS_R = 0.0465
DENT_C = None   # filled below
DENT_R, DENT_D = 0.042, 0.009


def _dome_point(theta, phi_deg):
    ph = math.radians(phi_deg)
    p = np.array([HD_AX * math.cos(ph) * math.sin(theta), HD_YC + HD_AY * math.sin(ph),
                  HD_AZ * math.cos(ph) * math.cos(theta)], f32)
    n = np.array([p[0] / HD_AX ** 2, (p[1] - HD_YC) / HD_AY ** 2, p[2] / HD_AZ ** 2], f32)
    return p, n / np.linalg.norm(n)


DENT_C, DENT_N = _dome_point(-0.55, 38.0)
ANT_P, ANT_N = _dome_point(2.4, 64.0)
NEST_P, NEST_N = _dome_point(-0.45, 76.0)


def barrel_r(y):
    s = np.clip((y - TOR_YC) / TOR_HH, -1.0, 1.0)
    return TOR_R0 + TOR_B * (1.0 - s * s)


# ----------------------------------------------------------------------------
# rotation helpers
# ----------------------------------------------------------------------------
def rx(a):
    c, s = math.cos(math.radians(a)), math.sin(math.radians(a))
    return np.array([[1, 0, 0], [0, c, -s], [0, s, c]], np.float64)


def ry(a):
    c, s = math.cos(math.radians(a)), math.sin(math.radians(a))
    return np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]], np.float64)


def rz(a):
    c, s = math.cos(math.radians(a)), math.sin(math.radians(a))
    return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]], np.float64)


def euler(pitch=0.0, yaw=0.0, roll=0.0):
    return ry(yaw) @ rx(pitch) @ rz(roll)


def _norm(v):
    v = np.asarray(v, np.float64)
    n = np.linalg.norm(v)
    return v / n if n > 1e-12 else v


def rot_from_to(a, b):
    """Rotation matrix taking unit vector a to unit vector b."""
    a = _norm(a)
    b = _norm(b)
    v = np.cross(a, b)
    c = float(np.dot(a, b))
    if c < -0.999999:
        axis = _norm(np.cross(a, [1, 0, 0]) if abs(a[0]) < 0.9 else np.cross(a, [0, 1, 0]))
        return _axis_angle(axis, 180.0)
    vx = np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])
    return np.eye(3) + vx + vx @ vx * (1.0 / (1.0 + c))


def _axis_angle(axis, deg):
    axis = _norm(axis)
    a = math.radians(deg)
    K = np.array([[0, -axis[2], axis[1]], [axis[2], 0, -axis[0]], [-axis[1], axis[0], 0]])
    return np.eye(3) + math.sin(a) * K + (1 - math.cos(a)) * (K @ K)


def mat2quat(M):
    m = M
    tr = m[0, 0] + m[1, 1] + m[2, 2]
    if tr > 0:
        s = math.sqrt(tr + 1.0) * 2
        q = [0.25 * s, (m[2, 1] - m[1, 2]) / s, (m[0, 2] - m[2, 0]) / s, (m[1, 0] - m[0, 1]) / s]
    elif m[0, 0] > m[1, 1] and m[0, 0] > m[2, 2]:
        s = math.sqrt(1.0 + m[0, 0] - m[1, 1] - m[2, 2]) * 2
        q = [(m[2, 1] - m[1, 2]) / s, 0.25 * s, (m[0, 1] + m[1, 0]) / s, (m[0, 2] + m[2, 0]) / s]
    elif m[1, 1] > m[2, 2]:
        s = math.sqrt(1.0 + m[1, 1] - m[0, 0] - m[2, 2]) * 2
        q = [(m[0, 2] - m[2, 0]) / s, (m[0, 1] + m[1, 0]) / s, 0.25 * s, (m[1, 2] + m[2, 1]) / s]
    else:
        s = math.sqrt(1.0 + m[2, 2] - m[0, 0] - m[1, 1]) * 2
        q = [(m[1, 0] - m[0, 1]) / s, (m[0, 2] + m[2, 0]) / s, (m[1, 2] + m[2, 1]) / s, 0.25 * s]
    q = np.array(q)
    return q / np.linalg.norm(q)


def quat2mat(q):
    w, x, y, z = q
    return np.array([
        [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
        [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
        [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])


def slerp_mat(A, B, t):
    qa, qb = mat2quat(A), mat2quat(B)
    d = float(np.dot(qa, qb))
    if d < 0:
        qb = -qb
        d = -d
    if d > 0.9995:
        q = qa + (qb - qa) * t
    else:
        th = math.acos(d)
        q = (math.sin((1 - t) * th) * qa + math.sin(t * th) * qb) / math.sin(th)
    return quat2mat(q / np.linalg.norm(q))


# ----------------------------------------------------------------------------
# camera / light / face / secondary / props
# ----------------------------------------------------------------------------
@dataclass
class Camera:
    scale: float = 520.0                 # output px per meter
    target: tuple = (0.0, 0.55, 0.0)     # world point mapped to `center`
    center: tuple = (960.0, 540.0)       # output pixel of `target`
    size: tuple = (1920, 1080)           # output (W, H)
    yaw: float = 0.0                     # degrees, orbit around +Y (camera moves toward +X)
    pitch: float = 0.0                   # degrees, + = camera above, looking down
    roll: float = 0.0                    # degrees, image rotation

    def basis(self):
        th, ph = math.radians(self.yaw), math.radians(self.pitch)
        back = np.array([math.sin(th) * math.cos(ph), math.sin(ph), math.cos(th) * math.cos(ph)])
        fwd = -back
        right = _norm(np.cross(fwd, [0, 1, 0]))
        up = np.cross(right, fwd)
        if self.roll:
            Rr = _axis_angle(fwd, -self.roll)
            right, up = Rr @ right, Rr @ up
        return right, up, fwd

    def project(self, P):
        """World point(s) (...,3) -> output pixel coords (...,2)."""
        r, u, f = self.basis()
        rel = np.asarray(P, np.float64) - np.asarray(self.target, np.float64)
        x = self.center[0] + self.scale * (rel @ r)
        y = self.center[1] - self.scale * (rel @ u)
        return np.stack([x, y], -1)

    def depth_of(self, P):
        """Depth value (same convention as RobotFrame.depth) of world point(s)."""
        r, u, f = self.basis()
        rel = np.asarray(P, np.float64) - np.asarray(self.target, np.float64)
        return rel @ f + 20.0

    def unproject(self, x, y, depth):
        r, u, f = self.basis()
        return (np.asarray(self.target) + (x - self.center[0]) / self.scale * r
                - (y - self.center[1]) / self.scale * u + (depth - 20.0) * f)


@dataclass
class Light:
    direction: tuple = (-0.5, 0.72, 0.62)   # world vector TOWARD the key light
    key: str = '#FFF6E6'                    # key light color (lit cel)
    key_tint: float = 0.55                  # how strongly lit areas take the key color
    key_gain: float = 1.0
    shadow: str = '#8C93B8'                 # light's shadow tint (applied as a gentle multiply)
    shadow_tint: float = 0.20               # strength of that multiply (0 = pure shadow_color rule)
    shadow_gain: float = 1.0                # extra darkening of the shadow tone (night < 1)
    dark_gain: float = 1.0                  # extra darkening of the second (deep crease) tone
    threshold: float = 0.18                 # N.L below this = shadow (terminator pushed to light)
    head_threshold: float = 0.05            # the head keeps more of the face lit
    cast: bool = True                       # light-space depth map shadows between parts
    rim_color: Optional[str] = None         # e.g. '#FFC58A' for dusk backlight
    rim_dir: tuple = (0.0, 0.3, -1.0)       # world vector toward the rim light
    rim_width: float = 0.010                # meters
    rim_gain: float = 1.0

    def mults(self):
        """(key multiply, shadow multiply, dark multiply).  The shadow / dark tones themselves
        come from shadow_color(base); these only add the light's gentle tint."""
        k = hexc(self.key)
        k = k / max(float(k.max()), 1e-6)
        key_m = mix(np.ones(3, f32), k, self.key_tint) * self.key_gain
        s = hexc(self.shadow)
        s = s / max(float(s.max()), 1e-6)
        sh_m = mix(np.ones(3, f32), s, self.shadow_tint) * self.shadow_gain
        dk_m = sh_m * self.dark_gain
        return key_m.astype(f32), sh_m.astype(f32), dk_m.astype(f32)


def shadow_color(rgb, hue_shift=11.0, v_mul=0.80, s_add=0.05):
    """Cel shadow tone of a base color (sRGB 0..1, (...,3)).  HSV: V x0.80, saturation +0.05
    (less for already saturated colors), hue rotated ~11 deg toward blue-violet (250 deg), then a
    lavender lift for low-saturation colors.  cream #EFE7D2 -> #C4B4C0, mint #93CDB9 -> #72A5A5,
    scarf red #D23B2E -> #A82432.  Apply it twice for the deep-crease tone."""
    a = np.asarray(rgb, f32)
    shp = a.shape
    flat = np.clip(a.reshape(1, -1, 3), 0, 1)
    hsv = cv2.cvtColor(flat, cv2.COLOR_RGB2HSV).reshape(-1, 3)
    h, sat, val = hsv[:, 0], hsv[:, 1], hsv[:, 2]
    d = ((250.0 - h + 540.0) % 360.0) - 180.0
    h2 = (h + np.sign(d) * np.minimum(np.abs(d), hue_shift)) % 360.0
    s2 = np.clip(sat + s_add * (1 - sat) ** 2, 0, 1)
    out = cv2.cvtColor(np.stack([h2, s2, val * v_mul], -1).reshape(1, -1, 3).astype(f32),
                       cv2.COLOR_HSV2RGB).reshape(-1, 3)
    w = ((1 - sat) ** 6)[:, None]
    out = out * (1 + w * np.array([0.055, 0.04, 0.43], f32))
    return np.clip(out, 0, 1).reshape(shp).astype(f32)


def light_studio():
    """Neutral model-sheet light: from the viewer's upper left, slightly in front."""
    return Light()


def light_spring():
    """Spring morning (S01/S03): warm key #FFF1C9 from the right, shadow toward #6F7FA8."""
    return Light(direction=(0.78, 0.55, 0.42), key='#FFF1C9', key_tint=0.7,
                 shadow='#6F7FA8', shadow_tint=0.22, shadow_gain=1.0)


def light_dusk():
    """Dusk backlight (S02/S08a): orange rim #FFC58A from behind-right, purple shadows."""
    return Light(direction=(0.55, 0.42, -0.72), key='#FFC58A', key_tint=0.85, key_gain=1.02,
                 shadow='#5B4E7E', shadow_tint=0.42, shadow_gain=0.90,
                 rim_color='#FFC58A', rim_dir=(0.55, 0.30, -0.78), rim_width=0.014)


def light_night():
    """Red-day night (S08b/c): warm bulb #FFC878 above-left, blue ambient #34406B."""
    return Light(direction=(-0.42, 0.86, 0.30), key='#FFC878', key_tint=0.8, key_gain=1.0,
                 shadow='#34406B', shadow_tint=0.55, shadow_gain=0.70, dark_gain=0.9)


EXPRESSIONS = ('neutral', 'surprised', 'sad', 'happy', 'determined', 'sleep')


@dataclass
class Face:
    expression: str = 'neutral'          # one of EXPRESSIONS
    mix_to: Optional[str] = None         # optional second expression for an in-between
    mix: float = 0.0                     # 0..1 blend toward mix_to (shape SDF blend)
    eye_glow: float = 1.0                # 0 (off) .. 1 (lit); expressions scale it
    glow_max: float = 1.0                # eye_glow is clipped to this (raise to ~1.6 for an ignition)
    eyelid: float = 0.0                  # shutter 0 open .. 1 closed (both eyes)
    eyelid_lr: Optional[tuple] = None    # per-eye override (L, R)
    look: tuple = (0.0, 0.0)             # iris offset -1..1: +x toward robot's left, +y up
    dial: float = 128.0                  # chest dial needle angle (deg, 0 = +x, CCW)
    screen_on: bool = False              # phone display lit (adds emissive)


@dataclass
class Secondary:
    antenna_bend: tuple = (0.0, 0.0)     # extra bend (deg): (+forward, +toward robot's left)
    antenna_droop: float = 0.0           # 0..1 sad droop
    scarf_wind: tuple = (0.0, 0.0, 0.0)  # world vector, |w| ~ 0..1.5 bends the tails
    scarf_phase: float = 0.0             # flutter phase (radians)
    scarf_flutter: float = 0.0           # flutter amplitude 0..1
    antenna_bend_tip: tuple = (0.0, 0.0)  # extra bend of the tip rod only (deg): lag / whip


@dataclass
class Prop:
    """kind: 'phone' | 'parcel' | 'shopping_bag'.
    attach: 'hand_L' | 'hand_R' | 'torso' | 'head' | 'world'.
    offset / rot: in the attach frame (hand frame origin = mitten center, +Y up the arm,
    +Z = back of the hand side... see _hand_frame); 'world' uses world coordinates."""
    kind: str
    attach: str = 'world'
    offset: tuple = (0.0, 0.0, 0.0)
    rot: tuple = (0.0, 0.0, 0.0)         # (pitch, yaw, roll) degrees
    size: Optional[tuple] = None         # override half extents
    screen_color: Optional[str] = None   # phone display color when no screenshot is pasted


# ----------------------------------------------------------------------------
# skeleton / poses
# ----------------------------------------------------------------------------
def _mirror(v):
    return (-v[0], v[1], v[2])


_ANT_REST = rot_from_to([0, 1, 0], _norm(ANT_N * 0.6 + np.array([0, 1, 0]) * 0.4))

JOINTS = [
    ('pelvis', None, (0, 0, 0), None),
    ('torso', 'pelvis', (0, 0, 0), None),
    ('neck', 'torso', (0, NECK_Y, 0), None),
    ('head', 'neck', (0, HEAD_Y, 0), None),
    ('antenna', 'head', tuple(ANT_P), _ANT_REST),
]
for _s, _sx in (('L', 1), ('R', -1)):
    JOINTS += [
        (f'shoulder_{_s}', 'torso', (SHO[0] * _sx, SHO[1], SHO[2]), None),
        (f'elbow_{_s}', f'shoulder_{_s}', (0, -UA, 0), None),
        (f'wrist_{_s}', f'elbow_{_s}', (0, -FA, 0), None),
        (f'hip_{_s}', 'pelvis', (HIP[0] * _sx, HIP[1], HIP[2]), None),
        (f'knee_{_s}', f'hip_{_s}', (0, -THIGH, 0), None),
        (f'ankle_{_s}', f'knee_{_s}', (0, -SHIN, 0), None),
    ]
JOINT_NAMES = [j[0] for j in JOINTS]
_JDEF = {j[0]: j for j in JOINTS}


class Pose:
    """Joint-angle pose.  root_pos = pelvis position (world m), root_rot = (yaw, pitch, roll)."""

    def __init__(self):
        self.root_pos = np.array([0.0, PELVIS_STAND_Y, 0.0])
        self.root_rot = (0.0, 0.0, 0.0)
        self.leg_shift = np.zeros(3)      # pelvis-frame offset of both hip joints (sitting)
        self.rot = {n: np.eye(3) for n in JOINT_NAMES}

    def copy(self):
        p = Pose()
        p.leg_shift = self.leg_shift.copy()
        p.root_pos = self.root_pos.copy()
        p.root_rot = tuple(self.root_rot)
        p.rot = {k: v.copy() for k, v in self.rot.items()}
        return p

    def set(self, joint, pitch=0.0, yaw=0.0, roll=0.0):
        if joint.endswith('_R'):
            yaw, roll = -yaw, -roll
        self.rot[joint] = euler(pitch, yaw, roll)
        return self

    def set_both(self, base, pitch=0.0, yaw=0.0, roll=0.0):
        self.set(base + '_L', pitch, yaw, roll)
        self.set(base + '_R', pitch, yaw, roll)
        return self

    def root_matrix(self):
        yaw, pitch, roll = self.root_rot
        return euler(pitch, yaw, roll)

    def fk(self):
        W = {}
        Rr = self.root_matrix()
        for name, parent, off, rest in JOINTS:
            if parent is None:
                Rp, tp = Rr, self.root_pos
            else:
                Rp, tp = W[parent]
            o = np.asarray(off, np.float64)
            if name.startswith('hip_'):
                o = o + self.leg_shift
            t = tp + Rp @ o
            Rl = self.rot[name] if rest is None else rest @ self.rot[name]
            W[name] = (Rp @ Rl, t)
        return W

    # --- helpers for shot scripts -------------------------------------------------
    def hand_center(self, side):
        W = self.fk()
        Rw, tw = W['wrist_' + side]
        return tw + Rw @ np.array([0, -HAND_OFF, 0])

    def reach(self, side, target, pole=None):
        """Two-bone IK: put the mitten center of `side` ('L'/'R') at world `target`.
        `pole`: world direction the elbow should point to (default: back and outward)."""
        W = self.fk()
        Rt, tt = W['torso']
        S = W['shoulder_' + side][1]
        sx = 1.0 if side == 'L' else -1.0
        if pole is None:
            pole = Rt @ np.array([0.55 * sx, -0.25, -0.8])
        a, b = UA, FA + HAND_OFF
        T = np.asarray(target, np.float64)
        dvec = T - S
        d = float(np.linalg.norm(dvec))
        d = min(max(d, abs(a - b) + 1e-3), a + b - 1e-3)
        e = _norm(dvec)
        ca = (a * a + d * d - b * b) / (2 * a * d)
        sa = math.sqrt(max(0.0, 1 - ca * ca))
        pp = np.asarray(pole, np.float64) - np.dot(pole, e) * e
        pp = _norm(pp) if np.linalg.norm(pp) > 1e-6 else _norm(np.cross(e, [1, 0, 0]))
        E = S + a * (ca * e + sa * pp)
        Tc = S + e * d
        u = _norm(E - S)
        f = _norm(Tc - E)
        fperp = f - np.dot(f, u) * u
        zax = _norm(fperp) if np.linalg.norm(fperp) > 1e-6 else _norm(-pp)
        yax = -u
        xax = np.cross(yax, zax)
        Rsh = np.stack([xax, yax, zax], 1)
        self.rot['shoulder_' + side] = Rt.T @ Rsh
        beta = math.degrees(math.acos(float(np.clip(np.dot(u, f), -1, 1))))
        self.rot['elbow_' + side] = rx(-beta)
        return self

    def look_at(self, target, amount=1.0):
        """Turn the head (yaw/pitch relative to the neck) toward a world point."""
        W = self.fk()
        Rn, tn = W['neck']
        Rh, th = W['head']
        eye = th + Rh @ np.array([0, EYE_Y, 0.2])
        d = Rn.T @ _norm(np.asarray(target, np.float64) - eye)
        yaw = math.degrees(math.atan2(d[0], d[2])) * amount
        pitch = -math.degrees(math.asin(float(np.clip(d[1], -1, 1)))) * amount
        self.rot['head'] = euler(pitch, yaw, 0)
        return self

    def lowest_point(self):
        """Approximate lowest world y of the feet (for ground placement)."""
        W = self.fk()
        ys = []
        for s in 'LR':
            Ra, ta = W['ankle_' + s]
            for cx in (-0.05, 0.05):
                for cz in (-0.05, 0.1):
                    ys.append((ta + Ra @ np.array([cx, -0.058, cz]))[1])
        return min(ys)

    def stand_on(self, ground_y=0.0):
        self.root_pos[1] += ground_y - self.lowest_point()
        return self


def lerp_pose(a: Pose, b: Pose, t: float) -> Pose:
    p = a.copy()
    p.root_pos = a.root_pos + (b.root_pos - a.root_pos) * t
    p.leg_shift = a.leg_shift + (b.leg_shift - a.leg_shift) * t
    p.root_rot = tuple(x + (y - x) * t for x, y in zip(a.root_rot, b.root_rot))
    for k in JOINT_NAMES:
        p.rot[k] = slerp_mat(a.rot[k], b.rot[k], t)
    return p


def pose_stand():
    """Relaxed stand: weight on the left leg (left hip up), right knee eased, elbows bent,
    arms a little away from the body, head tilted ~4 deg."""
    p = Pose()
    p.root_rot = (0.0, 0.0, 3.0)
    p.root_pos = np.array([0.012, PELVIS_STAND_Y, 0.0])
    p.set('torso', pitch=1.5, roll=-4.5, yaw=-2)
    p.set('neck', roll=1.0)
    p.set('head', pitch=-2, roll=4.5, yaw=3)
    p.set('hip_L', roll=-3.0)
    p.set('ankle_L', roll=0.0)
    p.set('hip_R', pitch=-9, roll=-2.0)
    p.set('knee_R', pitch=14)
    p.set('ankle_R', pitch=-5, roll=3.0)
    p.set('shoulder_L', pitch=6, roll=13)
    p.set('shoulder_R', pitch=-4, roll=11)
    p.set('elbow_L', pitch=-12)
    p.set('elbow_R', pitch=-15)
    p.set('wrist_L', yaw=10, roll=-4)
    p.set('wrist_R', yaw=6)
    p.stand_on(0.0)
    return p


def pose_sit_step(step_height=0.30, edge_z=0.10):
    """Sitting on the edge of a step: seat (barrel bottom) at y=step_height, the step edge at
    world z=edge_z (robot facing +Z, root at x=0,z=0), lower legs hanging, hands on knees."""
    p = Pose()
    p.root_pos = np.array([0.0, step_height + 0.04 + 0.002, 0.0])
    p.leg_shift = np.array([0.0, 0.004, 0.112])
    p.set('torso', pitch=7)
    p.set('neck', pitch=2)
    p.set('head', pitch=4, roll=2)
    p.set_both('hip', pitch=-84, roll=3)
    p.set_both('knee', pitch=80)
    p.set_both('ankle', pitch=4)
    W = p.fk()
    for s in 'LR':
        Rk, tk = W['knee_' + s]
        tgt = tk + np.array([0.0, 0.062, 0.035])
        p.reach(s, tgt)
        p.set('wrist_' + s, pitch=-10, yaw=-20)
    return p


def pose_sit_hold_phone(step_height=0.30):
    """Sitting, phone in the left hand resting near the left knee, right mitten about to touch
    the display, head down.  Use with Prop('phone', attach='hand_L', **PHONE_IN_HAND_L)."""
    p = pose_sit_step(step_height)
    p.set('torso', pitch=9)
    p.set('neck', pitch=4)
    p.set('head', pitch=17, yaw=4, roll=-3)
    W = p.fk()
    Rt, tt = W['torso']
    off = np.array(PHONE_HOLD['offset'])
    p.reach('L', tt + Rt @ (off + np.array([0.072, 0.006, -0.012])), pole=Rt @ np.array([0.8, -0.3, -0.5]))
    p.set('wrist_L', pitch=-20, yaw=-60, roll=0)
    p.reach('R', tt + Rt @ (off + np.array([-0.060, -0.020, 0.010])), pole=Rt @ np.array([-0.8, -0.3, -0.5]))
    p.set('wrist_R', pitch=-30, yaw=-40)
    return p


def pose_sit_hold_phone_up(step_height=0.30):
    """Sitting, both mittens hold the phone at chest height; the display is cheated ~40 deg
    toward the camera so both the robot (looking down) and a front / front-low camera see it.
    Use with Prop(**PHONE_UP)."""
    p = pose_sit_step(step_height)
    p.set('torso', pitch=3)
    p.set('neck', pitch=4)
    p.set('head', pitch=14, yaw=-3, roll=3)
    W = p.fk()
    Rt, tt = W['torso']
    off = np.array(PHONE_UP['offset'])
    Rph = euler(*PHONE_UP['rot'])
    for s, sx in (('L', 1), ('R', -1)):
        edge = off + Rph @ np.array([0.052 * sx, -0.020, -0.012])
        p.reach(s, tt + Rt @ edge, pole=Rt @ np.array([0.9 * sx, -0.4, -0.3]))
        p.set('wrist_' + s, pitch=-10, yaw=-55, roll=-8)
    return p


PHONE_UP = dict(kind='phone', attach='torso', offset=(0.0, 0.205, 0.300), rot=(-49, 0, 0))


def pose_phone_on_lap(step_height=0.30):
    """Sitting with the phone lying screen-up on the thighs (S05a: the bird pecks it), mittens
    resting on the thighs beside it, head bowed toward it.  Use with Prop(**PHONE_ON_LAP)."""
    p = pose_sit_step(step_height)
    p.set('torso', pitch=9)
    p.set('neck', pitch=5)
    p.set('head', pitch=20, yaw=2, roll=-3)
    W = p.fk()
    for s, sx in (('L', 1), ('R', -1)):
        Rk, tk = W['knee_' + s]
        tgt = tk + W['pelvis'][0] @ np.array([0.035 * sx, 0.068, 0.0])
        p.reach(s, tgt)
        p.set('wrist_' + s, pitch=-15, yaw=-25)
    return p


PHONE_ON_LAP = dict(kind='phone', attach='pelvis', offset=(0.0, 0.083, 0.252), rot=(-90, 180, 90))


# phone held flat in the lap in front of the belly, display facing up (readable by the robot,
# visible to a camera above the lap; the bird can peck it)
PHONE_HOLD = dict(kind='phone', attach='torso', offset=(0.0, 0.05, 0.285), rot=(-82, 180, 0))


def pose_hug_box():
    """Standing, hugging a parcel against the chest.  Use with HUG_PARCEL (attach='torso')."""
    p = pose_stand()
    p.set('torso', pitch=-3)
    p.set('head', pitch=6, roll=8)
    W = p.fk()
    Rt, tt = W['torso']
    for s, sx in (('L', 1), ('R', -1)):
        tgt = tt + Rt @ np.array([0.150 * sx, 0.160, 0.285])
        p.reach(s, tgt, pole=Rt @ np.array([0.9 * sx, -0.3, -0.2]))
        p.set('wrist_' + s, yaw=-35, roll=-10)
    return p


HUG_PARCEL = dict(kind='parcel', attach='torso', offset=(0.0, 0.150, 0.305), rot=(0, 0, 0),
                  size=(0.115, 0.088, 0.082))


def pose_walk(phase: float, stride_deg=22.0):
    """Small waddle.  phase 0..1 (use k/8 for the 8-drawing cycle).  The root stays at the
    origin: move pose.root_pos forward ~0.22 m per cycle in the shot script."""
    k = math.floor(phase * 8 + 1e-6) % 8
    a = 2 * math.pi * (k / 8.0)
    s, c = math.sin(a), math.cos(a)
    p = Pose()
    p.root_pos = np.array([0.0, PELVIS_STAND_Y + 0.012 * abs(math.cos(a)) - 0.006, 0.0])
    p.root_rot = (4.0 * s, 2.0, 5.0 * s)
    p.set('torso', pitch=4, roll=-2.5 * s)
    p.set('head', pitch=-1 + 2.0 * math.cos(2 * a), roll=-3.0 * s, yaw=-3 * s)
    hipL = -stride_deg * s
    hipR = stride_deg * s
    kneeL = 22 * max(0.0, math.sin(a + math.pi / 2)) * (1 if s > -0.2 else 0.4)
    kneeR = 22 * max(0.0, math.sin(a - math.pi / 2)) * (1 if s < 0.2 else 0.4)
    p.set('hip_L', pitch=hipL, roll=2)
    p.set('hip_R', pitch=hipR, roll=2)
    p.set('knee_L', pitch=kneeL)
    p.set('knee_R', pitch=kneeR)
    p.set('ankle_L', pitch=-(hipL + kneeL) * 0.8)
    p.set('ankle_R', pitch=-(hipR + kneeR) * 0.8)
    p.set('shoulder_L', pitch=16 * s, roll=10)
    p.set('shoulder_R', pitch=-16 * s, roll=10)
    p.set_both('elbow', pitch=-16)
    p.stand_on(0.0)
    return p


# ----------------------------------------------------------------------------
# motion presets (key poses + interpolation for drawings on twos)
# ----------------------------------------------------------------------------
def ease(t):
    """smooth in/out 0..1"""
    t = min(max(float(t), 0.0), 1.0)
    return t * t * (3 - 2 * t)


def key_interp(keys, t):
    """keys: [(t_k, Pose), ...] sorted by t_k.  Returns the pose at t with ease-in/out per segment
    (spacing like hand-drawn in-betweens: slow out of a key, slow into the next)."""
    if t <= keys[0][0]:
        return keys[0][1].copy()
    for (ta, pa), (tb, pb) in zip(keys[:-1], keys[1:]):
        if t <= tb:
            u = (t - ta) / max(tb - ta, 1e-9)
            return lerp_pose(pa, pb, ease(u))
    return keys[-1][1].copy()


def drawing_t(frame, n_frames, twos=True):
    """Quantise a shot frame to its drawing: returns (drawing_index, t 0..1).  On twos the same
    drawing is shown for 2 frames, so pass the result to render(..., drawing_index=...)."""
    d = frame // 2 if twos else frame
    f0 = d * 2 if twos else d
    return d, min(1.0, f0 / max(1, n_frames - 1))


def rise_keys(step_height=0.30):
    """Key poses of rising from the step: sit, anticipation (lean + sink 2 cm), push up, overshoot
    (+1.5 cm, chest up), settle (standing on the floor in front of the step)."""
    k0 = pose_sit_step(step_height)
    k1 = k0.copy()
    k1.root_pos = k0.root_pos + np.array([0.0, -0.020, 0.025])
    k1.set('torso', pitch=24)
    k1.set('neck', pitch=4)
    k1.set('head', pitch=-6)
    W = k1.fk()
    for sd in 'LR':
        k1.reach(sd, W['knee_' + sd][1] + np.array([0.0, 0.055, 0.02]))
    k4 = pose_stand()
    k4.root_pos = k4.root_pos + np.array([0.0, 0.0, 0.17])
    k2 = lerp_pose(k1, k4, 0.55)
    k2.root_pos = np.array([0.0, PELVIS_STAND_Y - 0.03, 0.12])
    k2.set('torso', pitch=16)
    k2.set_both('shoulder', pitch=18, roll=14)
    k2.set_both('elbow', pitch=-30)
    k2.leg_shift = k0.leg_shift * 0.35
    k3 = k4.copy()
    k3.root_pos = k4.root_pos + np.array([0.0, 0.015, 0.0])
    k3.set('torso', pitch=-5)
    k3.set('head', pitch=-8, roll=2)
    k3.set_both('shoulder', pitch=-6, roll=16)
    return [(0.0, k0), (0.30, k1), (0.58, k2), (0.80, k3), (1.0, k4)]


def rise_from_sit(t, step_height=0.30):
    return key_interp(rise_keys(step_height), t)


def open_sliding_door(t, handle_world, slide=0.38):
    """Right mitten reaches the door handle (t 0..0.4), then slides it along +X (t 0.4..1)."""
    H = np.asarray(handle_world, np.float64)
    base = pose_stand()
    base.set('torso', pitch=3, yaw=-6)
    base.set('head', pitch=2, yaw=-10, roll=2)
    if t < 0.4:
        u = ease(t / 0.4)
        p = base.copy()
        W = p.fk()
        rest = W['wrist_R'][1] + W['wrist_R'][0] @ np.array([0, -HAND_OFF, 0])
        p.reach('R', rest + (H - rest) * u)
        p.set('wrist_R', yaw=-70 * u, pitch=-10 * u)
        return p
    u = ease((t - 0.4) / 0.6)
    p = base.copy()
    p.set('torso', pitch=3, yaw=-6 + 10 * u, roll=-3 * u)
    p.root_pos = p.root_pos + np.array([0.04 * u, 0, 0])
    p.reach('R', H + np.array([slide * u, 0, 0]))
    p.set('wrist_R', yaw=-70, pitch=-10)
    return p


def receive_box(t, box_from=(0.0, 0.62, 0.62)):
    """Both arms forward, take the box held out in front (t~0.45), pull it to the chest.
    Returns (pose, parcel Prop) — the parcel is in world space and follows the hands."""
    hug = pose_hug_box()
    Wh = hug.fk()
    Rt, tt = Wh['torso']
    chest = tt + Rt @ np.array(HUG_PARCEL['offset'])
    B0 = np.asarray(box_from, np.float64)
    hw = HUG_PARCEL['size'][0] + 0.035
    if t < 0.45:
        u = ease(t / 0.45)
        p = pose_stand()
        p.set('torso', pitch=8 * u)
        p.set('head', pitch=10 * u, roll=3)
        box = B0
        for sd, sx in (('L', 1), ('R', -1)):
            W = p.fk()
            rest = W['wrist_' + sd][1] + W['wrist_' + sd][0] @ np.array([0, -HAND_OFF, 0])
            tgt = box + np.array([hw * sx, 0.0, -0.02])
            p.reach(sd, rest + (tgt - rest) * u, pole=W['torso'][0] @ np.array([0.9 * sx, -0.3, -0.2]))
    else:
        u = ease((t - 0.45) / 0.55)
        box = B0 + (chest - B0) * u
        p = lerp_pose(pose_stand(), hug, u)
        p.set('torso', pitch=8 * (1 - u) - 3 * u)
        for sd, sx in (('L', 1), ('R', -1)):
            W = p.fk()
            p.reach(sd, box + np.array([hw * sx, 0.01, -0.03]), pole=W['torso'][0] @ np.array([0.9 * sx, -0.3, -0.2]))
    prop = Prop('parcel', attach='world', offset=tuple(box), rot=(0, 0, 0), size=HUG_PARCEL['size'])
    return p, prop


def pose_lie_on_grass():
    """On its back on the ground (face up, head toward -Z), arms spread, head tilted."""
    p = Pose()
    p.root_rot = (0.0, -90.0, 0.0)
    p.root_pos = np.array([0.0, 0.235, 0.0])
    p.set('neck', pitch=-8)
    p.set('head', yaw=18, roll=6)
    p.set_both('shoulder', pitch=-25, roll=70)
    p.set_both('elbow', pitch=-25)
    p.set('hip_L', roll=10, pitch=-8)
    p.set('hip_R', roll=6, pitch=-20)
    p.set('knee_R', pitch=25)
    return p


def pose_run(phase, stride_deg=34.0):
    """Small hopping run, 8 drawings (phase k/8).  Readable from behind: big arm pumps, body lean,
    both feet off the ground on drawings 2 and 6.  Move root_pos forward ~0.45 m per cycle."""
    k = math.floor(phase * 8 + 1e-6) % 8
    a = 2 * math.pi * (k / 8.0)
    s_, c_ = math.sin(a), math.cos(a)
    p = Pose()
    p.root_rot = (6.0 * s_, 0.0, 4.0 * s_)
    p.set('torso', pitch=12, roll=-3 * s_)
    p.set('head', pitch=-8, roll=-2 * s_)
    hipL, hipR = -stride_deg * s_, stride_deg * s_
    kneeL = 38 * max(0.0, -s_) + 10
    kneeR = 38 * max(0.0, s_) + 10
    p.set('hip_L', pitch=hipL - 8, roll=3)
    p.set('hip_R', pitch=hipR - 8, roll=3)
    p.set('knee_L', pitch=kneeL)
    p.set('knee_R', pitch=kneeR)
    p.set('ankle_L', pitch=-(hipL + kneeL) * 0.5)
    p.set('ankle_R', pitch=-(hipR + kneeR) * 0.5)
    p.set('shoulder_L', pitch=34 * s_ - 10, roll=16)
    p.set('shoulder_R', pitch=-34 * s_ - 10, roll=16)
    p.set_both('elbow', pitch=-62)
    p.stand_on(0.0)
    p.root_pos[1] += 0.035 * max(0.0, abs(c_) - 0.35) / 0.65
    return p


NAMED_POSES = {
    'stand': pose_stand,
    'sit_step': pose_sit_step,
    'sit_hold_phone': pose_sit_hold_phone,
    'sit_hold_phone_up': pose_sit_hold_phone_up,
    'phone_on_lap': pose_phone_on_lap,
    'hug_box': pose_hug_box,
    'walk': lambda: pose_walk(0.25),
    'lie_on_grass': pose_lie_on_grass,
    'run': lambda: pose_run(0.25),
}


# ----------------------------------------------------------------------------
# secondary motion helper (deterministic damped spring)
# ----------------------------------------------------------------------------
def spring_lag(points, stiffness=55.0, damping=7.0, fps=30.0, substeps=8):
    """Damped spring follower.  points: (F,3) world positions of an attachment point per frame
    (e.g. pose.fk()['head'][1] for every frame of the shot).  Returns (F,3) lag offsets
    (follower - anchor) in meters: points opposite to the motion and overshoots on stops.
    Feed into lag_to_secondary()."""
    P = np.asarray(points, np.float64)
    out = np.zeros_like(P)
    x = P[0].copy()
    v = np.zeros(3)
    dt = 1.0 / fps / substeps
    for f in range(len(P)):
        a0 = P[f - 1] if f > 0 else P[0]
        for k in range(substeps):
            tgt = a0 + (P[f] - a0) * (k + 1) / substeps
            acc = stiffness * (tgt - x) - damping * v
            v += acc * dt
            x += v * dt
        out[f] = x - P[f]
    return out


def lag_to_secondary(lag, head_R, gain_antenna=350.0, gain_scarf=5.0, base: Secondary = None):
    """Convert a world lag offset (from spring_lag) into antenna bend + scarf wind."""
    sec = replace(base) if base is not None else Secondary()
    l_head = np.asarray(head_R).T @ np.asarray(lag)
    bend_f = float(np.clip(l_head[2] * gain_antenna, -45, 45))
    bend_s = float(np.clip(l_head[0] * gain_antenna, -45, 45))
    sec.antenna_bend = (sec.antenna_bend[0] + bend_f, sec.antenna_bend[1] + bend_s)
    w = np.asarray(sec.scarf_wind, np.float64) + np.asarray(lag) * gain_scarf
    sec.scarf_wind = tuple(np.clip(w, -1.6, 1.6))
    return sec


# ----------------------------------------------------------------------------
# SDF primitives (numpy, local coordinates)
# ----------------------------------------------------------------------------
def sd_sphere(x, y, z, r):
    return np.sqrt(x * x + y * y + z * z) - r


def sd_ellipsoid(x, y, z, a, b, c):
    k0 = np.sqrt((x / a) ** 2 + (y / b) ** 2 + (z / c) ** 2)
    k1 = np.sqrt((x / (a * a)) ** 2 + (y / (b * b)) ** 2 + (z / (c * c)) ** 2)
    return k0 * (k0 - 1.0) / np.maximum(k1, 1e-9)


def sd_capsule_y(x, y, z, y0, y1, r):
    yy = np.clip(y, y0, y1)
    return np.sqrt(x * x + (y - yy) ** 2 + z * z) - r


def sd_capsule(x, y, z, a, b, r):
    ax, ay, az = a
    bx, by, bz = b
    px, py, pz = x - ax, y - ay, z - az
    vx, vy, vz = bx - ax, by - ay, bz - az
    h = np.clip((px * vx + py * vy + pz * vz) / (vx * vx + vy * vy + vz * vz), 0.0, 1.0)
    return np.sqrt((px - vx * h) ** 2 + (py - vy * h) ** 2 + (pz - vz * h) ** 2) - r


def sd_round_cyl(r_a, r_b, y, h, rb, yc=0.0, m=None):
    """generic rounded cylinder from normalised radial coordinate.  r_a: radial distance to the
    outer wall (negative inside)."""
    dx = r_a + rb
    dy = np.abs(y - yc) - h + rb
    return (np.minimum(np.maximum(dx, dy), 0.0)
            + np.sqrt(np.maximum(dx, 0.0) ** 2 + np.maximum(dy, 0.0) ** 2) - rb)


def sd_round_cyl_y(x, y, z, ax, az, h, rb, yc=0.0):
    m = min(ax, az)
    rho = np.sqrt((x / ax) ** 2 + (z / az) ** 2)
    return sd_round_cyl((rho - 1.0) * m, None, y, h, rb, yc)


def sd_round_box(x, y, z, hx, hy, hz, r):
    qx = np.abs(x) - hx + r
    qy = np.abs(y) - hy + r
    qz = np.abs(z) - hz + r
    out = np.sqrt(np.maximum(qx, 0) ** 2 + np.maximum(qy, 0) ** 2 + np.maximum(qz, 0) ** 2)
    return out + np.minimum(np.maximum(qx, np.maximum(qy, qz)), 0.0) - r


def sd_torus_x(x, y, z, R, r):
    q = np.sqrt(y * y + z * z) - R
    return np.sqrt(q * q + x * x) - r


def smin(a, b, k):
    h = np.clip(0.5 + 0.5 * (b - a) / k, 0.0, 1.0)
    return b + (a - b) * h - k * h * (1.0 - h)


# ----------------------------------------------------------------------------
# parts
# ----------------------------------------------------------------------------
class Part:
    __slots__ = ('name', 'group', 'R', 't', 'sdf', 'bc', 'br', 'decal', 'step', 'iters', 'lwk',
                 'idx', 'cast')

    def __init__(self, name, group, R, t, sdf, bc, br, decal, step=0.9, iters=40, lwk=1.0,
                 cast=True):
        self.name, self.group = name, group
        self.R = np.asarray(R, np.float64)
        self.t = np.asarray(t, np.float64)
        self.sdf, self.decal = sdf, decal
        self.bc = np.asarray(bc, np.float64)
        self.br = float(br)
        self.step, self.iters, self.lwk, self.cast = step, iters, lwk, cast
        self.idx = -1


def _frame(W, joint, off=(0, 0, 0), rot=None):
    Rj, tj = W[joint]
    R = Rj if rot is None else Rj @ rot
    return R, tj + Rj @ np.asarray(off, np.float64)


def _line_merge(lf, lw, f, w):
    m = f < lf
    lf[m] = f[m]
    if np.ndim(w) == 0:
        lw[m] = w
    else:
        lw[m] = w[m]


class _D:
    """decal result container"""
    __slots__ = ('col', 'lf', 'lw', 'fl', 'em')

    def __init__(self, n, base):
        self.col = np.empty((n, 3), f32)
        self.col[:] = base
        self.lf = np.full(n, np.inf, f32)
        self.lw = np.zeros(n, f32)
        self.fl = np.zeros(n, np.uint8)
        self.em = np.zeros(n, f32)


def _chips(x, y, z, seed, thr, freq=24.0):
    n = fbm3(x * freq, y * freq, z * freq, seed, octaves=3)
    chip = n > thr
    edge = (n > thr - 0.03) & ~chip
    return chip, edge


def _apply_chips(d, x, y, z, seed, thr, base, freq=24.0):
    if np.ndim(thr) == 0 and thr >= 1.0:
        return
    chip, edge = _chips(x, y, z, seed, thr, freq)
    d.col[edge] = base * 0.86
    d.col[chip] = C_PRIMER


def _crescent(du, dv, r, Lt, sign=1.0, k=0.42):
    """bump(sign=+1) / dent(sign=-1) shadow crescent inside a disk of radius r."""
    lx, ly = Lt
    n = math.hypot(lx, ly)
    if n < 1e-3:
        lx, ly = -0.5, 0.7
        n = math.hypot(lx, ly)
    lx, ly = lx / n, ly / n
    inside = du * du + dv * dv < r * r
    ox, oy = du - sign * k * r * lx, dv - sign * k * r * ly
    return inside & (ox * ox + oy * oy > r * r)


# ---- decals ------------------------------------------------------------------
def _decal_head(ctx):
    Ll = ctx['L_local']

    def f(x, y, z, nx, ny, nz):
        n = x.shape[0]
        d = _D(n, C_CREAM)
        # lid seam + shadow band under the lip
        _line_merge(d.lf, d.lw, np.abs(y - HD_YC), 0.85)
        band = (y < HD_YC) & (y > HD_YC - 0.010) & (np.abs(ny) < 0.6)
        d.fl[band] |= FL_FORCE_SH
        # mouth grille (front)
        front = z > 0.15
        mx, my = x, y - 0.040
        plate = sd_round_rect(mx, my, 0.050, 0.019, 0.010)
        pm = front & (plate < 0)
        d.col[pm] = C_CREAM_D
        _line_merge(d.lf, d.lw, np.where(front, np.abs(plate), np.inf).astype(f32), 0.8)
        for sy in (0.0315, 0.040, 0.0485):
            sl = sd_round_rect(mx, y - sy, 0.036, 0.0023, 0.0022)
            d.col[front & (sl < 0)] = C_BELLOWS
        # back hatch
        back = z < -0.15
        hb = sd_round_rect(x, y - 0.105, 0.075, 0.055, 0.016)
        _line_merge(d.lf, d.lw, np.where(back, np.abs(hb), np.inf).astype(f32), 0.65)
        for sx_ in (-0.058, 0.058):
            for sy_ in (0.065, 0.145):
                rr = np.sqrt((x - sx_) ** 2 + (y - sy_) ** 2)
                sc = back & (rr < 0.0055)
                d.col[sc] = C_SLATE
                rust = back & (rr < 0.010 + 0.006 * vnoise3(x * 300, y * 300, z * 300, 7)) & ~sc
                if sx_ > 0 and sy_ < 0.1:
                    d.col[rust] = mix(d.col[rust], C_RUST, 0.7)
        # chips: edges (bottom rim, lid seam, around eyes) + sparse elsewhere
        rim = (y < 0.05) | (np.abs(y - HD_YC) < 0.022)
        thr = np.where(rim, 0.735, 0.79).astype(f32)
        chip, edge = _chips(x, y, z, 13, thr, 15.0)
        okc = ~pm
        d.col[edge & okc] = C_CREAM * 0.84
        d.col[chip & okc] = C_PRIMER
        return d
        # (dent removed in the director's revision; kept below for reference only)
        du = x - DENT_C[0]
        dv = y - DENT_C[1]
        dz = z - DENT_C[2]
        # tangent basis at the dent
        t1 = _norm(np.cross([0, 1, 0], DENT_N))
        t2 = np.cross(DENT_N, t1)
        a = du * t1[0] + dv * t1[1] + dz * t1[2]
        b = du * t2[0] + dv * t2[1] + dz * t2[2]
        Lt = (float(np.dot(Ll, t1)), float(np.dot(Ll, t2)))
        cr = _crescent(a, b, DENT_R * 0.85, Lt, sign=-1.0, k=0.32)
        d.fl[cr] |= FL_FORCE_SH
        rr = np.sqrt(a * a + b * b)
        arc = np.abs(rr - DENT_R * 0.85)
        lt = np.array(Lt) / (np.linalg.norm(Lt) + 1e-6)
        side = (a * lt[0] + b * lt[1]) / np.maximum(rr, 1e-6)
        wd = np.clip((side - 0.2) * 1.6, 0, 1) * 0.42
        _line_merge(d.lf, d.lw, np.where(wd > 0, arc, np.inf).astype(f32), wd.astype(f32))
        return d
    return f


def _iris_sdf(expr, u, v, inner):
    """2D SDF of the amber lamp shape in glass units (radius 1 = glass edge)."""
    if expr == 'neutral':
        return np.sqrt(u * u + v * v) - 0.47
    if expr == 'surprised':
        return np.sqrt(u * u + v * v) - 0.64
    if expr == 'sad':
        c = np.sqrt(u * u + (v + 0.04) ** 2) - 0.52
        line = v - (-0.02 + 0.30 * (u * inner))
        return np.maximum(c, line)
    if expr == 'happy':
        R, t, cy = 0.44, 0.105, -0.22
        vv = v - cy
        rr = np.sqrt(u * u + vv * vv)
        arc = np.abs(rr - R) - t
        e1 = np.sqrt((u - R) ** 2 + vv * vv) - t
        e2 = np.sqrt((u + R) ** 2 + vv * vv) - t
        return np.where(vv > 0, arc, np.minimum(e1, e2))
    if expr == 'determined':
        c = np.sqrt(u * u + v * v) - 0.56
        line = v - (0.20 - 0.36 * (u * inner))
        return np.maximum(c, line)
    if expr == 'sleep':
        vv = v + 0.10 + 0.10 * (u * u)
        uu = np.clip(u, -0.46, 0.46)
        return np.sqrt((u - uu) ** 2 + vv * vv) - 0.065
    raise ValueError(expr)


_EXPR_GLOW = {'neutral': 0.92, 'surprised': 1.0, 'sad': 0.72, 'happy': 0.95,
              'determined': 1.0, 'sleep': 0.38}


def _decal_eye(ctx, side):
    face: Face = ctx['face']
    R_world = ctx['R_world']
    sx = 1.0 if side == 'L' else -1.0
    inner = -sx
    lid = face.eyelid if face.eyelid_lr is None else face.eyelid_lr[0 if side == 'L' else 1]
    hl = 0.026

    def f(x, y, z, nx, ny, nz):
        n = x.shape[0]
        d = _D(n, C_CHROME_M)
        rho = np.sqrt(x * x + y * y)
        frontface = (z > hl - 0.009) & (nz > 0.55)
        glass = frontface & (rho < GLASS_R)
        ring = ~glass
        # chrome bands: front ring by angle, wall by world normal
        ang = np.degrees(np.arctan2(y, x))   # same light side for both eyes
        wy = R_world[1, 0] * nx + R_world[1, 1] * ny + R_world[1, 2] * nz
        col = np.empty((n, 3), f32)
        col[:] = C_CHROME_M
        lightb = np.where(frontface, (ang > 95) & (ang < 205), wy > 0.32)
        darkb = np.where(frontface, (ang > -85) & (ang < 5), wy < -0.28)
        col[lightb] = C_CHROME_L
        col[darkb] = C_CHROME_D
        d.col[ring] = col[ring]
        d.fl[ring] |= FL_CHROME
        hi = frontface & (np.abs(rho - (GLASS_R + EYE_R) * 0.5) < 0.0032) & (ang > 118) & (ang < 160)
        d.col[hi] = C_WHITE_HI
        d.fl[hi] |= FL_HI
        _line_merge(d.lf, d.lw, np.where(frontface, np.abs(rho - GLASS_R), np.inf).astype(f32), 1.0)
        # glass + iris
        u = x / GLASS_R
        v = y / GLASS_R
        lx, ly = face.look
        uu = u - np.clip(lx, -1, 1) * 0.30
        vv = v - np.clip(ly, -1, 1) * 0.30
        sd = _iris_sdf(face.expression, uu, vv, inner)
        g = _EXPR_GLOW.get(face.expression, 0.9)
        if face.mix_to and face.mix > 0:
            sd = sd + (_iris_sdf(face.mix_to, uu, vv, inner) - sd) * face.mix
            g = g + (_EXPR_GLOW.get(face.mix_to, 0.9) - g) * face.mix
        glow = float(np.clip(face.eye_glow, 0, max(1.0, face.glow_max))) * g
        gc = np.empty((n, 3), f32)
        gc[:] = C_GLASS
        halo = sd < 0.13
        if glow > 0.45:
            gc[halo] = C_GLASS_HALO
        iris = sd < 0
        icol = mix(C_AMBER_DIM, C_AMBER, min(1.0, glow * 1.15))
        gc[iris] = icol
        core = sd < -0.16
        if glow > 0.8 and face.expression in ('surprised', 'determined'):
            gc[core] = mix(icol, C_AMBER_HOT, 0.6)
        em = np.where(iris, glow, 0.0).astype(f32)
        # shutter
        shut = np.zeros(n, bool)
        if lid > 0.001:
            edge = 1.06 - 2.12 * lid - 0.16 * (1 - u * u)
            shut = glass & (v > edge)
            gc[shut] = C_CREAM_D
            em[shut] = 0
            _line_merge(d.lf, d.lw, np.where(glass, np.abs(v - edge) * GLASS_R, np.inf).astype(f32),
                        0.9)
        d.col[glass] = gc[glass]
        d.em[glass] = em[glass]
        d.fl[glass & iris & ~shut] |= FL_EMIS
        d.fl[glass & ~iris & ~shut] |= FL_NOSH
        # hand placed highlight on the glass
        hx, hy = (u + 0.40), (v - 0.42)
        ca, sa = math.cos(math.radians(-38)), math.sin(math.radians(-38))
        ex = hx * ca - hy * sa
        ey = hx * sa + hy * ca
        h1 = (ex / 0.27) ** 2 + (ey / 0.125) ** 2 < 1
        h2 = (u - 0.42) ** 2 + (v + 0.40) ** 2 < 0.075 ** 2
        hh = glass & (h1 | h2) & ~shut
        d.col[hh] = C_WHITE_HI
        d.fl[hh] |= FL_HI
        d.em[hh] = 0
        return d
    return f


def _decal_torso(ctx):
    Ll = ctx['L_local']
    phs = -0.70
    top, bot = TOR_YC + TOR_HH, TOR_YC - TOR_HH

    def f(x, y, z, nx, ny, nz):
        n = x.shape[0]
        d = _D(n, C_MINT)
        phi = np.arctan2(x, z)
        rho = np.sqrt(x * x + z * z)
        wall = np.abs(ny) < 0.75
        # vertical seam
        sf = np.abs(phi - phs) * rho
        ends = np.clip(np.minimum(y - (bot + 0.05), (top - 0.04) - y) / 0.03, 0, 1)
        _line_merge(d.lf, d.lw, np.where(wall & (ends > 0), sf, np.inf).astype(f32),
                    (0.8 * ends).astype(f32))
        # hoops
        for yl, w in ((top - 0.052, 0.55), (bot + 0.058, 0.55)):
            _line_merge(d.lf, d.lw, np.where(wall, np.abs(y - yl), np.inf).astype(f32), w)
        # chips near rims + random
        rim = (y > top - 0.06) | (y < bot + 0.065)
        thr = np.where(rim, 0.735, 0.79).astype(f32)
        chip, edge = _chips(x, y, z, 23, thr, 15.0)
        d.col[edge] = C_MINT * 0.84
        d.col[chip] = C_PRIMER
        # rivets beside the seam
        e_phi = np.array([1.0, 0.0, 0.0])
        for i, yr in enumerate((0.055, 0.135, 0.215)):
            pr = phs + 0.105
            du = (phi - pr) * rho
            dv = y - yr
            rr = np.sqrt(du * du + dv * dv)
            rv = 0.0085
            ins = rr < rv
            d.col[ins] = C_MINT * 1.06
            # tangent light: approximate e_phi at the rivet
            Lt = (Ll[0] * math.cos(pr) - Ll[2] * math.sin(pr), Ll[1])
            cr = _crescent(du, dv, rv, Lt, sign=1.0, k=0.45)
            d.fl[cr] |= FL_FORCE_SH
            _line_merge(d.lf, d.lw, np.abs(rr - rv).astype(f32), 0.5)
            if i == 1:
                ru = np.sqrt((du - 0.004) ** 2 + (dv + 0.007) ** 2)
                rust = (ru < 0.011 + 0.007 * vnoise3(x * 220, y * 220, z * 220, 5)) & ~ins
                d.col[rust] = mix(d.col[rust], C_RUST, 0.75)
            if i == 0:
                tt = np.clip(-dv / 0.055, 0, 1)
                streak = (dv < -rv * 0.6) & (dv > -0.055) & \
                         (np.abs(du + 0.001 * np.sin(dv * 160)) < 0.0045 * (1 - tt) + 0.0012)
                d.col[streak] = mix(d.col[streak], C_RUST, 0.6)
        # back hatch
        dphi = np.angle(np.exp(1j * (phi - math.pi)))
        hu = dphi * rho
        hv = y - 0.15
        hb = sd_round_rect(hu, hv, 0.085, 0.07, 0.018)
        back = (np.abs(dphi) < 0.8) & wall
        _line_merge(d.lf, d.lw, np.where(back, np.abs(hb), np.inf).astype(f32), 0.7)
        for su in (-0.066, 0.066):
            for sv in (-0.052, 0.052):
                rr = np.sqrt((hu - su) ** 2 + (hv - sv) ** 2)
                sc = back & (rr < 0.006)
                d.col[sc] = C_SLATE
                _line_merge(d.lf, d.lw, np.where(back & (rr < 0.006), np.abs(hu - su + hv - sv) * 0.7,
                                                 np.inf).astype(f32), 0.35)
                if su > 0 and sv < 0:
                    rust = back & (rr < 0.012 + 0.006 * vnoise3(x * 260, y * 260, z * 260, 9)) & ~sc
                    d.col[rust] = mix(d.col[rust], C_RUST, 0.7)
        return d
    return f


def _decal_dial(ctx):
    face: Face = ctx['face']
    hl = 0.012

    def f(x, y, z, nx, ny, nz):
        n = x.shape[0]
        d = _D(n, C_BRASS)
        rho = np.sqrt(x * x + y * y)
        front = (z > hl - 0.004) & (nz > 0.6)
        facem = front & (rho < 0.050)
        ang = np.degrees(np.arctan2(y, x))
        bez = ~facem
        lb = bez & np.where(front, (ang > 95) & (ang < 200), ny > 0.3)
        db = bez & np.where(front, (ang > -80) & (ang < 10), ny < -0.3)
        d.col[lb] = C_BRASS_L
        d.col[db] = C_BRASS_D
        d.col[facem] = C_IVORY
        _line_merge(d.lf, d.lw, np.where(front, np.abs(rho - 0.050), np.inf).astype(f32), 0.85)
        # ticks
        for k in range(7):
            a = math.radians(210 - k * 40)
            ca, sa = math.cos(a), math.sin(a)
            along = x * ca + y * sa
            perp = np.abs(-x * sa + y * ca)
            dd = np.where((along > 0.034) & (along < 0.045), perp,
                          np.hypot(perp, np.minimum(np.abs(along - 0.034), np.abs(along - 0.045))))
            _line_merge(d.lf, d.lw, np.where(facem, dd, np.inf).astype(f32), 0.55)
        # needle
        a = math.radians(face.dial)
        ca, sa = math.cos(a), math.sin(a)
        along = x * ca + y * sa
        perp = np.abs(-x * sa + y * ca)
        nd = facem & (along > -0.008) & (along < 0.040) & (perp < 0.0042 * (1 - np.clip(along, 0, 0.04) / 0.044))
        d.col[nd] = C_NEEDLE
        d.col[facem & (rho < 0.0065)] = hexc('#4A3A2E')
        tarn = bez & (vnoise3(x * 140, y * 140, z * 140, 3) > 0.72)
        d.col[tarn] = d.col[tarn] * 0.85
        return d
    return f


def _decal_simple(base, seed=0, chip_thr=0.78, freq=24.0, extra=None):
    def f(x, y, z, nx, ny, nz):
        d = _D(x.shape[0], base)
        if chip_thr < 1.0:
            _apply_chips(d, x, y, z, seed, chip_thr, base, freq)
        if extra is not None:
            extra(d, x, y, z, nx, ny, nz)
        return d
    return f


def _decal_neck():
    def f(x, y, z, nx, ny, nz):
        d = _D(x.shape[0], C_BELLOWS)
        ph = (y - 0.005) / 0.022
        fr = np.abs(ph - np.round(ph - 0.5) - 0.5) * 0.022
        _line_merge(d.lf, d.lw, fr.astype(f32), 0.5)
        return d
    return f


SCARF_RIBS = 46


def _decal_scarf_wrap(Rmaj, rmin):
    step = 2 * math.pi / SCARF_RIBS

    def f(x, y, z, nx, ny, nz):
        d = _D(x.shape[0], C_RED)
        # the top of the roll sits under the head's overhang: keep it in shadow
        top = (ny > 0.55) & (y > 0.010)
        d.fl[top] |= FL_FORCE_SH | FL_NORIM
        rho = np.sqrt(x * x + z * z)
        phi = np.arctan2(x, z)
        k = phi / step
        fr = np.abs(k - np.round(k)) * step * rho          # arc distance to the nearest rib
        _line_merge(d.lf, d.lw, np.where(np.abs(ny) < 0.8, fr, np.inf).astype(f32), 0.30)
        return d
    return f


def _decal_tail(hw, last, seg_len):
    def f(x, y, z, nx, ny, nz):
        d = _D(x.shape[0], C_RED)
        flat = np.abs(nz) > 0.5
        rib = np.minimum(np.minimum(np.abs(x - 0.45 * hw), np.abs(x + 0.45 * hw)), np.abs(x))
        _line_merge(d.lf, d.lw, np.where(flat, rib, np.inf).astype(f32), 0.28)
        if last:
            _line_merge(d.lf, d.lw, np.abs(y - (seg_len * 0.5 - 0.012)).astype(f32), 0.45)
        return d
    return f


def _decal_ear(sx):
    def f(x, y, z, nx, ny, nz):
        d = _D(x.shape[0], hexc('#6B7889'))
        outer = (x * sx > 0.01) & (np.abs(nx) > 0.7)
        rr = np.sqrt(y * y + z * z)
        _line_merge(d.lf, d.lw, np.where(outer & (rr < 0.022), np.abs(y * 0.8 + z * 0.6), np.inf)
                    .astype(f32), 0.6)
        _line_merge(d.lf, d.lw, np.where(outer, np.abs(rr - 0.022), np.inf).astype(f32), 0.5)
        rust = outer & (rr > 0.022) & (vnoise3(y * 180, z * 180, x * 10, 17 if sx > 0 else 19) > 0.6)
        d.col[rust] = mix(d.col[rust], C_RUST, 0.65)
        return d
    return f


def _decal_leg():
    def extra(d, x, y, z, nx, ny, nz):
        pass
    return _decal_simple(C_SLATE, 31, 0.82, 26.0)


def _decal_shin():
    def f(x, y, z, nx, ny, nz):
        d = _D(x.shape[0], C_SLATE)
        _apply_chips(d, x, y, z, 37, 0.82, C_SLATE, 26.0)
        _line_merge(d.lf, d.lw, np.abs(y + 0.016).astype(f32), 0.5)
        return d
    return f


def _decal_foot():
    def f(x, y, z, nx, ny, nz):
        d = _D(x.shape[0], C_FOOT)
        _line_merge(d.lf, d.lw, np.where(np.abs(ny) < 0.8, np.abs(y + 0.046), np.inf).astype(f32), 0.55)
        d.col[y < -0.046] = C_FOOT * 0.8
        return d
    return f


BELLOWS_P = 0.030


def _sd_bellows_y(x, y, z, y0, y1, r, phase):
    yy = np.clip(y, y0, y1)
    rr = r + 0.0045 * np.cos(2 * math.pi * (y / BELLOWS_P + phase))
    return (np.sqrt(x * x + (y - yy) ** 2 + z * z) - rr) * 0.92


def _decal_bellows_leg(phase):
    def f(x, y, z, nx, ny, nz):
        d = _D(x.shape[0], C_LEG)
        k = y / BELLOWS_P + phase - 0.5
        fr = np.abs(k - np.round(k)) * BELLOWS_P
        _line_merge(d.lf, d.lw, np.where(np.abs(ny) < 0.9, fr, np.inf).astype(f32), 0.42)
        return d
    return f


def _decal_boot(sx):
    def f(x, y, z, nx, ny, nz):
        d = _D(x.shape[0], C_BOOT)
        _apply_chips(d, x, y, z, 83 if sx > 0 else 89, 0.80, C_BOOT, 22.0)
        sole_y = -0.024 - 0.036 + 0.009
        sole = y < sole_y
        d.col[sole] = C_SOLE
        _line_merge(d.lf, d.lw, np.where(np.abs(ny) < 0.85, np.abs(y - sole_y), np.inf).astype(f32), 0.6)
        return d
    return f


def _decal_hand(sx):
    def f(x, y, z, nx, ny, nz):
        d = _D(x.shape[0], C_CREAM)
        _apply_chips(d, x, y, z, 41 if sx > 0 else 43, 0.80, C_CREAM, 30.0)
        _line_merge(d.lf, d.lw, np.where(np.abs(ny) < 0.85, np.abs(y + 0.004), np.inf).astype(f32), 0.5)
        return d
    return f


def _decal_box(hx, hy, hz, rr):
    def f(x, y, z, nx, ny, nz):
        d = _D(x.shape[0], C_KRAFT)
        # edges (second smallest face distance)
        dx = hx - np.abs(x)
        dy = hy - np.abs(y)
        dz = hz - np.abs(z)
        st = np.sort(np.stack([dx, dy, dz], 0), axis=0)
        _line_merge(d.lf, d.lw, np.maximum(st[1] - rr * 0.3, 0).astype(f32), 0.75)
        # tape: across the top and down front/back
        tape = (np.abs(x) < 0.026) & ((dy < 0.003) | ((dz < 0.003) & (y > hy - 0.06)))
        d.col[tape] = C_TAPE
        _line_merge(d.lf, d.lw, np.where((dy < 0.003) | ((dz < 0.003) & (y > hy - 0.065)),
                                         np.abs(np.abs(x) - 0.026), np.inf).astype(f32), 0.35)
        # label on the front face, lower right
        fr = (z > hz - 0.003) & (nz > 0.6)
        lx, ly = x - hx * 0.45, y + hy * 0.42
        lab = sd_round_rect(lx, ly, 0.034, 0.026, 0.004)
        lm = fr & (lab < 0)
        d.col[lm] = C_LABEL
        _line_merge(d.lf, d.lw, np.where(fr, np.abs(lab), np.inf).astype(f32), 0.4)
        red = fr & (sd_round_rect(lx + 0.004, ly - 0.007, 0.020, 0.0045, 0.0045) < 0)
        d.col[red] = C_LOGO_RED
        grey = fr & (sd_round_rect(lx + 0.0105, ly + 0.008, 0.0135, 0.0035, 0.0035) < 0)
        d.col[grey] = C_LOGO_GREY
        # scuffs
        sc = vnoise3(x * 90, y * 90, z * 90, 51) > 0.74
        d.col[sc & ~tape & ~lm] = C_KRAFT * 0.9
        return d
    return f


def _decal_phone(hx, hy, hz, screen_col, lit):
    sw, sh = hx - 0.0045, hy - 0.0085

    def f(x, y, z, nx, ny, nz):
        d = _D(x.shape[0], C_PHONE)
        fr = (z > hz - 0.0015) & (nz > 0.7)
        scr = fr & (np.abs(x) < sw) & (np.abs(y) < sh)
        d.col[scr] = screen_col
        d.fl[scr] |= FL_SCREEN | FL_NOSH
        if lit:
            d.em[scr] = 0.6
        rr = sd_round_rect(x, y, sw, sh, 0.001)
        _line_merge(d.lf, d.lw, np.where(fr, np.abs(rr), np.inf).astype(f32), 0.5)
        cam = fr & ((x) ** 2 + (y - (hy - 0.0045)) ** 2 < 0.0018 ** 2)
        d.col[cam] = hexc('#11141B')
        side = np.abs(nz) < 0.6
        d.col[side] = hexc('#4A5161')
        return d
    return f


def _decal_bag(hx, hy, hz):
    def f(x, y, z, nx, ny, nz):
        d = _D(x.shape[0], C_PAPER_BAG)
        dy = hy - y
        top = (dy < 0.004) & (ny > 0.6)
        d.col[top] = hexc('#6E5B45')
        dx = hx - np.abs(x)
        dz = hz - np.abs(z)
        st = np.sort(np.stack([dx, np.abs(hy - np.abs(y)), dz], 0), axis=0)
        _line_merge(d.lf, d.lw, np.maximum(st[1] - 0.002, 0).astype(f32), 0.6)
        # gusset folds on the sides + top fold band
        _line_merge(d.lf, d.lw, np.where(dx < 0.003, np.abs(z), np.inf).astype(f32), 0.45)
        _line_merge(d.lf, d.lw, np.where(np.abs(ny) < 0.6, np.abs(y - (hy - 0.03)), np.inf)
                    .astype(f32), 0.35)
        return d
    return f


# ---- part assembly ---------------------------------------------------------------
def _build_parts(W, face: Face, sec: Secondary, props: Sequence[Prop], ctx_common):
    parts = []
    anchors = {}

    def add(p, decal_factory):
        p.decal = decal_factory
        parts.append(p)
        return p

    # head --------------------------------------------------------------------
    Rh, th = W['head']

    def sdf_head(x, y, z):
        band = sd_round_cyl_y(x, y, z, HB_AX, HB_AZ, 0.11, 0.046, yc=0.11)
        dome = sd_ellipsoid(x, y - HD_YC, z, HD_AX, HD_AY, HD_AZ)
        return smin(band, dome, 0.008)

    add(Part('head', 'head', Rh, th, sdf_head, (0, 0.19, 0), 0.36, None, step=0.85), 'head')
    # ears
    for s, sx in (('L', 1), ('R', -1)):
        Re, te = Rh, th + Rh @ np.array([0.281 * sx, 0.12, 0.0])

        def sdf_ear(x, y, z):
            m = 0.034
            rho = np.sqrt(y * y + z * z) / m
            return sd_round_cyl((rho - 1) * m, None, x, 0.016, 0.006)
        add(Part('ear_' + s, 'ear_' + s, Re, te, sdf_ear, (0, 0, 0), 0.045, None, step=0.9,
                 lwk=0.9), ('ear', sx))
    # eyes
    for s, sx in (('L', 1), ('R', -1)):
        xs = EYE_X * sx
        zs = HB_AZ * math.sqrt(max(0.0, 1 - (EYE_X / HB_AX) ** 2))
        nrm = _norm([xs / HB_AX ** 2, 0, zs / HB_AZ ** 2])
        ax = _norm(nrm * 0.65 + np.array([0, 0, 1.0]) * 0.35)
        yaw = math.degrees(math.atan2(ax[0], ax[2]))
        Re = Rh @ ry(yaw)
        te = th + Rh @ (np.array([xs, EYE_Y, zs]) + ax * 0.004)

        def sdf_eye(x, y, z):
            m = EYE_R
            rho = np.sqrt(x * x + y * y)
            return sd_round_cyl(rho - m, None, z, 0.026, 0.008)
        add(Part('eye_' + s, 'eye_' + s, Re, te, sdf_eye, (0, 0, 0), 0.070, None, step=0.95,
                 lwk=1.0), ('eye', s))
        anchors['eye_' + s] = te + Re @ np.array([0, 0, 0.026])
    # antenna ------------------------------------------------------------------
    Ra, ta = W['antenna']
    droop = float(np.clip(sec.antenna_droop, 0, 1))
    bf, bs = sec.antenna_bend
    tf, ts_ = getattr(sec, 'antenna_bend_tip', (0.0, 0.0))
    segs = [(0.050, 4.0 + droop * 22 + bf * 0.4, -6.0 - bs * 0.4),
            (0.048, 10.0 + droop * 40 + bf * 0.6 + tf, -14.0 - bs * 0.6 - ts_)]
    Rc, tc = Ra, ta.copy()
    add(Part('ant_socket', 'antenna', Rc, tc,
             lambda x, y, z: sd_round_cyl((np.sqrt(x * x + z * z) - 0.016), None, y, 0.012, 0.004),
             (0, 0, 0), 0.03, None, step=0.95), ('const', C_BELLOWS))
    tc = tc + Rc @ np.array([0, 0.008, 0])
    for i, (L, bpitch, broll) in enumerate(segs):
        Rc = Rc @ rx(bpitch) @ rz(broll)
        add(Part(f'ant_rod{i}', 'antenna', Rc, tc,
                 (lambda L_: (lambda x, y, z: sd_capsule_y(x, y, z, 0.0, L_, 0.0065)))(L),
                 (0, L / 2, 0), L / 2 + 0.01, None, step=1.0, lwk=0.85), ('const', C_ROD))
        tc = tc + Rc @ np.array([0, L, 0])
    Rb, tb = Rc, tc + Rc @ np.array([0, 0.016, 0])
    add(Part('ant_ball', 'antenna_ball', Rb, tb, lambda x, y, z: sd_sphere(x, y, z, 0.0235),
             (0, 0, 0), 0.026, None, step=1.0), ('const', C_RED))
    anchors['antenna_tip'] = tb
    # neck ---------------------------------------------------------------------
    Rn, tn = W['neck']

    def sdf_neck(x, y, z):
        rho = np.sqrt(x * x + z * z)
        r = 0.076 + 0.007 * np.cos(2 * math.pi * (y - 0.005) / 0.022)
        return np.maximum((rho - r) * 0.9, np.abs(y - 0.036) - 0.046)
    add(Part('neck', 'neck', Rn, tn, sdf_neck, (0, 0.036, 0), 0.10, None, step=0.85), ('neck',))
    # scarf wrap + knot
    Rw = Rn @ rx(4.0) @ rz(-2.0)
    tw = tn + Rn @ np.array([0.0, 0.026, 0.004])
    RMAJ, RRAD, RHALF = 0.150, 0.070, 0.036      # ring: outer radius 0.22 m, 0.072 m tall

    def sdf_wrap(x, y, z):
        rho = np.sqrt(x * x + z * z)
        phi = np.arctan2(x, z)
        q = (rho - RMAJ) / RRAD
        e = np.sqrt(q * q + (y / RHALF) ** 2)
        rib = 0.0022 * np.cos(SCARF_RIBS * phi) + 0.0015 * np.sin(5 * phi + 1.3)
        return (e - 1.0) * RHALF - rib
    add(Part('scarf_wrap', 'scarf', Rw, tw, sdf_wrap, (0, 0, 0), RMAJ + RRAD + 0.01, None,
             step=0.75), ('wrap', RMAJ, RRAD))
    ka = math.radians(38.0)
    knot_local = np.array([(RMAJ + RRAD * 0.86) * math.sin(ka), -0.010, (RMAJ + RRAD * 0.86) * math.cos(ka)])
    Rk = Rw @ ry(38) @ rz(10)
    tk = tw + Rw @ knot_local
    add(Part('scarf_knot', 'scarf', Rk, tk,
             lambda x, y, z: sd_ellipsoid(x, y, z, 0.040, 0.036, 0.028),
             (0, 0, 0), 0.045, None, step=0.85), ('const', C_RED))
    # tails
    Rt, tt = W['torso']
    tails = _scarf_tails(tk, Rk, Rt, tt, sec, W)
    strokes = []
    for ti, (pts, hw, sgn) in enumerate(tails):
        n = len(pts) - 1
        wprev = None
        for i in range(n):
            a, b = pts[i], pts[i + 1]
            tdir = _norm(b - a)
            seg = float(np.linalg.norm(b - a))
            mid = (a + b) * 0.5
            if wprev is None:
                pl = Rt.T @ (mid - tt)
                outn = _norm(Rt @ np.array([pl[0], 0.0, pl[2]]))
                w0 = np.cross(tdir, outn)
                if np.linalg.norm(w0) < 1e-6:
                    w0 = np.array([1.0, 0, 0])
                wprev = _norm(w0)
            # parallel transport of the width axis + gentle twist
            wdir = _norm(wprev - np.dot(wprev, tdir) * tdir)
            tw = math.radians(1.0 * sgn + 0.8 * math.sin(sec.scarf_phase * 0.7 + i * 0.8))
            zdir = np.cross(wdir, tdir)
            wdir = _norm(wdir * math.cos(tw) + zdir * math.sin(tw))
            zdir = np.cross(wdir, tdir)
            wprev = wdir
            Rs = np.stack([wdir, tdir, zdir], 1)
            hwi = hw * (1.0 + 0.10 * i / n)
            L2 = seg * 0.5 + hwi * 0.28
            add(Part(f'tail{ti}_{i}', 'scarf', Rs, mid,
                     (lambda hw_, L_: (lambda x, y, z: sd_round_box(x, y, z, hw_, L_, 0.0062,
                                                                    0.0062)))(hwi, L2),
                     (0, 0, 0), math.sqrt(hwi * hwi + L2 * L2) + 0.012, None, step=0.95,
                     lwk=0.95), ('tail', hwi, i == n - 1, seg))
            if i == n - 1:
                # fringe: 8 thin tassel strands drawn as ink strokes (not geometry)
                end = mid + Rs @ np.array([0, seg * 0.5 - 0.002, 0])
                gdir = np.array([0, -1.0, 0]) + np.asarray(sec.scarf_wind) * 0.8
                for k in range(8):
                    u = (k - 3.5) / 3.5 * hwi * 0.86
                    p0 = end + Rs @ np.array([u, 0, 0.002])
                    L = 0.034 + 0.008 * (((k * 37 + ti * 11) % 5) / 4.0)
                    dirv = _norm(tdir * 0.6 + _norm(gdir) * 0.4 + wdir * (0.06 * (k - 3.5) / 3.5))
                    side = wdir * (0.004 * math.sin(k * 1.7 + ti + sec.scarf_phase))
                    p1 = p0 + dirv * L * 0.5 + side
                    p2 = p0 + dirv * L + side * 2.2
                    strokes.append(dict(pts=np.stack([p0, p1, p2]), width=1.25,
                                        color=(C_RED * 0.80) if k % 2 else shadow_color(C_RED) * 0.95,
                                        taper=True))
    # torso -------------------------------------------------------------------
    def sdf_torso(x, y, z):
        rho = np.sqrt(x * x + z * z)
        s = np.clip((y - TOR_YC) / TOR_HH, -1.0, 1.0)
        r = TOR_R0 + TOR_B * (1.0 - s * s)
        return sd_round_cyl(rho - r, None, y, TOR_HH, TOR_RB, TOR_YC) * 0.95
    add(Part('torso', 'torso', Rt, tt, sdf_torso, (0, TOR_YC, 0), 0.30, None, step=0.9),
        ('torso',))
    # dial
    dx_, dy_ = 0.018, 0.118
    rr_ = barrel_r(dy_)
    dz_ = math.sqrt(max(0.0, rr_ ** 2 - dx_ ** 2))
    yawd = math.degrees(math.atan2(dx_, dz_))
    Rd = Rt @ ry(yawd)
    td = tt + Rt @ np.array([dx_, dy_, dz_ - 0.004])
    add(Part('dial', 'dial', Rd, td,
             lambda x, y, z: sd_round_cyl(np.sqrt(x * x + y * y) - 0.066, None, z, 0.012, 0.006),
             (0, 0, 0), 0.075, None, step=0.95), ('dial',))
    # shoulder rings
    for s, sx in (('L', 1), ('R', -1)):
        tr_ = tt + Rt @ np.array([0.216 * sx, SHO[1], SHO[2]])
        add(Part('ring_' + s, 'ring_' + s, Rt, tr_,
                 lambda x, y, z: sd_torus_x(x, y, z, 0.045, 0.0145),
                 (0, 0, 0), 0.07, None, step=1.0), ('brass', 61 if sx > 0 else 67))
    # arms
    for s, sx in (('L', 1), ('R', -1)):
        Rs_, ts_ = W['shoulder_' + s]
        add(Part('uarm_' + s, 'arm_' + s, Rs_, ts_,
                 lambda x, y, z: sd_capsule_y(x, y, z, -UA, 0.0, 0.050),
                 (0, -UA / 2, 0), UA / 2 + 0.055, None, step=1.0), ('mint', 71 if sx > 0 else 73))
        Re_, te_ = W['elbow_' + s]
        add(Part('farm_' + s, 'arm_' + s, Re_, te_,
                 lambda x, y, z: sd_capsule_y(x, y, z, -FA + 0.01, 0.0, 0.0465),
                 (0, -FA / 2, 0), FA / 2 + 0.052, None, step=1.0), ('mint', 75 if sx > 0 else 77))
        Rw_, tw_ = W['wrist_' + s]

        def sdf_hand(x, y, z, sx=sx):
            xm = x * sx
            mit = sd_ellipsoid(xm, y + HAND_OFF, z, 0.056, 0.064, 0.047)
            th_ = sd_capsule(xm, y, z, (-0.030, -0.040, 0.020), (-0.050, -0.068, 0.036), 0.0195)
            return smin(mit, th_, 0.008)
        add(Part('hand_' + s, 'hand_' + s, Rw_, tw_, sdf_hand, (0, -HAND_OFF, 0.005), 0.085,
                 None, step=0.85), ('hand', sx))
        anchors['hand_' + s] = tw_ + Rw_ @ np.array([0, -HAND_OFF, 0])
    # legs
    for s, sx in (('L', 1), ('R', -1)):
        Rh_, th_ = W['hip_' + s]
        add(Part('thigh_' + s, 'leg_' + s, Rh_, th_,
                 lambda x, y, z: _sd_bellows_y(x, y, z, -THIGH, 0.0, 0.049, 0.0),
                 (0, -THIGH / 2, 0), THIGH / 2 + 0.058, None, step=0.85), ('bellows_leg', 0.0))
        Rk_, tk_ = W['knee_' + s]
        add(Part('shin_' + s, 'leg_' + s, Rk_, tk_,
                 lambda x, y, z: _sd_bellows_y(x, y, z, -SHIN, 0.0, 0.049, 0.5),
                 (0, -SHIN / 2, 0), SHIN / 2 + 0.058, None, step=0.85), ('bellows_leg', 0.5))
        Ra_, ta_ = W['ankle_' + s]

        def sdf_boot(x, y, z):
            b = sd_round_box(x, y + 0.024, z - 0.026, 0.066, 0.036, 0.094, 0.036)
            dome = sd_ellipsoid(x, y + 0.006, z - 0.012, 0.062, 0.050, 0.075)
            return smin(b, dome, 0.02)
        add(Part('foot_' + s, 'foot_' + s, Ra_, ta_, sdf_boot,
                 (0, -0.022, 0.026), 0.128, None, step=0.9), ('boot', sx))
        anchors['foot_' + s] = ta_ + Ra_ @ np.array([0, -0.058, 0.03])
        anchors['knee_' + s] = tk_
    # props ---------------------------------------------------------------------
    extra = {'strokes': strokes}
    for pi, pr in enumerate(props):
        _add_prop(parts, add, W, pr, pi, extra, anchors, face)
    # anchors
    anchors['head_top'] = th + Rh @ np.array([0, HD_YC + HD_AY, 0])
    anchors['nest'] = th + Rh @ (NEST_P + NEST_N * 0.045)
    anchors['chest_dial'] = td
    anchors['seat'] = tt + Rt @ np.array([0, TOR_YC - TOR_HH, 0])
    anchors['pelvis'] = W['pelvis'][1]
    anchors['mouth'] = th + Rh @ np.array([0, 0.040, HB_AZ])
    return parts, anchors, extra


def _scarf_tails(tk, Rk, Rt, tt, sec: Secondary, W):
    wind = np.asarray(sec.scarf_wind, np.float64)
    out = []
    specs = [(0.30, 0.045, np.array([-0.020, -0.020, 0.012]), 0.0, 1.0),
             (0.18, 0.043, np.array([0.030, -0.016, -0.008]), 1.9, -1.0)]
    for length, hw, off, ph, sgn in specs:
        n = 14 if length > 0.25 else 9
        seg = length / n
        p = tk + Rk @ off
        pts = [p.copy()]
        d0 = _norm(Rt @ np.array([0.16 * sgn - 0.02, -1.0, 0.12]))
        side = _norm(np.cross(d0, Rt @ np.array([0, 0, 1.0])) + 1e-9)
        for i in range(n):
            fr = (i + 1) / n
            g = np.array([0, -1.0, 0])
            flut = sec.scarf_flutter * math.sin(sec.scarf_phase + ph + i * 0.9) * fr
            curve = 0.20 * math.sin(math.pi * fr * 1.6 + ph) * sgn
            dvec = (d0 * (1 - 0.5 * fr) + g * 0.5 * fr + wind * (0.25 + 0.9 * fr)
                    + side * (flut * 0.6 + curve))
            dvec = _norm(dvec)
            q = p + dvec * seg
            # keep outside the barrel
            ql = Rt.T @ (q - tt)
            rho = math.hypot(ql[0], ql[2])
            if TOR_YC - TOR_HH - 0.05 < ql[1] < TOR_YC + TOR_HH + 0.02:
                rmin = float(barrel_r(ql[1])) + 0.016
                if ql[1] > TOR_YC + TOR_HH - TOR_RB:
                    rmin -= (ql[1] - (TOR_YC + TOR_HH - TOR_RB)) * 0.9
                if rho < rmin:
                    k = rmin / max(rho, 1e-6)
                    ql[0] *= k
                    ql[2] *= k
                    q = tt + Rt @ ql
                    q = p + _norm(q - p) * seg
            pts.append(q)
            p = q
        out.append((pts, hw, sgn))
    return out


def _hand_frame(W, side):
    Rw, tw = W['wrist_' + side]
    return Rw, tw + Rw @ np.array([0, -HAND_OFF, 0])


def _add_prop(parts, add, W, pr: Prop, pi, extra, anchors, face):
    if pr.attach in ('hand_L', 'hand_R'):
        Rb, tb = _hand_frame(W, pr.attach[-1])
    elif pr.attach == 'torso':
        Rb, tb = W['torso']
    elif pr.attach == 'head':
        Rb, tb = W['head']
    elif pr.attach == 'pelvis':
        Rb, tb = W['pelvis']
    else:
        Rb, tb = np.eye(3), np.zeros(3)
    R = Rb @ euler(*pr.rot)
    t = tb + Rb @ np.asarray(pr.offset, np.float64)
    if pr.kind == 'shopping_bag':
        # hangs from the hand under gravity, keeps the body's heading
        fwd_t = W['torso'][0] @ np.array([0, 0, 1.0])
        yaw_ = math.degrees(math.atan2(fwd_t[0], fwd_t[2]))
        R = ry(yaw_) @ euler(*pr.rot)
        t = tb + np.array([0, -0.035, 0])
    name = f'prop{pi}_{pr.kind}'
    if pr.kind == 'phone':
        hx, hy, hz = pr.size or (0.037, 0.076, 0.0048)
        lit = face.screen_on
        scol = hexc(pr.screen_color) if pr.screen_color else (hexc('#EAF2F7') if lit else C_SCREEN_OFF)
        add(Part(name, name, R, t,
                 lambda x, y, z: sd_round_box(x, y, z, hx, hy, hz, 0.0045),
                 (0, 0, 0), math.sqrt(hx * hx + hy * hy + hz * hz) + 0.01, None, step=1.0, lwk=0.9),
            ('phone', hx, hy, hz, scol, lit))
        sw, sh = hx - 0.0045, hy - 0.0085
        cs = [(-sw, sh), (sw, sh), (sw, -sh), (-sw, -sh)]
        anchors['phone_screen'] = np.stack([t + R @ np.array([cx, cy, hz]) for cx, cy in cs])
        anchors['phone'] = t
        extra['phone_normal'] = R @ np.array([0, 0, 1.0])
    elif pr.kind == 'parcel':
        hx, hy, hz = pr.size or (0.15, 0.11, 0.12)
        add(Part(name, name, R, t,
                 lambda x, y, z: sd_round_box(x, y, z, hx, hy, hz, 0.007),
                 (0, 0, 0), math.sqrt(hx * hx + hy * hy + hz * hz) + 0.01, None, step=1.0),
            ('box', hx, hy, hz, 0.007))
        anchors['parcel'] = t
    elif pr.kind == 'shopping_bag':
        hx, hy, hz = pr.size or (0.068, 0.085, 0.040)
        # bag hangs below the attach point: top of the bag 0.06 below
        tb_ = t + R @ np.array([0, -0.06 - hy, 0])
        add(Part(name, name, R, tb_,
                 lambda x, y, z: sd_round_box(x, y, z, hx, hy, hz, 0.006),
                 (0, 0, 0), math.sqrt(hx * hx + hy * hy + hz * hz) + 0.01, None, step=1.0),
            ('bag', hx, hy, hz))
        # handles
        for k, zz in enumerate((-0.012, 0.012)):
            a = np.array([-hx * 0.55, -0.06, zz])
            b = np.array([hx * 0.55, -0.06, zz])
            c = np.array([0.0, 0.0, zz])
            for j, (p0, p1) in enumerate(((a, c), (c, b))):
                add(Part(f'{name}_h{k}{j}', name + '_h', R, t,
                         (lambda p0_, p1_: (lambda x, y, z: sd_capsule(x, y, z, p0_, p1_, 0.0042)))(p0, p1),
                         (p0 + p1) / 2, float(np.linalg.norm(p1 - p0)) / 2 + 0.008, None, step=1.0,
                         lwk=0.7), ('const', hexc('#C9B08A')))
        # leek
        Rl = R @ rz(-20) @ rx(-8)
        tl = tb_ + R @ np.array([0.028, hy - 0.07, 0.0])
        add(Part(f'{name}_leek', name + '_leek', Rl, tl,
                 lambda x, y, z: sd_capsule_y(x, y, z, 0.0, 0.13, 0.0125),
                 (0, 0.065, 0), 0.08, None, step=1.0), ('leek_w',))
        for j, (ang, L) in enumerate(((-16, 0.11), (8, 0.13), (24, 0.09))):
            Rlf = Rl @ rz(ang) @ rx(8 * (j - 1))
            p0 = tl + Rl @ np.array([0, 0.12, 0])

            def sdf_leaf(x, y, z, L_=L):
                w = 0.012 * (1 - np.clip(y / L_, 0, 1) * 0.55)
                return np.maximum(np.maximum(np.abs(x) - w, np.abs(y - L_ / 2) - L_ / 2), np.abs(z) - 0.0035)
            add(Part(f'{name}_leaf{j}', name + '_leek', Rlf, p0, sdf_leaf, (0, L / 2, 0), L / 2 + 0.02,
                     None, step=0.8, lwk=0.8), ('const', C_LEEK_G if j != 1 else C_LEEK_G2))
        anchors['bag'] = tb_
    else:
        raise ValueError(pr.kind)


def _make_decal(spec, ctx_part):
    if isinstance(spec, str):
        spec = (spec,)
    k = spec[0]
    if k == 'head':
        return _decal_head(ctx_part)
    if k == 'eye':
        return _decal_eye(ctx_part, spec[1])
    if k == 'torso':
        return _decal_torso(ctx_part)
    if k == 'dial':
        return _decal_dial(ctx_part)
    if k == 'neck':
        return _decal_neck()
    if k == 'wrap':
        return _decal_scarf_wrap(spec[1], spec[2])
    if k == 'tail':
        return _decal_tail(spec[1], spec[2], spec[3])
    if k == 'ear':
        return _decal_ear(spec[1])
    if k == 'const':
        return _decal_simple(spec[1], chip_thr=1.0)
    if k == 'brass':
        return _decal_simple(C_BRASS, spec[1], 0.79, 60.0)
    if k == 'mint':
        return _decal_simple(C_MINT, spec[1], 0.79, 17.0)
    if k == 'hand':
        return _decal_hand(spec[1])
    if k == 'leg':
        return _decal_leg()
    if k == 'shin':
        return _decal_shin()
    if k == 'foot':
        return _decal_foot()
    if k == 'boot':
        return _decal_boot(spec[1])
    if k == 'bellows_leg':
        return _decal_bellows_leg(spec[1])
    if k == 'phone':
        return _decal_phone(spec[1], spec[2], spec[3], spec[4], spec[5])
    if k == 'box':
        return _decal_box(spec[1], spec[2], spec[3], spec[4])
    if k == 'bag':
        return _decal_bag(spec[1], spec[2], spec[3])
    if k == 'leek_w':
        def f(x, y, z, nx, ny, nz):
            d = _D(x.shape[0], C_LEEK_W)
            g = y > 0.085
            d.col[g] = mix(C_LEEK_W, C_LEEK_G2, 0.55)
            _line_merge(d.lf, d.lw, np.abs(y - 0.085).astype(f32), 0.35)
            return d
        return f
    raise ValueError(k)


# ----------------------------------------------------------------------------
# camera context + tracer
# ----------------------------------------------------------------------------
class _Ctx:
    pass


def _cam_ctx(right, down, fwd, P00, S, W, H):
    c = _Ctx()
    c.right, c.down, c.fwd = (np.asarray(v, np.float64) for v in (right, down, fwd))
    c.P00 = np.asarray(P00, np.float64)
    c.S, c.W, c.H = float(S), int(W), int(H)
    c.ex = c.right / c.S
    c.ey = c.down / c.S
    return c


def _trace(p: Part, cc, depth, want_detail=True):
    cw = p.R @ p.bc + p.t
    rel = cw - cc.P00
    u = float(rel @ cc.right) * cc.S
    v = float(rel @ cc.down) * cc.S
    tcen = float(rel @ cc.fwd)
    rp = p.br * cc.S
    j0, j1 = max(int(math.floor(u - rp)), 0), min(int(math.ceil(u + rp)) + 1, cc.W)
    i0, i1 = max(int(math.floor(v - rp)), 0), min(int(math.ceil(v + rp)) + 1, cc.H)
    if j0 >= j1 or i0 >= i1:
        return None
    jj = np.arange(j0, j1, dtype=f32)
    ii = np.arange(i0, i1, dtype=f32)
    S2 = cc.S * cc.S
    lat2 = ((ii[:, None] - f32(v)) ** 2 + (jj[None, :] - f32(u)) ** 2) / f32(S2)
    br2 = f32(p.br * p.br)
    m = lat2 < br2
    if not m.any():
        return None
    iy, ix = np.nonzero(m)
    half = np.sqrt(br2 - lat2[iy, ix])
    t0 = f32(tcen) - half
    t1 = f32(tcen) + half
    gy = iy + i0
    gx = ix + j0
    fi = gy * cc.W + gx
    keep = t0 < depth[fi]
    if not keep.any():
        return None
    fi, t0, t1 = fi[keep], t0[keep], t1[keep]
    gxf = gx[keep].astype(f32)
    gyf = gy[keep].astype(f32)
    RT = p.R.T
    o0 = (RT @ (cc.P00 - p.t)).astype(f32)
    ax = (RT @ cc.ex).astype(f32)
    ay = (RT @ cc.ey).astype(f32)
    dl = (RT @ cc.fwd).astype(f32)
    OX = o0[0] + gxf * ax[0] + gyf * ay[0]
    OY = o0[1] + gxf * ax[1] + gyf * ay[1]
    OZ = o0[2] + gxf * ax[2] + gyf * ay[2]
    n = fi.shape[0]
    eps = f32(0.35 / cc.S)
    hit_t = np.full(n, np.inf, f32)
    A_idx = np.arange(n)
    A_ox, A_oy, A_oz, A_t, A_t1 = OX, OY, OZ, t0.copy(), t1
    dx, dy, dz = f32(dl[0]), f32(dl[1]), f32(dl[2])
    step = f32(p.step)
    sdf = p.sdf
    last_d = None
    for k in range(p.iters):
        x = A_ox + A_t * dx
        y = A_oy + A_t * dy
        z = A_oz + A_t * dz
        dd = sdf(x, y, z)
        A_t = A_t + dd * step
        if (k % 3 == 2) or k == p.iters - 1:
            done = dd < eps
            gone = A_t > A_t1
            if done.any():
                hit_t[A_idx[done]] = A_t[done]
            keepa = ~(done | gone)
            if k == p.iters - 1:
                near = keepa & (dd < eps * 6)
                if near.any():
                    hit_t[A_idx[near]] = A_t[near]
            A_idx = A_idx[keepa]
            if A_idx.size == 0:
                break
            A_ox, A_oy, A_oz, A_t, A_t1 = A_ox[keepa], A_oy[keepa], A_oz[keepa], A_t[keepa], A_t1[keepa]
    h = np.isfinite(hit_t)
    if not h.any():
        return None
    fi_h = fi[h]
    th = hit_t[h]
    win = th < depth[fi_h]
    if not win.any():
        return None
    fi_h, th = fi_h[win], th[win]
    sel = np.flatnonzero(h)[win]
    if not want_detail:
        return fi_h, th
    x = OX[sel] + th * dx
    y = OY[sel] + th * dy
    z = OZ[sel] + th * dz
    e = f32(0.8 / cc.S)
    k1 = sdf(x + e, y - e, z - e)
    k2 = sdf(x - e, y - e, z + e)
    k3 = sdf(x - e, y + e, z - e)
    k4 = sdf(x + e, y + e, z + e)
    nx = k1 - k2 - k3 + k4
    ny = -k1 - k2 + k3 + k4
    nz = -k1 + k2 - k3 + k4
    nn = np.sqrt(nx * nx + ny * ny + nz * nz) + f32(1e-12)
    nx, ny, nz = nx / nn, ny / nn, nz / nn
    return fi_h, th, x, y, z, nx, ny, nz


# ----------------------------------------------------------------------------
# overgrowth (moss / flowers / nest): painted tiles composited into the G-buffer
# ----------------------------------------------------------------------------
# (joint, local point, local normal, size m, growth threshold t0, flowers?)
def _moss_anchors():
    A = []
    head_spots = [(-0.9, 70, 0.060, 0.00, 1), (2.7, 70, 0.062, 0.05, 0), (1.4, 58, 0.055, 0.10, 1),
                  (-2.1, 58, 0.058, 0.12, 0), (0.55, 80, 0.050, 0.18, 1), (-1.7, 42, 0.045, 0.30, 0),
                  (2.0, 36, 0.050, 0.34, 1), (-2.7, 30, 0.048, 0.40, 0), (3.1, 48, 0.055, 0.22, 0),
                  (-0.35, 52, 0.036, 0.55, 1), (1.0, 40, 0.040, 0.50, 0), (-1.25, 82, 0.050, 0.08, 0),
                  (0.9, 66, 0.042, 0.62, 1)]
    for th, ph, sz, t0, fl in head_spots:
        p, n = _dome_point(th, ph)
        A.append(('head', p, n, sz, t0, fl))
    top = TOR_YC + TOR_HH - 0.006
    for ang, rr, sz, t0, fl in ((1.25, 0.185, 0.050, 0.06, 1), (-1.35, 0.185, 0.050, 0.10, 0),
                                (2.55, 0.18, 0.048, 0.20, 0), (-2.6, 0.18, 0.046, 0.26, 1),
                                (0.45, 0.19, 0.036, 0.45, 1), (-0.6, 0.19, 0.034, 0.58, 0),
                                (3.14, 0.18, 0.045, 0.35, 0)):
        p = np.array([rr * math.sin(ang), top, rr * math.cos(ang)])
        n = _norm([0.35 * math.sin(ang), 1.0, 0.35 * math.cos(ang)])
        A.append(('torso', p, n, sz, t0, fl))
    for sx in (1, -1):
        A.append(('torso', np.array([0.226 * sx, SHO[1] + 0.06, SHO[2]]), _norm([0.6 * sx, 1, 0]),
                  0.042, 0.15 if sx > 0 else 0.28, 1 if sx > 0 else 0))
        A.append(('shoulder_' + ('L' if sx > 0 else 'R'), np.array([0.03 * sx, -0.03, 0.0]),
                  _norm([1.0 * sx, 0.6, 0.0]), 0.032, 0.48, 0))
        A.append(('hip_' + ('L' if sx > 0 else 'R'), np.array([0.0, -0.055, 0.05]), np.array([0, 0, 1.0]),
                  0.040, 0.32 if sx > 0 else 0.42, 1 if sx < 0 else 0))
        A.append(('ankle_' + ('L' if sx > 0 else 'R'), np.array([0.0, 0.012, 0.075]), _norm([0, 1, 0.3]),
                  0.034, 0.52, 1))
        A.append(('head', np.array([0.29 * sx, 0.15, 0.0]), _norm([0.5 * sx, 1, 0]), 0.026, 0.6, 0))
    A.append(('neck', np.array([-0.09, 0.07, -0.09]), _norm([-0.3, 1, -0.3]), 0.034, 0.38, 0))
    A.append(('neck', np.array([0.10, 0.065, -0.05]), _norm([0.3, 1, -0.1]), 0.030, 0.66, 1))
    # extra clumps that only show at heavy growth
    for th, ph, sz, t0, fl in ((0.2, 60, 0.05, 0.55, 0), (-0.6, 64, 0.046, 0.62, 1), (2.2, 52, 0.05, 0.5, 0),
                               (-2.45, 46, 0.05, 0.58, 1), (1.75, 74, 0.05, 0.44, 0), (-1.0, 30, 0.036, 0.72, 0)):
        p, n = _dome_point(th, ph)
        A.append(('head', p, n, sz, t0, fl))
    for sx in (1, -1):
        A.append(('shoulder_' + ('L' if sx > 0 else 'R'), np.array([0.035 * sx, -0.07, 0.01]),
                  _norm([1.0 * sx, 0.3, 0.2]), 0.030, 0.64, 1 if sx > 0 else 0))
        A.append(('torso', np.array([0.20 * sx, TOR_YC + TOR_HH - 0.03, -0.08]), _norm([0.7 * sx, 1, -0.3]),
                  0.040, 0.5, 0))
    A.append(('torso', np.array([0.0, TOR_YC + TOR_HH - 0.01, -0.19]), _norm([0, 1, -0.6]), 0.045, 0.42, 1))
    A = [(j, p, n, sz * 1.42, t0, fl) for (j, p, n, sz, t0, fl) in A]
    return A


MOSS_ANCHORS = _moss_anchors()

_MOSS_BASE = [hexc('#5D7E3D'), hexc('#6A8B43'), hexc('#557437'), hexc('#71914A')]
_MOSS_LIGHT = [hexc('#A7BC5C'), hexc('#B9C86A'), hexc('#97B458')]
_MOSS_DARK = [hexc('#3F5A2E'), hexc('#46623A'), hexc('#3A5530')]
_FLOWER = [hexc('#F7F3E6'), hexc('#F4B6C4'), hexc('#F6D86B'), hexc('#F7F3E6')]


_SH = 4            # cv2 sub-pixel shift bits for painted marks
_SHF = float(1 << _SH)


def _pt(x, y):
    return (int(round(x * _SHF)), int(round(y * _SHF)))


def _ellipse(img, cx, cy, r1, r2, ang):
    cv2.ellipse(img, _pt(cx, cy), (max(1, int(r1 * _SHF)), max(1, int(r2 * _SHF))), ang, 0, 360, 255, -1,
                cv2.LINE_AA, _SH)


def _paint_clump(rpx, seed, light2, flowers, grow):
    """Painted moss clump tile.  Returns rgb (T,T,3), alpha (T,T), lit (T,T) bool, h (T,T).
    Every mark comes from its own fixed-size random stream, so a growing clump keeps its marks
    (no popping / flicker between frames of a time-lapse)."""
    rs = np.random.default_rng(seed)
    T = int(rpx * 2.9) + 8
    c = T / 2.0
    yy, xx = np.mgrid[0:T, 0:T].astype(f32)
    u = (xx - c) / rpx
    v = (yy - c) / rpx
    k = 6 + int(rs.integers(0, 4))
    cen = rs.uniform(-0.48, 0.48, (k, 2)) * np.array([1.0, 0.55]) + np.array([0.0, -0.12])
    rad = rs.uniform(0.34, 0.60, k)
    base = _MOSS_BASE[int(rs.integers(0, len(_MOSS_BASE)))]
    dcol = _MOSS_DARK[int(rs.integers(0, len(_MOSS_DARK)))]
    lcol = _MOSS_LIGHT[int(rs.integers(0, len(_MOSS_LIGHT)))]
    lcol2 = _MOSS_LIGHT[int(rs.integers(0, len(_MOSS_LIGHT)))]
    dmin = np.full((T, T), 9.0, f32)
    for (cx, cy), r in zip(cen, rad):
        dmin = np.minimum(dmin, np.sqrt((u - cx) ** 2 + (v - cy) ** 2) - r)
    nz = vnoise2(u * 6.0 + seed * 0.37, v * 6.0, seed)
    nz2 = vnoise2(u * 15.0, v * 15.0 + seed * 0.11, seed + 5)
    d2 = dmin + (nz - 0.5) * 0.22 + (nz2 - 0.5) * 0.10
    aa = 1.2 / rpx
    alpha = np.clip(0.5 - d2 / aa, 0, 1).astype(f32)
    hgt = np.sqrt(np.clip(-dmin / 0.55, 0, 1)).astype(f32)
    gy_, gx_ = np.gradient(hgt)
    nxv, nyv = -gx_ * rpx * 0.9, -gy_ * rpx * 0.9
    nzv = np.ones_like(nxv) * 0.8
    nn = np.sqrt(nxv ** 2 + nyv ** 2 + nzv ** 2)
    lx, ly, lz = light2
    ndl = (nxv * lx + nyv * ly + nzv * lz) / nn
    lit = (ndl + (nz2 - 0.5) * 0.5 + (v * -0.12)) > 0.22
    rgb = np.empty((T, T, 3), f32)
    rgb[:] = base
    dab = np.zeros((T, T), np.uint8)
    for col, cnt, sel, sd in ((dcol, 26, -1, 101), (lcol, 34, 1, 102)):
        rd = np.random.default_rng(seed + sd)
        prm = rd.uniform(0, 1, (cnt, 5))
        dab[:] = 0
        for q in prm:
            px_ = -0.95 + 1.9 * q[0]
            py_ = -0.9 + 1.6 * q[1] + (-0.25 if sel > 0 else 0.25)
            r1 = (0.07 + 0.10 * q[3]) * rpx
            _ellipse(dab, c + px_ * rpx, c + py_ * rpx, r1, r1 * (0.45 + 0.35 * q[4]), 180 * q[2])
        m = dab.astype(f32) / 255.0
        m = m * lit if sel > 0 else m * (~lit | (nz > 0.6))
        rgb = rgb * (1 - m[..., None]) + col * m[..., None]
    # pointed leaves around the rim
    rl = np.random.default_rng(seed + 203)
    prm = rl.uniform(0, 1, (16, 5))
    leaf = np.zeros((T, T), np.uint8)
    for q in prm:
        a = -math.pi + (math.pi + 0.15) * q[0]
        rr = 0.55 + 0.40 * q[1]
        L = (0.12 + 0.10 * q[2]) * rpx
        _ellipse(leaf, c + math.cos(a) * rr * rpx, c + (math.sin(a) * rr * 0.8 - 0.1) * rpx, L, L * 0.32,
                 math.degrees(a) + (q[3] - 0.5) * 60)
    lm = leaf.astype(f32) / 255.0 * 0.8
    rgb = rgb * (1 - lm[..., None]) + lcol2 * lm[..., None]
    # grass blades grow in (no pop)
    rb = np.random.default_rng(seed + 304)
    nbl = int(rb.integers(2, 6))
    prm = rb.uniform(0, 1, (5, 3))
    gl = float(smoothstep(0.45, 0.9, grow))
    if gl > 0.02:
        blade = np.zeros((T, T), np.uint8)
        for q in prm[:nbl]:
            x0 = -0.5 + q[0]
            L = (0.6 + 0.5 * q[1]) * gl
            bend = (q[2] - 0.5) * 0.7
            pts = [_pt(c + (x0 + bend * t * t) * rpx, c + (-0.35 - L * t) * rpx) for t in np.linspace(0, 1, 6)]
            cv2.polylines(blade, [np.array(pts, np.int32)], False, 255, max(1, int(rpx * 0.06)), cv2.LINE_AA, _SH)
        bm = blade.astype(f32) / 255.0
        rgb = rgb * (1 - bm[..., None]) + hexc('#86A85A') * bm[..., None]
        alpha = np.maximum(alpha, bm)
        hgt = np.maximum(hgt, bm * 0.6)
        lit = lit | (bm > 0.5)
    # flowers open one by one (size grows), positions fixed
    if flowers:
        rf = np.random.default_rng(seed + 405)
        prm = rf.uniform(0, 1, (4, 3))
        fm = np.zeros((T, T), np.uint8)
        for i, q in enumerate(prm):
            g = float(smoothstep(0.55 + 0.08 * i, 0.72 + 0.08 * i, grow))
            if g <= 0.05:
                continue
            col = _FLOWER[int(q[0] * len(_FLOWER)) % len(_FLOWER)]
            fx, fy = -0.6 + 1.2 * q[1], -0.75 + 0.7 * q[2]
            pr = max(1.2, rpx * 0.075) * g
            fm[:] = 0
            for kk in range(5):
                a = kk * 2 * math.pi / 5 + i
                _ellipse(fm, c + fx * rpx + math.cos(a) * pr * 1.1, c + fy * rpx + math.sin(a) * pr * 1.1, pr, pr, 0)
            m = fm.astype(f32) / 255.0
            rgb = rgb * (1 - m[..., None]) + col * m[..., None]
            alpha = np.maximum(alpha, m)
            fm[:] = 0
            _ellipse(fm, c + fx * rpx, c + fy * rpx, pr * 0.7, pr * 0.7, 0)
            m = fm.astype(f32) / 255.0
            rgb = rgb * (1 - m[..., None]) + hexc('#F0B441') * m[..., None]
            lit = lit | (m > 0.3)
            hgt = np.maximum(hgt, m * 0.9)
    return rgb, alpha, lit, hgt


_MOSS_COOL = hexc('#24412F')     # cool dark at the base of a cushion (close-up detail)
_MOSS_WARM = hexc('#E9D88E')     # warm rim on the lit top edge
_SPORO_STALK = hexc('#94602F')
_SPORO_CAP = hexc('#6B4224')
_SPORO_HI = hexc('#E4B867')
_BLADE_COLS = (hexc('#5C8043'), hexc('#6B8E4C'), hexc('#82A45A'), hexc('#A2BA6E'), hexc('#C5D18C'))
ANT_PART_FLOOR = 0.40            # antenna_part: the moss stays around the lowest 40 % of the stem


def _seg_dist(px, py, poly):
    """Distance from points to a polyline (K,2) and the arc length (px) of the closest point.
    Flat cap at poly[0]: points before the first vertex are at distance inf."""
    best = np.full(np.shape(px), np.inf, f32)
    s_at = np.zeros(np.shape(px), f32)
    acc = 0.0
    for i in range(len(poly) - 1):
        ax, ay = float(poly[i][0]), float(poly[i][1])
        abx, aby = float(poly[i + 1][0]) - ax, float(poly[i + 1][1]) - ay
        L2 = abx * abx + aby * aby + 1e-9
        L = math.sqrt(L2)
        t = ((px - ax) * abx + (py - ay) * aby) / L2
        tc = np.clip(t, 0.0, 1.0)
        dx = px - (ax + tc * abx)
        dy = py - (ay + tc * aby)
        d = np.sqrt(dx * dx + dy * dy)
        if i == 0:
            d = np.where(t < 0.0, np.inf, d)
        upd = d < best
        best = np.where(upd, d, best).astype(f32)
        s_at = np.where(upd, acc + tc * L, s_at).astype(f32)
        acc += L
    return best, s_at


def antenna_rest_points(W):
    """World points of the antenna at rest (no droop, no bend) for the joints W = pose.fk():
    socket, rod0 base, rod0 end, rod1 end, ball center; and the tip direction.  Mirrors the
    antenna in _build_parts."""
    Ra, ta = W['antenna']
    Rc, tc = Ra, np.asarray(ta, np.float64).copy()
    pts = [tc.copy()]
    tc = tc + Rc @ np.array([0, 0.008, 0])
    pts.append(tc.copy())
    for L, bp, br in ((0.050, 4.0, -6.0), (0.048, 10.0, -14.0)):
        Rc = Rc @ rx(bp) @ rz(br)
        tc = tc + Rc @ np.array([0, L, 0])
        pts.append(tc.copy())
    pts.append(tc + Rc @ np.array([0, 0.016, 0]))
    return np.array(pts), Rc @ np.array([0.0, 1.0, 0.0])


def _antenna_corridor(W, cc, amount):
    """Parting for render(antenna_part=...): the upright stem from ANT_PART_FLOOR up through the
    ball and 0.12 m beyond, in G-buffer px.  Returns at(x0, y0, T) -> avoid dict in tile px, or
    None when the tile does not touch it."""
    pts, d_up = antenna_rest_points(W)
    seg = np.linalg.norm(np.diff(pts, axis=0), axis=1)
    s_floor = ANT_PART_FLOOR * float(seg.sum())
    poly = []
    acc = 0.0
    for i in range(len(seg)):
        a, b = pts[i], pts[i + 1]
        if not poly and acc + seg[i] >= s_floor:
            poly.append(a + (b - a) * ((s_floor - acc) / max(float(seg[i]), 1e-9)))
        if poly:
            poly.append(b)
        acc += float(seg[i])
    poly.append(pts[-1] + d_up * 0.12)
    rel = np.array(poly) - cc.P00
    q = np.stack([rel @ cc.right * cc.S, rel @ cc.down * cc.S], -1)
    S = cc.S
    w0 = (0.0065 + 0.0030) * S
    w1 = (0.0065 + 0.0140 * amount) * S
    ramp = 0.030 * S
    relb = pts[-1] - cc.P00
    ball = (float(relb @ cc.right) * S, float(relb @ cc.down) * S, (0.0235 + 0.010 * amount) * S)
    pad = max(w1, ball[2]) * 1.5 + 4.0
    lo = q.min(0) - pad
    hi = q.max(0) + pad

    def at(x0, y0, T):
        if x0 > hi[0] or y0 > hi[1] or x0 + T < lo[0] or y0 + T < lo[1]:
            return None
        return dict(poly=(q - np.array([x0, y0], np.float64)).astype(np.float32), w0=w0, w1=w1, ramp=ramp,
                    ball=(ball[0] - x0, ball[1] - y0, ball[2]))
    return at


def _carve_corridor(aT, avoid):
    """Clear a tile's alpha inside the antenna parting (the nest twigs in front of the stem)."""
    T = aT.shape[0]
    yy, xx = np.mgrid[0:T, 0:T].astype(f32)
    dist, s_at = _seg_dist(xx, yy, avoid['poly'])
    wv = avoid['w0'] + (avoid['w1'] - avoid['w0']) * smoothstep(0.0, avoid['ramp'], s_at)
    bx, by, br = avoid['ball']
    free = (dist < wv) | (((xx - bx) ** 2 + (yy - by) ** 2) < br * br)
    return np.where(free, 0.0, aT).astype(aT.dtype)


def _paint_clump_closeup(rpx, seed, light2, flowers, grow, detail=1.0, avoid=None):
    """Close-up surface for the clump _paint_clump(rpx, seed, ...) paints: the same masses (blob
    union), palette picks and flower positions, painted as a soft cushion - a darker, cooler base
    where it meets the metal, many tiny feathery dabs instead of big ovals, a broken fuzzy
    silhouette (no leafy lobes), a warm rim on the lit top edge, a few sporophyte stalks with
    capsules, fewer / thinner / tapered grass blades with light tips.
    avoid: dict(poly (K,2) tile px, w0, w1, ramp, ball=(x, y, r)) from _antenna_corridor - a parting
    kept free of moss; blades, flowers and stalks crossing it are left out."""
    rs = np.random.default_rng(seed)
    T = int(rpx * 2.9) + 8
    c = T / 2.0
    yy, xx = np.mgrid[0:T, 0:T].astype(f32)
    u = (xx - c) / rpx
    v = (yy - c) / rpx
    k = 6 + int(rs.integers(0, 4))
    cen = rs.uniform(-0.48, 0.48, (k, 2)) * np.array([1.0, 0.55]) + np.array([0.0, -0.12])
    rad = rs.uniform(0.34, 0.60, k)
    base = _MOSS_BASE[int(rs.integers(0, len(_MOSS_BASE)))]
    dcol = _MOSS_DARK[int(rs.integers(0, len(_MOSS_DARK)))]
    lcol = _MOSS_LIGHT[int(rs.integers(0, len(_MOSS_LIGHT)))]
    lcol2 = _MOSS_LIGHT[int(rs.integers(0, len(_MOSS_LIGHT)))]
    dmin = np.full((T, T), 9.0, f32)
    near = np.zeros((T, T), np.int32)
    for j, ((cx, cy), r) in enumerate(zip(cen, rad)):
        dj = (np.sqrt((u - cx) ** 2 + (v - cy) ** 2) - r).astype(f32)
        upd = dj < dmin
        near[upd] = j
        dmin = np.where(upd, dj, dmin)
    dt = float(np.clip(detail, 0.0, 1.0))
    nz = vnoise2(u * 6.0 + seed * 0.37, v * 6.0, seed)
    nz2 = vnoise2(u * 15.0, v * 15.0 + seed * 0.11, seed + 5)
    nz3 = vnoise2(u * 42.0 + 1.3, v * 42.0, seed + 7)
    nz4 = vnoise2(u * 100.0, v * 100.0 + 2.1, seed + 9)
    d2 = dmin + (nz - 0.5) * 0.22 + (nz2 - 0.5) * 0.10 + dt * ((nz3 - 0.5) * 0.07 + (nz4 - 0.5) * 0.05)
    free = None
    if avoid is not None:
        dist, s_at = _seg_dist(xx, yy, avoid['poly'])
        wv = avoid['w0'] + (avoid['w1'] - avoid['w0']) * smoothstep(0.0, avoid['ramp'], s_at)
        bx, by, br = avoid['ball']
        free = (dist < wv * (0.85 + 0.45 * nz3)) | (((xx - bx) ** 2 + (yy - by) ** 2) < (br * (0.9 + 0.2 * nz3)) ** 2)
        d2 = np.where(free, np.maximum(d2, 0.05), d2)
    aa = 1.2 / rpx
    alpha = np.clip(0.5 - d2 / aa, 0, 1).astype(f32)
    # broken, fuzzy silhouette: tiny tufts just outside the edge
    fringe = (d2 > 0.0) & (d2 < 0.08 * dt) & (nz4 > 0.58 + 3.0 * d2)
    if free is not None:
        fringe &= ~free
    alpha = np.maximum(alpha, fringe.astype(f32))
    hgt = np.sqrt(np.clip(-dmin / 0.55, 0, 1)).astype(f32)
    gy_, gx_ = np.gradient(hgt)
    nxv, nyv = -gx_ * rpx * 0.9, -gy_ * rpx * 0.9
    nzv = np.ones_like(nxv) * 0.8
    nn = np.sqrt(nxv ** 2 + nyv ** 2 + nzv ** 2)
    lx, ly, lz = light2
    ndl = (nxv * lx + nyv * ly + nzv * lz) / nn
    lit = (ndl + (nz2 - 0.5) * 0.5 + dt * (nz3 - 0.5) * 0.30 + (v * -0.12)) > 0.22
    # cushion volume + a darker, cooler base where it meets the metal
    rgb = np.empty((T, T, 3), f32)
    rgb[:] = base
    rgb *= (0.88 + 0.16 * hgt)[..., None]
    basef = (smoothstep(-0.15, 0.60, v) * (1.0 - 0.6 * hgt) * dt).astype(f32)
    cool = (_MOSS_COOL * 0.8 + dcol * 0.2).astype(f32)
    rgb += (cool - rgb) * (0.72 * basef)[..., None]
    # many tiny feathery dabs (fronds pointing away from the cushion centers)
    inside = (d2 < 0.0)
    if free is not None:
        inside &= ~free
    cand = np.flatnonzero(inside.ravel())
    area = float(cand.size)
    ang_f = np.degrees(np.arctan2(v - cen[near, 1], u - cen[near, 0])).ravel()

    def dabs(cov, r0, r1, ecc, sd):
        m8 = np.zeros((T, T), np.uint8)
        rm = 0.5 * (r0 + r1) * rpx
        n = int(cov * dt * area / (math.pi * rm * rm * ecc + 1e-6))
        if n <= 0 or cand.size == 0:
            return m8.astype(f32)
        rr = np.random.default_rng(seed + sd)
        idx = cand[rr.integers(0, cand.size, n)]
        py_, px_ = np.divmod(idx, T)
        q = rr.uniform(0, 1, (n, 2))
        rad_ = (r0 + (r1 - r0) * q[:, 0]) * rpx
        angs = ang_f[idx] + (q[:, 1] - 0.5) * 60.0
        for x_, y_, r_, a_ in zip(px_.tolist(), py_.tolist(), rad_.tolist(), angs.tolist()):
            _ellipse(m8, x_ + 0.5, y_ + 0.5, max(r_, 0.7), max(r_ * ecc, 0.55), a_)
        return m8.astype(f32) / 255.0

    shade_sel = ((~lit) | (basef > 0.25)).astype(f32)
    lit_f = lit.astype(f32)
    for cov, r0, r1, ecc, sd, colr, sel in (
            (0.32, 0.010, 0.026, 0.38, 601, mix(dcol, cool, 0.4), shade_sel),
            (0.22, 0.008, 0.020, 0.45, 602, np.clip(base * 1.12, 0, 1), None),
            (0.36, 0.010, 0.024, 0.40, 603, lcol, lit_f),
            (0.14, 0.006, 0.014, 0.50, 604, mix(lcol2 * 1.05, _MOSS_WARM, 0.25), lit_f * (ndl > 0.35))):
        m = dabs(cov, r0, r1, ecc, sd)
        if sel is not None:
            m = m * sel
        rgb += (np.asarray(colr, f32) - rgb) * m[..., None]
    # warm rim on the lit top edge (broken)
    rim = (d2 > -0.055) & (d2 <= 0.02) & lit & (ndl > 0.28) & (nz4 > 0.38) & (alpha > 0.5)
    rgb += (mix(lcol2, _MOSS_WARM, 0.6) - rgb) * (rim.astype(f32) * 0.85 * dt)[..., None]
    # sporophytes: a few tiny upright stalks with capsules
    sg = float(smoothstep(0.62, 0.92, grow)) * dt
    if sg > 0.05:
        rsp = np.random.default_rng(seed + 707)
        nsp = 2 + int(rsp.integers(0, 4))
        prm = rsp.uniform(0, 1, (5, 4))
        stk = np.zeros((T, T), np.uint8)
        capm = np.zeros((T, T), np.uint8)
        him = np.zeros((T, T), np.uint8)
        th_ = max(1, int(round(0.0085 * rpx)))
        for q in prm[:nsp]:
            cx_ = int(np.clip(c + (-0.55 + 1.1 * q[0]) * rpx, 1, T - 2))
            colm = alpha[:, cx_] > 0.5
            if not colm.any():
                continue
            y0_ = float(np.argmax(colm)) + 0.04 * rpx
            L = (0.12 + 0.12 * q[1]) * rpx * sg
            bend = (q[2] - 0.5) * 0.12 * rpx
            tt = np.linspace(0.0, 1.0, 7)
            xs_ = cx_ + bend * tt * tt
            ys_ = y0_ - L * tt
            if avoid is not None:
                dd, _ = _seg_dist(xs_.astype(f32), ys_.astype(f32), avoid['poly'])
                bxx, byy, brr = avoid['ball']
                if (dd < avoid['w1'] + 0.03 * rpx).any() or (np.hypot(xs_ - bxx, ys_ - byy) < brr + 0.03 * rpx).any():
                    continue
            cv2.polylines(stk, [np.array([_pt(x_, y_) for x_, y_ in zip(xs_, ys_)], np.int32)], False, 255, th_,
                          cv2.LINE_AA, _SH)
            ang = -90.0 + (bend / max(rpx, 1.0)) * 200.0 + (q[3] - 0.5) * 40.0
            _ellipse(capm, xs_[-1], ys_[-1], 0.026 * rpx, 0.012 * rpx, ang)
            _ellipse(him, xs_[-1] + lx * 0.008 * rpx, ys_[-1] + ly * 0.008 * rpx, 0.008 * rpx, 0.005 * rpx, ang)
        ms = stk.astype(f32) / 255.0
        mc = capm.astype(f32) / 255.0
        mh = him.astype(f32) / 255.0
        rgb += (_SPORO_STALK - rgb) * ms[..., None]
        rgb += (_SPORO_CAP - rgb) * mc[..., None]
        rgb += (_SPORO_HI - rgb) * (mh * mc * 0.9)[..., None]
        alpha = np.maximum(alpha, np.maximum(ms, mc))
        hgt = np.maximum(hgt, np.maximum(ms * 0.55, mc * 0.6))
        lit = lit | (ms > 0.5) | (mc > 0.5)
    # fewer, thinner, tapered grass blades with lighter tips (same stream as _paint_clump)
    rb = np.random.default_rng(seed + 304)
    nbl = int(rb.integers(2, 6))
    prm = rb.uniform(0, 1, (5, 3))
    gl = float(smoothstep(0.45, 0.9, grow))
    if gl > 0.02:
        nb2 = max(1, int(round(nbl * (1.0 - 0.5 * dt))))
        bms = [np.zeros((T, T), np.uint8) for _ in _BLADE_COLS]
        tt = np.linspace(0.0, 1.0, 13)
        for bi, q in enumerate(prm[:nb2]):
            x0 = -0.5 + q[0]
            L = (0.6 + 0.5 * q[1]) * gl
            bend = (q[2] - 0.5) * 0.7 * (1.0 + 0.9 * dt * (bi % 2))
            cxp = c + (x0 + bend * tt * tt) * rpx
            cyp = c + (-0.35 - L * tt) * rpx
            if avoid is not None:
                dd, _ = _seg_dist(cxp.astype(f32), cyp.astype(f32), avoid['poly'])
                bxx, byy, brr = avoid['ball']
                if (dd < avoid['w1'] + 0.03 * rpx).any() or (np.hypot(cxp - bxx, cyp - byy) < brr + 0.03 * rpx).any():
                    continue
            tx_, ty_ = np.gradient(cxp), np.gradient(cyp)
            tn = np.sqrt(tx_ ** 2 + ty_ ** 2) + 1e-9
            nx_, ny_ = -ty_ / tn, tx_ / tn
            hw = 0.03 * (1.0 - 0.35 * dt) * rpx * (1.0 - tt) ** 0.85 + 0.6
            for j in range(len(tt) - 1):
                quad = np.array([[cxp[j] + nx_[j] * hw[j], cyp[j] + ny_[j] * hw[j]],
                                 [cxp[j + 1] + nx_[j + 1] * hw[j + 1], cyp[j + 1] + ny_[j + 1] * hw[j + 1]],
                                 [cxp[j + 1] - nx_[j + 1] * hw[j + 1], cyp[j + 1] - ny_[j + 1] * hw[j + 1]],
                                 [cxp[j] - nx_[j] * hw[j], cyp[j] - ny_[j] * hw[j]]])
                ci = min(len(_BLADE_COLS) - 1, int(tt[j] * len(_BLADE_COLS)))
                cv2.fillConvexPoly(bms[ci], np.round(quad * _SHF).astype(np.int32), 255, cv2.LINE_AA, _SH)
        for ci, bm8 in enumerate(bms):
            if not bm8.any():
                continue
            bm = bm8.astype(f32) / 255.0
            rgb += (_BLADE_COLS[ci] - rgb) * bm[..., None]
            alpha = np.maximum(alpha, bm)
            hgt = np.maximum(hgt, bm * 0.6)
            lit = lit | (bm > 0.5)
    # flowers: same positions / sizes as _paint_clump
    if flowers:
        rf = np.random.default_rng(seed + 405)
        prm = rf.uniform(0, 1, (4, 3))
        fm = np.zeros((T, T), np.uint8)
        for i, q in enumerate(prm):
            g = float(smoothstep(0.55 + 0.08 * i, 0.72 + 0.08 * i, grow))
            if g <= 0.05:
                continue
            colf = _FLOWER[int(q[0] * len(_FLOWER)) % len(_FLOWER)]
            fx, fy = -0.6 + 1.2 * q[1], -0.75 + 0.7 * q[2]
            pr = max(1.2, rpx * 0.075) * g
            if avoid is not None:
                dd, _ = _seg_dist(np.array([c + fx * rpx], f32), np.array([c + fy * rpx], f32), avoid['poly'])
                bxx, byy, brr = avoid['ball']
                if dd[0] < avoid['w1'] + 2.5 * pr or math.hypot(c + fx * rpx - bxx, c + fy * rpx - byy) < brr + 2.5 * pr:
                    continue
            fm[:] = 0
            for kk in range(5):
                a = kk * 2 * math.pi / 5 + i
                _ellipse(fm, c + fx * rpx + math.cos(a) * pr * 1.1, c + fy * rpx + math.sin(a) * pr * 1.1, pr, pr, 0)
            m = fm.astype(f32) / 255.0
            rgb = rgb * (1 - m[..., None]) + colf * m[..., None]
            alpha = np.maximum(alpha, m)
            fm[:] = 0
            _ellipse(fm, c + fx * rpx, c + fy * rpx, pr * 0.7, pr * 0.7, 0)
            m = fm.astype(f32) / 255.0
            rgb = rgb * (1 - m[..., None]) + hexc('#F0B441') * m[..., None]
            lit = lit | (m > 0.3)
            hgt = np.maximum(hgt, m * 0.9)
    return rgb.astype(f32), alpha.astype(f32), lit, hgt.astype(f32)


def _paint_nest(rim2d, rpx, seed, amount, inside_visible):
    """Twig nest tile. rim2d: (K,2) projected rim points relative to tile center (px).
    Twigs are pre-drawn from fixed streams; growing `amount` only appends twigs."""
    T = int(rpx * 3.2) + 10
    c = T / 2.0
    rgb = np.zeros((T, T, 3), f32)
    a = np.zeros((T, T), f32)
    pts = (rim2d + c).astype(np.float32)
    body = np.zeros((T, T), np.uint8)
    poly = np.concatenate([pts, pts[::-1] + np.array([0, rpx * 0.55], np.float32)], 0)
    hull = cv2.convexHull((poly * _SHF).astype(np.int32))
    cv2.fillConvexPoly(body, hull, 255, cv2.LINE_AA, _SH)
    bm = body.astype(f32) / 255.0 * smoothstep(0.30, 0.65, amount)
    paint_layer(rgb, a, hexc('#6B4A30'), bm)
    if inside_visible and amount > 0.45:
        cav = np.zeros((T, T), np.uint8)
        inner = (pts - c) * 0.72 + c + np.array([0, rpx * 0.05], np.float32)
        cv2.fillPoly(cav, [(inner * _SHF).astype(np.int32)], 255, cv2.LINE_AA, _SH)
        paint_layer(rgb, a, hexc('#4A3324'), cav.astype(f32) / 255.0 * smoothstep(0.45, 0.8, amount))
    tw = np.zeros((T, T), np.uint8)
    cols = [hexc('#5C3F28'), hexc('#7A5634'), hexc('#A47B4E'), hexc('#C49A64')]
    K = len(pts)
    NT = 120
    rt = np.random.default_rng(seed)
    prm = rt.uniform(0, 1, (NT, 7))
    n_tw = int(NT * amount)
    for q in prm[:n_tw]:
        col = cols[int(q[0] * 4) % 4]
        k0 = int(q[1] * K) % K
        span = 3 + int(q[2] * 5)
        off = (-0.12 + 0.72 * q[3]) * rpx
        sel = [(k0 + j) % K for j in range(span)]
        arc = pts[sel] + np.array([(q[4] - 0.5) * 4, off], np.float32)
        arc = (arc - c) * (0.85 + 0.27 * q[5]) + c
        tw[:] = 0
        cv2.polylines(tw, [(arc * _SHF).astype(np.int32)], False, 255, max(1, int(rpx * (0.035 + 0.035 * q[6]))),
                      cv2.LINE_AA, _SH)
        paint_layer(rgb, a, col, tw.astype(f32) / 255.0)
    rsw = np.random.default_rng(seed + 1)
    prm = rsw.uniform(0, 1, (8, 3))
    for i, q in enumerate(prm[:int(8 * amount)]):
        k0 = int(q[0] * K) % K
        p0 = pts[k0]
        dirv = (p0 - c) / (np.linalg.norm(p0 - c) + 1e-6)
        L = (0.25 + 0.25 * q[1]) * rpx
        p1 = p0 + dirv * L + np.array([0, (-0.2 + 0.3 * q[2]) * rpx], np.float32)
        tw[:] = 0
        cv2.line(tw, _pt(*p0), _pt(*p1), 255, max(1, int(rpx * 0.04)), cv2.LINE_AA, _SH)
        paint_layer(rgb, a, cols[3] if i % 2 else cols[2], tw.astype(f32) / 255.0)
    hgt = a * 0.8
    yy, xx = np.mgrid[0:T, 0:T]
    lit = (yy < c + rpx * 0.15)
    return rgb, a, lit, hgt


# ----------------------------------------------------------------------------
# result
# ----------------------------------------------------------------------------
@dataclass
class RobotFrame:
    rgba: np.ndarray
    line: np.ndarray
    emissive: np.ndarray
    alpha: np.ndarray
    depth: np.ndarray
    shadow: Optional[np.ndarray]
    masks: dict
    anchors: dict
    bbox: tuple
    timings: dict = field(default_factory=dict)

    def over(self, bg, add_emissive=True):
        """Composite onto an sRGB float (H,W,3) background; returns a new array."""
        a = self.rgba[..., 3:4]
        out = bg * (1 - a) + self.rgba[..., :3] * a
        if add_emissive:
            out = out + self.emissive * 0.12
        return np.clip(out, 0, 1)


# ----------------------------------------------------------------------------
# main render
# ----------------------------------------------------------------------------
_GROUP_IDS = {}


def _gid(name):
    if name not in _GROUP_IDS:
        _GROUP_IDS[name] = len(_GROUP_IDS)
    return _GROUP_IDS[name]


def render(pose: Pose, cam: Camera, light: Optional[Light] = None, *, face: Optional[Face] = None,
           sec: Optional[Secondary] = None, props: Sequence[Prop] = (), overgrowth: float = 0.0,
           nest: float = 0.0, drawing_index: int = 0, receivers: Sequence[tuple] = (),
           ss: int = 2, line_scale: float = 1.0, point_lights: Sequence[tuple] = (),
           clip_near: Optional[float] = None, hide: Sequence[str] = (), moss_detail: float = 0.0,
           antenna_part: float = 0.0) -> RobotFrame:
    """Render one drawing of the robot.  See module docstring for conventions.

    receivers: world axis-aligned boxes (xmin, ymin, zmin, xmax, ymax, zmax) that receive the
               robot's cast shadow (floor, step...).  Output in RobotFrame.shadow.
    line_scale: multiplies all ink widths (1.0 = standard for this size).
    point_lights: ((world_pos, r0_m), ...) extra lights (e.g. a lit phone screen): for each one
               masks['point_lit_<i>'] = cel-shaped lit mask (N.L to the point, same group blur as
               the key light, no occlusion) x falloff 1 / (1 + (d / r0)^2).  Tint it yourself.
    clip_near: hide surfaces with depth < clip_near (Camera.depth_of units).
    hide: part names to leave out (e.g. the robot's own head in a point-of-view shot: 'head', 'ear_L',
          'ear_R', 'eye_L', 'eye_R', 'neck', 'ant_*', 'scarf_wrap', 'scarf_knot'); hiding 'head' also
          drops the moss on the head / neck / antenna and the nest.
    moss_detail: 0 (default, every wide / medium shot) .. 1 = close-up surface for the moss (soft
          cushions: cool dark base, fine feathery dabs, fuzzy broken edges, warm top rim, sporophytes,
          fewer thinner blades); same masses, colors and positions as the default look.
    antenna_part: 0..1 (needs moss_detail > 0) parts the moss and grass around the antenna standing
          at rest, from 40 % of the stem up (the antenna growing out of the moss crown)."""
    import time
    tm = {}
    t_start = time.perf_counter()
    light = light or Light()
    face = face or Face()
    sec = sec or Secondary()
    Wout, Hout = cam.size
    W = pose.fk()
    Lw = _norm(light.direction)
    right, up, fwd = cam.basis()
    down = -up
    parts, anchors3, extra = _build_parts(W, face, sec, props, None)
    hide_set = set(hide or ())
    if hide_set:
        parts = [p_ for p_ in parts if p_.name not in hide_set]
    hide_j = {'head', 'neck', 'antenna'} if 'head' in hide_set else set()
    if 'head' in hide_set:
        nest = 0.0
    # --- bbox of everything (output px) ---
    S1 = cam.scale
    pts = []
    for p in parts:
        cw = p.R @ p.bc + p.t
        q = cam.project(cw)
        pts.append((q[0] - p.br * S1, q[1] - p.br * S1, q[0] + p.br * S1, q[1] + p.br * S1))
    pts = np.array(pts)
    marg = 10 + 0.12 * S1 * (1.0 if (overgrowth > 0 or nest > 0) else 0.2)
    bx0 = int(max(0, math.floor(pts[:, 0].min() - marg)))
    by0 = int(max(0, math.floor(pts[:, 1].min() - marg)))
    bx1 = int(min(Wout, math.ceil(pts[:, 2].max() + marg)))
    by1 = int(min(Hout, math.ceil(pts[:, 3].max() + marg)))
    if bx1 <= bx0 or by1 <= by0:
        return _empty_frame(cam, anchors3)
    Wc, Hc = (bx1 - bx0) * ss, (by1 - by0) * ss
    S = S1 * ss
    # world position of internal pixel (0,0) center on the image plane (depth 0 = 20 m in front)
    tgt = np.asarray(cam.target, np.float64)
    ox = bx0 + 0.5 / ss - cam.center[0]
    oy = by0 + 0.5 / ss - cam.center[1]
    P00 = tgt + ox / S1 * right + oy / S1 * down - 20.0 * fwd
    cc = _cam_ctx(right, down, fwd, P00, S, Wc, Hc)
    cc.near = -np.inf if clip_near is None else float(clip_near)
    N = Wc * Hc
    depth = np.full(N, np.inf, f32)
    pid = np.full(N, -1, np.int32)
    nrm = np.zeros((N, 3), f32)
    col = np.zeros((N, 3), f32)
    fl = np.zeros(N, np.uint8)
    lf = np.full(N, np.inf, f32)
    lw = np.zeros(N, f32)
    em = np.zeros(N, f32)
    litov = np.full(N, -1, np.int8)
    # order parts front to back
    order = sorted(range(len(parts)), key=lambda i: float((parts[i].R @ parts[i].bc + parts[i].t - P00) @ fwd)
                   - parts[i].br)
    groups = []
    gnames = []
    for i, p in enumerate(parts):
        p.idx = i
        gnames.append(p.group)
    gid_of_part = np.array([_gid(g) for g in gnames] + [_gid('moss'), _gid('nest')], np.int32)
    MOSS_PID = len(parts)
    NEST_PID = len(parts) + 1
    lwk_of_part = np.array([p.lwk for p in parts] + [0.55 * (1.0 - 0.35 * float(np.clip(moss_detail, 0, 1))), 0.6],
                           f32)
    tm['setup'] = time.perf_counter() - t_start
    t0_ = time.perf_counter()
    for i in order:
        p = parts[i]
        res = _trace(p, cc, depth, True)
        if res is None:
            continue
        if clip_near is not None:
            kn = res[1] >= cc.near
            if not kn.any():
                continue
            res = tuple(a_[kn] for a_ in res)
        fi, th, x, y, z, nx, ny, nz = res
        ctxp = {'face': face, 'L_local': p.R.T @ Lw, 'R_world': p.R, 'S': S}
        dec = _make_decal(p.decal, ctxp)
        d = dec(x, y, z, nx, ny, nz)
        depth[fi] = th
        pid[fi] = i
        nw = (np.stack([nx, ny, nz], 1).astype(np.float64) @ p.R.T).astype(f32)
        nrm[fi] = nw
        col[fi] = d.col
        fl[fi] = d.fl
        lf[fi] = d.lf
        lw[fi] = d.lw
        em[fi] = d.em
    tm['trace'] = time.perf_counter() - t0_
    t0_ = time.perf_counter()
    # --- overgrowth tiles ---
    grow = float(np.clip(overgrowth, 0, 1))
    nest_a = float(np.clip(nest, 0, 1))
    Lscreen = (float(Lw @ right), float(Lw @ down), float(-(Lw @ fwd)))
    mdet = float(np.clip(moss_detail, 0.0, 1.0))
    corridor = None
    if mdet > 0.0 and antenna_part > 0.001 and 'antenna' not in hide_j:
        corridor = _antenna_corridor(W, cc, float(np.clip(antenna_part, 0.0, 1.0)))
    if grow > 0.001:
        for ai, (jn, pl, nl, sz, t_0, flw) in enumerate(MOSS_ANCHORS):
            if jn in hide_j:
                continue
            s = float(smoothstep(t_0, t_0 + 0.32, grow))
            if s <= 0.02:
                continue
            Rj, tj = W[jn]
            r_m = sz * (0.30 + 0.70 * s)
            cw = tj + Rj @ (np.asarray(pl) + np.asarray(nl) * r_m * 0.30)
            rpx = r_m * S
            if mdet > 0.0:
                T_ = int(rpx * 2.9) + 8
                rel_ = cw - P00
                x0_ = int(round(float(rel_ @ right) * S - T_ / 2.0))
                y0_ = int(round(float(rel_ @ down) * S - T_ / 2.0))
                if x0_ >= Wc or y0_ >= Hc or x0_ + T_ <= 0 or y0_ + T_ <= 0:
                    continue
                avoid = None if corridor is None else corridor(x0_, y0_, T_)
                rgbT, aT, litT, hT = _paint_clump_closeup(rpx, 1000 + ai * 7, Lscreen, bool(flw), s, mdet, avoid)
            else:
                rgbT, aT, litT, hT = _paint_clump(rpx, 1000 + ai * 7, Lscreen, bool(flw), s)
            _composite_tile(cc, cw, r_m, rgbT, aT, litT, hT, depth, pid, col, fl, nrm, litov,
                            MOSS_PID, lf, lw, em, right, up, fwd)
    if nest_a > 0.001:
        Rh, th = W['head']
        cwn = th + Rh @ (NEST_P + NEST_N * 0.012)
        rn = 0.085
        nrmw = Rh @ NEST_N
        t1v = _norm(np.cross(nrmw, [0.0, 0.0, 1.0]) if abs(nrmw[2]) < 0.9 else np.cross(nrmw, [1.0, 0, 0]))
        t2v = np.cross(nrmw, t1v)
        K = 40
        rim3 = [cwn + nrmw * 0.03 + (math.cos(a) * t1v + math.sin(a) * t2v) * rn
                for a in np.linspace(0, 2 * math.pi, K, endpoint=False)]
        c2 = np.array([(cwn - P00) @ right * S, (cwn - P00) @ down * S])
        rim2 = np.array([[(q - P00) @ right * S, (q - P00) @ down * S] for q in rim3]) - c2
        inside_vis = float(nrmw @ (-fwd)) > 0.15
        anchors3['nest_rim'] = np.array(rim3)
        rgbT, aT, litT, hT = _paint_nest(rim2, rn * S, 4242, nest_a, inside_vis)
        if corridor is not None:
            Tn = rgbT.shape[0]
            avn = corridor(int(round(c2[0] - Tn / 2.0)), int(round(c2[1] - Tn / 2.0)), Tn)
            if avn is not None:
                aT = _carve_corridor(aT, avn)
        _composite_tile(cc, cwn + nrmw * 0.02, rn * 0.8, rgbT, aT, litT, hT, depth, pid, col, fl, nrm, litov,
                        NEST_PID, lf, lw, em, right, up, fwd, center2=c2)
    tm['overgrowth'] = time.perf_counter() - t0_
    t0_ = time.perf_counter()
    # --- shadow map ---
    rob = pid >= 0
    cast = np.zeros(N, bool)
    lm = None
    lm_res = int(np.clip(2.1 * S1 * 0.8, 512, 1400))
    if light.cast and rob.any():
        lm = _light_map(parts, W, Lw, lm_res)
        idx = np.flatnonzero(rob)
        gy, gx = np.divmod(idx, Wc)
        P = (P00[None, :] + gx[:, None] * cc.ex[None, :] + gy[:, None] * cc.ey[None, :]
             + depth[idx, None].astype(np.float64) * fwd[None, :])
        cast_soft = np.zeros(N, f32)
        cast_soft[idx] = _lm_test(lm, P, bias=0.022, soft=True)
        cast = cast_soft
    tm['shadowmap'] = time.perf_counter() - t0_
    t0_ = time.perf_counter()
    # --- shading ---
    key_m, sh_m, dk_m = light.mults()
    ndl = nrm @ Lw.astype(f32)
    thr_part = np.array([light.head_threshold if p.group in ('head', 'ear_L', 'ear_R') else light.threshold
                         for p in parts] + [light.threshold, light.threshold], f32)
    thr = np.where(pid >= 0, thr_part[np.maximum(pid, 0)], light.threshold)
    s_raw = smoothstep(thr + 0.06, thr - 0.06, ndl).astype(f32)
    mo = litov >= 0
    s_raw[mo] = np.where(litov[mo] > 0, 0.0, 1.0)
    s_raw = np.maximum(s_raw, np.asarray(cast, f32))
    s_raw[(fl & FL_FORCE_SH) > 0] = 1.0
    nosh = (fl & (FL_EMIS | FL_HI | FL_NOSH)) > 0
    s_raw[nosh] = 0.0
    gid = np.where(rob, gid_of_part[np.maximum(pid, 0)], -1)
    size_scale = float(np.clip((1.15 * S1 / 600.0) ** 0.75, 0.35, 1.8))
    sig = 1.6 * size_scale * ss
    shade = np.zeros(N, f32)
    S2D = s_raw.reshape(Hc, Wc)
    G2D = gid.reshape(Hc, Wc)
    shade2 = shade.reshape(Hc, Wc)
    soft_groups = {_gid('scarf'): 2.4, _gid('antenna'): 0.6, _gid('antenna_ball'): 0.8}
    for g in np.unique(gid[rob]):
        m = G2D == g
        ys, xs = np.nonzero(m)
        y0, y1 = max(ys.min() - 8, 0), min(ys.max() + 9, Hc)
        x0, x1 = max(xs.min() - 8, 0), min(xs.max() + 9, Wc)
        mm = m[y0:y1, x0:x1]
        bl = norm_blur(S2D[y0:y1, x0:x1], mm, sig * soft_groups.get(int(g), 1.0))
        sub = shade2[y0:y1, x0:x1]
        sub[mm] = smoothstep(0.40, 0.60, bl[mm])
    shade[nosh] = 0.0
    plit = []
    if point_lights and rob.any():
        idx_r = np.flatnonzero(rob)
        gy_r, gx_r = np.divmod(idx_r, Wc)
        Pr = (P00[None, :] + gx_r[:, None] * cc.ex[None, :] + gy_r[:, None] * cc.ey[None, :]
              + depth[idx_r, None].astype(np.float64) * fwd[None, :])
        for (ppos, r0) in point_lights:
            dv = np.asarray(ppos, np.float64)[None, :] - Pr
            dd = np.sqrt((dv * dv).sum(1)) + 1e-6
            ndl_p = ((nrm[idx_r].astype(np.float64) * dv).sum(1) / dd).astype(f32)
            s_p = np.zeros(N, f32)
            s_p[idx_r] = smoothstep(0.02, 0.14, ndl_p)
            s_p[nosh] = 0.0
            S2p = s_p.reshape(Hc, Wc)
            outp = np.zeros((Hc, Wc), f32)
            for g in np.unique(gid[rob]):
                m = G2D == g
                ys, xs = np.nonzero(m)
                y0, y1 = max(ys.min() - 8, 0), min(ys.max() + 9, Hc)
                x0, x1 = max(xs.min() - 8, 0), min(xs.max() + 9, Wc)
                mm = m[y0:y1, x0:x1]
                bl = norm_blur(S2p[y0:y1, x0:x1], mm, sig * soft_groups.get(int(g), 1.0))
                sub = outp[y0:y1, x0:x1]
                sub[mm] = smoothstep(0.40, 0.60, bl[mm])
            fall = np.zeros(N, f32)
            fall[idx_r] = (1.0 / (1.0 + (dd / max(float(r0), 1e-3)) ** 2)).astype(f32)
            plit.append(outp * fall.reshape(Hc, Wc))
    # occlusion (second tone): pixels just behind a closer different group
    D2 = depth.reshape(Hc, Wc)
    Bfar = np.zeros((Hc, Wc), bool)
    gap_th = 0.03
    for sh_ in ((0, 1), (1, 0), (0, -1), (-1, 0)):
        Dn = np.roll(D2, sh_, (0, 1))
        Gn = np.roll(G2D, sh_, (0, 1))
        with np.errstate(invalid='ignore'):
            Bfar |= (G2D >= 0) & (Gn >= 0) & (Gn != G2D) & (Dn < D2 - gap_th)
    dark = np.zeros((Hc, Wc), f32)
    if Bfar.any():
        src = np.where(Bfar, 0, 255).astype(np.uint8)
        dist, lab = cv2.distanceTransformWithLabels(src, cv2.DIST_L2, 5, labelType=cv2.DIST_LABEL_PIXEL)
        zpix = np.flatnonzero(Bfar.ravel())
        lmap = np.zeros(int(lab.max()) + 2, np.int64)
        lmap[lab.ravel()[zpix]] = zpix
        nearest = lmap[lab]
        same = G2D.ravel()[nearest.ravel()].reshape(Hc, Wc) == G2D
        wn = smooth_field(Hc, Wc, int(30 * size_scale * ss) + 4, 777, 1.0)
        rband = (4.0 + 1.3 * wn) * size_scale * ss
        dark = ((dist < rband) & same & (G2D >= 0)).astype(f32)
        dark = gauss(dark, 1.0 * ss)
        dark = smoothstep(0.35, 0.65, dark)
    dark = dark.ravel() * (shade > 0.5) * (~nosh)
    sc = shadow_color(col)
    lit_c = col * key_m[None, :]
    sh_c = sc * sh_m[None, :]
    dk_c = shadow_color(sc) * dk_m[None, :]
    chrome = (fl & FL_CHROME) > 0
    shade_c = np.where(chrome, shade * 0.7, shade)
    fill = lit_c * (1 - shade_c[:, None]) + sh_c * shade_c[:, None]
    fill = fill * (1 - dark[:, None]) + dk_c * dark[:, None]
    fill[nosh] = col[nosh] * np.where(((fl[nosh] & FL_HI) > 0)[:, None], key_m[None, :] * 0.6 + 0.4, 1.0)
    # rim light
    rob2 = rob.reshape(Hc, Wc)
    dist_bg = cv2.distanceTransform(rob2.astype(np.uint8), cv2.DIST_L2, 5).ravel()
    if light.rim_color:
        rd = _norm(light.rim_dir)
        rs = np.array([rd @ right, rd @ down])
        rs = rs / (np.linalg.norm(rs) + 1e-6)
        nsx = nrm @ right.astype(f32)
        nsy = nrm @ down.astype(f32)
        nsn = np.sqrt(nsx * nsx + nsy * nsy) + 1e-6
        facing = (nsx * rs[0] + nsy * rs[1]) / nsn
        n3 = nrm @ rd.astype(f32)
        wr = light.rim_width * S * (0.5 + 0.7 * np.clip(facing, 0, 1))
        rim = rob & (dist_bg < wr) & (facing > 0.30) & (n3 > -0.35) & ~nosh & ((fl & FL_NORIM) == 0)
        rim_f = gauss(rim.reshape(Hc, Wc).astype(f32), 1.6 * ss * size_scale)
        rim = (rim_f.ravel() > 0.5) & rob & ~nosh
        rim_m = hexc(light.rim_color) * 1.08 * light.rim_gain
        fill[rim] = np.clip(col[rim] * 0.35 + col[rim] * rim_m[None, :] * 0.85, 0, 1)
    tm['shade'] = time.perf_counter() - t0_
    t0_ = time.perf_counter()
    # --- ink lines ---
    lines = _ink_lines(Hc, Wc, ss, S, size_scale * line_scale, pid, gid, D2, nrm, fill, shade, lf, lw,
                       lwk_of_part, MOSS_PID, NEST_PID, drawing_index, rob2, dist_bg)
    if extra.get('strokes'):
        _draw_strokes(extra['strokes'], cc, D2, lines[0], lines[1], ss, size_scale * line_scale, drawing_index)
    tm['lines'] = time.perf_counter() - t0_
    t0_ = time.perf_counter()
    # --- composite at ss, downsample ---
    F = fill.reshape(Hc, Wc, 3)
    A = rob2.astype(f32)
    lcov, lcol = lines
    rgb = F.copy()
    a = A.copy()
    rgb = rgb * (1 - lcov[..., None]) + lcol * lcov[..., None]
    a = np.maximum(a, lcov)
    rgb = np.where(a[..., None] > 0, rgb, 0)
    scr_m = ((fl & FL_SCREEN) > 0).reshape(Hc, Wc).astype(f32)
    em_col = np.where(scr_m[..., None] > 0, hexc('#DCEBFF')[None, None, :], C_AMBER[None, None, :])
    em_rgb = (em.reshape(Hc, Wc)[..., None] * em_col).astype(f32)
    Hs, Ws = by1 - by0, bx1 - bx0

    def ds(img):
        return cv2.resize(img, (Ws, Hs), interpolation=cv2.INTER_AREA)
    pm = ds(np.concatenate([rgb * a[..., None], a[..., None]], -1))
    a1 = pm[..., 3]
    rgb1 = pm[..., :3] / np.maximum(a1[..., None], 1e-6)
    lpm = ds(np.concatenate([lcol * lcov[..., None], lcov[..., None]], -1))
    la1 = lpm[..., 3]
    lrgb1 = lpm[..., :3] / np.maximum(la1[..., None], 1e-6)
    em1 = ds(em_rgb)
    scr1 = ds(scr_m)
    shd1 = ds((shade.reshape(Hc, Wc) * rob2).astype(f32))
    dep1 = D2.reshape(Hs, ss, Ws, ss).min(axis=(1, 3))
    # full frame outputs
    rgba = np.zeros((Hout, Wout, 4), f32)
    rgba[by0:by1, bx0:bx1, :3] = np.clip(rgb1, 0, 1)
    rgba[by0:by1, bx0:bx1, 3] = np.clip(a1, 0, 1)
    line = np.zeros((Hout, Wout, 4), f32)
    line[by0:by1, bx0:bx1, :3] = np.clip(lrgb1, 0, 1)
    line[by0:by1, bx0:bx1, 3] = np.clip(la1, 0, 1)
    emi = np.zeros((Hout, Wout, 3), f32)
    emi[by0:by1, bx0:bx1] = em1
    alpha = rgba[..., 3].copy()
    dep = np.full((Hout, Wout), np.inf, f32)
    dep[by0:by1, bx0:bx1] = dep1
    masks = {}
    ksh = np.zeros((Hout, Wout), f32)
    ksh[by0:by1, bx0:bx1] = np.clip(shd1, 0, 1)
    masks['key_shade'] = ksh
    for i_p, pm_ in enumerate(plit):
        mp = np.zeros((Hout, Wout), f32)
        mp[by0:by1, bx0:bx1] = ds(pm_)
        masks['point_lit_%d' % i_p] = mp
    if 'phone_screen' in anchors3:
        ms = np.zeros((Hout, Wout), f32)
        ms[by0:by1, bx0:bx1] = scr1
        masks['phone_screen'] = ms
    # receivers
    shadow = None
    if receivers and lm is not None:
        shadow = _receiver_shadow(cam, receivers, lm, size_scale)
    elif receivers:
        lm = _light_map(parts, W, Lw, lm_res)
        shadow = _receiver_shadow(cam, receivers, lm, size_scale)
    # anchors to px
    anchors = {}
    for k, v in anchors3.items():
        v = np.asarray(v, np.float64)
        anchors[k] = cam.project(v)
        if v.ndim == 1:
            anchors[k + '_depth'] = float(cam.depth_of(v))
    tm['composite'] = time.perf_counter() - t0_
    tm['total'] = time.perf_counter() - t_start
    return RobotFrame(rgba, line, emi, alpha, dep, shadow, masks, anchors, (bx0, by0, bx1, by1), tm)


def _empty_frame(cam, anchors3):
    Wout, Hout = cam.size
    z = np.zeros((Hout, Wout), f32)
    return RobotFrame(np.zeros((Hout, Wout, 4), f32), np.zeros((Hout, Wout, 4), f32),
                      np.zeros((Hout, Wout, 3), f32), z, np.full((Hout, Wout), np.inf, f32), None, {},
                      {k: cam.project(v) for k, v in anchors3.items()}, (0, 0, 0, 0))


def _composite_tile(cc, cw, r_m, rgbT, aT, litT, hT, depth, pid, col, fl, nrm, litov, PID, lf, lw, em,
                    right, up, fwd, center2=None):
    T = rgbT.shape[0]
    rel = cw - cc.P00
    if center2 is None:
        cx, cy = float(rel @ cc.right) * cc.S, float(rel @ cc.down) * cc.S
    else:
        cx, cy = center2
    dc = float(rel @ cc.fwd)
    x0 = int(round(cx - T / 2.0))
    y0 = int(round(cy - T / 2.0))
    xa, ya = max(x0, 0), max(y0, 0)
    xb, yb = min(x0 + T, cc.W), min(y0 + T, cc.H)
    if xa >= xb or ya >= yb:
        return
    sub = (slice(ya - y0, yb - y0), slice(xa - x0, xb - x0))
    aS = aT[sub]
    m = aS > 0.5
    if not m.any():
        return
    ys, xs = np.nonzero(m)
    fi = (ys + ya) * cc.W + (xs + xa)
    dT = dc - hT[sub][m] * r_m * 1.0 + 0.002
    win = (dT < depth[fi]) & (dT >= getattr(cc, 'near', -np.inf))
    fi = fi[win]
    depth[fi] = dT[win]
    pid[fi] = PID
    col[fi] = rgbT[sub][m][win]
    fl[fi] = FL_PAINT
    litov[fi] = litT[sub][m][win].astype(np.int8)
    lf[fi] = np.inf
    lw[fi] = 0
    em[fi] = 0
    # normals: sphere-ish facing camera
    yy = (ys[win] + ya - cy) / (r_m * cc.S)
    xx = (xs[win] + xa - cx) / (r_m * cc.S)
    zz = np.sqrt(np.clip(1 - xx * xx - yy * yy, 0.05, 1))
    nw = (xx[:, None] * right[None, :] - yy[:, None] * up[None, :] - zz[:, None] * fwd[None, :])
    nrm[fi] = (nw / np.linalg.norm(nw, axis=1, keepdims=True)).astype(f32)


def _light_map(parts, W, Lw, res=448):
    res = int(res)
    c = W['pelvis'][1] + np.array([0, 0.35, 0])
    R = 1.05
    fwdL = -Lw
    rightL = np.cross(fwdL, [0, 1, 0])
    if np.linalg.norm(rightL) < 1e-6:
        rightL = np.array([1.0, 0, 0])
    rightL = _norm(rightL)
    upL = np.cross(rightL, fwdL)
    S = res / (2 * R)
    P00 = c - R * rightL + R * upL - 6.0 * fwdL + (0.5 / S) * rightL - (0.5 / S) * upL
    cc = _cam_ctx(rightL, -upL, fwdL, P00, S, res, res)
    depth = np.full(res * res, np.inf, f32)
    for p in parts:
        if not p.cast:
            continue
        pp = Part(p.name, p.group, p.R, p.t, p.sdf, p.bc, p.br, None, p.step, min(p.iters, 30), p.lwk)
        r = _trace(pp, cc, depth, False)
        if r is None:
            continue
        fi, th = r
        depth[fi] = th
    D = depth.reshape(res, res)
    # conservative: min over 3x3 (avoids light leaks at silhouettes)
    Dm = cv2.erode(np.where(np.isfinite(D), D, 1e6).astype(f32), np.ones((3, 3), np.uint8))
    return dict(cc=cc, D=Dm, res=res)


def _lm_test(lm, P, bias, soft=False):
    cc = lm['cc']
    res = lm['res']
    rel = P - cc.P00[None, :]
    u = rel @ cc.right * cc.S
    v = rel @ cc.down * cc.S
    d = rel @ cc.fwd
    inside = (u >= 0) & (u < res - 1) & (v >= 0) & (v < res - 1)
    if not soft:
        iu = np.clip(np.round(u).astype(np.int64), 0, res - 1)
        iv = np.clip(np.round(v).astype(np.int64), 0, res - 1)
        return inside & (d > lm['D'][iv, iu] + bias)
    j0 = np.clip(np.floor(u).astype(np.int64), 0, res - 2)
    i0 = np.clip(np.floor(v).astype(np.int64), 0, res - 2)
    wu = np.clip(u - j0, 0, 1)
    wv = np.clip(v - i0, 0, 1)
    D = lm['D']
    out = np.zeros(P.shape[0], np.float64)
    for di, dj, w in ((0, 0, (1 - wu) * (1 - wv)), (0, 1, wu * (1 - wv)), (1, 0, (1 - wu) * wv), (1, 1, wu * wv)):
        out += w * (d > D[i0 + di, j0 + dj] + bias)
    return (out * inside).astype(f32)


def _receiver_shadow(cam: Camera, receivers, lm, size_scale):
    W0, H0 = cam.size
    Wout, Hout = (W0 + 1) // 2, (H0 + 1) // 2          # computed at half resolution
    right, up, fwd = cam.basis()
    tgt = np.asarray(cam.target, np.float64)
    yy, xx = np.mgrid[0:Hout, 0:Wout].astype(np.float64)
    ox = (xx * 2 + 1.0 - cam.center[0]) / cam.scale
    oy = (yy * 2 + 1.0 - cam.center[1]) / cam.scale
    O = tgt[None, None, :] + ox[..., None] * right + (-oy[..., None]) * up - 20.0 * fwd
    tbest = np.full((Hout, Wout), np.inf)
    inv = np.where(np.abs(fwd) > 1e-9, 1.0 / np.where(np.abs(fwd) > 1e-9, fwd, 1.0), 1e12)
    for (x0, y0, z0, x1, y1, z1) in receivers:
        lo = np.array([x0, y0, z0])
        hi = np.array([x1, y1, z1])
        ta = (lo - O) * inv
        tb = (hi - O) * inv
        tmin = np.minimum(ta, tb).max(-1)
        tmax = np.maximum(ta, tb).min(-1)
        hit = (tmax >= tmin) & (tmax > 0)
        tt = np.where(hit, np.maximum(tmin, 0), np.inf)
        tbest = np.minimum(tbest, tt)
    ok = np.isfinite(tbest)
    out = np.zeros((Hout, Wout), f32)
    if not ok.any():
        return np.zeros((H0, W0), f32)
    P = O[ok] + tbest[ok][:, None] * fwd
    sh = _lm_test(lm, P, bias=0.01, soft=True).astype(f32)
    out[ok] = sh
    out = cv2.resize(out, (W0, H0), interpolation=cv2.INTER_LINEAR)
    out = gauss(out, 1.4 * size_scale + 0.8)
    return smoothstep(0.42, 0.58, out).astype(f32)


def _ink_lines(Hc, Wc, ss, S, size_scale, pid, gid, D2, nrm, fill, shade, lf, lw, lwk_of_part,
               MOSS_PID, NEST_PID, drawing_index, rob2, dist_bg):
    """Returns (coverage (Hc,Wc), color (Hc,Wc,3))."""
    P2 = pid.reshape(Hc, Wc)
    G2 = gid.reshape(Hc, Wc)
    F2 = fill.reshape(Hc, Wc, 3)
    N2 = nrm.reshape(Hc, Wc, 3)
    SH2 = shade.reshape(Hc, Wc)
    seed = 9000 + int(drawing_index) * 7919
    wnoise = smooth_field(Hc, Wc, int(26 * ss * size_scale) + 6, seed, 1.0)
    wnoise2 = smooth_field(Hc, Wc, int(90 * ss * size_scale) + 6, seed + 1, 1.0)
    w_sil = 2.65 * ss * size_scale
    w_in = 1.40 * ss * size_scale
    w_dec = 1.15 * ss * size_scale
    paint_pid = (P2 == MOSS_PID) | (P2 == NEST_PID)
    lk = np.where(P2 >= 0, lwk_of_part[np.maximum(P2, 0)], 1.0)
    # ---------- silhouette ----------
    E = np.zeros((Hc, Wc), bool)
    for sh_ in ((0, 1), (1, 0), (0, -1), (-1, 0)):
        E |= rob2 & ~np.roll(rob2, sh_, (0, 1))
    E[0, :] |= rob2[0, :]
    E[-1, :] |= rob2[-1, :]
    E[:, 0] |= rob2[:, 0]
    E[:, -1] |= rob2[:, -1]
    ny_scr = N2[..., 1]
    press = 0.86 + 0.32 * SH2 + 0.12 * np.clip(-ny_scr, 0, 1)
    wE = w_sil * press * (1 + 0.16 * wnoise + 0.08 * wnoise2) * np.where(paint_pid, 0.45, 1.0) * np.minimum(lk, 1.0)
    cE = mix(INK[None, None, :], F2 * 0.55, 0.22)
    mossc = mix(hexc('#2F4224')[None, None, :], F2 * 0.6, 0.35)
    cE = np.where(paint_pid[..., None], mossc, cE)
    cov_s, col_s = _dt_lines(E, wE, cE, Hc, Wc)
    # break up moss outlines
    if paint_pid.any():
        brk = smoothstep(0.35, 0.65, vnoise2(np.arange(Wc)[None, :] * 0.06 / ss, np.arange(Hc)[:, None] * 0.06 / ss,
                                             seed + 3))
        near_moss = cv2.dilate(paint_pid.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
        cov_s = np.where(near_moss, cov_s * (0.35 + 0.65 * brk), cov_s)
    # ---------- inner (id / depth / crease) ----------
    Ei = np.zeros((Hc, Wc), bool)
    wI = np.zeros((Hc, Wc), f32)
    cI = np.zeros((Hc, Wc, 3), f32)
    for sh_ in ((0, 1), (1, 0)):
        Pn = np.roll(P2, sh_, (0, 1))
        Gn = np.roll(G2, sh_, (0, 1))
        Dn = np.roll(D2, sh_, (0, 1))
        Nn = np.roll(N2, sh_, (0, 1))
        both = (P2 >= 0) & (Pn >= 0)
        if sh_ == (0, 1):
            both[:, 0] = False
        else:
            both[0, :] = False
        fin = np.isfinite(Dn) & np.isfinite(D2)
        gap = np.zeros(D2.shape, f32)
        gap[fin] = np.abs(Dn[fin] - D2[fin])
        diffg = both & (Gn != G2)
        ndot = (N2 * Nn).sum(-1)
        sameg = both & (Gn == G2)
        dgap = sameg & (gap > 0.022)
        crease = sameg & (Pn != P2) & (ndot < 0.72) & ~dgap
        crease_s = sameg & (Pn == P2) & (ndot < 0.35) & ~dgap
        e = diffg | dgap | crease | crease_s
        if not e.any():
            continue
        # mark the farther pixel; width from the front part
        here_far = D2 > Dn
        front_lk = np.where(here_far, np.roll(lk, sh_, (0, 1)), lk)
        front_paint = np.where(here_far, np.roll(paint_pid, sh_, (0, 1)), paint_pid)
        wgt = np.where(dgap, np.clip((gap - 0.022) / 0.05, 0.25, 1.0), 1.0)
        wgt = np.where(crease | crease_s, 0.75 * np.clip((0.72 - ndot) / 0.4, 0.3, 1.0), wgt)
        wv = w_in * wgt * front_lk * np.where(front_paint, 0.6, 1.0)
        # assign to the farther pixel position
        Ffront = np.where(here_far[..., None], np.roll(F2, sh_, (0, 1)), F2)
        cv = mix(INK[None, None, :], Ffront * 0.6, 0.38)
        cv = np.where(front_paint[..., None], mix(hexc('#2F4224')[None, None, :], Ffront * 0.6, 0.4), cv)
        # farther pixel is either here or the neighbour (shift back)
        far_here = e & here_far
        far_nb = e & ~here_far
        upd = far_here & (wv > wI)
        wI[upd] = wv[upd]
        cI[upd] = cv[upd]
        Ei |= far_here
        # neighbour side: the neighbour pixel is at -sh_ relative to the roll
        m_nb = np.roll(far_nb, (-sh_[0], -sh_[1]), (0, 1))
        wv_nb = np.roll(wv, (-sh_[0], -sh_[1]), (0, 1))
        cv_nb = np.roll(cv, (-sh_[0], -sh_[1]), (0, 1))
        upd = m_nb & (wv_nb > wI)
        wI[upd] = wv_nb[upd]
        cI[upd] = cv_nb[upd]
        Ei |= m_nb
    Ei &= rob2
    wI = wI * (1 + 0.18 * wnoise)
    cov_i, col_i = _dt_lines(Ei, wI, cI, Hc, Wc)
    # ---------- decal lines ----------
    LF = lf.reshape(Hc, Wc)
    LW = lw.reshape(Hc, Wc)
    fin = np.isfinite(LF)
    LFc = np.where(fin, LF, 1.0).astype(f32)
    gx = np.zeros((Hc, Wc), f32)
    gy = np.zeros((Hc, Wc), f32)
    same_x = (P2[:, 1:] == P2[:, :-1]) & fin[:, 1:] & fin[:, :-1]
    dxf = np.abs(LFc[:, 1:] - LFc[:, :-1]) * same_x
    gx[:, :-1] = np.maximum(gx[:, :-1], dxf)
    gx[:, 1:] = np.maximum(gx[:, 1:], dxf)
    same_y = (P2[1:, :] == P2[:-1, :]) & fin[1:, :] & fin[:-1, :]
    dyf = np.abs(LFc[1:, :] - LFc[:-1, :]) * same_y
    gy[:-1, :] = np.maximum(gy[:-1, :], dyf)
    gy[1:, :] = np.maximum(gy[1:, :], dyf)
    g = np.sqrt(gx * gx + gy * gy)
    g = np.where(g > 1e-9, np.minimum(g, 3.0 / S), 1.0 / S)
    dpx = LFc / g
    wd = w_dec * LW * (1 + 0.15 * wnoise) * lk
    cov_d = np.clip(wd * 0.5 - dpx + 0.5, 0, 1) * (fin & (LW > 0) & rob2)
    col_d = mix(INK[None, None, :], F2 * 0.62, 0.45)
    # ---------- combine (inner, decal, silhouette) + jitter ----------
    cov = np.zeros((Hc, Wc), f32)
    colr = np.zeros((Hc, Wc, 3), f32)
    for cv_, cl_ in ((cov_i, col_i), (cov_d, col_d), (cov_s, col_s)):
        na = cv_ + cov * (1 - cv_)
        wn = cv_ / np.maximum(na, 1e-6)
        colr = colr * (1 - wn[..., None]) + cl_ * wn[..., None]
        cov = na
    amp = 0.33 * ss
    jx = smooth_field(Hc, Wc, int(48 * ss) + 4, seed + 11, amp * 0.6)
    jy = smooth_field(Hc, Wc, int(48 * ss) + 4, seed + 12, amp * 0.6)
    jx = np.clip(jx, -amp, amp)
    jy = np.clip(jy, -amp, amp)
    mx_, my_ = np.meshgrid(np.arange(Wc, dtype=f32), np.arange(Hc, dtype=f32))
    mapx = (mx_ + jx).astype(f32)
    mapy = (my_ + jy).astype(f32)
    cov = cv2.remap(cov, mapx, mapy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=0)
    colr = cv2.remap(colr, mapx, mapy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    return cov.astype(f32), colr.astype(f32)


def _draw_strokes(strokes, cc, D2, cov, col, ss, size_scale, drawing_index):
    """Thin hand-drawn strokes (tassels, straws) from 3D polylines; depth tested per segment."""
    Hc, Wc = cov.shape
    rng = np.random.default_rng(5150 + 7919 * int(drawing_index))
    for st in strokes:
        P = np.asarray(st['pts'], np.float64)
        rel = P - cc.P00[None, :]
        u = rel @ cc.right * cc.S
        v = rel @ cc.down * cc.S
        dd = rel @ cc.fwd
        w = max(1.0, st['width'] * ss * size_scale)
        jit = rng.uniform(-0.25, 0.25, (len(P), 2)) * ss
        n = len(P)
        for i in range(n - 1):
            mu, mv = (u[i] + u[i + 1]) * 0.5, (v[i] + v[i + 1]) * 0.5
            iu, iv = int(mu), int(mv)
            if not (0 <= iu < Wc and 0 <= iv < Hc):
                continue
            if D2[iv, iu] < (dd[i] + dd[i + 1]) * 0.5 - 0.012:
                continue
            ww = w * (1.0 - 0.55 * (i + 1) / (n - 1)) if st.get('taper') else w
            ua, va = u[i] + jit[i, 0], v[i] + jit[i, 1]
            ub, vb = u[i + 1] + jit[i + 1, 0], v[i + 1] + jit[i + 1, 1]
            pad = int(ww) + 3
            x0, x1 = max(int(min(ua, ub)) - pad, 0), min(int(max(ua, ub)) + pad + 1, Wc)
            y0, y1 = max(int(min(va, vb)) - pad, 0), min(int(max(va, vb)) + pad + 1, Hc)
            if x0 >= x1 or y0 >= y1:
                continue
            mm = np.zeros((y1 - y0, x1 - x0), np.uint8)
            a = (int(round((ua - x0) * 16)), int(round((va - y0) * 16)))
            b = (int(round((ub - x0) * 16)), int(round((vb - y0) * 16)))
            cv2.line(mm, a, b, 255, max(1, int(round(ww))), cv2.LINE_AA, 4)
            c = mm.astype(f32) / 255.0
            cs = cov[y0:y1, x0:x1]
            ls = col[y0:y1, x0:x1]
            na = c + cs * (1 - c)
            wn = c / np.maximum(na, 1e-6)
            ls[:] = ls * (1 - wn[..., None]) + np.asarray(st['color'], f32)[None, None, :] * wn[..., None]
            cs[:] = na


def _dt_lines(E, wE, cE, Hc, Wc):
    if not E.any():
        return np.zeros((Hc, Wc), f32), np.zeros((Hc, Wc, 3), f32)
    src = np.where(E, 0, 255).astype(np.uint8)
    dist, lab = cv2.distanceTransformWithLabels(src, cv2.DIST_L2, 5, labelType=cv2.DIST_LABEL_PIXEL)
    z = np.flatnonzero(E.ravel())
    lmap = np.zeros(int(lab.max()) + 2, np.int64)
    lmap[lab.ravel()[z]] = z
    near = lmap[lab]
    w = wE.ravel()[near.ravel()].reshape(Hc, Wc)
    cov = np.clip(w * 0.5 - dist + 0.5, 0, 1).astype(f32)
    col = cE.reshape(-1, 3)[near.ravel()].reshape(Hc, Wc, 3)
    return cov, col
