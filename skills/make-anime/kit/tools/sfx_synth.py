"""Physically-motivated sound synthesis for otodoke-intro-handdrawn (numpy / scipy only, 48 kHz).

Everything is code: filtered noise shaped in the STFT domain, modal (resonator) synthesis of impacts,
FM/AM for birds and insects, stick-slip friction for creaks, and synthetic room / plate / outdoor
reverbs generated here. Seeds are fixed: same call -> same samples.

Nobody listened to these sounds while making them (the Claude agent that synthesized these cannot listen to audio). Recipes follow the
acoustics of the real sources; naturalness must be judged by a human ear.
"""
import warnings

import numpy as np
from scipy.signal import butter, fftconvolve, istft, lfilter, sosfilt, sosfiltfilt

SR = 48000


# ----------------------------------------------------------------------------- basics
def rng(seed):
    return np.random.default_rng(seed)


def tvec(dur):
    return np.arange(int(round(dur * SR))) / SR


def silence(dur, ch=1):
    n = int(round(dur * SR))
    return np.zeros(n) if ch == 1 else np.zeros((n, ch))


def sos_bp(lo, hi, order=4):
    return butter(order, [lo / (SR / 2), min(hi / (SR / 2), 0.999)], btype="band", output="sos")


def bp(x, lo, hi, order=4, zero_phase=False):
    s = sos_bp(lo, hi, order)
    return sosfiltfilt(s, x, axis=0) if zero_phase else sosfilt(s, x, axis=0)


def lp(x, fc, order=4):
    return sosfilt(butter(order, min(fc / (SR / 2), 0.999), btype="low", output="sos"), x, axis=0)


def hp(x, fc, order=4):
    return sosfilt(butter(order, fc / (SR / 2), btype="high", output="sos"), x, axis=0)


def env_exp(n, t60):
    return np.exp(-6.9078 * np.arange(n) / (t60 * SR))


def env_ar(n, att, rel, curve=1.0):
    """attack (s) then exponential-ish release to the end (n samples)."""
    a = int(max(att * SR, 1))
    e = np.ones(n)
    e[:a] = (0.5 - 0.5 * np.cos(np.linspace(0, np.pi, a))) if a < n else e[:a]
    t = np.arange(n - a) / SR
    e[a:] = np.exp(-6.9078 * t / max(rel, 1e-4)) ** curve
    return e


def fade(x, fin=0.002, fout=0.01):
    x = np.array(x, dtype=float)
    n = len(x)
    a, b = min(int(fin * SR), n), min(int(fout * SR), n)
    if a > 0:
        r = 0.5 - 0.5 * np.cos(np.linspace(0, np.pi, a))
        x[:a] *= r if x.ndim == 1 else r[:, None]
    if b > 0:
        r = 0.5 + 0.5 * np.cos(np.linspace(0, np.pi, b))
        x[n - b:] *= r if x.ndim == 1 else r[:, None]
    return x


def place(dst, src, t0, gain=1.0):
    """add src (mono or stereo) into dst at time t0 (s), clipping to dst length."""
    n0 = int(round(t0 * SR))
    if n0 >= len(dst):
        return dst
    s = src if n0 >= 0 else src[-n0:]
    n0 = max(n0, 0)
    n = min(len(s), len(dst) - n0)
    if dst.ndim == 2 and s.ndim == 1:
        dst[n0:n0 + n] += gain * s[:n, None]
    else:
        dst[n0:n0 + n] += gain * s[:n]
    return dst


def pan(mono, p):
    """constant-power pan, p in [-1 (L), +1 (R)]; p may be an array (moving source)."""
    th = (np.asarray(p) + 1) * np.pi / 4
    return np.stack([mono * np.cos(th), mono * np.sin(th)], axis=1)


def to_stereo(x):
    return x if x.ndim == 2 else np.stack([x, x], axis=1)


def unit_peak(x):
    """scale to peak 1. modal() responses grow with the contact pulse's width (a resonator integrates the pulse), so
    components are balanced on their peaks, never on raw modal output."""
    m = np.abs(x).max()
    return x / m if m > 0 else x


def peak_norm(x, dbfs=-3.0):
    m = np.abs(x).max()
    return x * (10 ** (dbfs / 20) / m) if m > 0 else x


# ----------------------------------------------------------------------------- loudness (ITU-R BS.1770-4)
_K1 = ([1.53512485958697, -2.69169618940638, 1.19839281085285], [1.0, -1.69065929318241, 0.73248077421585])
_K2 = ([1.0, -2.0, 1.0], [1.0, -1.99004745483398, 0.99007225036621])


def kweight(x):
    y = lfilter(_K1[0], _K1[1], x, axis=0)
    return lfilter(_K2[0], _K2[1], y, axis=0)


def _block_power(x, win=0.4, hop=0.1):
    x = x if x.ndim == 2 else x[:, None]
    z = kweight(x) ** 2
    zs = z.sum(1)
    w, h = int(win * SR), int(hop * SR)
    if len(zs) < w:
        return np.array([zs.mean()]) if len(zs) else np.array([0.0])
    c = np.concatenate([[0], np.cumsum(zs)])
    starts = np.arange(0, len(zs) - w + 1, h)
    return (c[starts + w] - c[starts]) / w


def lufs_integrated(x):
    p = _block_power(x)
    l = -0.691 + 10 * np.log10(p + 1e-20)
    g = p[l > -70]
    if len(g) == 0:
        return -120.0
    rel = -0.691 + 10 * np.log10(g.mean()) - 10
    g2 = p[(l > -70) & (l > rel)]
    return float(-0.691 + 10 * np.log10(g2.mean() + 1e-20))


def lufs_momentary_max(x):
    p = _block_power(x)
    return float(-0.691 + 10 * np.log10(p.max() + 1e-20))


def lufs_short_series(x, hop=0.1):
    p = _block_power(x, 3.0, hop)
    return -0.691 + 10 * np.log10(p + 1e-20)


# ----------------------------------------------------------------------------- spectral-shaped noise
def shaped_noise(dur, mag_fn, seed, ch=1, nfft=2048, hop=512, loopable=False):
    """Gaussian noise whose STFT magnitude follows mag_fn(t_frames[:,None], f[None,:]) -> (frames, bins).
    Channels are independent noise (decorrelated stereo) with the same envelope."""
    r = rng(seed)
    n = int(round(dur * SR))
    lead = nfft  # discard the first nfft output samples (incomplete overlap-add at the edges)
    nfr = (n + 2 * lead) // hop + 2
    f = np.fft.rfftfreq(nfft, 1 / SR)
    tf = (np.arange(nfr) * hop - lead) / SR
    M = np.broadcast_to(mag_fn(tf[:, None], f[None, :]), (nfr, len(f)))   # mag_fn may ignore t
    outs = []
    for c in range(ch):
        Zr = (r.standard_normal(M.shape) + 1j * r.standard_normal(M.shape)) * M
        with warnings.catch_warnings():   # NOLA warns about the edge samples we discard below
            warnings.simplefilter("ignore", UserWarning)
            _, y = istft(Zr.T, SR, nperseg=nfft, noverlap=nfft - hop, boundary=False)
        y = y[lead:lead + n]
        y = y if len(y) >= n else np.pad(y, (0, n - len(y)))
        outs.append(y)
    y = outs[0] if ch == 1 else np.stack(outs, axis=1)
    return y


def smooth_random(t, rate_hz, seed, lo=0.0, hi=1.0):
    """smooth random curve (sum of a few sines with random phases) mapped to [lo, hi]."""
    r = rng(seed)
    v = np.zeros_like(t, dtype=float)
    for k in range(4):
        fr = rate_hz * (0.5 + r.random() * 1.2) * (k + 1) ** 0.7
        v += np.sin(2 * np.pi * fr * t + r.random() * 6.283) / (k + 1)
    v = (v - v.min()) / (v.max() - v.min() + 1e-12)
    return lo + (hi - lo) * v


def loop_seamless(x, xfade=1.0):
    """make x loopable: crossfade its last xfade seconds into its start (equal-power). Returns len - xfade."""
    n = int(xfade * SR)
    th = np.linspace(0, np.pi / 2, n)
    a, b = np.sin(th), np.cos(th)
    if x.ndim == 2:
        a, b = a[:, None], b[:, None]
    y = x[:-n].copy()
    y[:n] = x[:n] * a + x[-n:] * b
    return y


# ----------------------------------------------------------------------------- resonators / modal synthesis
def resonator(x, f, t60, gain=1.0):
    """2-pole resonator with impulse response r^n sin(w n) (peak ~1)."""
    r = np.exp(-6.9078 / (t60 * SR))
    w = 2 * np.pi * f / SR
    return gain * lfilter([0.0, r * np.sin(w)], [1.0, -2 * r * np.cos(w), r * r], x)


def modal(exc, freqs, t60s, amps):
    y = np.zeros(len(exc))
    for f, t, a in zip(freqs, t60s, amps):
        if f < SR / 2 * 0.95:
            y += resonator(exc, f, t, a)
    return y


def contact_pulse(dur, tau, n_total=None, noise_amt=0.0, seed=0):
    """impact force: raised-cosine pulse of width tau (hard ~0.2 ms, soft ~3 ms) + optional rough noise."""
    n = int(round(dur * SR)) if n_total is None else n_total
    x = np.zeros(n)
    w = max(int(tau * SR), 2)
    x[:w] = 0.5 - 0.5 * np.cos(np.linspace(0, 2 * np.pi, w))
    if noise_amt > 0:
        e = np.exp(-np.arange(n) / (tau * SR * 3 + 1))
        x += noise_amt * rng(seed).standard_normal(n) * e
    return x


