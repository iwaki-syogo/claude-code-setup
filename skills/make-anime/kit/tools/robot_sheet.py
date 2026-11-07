"""Render the robot review images (model sheet, expressions, poses, lighting, overgrowth,
turntable, bird) into review/robot/.

    ./.venv/bin/python tools/robot_sheet.py            # everything
    ./.venv/bin/python tools/robot_sheet.py model poses  # only some

Also checks determinism (same call twice => identical pixels) and measures single-core time
for one 1920x1080 drawing with the robot ~600 px tall (ss=2).
"""
import os
import sys

for _k in ('OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS', 'VECLIB_MAXIMUM_THREADS'):
    os.environ.setdefault(_k, '1')

import math
import shutil
import subprocess
import time
from multiprocessing import Pool

import numpy as np
import cv2
from PIL import Image, ImageDraw, ImageFont

P = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, P)
cv2.setNumThreads(1)

from lib import robot as R  # noqa: E402

OUT = os.path.join(P, 'review', 'robot')
TMP = os.path.join(P, 'tmp', 'robot_turntable')
PAPER = R.hexc('#F3EBDD')
LOG = []


def log(*a):
    s = ' '.join(str(x) for x in a)
    print(s, flush=True)
    LOG.append(s)


def font(sz):
    for f in ('/System/Library/Fonts/Helvetica.ttc', '/System/Library/Fonts/Supplemental/Arial.ttf',
              '/Library/Fonts/Arial.ttf'):
        if os.path.exists(f):
            try:
                return ImageFont.truetype(f, sz)
            except Exception:
                pass
    return ImageFont.load_default()


def to8(img):
    return (np.clip(img, 0, 1) * 255 + 0.5).astype(np.uint8)


def label(img8, text, xy, size=26, color=(110, 90, 80)):
    im = Image.fromarray(img8)
    d = ImageDraw.Draw(im)
    d.text(xy, text, fill=color, font=font(size))
    return np.asarray(im)


def save(name, img):
    path = os.path.join(OUT, name)
    Image.fromarray(img if img.dtype == np.uint8 else to8(img)).save(path)
    log('wrote', path, img.shape[1], 'x', img.shape[0])


def vgrad(h, w, stops):
    """vertical gradient from list of (t, '#hex')"""
    t = np.linspace(0, 1, h)[:, None]
    out = np.zeros((h, w, 3), np.float32)
    ts = [s[0] for s in stops]
    cs = [R.hexc(s[1]) for s in stops]
    for c in range(3):
        out[..., c] = np.interp(t, ts, [cc[c] for cc in cs])
    return out


# ---------------------------------------------------------------------------
def model_sheet():
    views = [(0, 'FRONT'), (-38, '3/4 FRONT'), (-90, 'SIDE (robot left)'), (-142, '3/4 BACK'), (180, 'BACK')]
    Wv, Hv = 600, 820
    sc = 525.0           # ~600 px from feet to antenna tip
    canvas = np.ones((Hv, Wv * len(views), 3), np.float32) * PAPER
    ground_y = 740
    # guide lines (ground, seat/barrel bottom, shoulder, eye line, head top)
    for yw, c in ((0.0, '#D9CBB4'), (0.198, '#E6DAC6'), (0.535, '#E6DAC6'), (0.730, '#E6DAC6'),
                  (0.995, '#E6DAC6')):
        y = int(round(ground_y - yw * sc))
        canvas[y:y + 2, :] = R.hexc(c)
    for k, (yaw, name) in enumerate(views):
        pose = R.pose_stand()
        pose.root_rot = (yaw, 0, 0)
        cam = R.Camera(scale=sc, target=(0, 0.0, 0), center=(Wv / 2, ground_y), size=(Wv, Hv), pitch=0)
        fr = R.render(pose, cam, R.light_studio(), drawing_index=k,
                      receivers=[(-3, -1, -3, 3, 0.0, 3)])
        bg = canvas[:, k * Wv:(k + 1) * Wv]
        bg = bg * (1 - fr.shadow[..., None] * 0.16)
        canvas[:, k * Wv:(k + 1) * Wv] = fr.over(bg)
    img = to8(canvas)
    for k, (yaw, name) in enumerate(views):
        img = label(img, name, (k * Wv + 24, 22), 28)
    img = label(img, 'ROBO  model sheet  (h = 1.14 m, head 0.556 m wide)  studio light',
                (24, Hv - 46), 24, (140, 120, 105))
    save('model_sheet.png', img)


