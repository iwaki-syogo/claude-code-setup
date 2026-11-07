"""Build the 80.000 s music edits (primary: Mixkit 322 only; fallback: 322 -> 587) and verify them.

usage: .venv/bin/python audio/scripts/music_edit.py
writes audio/music_edit.wav, audio/music_edit_alt.wav (48 kHz stereo 24-bit),
       audio/analysis/music_edit_report.json, audio/analysis/music_edit_energy.png (+ _alt)

All edit points come from measurements (nothing here listens):
  322 "Life's a Movie": steady grid, half-bar = 1.1430 s (105.0 BPM), half-bar lines at 1.137 + k*1.143 s,
      downbeats on odd k (onset strength odd/even = 10.5/4.1 in 53-76 s).
      The passage music-plan.md calls "percussion enters at 53.0" is, measured at 5 ms:
        52.575 downbeat (k=45), full-band hit: +10 dB in 120-1500 Hz, +11 dB in 1.5-5 kHz
        53.720 low drum on beat 3 (20-120 Hz +18 dB)
        54.14 / 54.59 drum fill, cymbal swell 54.1 -> crest 54.9-55.0 (5-16 kHz from -77 to -37 dB)
        54.858 next downbeat (k=47)
      We land the downbeat 52.575 (start of the passage) on the door slam at film 41.500, so the
      first drum falls at 42.645 and the cymbal crest/downbeat at 43.783 (the white-out before the 44.0 cut).
  587 "Discover": weak pulse ~0.705 s; the big entry is a swell reaching its plateau at 29.82 s.
Peak taming (after the edit, both plans): 322 has a few isolated drum hits far above its loudness, e.g. the low-drum
downbeat at src 45.728 (half-bar 39: +24.5 dB under 120 Hz against the 0.3 s before) lands at film 34.653 with a true
peak 18.5 dB over the edit's integrated loudness, so the master limiter had to take 4.2 dB there. Any hit more than
PEAK_PLR_MAX dB over the edit's integrated loudness is turned down as a whole with a smooth clip-gain envelope
(raised cosine: 20 ms in, held 30 ms, 150 ms back). Timing is untouched (anchors stay where they are).
"""
import json
import os
import sys

import numpy as np
from scipy.signal import resample_poly, stft

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from audio_common import AUDIO, SR, decode_cached, ebur128, write_wav  # noqa: E402

sys.path.insert(0, os.path.join(os.path.dirname(AUDIO), "tools"))
from sfx_synth import lufs_integrated  # noqa: E402

FILM_LEN = 80.0
N = int(round(FILM_LEN * SR))
ANALYSIS = os.path.join(AUDIO, "analysis")
# true peak allowed above the edit's own integrated loudness. The mixer sets the music to -17 LUFS and the master
# adds ~+0.7 dB, so a 15.0 dB hit ends at about -1.3 dBTP: under 1 dB of limiting against the -2.0 dBTP ceiling,
# leaving room for the S06c whoosh that peaks on top of the music at 43.93 s.
PEAK_PLR_MAX = 15.0

# Shot starts from BIBLE §4 (seconds).
SHOTS = [("S01", 0.0), ("S02a", 5.0), ("S02b", 8.5), ("S03", 11.0), ("S04", 16.0), ("S05a", 27.0), ("S05b", 31.0),
         ("S06a", 35.0), ("S06b", 37.0), ("S06c", 41.5), ("S07a", 44.0), ("S07b", 48.5), ("S07c", 52.5),
         ("S07d", 55.5), ("S08a", 60.0), ("S08b", 63.5), ("S08c", 68.0), ("S09", 71.0)]