# ----------------------------------------------------------------------------- reverbs (generated IRs)
def make_ir(rt60=0.5, dur=None, predelay=0.004, hf_ratio=0.5, lf_ratio=1.1, early=8, early_span=0.035,
            ch=2, seed=1, density_build=0.01, bright=1.0):
    """Synthetic reverb IR: band-split decaying noise (frequency-dependent RT60) + sparse early reflections."""
    r = rng(seed)
    dur = dur or rt60 * 1.4
    n = int(dur * SR)
    t = np.arange(n) / SR
    bands = [(20, 300, rt60 * lf_ratio), (300, 2000, rt60), (2000, 6000, rt60 * (0.5 + 0.5 * hf_ratio)),
             (6000, 20000, rt60 * hf_ratio)]
    ir = np.zeros((n, ch))
    for c in range(ch):
        tail = np.zeros(n)
        nz = r.standard_normal(n)
        for lo, hi, t60 in bands:
            tail += bp(nz, lo, min(hi, 23000), 2) * np.exp(-6.9078 * t / t60) * (bright if lo >= 2000 else 1.0)
        build = 1 - np.exp(-t / max(density_build, 1e-4))
        tail *= build
        er = np.zeros(n)
        for k in range(early):
            d = predelay + r.random() * early_span
            i = int(d * SR)
            if i < n:
                er[i] += (r.random() * 0.6 + 0.4) * (1 if r.random() > 0.5 else -1) * np.exp(-d / (rt60 / 6.9))
        er = lp(er, 7000, 2)
        pd = int(predelay * SR)
        tail = np.concatenate([np.zeros(pd), tail[:n - pd]])
        x = tail / (np.sqrt((tail ** 2).sum()) + 1e-12) + 0.5 * er / (np.sqrt((er ** 2).sum()) + 1e-12)
        ir[:, c] = x / np.sqrt((x ** 2).sum())
    return ir if ch == 2 else ir[:, 0]


IRS = {}


def ir_preset(name):
    if name in IRS:
        return IRS[name]
    p = {
        # small Japanese entryway (genkan): plaster walls, wooden step, concrete floor
        "genkan": dict(rt60=0.45, predelay=0.003, hf_ratio=0.45, early=10, early_span=0.02, seed=11),
        # outdoor near a house wall / street
        "street": dict(rt60=0.35, predelay=0.012, hf_ratio=0.4, early=4, early_span=0.05, seed=12),
        # far outdoor (valley, town on a slope): long diffuse, dark
        "far": dict(rt60=2.6, predelay=0.04, hf_ratio=0.25, early=6, early_span=0.15, seed=13, density_build=0.06),
        # train carriage: small, reflective
        "train": dict(rt60=0.3, predelay=0.002, hf_ratio=0.5, early=12, early_span=0.012, seed=14),
        # plate (for UI chime / beeps, gentle)
        "plate": dict(rt60=1.6, predelay=0.001, hf_ratio=0.75, early=0, seed=15, density_build=0.004, bright=1.2),
        # veranda at dusk: open, slightly reflective
        "veranda": dict(rt60=0.8, predelay=0.02, hf_ratio=0.35, early=5, early_span=0.06, seed=16),
    }[name]
    IRS[name] = make_ir(**p)
    return IRS[name]


def reverb(x, preset, wet=0.25, dry=1.0):
    ir = ir_preset(preset)
    xs = to_stereo(x)
    y = np.stack([fftconvolve(xs[:, c], ir[:, c])[:len(xs)] for c in range(2)], axis=1)
    return dry * xs + wet * y


def tail_pad(x, sec):
    pad = np.zeros((int(sec * SR),) + x.shape[1:])
    return np.concatenate([x, pad], axis=0)


def distance(x, metres, ref=1.0):
    """air absorption + level falloff, as a crude low-pass by distance (1/r handled by caller's gain)."""
    fc = float(np.clip(16000 / (1 + metres / 40.0), 1800, 16000))
    return lp(x, fc, 2)


# ----------------------------------------------------------------------------- tones
def tone(freq_traj, amp_env, harmonics=(1.0,), phase0=0.0):
    ph = 2 * np.pi * np.cumsum(freq_traj) / SR + phase0
    y = np.zeros(len(freq_traj))
    for k, a in enumerate(harmonics):
        if a:
            y += a * np.sin((k + 1) * ph)
    return y * amp_env


def soft_square(freq_traj, amp_env, n_odd=5, roll=1.6):
    """band-limited square-ish (odd harmonics with steeper roll-off = rounder, 'cute' beeper)."""
    h = [0.0] * (2 * n_odd)
    for k in range(n_odd):
        h[2 * k] = 1.0 / (2 * k + 1) ** roll
    return tone(freq_traj, amp_env, h)


# ============================================================================= RECIPES
# Each returns a numpy array (mono (n,) or stereo (n, 2)) at SR. Levels are normalised by the caller.

def clock_tick(var=0, tock=False):
    """Wooden table clock: escapement tooth hits the pallet (tiny metal modes) twice (drop + lock, 2-5 ms apart),
    the wooden case radiates its few heavily damped modes. 'tock' is ~9 % lower with a softer case response."""
    r = rng(100 + var * 2 + int(tock))
    n = int(0.09 * SR)
    sc = 0.91 if tock else 1.0
    y = np.zeros(n)
    for k, (dt, a) in enumerate([(0.0, 1.0), (0.0025 + r.random() * 0.002, 0.45)]):
        exc = contact_pulse(0, 0.00012, n_total=n)
        exc = np.roll(exc, int(dt * SR))
        exc[:int(dt * SR)] = 0
        metal = modal(exc, [f * sc * (1 + 0.02 * r.standard_normal()) for f in (3150, 4720, 6380, 8930)],
                      [0.018, 0.012, 0.009, 0.006], [0.5, 0.35, 0.25, 0.12])
        wood = modal(exc, [f * sc * (1 + 0.03 * r.standard_normal()) for f in (430, 790, 1340, 2150, 2900)],
                     [0.022, 0.018, 0.014, 0.010, 0.008], [0.6, 0.8, 0.55, 0.4, 0.2])
        y += a * (metal * 0.8 + wood * (0.8 if tock else 1.0))
    click = hp(rng(7 + var).standard_normal(n) * env_exp(n, 0.002), 2500, 2) * 0.15
    return fade(y + click, 0.0002, 0.02)