def expressions():
    exprs = R.EXPRESSIONS
    tw, th = 620, 560
    tiles = []
    for k, ex in enumerate(exprs):
        pose = R.pose_stand()
        pose.root_rot = (-16, 0, 0)
        sec = R.Secondary(antenna_droop=0.95 if ex == 'sad' else 0.0,
                          antenna_bend=(-10, 0) if ex == 'surprised' else (0, 0))
        lid = {'sleep': 0.45, 'sad': 0.16}.get(ex, 0.0)
        glow = {'sleep': 0.6}.get(ex, 1.0)
        if ex == 'sad':
            pose.set('head', pitch=9, roll=-4)
        if ex == 'determined':
            pose.set('head', pitch=-4)
        if ex == 'happy':
            pose.set('head', roll=7)
        cam = R.Camera(scale=980, target=(0, 0.86, 0.0), center=(tw / 2, th / 2 + 10), size=(tw, th), pitch=3)
        fr = R.render(pose, cam, R.light_studio(), face=R.Face(ex, eyelid=lid, eye_glow=glow), sec=sec,
                      drawing_index=k)
        bg = np.ones((th, tw, 3), np.float32) * PAPER
        t8 = to8(fr.over(bg))
        t8 = label(t8, ex, (20, 16), 30)
        tiles.append(t8)
    rows = [np.concatenate(tiles[0:3], 1), np.concatenate(tiles[3:6], 1)]
    save('expressions.png', np.concatenate(rows, 0))


def _step_bg(cam, W, H, step_h=0.30, edge_z=0.16):
    bg = np.ones((H, W, 3), np.float32) * PAPER
    top = cam.project(np.array([[-2, step_h, -2], [2, step_h, -2], [2, step_h, edge_z], [-2, step_h, edge_z]]))
    front = cam.project(np.array([[-2, step_h, edge_z], [2, step_h, edge_z], [2, 0, edge_z], [-2, 0, edge_z]]))
    cv2.fillPoly(bg, [top.astype(np.int32)], tuple(float(c) for c in R.hexc('#D9CDB8')), cv2.LINE_AA)
    cv2.fillPoly(bg, [front.astype(np.int32)], tuple(float(c) for c in R.hexc('#C4B59E')), cv2.LINE_AA)
    rec = [(-2, -1, -2, 2, step_h, edge_z), (-2, -1, edge_z, 2, 0.0, 3)]
    return bg, rec


def poses():
    W1, H1 = 600, 820
    out = []
    specs = [
        ('sit_step', R.pose_sit_step(), [], R.Face(), True),
        ('sit_hold_phone_up', R.pose_sit_hold_phone_up(), [R.Prop(**R.PHONE_UP)],
         R.Face('happy', look=(0.0, -0.4)), True),
        ('phone_on_lap', R.pose_phone_on_lap(), [R.Prop(**R.PHONE_ON_LAP)],
         R.Face(look=(0.0, -0.8)), True),
        ('stand', R.pose_stand(), [], R.Face(), False),
        ('walk (drawing 3/8) + bag', R.pose_walk(3 / 8.0), [R.Prop('shopping_bag', attach='hand_R')],
         R.Face(look=(0.2, 0)), False),
        ('hug_box + parcel', R.pose_hug_box(), [R.Prop(**R.HUG_PARCEL)], R.Face('happy'), False),
    ]
    for k, (nm, pose, props, face, step) in enumerate(specs):
        pose.root_rot = (pose.root_rot[0] - 32, pose.root_rot[1], pose.root_rot[2])
        cam = R.Camera(scale=470, target=(0, 0.0, 0), center=(W1 / 2, 700), size=(W1, H1), pitch=7)
        if step:
            bg, rec = _step_bg(cam, W1, H1)
        else:
            bg = np.ones((H1, W1, 3), np.float32) * PAPER
            rec = [(-3, -1, -3, 3, 0.0, 3)]
        fr = R.render(pose, cam, R.light_studio(), face=face, props=props, drawing_index=k, receivers=rec)
        bg = bg * (1 - fr.shadow[..., None] * 0.22)
        t8 = to8(fr.over(bg))
        if 'phone_screen' in fr.anchors:
            q = fr.anchors['phone_screen']
            im = Image.fromarray(t8)
            d = ImageDraw.Draw(im)
            d.line([tuple(q[i]) for i in (0, 1, 2, 3, 0)], fill=(40, 190, 230), width=1)
            for i, c in enumerate(q):
                d.ellipse([c[0] - 2.5, c[1] - 2.5, c[0] + 2.5, c[1] + 2.5], fill=(40, 190, 230))
            t8 = np.asarray(im)
        t8 = label(t8, nm, (20, 16), 26)
        out.append(t8)
    img = np.concatenate(out, 1)
    img = label(img, 'cyan = phone display corners returned in anchors["phone_screen"] (TL,TR,BR,BL)',
                (W1 + 20, H1 - 40), 18, (90, 120, 140))
    save('poses.png', img)


