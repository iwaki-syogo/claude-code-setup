"""Shared helpers for the audio work of otodoke-intro-handdrawn (decode, resample, WAV IO, loudness).

Nothing here listens: every number is a measurement.
"""
import os
import re
import subprocess
import wave

import numpy as np
from scipy.signal import resample_poly

SR = 48000
P = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
AUDIO = os.path.join(P, "audio")
CACHE = os.path.join(AUDIO, "cache")


def decode(path, sr=SR, channels=2):
    """Decode any file with ffmpeg at its native rate, then resample with a polyphase Kaiser filter (scipy)."""
    probe = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries", "stream=sample_rate",
                            "-of", "default=nw=1:nk=1", path], capture_output=True, text=True, check=True).stdout.strip()
    native = int(probe)
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-f", "f32le", "-ac", str(channels), "-ar", str(native), "-"],
                         check=True, capture_output=True).stdout
    x = np.frombuffer(raw, np.float32).reshape(-1, channels).astype(np.float64)
    if native != sr:
        g = np.gcd(native, sr)
        x = resample_poly(x, sr // g, native // g, axis=0, window=("kaiser", 10.0))
    return x


def decode_cached(path, sr=SR):
    os.makedirs(CACHE, exist_ok=True)
    key = os.path.join(CACHE, os.path.basename(path) + f".{sr}.npy")
    if os.path.exists(key) and os.path.getmtime(key) > os.path.getmtime(path):
        return np.load(key)
    x = decode(path, sr)
    np.save(key, x.astype(np.float32))
    return x


def write_wav(path, x, sr=SR, bits=24):
    """Write a float array (n,) or (n, ch) as integer PCM WAV (24-bit default). Clips at ±1 (callers keep headroom)."""
    x = np.asarray(x, np.float64)
    if x.ndim == 1:
        x = x[:, None]
    ch = x.shape[1]
    y = np.clip(x, -1.0, 1.0)
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with wave.open(path, "wb") as w:
        w.setnchannels(ch)
        w.setframerate(sr)
        if bits == 24:
            w.setsampwidth(3)
            q = np.ascontiguousarray(np.round(y * 8388607.0).astype(np.int32))
            b = q.astype("<i4").view(np.uint8).reshape(-1, 4)[:, :3]
            w.writeframes(b.tobytes())
        else:
            w.setsampwidth(2)
            w.writeframes(np.round(y * 32767.0).astype("<i2").tobytes())


def read_wav(path):
    with wave.open(path, "rb") as w:
        ch, sw, sr, n = w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()
        raw = w.readframes(n)
    if sw == 3:
        b = np.frombuffer(raw, np.uint8).reshape(-1, 3)
        q = (b[:, 0].astype(np.int32) | (b[:, 1].astype(np.int32) << 8) | (b[:, 2].astype(np.int32) << 16))
        q = np.where(q >= 1 << 23, q - (1 << 24), q)
        x = q / 8388607.0
    elif sw == 2:
        x = np.frombuffer(raw, "<i2") / 32767.0
    else:
        raise ValueError(sw)
    return x.reshape(-1, ch).astype(np.float64), sr


def ebur128(path):
    """Integrated loudness (LUFS), LRA (LU), true peak (dBTP) and the short-term series, via ffmpeg's BS.1770 meter."""
    r = subprocess.run(["ffmpeg", "-nostats", "-hide_banner", "-v", "info", "-i", path, "-af", "ebur128=peak=true",
                        "-f", "null", "-"], capture_output=True, text=True)
    err = r.stderr
    st = []
    for m in re.finditer(r"t:\s*([\d.]+)\s+TARGET:-?\d+ LUFS\s+M:\s*(-?[\d.]+|-inf|nan)\s+S:\s*(-?[\d.]+|-inf|nan)", err):
        s = m.group(3)
        st.append((float(m.group(1)), float(s) if s not in ("-inf", "nan") else -120.0))
    summ = err[err.rfind("Summary:"):]
    I = float(re.search(r"I:\s*(-?[\d.]+) LUFS", summ).group(1))
    LRA = float(re.search(r"LRA:\s*([\d.]+) LU", summ).group(1))
    tp = re.search(r"True peak:\s*Peak:\s*(-?[\d.]+|-inf) dBFS", summ, re.S)
    return {"integrated_lufs": I, "lra_lu": LRA,
            "true_peak_dbtp": float(tp.group(1)) if tp and tp.group(1) != "-inf" else None, "short_term": st}


def db(x):
    return 20 * np.log10(np.maximum(np.abs(x), 1e-12))