# --- PRIMARY (music-plan.md §2), refined to the bar grid -------------------------------------------
# segments: (track, film_start, film_end, src_offset)  where src = film + src_offset
J1 = 52.575 - 41.5            # 11.075 s: downbeat 52.575 -> film 41.500
J2 = 14 * 1.1430              # 16.002 s = 7 bars: bar line A 75.432 -> B 91.434 (chroma 0.972)
PRIMARY = {
    "name": "primary",
    "out": "music_edit.wav",
    "tracks": {"322": "mixkit-322.mp3"},
    "track_gain_db": {"322": 0.0},
    "segments": [
        ("322", 0.0, None, 0.0),
        ("322", None, None, J1),
        ("322", None, FILM_LEN, J1 + J2),
    ],
    # joints: centre (film s), crossfade length, B-side gain ramp (start dB, ramp seconds)
    "joints": [
        # B side half-bar k=18 (src 21.711) at film 10.636; A = intro piano 10.636 (no grid there).
        # chroma 0.964, A -30.9 dB / B -27.0 dB -> B enters 4 dB down and returns over 2.5 s.
        {"centre": 21.711 - J1, "xfade": 1.5, "b_ramp_db": -4.0, "b_ramp_s": 2.5},
        # A bar line k=65 (src 75.432) at film 64.357 -> B 91.434 (7 bars later, same bar phase).
        # chroma 0.972, A -26.3 dB / B -20.1 dB -> B enters 5 dB down and returns over 3.0 s.
        {"centre": 75.432 - J1, "xfade": 1.5, "b_ramp_db": -5.0, "b_ramp_s": 3.0},
    ],
    "tail_fade_s": 0.8,       # src 106.28-107.08 is the reverb tail at -47..-50 dB re full scale
    "anchors": [("downbeat 52.575 = door slam", 52.575 - J1), ("first drum 53.72", 53.720 - J1),
                ("cymbal crest / downbeat 54.86", 54.858 - J1)],
}

# --- FALLBACK (music-plan.md §3): 322 intro -> 587 ---------------------------------------------------
OFF587 = 41.5 - 29.82         # 587 swell plateau 29.82 -> film 41.500  (film = src + 11.68)
JF = 102 * 0.705              # 71.910 s inside 587: A 48.32 -> B 120.23 (chroma 0.927, -17.5 / -19.4 dB)
FALLBACK = {
    "name": "fallback",
    "out": "music_edit_alt.wav",
    "tracks": {"322": "mixkit-322.mp3", "587": "mixkit-587.mp3"},
    # 587 is 5.1 LU louder overall but its intro is 5 dB under 322 at the switch: lift 587 by 2.5 dB
    # so the switch dips only ~2.6 dB, and the 41.5 entry stays the biggest jump.
    "track_gain_db": {"322": 0.0, "587": 2.5},
    "segments": [
        ("322", 0.0, None, 0.0),
        ("587", None, None, -OFF587),
        ("587", None, FILM_LEN, -OFF587 + JF),
    ],
    "joints": [
        {"centre": 22.75, "xfade": 2.0, "b_ramp_db": 0.0, "b_ramp_s": 0.0},   # chroma 0.857 (best in 21-24)
        {"centre": 60.0, "xfade": 1.5, "b_ramp_db": 0.0, "b_ramp_s": 0.0},    # on the S07d -> S08a cut
    ],
    "tail_fade_s": 0.8,
    "anchors": [("587 entry plateau 29.82 = door slam", 41.5), ("587 beat entry 38.5", 38.5 + OFF587)],
}


def raised_cos_ramp(n):
    return 0.5 - 0.5 * np.cos(np.linspace(0, np.pi, n))