def lighting():
    W1, H1 = 640, 820
    out = []
    specs = [('spring morning', R.light_spring(), [(0, '#9CC7E6'), (1, '#EAF2F0')]),
             ('dusk backlight', R.light_dusk(), [(0, '#8C6FA8'), (0.55, '#E9837A'), (1, '#F6B26B')]),
             ('night bulb', R.light_night(), [(0, '#262E52'), (1, '#34406B')])]
    for k, (nm, L, grad) in enumerate(specs):
        pose = R.pose_stand()
        pose.root_rot = (-36, 0, 0)
        pose.set('head', pitch=-3, yaw=-8, roll=3)
        cam = R.Camera(scale=520, target=(0, 0.0, 0), center=(W1 / 2, 730), size=(W1, H1), pitch=4)
        fr = R.render(pose, cam, L, drawing_index=k, receivers=[(-3, -1, -3, 3, 0.0, 3)],
                      face=R.Face(eye_glow=1.0))
        bg = vgrad(H1, W1, grad)
        sh_m = L.mults()[1]
        bg = bg * (1 - fr.shadow[..., None] * (1 - sh_m[None, None, :]) * 0.8)
        comp = fr.over(bg)
        # cheap glow preview for the eye lamps (a compositor would do this properly)
        comp = np.clip(comp + cv2.GaussianBlur(fr.emissive, (0, 0), 6) * 0.35, 0, 1)
        t8 = label(to8(comp), nm, (20, 16), 28, (250, 245, 235) if k else (90, 80, 75))
        out.append(t8)
    save('lighting.png', np.concatenate(out, 1))


def overgrowth():
    W1, H1 = 640, 820
    out = []
    for k, g in enumerate((0.0, 0.5, 1.0)):
        pose = R.pose_sit_step()
        pose.root_rot = (-28, 0, 0)
        cam = R.Camera(scale=520, target=(0, 0.0, 0), center=(W1 / 2, 760), size=(W1, H1), pitch=9)
        bg, rec = _step_bg(cam, W1, H1)
        face = R.Face('sleep' if g > 0.7 else 'neutral', eyelid=0.5 * g, eye_glow=1 - 0.6 * g)
        fr = R.render(pose, cam, R.light_spring(), face=face, overgrowth=g, nest=g, drawing_index=k,
                      receivers=rec)
        bg = bg * (1 - fr.shadow[..., None] * 0.25)
        t8 = label(to8(fr.over(bg)), f'overgrowth {g:.1f} / nest {g:.1f}', (20, 16), 26)
        out.append(t8)
    save('overgrowth.png', np.concatenate(out, 1))


# ---------------------------------------------------------------------------
N_DRAW = 45   # 90 frames on twos


def _tt_draw(k):
    pose = R.pose_stand()
    pose.root_rot = (-k * 360.0 / N_DRAW, 0, 0)
    cam = R.Camera(scale=525, target=(0, 0.0, 0), center=(960, 860), size=(1920, 1080), pitch=3)
    fr = R.render(pose, cam, R.light_studio(), drawing_index=k, receivers=[(-3, -1, -3, 3, 0.0, 3)])
    bg = np.ones((1080, 1920, 3), np.float32) * PAPER
    bg = bg * (1 - fr.shadow[..., None] * 0.16)
    img = to8(fr.over(bg))
    path = os.path.join(TMP, f'd{k:03d}.png')
    Image.fromarray(img).save(path)
    return k, fr.timings['total']