def clock_accel(dur=11.0, i0=1.0, i1=0.12, t_hold_end=10.4, seed=5):
    """tick-tock whose interval shrinks exponentially from i0 to i1 over the shot (time-lapse), returns mono."""
    out = silence(dur + 0.2)
    t, k = 0.0, 0
    ticks = [clock_tick(v, False) for v in range(3)] + [clock_tick(v, True) for v in range(3)]
    times = []
    while t < dur:
        frac = min(t / t_hold_end, 1.0)
        interval = i0 * (i1 / i0) ** (frac ** 0.8)
        g = 1.0 - 0.25 * frac            # a little softer when blurred
        s = ticks[(k % 2) * 3 + (k // 2) % 3]
        place(out, s, t, g)
        times.append(round(t, 4))
        t += interval
        k += 1
    return out[:int(dur * SR)], times


def bird_chirp(f_start, f_end, dur, shape="down", harm=(1.0, 0.12, 0.03), vib=0.0, seed=0, amp_shape=None):
    n = int(dur * SR)
    u = np.linspace(0, 1, n)
    if shape == "down":
        f = f_start + (f_end - f_start) * u ** 0.7
    elif shape == "up":
        f = f_start + (f_end - f_start) * u ** 1.4
    elif shape == "updown":
        f = f_start + (f_end - f_start) * np.sin(np.pi * u)
    else:
        f = f_start + (f_end - f_start) * u
    if vib:
        f = f * (1 + vib * np.sin(2 * np.pi * (60 + 30 * rng(seed).random()) * u * dur))
    e = amp_shape(u) if amp_shape is not None else np.sin(np.pi * u) ** 0.8
    return tone(f, e, harm)


def songbird_phrase(seed, n_el=None):
    """small passerine phrase (sparrow / tit-like): 3-9 FM elements 25-140 ms, 2.5-7 kHz, irregular gaps."""
    r = rng(seed)
    n_el = n_el or r.integers(3, 9)
    parts = []
    base = 2800 + r.random() * 2500
    for i in range(n_el):
        kind = r.choice(["down", "up", "updown", "trill"])
        d = 0.025 + r.random() * 0.11
        if kind == "trill":
            sub = []
            for _ in range(r.integers(3, 7)):
                sub.append(bird_chirp(base * 1.5, base * 1.05, 0.022, "down", seed=r.integers(1e6)))
                sub.append(silence(0.012))
            el = np.concatenate(sub)
        else:
            f0 = base * (0.8 + r.random() * 0.9)
            f1 = f0 * (0.55 + r.random() * 0.9)
            el = bird_chirp(f0, f1, d, kind, vib=0.004 * r.random(), seed=r.integers(1e6))
        parts.append(el * (0.6 + 0.4 * r.random()))
        parts.append(silence(0.02 + r.random() * 0.09))
    return fade(np.concatenate(parts), 0.001, 0.005)


def mejiro_call(var=0):
    """Japanese white-eye contact call 'chii': thin 5.5-7 kHz note, 40-80 ms, slight down-up bend, 1-3 times."""
    r = rng(300 + var)
    reps = [1, 2, 3, 2][var % 4]
    parts = []
    for i in range(reps):
        d = 0.045 + r.random() * 0.035
        f0 = 6600 + r.random() * 500
        n = int(d * SR)
        u = np.linspace(0, 1, n)
        f = f0 * (1 - 0.10 * u + 0.06 * u ** 3) * (1 + 0.006 * np.sin(2 * np.pi * 85 * u * d))
        e = np.sin(np.pi * u ** 0.6) ** 1.2
        parts.append(tone(f, e, (1.0, 0.06)))
        parts.append(silence(0.05 + r.random() * 0.05))
    return fade(np.concatenate(parts), 0.001, 0.005)


def mejiro_warble(dur=0.9, seed=310):
    """white-eye song: fast high twitter, notes 15-40 ms between 4.2 and 7.2 kHz."""
    r = rng(seed)
    parts, t = [], 0.0
    while t < dur:
        d = 0.015 + r.random() * 0.03
        f0 = 4300 + r.random() * 2800
        f1 = f0 * (0.75 + r.random() * 0.5)
        parts.append(bird_chirp(f0, f1, d, r.choice(["down", "up", "updown"]), harm=(1.0, 0.05), seed=r.integers(1e6)))
        g = 0.006 + r.random() * 0.02
        parts.append(silence(g))
        t += d + g
    e = np.concatenate(parts)
    u = np.linspace(0, 1, len(e))
    return fade(e * (0.6 + 0.4 * np.sin(np.pi * u)), 0.002, 0.01)


def swallow_twitter(seed=400, dur=1.3):
    """barn swallow twitter: varied 20-60 ms notes 2.5-7 kHz, ending with a dry rattle (pulses at ~70 Hz)."""
    r = rng(seed)
    parts, t = [], 0.0
    while t < dur * 0.72:
        d = 0.02 + r.random() * 0.045
        f0 = 2600 + r.random() * 4200
        f1 = f0 * (0.6 + r.random() * 0.8)
        parts.append(bird_chirp(f0, f1, d, r.choice(["down", "up", "updown"]), harm=(1, 0.15, 0.04),
                                vib=0.01 * r.random(), seed=r.integers(1e6)) * (0.5 + 0.5 * r.random()))
        g = 0.008 + r.random() * 0.035
        parts.append(silence(g))
        t += d + g
    # rattle "zzrr"
    nr = int(0.28 * SR)
    u = np.arange(nr) / SR
    car = np.sin(2 * np.pi * 4100 * u) + 0.4 * np.sin(2 * np.pi * 6300 * u)
    am = (0.5 + 0.5 * np.sign(np.sin(2 * np.pi * 72 * u))) * np.exp(-((u - 0.14) / 0.1) ** 2)
    parts.append(lp(car * am, 9000, 2) * 0.5)
    return fade(np.concatenate(parts), 0.002, 0.01)


def flyby(mono, p0=-0.9, p1=0.9, doppler=0.03, dist0=6.0, dist_min=2.0):
    """move a mono call across the stereo field with a gentle doppler (resample by a time-varying rate)."""
    n = len(mono)
    u = np.linspace(0, 1, n)
    rate = 1 + doppler * (0.5 - u) * 2          # higher pitch approaching, lower leaving
    pos = np.cumsum(rate)
    pos = pos / pos[-1] * (n - 1)
    y = np.interp(pos, np.arange(n), mono)
    g = 1.0 / np.sqrt(1 + ((u - 0.5) * 2 * dist0 / dist_min) ** 2)
    return pan(y * g, p0 + (p1 - p0) * u)


def crow_caw(seed=500, n_caws=2):
    """large-billed crow 'kaa': harsh harmonic call f0 ~520-640 Hz with jitter, noisy, falling at the end.
    Broad resonance at 1.1-1.6 kHz (not vowel-like formant pairs); far away (dark, reverberant)."""
    r = rng(seed)
    parts = []
    for i in range(n_caws):
        d = 0.32 + r.random() * 0.12
        n = int(d * SR)
        u = np.linspace(0, 1, n)
        f0 = (560 + r.random() * 80) * (1 + 0.06 * u - 0.22 * np.clip(u - 0.65, 0, 1) / 0.35)
        f0 = f0 * (1 + 0.02 * smooth_random(u * d, 35, r.integers(1e6), -1, 1))
        ph = 2 * np.pi * np.cumsum(f0) / SR
        y = np.zeros(n)
        for k in range(1, 14):
            y += np.sin(k * ph) / k ** 0.9
        y += 0.5 * r.standard_normal(n) * (0.6 + 0.4 * np.sin(ph))       # rasp locked to the pulse
        y = resonator(y, 1350 + r.random() * 200, 0.004, 1.0) + 0.3 * resonator(y, 2700, 0.003)
        e = np.clip(u / 0.08, 0, 1) * np.clip((1 - u) / 0.25, 0, 1) ** 0.7
        parts.append(y * e)
        parts.append(silence(0.28 + r.random() * 0.2))
    y = np.concatenate(parts)
    return fade(y / np.abs(y).max(), 0.002, 0.02)


def metal_footstep(var=0, surface="stone", hardness=1.0):
    """small hollow metal robot foot (round, ~3 kg) landing: low body thud, surface click/grit,
    sparse inharmonic ringing of the hollow leg, and a tiny secondary rattle of the body."""
    r = rng(600 + var * 7 + (0 if surface == "stone" else 1000))
    n = int(0.35 * SR)
    t = np.arange(n) / SR
    tau = 0.0009 / hardness if surface == "stone" else 0.0016 / hardness
    exc = contact_pulse(0, tau, n_total=n, noise_amt=0.15, seed=r.integers(1e6))
    thud_f = (115 if surface == "stone" else 160) * (1 + 0.08 * r.standard_normal())
    thud = np.sin(2 * np.pi * thud_f * t) * env_exp(n, 0.045 if surface == "stone" else 0.06) * np.clip(t / 0.002, 0, 1)
    ring_f = [f * (1 + 0.04 * r.standard_normal()) for f in (1180, 1930, 2870, 4310, 6650)]
    ring = modal(exc, ring_f, [0.09, 0.07, 0.05, 0.035, 0.02], [0.30, 0.22, 0.18, 0.10, 0.06])
    if surface == "stone":
        grit = hp(r.standard_normal(n), 3000, 2) * env_exp(n, 0.012) * 0.25
        knock = modal(exc, [620 * (1 + 0.05 * r.standard_normal()), 1550], [0.012, 0.008], [0.6, 0.3])
        surf = grit + knock
    else:   # wooden board: hollow body modes, little grit
        surf = modal(exc, [f * (1 + 0.04 * r.standard_normal()) for f in (240, 410, 690, 1150)],
                     [0.05, 0.04, 0.03, 0.02], [0.9, 0.7, 0.45, 0.25])
    y = 0.9 * thud + ring * 0.7 + surf
    # secondary rattle (body settles on the joint) 15-35 ms later
    dt = 0.015 + r.random() * 0.02
    sec = modal(contact_pulse(0, 0.0003, n_total=n), [2400 * (1 + 0.05 * r.standard_normal()), 3900], [0.03, 0.02], [0.25, 0.15])
    y += np.roll(sec, int(dt * SR)) * (0.5 + 0.4 * r.random())
    return fade(y, 0.0003, 0.05)


def run_step(var=0):
    """faster, harder step on a stone stair: heel-strike + toe click + short scuff."""
    r = rng(700 + var)
    a = metal_footstep(var + 20, "stone", hardness=1.6)
    n = len(a)
    toe = metal_footstep(var + 40, "stone", hardness=2.2) * 0.45
    y = a + np.roll(toe, int((0.045 + 0.02 * r.random()) * SR))
    scuff = bp(r.standard_normal(n), 1500, 7000, 2) * np.exp(-((np.arange(n) / SR - 0.09) / 0.03) ** 2) * 0.12
    return fade(y + scuff, 0.0003, 0.05)


def paper_crackle(dur, density, seed, lo=1200, hi=9000, body=0.3, cluster_env=None):
    """crumple/rustle: many micro-impulses (sheet buckling events) through paper modes + soft friction band."""
    r = rng(seed)
    n = int(dur * SR)
    t = np.arange(n) / SR
    rate = density * (cluster_env(t) if cluster_env is not None else np.ones(n))
    ev = r.random(n) < rate / SR
    imp = ev * r.standard_normal(n) * (0.3 + r.random(n))
    crack = bp(imp, lo, hi, 2)
    crack = crack + 0.5 * modal(imp, [2300, 3700, 5200], [0.004, 0.003, 0.002], [0.3, 0.2, 0.15])
    fric = bp(r.standard_normal(n), 400, 2500, 2) * (rate / (rate.max() + 1e-9)) * body * 0.05
    return crack + fric


def paper_bag_rustle(dur=3.5, step_times=None, seed=800):
    step_times = step_times if step_times is not None else np.arange(0.1, dur, 0.5)

    def cl(t):
        e = np.full_like(t, 0.08)
        for s in step_times:
            e += np.exp(-((t - s - 0.06) / 0.07) ** 2) * 1.0
        return e
    return fade(paper_crackle(dur, 900, seed, 900, 8000, body=1.0, cluster_env=cl), 0.01, 0.1)


def stick_slip(dur, rate_traj, res_freqs, res_t60, seed, jitter=0.15, amps=None):
    """friction creak: impulse train whose rate follows rate_traj (Hz), with jitter, through resonances."""
    r = rng(seed)
    n = int(dur * SR)
    rt = np.interp(np.arange(n) / SR, np.linspace(0, dur, len(rate_traj)), rate_traj)
    ph = np.cumsum(rt / SR * (1 + jitter * r.standard_normal(n) * 0.3))
    imp = np.diff(np.floor(ph), prepend=0) * (0.6 + 0.8 * r.random(n))
    amps = amps or [1.0] * len(res_freqs)
    y = modal(imp, res_freqs, [res_t60] * len(res_freqs), amps)
    return y


def hinge_creak(dur=0.55, seed=900, pitch=1.0):
    u = np.linspace(0, 1, 40)
    rate = (55 + 140 * np.sin(np.pi * u) ** 1.5 + 30 * np.sin(7 * u)) * pitch
    y = stick_slip(dur, rate, [740 * pitch, 1180 * pitch, 1890 * pitch, 2650 * pitch], 0.03, seed, amps=[1, 0.8, 0.5, 0.3])
    n = len(y)
    e = np.sin(np.pi * np.linspace(0, 1, n)) ** 0.6
    return fade(y * e, 0.01, 0.03)


def sheet_metal_clank(var=0, strength=1.0):
    """thin sheet-metal mailbox lid hitting the box: dense inharmonic modes, medium decay."""
    r = rng(950 + var)
    n = int(0.6 * SR)
    exc = contact_pulse(0, 0.0004, n_total=n, noise_amt=0.2, seed=r.integers(1e6))
    fr = [f * (1 + 0.03 * r.standard_normal()) for f in (680, 1270, 1840, 2230, 3410, 4120, 5090, 6900)]
    y = modal(exc, fr, [0.25, 0.2, 0.16, 0.14, 0.1, 0.08, 0.06, 0.04], [0.5, 0.45, 0.35, 0.3, 0.22, 0.18, 0.12, 0.08])
    sec = np.roll(modal(contact_pulse(0, 0.0003, n_total=n), fr[2:6], [0.1] * 4, [0.15] * 4), int(0.022 * SR))
    return fade((y + sec * 0.6) * strength, 0.0003, 0.1)


def mailbox_open(seed=960):
    """flip-lid creak (0.5 s) then the lid's light clank against the box."""
    cr = hinge_creak(0.5, seed, 1.15)
    cl = sheet_metal_clank(0, 0.6)
    y = np.zeros(int(1.2 * SR))
    place(y, cr, 0.0, 0.8)
    place(y, cl, 0.47, 1.0)
    return fade(y, 0.005, 0.1)


def paper_slip(seed=1000, dur=0.45):
    """thin slip drawn out of a slot: smooth friction hiss + a few flutters at the end."""
    r = rng(seed)
    n = int(dur * SR)
    t = np.arange(n) / SR
    fr = bp(r.standard_normal(n), 2000, 9000, 2) * np.sin(np.pi * t / dur) ** 1.5 * 0.35
    fl = paper_crackle(dur, 260, seed + 1, 1500, 9000, 0.0, cluster_env=lambda tt: np.exp(-((tt - dur * 0.8) / 0.08) ** 2))
    return fade(fr + fl * 0.8, 0.01, 0.05)


def robot_beep(notes, durs, gaps, glide_last=0.0, vib_last=0.0, roll=1.8, att=0.006):
    """old appliance beeper: soft square-ish tones (odd harmonics, steep roll-off), plain envelopes.
    No formants, no syllable-rate AM -> reads as a device, not a voice."""
    parts = []
    for i, (f, d, g) in enumerate(zip(notes, durs, gaps)):
        n = int(d * SR)
        u = np.linspace(0, 1, n)
        fr = np.full(n, float(f))
        if i == len(notes) - 1:
            fr = f * 2 ** (glide_last * u ** 1.5 / 12)
            if vib_last:
                fr *= 1 + vib_last * np.sin(2 * np.pi * 6.0 * u * d)
        e = env_ar(n, att, d * 0.9, 0.6) * np.clip((1 - u) / 0.12, 0, 1)
        parts.append(soft_square(fr, e, 4, roll))
        parts.append(silence(g))
    y = np.concatenate(parts)
    return lp(y, 7000, 2)


def sad_beep():
    """E6 -> C6 -> A5, the last one sagging 2 semitones: 'pi-po-pooo...' (descending, small)."""
    return fade(robot_beep([1318.5, 1046.5, 880.0], [0.11, 0.11, 0.42], [0.05, 0.06, 0.05], glide_last=-2.0, vib_last=0.004), 0.002, 0.08)


def happy_beep():
    """C6 E6 G6 + short C7: 'pi-ro-ri' rising major arpeggio, bright and short."""
    return fade(robot_beep([1046.5, 1318.5, 1568.0, 2093.0], [0.075, 0.075, 0.09, 0.16], [0.02, 0.02, 0.025, 0.04],
                           glide_last=0.3, vib_last=0.006, roll=1.6), 0.002, 0.06)


def peck_glass(var=0):
    """beak tapping a phone's glass: very short hard contact, glass/frame modes 3-9 kHz, tiny low body knock."""
    r = rng(1100 + var)
    n = int(0.08 * SR)
    exc = contact_pulse(0, 0.00008, n_total=n)
    y = modal(exc, [f * (1 + 0.04 * r.standard_normal()) for f in (3100, 4600, 6200, 8400)], [0.012, 0.009, 0.007, 0.005], [0.5, 0.4, 0.3, 0.15])
    y += modal(contact_pulse(0, 0.0006, n_total=n), [330 * (1 + 0.1 * r.standard_normal()), 900], [0.02, 0.012], [0.25, 0.12])
    return fade(y, 0.0001, 0.02)


def peck_sequence(times=(0.0, 0.16, 0.31), seed=0):
    y = silence(max(times) + 0.15)
    for i, tt in enumerate(times):
        place(y, peck_glass(i + seed * 3), tt, 1.0 - 0.15 * i)
    return y


def screen_wake():
    """soft 'screen on' glow: one rounded tone (E5 + quiet octave and fifth-above partial), 40 ms attack,
    0.9 s decay, with a faint breathy swell. Single note -> not a notification melody."""
    n = int(1.3 * SR)
    t = np.arange(n) / SR
    e = np.clip(t / 0.04, 0, 1) ** 1.5 * np.exp(-t / 0.35)
    y = tone(np.full(n, 659.25), e, (1.0, 0.28, 0.0, 0.08))
    air = bp(rng(1200).standard_normal(n), 1500, 6000, 2) * np.clip(t / 0.08, 0, 1) * np.exp(-t / 0.15) * 0.05
    return fade(y + air, 0.001, 0.2)


def power_up(dur=2.2, seed=1300):
    """old machine waking: mains-like buzz (sawtooth 40 -> 110 Hz with harmonics) swelling, a motor whine
    rising 1.8 -> 3.6 kHz, then a relay clack at ~1.65 s and a short settle."""
    r = rng(seed)
    n = int(dur * SR)
    t = np.arange(n) / SR
    u = np.clip(t / 1.6, 0, 1)
    f0 = 40 + 70 * u ** 1.8
    h = [1.0 / k for k in range(1, 16)]
    buzz = tone(f0, np.clip(t / 0.25, 0, 1) * (0.25 + 0.75 * u ** 1.2), h)
    buzz = lp(buzz, 1800, 2)
    whine = tone(1800 + 1800 * u ** 1.6, 0.18 * u ** 2 * np.exp(-np.clip(t - 1.65, 0, None) / 0.15), (1.0, 0.2))
    grit = bp(r.standard_normal(n), 300, 3000, 2) * 0.05 * u
    y = buzz * np.exp(-np.clip(t - 1.7, 0, None) / 0.25) + whine + grit
    relay = modal(contact_pulse(0, 0.00015, n_total=int(0.2 * SR)), [2200, 3600, 5100, 7300], [0.03, 0.02, 0.015, 0.01], [0.6, 0.4, 0.3, 0.2])
    place(y, relay, 1.65, 1.2)
    hum_after = tone(np.full(n, 110.0), 0.12 * np.clip((t - 1.68) / 0.05, 0, 1) * np.exp(-np.clip(t - 1.7, 0, None) / 0.6), (1, 0.4, 0.2))
    return fade(y + hum_after, 0.02, 0.15)


def servo_whirr(dur=0.5, f0=170, f1=260, seed=1400):
    """small geared DC servo: motor buzz with gear-mesh harmonics, pitch following load."""
    r = rng(seed)
    n = int(dur * SR)
    u = np.linspace(0, 1, n)
    f = f0 + (f1 - f0) * np.sin(np.pi * u * 0.9)
    y = tone(f * (1 + 0.01 * r.standard_normal(n).cumsum() / np.sqrt(n)), np.sin(np.pi * u) ** 0.5, [1 / k ** 1.2 for k in range(1, 12)])
    gear = tone(f * 9.0, 0.15 * np.sin(np.pi * u), (1.0, 0.3))
    y = bp(y + gear, 120, 6000, 2)
    return fade(y, 0.01, 0.04)


def joint_creak(dur=0.8, seed=1500, pitch=1.0):
    u = np.linspace(0, 1, 30)
    rate = (35 + 80 * np.sin(np.pi * u) ** 2 + 15 * np.sin(11 * u)) * pitch
    y = stick_slip(dur, rate, [380 * pitch, 610 * pitch, 905 * pitch, 1320 * pitch], 0.05, seed, amps=[1, 0.9, 0.6, 0.35])
    e = np.sin(np.pi * np.linspace(0, 1, len(y))) ** 0.7
    return fade(y * e, 0.02, 0.05)


def debris_fall(dur=2.6, seed=1600):
    """moss clumps, soil grains, dry leaves and dust sliding off a body: dense grains first, then trickles."""
    r = rng(seed)
    n = int(dur * SR)
    t = np.arange(n) / SR
    dens = 2200 * np.exp(-t / 0.7) + 120
    ev = r.random(n) < dens / SR
    imp = ev * r.standard_normal(n) * (0.2 + r.random(n))
    grains = bp(imp, 1000, 6000, 2) * 0.6
    leaves = paper_crackle(dur, 140, seed + 1, 1800, 7000, 0.0, cluster_env=lambda tt: np.exp(-tt / 1.2) + 0.1) * 0.5
    thuds = np.zeros(n)
    for k in range(7):
        tt = 0.05 + (r.random() ** 1.5) * (dur - 0.4)
        m = int(0.12 * SR)
        tm = np.arange(m) / SR
        th = np.sin(2 * np.pi * (110 + 90 * r.random()) * tm) * np.exp(-tm / 0.025)
        th += bp(r.standard_normal(m), 300, 1500, 2) * np.exp(-tm / 0.015) * 0.6
        place(thuds, th * (0.5 + 0.5 * r.random()), tt)
    return fade(grains + leaves + thuds * 0.7, 0.005, 0.2)


def wing_beats(n_beats=14, rate=13.0, seed=1700, decay=0.9):
    r = rng(seed)
    dur = n_beats / rate + 0.2
    y = silence(dur)
    for k in range(n_beats):
        m = int(0.06 * SR)
        tm = np.arange(m) / SR
        b = bp(r.standard_normal(m), 250, 1800, 2) * np.sin(np.pi * tm / 0.06) ** 2
        b += 0.3 * bp(r.standard_normal(m), 2000, 5000, 2) * np.sin(np.pi * tm / 0.06) ** 4
        place(y, b * decay ** k * (0.8 + 0.4 * r.random()), k / rate * (1 + 0.05 * r.standard_normal()))
    return y


def flock_takeoff(n_birds=7, seed=1750, dur=3.0):
    r = rng(seed)
    out = silence(dur, 2)
    for i in range(n_birds):
        wb = wing_beats(int(14 + r.integers(0, 10)), 11 + r.random() * 5, seed + i, 0.9 + 0.06 * r.random())
        p0 = r.uniform(-0.6, 0.6)
        p1 = p0 + r.uniform(-0.6, 0.6)
        st = pan(wb, np.linspace(p0, np.clip(p1, -1, 1), len(wb)))
        place(out, st, r.random() * 0.35, 0.5 + 0.5 * r.random())
    return fade(out, 0.005, 0.3)


def sliding_door(speed="slam", seed=1800):
    """wooden sliding door with patterned glass: roller rumble (150-600 Hz band noise, 30-60 Hz irregular AM),
    glass panes rattling in the frame (glass ticks 2-5 kHz), wood-on-wood end stop (thump + knock modes),
    a burst of glass rattle after the stop. speed: 'slam' (0.42 s travel) or 'gentle' (1.1 s, soft stop)."""
    r = rng(seed)
    travel = 0.42 if speed == "slam" else 1.1
    tail = 0.7
    n = int((travel + tail) * SR)
    t = np.arange(n) / SR
    m = t < travel
    u = np.clip(t / travel, 0, 1)
    vel = np.sin(np.pi * np.clip(u, 0, 1) ** (0.6 if speed == "slam" else 1.0)) ** 0.7 * m
    am = 0.55 + 0.45 * smooth_random(t, 40 if speed == "slam" else 22, r.integers(1e6), -1, 1)
    roll = bp(r.standard_normal(n), 150, 650, 2) * vel * am
    roll += 0.4 * bp(r.standard_normal(n), 700, 2500, 2) * vel * am ** 2
    # roller on rail joints: periodic small bumps
    bumps = np.zeros(n)
    bump_rate = 16 if speed == "slam" else 7
    for k in range(int(travel * bump_rate)):
        i = int((k / bump_rate + 0.01 * r.random()) * SR)
        if i < n:
            bumps[i] = 0.4 + 0.6 * r.random()
    roll += modal(bumps, [260, 480], [0.02, 0.015], [0.5, 0.3]) * 0.6
    # glass rattle during travel
    gl_ev = (r.random(n) < (120 if speed == "slam" else 40) * vel / SR) * r.standard_normal(n)
    glass_modes = [2350, 3180, 4070, 5230]
    glass = modal(gl_ev, glass_modes, [0.01, 0.008, 0.006, 0.005], [0.4, 0.35, 0.25, 0.2])
    # "garari": the rolling rattle carries the sound; the end stop is a short accent, not a bomb
    y = roll * (3.2 if speed == "slam" else 2.2) + glass * (1.6 if speed == "slam" else 1.0)
    # end stop
    stop_t = travel - 0.005
    if speed == "slam":
        nn = int(0.6 * SR)
        exc = contact_pulse(0, 0.0028, n_total=nn, noise_amt=0.25, seed=r.integers(1e6))
        thump = modal(exc, [95, 180, 330, 520, 810, 1270], [0.07, 0.06, 0.05, 0.045, 0.035, 0.03], [0.5, 0.6, 0.7, 0.6, 0.45, 0.3])
        rat_ev = (r.random(nn) < 900 * np.exp(-np.arange(nn) / (0.09 * SR)) / SR) * r.standard_normal(nn)
        rattle = modal(rat_ev, glass_modes, [0.012, 0.01, 0.008, 0.006], [0.5, 0.4, 0.3, 0.25])
        place(y, np.tanh(thump * 1.2) * 0.9 + rattle * 1.6, stop_t)
    else:
        nn = int(0.4 * SR)
        exc = contact_pulse(0, 0.003, n_total=nn)
        place(y, modal(exc, [140, 300, 560], [0.05, 0.04, 0.03], [0.6, 0.4, 0.25]) * 0.5, stop_t)
    return fade(y, 0.004, 0.15)


def wind_gust(dur=2.2, seed=1900):
    """gust: band of noise sweeping 300 -> 2000 Hz centre as it swells, then relaxing."""
    def mag(tf, f):
        u = np.clip(tf / dur, 0, 1)
        fc = 300 + 1700 * np.sin(np.pi * np.clip(u / 0.75, 0, 1) / 2) ** 2 * (1 - 0.4 * np.clip((u - 0.75) / 0.25, 0, 1))
        a = np.sin(np.pi * np.clip(u, 0, 1)) ** 1.3
        return a * np.exp(-0.5 * (np.log2((f + 1) / fc) / 1.1) ** 2) / np.sqrt(f + 50)
    y = shaped_noise(dur, mag, seed, ch=2)
    return fade(y, 0.05, 0.2)


def box_set_down(var=0, weight=1.0):
    """cardboard box placed on stone: hollow box 'boss' (100-180 Hz decaying mode + panel modes),
    a short paper slap and a tiny scuff."""
    r = rng(2000 + var)
    n = int(0.35 * SR)
    t = np.arange(n) / SR
    exc = contact_pulse(0, 0.004, n_total=n, noise_amt=0.3, seed=r.integers(1e6))
    body = modal(exc, [f * (1 + 0.06 * r.standard_normal()) for f in (125, 210, 340, 520)], [0.06, 0.045, 0.035, 0.025], [1.0, 0.7, 0.45, 0.3])
    slap = bp(r.standard_normal(n), 500, 2200, 2) * env_exp(n, 0.03) * 0.5
    scuff = bp(r.standard_normal(n), 1500, 5000, 2) * np.exp(-((t - 0.06) / 0.035) ** 2) * 0.12
    return fade((body + slap + scuff) * weight, 0.001, 0.05)


def box_handover(seed=2100):
    """box passed from a gloved hand to mittens: cardboard rub (0.25 s), mitten grip thump, tiny content shift."""
    r = rng(seed)
    n = int(0.9 * SR)
    t = np.arange(n) / SR
    rub = bp(r.standard_normal(n), 900, 4500, 2) * np.exp(-((t - 0.18) / 0.1) ** 2) * 0.25
    rub += paper_crackle(0.9, 140, seed + 1, 1500, 7000, 0.0, lambda tt: np.exp(-((tt - 0.2) / 0.12) ** 2)) * 0.3
    grip = modal(contact_pulse(0, 0.006, n_total=n), [150, 260, 410], [0.05, 0.04, 0.03], [1.0, 0.6, 0.3])
    y = rub.copy()
    place(y, grip * 0.8, 0.36)
    shift = modal(contact_pulse(0, 0.002, n_total=int(0.2 * SR)), [420, 780, 1300], [0.03, 0.02, 0.015], [0.3, 0.2, 0.1])
    place(y, shift, 0.5)
    return fade(y, 0.01, 0.1)


def intercom(seed=2200):
    """Japanese door chime 'pin-poon': plunger strikes two tone bars, E6 then C6 (~0.55 s apart).
    Bars: fundamental + free-bar partials (2.76x, 5.40x) with long decay; mechanical click at each strike."""
    n = int(2.9 * SR)
    y = np.zeros(n)
    for f, t0, a in [(1318.5, 0.0, 1.0), (1046.5, 0.55, 1.0)]:
        m = int(2.3 * SR)
        exc = contact_pulse(0, 0.0003, n_total=m)
        bar = modal(exc, [f, f * 2.756, f * 5.404, f * 0.5 * 1.002], [1.25, 0.45, 0.18, 0.6], [1.0, 0.22, 0.06, 0.05])
        click = modal(exc, [3300, 5100], [0.01, 0.006], [0.15, 0.1])
        place(y, (bar + click) * a, t0)
    return fade(y, 0.0005, 0.3)


def furin(var=0):
    """Edo glass wind-bell: the glass tongue strikes the rim 2-4 times as the paper strip swings;
    glass-bell partials (inharmonic) with long decay ~1.5 s."""
    r = rng(2300 + var)
    n = int(2.6 * SR)
    y = np.zeros(n)
    f0 = 2380 * (1 + 0.01 * var)
    parts = [f0, f0 * 2.32, f0 * 3.87, f0 * 0.71]
    t = 0.0
    for k in range(int(2 + r.integers(0, 3))):
        m = int(2.0 * SR)
        exc = contact_pulse(0, 0.00015, n_total=m)
        b = modal(exc, [p * (1 + 0.002 * r.standard_normal()) for p in parts], [1.6, 0.7, 0.35, 1.0], [1.0, 0.35, 0.15, 0.1])
        place(y, b * (0.9 ** k) * (0.6 + 0.4 * r.random()), t)
        t += 0.06 + r.random() * 0.12
    return fade(y, 0.0003, 0.4)


def westminster_far(phrases=1):
    """distant school chime: Westminster quarters E4 C4 D4 G3 (| G3 D4 E4 C4), a tubular-chime timbre
    (1, 2.0, 3.0, 4.16, 5.43 partials, long decay), ~0.95 s per note; low-passed and drowned in a long dark reverb."""
    E4, C4, D4, G3 = 329.63 * 2, 261.63 * 2, 293.66 * 2, 196.0 * 2      # an octave up, as school chimes usually are
    seq = [E4, C4, D4, G3] + ([G3, D4, E4, C4] if phrases > 1 else [])
    step = 0.95
    n = int((len(seq) * step + 3.5) * SR)
    y = np.zeros(n)
    for i, f in enumerate(seq):
        m = int(3.2 * SR)
        exc = contact_pulse(0, 0.0006, n_total=m)
        last = (i % 4 == 3)
        b = modal(exc, [f, f * 2.0, f * 3.01, f * 4.16, f * 5.43], [2.4 if last else 1.8, 1.4, 0.9, 0.6, 0.4], [1.0, 0.5, 0.25, 0.12, 0.06])
        place(y, b, i * step + (0.3 if (phrases > 1 and i >= 4) else 0.0))
    y = lp(y, 2400, 2)
    st = reverb(y, "far", wet=0.9, dry=0.35)
    return fade(st, 0.01, 0.8)


def minmin_phrase(seed=2400, dur=5.0):
    """ミンミンゼミ-like: tymbal buzz (pulse rate ~280 Hz) shaped by a moving abdominal resonance near 4-5 kHz,
    phrase = swell 'miiin' then 'min-min-min' at ~2.6 Hz, then a falling 'mii'. Additive synthesis."""
    r = rng(seed)
    n = int(dur * SR)
    t = np.arange(n) / SR
    rate = 280 + 15 * np.sin(2 * np.pi * 0.3 * t)
    ph = 2 * np.pi * np.cumsum(rate) / SR
    a_intro = np.clip(t / 0.9, 0, 1) ** 1.5
    pulses = 0.5 - 0.5 * np.cos(2 * np.pi * 2.6 * np.clip(t - 1.0, 0, None))
    body = np.where(t < 1.0, a_intro, 0.35 + 0.65 * pulses)
    end = np.clip((dur - t) / 0.8, 0, 1)
    amp = body * end
    fc = 4300 + 700 * np.where(t < 1.0, a_intro, pulses) - 500 * (1 - end)
    y = np.zeros(n)
    for k in range(8, 30):
        fk = k * rate
        g = np.exp(-0.5 * ((fk - fc) / 520) ** 2) + 0.12 * np.exp(-0.5 * ((fk - 2 * fc) / 900) ** 2)
        y += g * np.sin(k * ph)
    y *= amp
    y += 0.05 * bp(r.standard_normal(n), 3000, 9000, 2) * amp
    return fade(y, 0.02, 0.1)


def aburazemi_chorus(dur=12.0, seed=2500, n_ins=6, ch=2):
    """アブラゼミ-like 'jiiii' sizzle: band noise 2.5-7 kHz, irregular tymbal AM ~55-80 Hz, long swells; several insects."""
    r = rng(seed)
    n = int(dur * SR)
    t = np.arange(n) / SR
    out = np.zeros((n, ch))
    for i in range(n_ins):
        nz = bp(r.standard_normal(n), 2500 + 600 * r.random(), 7000, 2)
        am_rate = 55 + 25 * r.random()
        am = 0.55 + 0.45 * np.sin(2 * np.pi * am_rate * t + 2 * smooth_random(t, 3, r.integers(1e6), -1, 1))
        sw = smooth_random(t, 0.12 + 0.1 * r.random(), r.integers(1e6), 0.15, 1.0) ** 1.5
        x = nz * am * sw
        out += pan(x, r.uniform(-0.8, 0.8)) * (0.4 + 0.6 * r.random())
    return out


def higurashi(seed=2600, dur=5.5):
    """ヒグラシ-like 'kana-kana-kana': tonal pulses (~4.6 kHz falling to ~4.0 kHz), ~11 -> 7 per second,
    alternating strong/weak, the phrase fading as it slows. Metallic: weak inharmonic upper partial."""
    r = rng(seed)
    y = silence(dur)
    t, k = 0.15, 0
    while t < dur - 0.2:
        u = t / dur
        rate = 11 - 4 * u
        f = 4650 - 650 * u
        d = 0.055
        m = int(d * SR)
        uu = np.linspace(0, 1, m)
        fr = f * (1 + 0.04 * (1 - uu)) * (1 - 0.02 * uu)
        e = np.sin(np.pi * uu ** 0.5) ** 1.4
        p = tone(fr, e, (1.0, 0.0, 0.0)) + 0.18 * tone(fr * 2.13, e ** 2)
        a = (1.0 if k % 2 == 0 else 0.6) * (np.clip(t / 0.4, 0, 1)) * (1 - 0.75 * u)
        place(y, p * a, t)
        t += 1 / rate * (1 + 0.04 * r.standard_normal())
        k += 1
    return y


def suzumushi(seed=2700, dur=10.0, f=4450):
    """鈴虫 'riin': near-pure tone ~4.2-4.8 kHz with fine AM at the stridulation rate (~35 Hz), 0.3-0.5 s,
    repeated every 1.0-2.2 s."""
    r = rng(seed)
    y = silence(dur)
    t = r.random() * 0.8
    while t < dur - 0.6:
        d = 0.3 + 0.2 * r.random()
        m = int(d * SR)
        uu = np.arange(m) / SR
        e = np.clip(uu / 0.03, 0, 1) * np.clip((d - uu) / 0.12, 0, 1) * (0.75 + 0.25 * np.sin(2 * np.pi * 35 * uu))
        ff = f * (1 + 0.003 * np.sin(2 * np.pi * 4 * uu))
        place(y, tone(ff, e, (1.0, 0.04)), t, 0.7 + 0.3 * r.random())
        t += d + 0.7 + 1.2 * r.random()
    return y


def korogi(seed=2800, dur=10.0, f=4700):
    """エンマコオロギ-like: chirps of 3-6 pulses (pulse 14 ms, ~33 Hz) at ~4.7 kHz, a few per second."""
    r = rng(seed)
    y = silence(dur)
    t = r.random() * 0.5
    while t < dur - 0.4:
        npul = r.integers(3, 7)
        for k in range(npul):
            m = int(0.014 * SR)
            uu = np.linspace(0, 1, m)
            place(y, tone(np.full(m, f * (1 + 0.004 * k)), np.sin(np.pi * uu) ** 1.5, (1.0, 0.05)), t + k * 0.03)
        t += npul * 0.03 + 0.25 + 0.6 * r.random()
    return y


def train_interior(dur=12.0, seed=2900, joint_period=1.05, speed_kmh=55, with_joints=True):
    """local seaside train, inside: bogie pairs over rail joints ('ga-tan ... go-ton'), wheel/rail roar,
    low structure rumble, faint window rattle. Stereo bed."""
    r = rng(seed)
    n = int(dur * SR)
    t = np.arange(n) / SR

    def mag(tf, f):
        sway = 1 + 0.15 * np.sin(2 * np.pi * 0.37 * tf) + 0.08 * np.sin(2 * np.pi * 1.3 * tf)
        rumble = 1.6 * np.exp(-0.5 * (np.log2((f + 1) / 55) / 1.0) ** 2)
        roar = 0.45 * np.exp(-0.5 * (np.log2((f + 1) / 700) / 1.2) ** 2)
        hiss = 0.05 * np.exp(-0.5 * (np.log2((f + 1) / 3500) / 1.0) ** 2)
        return sway * (rumble + roar + hiss)
    bed = shaped_noise(dur, mag, seed, ch=2)
    joints = np.zeros(n)
    k = 0
    tt = 0.2
    axle_gap = 0.13
    while with_joints and tt < dur:
        for j, (dt, g, fthud) in enumerate([(0.0, 1.0, 72), (axle_gap, 0.85, 72), (0.52, 0.7, 64), (0.52 + axle_gap, 0.6, 64)]):
            ti = tt + dt
            m = int(0.22 * SR)
            tm = np.arange(m) / SR
            th = np.sin(2 * np.pi * fthud * tm) * np.exp(-tm / 0.05) * np.clip(tm / 0.003, 0, 1)
            th += 0.5 * bp(r.standard_normal(m), 180, 900, 2) * np.exp(-tm / 0.025)
            th += 0.12 * modal(contact_pulse(0, 0.0005, n_total=m), [1650, 2400], [0.03, 0.02], [0.5, 0.3])
            place(joints, th * g * (0.9 + 0.2 * r.random()), ti)
        tt += joint_period * (1 + 0.02 * r.standard_normal())
        k += 1
    rattle_ev = (r.random(n) < 25 / SR) * r.standard_normal(n)
    rattle = modal(rattle_ev, [2100, 2900, 3700], [0.012, 0.01, 0.008], [0.3, 0.25, 0.2])
    out = bed * 0.5 + pan(joints, 0.1) * 1.3 + pan(rattle, 0.5) * 0.4
    return out


def sea_waves(dur=24.0, seed=3000, period=7.0, far=True):
    """gentle shore waves from a distance: low wash swells every ~6-8 s and the fizz of retreating foam."""
    r = rng(seed)
    starts = []
    tt = r.random() * 2
    while tt < dur + period:
        starts.append(tt)
        tt += period * (0.85 + 0.3 * r.random())

    def env_at(tf):
        e = np.zeros_like(tf)
        fz = np.zeros_like(tf)
        for s in starts:
            x = tf - s
            xp = np.clip(x, 0, None)
            e += (xp / 2.2) ** 1.5 * np.exp(-(xp / 2.6) ** 2 * 1.2) * 1.6
            fz += np.where(x > 1.6, np.exp(-((x - 2.6) / 1.4) ** 2), 0)
        return e, fz

    def mag(tf, f):
        e, fz = env_at(tf)
        wash = (e + 0.08) * np.exp(-0.5 * (np.log2((f + 1) / 280) / 1.3) ** 2)
        foam = fz * 0.35 * np.exp(-0.5 * (np.log2((f + 1) / 3500) / 1.0) ** 2)
        return wash + foam
    y = shaped_noise(dur, mag, seed, ch=2)
    if far:
        y = lp(y, 5000, 2)
    return y


def wind_bed(dur, seed, lo=200, hi=900, gust_rate=0.15, strength=1.0, ch=2, whistle=False, leaves=0.0):
    """soft wind: pink-ish noise in a band whose centre and level drift slowly (0.1-0.3 Hz)."""
    def mag(tf, f):
        g = smooth_random(tf[:, 0], gust_rate, seed, 0.35, 1.0)[:, None]
        fc = np.sqrt(lo * hi) * (0.7 + 0.6 * g)
        bw = np.log2(hi / lo) / 2 + 0.4
        m = g ** 1.5 * np.exp(-0.5 * (np.log2((f + 1) / fc) / bw) ** 2) / np.sqrt(f + 30) * strength
        if whistle:
            fw = 750 + 450 * g
            m = m + 0.6 * g ** 3 * np.exp(-0.5 * ((f - fw) / 25) ** 2) / np.sqrt(fw)
        if leaves:
            m = m + leaves * g ** 2.5 * np.exp(-0.5 * (np.log2((f + 1) / 4200) / 0.8) ** 2) / np.sqrt(4200)
        return m
    return shaped_noise(dur, mag, seed, ch=ch)


def rain_roof(dur=20.0, seed=3100, window=False):
    """rain on a tiled roof (from inside): dense low roar < 4 kHz + individual drop ticks (30-80 /s) +
    occasional gutter drips (bubble chirp rising 1.2 -> 2.4 kHz). window=True: brighter close glass ticks."""
    r = rng(seed)
    n = int(dur * SR)
    t = np.arange(n) / SR

    def mag(tf, f):
        g = smooth_random(tf[:, 0], 0.05, seed + 1, 0.75, 1.0)[:, None]
        fcen = 2200 if window else 900
        return g * np.exp(-0.5 * (np.log2((f + 1) / fcen) / 1.4) ** 2) / np.sqrt(f + 100)
    roar = shaped_noise(dur, mag, seed, ch=2)
    out = roar * 1.0
    rate = 90 if window else 55
    for c in range(2):
        ev = (r.random(n) < rate / SR) * (r.random(n) ** 2)
        modes = [2600, 3900, 5600, 7400] if window else [1800, 2900, 4200]
        drops = modal(ev, [m * (1 + 0.05 * r.standard_normal()) for m in modes], [0.006, 0.005, 0.004, 0.003][:len(modes)], [0.6, 0.4, 0.25, 0.15][:len(modes)])
        out[:, c] += drops * (0.25 if window else 0.18)
    drip = np.zeros(n)
    tt = 0.5
    while tt < dur - 0.2:
        m = int(0.05 * SR)
        uu = np.arange(m) / SR
        f = 1200 + 1200 * (uu / 0.05) ** 0.8
        drip_s = tone(f, np.exp(-uu / 0.012) * np.clip(uu / 0.001, 0, 1))
        place(drip, drip_s * (0.5 + 0.5 * r.random()), tt)
        tt += 0.35 + r.random() * 1.1
    out += pan(drip, -0.3) * 0.12
    return out


def room_tone(dur, seed, level=1.0, hum=False, ch=2):
    """quiet house interior: very low broadband air + building rumble; optional faint 100 Hz lamp hum."""
    def mag(tf, f):
        return (0.5 * np.exp(-0.5 * (np.log2((f + 1) / 140) / 1.3) ** 2) + 0.25 * np.exp(-0.5 * (np.log2((f + 1) / 1100) / 1.7) ** 2)) / np.sqrt(f + 40)
    y = shaped_noise(dur, mag, seed, ch=ch) * level
    if hum:
        tt = tvec(dur)
        h = 0.0025 * (np.sin(2 * np.pi * 100 * tt) + 0.3 * np.sin(2 * np.pi * 200 * tt))
        y = y + (h[:, None] if ch == 2 else h)
    return y


def town_far(dur, seed, ch=2):
    """distant town hum on a slope: < 150 Hz traffic murmur, very low."""
    def mag(tf, f):
        g = smooth_random(tf[:, 0], 0.07, seed, 0.6, 1.0)[:, None]
        return g * np.exp(-0.5 * (np.log2((f + 1) / 75) / 1.0) ** 2) / np.sqrt(f + 20)
    return shaped_noise(dur, mag, seed, ch=ch)


def scatter_calls(dur, gen, n, seed, pan_range=0.8, far_m=40.0, lp_hz=None, gain_range=(0.4, 1.0), ch=2, t_window=None):
    """drop n calls from gen(k) at random times/pans into a stereo bed, with distance darkening."""
    r = rng(seed)
    out = silence(dur, ch)
    a, b = t_window or (0.0, dur)
    for k in range(n):
        c = gen(k)
        c = distance(c, far_m * (0.5 + r.random()))
        if lp_hz:
            c = lp(c, lp_hz, 2)
        tt = a + r.random() * max(b - a - len(c) / SR, 0.01)
        place(out, pan(c, r.uniform(-pan_range, pan_range)), tt, r.uniform(*gain_range))
    return out


def eyelid_shutter(var=0):
    """lamp-eye shutter blink: a tiny soft plastic/metal click pair (close, then open ~110 ms later)."""
    r = rng(3200 + var)
    n = int(0.25 * SR)
    y = np.zeros(n)
    for k, (t0, a) in enumerate([(0.0, 1.0), (0.11 + 0.02 * r.random(), 0.7)]):
        exc = contact_pulse(0, 0.0005, n_total=int(0.06 * SR))
        c = modal(exc, [1750 * (1 + 0.05 * r.standard_normal()), 3400, 5200], [0.012, 0.008, 0.005], [0.6, 0.3, 0.15])
        place(y, c * a, t0)
    return fade(y, 0.0005, 0.03)


# ============================================================================= cue-fitted recipes (2026-11-06, round 2)
# Functions returning (signal, hit_time_s) put the transient peak at hit_time so the mixer can pre-roll them
# onto an impact frame. Everything stays non-verbal: plain tones, noise and resonators, no formant pairs.

def sliding_door_fast(slide_s=0.167, seed=1850):
    """S06c: wooden sliding door yanked open in ~5 frames: short, intense roller rumble and glass chatter,
    a hard wood-on-wood impact at slide_s, a 1-frame-later bounce, then a short glass/wood rattle.
    Returns (signal, hit_time)."""
    r = rng(seed)
    n = int((slide_s + 0.8) * SR)
    t = np.arange(n) / SR
    m = (t < slide_s).astype(float)
    u = np.clip(t / slide_s, 0, 1)
    vel = (u ** 0.6) * m                                   # accelerating pull
    am = 0.55 + 0.45 * smooth_random(t, 60, r.integers(1e6), -1, 1)
    nz = r.standard_normal(n)
    roll = bp(nz, 150, 700, 2) * vel * am * 3.0 + bp(nz, 700, 3200, 2) * vel * am ** 2 * 1.3
    ev = (r.random(n) < 420 * vel / SR) * r.standard_normal(n)
    glass_modes = [2350, 3180, 4070, 5230]
    roll = unit_peak(roll) + unit_peak(modal(ev, glass_modes, [0.01, 0.008, 0.006, 0.005], [0.45, 0.4, 0.3, 0.2])) * 0.35
    y = unit_peak(roll) * 0.55                     # the 5-frame slide: busy, but well under the impact
    hit = slide_s
    nn = int(0.7 * SR)
    exc = contact_pulse(0, 0.0013, n_total=nn, noise_amt=0.3, seed=r.integers(1e6))
    wood = modal(exc, [105, 205, 370, 600, 930, 1480, 2300], [0.08, 0.07, 0.06, 0.05, 0.04, 0.03, 0.02],
                 [0.55, 0.7, 0.8, 0.7, 0.5, 0.35, 0.2])
    knock = np.tanh(unit_peak(wood) * 1.8) / np.tanh(1.8)      # hard wooden impact, lightly saturated, peak 1
    bounce = np.roll(unit_peak(modal(contact_pulse(0, 0.002, n_total=nn), [230, 480, 900], [0.04, 0.03, 0.02], [0.5, 0.4, 0.25])),
                     int(0.033 * SR))
    rat_ev = (r.random(nn) < 1400 * np.exp(-np.arange(nn) / (0.07 * SR)) / SR) * r.standard_normal(nn)
    rattle = unit_peak(modal(rat_ev, glass_modes, [0.012, 0.01, 0.008, 0.006], [0.5, 0.4, 0.3, 0.25])) * 0.3
    wood_rat_ev = (r.random(nn) < 90 * np.exp(-np.arange(nn) / (0.09 * SR)) / SR) * r.standard_normal(nn)
    rattle += unit_peak(modal(wood_rat_ev, [310, 520, 870], [0.02, 0.015, 0.012], [0.5, 0.35, 0.2])) * 0.15
    place(y, knock + bounce * 0.28 + rattle, hit)
    return fade(y, 0.002, 0.15), hit


def sliding_door_span(dur, seed=1860, stop_knock=0.35):
    """ordinary slide that lasts exactly `dur` seconds (roller rumble + light glass), ending in a soft stop.
    Returns (signal, 0.0): start-aligned."""
    r = rng(seed)
    tail = 0.45
    n = int((dur + tail) * SR)
    t = np.arange(n) / SR
    m = (t < dur).astype(float)
    u = np.clip(t / max(dur, 1e-3), 0, 1)
    vel = np.sin(np.pi * u) ** 0.8 * m
    am = 0.6 + 0.4 * smooth_random(t, 22, r.integers(1e6), -1, 1)
    nz = r.standard_normal(n)
    roll = bp(nz, 150, 650, 2) * vel * am * 2.2 + bp(nz, 700, 2500, 2) * vel * am ** 2 * 0.7
    ev = (r.random(n) < 45 * vel / SR) * r.standard_normal(n)
    roll = unit_peak(roll) + unit_peak(modal(ev, [2350, 3180, 4070], [0.01, 0.008, 0.006], [0.4, 0.35, 0.25])) * 0.25
    roll = unit_peak(roll) * 0.8
    if stop_knock > 0:                              # soft stop, well under the roll's loudness
        nn = int(0.4 * SR)
        knock = unit_peak(modal(contact_pulse(0, 0.003, n_total=nn), [140, 300, 560], [0.05, 0.04, 0.03], [0.6, 0.4, 0.25]))
        place(roll, knock * stop_knock, dur - 0.01)
    return fade(roll, 0.01, 0.12), 0.0


def power_up_fit(rise_s=0.2, settle_s=0.6, pre_s=0.0, seed=1310):
    """old machine waking in the picture's tempo: low buzz rising 40 -> 110 Hz over rise_s (+ optional low pre-hum),
    a motor whine peaking at the end of the rise, relay clack exactly at the peak, then a settling hum.
    Returns (signal, hit_time = pre_s + rise_s)."""
    r = rng(seed)
    dur = pre_s + rise_s + settle_s + 0.4
    n = int(dur * SR)
    t = np.arange(n) / SR
    pk = pre_s + rise_s
    u = np.clip((t - pre_s) / rise_s, 0, 1)
    f0 = 40 + 70 * u ** 1.6
    pre_env = np.clip(t / max(pre_s, 1e-3), 0, 1) * 0.25 if pre_s > 0 else np.zeros(n)
    amp = np.maximum(pre_env, 0.25 + 0.75 * u ** 1.2) * np.exp(-np.clip(t - pk - 0.05, 0, None) / 0.35)
    buzz = lp(tone(f0, amp, [1.0 / k for k in range(1, 16)]), 1800, 2)
    whine = tone(1800 + 2000 * u ** 1.5, 0.2 * u ** 2 * np.exp(-np.clip(t - pk, 0, None) / 0.08), (1.0, 0.2))
    grit = bp(r.standard_normal(n), 300, 3000, 2) * 0.05 * u * np.exp(-np.clip(t - pk, 0, None) / 0.2)
    y = buzz + whine + grit
    relay = modal(contact_pulse(0, 0.00015, n_total=int(0.2 * SR)), [2200, 3600, 5100, 7300], [0.03, 0.02, 0.015, 0.01], [0.6, 0.4, 0.3, 0.2])
    place(y, relay, pk, 1.1)
    hum = tone(np.full(n, 110.0), 0.12 * np.clip((t - pk) / 0.04, 0, 1) * np.exp(-np.clip(t - pk, 0, None) / max(settle_s, 0.1)), (1, 0.4, 0.2))
    return fade(y + hum, 0.01, 0.15), pk


def chick_peeps(n_peeps=3, seed=3300, span=None):
    """nestlings: tiny, very high, thin peeps (6.8-8.2 kHz, 25-40 ms, falling), soft. span spreads them."""
    r = rng(seed)
    total = span if span else 0.08 * n_peeps + 0.1
    y = silence(total + 0.1)
    for k in range(n_peeps):
        d = 0.025 + 0.015 * r.random()
        m = int(d * SR)
        uu = np.linspace(0, 1, m)
        f = (7000 + 1200 * r.random()) * (1 - 0.12 * uu)
        tt = (k / max(n_peeps - 1, 1)) * (total - 0.05) if span else k * (0.07 + 0.03 * r.random())
        place(y, tone(f, np.sin(np.pi * uu) ** 1.3, (1.0, 0.05)), tt, 0.7 + 0.3 * r.random())
    return fade(y, 0.001, 0.01)


def wing_beat(seed=3400):
    """one wing stroke of a small bird: a soft 'fff' of moving air and feathers (~55 ms)."""
    r = rng(seed)
    m = int(0.07 * SR)
    tm = np.arange(m) / SR
    e = np.sin(np.pi * np.clip(tm / 0.055, 0, 1)) ** 2
    b = bp(r.standard_normal(m), 250, 1800, 2) * e + 0.3 * bp(r.standard_normal(m), 2000, 5500, 2) * e ** 2
    return fade(b, 0.001, 0.01), 0.027


def tiny_feet(seed=3500):
    """a white-eye landing: two micro taps (claws) 12-20 ms apart on cloth / cardboard, very soft."""
    r = rng(seed)
    n = int(0.08 * SR)
    y = np.zeros(n)
    for k, dt in enumerate([0.0, 0.012 + 0.008 * r.random()]):
        c = modal(contact_pulse(0, 0.0004, n_total=int(0.04 * SR)), [2600 * (1 + 0.1 * r.standard_normal()), 4100], [0.006, 0.004], [0.5, 0.25])
        place(y, c * (1.0 if k == 0 else 0.6), dt)
    y += bp(r.standard_normal(n), 1500, 6000, 2) * np.exp(-np.arange(n) / (0.01 * SR)) * 0.08
    return fade(y, 0.0005, 0.01), 0.001


def lamp_flicker(seed=3600):
    """the eye lamp catching: a tiny relay tick plus a 40 ms filament/ballast buzz (100 Hz + harmonics)."""
    r = rng(seed)
    n = int(0.09 * SR)
    t = np.arange(n) / SR
    buzz = tone(np.full(n, 100.0), np.exp(-t / 0.03) * np.clip(t / 0.002, 0, 1), [1.0 / k for k in range(1, 20)])
    buzz = bp(buzz, 150, 5000, 2) * 0.5
    tick = modal(contact_pulse(0, 0.0002, n_total=n), [3100 * (1 + 0.05 * r.standard_normal()), 5200], [0.006, 0.004], [0.4, 0.2])
    return fade(buzz + tick, 0.0005, 0.02), 0.001


def antenna_boing(seed=3700, dur=0.4):
    """the antenna's spring snapping free: a short, soft, low mechanical boing. A coil-spring resonance (~230 Hz with
    the inharmonic partials of a thin spring, 2.76x and 5.4x), only a tiny downward settle of the pitch (no vibrato,
    nothing cartoonish), a quickly fading sway of the level (~9 Hz) and a soft thunk of the mount. Low-passed at
    3.2 kHz. No vowel-like formants. Returns (signal, hit_time)."""
    r = rng(seed)
    n = int(dur * SR)
    t = np.arange(n) / SR
    f0 = 230.0 * (1 + 0.03 * (r.random() - 0.5))
    f = f0 * (1 + 0.05 * np.exp(-t / 0.025))
    e = np.exp(-t / 0.09) * np.clip(t / 0.003, 0, 1)
    sway = 1 - 0.3 * np.exp(-t / 0.07) * (0.5 - 0.5 * np.cos(2 * np.pi * 9 * t))
    y = tone(f, e * sway, (1.0,)) + 0.35 * tone(f * 2.76, e ** 1.5 * sway) + 0.12 * tone(f * 5.4, e ** 2.2)
    exc = contact_pulse(0, 0.0015, n_total=n, noise_amt=0.2, seed=r.integers(1e6))
    y = unit_peak(y) + 0.3 * unit_peak(modal(exc, [180, 410, 760], [0.05, 0.035, 0.02], [0.6, 0.35, 0.15]))
    y = lp(y, 3200, 2)
    return fade(y, 0.0005, 0.06), 0.003


def body_shiver(dur=0.12, seed=3800):
    """a power shiver through the old enamel body: a quick burst of small sheet-metal ticks."""
    r = rng(seed)
    n = int((dur + 0.15) * SR)
    t = np.arange(n) / SR
    rate = 900 * np.clip(1 - t / max(dur, 1e-3), 0, 1)
    ev = (r.random(n) < rate / SR) * r.standard_normal(n)
    y = modal(ev, [1450, 2280, 3150, 4600], [0.015, 0.012, 0.01, 0.008], [0.5, 0.4, 0.3, 0.2])
    return fade(y, 0.001, 0.05), 0.0


def dust_rustle(dur=0.5, seed=3900):
    """dust and moss crumbs sliding off: soft sparse grains and a faint hiss (much lighter than debris_fall)."""
    r = rng(seed)
    n = int(dur * SR)
    t = np.arange(n) / SR
    dens = 700 * np.exp(-t / (dur * 0.5)) + 40
    ev = (r.random(n) < dens / SR) * r.standard_normal(n) * (0.2 + r.random(n))
    y = bp(ev, 1200, 6000, 2) * 0.6 + bp(r.standard_normal(n), 2000, 7000, 2) * np.exp(-t / (dur * 0.4)) * 0.05
    return fade(y, 0.005, 0.1), 0.0


def page_whoosh(dur=0.27, seed=4000):
    """the app page sliding over: a very soft airy swish rising 800 -> 3000 Hz (UI movement, not a chime)."""
    def mag(tf, f):
        u = np.clip(tf / dur, 0, 1)
        fc = 800 + 2200 * u
        return np.sin(np.pi * u) ** 1.5 * np.exp(-0.5 * (np.log2((f + 1) / fc) / 0.7) ** 2) / np.sqrt(f + 100)
    return fade(shaped_noise(dur + 0.05, mag, seed), 0.005, 0.03), 0.0


def screen_hum(dur=1.6, seed=4100):
    """a phone screen's faint glow 'hum': soft 200/400 Hz with a breath of air, fading in and out."""
    n = int(dur * SR)
    t = np.arange(n) / SR
    e = np.clip(t / 0.3, 0, 1) * np.clip((dur - t) / 0.4, 0, 1)
    y = tone(np.full(n, 200.0), e * (0.8 + 0.2 * np.sin(2 * np.pi * 0.7 * t)), (1.0, 0.5, 0.15))
    y += bp(rng(seed).standard_normal(n), 2500, 6000, 2) * e * 0.02
    return fade(y, 0.02, 0.05), 0.0


def mitten_touch(seed=4200):
    """a cream mitten landing on the door's wooden pull: soft muffled tap (5 ms contact) and a fabric brush."""
    r = rng(seed)
    n = int(0.15 * SR)
    exc = contact_pulse(0, 0.005, n_total=n)
    y = unit_peak(modal(exc, [260 * (1 + 0.05 * r.standard_normal()), 520, 910], [0.03, 0.02, 0.015], [0.8, 0.45, 0.25]))
    y += unit_peak(bp(r.standard_normal(n), 1500, 5000, 2)) * np.exp(-np.arange(n) / (0.02 * SR)) * 0.12
    return fade(y, 0.0005, 0.03), 0.004


def hop_thump(seed=4300, surface="wood"):
    """soft body weight on the floor (push-off or a gentle landing): low 85-95 Hz thud + a quiet surface knock."""
    r = rng(seed)
    n = int(0.25 * SR)
    t = np.arange(n) / SR
    th = np.sin(2 * np.pi * (88 + 8 * r.random()) * t) * np.exp(-t / 0.05) * np.clip(t / 0.004, 0, 1)
    exc = contact_pulse(0, 0.004, n_total=n)
    knock = modal(exc, [240, 420, 700] if surface == "wood" else [520, 1300], [0.04, 0.03, 0.02][:3 if surface == "wood" else 2],
                  [0.5, 0.35, 0.2][:3 if surface == "wood" else 2])
    return fade(th + unit_peak(knock) * (0.35 if surface == "wood" else 0.3), 0.001, 0.04), 0.006


def cloth_rustle(dur=0.35, seed=4400):
    """a uniform sleeve moving: soft band noise 800-5000 Hz with slow swell and a few fabric crackles."""
    r = rng(seed)
    n = int(dur * SR)
    t = np.arange(n) / SR
    e = np.sin(np.pi * np.clip(t / dur, 0, 1)) ** 1.2
    y = bp(r.standard_normal(n), 800, 5000, 2) * e * 0.3
    y += paper_crackle(dur, 60, seed + 1, 2000, 7000, 0.0, lambda tt: np.sin(np.pi * np.clip(tt / dur, 0, 1))) * 0.2
    return fade(y, 0.01, 0.05), 0.0


def box_shift(seed=4500):
    """the box offered: cardboard flexing in gloved hands, a soft creak and slide (~0.3 s)."""
    r = rng(seed)
    y = paper_crackle(0.3, 260, seed, 900, 6000, 0.8, lambda tt: np.sin(np.pi * np.clip(tt / 0.3, 0, 1)))
    y += stick_slip(0.3, [30, 55, 40], [320, 610, 980], 0.025, seed + 2, amps=[0.6, 0.4, 0.25]) * 0.15
    return fade(y, 0.01, 0.05), 0.0


def box_squeeze(seed=4600):
    """hug: mittens press the cardboard box: a flexing creak builds to a soft grip thump at 0.16 s."""
    r = rng(seed)
    y = unit_peak(stick_slip(0.3, [25, 60, 45], [300, 560, 900], 0.03, seed, amps=[0.7, 0.45, 0.25])) * 0.5
    y = np.concatenate([y, silence(0.25)])
    y += np.concatenate([unit_peak(paper_crackle(0.3, 200, seed + 1, 900, 5000, 0.6)), silence(0.25)]) * 0.35
    grip = unit_peak(modal(contact_pulse(0, 0.006, n_total=int(0.25 * SR)), [150, 260, 410], [0.05, 0.04, 0.03], [1.0, 0.6, 0.3]))
    place(y, grip, 0.16)
    return fade(y, 0.01, 0.05), 0.166


def rail_clack(seed=4700, dull=False):
    """one bogie over a rail joint: the wheel drops into the gap and climbs out (two hits ~35 ms apart),
    low structure thump + steel knock; dull=True for the second bogie (lower, softer)."""
    r = rng(seed)
    n = int(0.35 * SR)
    t = np.arange(n) / SR
    y = np.zeros(n)
    f_th = 64 if dull else 74
    for k, (dt, a) in enumerate([(0.0, 1.0), (0.034 + 0.006 * r.random(), 0.75)]):
        m = int(0.25 * SR)
        tm = np.arange(m) / SR
        th = np.sin(2 * np.pi * f_th * tm) * np.exp(-tm / 0.06) * np.clip(tm / 0.002, 0, 1)
        kn = unit_peak(modal(contact_pulse(0, 0.0005, n_total=m), [1250, 1720, 2480], [0.03, 0.025, 0.02], [0.5, 0.35, 0.2]))
        rumble = unit_peak(bp(r.standard_normal(m), 180, 900, 2)) * np.exp(-tm / 0.02)
        place(y, (th + kn * (0.45 if dull else 0.7) + 0.3 * rumble) * a, dt)
    return fade(y * (0.8 if dull else 1.0), 0.0005, 0.05), 0.004


def crumb_patter(dur=0.45, seed=4800):
    """moss / dust crumbs pattering onto the floor: sparse, very short soft ticks (1-4 ms, 1.8-6.5 kHz), denser at the
    start and thinning out over dur, over a faint dry rustle. Returns (signal, 0.0): start-aligned."""
    r = rng(seed)
    n = int((dur + 0.15) * SR)
    y = np.zeros(n)
    for _ in range(max(6, int(dur * 26))):
        tt = dur * (r.random() ** 1.6)
        m = int((0.001 + 0.003 * r.random()) * SR)
        burst = bp(r.standard_normal(m), 1800 + 1500 * r.random(), 6500, 2) * np.hanning(m)
        place(y, burst * (0.3 + 0.7 * r.random()) * (1 - 0.6 * tt / dur), tt)
    rust = bp(r.standard_normal(n), 1500, 7000, 2) * np.exp(-np.arange(n) / (0.15 * SR)) * 0.08
    return fade(y + rust, 0.002, 0.05), 0.0


def unit(fn_out):
    """helper: drop the hit time from a (signal, hit) pair."""
    return fn_out[0] if isinstance(fn_out, tuple) else fn_out
