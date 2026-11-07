"""bg_window_cherry.py - the view through the small genkan window, v2: ONE cherry tree all year.

v1 (bg_genkan.paint_window_view) painted every season as crown_blobs/clump_layer masses on its own
branch: the spring read as pink cotton balls and S04's season dissolves morphed the branch.  v2
grows every season on the SAME skeleton (joints, spurs and umbel sites fixed by `seed`), so a
dissolve only changes what is on the wood:
  spring  full bloom - many small umbels of five-petal flowers (notched petals, foreshortened,
          lit rim from the upper left, cool shadow pinks underneath, a few #D98AA0 centres),
          biggest near the branch bases, two of them straddling the window bars; sky gaps between
          the umbels; loose petals in front
  summer  drooping leaf fans on the same spurs + the tree's canopy of leafy shoots behind the wood
          (alternate leaves, two-tone along the midrib), a little sun on the upper-left leaves, gaps
  autumn  ~40% of the SAME near leaves, turned orange / red / yellow; several gaps; 5 in the air
  winter  bare wood, winter buds on the spurs, thin lumpy snow on the upper edge of the thick wood
  night   the summer tree (S08's night follows S07's summer) as a silhouette on the night sky
Sky gradient, hill line, warm haze, bbox and alpha are each season's v1 values, so the room grade
is unchanged.  The tree is painted 4x supersampled (premultiplied) inside the window's pixel box
and area-downsampled onto the 1x sky.

    paint_window_season(cam, win_glass, season, canvas_wh=(2304, 1296), seed=1106) -> RGBA canvas layer
        (float32, straight alpha; same layout as bg_genkan.paint_window_view)
    paint_cherry_view(cam, win_glass, canvas_wh=(2304, 1296), seed=1106) -> the spring one (older name)

CLI:  .venv/bin/python tools/bg_window_cherry.py                    -> review/window_seasons_v2.png (writes no cache)
      .venv/bin/python tools/bg_window_cherry.py --promote-dry-run  -> which cache files a promotion would change
      .venv/bin/python tools/bg_window_cherry.py --promote          -> ONLY when told: edit bg_genkan.py + swap files
"""
from __future__ import annotations

import math
import os
import sys

import numpy as np
import cv2

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
from lib import core, paint  # noqa: E402

F32 = np.float32
C = core.hex_rgb
SS = 4                                   # supersampling of the tree layer
SEASONS = ("spring", "summer", "autumn", "winter", "night")
# v1 values per season: (sky top, sky bottom), hill, haze, wood
STYLE = {
    "spring": (("#BFDDF0", "#EAF2F0"), "#9FB3B8", "#E9D9BC", "#4E3A3E"),
    "summer": (("#8FA3B0", "#C6D0D4"), "#9FB3B8", "#E9D9BC", "#3E3A34"),
    "autumn": (("#A9C3D6", "#EDE6D6"), "#9FB3B8", "#E9D9BC", "#4A3830"),
    "winter": (("#C9D6E4", "#EEF2F6"), "#9FB3B8", "#E9D9BC", "#5A5660"),
    "night": (("#28305A", "#3C4876"), "#20243A", "#6A5A50", "#111226"),
}
LIGHT_FROM = np.array([-1.0, -1.0], F32) / math.sqrt(2.0)    # image coords: light from the upper left

# ---- the skeleton (every season), in window coords (s, t): s 0..1 = left..right glass edge,
# t 0..1 = top..bottom (bilinear in the projected glass quad).  Bars: s .533-.579, t .46-.538.
MAIN = [(-0.10, 0.215), (0.03, 0.26), (0.12, 0.215), (0.22, 0.29), (0.31, 0.245), (0.41, 0.32),
        (0.50, 0.28), (0.60, 0.34), (0.69, 0.305), (0.78, 0.365), (0.86, 0.335), (0.925, 0.36)]
MAIN_W = (4.4, 1.0)                       # 1x px at the entry .. tip
SPRAYS = [  # (joint of MAIN it grows from, points)
    (3, [(0.265, 0.39), (0.295, 0.50), (0.335, 0.60), (0.36, 0.69), (0.385, 0.755)]),   # s0 droop, lower-left pane
    (4, [(0.355, 0.155), (0.415, 0.105), (0.465, 0.075)]),                            # s1 climbs, upper-left pane
    (7, [(0.645, 0.225), (0.70, 0.165), (0.755, 0.13)]),                              # s2 climbs, upper-right pane
    (1, [(0.04, 0.15), (0.012, 0.075), (-0.035, 0.02)]),                              # s3 leaves past the left stile
]
BARE_TWIGS = [  # (branch, arclength fraction, angle offset deg, length 1x px)  bare twig + bud
    ("main", 0.16, -58, 8.0), ("main", 0.47, 62, 7.0), ("main", 0.83, -50, 6.5), ("s0", 0.55, 48, 6.0),
]
SITE_SPACING = (8.0, 7.0)                 # 1x px between umbel sites along (main, sprays)
SITE_R = ((15.0, 8.5), (11.5, 7.0))       # umbel radius, 1x px, at the base .. tip of (main, sprays)
BAR_SITES = [("main", (0.556, 0.314), "up", 12.5), ("s0", (0.296, 0.50), "right", 11.0)]   # straddle the bars

# ---- spring
WHITE, PINK, DEEP = C("#FBEFF1"), C("#F2B8C6"), C("#D98AA0")
LIT, SHADE, SHADE_BACK = C("#FFF8F4"), C("#DDB1C8"), C("#C59FBD")
STALK, BUD = C("#76505B"), C("#D98AA0")
FL_R = ((3.5, 4.6), (3.1, 4.1), (3.0, 3.8))   # flower radius range on (main, sprays, tips)
FL_FILL = 0.74                            # flowers per umbel = R^2 / (r^2 * FL_FILL)
LOOSE_PETALS = [(0.13, 0.63), (0.235, 0.86), (0.47, 0.62), (0.665, 0.64), (0.885, 0.52), (0.93, 0.83),
                (0.075, 0.09), (0.73, 0.86), (0.60, 0.74), (0.20, 0.42)]

# ---- summer / autumn / night: one leaf set
LEAF_W = 0.50                             # width / length
CANOPY_SHOOTS = 420                       # leafy shoots of the canopy behind the wood
CANOPY_GAP = 0.30                         # noise level below which the canopy leaves a sky gap
AUTUMN_KEEP = 0.42                        # share of the near leaves still on the tree in autumn
AUTUMN_COLS = [C("#7A3E2A"), C("#B0413A"), C("#C46A3A"), C("#E0A050"), C("#F0C27A")]
LOOSE_LEAVES = [(0.17, 0.67), (0.50, 0.71), (0.71, 0.60), (0.87, 0.79), (0.34, 0.87)]


# ------------------------------------------------------------------ shapes (unit size)

def _petal_unit(n=18):
    """One cherry petal from the flower centre along +x: obovate, notched tip (x 0.12 .. 1.0)."""
    pts = []
    for a in np.linspace(-math.pi, math.pi, n, endpoint=False):
        if abs(a) < 0.30:
            continue
        pts.append((0.56 + 0.44 * math.cos(a), 0.33 * math.sin(a)))
    k = [j for j, p in enumerate(pts) if p[1] > 0][0]          # first point after the notch (a > 0)
    pts.insert(k, (0.89, 0.0))
    return np.array(pts, F32)


def _leaf_unit(n=12):
    """Cherry leaf from the base (0,0) to the tip (1,0): ovate, acuminate.  -> (outline, upper half)."""
    xs = np.linspace(0.0, 1.0, n)
    hw = 0.5 * LEAF_W * np.sin(np.pi * xs ** 0.75) ** 0.9
    upper = np.stack([xs, -hw], 1).astype(F32)                 # closes along the midrib
    lower = np.stack([xs[::-1], hw[::-1]], 1).astype(F32)
    return np.vstack([upper, lower[1:-1]]), upper


PETAL = _petal_unit()
LEAF, LEAF_UP = _leaf_unit()
CIRCLE = np.stack([np.cos(np.linspace(0, 2 * math.pi, 14, endpoint=False)),
                   np.sin(np.linspace(0, 2 * math.pi, 14, endpoint=False))], 1).astype(F32)