def turntable():
    os.makedirs(TMP, exist_ok=True)
    t0 = time.time()
    with Pool(5) as pool:
        res = pool.map(_tt_draw, range(N_DRAW))
    log('turntable drawings', N_DRAW, 'in', round(time.time() - t0, 1), 's (5 procs), mean render',
        round(float(np.mean([r[1] for r in res])), 3), 's')
    # hold each drawing two frames
    for f in range(N_DRAW * 2):
        src = os.path.join(TMP, f'd{f // 2:03d}.png')
        dst = os.path.join(TMP, f'f{f:03d}.png')
        if os.path.exists(dst):
            os.remove(dst)
        os.link(src, dst)
    mp4 = os.path.join(OUT, 'turntable.mp4')
    cmd = ['ffmpeg', '-loglevel', 'error', '-y', '-framerate', '30', '-i', os.path.join(TMP, 'f%03d.png'),
           '-c:v', 'libx264', '-tune', 'animation', '-crf', '12', '-pix_fmt', 'yuv420p', mp4]
    subprocess.run(cmd, check=True)
    log('wrote', mp4)
    # sheet: 12 evenly spaced frames, cropped
    tiles = []
    for i in range(12):
        f = int(round(i * (N_DRAW * 2) / 12.0))
        im = np.asarray(Image.open(os.path.join(TMP, f'f{f:03d}.png')))
        crop = im[180:900, 960 - 300:960 + 300]
        crop = label(crop, f'frame {f}', (14, 10), 22)
        tiles.append(crop)
    rows = [np.concatenate(tiles[r * 6:(r + 1) * 6], 1) for r in range(2)]
    save('turntable_sheet.png', np.concatenate(rows, 0))
    shutil.rmtree(TMP, ignore_errors=True)


def bird():
    try:
        from lib import bird as B
    except Exception as e:  # pragma: no cover
        log('bird skipped:', e)
        return
    B.sheet(os.path.join(OUT, 'bird.png'))
    log('wrote', os.path.join(OUT, 'bird.png'))


# ---------------------------------------------------------------------------
def determinism_and_timing():
    pose = R.pose_sit_step()
    pose.root_rot = (-30, 0, 0)
    cam = R.Camera(scale=525, target=(0, 0.0, 0), center=(960, 900), size=(1920, 1080), pitch=6)
    args = dict(face=R.Face('happy'), props=[R.Prop(**R.PHONE_HOLD)], overgrowth=0.8, nest=0.7,
                drawing_index=5, receivers=[(-2, -1, -2, 2, 0.3, 0.16)])
    a = R.render(pose, cam, R.light_spring(), **args)
    b = R.render(pose, cam, R.light_spring(), **args)
    same = all(np.array_equal(getattr(a, k), getattr(b, k)) for k in ('rgba', 'line', 'emissive', 'depth'))
    same = same and np.array_equal(a.shadow, b.shadow)
    c = R.render(pose, cam, R.light_spring(), **dict(args, drawing_index=6))
    diff = float(np.abs(c.rgba - a.rgba).max())
    log('determinism: identical =', same, '| other drawing_index max diff =', round(diff, 3))
    assert same, 'render is not deterministic'
    # timing: standing robot ~600 px tall on 1920x1080, ss=2, one core
    pose = R.pose_stand()
    pose.root_rot = (-35, 0, 0)
    cam = R.Camera(scale=525, target=(0, 0.0, 0), center=(960, 900), size=(1920, 1080), pitch=4)
    ts = []
    for i in range(3):
        t = time.perf_counter()
        fr = R.render(pose, cam, R.light_studio(), drawing_index=i)
        ts.append(time.perf_counter() - t)
    h = fr.anchors['antenna_tip'][1]
    log('timing (1920x1080, ss=2, 1 thread, robot', int(round(900 - h)), 'px tall incl. antenna):',
        [round(x, 3) for x in ts], 's; breakdown', {k: round(v, 3) for k, v in fr.timings.items()})
    t = time.perf_counter()
    fr = R.render(R.pose_sit_step(), cam, R.light_spring(), overgrowth=1.0, nest=1.0, drawing_index=1,
                  receivers=[(-2, -1, -2, 2, 0.3, 0.16)])
    log('timing sit_step + overgrowth 1.0 + receivers:', round(time.perf_counter() - t, 3), 's')


