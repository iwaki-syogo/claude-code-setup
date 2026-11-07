"""core.py - shared basics for the hand-drawn Otodoke intro.

Owner: background/compositing engineer.  Other agents: read-only (ask for changes).

Conventions
-----------
* Frame size W x H = 1920 x 1080, FPS = 30.  Pixel coordinates are (x, y) with
  y pointing DOWN, origin at the top-left pixel corner.
* Images are numpy float32 arrays, shape (H, W, 3) or (H, W, 4), values 0..1,
  **sRGB-encoded** (what you see).  Painting, grading and particle drawing work in
  sRGB.  Blurs/blooms that should behave like light convert to linear with
  srgb_to_linear() first and back with linear_to_srgb() (fx.py does this).
* Alpha is **straight** (un-premultiplied) in every public function and on disk
  (RGBA PNG).  over() premultiplies internally.
* Determinism: every random thing goes through rng(key...) so the same
  (shot, element, index) always gives the same numbers, in any process.

API
---
rng(*key) -> np.random.Generator            deterministic, keyed by any hashable reprs
seed_of(*key) -> int                        the 63-bit seed used by rng()
clamp01(x); lerp(a, b, t); smoothstep(e0, e1, x); remap(x, a0, a1, b0, b1, clamp=True)
ease_in(t, p=2); ease_out(t, p=2); ease_in_out(t, p=2)       t in 0..1
ease_out_back(t, overshoot=1.6)             overshoots past 1 then settles at 1
overshoot_settle(t, amount=0.08, cycles=1.5, decay=5.0)  damped settle after reaching 1
anim_spacing(frame, keys)                   keys=[(frame, value, ease_name_or_fn), ...]; holds
                                            before the first / after the last key.
                                            ease of key i shapes the segment i -> i+1.
hold_frame(frame, step=2, start=0) -> int   frame snapped to the drawing grid (on twos/threes)
drawing_index(frame, step=2, start=0) -> int  index of the drawing shown at `frame`
holds(frame, segments)                      segments=[(start, end, step)] variable on-ones/twos

srgb_to_linear(x); linear_to_srgb(x)
load_image(path) -> float32 (H,W,3|4) 0..1 sRGB, straight alpha
save_image(path, img, bits=8)               float 0..1 -> PNG (bits 8 or 16); creates dirs
to_uint8(img) -> uint8 (rounded, clipped)

premultiply(rgba); unpremultiply(rgba)
over(dst, src, opacity=1.0, mask=None) -> dst-shaped array
    dst: (H,W,3) or (H,W,4) straight; src: (H,W,4) straight or (H,W,3)+mask.
over_at(dst, src_rgba, x, y, opacity=1.0)   paste a smaller RGBA at integer (x, y) (clipped), in place
blend_multiply(base, color, alpha=1.0); blend_screen(base, color, alpha=1.0); blend_add(base, color, alpha=1.0)
    color may be an image or an RGB triple; alpha may be scalar or (H,W)/(H,W,1).

resize(img, size_wh, interp=None)            area when shrinking, lanczos when enlarging
warp_affine(img, M, size_wh, interp='lanczos'|'linear'|'area', border='reflect'|'transparent'|'edge')
view_crop(img, cx, cy, zoom, out_wh=(W,H), rot_deg=0.0, border='reflect')
    camera on a big painting: (cx, cy) = canvas point shown at frame centre, zoom = output
    pixels per canvas pixel (e.g. 1920/2304 = 0.833 shows the full 1.2x canvas).
crop_rect_view(img, rect, out_wh=(W,H))      rect = (x, y, w, h) in canvas px -> out_wh

FFmpegWriter(path, size_wh=(W,H), fps=FPS, crf=12, preset='slow', tune='animation')
    .write(frame)  float 0..1 or uint8, RGB;  .close();  usable as a context manager.
contact_sheet(frames, cols=4, thumb_w=480, pad=6, labels=None, bg=0.08) -> float32 image
sample_indices(n_total, n=12) -> list of evenly spaced frame indices (first..last)

render_frames(fn, frame_list, workers=6, initializer=None, initargs=(), chunksize=1) -> iterator
    ordered results of fn(frame) computed in a 'spawn' process pool (<= 6 workers);
    fn and initializer must be importable top-level functions.  cv2 threads are set to 1
    in the workers.  Results come back in frame_list order -> deterministic.
render_video(fn, frame_list, out_path, workers=6, initializer=None, initargs=(), keep=None, chunksize=1)
    renders + writes the MP4; `keep` = set of frame numbers whose finished frames are
    returned as {frame: uint8 image} (for contact sheets / key PNGs).
"""
from __future__ import annotations