def build(plan):
    srcs = {k: decode_cached(os.path.join(AUDIO, "candidates", v)) * 10 ** (plan["track_gain_db"][k] / 20)
            for k, v in plan["tracks"].items()}
    joints = plan["joints"]
    out = np.zeros((N, 2))
    t = np.arange(N) / SR
    nseg = len(plan["segments"])
    for i, (trk, fs, fe, off) in enumerate(plan["segments"]):
        # segment i is audible from (joint i-1 start) to (joint i end)
        g = np.ones(N)
        if i > 0:
            j = joints[i - 1]
            a, b = j["centre"] - j["xfade"] / 2, j["centre"] + j["xfade"] / 2
            th = np.clip((t - a) / (b - a), 0, 1) * np.pi / 2
            g *= np.sin(th)                                   # equal-power fade-in
            if j["b_ramp_s"] > 0:
                r = np.clip((t - a) / j["b_ramp_s"], 0, 1)
                r = 0.5 - 0.5 * np.cos(np.pi * r)
                g *= 10 ** (j["b_ramp_db"] * (1 - r) / 20)
        if i < nseg - 1:
            j = joints[i]
            a, b = j["centre"] - j["xfade"] / 2, j["centre"] + j["xfade"] / 2
            th = np.clip((t - a) / (b - a), 0, 1) * np.pi / 2
            g *= np.cos(th)                                   # equal-power fade-out
        live = np.where(g > 0)[0]
        n0, n1 = live[0], live[-1] + 1
        s_off = int(round(off * SR))
        src = srcs[trk]
        idx = np.arange(n0, n1) + s_off
        ok = (idx >= 0) & (idx < len(src))
        seg = np.zeros((n1 - n0, 2))
        seg[ok] = src[idx[ok]]
        out[n0:n1] += seg * g[n0:n1, None]
    # 5 ms fade-in at 0 and the tail fade to exactly 0 at 80.000
    nfi = int(0.005 * SR)
    out[:nfi] *= raised_cos_ramp(nfi)[:, None]
    nfo = int(plan["tail_fade_s"] * SR)
    out[-nfo:] *= (1 - raised_cos_ramp(nfo))[:, None]
    out[-1] = 0.0
    return out