def _rot(a):
    c, s = math.cos(a), math.sin(a)
    return np.array([[c, -s], [s, c]], F32)


def _squash(axis, s):
    u = np.array([math.cos(axis), math.sin(axis)], F32)
    return np.eye(2, dtype=F32) + (s - 1.0) * np.outer(u, u)


def _mix(a, b, t):
    return a + (b - a) * float(np.clip(t, 0.0, 1.0))


# ------------------------------------------------------------------ painting surface

class _Surface:
    """Premultiplied RGB + coverage at SS x the window box; all coordinates in SS px."""

    def __init__(self, h, w):
        self.h, self.w = h, w
        self.rgb = np.zeros((h, w, 3), F32)
        self.a = np.zeros((h, w), F32)

    def masks(self, poly_sets, pad=3):
        """AA masks of several polygon sets in one shared box -> (box, [mask...]); box None if off the surface."""
        allp = np.vstack([np.vstack(ps) for ps in poly_sets])
        x0 = max(int(math.floor(allp[:, 0].min())) - pad, 0)
        y0 = max(int(math.floor(allp[:, 1].min())) - pad, 0)
        x1 = min(int(math.ceil(allp[:, 0].max())) + pad + 1, self.w)
        y1 = min(int(math.ceil(allp[:, 1].max())) + pad + 1, self.h)
        if x1 <= x0 or y1 <= y0:
            return None, [None] * len(poly_sets)
        off = np.array([x0, y0], F32)
        out = []
        for ps in poly_sets:
            m = np.zeros((y1 - y0, x1 - x0), np.uint8)
            for p in ps:
                cv2.fillPoly(m, [np.round((np.asarray(p, F32) - off) * 16).astype(np.int32)], 255,
                             lineType=cv2.LINE_AA, shift=4)
            out.append(m.astype(F32) / 255.0)
        return (y0, y1, x0, x1), out

    def over(self, box, m, col, alpha=1.0):
        if box is None:
            return
        y0, y1, x0, x1 = box
        a = np.clip(m * alpha, 0.0, 1.0)
        self.rgb[y0:y1, x0:x1] = self.rgb[y0:y1, x0:x1] * (1.0 - a[..., None]) + a[..., None] * col
        self.a[y0:y1, x0:x1] = self.a[y0:y1, x0:x1] * (1.0 - a) + a

    def atop(self, box, m, col, alpha=1.0):
        """Paint only onto what is already there (coverage unchanged): contact shadows."""
        y0, y1, x0, x1 = box
        a = np.clip(m * alpha, 0.0, 1.0)
        A = self.a[y0:y1, x0:x1]
        self.rgb[y0:y1, x0:x1] = self.rgb[y0:y1, x0:x1] * (1.0 - a[..., None]) + (a * A)[..., None] * col

    def fill(self, polys, col, alpha=1.0, pad=2):
        box, (m,) = self.masks([polys], pad=pad)
        self.over(box, m, col, alpha)

    def line(self, pts, width, col, alpha=1.0):
        pts = np.asarray(pts, F32)
        x0 = max(int(pts[:, 0].min() - width - 3), 0); x1 = min(int(pts[:, 0].max() + width + 4), self.w)
        y0 = max(int(pts[:, 1].min() - width - 3), 0); y1 = min(int(pts[:, 1].max() + width + 4), self.h)
        if x1 <= x0 or y1 <= y0:
            return
        m = np.zeros((y1 - y0, x1 - x0), np.uint8)
        p = np.round((pts - (x0, y0)) * 16).astype(np.int32)
        cv2.polylines(m, [p], False, 255, max(1, int(round(width))), lineType=cv2.LINE_AA, shift=4)
        self.over((y0, y1, x0, x1), m.astype(F32) / 255.0, col, alpha)


# ------------------------------------------------------------------ the skeleton

class _Branch:
    def __init__(self, name, pts, w0, w1):
        self.name = name
        self.p = np.asarray(pts, F32)
        seg = np.linalg.norm(np.diff(self.p, axis=0), axis=1)
        self.s = np.concatenate([[0.0], np.cumsum(seg)])
        self.L = float(self.s[-1])
        u = self.s / max(self.L, 1e-6)
        self.w = (w0 + (w1 - w0) * u ** 0.85).astype(F32)            # SS px

    def at(self, frac):
        d = frac * self.L
        i = int(np.clip(np.searchsorted(self.s, d) - 1, 0, len(self.p) - 2))
        t = (d - self.s[i]) / max(self.s[i + 1] - self.s[i], 1e-6)
        p = self.p[i] + (self.p[i + 1] - self.p[i]) * t
        tan = self.p[i + 1] - self.p[i]
        tan = tan / (np.linalg.norm(tan) + 1e-6)
        return p, tan, float(self.w[i] + (self.w[i + 1] - self.w[i]) * t)

    def closest(self, P):
        fr = np.linspace(0.0, 1.0, 400)
        d = [float(np.linalg.norm(self.at(f)[0] - P)) for f in fr]
        return float(fr[int(np.argmin(d))])

    def polys(self, knuckle=1.18):
        out = []
        for i in range(len(self.p) - 1):
            a, b = self.p[i], self.p[i + 1]
            d = (b - a) / (np.linalg.norm(b - a) + 1e-6)
            n = np.array([-d[1], d[0]], F32)
            out.append(np.array([a + n * self.w[i] / 2, b + n * self.w[i + 1] / 2,
                                 b - n * self.w[i + 1] / 2, a - n * self.w[i] / 2], F32))
        for i in range(1, len(self.p) - 1):                            # joints: small knuckles
            out.append(self.p[i] + CIRCLE * (0.5 * self.w[i] * knuckle))
        out.append(self.p[-1] + CIRCLE * (0.5 * self.w[-1]))
        return out

    def rim_polys(self, side, frac=0.30, min_w=7.0):
        """Strips along the lit (side=+1) or shadow (side=-1) edge of the thick segments."""
        out = []
        for i in range(len(self.p) - 1):
            if self.w[i] < min_w:
                continue
            a, b = self.p[i], self.p[i + 1]
            d = (b - a) / (np.linalg.norm(b - a) + 1e-6)
            n = np.array([-d[1], d[0]], F32)
            if float(n @ LIGHT_FROM) < 0:
                n = -n
            n = n * side
            wa, wb = self.w[i], self.w[i + 1]
            out.append(np.array([a + n * wa / 2, b + n * wb / 2, b + n * wb * (0.5 - frac), a + n * wa * (0.5 - frac)], F32))
        return out