import hashlib
import math
import os
import subprocess
from typing import Callable, Iterable, Sequence

import numpy as np
import cv2
from PIL import Image

W, H, FPS = 1920, 1080, 30

# --------------------------------------------------------------------------- RNG

def seed_of(*key) -> int:
    h = hashlib.blake2b(repr(key).encode("utf-8"), digest_size=8).digest()
    return int.from_bytes(h, "little") & ((1 << 63) - 1)


def rng(*key) -> np.random.Generator:
    """Deterministic generator for e.g. rng('S01', 'petals', 3)."""
    return np.random.default_rng(seed_of(*key))

# ------------------------------------------------------------------ easing/time

def clamp01(x):
    return np.clip(x, 0.0, 1.0)


def lerp(a, b, t):
    return a + (b - a) * t


def smoothstep(e0, e1, x):
    t = clamp01((np.asarray(x, dtype=np.float64) - e0) / (e1 - e0 + 1e-12))
    return t * t * (3.0 - 2.0 * t)


def remap(x, a0, a1, b0, b1, clamp=True):
    t = (np.asarray(x, dtype=np.float64) - a0) / (a1 - a0 + 1e-12)
    if clamp:
        t = clamp01(t)
    return b0 + (b1 - b0) * t


def ease_in(t, p=2.0):
    t = clamp01(t)
    return t ** p


def ease_out(t, p=2.0):
    t = clamp01(t)
    return 1.0 - (1.0 - t) ** p


def ease_in_out(t, p=2.0):
    t = clamp01(t)
    return np.where(t < 0.5, 0.5 * (2 * t) ** p, 1.0 - 0.5 * (2 * (1 - t)) ** p)


def ease_out_back(t, overshoot=1.6):
    t = clamp01(t) - 1.0
    return 1.0 + t * t * ((overshoot + 1.0) * t + overshoot)


def overshoot_settle(t, amount=0.08, cycles=1.5, decay=5.0):
    """Value 0..1 that reaches 1 at t=0.5 (ease-out) then overshoots and settles.
    Use for heavy anime moves: fast out, past the key, back to rest."""
    t = clamp01(t)
    a = ease_out(np.minimum(t / 0.5, 1.0), 3)
    s = np.maximum(t - 0.5, 0.0) / 0.5
    wob = amount * np.sin(s * math.pi * 2 * cycles) * np.exp(-decay * s)
    return np.where(t < 0.5, a, 1.0 + wob)


_EASES = {
    "linear": lambda t: clamp01(t),
    "in": ease_in, "out": ease_out, "inout": ease_in_out,
    "in3": lambda t: ease_in(t, 3), "out3": lambda t: ease_out(t, 3),
    "inout3": lambda t: ease_in_out(t, 3), "back": ease_out_back,
    "settle": overshoot_settle, "hold": lambda t: np.zeros_like(np.asarray(t, float)),
}


def anim_spacing(frame, keys):
    """Piecewise key animation.  keys = [(frame, value, ease), ...] sorted by frame.
    value may be a float or a numpy array.  'hold' ease keeps the value until next key."""
    if frame <= keys[0][0]:
        return keys[0][1]
    for (f0, v0, e), (f1, v1, _) in zip(keys[:-1], keys[1:]):
        if frame < f1:
            fn = _EASES[e] if isinstance(e, str) else e
            t = fn((frame - f0) / float(f1 - f0))
            return np.asarray(v0) + (np.asarray(v1) - np.asarray(v0)) * t
    return keys[-1][1]