def scarf_closeup():
    tiles = []
    for k, (yaw, pitch, nm) in enumerate(((0, 4, 'front'), (-38, 6, '3/4 front'), (-90, 3, 'side'),
                                         (-150, 8, '3/4 back'))):
        pose = R.pose_stand()
        pose.root_rot = (pose.root_rot[0] + yaw, pose.root_rot[1], pose.root_rot[2])
        cam = R.Camera(scale=1250, target=(0.03, 0.50, 0.0), center=(330, 330), size=(660, 700), pitch=pitch)
        fr = R.render(pose, cam, R.light_studio(), drawing_index=k)
        bg = np.ones((700, 660, 3), np.float32) * PAPER
        tiles.append(label(to8(fr.over(bg)), 'scarf ' + nm, (16, 12), 26))
    save('scarf_closeup.png', np.concatenate(tiles, 1))


def motion_keys():
    W1, H1 = 330, 470
    sc = 300.0
    tiles = []

    def tile(pose, nm, k, props=(), face=None, cam_kw=None, step=False):
        kw = dict(scale=sc, target=(0, 0.0, 0), center=(W1 / 2, 430), size=(W1, H1), pitch=6)
        if cam_kw:
            kw.update(cam_kw)
        cam = R.Camera(**kw)
        if step:
            bg, rec = _step_bg(cam, W1, H1)
        else:
            bg = np.ones((H1, W1, 3), np.float32) * PAPER
            rec = [(-3, -1, -3, 3, 0.0, 3)]
        fr = R.render(pose, cam, R.light_studio(), face=face or R.Face(), props=list(props), drawing_index=k,
                      receivers=rec)
        bg = bg * (1 - fr.shadow[..., None] * 0.2)
        return label(to8(fr.over(bg)), nm, (10, 8), 17)

    keys = R.rise_keys()
    names = ['rise: sit', 'rise: anticipation', 'rise: push up', 'rise: overshoot', 'rise: settle']
    for i, ((t, pz), nm) in enumerate(zip(keys, names)):
        tiles.append(tile(pz, f'{nm} t={t:.2f}', i, step=True, cam_kw=dict(yaw=62, pitch=6),
                          face=R.Face('determined' if i >= 2 else 'neutral')))
    H = np.array([-0.05, 0.52, 0.38])
    for i, t in enumerate((0.0, 0.4, 1.0)):
        pz = R.open_sliding_door(t, H)
        tiles.append(tile(pz, f'open_sliding_door t={t:.1f}', 10 + i, face=R.Face('determined'),
                          cam_kw=dict(yaw=-35, pitch=8)))
    for i, t in enumerate((0.0, 0.45, 1.0)):
        pz, box = R.receive_box(t)
        tiles.append(tile(pz, f'receive_box t={t:.2f}', 20 + i, props=[box], cam_kw=dict(yaw=40, pitch=6),
                          face=R.Face('happy' if t > 0.9 else 'surprised')))
    tiles.append(tile(R.pose_lie_on_grass(), 'lie_on_grass', 30, face=R.Face('happy'),
                      cam_kw=dict(pitch=55, target=(0, 0.2, -0.15), center=(W1 / 2, 250))))
    for i, k in enumerate((0, 2, 4, 6)):
        pz = R.pose_run(k / 8.0)
        tiles.append(tile(pz, f'run drawing {k}/8 (back)', 40 + i, cam_kw=dict(yaw=160, pitch=10)))
    n = len(tiles)
    per = 8
    rows = []
    for r in range(0, n, per):
        row = tiles[r:r + per]
        while len(row) < per:
            row.append(np.full_like(tiles[0], 243))
        rows.append(np.concatenate(row, 1))
    save('motion_keys.png', np.concatenate(rows, 0))


JOBS = {'model': model_sheet, 'expr': expressions, 'poses': poses, 'light': lighting,
        'over': overgrowth, 'turn': turntable, 'bird': bird, 'scarf': scarf_closeup, 'motion': motion_keys,
        'check': determinism_and_timing}

if __name__ == '__main__':
    os.makedirs(OUT, exist_ok=True)
    sel = sys.argv[1:] or list(JOBS)
    for k in sel:
        t = time.time()
        JOBS[k]()
        log(f'[{k}] {time.time() - t:.1f}s')
    with open(os.path.join(OUT, 'robot_sheet_log.txt'), 'a') as f:
        f.write('\n'.join(LOG) + '\n')