def _skeleton(cam, win_glass, seed):
    """Branches, umbel sites (with their spurs), bare twigs and bud points: identical every season."""
    q, _ = cam.project(win_glass)                       # BL, BR, TR, TL
    x0, y0 = np.floor(q.min(0)).astype(int) - 12
    x1, y1 = np.ceil(q.max(0)).astype(int) + 12
    w, h = int(x1 - x0), int(y1 - y0)
    BL, BR, TR, TL = [np.asarray(v, F32) for v in q]

    def st(s, t):
        top = TL + (TR - TL) * s
        bot = BL + (BR - BL) * s
        return ((top + (bot - top) * t - (x0, y0)) * SS).astype(F32)

    rng = np.random.default_rng([seed, 0])
    main = _Branch("main", [st(*p) for p in MAIN], MAIN_W[0] * SS, MAIN_W[1] * SS)
    branches = [main]
    for i, (j, pts) in enumerate(SPRAYS):
        wj = main.at(main.s[j] / main.L)[2]
        branches.append(_Branch("s%d" % i, [main.p[j]] + [st(*p) for p in pts], 0.62 * wj, 0.85 * SS))
    byname = {b.name: b for b in branches}
    sites, twigs, buds = [], [], []

    def add_site(b, frac, out, R, kind):
        p, tan, wl = b.at(frac)
        n = np.array([-tan[1], tan[0]], F32)
        spur = p + out * R * 0.22
        sites.append(dict(p=p, tan=tan, n=n, out=out, R=R, spur=spur, branch=b.name, frac=frac, kind=kind))
        twigs.append(np.array([p, spur], F32))

    for b in branches:
        is_main = b.name == "main"
        spacing = SITE_SPACING[0 if is_main else 1] * SS
        r0, r1 = SITE_R[0 if is_main else 1]
        d = (0.16 if is_main else 0.10) * b.L
        side = 1.0 if b.name != "s0" else -1.0
        while d < b.L - 3.0 * SS:
            frac = d / b.L
            p, tan, wl = b.at(frac)
            n = np.array([-tan[1], tan[0]], F32)
            side = -side if rng.uniform() < 0.82 else side
            out = np.array(_rot(side * rng.uniform(0.55, 1.15)) @ tan, F32)   # leaning forward along the wood
            if float(n @ out) * side < 0:
                out = out - 2 * (n @ out) * n
            add_site(b, frac, out, (r0 + (r1 - r0) * frac) * rng.uniform(0.8, 1.15) * SS, "umbel")
            d += spacing * rng.uniform(0.85, 1.2)
        tp, ttan, _ = b.at(1.0)                                        # terminal umbel + bud
        add_site(b, 1.0, ttan, 6.5 * SS, "tip")
        buds.append((tp + ttan * 2.2 * SS + np.array([-ttan[1], ttan[0]], F32) * 1.6 * SS, ttan, 1.5 * SS))
    for bname, (s, t), toward, R in BAR_SITES:
        b = byname[bname]
        fr = b.closest(st(s, t))
        p, tan, wl = b.at(fr)
        n = np.array([-tan[1], tan[0]], F32)
        want = np.array([0.0, -1.0] if toward == "up" else [1.0, 0.0], F32)
        add_site(b, fr, n if float(n @ want) >= 0 else -n, R * SS, "bar")
    for bname, frac, ang, ln in BARE_TWIGS:
        b = byname[bname]
        p, tan, wl = b.at(frac)
        dirv = np.array(_rot(math.radians(ang)) @ tan, F32)
        mid = p + dirv * ln * SS * 0.55 + np.array([-dirv[1], dirv[0]], F32) * 0.8 * SS
        end = p + dirv * ln * SS
        twigs.append(np.array([p, mid, end], F32))
        buds.append((end + dirv * 1.2 * SS, dirv, 1.35 * SS))
    return dict(q=q, box=(int(x0), int(y0), w, h), st=st, branches=branches, sites=sites, twigs=twigs, buds=buds)


def _draw_wood(surf, sk, wood, night=False):
    wood = C(wood)
    lit = wood + (C("#3C4876") - wood) * 0.25 if night else wood + (C("#FFF3E0") - wood) * 0.18
    dark = wood * (0.80 if night else 0.72)
    for t_ in sk["twigs"]:
        surf.line(t_, 0.95 * SS, wood, 1.0)
    for b in sk["branches"]:
        surf.fill(b.polys(), wood, pad=3)
        rl = b.rim_polys(+1)
        if rl:
            surf.fill(rl, lit, 0.75)
        rd = b.rim_polys(-1)
        if rd:
            surf.fill(rd, dark, 0.7)


# ------------------------------------------------------------------ spring

def _flower(surf, c, r, rot, squash, axis, col, k, deep, back):
    """One five-petal flower at c (SS px), radius r (SS px)."""
    M = _squash(axis, squash)
    petals = [c + (PETAL * r) @ (M @ _rot(rot + j * 2 * math.pi / 5)).T for j in range(5)]
    d = 0.22 * r
    sh_lr = [p + (-LIGHT_FROM) * d for p in petals]                  # copies toward the lower right
    sh_ul = [p + LIGHT_FROM * d for p in petals]                     # .. and the upper left
    drop = [p + (-LIGHT_FROM) * (0.30 * r) for p in petals]
    box, (m, m_lr, m_ul, m_drop) = surf.masks([petals, sh_lr, sh_ul, drop], pad=int(d + 0.3 * r) + 3)
    if box is None:
        return
    md = cv2.GaussianBlur(m_drop, (0, 0), max(0.6, 0.18 * r)) * (1.0 - m)
    surf.atop(box, md, SHADE_BACK * 0.92, 0.42 if not back else 0.30)  # contact shadow on what is below
    surf.over(box, m, col)
    surf.over(box, np.clip(m - m_lr, 0, 1), col + (LIT - col) * 0.85, (0.95 if not back else 0.35) * k)
    surf.over(box, np.clip(m - m_ul, 0, 1), col + (SHADE_BACK - col) * 0.65, 0.42 if not back else 0.5)
    cen = [c + (CIRCLE * (r * (0.24 if deep else 0.17))) @ M.T]
    b2, (mc,) = surf.masks([cen], pad=2)
    if b2 is not None:
        if deep:
            surf.over(b2, mc, DEEP + (SHADE_BACK - DEEP) * (0.35 * (1.0 - k)), 0.92)
        else:
            surf.over(b2, mc, col + (PINK - col) * 0.7, 0.55)


def _bud(surf, p, tan, r, col, lit, k=0.8):
    ang = math.atan2(tan[1], tan[0])
    ell = p + (CIRCLE * np.array([1.0, 0.72], F32) * r) @ _rot(ang).T
    box, (m, m_lr) = surf.masks([[ell], [ell + (-LIGHT_FROM) * 0.3 * r]], pad=int(r) + 2)
    if box is None:
        return
    surf.over(box, m, col)
    surf.over(box, np.clip(m - m_lr, 0, 1), lit, 0.8 * k)


def _umbel(rng, site, R, n, r_rng):
    """Flower placements of one umbel around the site (SS px).  Flowers close to the wood go
    behind it more often, so the branch stays readable through a full bloom."""
    c = site["p"] + site["out"] * R * 0.62
    pos = []
    for _ in range(80):
        if len(pos) >= n:
            break
        a = rng.uniform(0, 2 * math.pi)
        rr = R * math.sqrt(rng.uniform(0.0, 1.0)) * 0.82
        p = c + np.array([math.cos(a) * rr, math.sin(a) * rr * 0.86], F32)
        r = rng.uniform(*r_rng)
        if all(np.linalg.norm(p - q) > 1.02 * (r + rq) * 0.62 for q, rq in pos):
            pos.append((p, r))
    fl = []
    for p, r in pos:
        off = (p - c) / max(R, 1e-6)
        rad = float(np.linalg.norm(off))
        k = float(np.clip(0.60 + 0.58 * (off @ LIGHT_FROM) + 0.20 * (rng.uniform() - 0.5), 0.05, 1.0))
        squash = float(np.clip(1.0 - 0.55 * rad + rng.normal(0, 0.08), 0.5, 1.0))
        axis = math.atan2(off[1], off[0]) if rad > 0.05 else rng.uniform(0, math.pi)
        near_wood = abs(float((p - site["p"]) @ site["n"])) < 0.9 * r
        fl.append(dict(c=p, r=r, k=k, squash=squash, axis=axis, rot=rng.uniform(0, 2 * math.pi),
                       tone=rng.uniform(0, 1) ** 0.7, deep=rng.uniform() < 0.36,
                       back=rng.uniform() < (0.68 if near_wood else 0.22)))
    return fl