def true_peak_ms(x):
    """4x-oversampled peak per 1 ms block, dBTP."""
    up = np.abs(resample_poly(x, 4, 1, axis=0)).max(1)
    n = len(x) // (SR // 1000)
    return 20 * np.log10(up[:n * 4 * (SR // 1000)].reshape(n, -1).max(1) + 1e-12)


def tame_peaks(x, plr_max=PEAK_PLR_MAX, att_s=0.02, hold_s=0.03, rel_s=0.15):
    """turn down, as a whole, the few hits whose true peak stands more than plr_max dB above the edit's integrated
    loudness: a smooth clip-gain envelope (raised cosine att_s in, held hold_s, rel_s back), so the hit is simply a
    little softer instead of being clamped for a few ms by the master limiter. Returns (x, events)."""
    I = lufs_integrated(x)
    thr = I + plr_max
    tp = true_peak_ms(x)
    t = np.arange(len(tp)) / 1000.0
    env = np.zeros(len(tp))
    for i in np.where(tp > thr)[0]:
        ti, need = i / 1000.0, thr - tp[i]
        w = np.zeros(len(tp))
        a = (t >= ti - att_s) & (t < ti)
        w[a] = 0.5 - 0.5 * np.cos(np.pi * (t[a] - (ti - att_s)) / att_s)
        w[(t >= ti) & (t <= ti + hold_s)] = 1.0
        r = (t > ti + hold_s) & (t < ti + hold_s + rel_s)
        w[r] = 0.5 + 0.5 * np.cos(np.pi * (t[r] - (ti + hold_s)) / rel_s)
        env = np.minimum(env, need * w)
    g = 10 ** (np.interp(np.arange(len(x)) / SR, t + 0.0005, env) / 20)
    y = x * g[:, None]
    tp2 = true_peak_ms(y)
    events = []
    idx = np.where(env < -0.01)[0]
    if len(idx):
        groups = np.split(idx, np.where(np.diff(idx) > 1)[0] + 1)
        for gi in groups:
            k = gi[np.argmax(tp[gi])]
            events.append({"film_s": round(k / 1000.0, 3), "true_peak_before_dbtp": round(float(tp[k]), 2),
                           "true_peak_after_dbtp": round(float(tp2[gi].max()), 2), "gain_db": round(float(env[gi].min()), 2),
                           "span_s": [round(gi[0] / 1000.0, 3), round(gi[-1] / 1000.0, 3)]})
    return y, {"edit_integrated_lufs": round(I, 2), "threshold_dbtp": round(thr, 2), "plr_max_db": plr_max, "events": events}


def flux_series(x, hop=256, nfft=1024):
    f, tt, Z = stft(x.mean(1), SR, nperseg=nfft, noverlap=nfft - hop, boundary=None, padded=False)
    L = np.log1p(1e4 * np.abs(Z))
    fl = np.concatenate([[0], np.maximum(np.diff(L, axis=1), 0).sum(0)])
    hf = (f >= 8000)
    hfe = 10 * np.log10((np.abs(Z[hf]) ** 2).sum(0) + 1e-20)
    return tt, fl, hfe


def verify(x, plan):
    rep = {"frames": int(x.shape[0]), "seconds": x.shape[0] / SR, "sample_peak_dbfs": float(20 * np.log10(np.abs(x).max()))}
    d = np.abs(np.diff(x, axis=0)).max(1)
    tt, fl, hfe = flux_series(x)
    p99, p999 = np.percentile(fl, 99), np.percentile(fl, 99.9)
    rep["flux_p99"], rep["flux_p999"] = float(p99), float(p999)
    checks = []
    bounds = []
    for j in plan["joints"]:
        bounds += [("joint start", j["centre"] - j["xfade"] / 2), ("joint centre", j["centre"]), ("joint end", j["centre"] + j["xfade"] / 2)]
    bounds += [("tail fade start", FILM_LEN - plan["tail_fade_s"])]
    for name, tb in bounds:
        n = int(tb * SR)
        w = slice(max(n - 480, 1), min(n + 480, len(d)))                 # +-10 ms
        ctx = np.r_[d[max(n - SR, 1):max(n - 4800, 2)], d[n + 4800:n + SR]]  # 0.1-1 s either side
        step = float(d[w].max())
        ref = float(np.percentile(ctx, 99.9)) if len(ctx) else 1e-9
        m = (tt >= tb - 0.02) & (tt <= tb + 0.02)
        mc = ((tt >= tb - 1.0) & (tt < tb - 0.1)) | ((tt > tb + 0.1) & (tt <= tb + 1.0))
        checks.append({"where": name, "film_s": round(tb, 3), "max_sample_step": round(step, 5),
                       "context_p99.9_step": round(ref, 5), "step_ratio": round(step / max(ref, 1e-9), 2),
                       "flux_max_+-20ms": round(float(fl[m].max()), 2), "flux_track_p99": round(float(p99), 2),
                       "hf>8k_dB_+-20ms": round(float(hfe[m].max()), 1), "hf>8k_dB_context_max": round(float(hfe[mc].max()), 1)})
    rep["joint_checks"] = checks
    return rep


def draw_energy(x, plan, png, loud):
    from PIL import Image, ImageDraw, ImageFont
    W, H = 1800, 620
    im = Image.new("RGB", (W, H), "white")
    dr = ImageDraw.Draw(im)
    try:
        font = ImageFont.truetype("/System/Library/Fonts/Supplemental/Arial.ttf", 14)
    except OSError:
        font = ImageFont.load_default()
    L, R, T, B = 60, W - 20, 70, H - 60
    X = lambda s: L + (R - L) * s / FILM_LEN
    lo, hi = -60.0, -10.0
    Y = lambda v: B - (B - T) * (min(max(v, lo), hi) - lo) / (hi - lo)
    for v in range(-60, -9, 10):
        dr.line([(L, Y(v)), (R, Y(v))], fill=(225, 225, 225))
        dr.text((8, Y(v) - 7), f"{v} dB", fill=(90, 90, 90), font=font)
    for s in range(0, 81, 5):
        dr.text((X(s) - 8, B + 6), f"{s}", fill=(60, 60, 60), font=font)
    # shot boundaries
    for i, (sid, s) in enumerate(SHOTS):
        dr.line([(X(s), T - 12), (X(s), B)], fill=(170, 170, 210))
        dr.text((X(s) + 2, T - 26 - 13 * (i % 2)), sid, fill=(60, 60, 140), font=font)
    for j in plan["joints"]:
        a, b = X(j["centre"] - j["xfade"] / 2), X(j["centre"] + j["xfade"] / 2)
        dr.rectangle([a, T, b, B], fill=(255, 228, 200))
        dr.text((a, B - 18), f"joint {j['centre']:.3f}", fill=(170, 80, 0), font=font)
    for ev in plan.get("_tamed", []):
        dr.line([(X(ev["film_s"]), T + 30), (X(ev["film_s"]), B)], fill=(140, 40, 160), width=1)
        dr.text((X(ev["film_s"]) + 2, T + 30), f"{ev['gain_db']:+.1f} dB", fill=(140, 40, 160), font=font)
    for name, s in plan["anchors"]:
        dr.line([(X(s), T), (X(s), B)], fill=(210, 40, 40), width=2)
    dr.text((X(41.5) + 4, T + 4), "41.5 door", fill=(200, 30, 30), font=font)
    # RMS 100 ms
    hop = SR // 10
    m = x.mean(1)
    rms = [10 * np.log10(np.mean(m[i:i + hop] ** 2) + 1e-12) for i in range(0, len(m) - hop + 1, hop)]
    pts = [(X((i + 0.5) / 10), Y(v)) for i, v in enumerate(rms)]
    dr.line(pts, fill=(90, 90, 90), width=1)
    st = [(ts, v) for ts, v in loud["short_term"] if v > -100]
    dr.line([(X(ts - 1.5), Y(v)) for ts, v in st if ts >= 1.5], fill=(20, 120, 200), width=2)   # S is a 3 s window ending at ts
    dr.text((L, 8), f"{plan['name']}: {os.path.basename(plan['out'])}  grey = RMS 100 ms (dBFS), blue = short-term loudness 3 s (LUFS, centred)"
            f"  orange = crossfades, red = sync anchors", fill=(0, 0, 0), font=font)
    dr.text((L, 26), f"I = {loud['integrated_lufs']} LUFS  LRA = {loud['lra_lu']} LU  TP = {loud['true_peak_dbtp']} dBTP  length = {len(x) / SR:.3f} s",
            fill=(0, 0, 0), font=font)
    im.save(png)


def main():
    os.makedirs(ANALYSIS, exist_ok=True)
    report = {}
    for plan in (PRIMARY, FALLBACK):
        x, tamed = tame_peaks(build(plan))
        plan["_tamed"] = tamed["events"]
        out = os.path.join(AUDIO, plan["out"])
        write_wav(out, x)
        loud = ebur128(out)
        rep = verify(x, plan)
        rep.update({k: loud[k] for k in ("integrated_lufs", "lra_lu", "true_peak_dbtp")})
        rep["segments"] = [{"track": s[0], "src_offset_s": round(s[3], 4)} for s in plan["segments"]]
        rep["joints"] = plan["joints"]
        rep["anchors"] = plan["anchors"]
        rep["peak_taming"] = tamed
        report[plan["name"]] = rep
        png = os.path.join(ANALYSIS, "music_edit_energy.png" if plan["name"] == "primary" else "music_edit_alt_energy.png")
        draw_energy(x, plan, png, loud)
        print(f"{plan['name']}: {out}  {rep['frames']} frames = {rep['seconds']:.6f} s  peak {rep['sample_peak_dbfs']:.2f} dBFS"
              f"  I {rep['integrated_lufs']} LUFS  TP {rep['true_peak_dbtp']} dBTP  LRA {rep['lra_lu']}")
        for c in rep["joint_checks"]:
            print("   ", c)
        print(f"    peak taming (true peak > {tamed['threshold_dbtp']} dBTP = I {tamed['edit_integrated_lufs']} + {PEAK_PLR_MAX} dB):")
        for ev in tamed["events"] or [{"film_s": "-"}]:
            print("      ", ev)
    with open(os.path.join(ANALYSIS, "music_edit_report.json"), "w") as f:
        json.dump(report, f, indent=1, ensure_ascii=False)


if __name__ == "__main__":
    main()