def hold_frame(frame, step=2, start=0) -> int:
    return int(start + ((int(frame) - start) // step) * step)


def drawing_index(frame, step=2, start=0) -> int:
    return int((int(frame) - start) // step)


def holds(frame, segments) -> int:
    """segments = [(start, end, step), ...]; inside a segment the frame snaps to that step."""
    for s, e, st in segments:
        if s <= frame < e:
            return hold_frame(frame, st, s)
    return int(frame)

# ----------------------------------------------------------------- color space

def srgb_to_linear(x):
    x = np.asarray(x, dtype=np.float32)
    return np.where(x <= 0.04045, x / 12.92, ((np.maximum(x, 0) + 0.055) / 1.055) ** 2.4).astype(np.float32)


def linear_to_srgb(x):
    x = np.maximum(np.asarray(x, dtype=np.float32), 0.0)
    return np.where(x <= 0.0031308, x * 12.92, 1.055 * x ** (1 / 2.4) - 0.055).astype(np.float32)


def hex_rgb(h: str):
    h = h.lstrip("#")
    return np.array([int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4)], dtype=np.float32)

# ------------------------------------------------------------------------ IO

def load_image(path) -> np.ndarray:
    im = Image.open(path)
    if im.mode in ("I;16", "I;16B", "I"):
        a = np.asarray(im, dtype=np.float32) / 65535.0
        return a[..., None].repeat(3, -1)
    if im.mode not in ("RGB", "RGBA"):
        im = im.convert("RGBA" if "A" in im.mode else "RGB")
    return np.asarray(im, dtype=np.float32) / 255.0


def to_uint8(img) -> np.ndarray:
    return (np.clip(img, 0.0, 1.0) * 255.0 + 0.5).astype(np.uint8)


def save_image(path, img, bits=8):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    img = np.asarray(img)
    if img.dtype != np.uint8 and bits == 16:
        a = (np.clip(img, 0, 1) * 65535.0 + 0.5).astype(np.uint16)
        if a.ndim == 3:
            a = cv2.cvtColor(a, cv2.COLOR_RGBA2BGRA if a.shape[2] == 4 else cv2.COLOR_RGB2BGR)
        cv2.imwrite(str(path), a)
        return
    a = img if img.dtype == np.uint8 else to_uint8(img)
    if a.ndim == 3 and a.shape[2] == 1:
        a = a[..., 0]
    Image.fromarray(a).save(path, compress_level=4)

# ----------------------------------------------------------------- compositing

def premultiply(rgba):
    out = rgba.copy()
    out[..., :3] *= rgba[..., 3:4]
    return out


def unpremultiply(rgba):
    out = rgba.copy()
    a = rgba[..., 3:4]
    out[..., :3] = np.where(a > 1e-6, rgba[..., :3] / np.maximum(a, 1e-6), 0.0)
    return out


def _alpha_arr(alpha, like):
    a = np.asarray(alpha, dtype=np.float32)
    if a.ndim == 2:
        a = a[..., None]
    return a


def over(dst, src, opacity=1.0, mask=None):
    """Straight-alpha 'over'.  dst (H,W,3|4), src (H,W,4) or (H,W,3) with mask."""
    if src.shape[-1] == 4:
        sa = src[..., 3:4] * opacity
        sc = src[..., :3]
    else:
        sa = _alpha_arr(1.0 if mask is None else mask, src) * opacity
        sc = src
    if mask is not None and src.shape[-1] == 4:
        sa = sa * _alpha_arr(mask, src)
    if dst.shape[-1] == 3:
        return (dst + (sc - dst) * sa).astype(np.float32)
    da = dst[..., 3:4]
    oa = sa + da * (1.0 - sa)
    oc = (sc * sa + dst[..., :3] * da * (1.0 - sa)) / np.maximum(oa, 1e-6)
    return np.concatenate([oc, oa], -1).astype(np.float32)


def over_at(dst, src, x, y, opacity=1.0):
    """In place: paste RGBA `src` with its top-left at integer (x, y) onto dst (clipped)."""
    h, w = src.shape[:2]
    H0, W0 = dst.shape[:2]
    x0, y0 = max(0, x), max(0, y)
    x1, y1 = min(W0, x + w), min(H0, y + h)
    if x1 <= x0 or y1 <= y0:
        return dst
    s = src[y0 - y:y1 - y, x0 - x:x1 - x]
    d = dst[y0:y1, x0:x1]
    a = s[..., 3:4] * opacity
    if dst.shape[-1] == 3:
        d += (s[..., :3] - d) * a
    else:
        da = d[..., 3:4]
        oa = a + da * (1 - a)
        d[..., :3] = (s[..., :3] * a + d[..., :3] * da * (1 - a)) / np.maximum(oa, 1e-6)
        d[..., 3:4] = oa
    return dst


def blend_multiply(base, color, alpha=1.0):
    c = np.asarray(color, dtype=np.float32)
    a = _alpha_arr(alpha, base)
    return (base + (base * c - base) * a).astype(np.float32)


def blend_screen(base, color, alpha=1.0):
    c = np.asarray(color, dtype=np.float32)
    a = _alpha_arr(alpha, base)
    scr = 1.0 - (1.0 - base) * (1.0 - c)
    return (base + (scr - base) * a).astype(np.float32)


def blend_add(base, color, alpha=1.0):
    c = np.asarray(color, dtype=np.float32)
    a = _alpha_arr(alpha, base)
    return (base + c * a).astype(np.float32)

# ---------------------------------------------------------------- resampling

_INTERP = {"lanczos": cv2.INTER_LANCZOS4, "linear": cv2.INTER_LINEAR,
           "area": cv2.INTER_AREA, "cubic": cv2.INTER_CUBIC, "nearest": cv2.INTER_NEAREST}


def resize(img, size_wh, interp=None):
    w, h = int(size_wh[0]), int(size_wh[1])
    if interp is None:
        interp = "area" if w < img.shape[1] else "lanczos"
    out = cv2.resize(img, (w, h), interpolation=_INTERP[interp])
    if img.ndim == 3 and out.ndim == 2:
        out = out[..., None]
    return out


def warp_affine(img, M, size_wh, interp="lanczos", border="reflect"):
    M = np.asarray(M, dtype=np.float64)[:2]
    sx = math.hypot(M[0, 0], M[1, 0])
    if interp == "lanczos" and sx < 0.75:
        # strong minification: pre-shrink with area filter to avoid aliasing
        k = max(1, int(1.0 / sx))
        if k > 1:
            small = cv2.resize(img, (max(1, img.shape[1] // k), max(1, img.shape[0] // k)),
                               interpolation=cv2.INTER_AREA)
            S = np.array([[k, 0, 0], [0, k, 0], [0, 0, 1]], dtype=np.float64)
            M = (np.vstack([M, [0, 0, 1]]) @ S)[:2]
            img = small
    bm = {"reflect": cv2.BORDER_REFLECT101, "transparent": cv2.BORDER_CONSTANT,
          "edge": cv2.BORDER_REPLICATE}[border]
    out = cv2.warpAffine(img, M, (int(size_wh[0]), int(size_wh[1])), flags=_INTERP[interp],
                         borderMode=bm, borderValue=0)
    if img.ndim == 3 and out.ndim == 2:
        out = out[..., None]
    if interp in ("lanczos", "cubic"):
        out = np.clip(out, 0.0, 1.0) if out.dtype == np.float32 else out
    return out


def view_matrix(cx, cy, zoom, out_wh=(W, H), rot_deg=0.0):
    """Affine (2x3) mapping canvas -> output so canvas (cx, cy) lands at the output centre."""
    ow, oh = out_wh
    a = math.radians(rot_deg)
    c, s = math.cos(a) * zoom, math.sin(a) * zoom
    return np.array([[c, -s, ow / 2 - (c * cx - s * cy)],
                     [s, c, oh / 2 - (s * cx + c * cy)]], dtype=np.float64)


def view_crop(img, cx, cy, zoom, out_wh=(W, H), rot_deg=0.0, border="reflect", interp="lanczos"):
    return warp_affine(img, view_matrix(cx, cy, zoom, out_wh, rot_deg), out_wh, interp, border)


def crop_rect_view(img, rect, out_wh=(W, H)):
    x, y, w, h = rect
    zoom = out_wh[0] / float(w)
    return view_crop(img, x + w / 2.0, y + h / 2.0, zoom, out_wh)

# ---------------------------------------------------------------------- video

class FFmpegWriter:
    """Pipe RGB24 frames into libx264 (BIBLE §5 settings)."""

    def __init__(self, path, size_wh=(W, H), fps=FPS, crf=12, preset="slow", tune="animation"):
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        self.size = (int(size_wh[0]), int(size_wh[1]))
        cmd = ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24",
               "-s", f"{self.size[0]}x{self.size[1]}", "-r", str(fps), "-i", "-",
               "-an", "-c:v", "libx264", "-preset", preset, "-tune", tune, "-crf", str(crf),
               "-pix_fmt", "yuv420p", "-r", str(fps), "-movflags", "+faststart", str(path)]
        self.proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
        self.path = path
        self.count = 0

    def write(self, frame):
        a = frame if frame.dtype == np.uint8 else to_uint8(frame)
        if a.shape[1] != self.size[0] or a.shape[0] != self.size[1]:
            raise ValueError(f"frame {a.shape} != {self.size}")
        self.proc.stdin.write(np.ascontiguousarray(a[..., :3]).tobytes())
        self.count += 1

    def close(self):
        if self.proc.stdin:
            self.proc.stdin.close()
        rc = self.proc.wait()
        if rc != 0:
            raise RuntimeError(f"ffmpeg failed ({rc}) for {self.path}")

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

# --------------------------------------------------------------- review tools

def sample_indices(n_total, n=12):
    return [int(round(i * (n_total - 1) / max(1, n - 1))) for i in range(n)]


def contact_sheet(frames, cols=4, thumb_w=480, pad=6, labels=None, bg=0.08):
    frs = [f.astype(np.float32) / 255.0 if f.dtype == np.uint8 else f for f in frames]
    h0, w0 = frs[0].shape[:2]
    tw, th = thumb_w, int(round(thumb_w * h0 / w0))
    rows = int(math.ceil(len(frs) / cols))
    sheet = np.full((rows * th + (rows + 1) * pad, cols * tw + (cols + 1) * pad, 3), bg, np.float32)
    for i, f in enumerate(frs):
        r, c = divmod(i, cols)
        t = cv2.resize(f[..., :3], (tw, th), interpolation=cv2.INTER_AREA)
        y, x = pad + r * (th + pad), pad + c * (tw + pad)
        sheet[y:y + th, x:x + tw] = t
    if labels is not None:   # cv2 text needs 8-bit
        s8 = to_uint8(sheet)
        for i in range(len(frs)):
            r, c = divmod(i, cols)
            y, x = pad + r * (th + pad), pad + c * (tw + pad)
            lab = str(labels[i])
            cv2.putText(s8, lab, (x + 6, y + 22), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 0, 0), 3, cv2.LINE_AA)
            cv2.putText(s8, lab, (x + 6, y + 22), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 1, cv2.LINE_AA)
        sheet = s8.astype(np.float32) / 255.0
    return sheet

# ----------------------------------------------------------- parallel render

_WORK = {}


def _worker_init(init, initargs):
    cv2.setNumThreads(1)
    os.environ.setdefault("OMP_NUM_THREADS", "1")
    if init is not None:
        init(*initargs)


def render_frames(fn: Callable, frame_list: Sequence[int], workers=6, initializer=None, initargs=(), chunksize=1):
    import multiprocessing as mp
    workers = max(1, min(6, int(workers)))
    if workers == 1:
        _worker_init(initializer, initargs)
        for f in frame_list:
            yield fn(f)
        return
    ctx = mp.get_context("spawn")
    with ctx.Pool(workers, initializer=_worker_init, initargs=(initializer, initargs)) as pool:
        for r in pool.imap(fn, list(frame_list), chunksize=max(1, int(chunksize))):
            yield r


def render_video(fn, frame_list, out_path, workers=6, initializer=None, initargs=(), keep=None,
                 size_wh=(W, H), fps=FPS, chunksize=1):
    kept = {}
    keep = set(keep or [])
    with FFmpegWriter(out_path, size_wh, fps) as wr:
        for f, img in zip(frame_list, render_frames(fn, frame_list, workers, initializer, initargs, chunksize)):
            a = img if img.dtype == np.uint8 else to_uint8(img)
            wr.write(a)
            if f in keep:
                kept[f] = a
    return kept