def _paint_spring(surf, sk, seed, style):
    umbels, stalks = [], []
    for i, site in enumerate(sk["sites"]):
        rs = np.random.default_rng([seed, 1, i])
        kind = 2 if site["kind"] == "tip" else (0 if site["branch"] == "main" else 1)
        fr0, fr1 = FL_R[kind]
        rm = 0.5 * (fr0 + fr1) * SS
        n = 3 if site["kind"] == "tip" else int(np.clip(round(site["R"] ** 2 / (rm * rm * FL_FILL)), 3, 13))
        fl = _umbel(rs, site, site["R"], n, (fr0 * SS, fr1 * SS))
        for f in fl:
            stalks.append(np.array([site["spur"], f["c"] + (site["spur"] - f["c"]) * 0.35], F32))
        umbels.append(fl)

    def draw(back):
        for fl in umbels:
            for f in sorted(fl, key=lambda f: f["k"]):
                if f["back"] != back:
                    continue
                k = f["k"] * (0.45 if back else 1.0)
                base = PINK + (WHITE - PINK) * (0.45 * f["tone"] + 0.55 * k)     # lit side whiter, shade pinker
                sh = SHADE_BACK if back else SHADE
                col = sh + (base - sh) * (0.42 + 0.58 * k)
                _flower(surf, f["c"], f["r"] * (0.88 if back else 1.0), f["rot"], f["squash"], f["axis"],
                        col, k, f["deep"], back)

    for s_ in stalks:
        surf.line(s_, 1.4, STALK, 0.85)
    draw(back=True)
    _draw_wood(surf, sk, style[3])
    draw(back=False)
    for p, tan, r in sk["buds"]:
        _bud(surf, p, tan, r, BUD + (PINK - BUD) * 0.25, BUD + (LIT - BUD) * 0.55)
    rp = np.random.default_rng([seed, 9])
    for (s, t) in LOOSE_PETALS:                                        # loose petals, in front
        c = sk["st"](s, t)
        r = rp.uniform(3.4, 4.2) * SS
        M = _squash(rp.uniform(0, math.pi), rp.uniform(0.45, 1.0))
        pet = c + (PETAL * r - (0.56 * r, 0.0)) @ (M @ _rot(rp.uniform(0, 2 * math.pi))).T
        box, (m, m_lr, m_ul) = surf.masks([[pet], [pet + (-LIGHT_FROM) * 0.25 * r], [pet + LIGHT_FROM * 0.25 * r]],
                                          pad=int(0.4 * r) + 2)
        if box is None:
            continue
        col = WHITE + (PINK - WHITE) * rp.uniform(0.05, 0.4)
        surf.over(box, m, col)
        surf.over(box, np.clip(m - m_lr, 0, 1), col + (LIT - col) * 0.9, 0.9)
        surf.over(box, np.clip(m - m_ul, 0, 1), col + (SHADE - col) * 0.7, 0.5)


# ------------------------------------------------------------------ summer / autumn / night leaves

def _leaf(surf, base, ang, L, squash, col_lit, col_shd, alpha=1.0):
    """One leaf from `base` along `ang` (SS px): outline in the shadow tone, the half that faces the
    light in the lit tone (two-tone along the midrib)."""
    Rm = _rot(ang)
    S = np.array([L, L * squash], F32)
    full = base + (LEAF * S) @ Rm.T
    up = base + (LEAF_UP * S) @ Rm.T
    lo_lit = float((Rm @ np.array([0.0, 1.0], F32)) @ LIGHT_FROM) > 0     # the lower half faces the light
    half = up if not lo_lit else base + ((LEAF_UP * np.array([1.0, -1.0], F32)) * S) @ Rm.T
    box, (mf, mh) = surf.masks([[full], [half]], pad=2)
    if box is None:
        return
    surf.over(box, mf, col_shd, alpha)
    surf.over(box, mh, col_lit, alpha)


def _leaf_rec(base, dv, L, squash, k, layer, wh, rng):
    ctr = base + dv * L * 0.5
    return dict(base=np.asarray(base, F32), ang=math.atan2(dv[1], dv[0]), L=L, squash=squash, k=k, layer=layer,
                u=ctr / wh, keep=rng.uniform(), col=rng.uniform())


def _shoot(rng, start, d, length, leaf_l, layer, wh, leaves, stems, k_of):
    """A leafy shoot: a short curling stem with alternate drooping leaves and a terminal leaf."""
    step = 3.2 * SS
    nstep = max(2, int(length / step))
    curl = rng.uniform(-0.14, 0.14)
    d = np.asarray(d, F32)
    pts = [np.asarray(start, F32)]
    side = 1.0 if rng.uniform() < 0.5 else -1.0
    for i in range(nstep):
        d = np.array(_rot(curl) @ d, F32) + np.array([0.0, 0.06], F32)
        d /= np.linalg.norm(d) + 1e-6
        p = pts[-1] + d * step
        pts.append(p)
        side = -side
        la = math.atan2(d[1], d[0]) + side * rng.uniform(0.55, 1.0)
        dv = np.array([math.cos(la), math.sin(la)], F32) + np.array([0.0, 0.25], F32)
        dv /= np.linalg.norm(dv) + 1e-6
        L = rng.uniform(*leaf_l) * SS * (0.75 + 0.35 * math.sin(math.pi * (i + 1) / (nstep + 1)))
        leaves.append(_leaf_rec(p, dv, L, rng.uniform(0.6, 1.0), k_of(p, dv, rng), layer, wh, rng))
    leaves.append(_leaf_rec(pts[-1], d, rng.uniform(*leaf_l) * SS * 0.9, rng.uniform(0.6, 1.0),
                            k_of(pts[-1], d, rng), layer, wh, rng))
    stems.append((np.array(pts, F32), layer))


def _leaf_set(sk, seed):
    """The summer tree's leaves (autumn keeps a share of the near ones, the night draws them dark).
    layer 0 = canopy of leafy shoots behind the wood, 1 = near leaves behind the wood, 2 = in front.
    -> (leaves, stems)"""
    leaves, stems = [], []
    bx, by, w, h = sk["box"]
    wh = np.array([w * SS, h * SS], F32)
    down = np.array([0.0, 1.0], F32)
    for i, site in enumerate(sk["sites"]):                             # near: a drooping fan on every spur
        rl = np.random.default_rng([seed, 2, i])
        sz = site["R"] / (12.0 * SS)
        hub = site["spur"] + site["out"] * site["R"] * 0.45

        def k_near(p, dv, r_, hub=hub, R=site["R"]):
            off = (p + dv * 3.0 * SS - hub) / R
            return float(np.clip(0.58 + 0.55 * (off @ LIGHT_FROM) + 0.2 * (r_.uniform() - 0.5), 0.05, 1.0))

        fan = site["out"] + down * 0.6
        a0 = math.atan2(fan[1], fan[0])
        nl = int(np.clip(round(2.5 + 3.0 * sz), 3, 6))
        for j in range(nl):
            a = a0 + (j - 0.5 * (nl - 1)) * rl.uniform(0.38, 0.55) + rl.uniform(-0.15, 0.15)
            dv = np.array([math.cos(a), math.sin(a)], F32)
            L = rl.uniform(8.0, 11.5) * SS * sz ** 0.3
            base = site["spur"] + rl.normal(0, 0.5, 2).astype(F32) * SS
            near_wood = abs(float((base + dv * L * 0.5 - site["p"]) @ site["n"])) < 0.6 * L
            layer = 1 if rl.uniform() < (0.6 if near_wood else 0.25) else 2
            leaves.append(_leaf_rec(base, dv, L, rl.uniform(0.6, 1.0), k_near(base, dv, rl), layer, wh, rl))
        if sz > 0.75 and rl.uniform() < 0.7:
            d0 = site["out"] + down * 0.9
            _shoot(rl, site["spur"], d0 / (np.linalg.norm(d0) + 1e-6), rl.uniform(9.0, 15.0) * SS, (7.0, 10.0),
                   2 if rl.uniform() < 0.6 else 1, wh, leaves, stems, k_near)
    rc = np.random.default_rng([seed, 3])                              # canopy of the same tree behind
    nz = paint.noise((h, w), 38.0, ("wcanopy", seed), 3)
    nz = (nz - nz.min()) / (nz.max() - nz.min() + 1e-6)

    def k_canopy(p, dv, r_):
        u, v = p / wh
        return float(np.clip(0.45 + 0.6 * ((0.5 - u) * 0.7 + (0.45 - v) * 0.7) + 0.3 * float(dv @ LIGHT_FROM)
                             + 0.2 * (r_.uniform() - 0.5), 0.05, 1.0))

    n = 0
    for _ in range(40000):
        if n >= CANOPY_SHOOTS:
            break
        s, t = rc.uniform(-0.08, 1.08), rc.uniform(-0.12, 0.92)
        c = sk["st"](s, t)
        xi, yi = int(np.clip(c[0] / SS, 0, w - 1)), int(np.clip(c[1] / SS, 0, h - 1))
        gaps = np.clip((nz[yi, xi] - CANOPY_GAP) / 0.22, 0.0, 1.0)      # noise holes = sky gaps
        fall = np.clip(1.1 - max(t - 0.55, 0.0) / 0.40, 0.0, 1.0)         # thinner toward the hill
        if rc.uniform() > gaps * fall:
            continue
        n += 1
        a = math.pi / 2 + rc.uniform(-2.0, 2.0)
        _shoot(rc, c, np.array([math.cos(a), math.sin(a)], F32), rc.uniform(10.0, 24.0) * SS, (7.0, 10.5),
               0, wh, leaves, stems, k_canopy)
    return leaves, stems


def _leaf_colours(lf, season, sky_top):
    k, (u, v) = lf["k"], lf["u"]
    if season == "night":
        if lf["layer"] == 0:
            return C("#1B1D34"), C("#14162A")
        if lf["layer"] == 1:
            return C("#21233D"), C("#17192E")
        return _mix(C("#24263F"), C("#30304C"), k), C("#1B1D33")
    if season == "autumn":
        base = AUTUMN_COLS[min(int(lf["col"] * len(AUTUMN_COLS)), len(AUTUMN_COLS) - 1)]
        lit = _mix(base, C("#F6D08A"), 0.35 * k)
        shd = _mix(base * 0.74, C("#5E3530"), 0.25)
        return lit, shd
    sun = float(np.clip(1.3 * (0.55 - u) + 1.1 * (0.5 - v), 0.0, 1.0)) * k      # summer: sun on the upper left
    if lf["layer"] == 0:
        lit = _mix(C("#3E6A45"), C("#6E9A55"), 0.8 * k)
        shd = _mix(C("#24412E"), C("#35583C"), 0.8 * k)
        lit = _mix(lit, C("#9DBE6A"), 0.45 * sun)
        return _mix(lit, C(sky_top), 0.10), _mix(shd, C(sky_top), 0.10)
    kk = k * (0.6 if lf["layer"] == 1 else 1.0)
    lit = _mix(_mix(C("#5E8F4A"), C("#A2C26C"), kk), C("#C3D67E"), 0.5 * sun)
    shd = _mix(C("#2F5A3A"), C("#4F7F45"), kk)
    return lit, shd


def _paint_leaves(surf, sk, seed, season, style):
    leaves, stems = _leaf_set(sk, seed)
    if season == "autumn":                                             # only part of the near leaves are left
        leaves = [lf for lf in leaves if lf["layer"] > 0 and lf["keep"] < AUTUMN_KEEP]
        stems = []
    stem_col = {"summer": (C("#3B4A31"), C("#3E3A34")), "night": (C("#14162A"), C("#111226"))}.get(season)

    def draw_layer(layer):
        if stem_col is not None:
            for pts, ly in stems:
                if ly == layer:
                    surf.line(pts, 0.75 * SS, stem_col[0 if layer == 0 else 1], 0.9)
        sel = [lf for lf in leaves if lf["layer"] == layer]
        for lf in (sorted(sel, key=lambda lf: lf["k"]) if layer == 2 else sel):
            lit, shd = _leaf_colours(lf, season, style[0][0])
            _leaf(surf, lf["base"], lf["ang"], lf["L"], lf["squash"], lit, shd)

    draw_layer(0)
    draw_layer(1)
    _draw_wood(surf, sk, style[3], night=season == "night")
    draw_layer(2)
    if season == "autumn":                                             # a few leaves in the air
        ra = np.random.default_rng([seed, 8])
        for (s, t) in LOOSE_LEAVES:
            c = sk["st"](s, t)
            L = ra.uniform(8.5, 10.5) * SS
            ang = ra.uniform(0, 2 * math.pi)
            base = c - np.array([math.cos(ang), math.sin(ang)], F32) * L * 0.5
            col = AUTUMN_COLS[int(ra.integers(1, len(AUTUMN_COLS)))]
            _leaf(surf, base, ang, L, ra.uniform(0.45, 0.95), _mix(col, C("#F6D08A"), 0.3), _mix(col * 0.74, C("#5E3530"), 0.25))
            surf.line(np.array([base, base - np.array([math.cos(ang), math.sin(ang)], F32) * 1.6 * SS], F32),
                      0.9 * SS, _mix(col * 0.6, C("#4A3830"), 0.5), 0.9)


# ------------------------------------------------------------------ winter

def _paint_winter(surf, sk, seed, style):
    _draw_wood(surf, sk, style[3])
    bud, bud_lit = C("#6B4C50"), C("#9A7A78")
    rs = np.random.default_rng([seed, 4])
    for site in sk["sites"]:                                           # stubby winter buds on most spurs
        if rs.uniform() < 0.65:
            _bud(surf, site["spur"] + site["out"] * 0.35 * SS, site["out"], 1.05 * SS, bud, bud_lit)
    for p, tan, r in sk["buds"]:
        _bud(surf, p, tan, r * 0.85, bud, bud_lit)
    snow_lo, snow_hi = C("#D3DBE8"), C("#FFFFFF")
    for b in sk["branches"]:                                           # thin snow on the upper edges
        for i in range(len(b.p) - 1):
            a, c = b.p[i], b.p[i + 1]
            wa, wc = float(b.w[i]), float(b.w[i + 1])
            seg = c - a
            ln = float(np.linalg.norm(seg))
            d = seg / (ln + 1e-6)
            if 0.5 * (wa + wc) < 1.5 * SS or abs(d[1]) > 0.8:
                continue
            n = np.array([-d[1], d[0]], F32)
            if n[1] > 0:
                n = -n                                                 # the upper side
            flat = 1.0 - abs(float(d[1])) / 0.8
            m = max(2, int(ln / (3.0 * SS)))
            th = (0.8 + rs.uniform(0.0, 0.9, m + 1)) * SS * (0.45 + 0.55 * flat) * (0.7 + 0.12 * (wa / SS))
            for j in range(m):
                t0, t1 = j / m, (j + 1) / m
                pa, pc = a + seg * t0, a + seg * t1
                w0, w1 = wa + (wc - wa) * t0, wa + (wc - wa) * t1
                poly = np.array([pa + n * (0.15 * w0), pc + n * (0.15 * w1), pc + n * (0.5 * w1 + th[j + 1]),
                                 pa + n * (0.5 * w0 + th[j])], F32)
                top = np.array([pa + n * (0.5 * w0 + 0.25 * th[j]), pc + n * (0.5 * w1 + 0.25 * th[j + 1]),
                                pc + n * (0.5 * w1 + th[j + 1]), pa + n * (0.5 * w0 + th[j])], F32)
                surf.fill([poly], snow_lo, pad=2)
                surf.fill([top], snow_hi, pad=2)
        for i in range(1, len(b.p) - 1):                               # caps on the knuckles
            if b.w[i] >= 1.6 * SS:
                surf.fill([b.p[i] + CIRCLE * np.array([0.55 * b.w[i], 0.32 * b.w[i]], F32) - np.array([0, 0.45 * b.w[i]], F32)],
                          snow_hi, pad=2)


# ------------------------------------------------------------------ the layer

def paint_window_season(cam, win_glass, season, canvas_wh=(2304, 1296), seed=1106):
    """RGBA canvas layer of the small window for spring|summer|autumn|winter|night (v2, one tree)."""
    if season not in STYLE:
        raise ValueError("season must be one of %s" % (SEASONS,))
    style = STYLE[season]
    CW, CH = canvas_wh
    sk = _skeleton(cam, win_glass, seed)
    q = sk["q"]
    x0, y0, w, h = sk["box"]
    x1, y1 = x0 + w, y0 + h
    # ---- sky + hill: exactly v1
    img = paint.vgrad((h, w), 0, h, C(style[0][0]), C(style[0][1]))
    hill = np.clip((np.linspace(0, 1, h)[:, None] - (0.78 + 0.05 * np.sin(np.linspace(0, 3, w)[None, :]))) * 30, 0, 1)
    img += (C(style[1]) - img) * (hill * 0.6)[..., None]
    # ---- the tree, SS x in the box
    surf = _Surface(h * SS, w * SS)
    if season == "spring":
        _paint_spring(surf, sk, seed, style)
    elif season == "winter":
        _paint_winter(surf, sk, seed, style)
    else:
        _paint_leaves(surf, sk, seed, season, style)
    rgb = cv2.resize(surf.rgb, (w, h), interpolation=cv2.INTER_AREA)
    a = cv2.resize(surf.a, (w, h), interpolation=cv2.INTER_AREA)
    img = img * (1.0 - a[..., None]) + rgb
    # ---- out: same as v1
    out = np.zeros((CH, CW, 4), F32)
    xa, ya = max(0, x0), max(0, y0)
    xb, yb = min(CW, x1), min(CH, y1)
    out[ya:yb, xa:xb, :3] = img[ya - y0:yb - y0, xa - x0:xb - x0]
    out[..., 3] = cv2.dilate(paint.poly_mask((CH, CW), [q]), np.ones((5, 5), np.uint8))
    out[..., :3] = out[..., :3] * 0.94 + C(style[2]) * 0.06
    return np.clip(out, 0.0, 1.0).astype(F32)


def paint_cherry_view(cam, win_glass, canvas_wh=(2304, 1296), seed=1106):
    return paint_window_season(cam, win_glass, "spring", canvas_wh, seed)


# ------------------------------------------------------------------ the doorway branch (door view 'day', S06c)
# The same kind of tree just outside the front door, seen against the low sun: the wood is a dark-ish
# silhouette with a warm rim, the flowers are translucent - their edges glow almost white with a warm
# halo, the centres a little deeper pink - with golden haze between the umbels and a few petals in
# the air.  Bigger and closer than the window tree.  Coordinates (u, v) in the OPEN part of the
# doorway: u 0..1 = left jamb .. door_right's edge, v = (y - opening top) / opening height.
DOOR = dict(
    main=[(1.10, -0.02), (0.93, 0.05), (0.79, 0.03), (0.64, 0.085), (0.50, 0.07), (0.37, 0.115),
          (0.23, 0.10), (0.10, 0.135)],
    main_w=(9.0, 1.8),
    sprays=[(3, [(0.57, 0.12), (0.50, 0.155), (0.44, 0.185)]),         # droops into the opening
            (5, [(0.30, 0.15), (0.23, 0.18), (0.17, 0.205)]),           # droops, left
            (1, [(0.965, 0.13), (0.99, 0.20)]),                         # behind door_right's edge
            (6, [(0.19, 0.05), (0.14, 0.02)]),                          # climbs to the lintel
            (2, [(0.73, 0.07), (0.67, 0.10)])],                         # short drooping spray, right
    bare_twigs=[("main", 0.30, 55, 12.0), ("s1", 0.5, -45, 9.0)],
    spacing=(13.0, 11.0), site_r=((32.0, 17.0), (24.0, 14.0)),
    fl_r=((6.0, 8.5), (5.5, 7.5), (5.0, 6.5)), fill=0.62, cap=18, tip_r=12.0,
    loose=[(0.10, 0.20), (0.42, 0.18), (0.70, 0.16), (0.86, 0.30), (0.33, 0.36), (0.60, 0.40),
           (0.15, 0.44), (0.78, 0.48), (0.48, 0.31)],
)
B_PETAL, B_PETAL_SHADE, B_GLOW, B_HALO = C("#F3BFCD"), C("#DE95AD"), C("#FFFDF8"), C("#FFEFC8")
B_CENTRE, B_DEEP, B_SEP = C("#D27F9A"), C("#D98AA0"), C("#D493A8")
# wood: dark enough to read as a silhouette when the door opens, light enough to melt into the glare
# with the flowers once the gold flood peaks (f40+), as the old branch did
B_WOOD, B_WOOD_RIM, B_STALK = C("#846862"), C("#FFE5BE"), C("#6E5056")


def _grow(st, spec, seed):
    """Skeleton (branches, umbel sites with spurs, bare twigs, buds) from a spec like DOOR."""
    rng = np.random.default_rng([seed, 0])
    main = _Branch("main", [st(*p) for p in spec["main"]], spec["main_w"][0] * SS, spec["main_w"][1] * SS)
    branches = [main]
    for i, (j, pts) in enumerate(spec["sprays"]):
        wj = main.at(main.s[j] / main.L)[2]
        branches.append(_Branch("s%d" % i, [main.p[j]] + [st(*p) for p in pts], 0.62 * wj, 1.3 * SS))
    byname = {b.name: b for b in branches}
    sites, twigs, buds = [], [], []
    for b in branches:
        is_main = b.name == "main"
        spacing = spec["spacing"][0 if is_main else 1] * SS
        r0, r1 = spec["site_r"][0 if is_main else 1]
        d = (0.12 if is_main else 0.10) * b.L
        side = 1.0
        while d < b.L - 3.0 * SS:
            frac = d / b.L
            p, tan, wl = b.at(frac)
            n = np.array([-tan[1], tan[0]], F32)
            side = -side if rng.uniform() < 0.82 else side
            out = np.array(_rot(side * rng.uniform(0.55, 1.15)) @ tan, F32)
            if float(n @ out) * side < 0:
                out = out - 2 * (n @ out) * n
            R = (r0 + (r1 - r0) * frac) * rng.uniform(0.8, 1.15) * SS
            spur = p + out * R * 0.22
            sites.append(dict(p=p, tan=tan, n=n, out=out, R=R, spur=spur, branch=b.name, frac=frac, kind="umbel"))
            twigs.append(np.array([p, spur], F32))
            d += spacing * rng.uniform(0.85, 1.2)
        tp, ttan, _ = b.at(1.0)
        n = np.array([-ttan[1], ttan[0]], F32)
        sites.append(dict(p=tp, tan=ttan, n=n, out=ttan, R=spec.get("tip_r", 9.0) * SS, spur=tp + ttan * 2.0 * SS, branch=b.name,
                          frac=1.0, kind="tip"))
        buds.append((tp + ttan * 3.2 * SS + n * 2.2 * SS, ttan, 2.2 * SS))
    for bname, frac, ang, ln in spec["bare_twigs"]:
        b = byname[bname]
        p, tan, wl = b.at(frac)
        dirv = np.array(_rot(math.radians(ang)) @ tan, F32)
        mid = p + dirv * ln * SS * 0.55 + np.array([-dirv[1], dirv[0]], F32) * 1.2 * SS
        end = p + dirv * ln * SS
        twigs.append(np.array([p, mid, end], F32))
        buds.append((end + dirv * 1.8 * SS, dirv, 2.0 * SS))
    return dict(st=st, branches=branches, sites=sites, twigs=twigs, buds=buds)


def _flower_backlit(surf, c, r, rot, squash, axis, tone, deep, back):
    """A translucent flower against the sun: pale petals, near-white glowing edge, warm halo outside,
    a little deeper pink in the middle; a soft denser ring where it overlaps flowers below."""
    M = _squash(axis, squash)
    petals = [c + (PETAL * r) @ (M @ _rot(rot + j * 2 * math.pi / 5)).T for j in range(5)]
    box, (m,) = surf.masks([petals], pad=int(1.0 * r) + 4)
    if box is None:
        return
    y0, y1, x0, x1 = box
    halo = cv2.GaussianBlur(m, (0, 0), max(0.8, 0.32 * r)) * (1.0 - m)
    under = surf.a[y0:y1, x0:x1].copy()
    surf.atop(box, halo, B_SEP, 0.30 if not back else 0.18)
    surf.over(box, halo * (1.0 - under), B_HALO, 0.34 if not back else 0.16)
    base = B_PETAL_SHADE + (B_PETAL - B_PETAL_SHADE) * (tone * (0.55 if back else 1.0))
    surf.over(box, m, base)
    k = max(1, int(round(0.17 * r)))
    inner = cv2.erode(m, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * k + 1, 2 * k + 1)))
    surf.over(box, np.clip(m - inner, 0, 1), B_GLOW, 0.92 if not back else 0.55)
    cen = [c + (CIRCLE * (r * 0.40)) @ M.T]
    b2, (mc,) = surf.masks([cen], pad=int(0.4 * r) + 3)
    if b2 is not None:
        surf.over(b2, cv2.GaussianBlur(mc, (0, 0), max(0.7, 0.14 * r)), B_CENTRE, 0.55 if not back else 0.45)
        if deep:
            dot = [c + (CIRCLE * (r * 0.15)) @ M.T]
            b3, (md,) = surf.masks([dot], pad=2)
            surf.over(b3, md, B_DEEP, 0.85)


def _draw_wood_backlit(surf, sk):
    for t_ in sk["twigs"]:
        surf.line(t_, 1.5 * SS, B_WOOD, 1.0)
    for b in sk["branches"]:
        surf.fill(b.polys(), B_WOOD, pad=3)
        for side, alpha in ((1.0, 0.70), (-1.0, 0.35)):               # warm rim, stronger on the upper edge
            strips = []
            for i in range(len(b.p) - 1):
                if b.w[i] < 3.0 * SS:
                    continue
                a, c = b.p[i], b.p[i + 1]
                d = (c - a) / (np.linalg.norm(c - a) + 1e-6)
                n = np.array([-d[1], d[0]], F32)
                if n[1] > 0:
                    n = -n
                n = n * side
                wa, wc = b.w[i], b.w[i + 1]
                strips.append(np.array([a + n * wa / 2, c + n * wc / 2, c + n * wc * 0.30, a + n * wa * 0.30], F32))
            if strips:
                surf.fill(strips, B_WOOD_RIM, alpha)


def paint_doorway_cherry(hw, open_box, seed=611):
    """Back-lit cherry branch just outside the door, for bg_genkan.paint_outside('day').
    hw = (h, w) of the outside image; open_box = (x0, y0, x1, height) of the OPEN part of the doorway
    in that image's px (x0..x1 = left jamb .. door_right's edge, y0 = opening top).
    -> (rgb premultiplied (bh, bw, 3), alpha (bh, bw), (bx, by)) at 1x, to composite at (bx, by)."""
    h, w = hw
    ox0, oy0, ox1, oh = [float(v) for v in open_box]
    ow = ox1 - ox0
    bx = int(max(0, math.floor(ox0 - 0.12 * ow)))
    by = int(max(0, math.floor(oy0 - 0.10 * oh)))
    bx1 = int(min(w, math.ceil(ox1 + 0.25 * ow)))
    by1 = int(min(h, math.ceil(oy0 + 0.62 * oh)))
    bw, bh = bx1 - bx, by1 - by

    def st(u, v):
        return (np.array([ox0 + u * ow - bx, oy0 + v * oh - by], F32) * SS).astype(F32)

    sk = _grow(st, DOOR, seed)
    surf = _Surface(bh * SS, bw * SS)
    umbels, stalks = [], []
    for i, site in enumerate(sk["sites"]):
        rs = np.random.default_rng([seed, 1, i])
        kind = 2 if site["kind"] == "tip" else (0 if site["branch"] == "main" else 1)
        fr0, fr1 = DOOR["fl_r"][kind]
        rm = 0.5 * (fr0 + fr1) * SS
        n = 4 if site["kind"] == "tip" else int(np.clip(round(site["R"] ** 2 / (rm * rm * DOOR["fill"])), 3, DOOR["cap"]))
        fl = _umbel(rs, site, site["R"], n, (fr0 * SS, fr1 * SS))
        for f in fl:
            stalks.append(np.array([site["spur"], f["c"] + (site["spur"] - f["c"]) * 0.35], F32))
        umbels.append(fl)

    def draw(back):
        for fl in umbels:
            for f in sorted(fl, key=lambda f: f["k"]):
                if f["back"] == back:
                    _flower_backlit(surf, f["c"], f["r"] * (0.9 if back else 1.0), f["rot"], f["squash"], f["axis"],
                                    0.35 + 0.65 * f["tone"], f["deep"], back)

    for s_ in stalks:
        surf.line(s_, 2.0, B_STALK, 0.85)
    draw(back=True)
    _draw_wood_backlit(surf, sk)
    draw(back=False)
    for p, tan, r in sk["buds"]:
        _bud(surf, p, tan, r, C("#E7A3B3"), B_GLOW, 0.9)
    rp = np.random.default_rng([seed, 9])
    for (u, v) in DOOR["loose"]:                                       # petals in the air near the branch
        c = st(u, v)
        r = rp.uniform(6.5, 9.5) * SS
        M = _squash(rp.uniform(0, math.pi), rp.uniform(0.4, 1.0))
        pet = c + (PETAL * r - (0.56 * r, 0.0)) @ (M @ _rot(rp.uniform(0, 2 * math.pi))).T
        box, (m,) = surf.masks([[pet]], pad=int(0.6 * r) + 3)
        if box is None:
            continue
        halo = cv2.GaussianBlur(m, (0, 0), max(0.8, 0.25 * r)) * (1.0 - m)
        surf.over(box, halo, B_HALO, 0.30)
        surf.over(box, m, B_PETAL_SHADE + (B_PETAL - B_PETAL_SHADE) * rp.uniform(0.4, 1.0))
        k = max(1, int(round(0.16 * r)))
        inner = cv2.erode(m, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * k + 1, 2 * k + 1)))
        surf.over(box, np.clip(m - inner, 0, 1), B_GLOW, 0.9)
    rgb = cv2.resize(surf.rgb, (bw, bh), interpolation=cv2.INTER_AREA)
    a = cv2.resize(surf.a, (bw, bh), interpolation=cv2.INTER_AREA)
    return rgb, a, (bx, by)


# ------------------------------------------------------------------ promotion (ONLY when the coordinator says "promote")
# Two edits to tools/bg_genkan.py, then the genkan_morning + genkan_night caches are rebuilt into a
# staging folder, compared file by file with the live cache, and only the files whose bytes changed are
# os.replace()d into place.  window_spring_v2.png (the first spring preview) is removed.
#   .venv/bin/python tools/bg_window_cherry.py --promote-dry-run   edits applied in memory only; nothing live changes
#   .venv/bin/python tools/bg_window_cherry.py --promote           edits bg_genkan.py, swaps the changed files

GENKAN_EDITS = [
    # 1) camellia fix: the vase + camellia (surface 40) stand in front of the window glass, so the glass
    #    hole must not cut them (it cut the flower's left half and left sky next to the bar's end)
    ("    keep = np.isin(S.fid, (10, 11, 12, 25))\n",
     "    keep = np.isin(S.fid, (10, 11, 12, 25, 40))       # 40 = vase + camellia, in front of the window glass\n"),
    # 2) the window painter: v2, one tree all year (all seasons + night); v1 kept under another name
    ("def paint_window_view(cam, win_glass, season=\"spring\"):\n"
     "    \"\"\"View through the small window: sky + a cherry branch (season-swappable, also 'night').\"\"\"\n",
     "def paint_window_view(cam, win_glass, season=\"spring\"):\n"
     "    \"\"\"View through the small window, v2: one cherry tree all year (tools/bg_window_cherry.py).\"\"\"\n"
     "    from tools import bg_window_cherry\n"
     "    return bg_window_cherry.paint_window_season(cam, win_glass, season, (CW, CH))\n"
     "\n"
     "\n"
     "def paint_window_view_v1(cam, win_glass, season=\"spring\"):\n"
     "    \"\"\"v1 (until 2026-11-06): crown_blobs / clump_layer masses on a per-season branch.  Kept for comparison.\"\"\"\n"),
    ("  window_view_for(season) -> RGBA   season in spring|summer|autumn|winter|night\n",
     "  window_view_for(season) -> RGBA   season in spring|summer|autumn|winter|night  (v2: tools/bg_window_cherry.py)\n"),
]
LIVE_SETS = ("genkan_morning", "genkan_night")
GENKAN_PY = os.path.join(ROOT, "tools", "bg_genkan.py")


def _md5(path):
    import hashlib
    with open(path, "rb") as fh:
        return hashlib.md5(fh.read()).hexdigest()


def _genkan_module(edits_in_memory):
    """A fresh bg_genkan module from the file text; with edits_in_memory the GENKAN_EDITS are applied
    to the text only (dry run), otherwise the file must already carry them."""
    import types
    src = open(GENKAN_PY, encoding="utf-8").read()
    for old, new in GENKAN_EDITS:
        if edits_in_memory:
            assert src.count(old) == 1, "bg_genkan.py changed, edit anchor not found: %r" % old[:70]
            src = src.replace(old, new)
        else:
            assert src.count(new) == 1, "bg_genkan.py does not carry the edit yet: %r" % new[:70]
    mod = types.ModuleType("bg_genkan_promo")
    mod.__file__ = GENKAN_PY
    exec(compile(src, GENKAN_PY, "exec"), mod.__dict__)
    return mod


def apply_genkan_edits():
    """Write GENKAN_EDITS into tools/bg_genkan.py (atomic replace).  Idempotent."""
    src = open(GENKAN_PY, encoding="utf-8").read()
    if all(src.count(new) == 1 for _, new in GENKAN_EDITS):
        return False
    for old, new in GENKAN_EDITS:
        assert src.count(old) == 1, "edit anchor not found: %r" % old[:70]
        src = src.replace(old, new)
    tmp = GENKAN_PY + ".tmp_%d" % os.getpid()
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(src)
    os.replace(tmp, GENKAN_PY)
    return True


def _png_diff_bbox(a_path, b_path):
    a = cv2.imread(a_path, cv2.IMREAD_UNCHANGED)
    b = cv2.imread(b_path, cv2.IMREAD_UNCHANGED)
    if a is None or b is None or a.shape != b.shape:
        return "shape differs"
    d = np.abs(a.astype(np.int32) - b.astype(np.int32))
    d = d.max(-1) if d.ndim == 3 else d
    ys, xs = np.nonzero(d)
    if len(xs) == 0:
        return None
    return dict(x0=int(xs.min()), y0=int(ys.min()), x1=int(xs.max()), y1=int(ys.max()), pixels=int(len(xs)),
                max_diff=int(d.max()))


def stage_and_compare(edits_in_memory, keep_staging=False):
    """Rebuild genkan_morning + genkan_night into P/tmp/window_v2_staging_<pid> and compare with the live
    cache.  -> (staging dir, [(set, file, status, bbox)])  status: same | changed | new."""
    import shutil
    BGm = _genkan_module(edits_in_memory)
    staging = os.path.join(ROOT, "tmp", "window_v2_staging_%d" % os.getpid())
    live_root = paint.CACHE_BG
    paint.CACHE_BG = staging
    try:
        BGm.build_all(names=LIVE_SETS)
    finally:
        paint.CACHE_BG = live_root
    rows = []
    for name in LIVE_SETS:
        sd, ld = os.path.join(staging, name), os.path.join(live_root, name)
        for fn in sorted(f for f in os.listdir(sd) if not f.startswith(".")):
            sp, lp = os.path.join(sd, fn), os.path.join(ld, fn)
            if not os.path.exists(lp):
                rows.append((name, fn, "new", None))
            elif _md5(sp) == _md5(lp):
                rows.append((name, fn, "same", None))
            else:
                rows.append((name, fn, "changed", _png_diff_bbox(sp, lp) if fn.endswith(".png") else "text"))
    if not keep_staging:
        shutil.rmtree(staging, ignore_errors=True)
    return staging, rows


def promote():
    """Edit bg_genkan.py, rebuild into staging, os.replace the changed files, drop window_spring_v2.png."""
    import shutil
    edited = apply_genkan_edits()
    staging, rows = stage_and_compare(edits_in_memory=False, keep_staging=True)
    live_root = paint.CACHE_BG
    swapped = []
    for name, fn, status, bbox in rows:
        if status in ("changed", "new"):
            os.replace(os.path.join(staging, name, fn), os.path.join(live_root, name, fn))
            swapped.append(os.path.join("cache", "bg", name, fn))
    v2 = os.path.join(live_root, "genkan_morning", "window_spring_v2.png")
    removed = []
    if os.path.exists(v2):
        os.remove(v2)
        removed.append(os.path.join("cache", "bg", "genkan_morning", "window_spring_v2.png"))
    shutil.rmtree(staging, ignore_errors=True)
    return dict(bg_genkan_edited=edited, swapped=swapped, removed=removed, rows=rows)


# ------------------------------------------------------------------ CLI: review sheet (no cache writes)

def _label(img8, text, xy, scale=0.9):
    cv2.putText(img8, text, xy, cv2.FONT_HERSHEY_SIMPLEX, scale, (235, 235, 235), 2, cv2.LINE_AA)   # on the dark bands


def review(path=None, scratch=None):
    from lib import fx
    from tools import bg_genkan as BG
    cam, wq3 = BG.make_camera(), BG.win_glass_world()
    keys = ["room_shade", "room_sun", "sun_mask", "shafts", "door_glow", "slip", "fg"]
    Lm = paint.load_layers("genkan_morning", keys + ["window_spring"])
    Ln = paint.load_layers("genkan_night", ["room_shade", "door_glow", "slip", "fg", "window_night"])
    x, y, w, h = BG.CROP
    q, _ = cam.project(wq3)
    zx0, zy0 = int(q[:, 0].min()) - 28 - x, max(0, int(q[:, 1].min()) - 28 - y)
    zx1, zy1 = int(q[:, 0].max()) + 30 - x, int(q[:, 1].max()) + 26 - y

    def frame(layer, season):
        L, pre = (Ln, "red_night") if season == "night" else (Lm, "spring_morning")
        return fx.finish(BG.compose(L, window=layer)[y:y + h, x:x + w].copy(), pre, 0)

    def zoom(fr, s=3):
        return cv2.resize(fr[zy0:zy1, zx0:zx1, :3], None, fx=s, fy=s, interpolation=cv2.INTER_NEAREST)

    old = {"spring": Lm["window_spring"], "night": Ln["window_night"]}
    new = {}
    for s in SEASONS:
        if s not in old:
            old[s] = BG.window_view_for(s).astype(F32)                  # v1 code (read only)
        new[s] = paint_window_season(cam, wq3, s, (BG.CW, BG.CH))
    rows = [(s, zoom(frame(old[s], s)), zoom(frame(new[s], s))) for s in SEASONS]
    pairs = [("spring", "summer"), ("summer", "autumn"), ("autumn", "winter"), ("winter", "spring")]
    mids = [zoom(frame(0.5 * (new[a] + new[b]), "spring"), 1.5) for a, b in pairs]
    full = frame(new["spring"], "spring")
    zh, zw = rows[0][1].shape[:2]
    mh, mw = mids[0].shape[:2]
    W_, band, gap = 1920, 46, 30
    H_ = band + len(rows) * (band + zh) + (band + mh) + (band + h)
    sheet = np.full((H_, W_, 3), 0.08, F32)
    xl = (W_ - 2 * zw - gap) // 2
    labels = []
    yy = band
    labels.append(("window: v1 (left)  vs  v2 one tree (right), 3x, S03 framing after finish", (xl, 32)))
    for s, zo, zn in rows:
        labels.append(("%s   v1" % s, (xl, yy + 32)))
        labels.append(("%s   v2" % s, (xl + zw + gap, yy + 32)))
        yy += band
        sheet[yy:yy + zh, xl:xl + zw] = zo
        sheet[yy:yy + zh, xl + zw + gap:xl + 2 * zw + gap] = zn
        yy += zh
    labels.append(("v2 S04 dissolve midpoints (50/50), 1.5x:  spring>summer | summer>autumn | autumn>winter | winter>spring",
                   (20, yy + 32)))
    yy += band
    xm = (W_ - 4 * mw - 3 * 20) // 2
    for i, m in enumerate(mids):
        sheet[yy:yy + mh, xm + i * (mw + 20):xm + i * (mw + 20) + mw] = m
    yy += mh
    labels.append(("v2 spring in an S03 frame, 1x  (background only, spring_morning finish)", (20, yy + 32)))
    yy += band
    sheet[yy:yy + h] = full[..., :3]
    s8 = core.to_uint8(sheet)
    for text, xy in labels:
        _label(s8, text, xy)
    path = path or os.path.join(ROOT, "review", "window_seasons_v2.png")
    core.save_image(path, s8)
    if scratch:                                                         # 1x crops for a quick look
        core.save_image(os.path.join(scratch, "seasons_1x.png"),
                        np.concatenate([np.concatenate([frame(old[s], s)[zy0:zy1, zx0:zx1], frame(new[s], s)[zy0:zy1, zx0:zx1]], 1)
                                        for s in SEASONS], 0))
        for s in SEASONS:
            core.save_image(os.path.join(scratch, "season_%s_3x.png" % s), np.concatenate([rows[SEASONS.index(s)][1], rows[SEASONS.index(s)][2]], 1))
    return path


if __name__ == "__main__":
    import json
    args = sys.argv[1:]
    if "--promote" in args:
        res = promote()
        print(json.dumps(res, indent=1, ensure_ascii=False))
    elif "--promote-dry-run" in args:
        _, rows = stage_and_compare(edits_in_memory=True)
        print(json.dumps(rows, indent=1, ensure_ascii=False))
    else:
        print(review(scratch=args[0] if args else None))
