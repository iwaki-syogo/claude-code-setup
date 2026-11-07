"""Assemble the finished film from the shot renders (BIBLE §4) and the sound mix.

usage (from the project root):
    ./.venv/bin/python tools/assemble.py            # FINAL: refuses to build unless all 18 shots are present and exact
    ./.venv/bin/python tools/assemble.py --draft    # DRAFT: missing / wrong shots become dark placeholder cards
options:
    --skip-mix     do not re-run tools/mix_audio.py first (use the existing audio/mix.wav)
    --no-small     do not write the phone-size copy
    --name NAME    film name used for the output files (default: the project folder name)

outputs (final):  out/<name>.mp4, out/<name>_small.mp4, out/verify.json,
                  review/final_sheet.png, review/final_transitions.png
outputs (draft):  the same names with "_draft" (so a film with placeholders never sits under the final name),
                  placeholder cards in out/draft_cards/

Edit: hard cuts; the film fades in from black over 6 frames; S07a fades in over 8 frames from the white S06c ends on
(measured, a warm white #FCF6E6; pure white if S06c is missing).
Decode once, encode once (both outputs come from one filter graph in one ffmpeg process).
Colour: the shot renders are written by lib/core.py (rgb24 -> libx264 yuv420p with no matrix given), which ffmpeg
encodes with the BT.601 matrix and no tags (measured: #dc2626 -> Y95 U101 V208). Untagged inputs are therefore
converted BT.601 -> BT.709 matrix (same primaries / transfer) before the BT.709-tagged encode.
"""
import argparse
import datetime
import json
import os
import re
import shutil
import subprocess
import sys
import time

import numpy as np
from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
P = os.path.dirname(HERE)
PY = os.path.join(P, ".venv", "bin", "python")
if not os.path.exists(PY):              # project without its own .venv (run with another audited venv): use this interpreter
    PY = sys.executable
RENDERS = os.path.join(P, "renders")
OUT = os.path.join(P, "out")
REVIEW = os.path.join(P, "review")
MIX = os.path.join(P, "audio", "mix.wav")
SNAP = os.path.join(P, "out", ".snap")   # APFS clones of the renders taken before validation (other agents may re-render mid-build)
FPS = 30
W, H = 1920, 1080
TOTAL = 2400
SMALL_LIMIT = 25 * 1000 * 1000          # bytes ("under 25 MB"; decimal MB, the stricter reading of what phones/messengers show)

# BIBLE §4: (ID, frames)
SHOTS = [("S01", 150), ("S02a", 105), ("S02b", 75), ("S03", 150), ("S04", 330), ("S05a", 120), ("S05b", 120),
         ("S06a", 60), ("S06b", 135), ("S06c", 75), ("S07a", 135), ("S07b", 120), ("S07c", 90), ("S07d", 135),
         ("S08a", 105), ("S08b", 135), ("S08c", 90), ("S09", 270)]
START = {}
_f = 0
for _sid, _n in SHOTS:
    START[_sid] = _f
    _f += _n
assert _f == TOTAL
# BIBLE §4 start times, checked against the frame counts
BIBLE_START_S = {"S01": 0.0, "S02a": 5.0, "S02b": 8.5, "S03": 11.0, "S04": 16.0, "S05a": 27.0, "S05b": 31.0, "S06a": 35.0,
                 "S06b": 37.0, "S06c": 41.5, "S07a": 44.0, "S07b": 48.5, "S07c": 52.5, "S07d": 55.5, "S08a": 60.0,
                 "S08b": 63.5, "S08c": 68.0, "S09": 71.0}
assert all(abs(START[s] / FPS - t) < 1e-9 for s, t in BIBLE_START_S.items())
FADES = {"S01": "fade=t=in:s=0:n=6", "S07a": "fade=t=in:s=0:n=8:color=white"}
# picture holds that are meant to be still (film seconds): the S09 logo card (BIBLE: 1:16.5 for 3.5 s)
INTENDED_HOLDS = [(76.5, 80.0, "S09 logo")]

TO709 = "colorspace=space=bt709:trc=bt709:primaries=bt709:range=tv:ispace=smpte170m:itrc=bt709:iprimaries=bt709:irange=tv:dither=fsb"
X264_MAIN = ["-c:v", "libx264", "-preset", "slow", "-tune", "animation", "-crf", "16", "-pix_fmt", "yuv420p"]
X264_SMALL = ["-c:v", "libx264", "-preset", "slow", "-tune", "animation", "-crf", "27", "-maxrate", "2000k", "-bufsize", "4000k",
              "-pix_fmt", "yuv420p"]
TAGS709 = ["-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-color_range", "tv"]


def tc(frame):
    return f"{frame // (FPS * 60):02d}:{(frame // FPS) % 60:02d}:{frame % FPS:02d}"


def secs(frame):
    s = frame / FPS
    return f"{int(s // 60)}:{s % 60:04.1f}"


def font(size, bold=False):
    cands = ([os.path.join(P, "assets", "fonts", "poppins", "Poppins-ExtraBold.ttf")] if bold else []) + \
            ["/System/Library/Fonts/Supplemental/Arial.ttf", "/System/Library/Fonts/Helvetica.ttc"]
    for c in cands:
        if os.path.exists(c):
            return ImageFont.truetype(c, size)
    return ImageFont.load_default()


# ----------------------------------------------------------------------------- validation
def probe(path, count=True):
    cmd = ["ffprobe", "-v", "error"] + (["-count_frames"] if count else []) + [
        "-show_entries", "stream=index,codec_type,codec_name,width,height,r_frame_rate,avg_frame_rate,nb_read_frames,nb_frames,"
        "pix_fmt,color_space,color_primaries,color_transfer,color_range,sample_aspect_ratio,sample_rate,channels,bit_rate,"
        "duration,start_time,duration_ts:format=duration,size,start_time", "-of", "json", path]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip()[:300])
    return json.loads(r.stdout)


def snapshot(sid):
    """copy-on-write clone (cp -c) of renders/<ID>.mp4 so a re-render by another agent cannot change our input mid-build.
    Returns (clone path, source facts {file, size_bytes, mtime, changed_during_clone}) or (None, None)."""
    src = os.path.join(RENDERS, f"{sid}.mp4")
    dst = os.path.join(SNAP, f"{sid}.mp4")
    if not os.path.exists(src) or os.path.getsize(src) < 4096:
        return None, None
    os.makedirs(SNAP, exist_ok=True)
    if os.path.exists(dst):
        os.remove(dst)
    before = os.stat(src)
    if subprocess.run(["cp", "-c", src, dst], capture_output=True).returncode != 0:
        shutil.copy2(src, dst)
    after = os.stat(src)
    facts = {"file": os.path.relpath(src, P), "size_bytes": after.st_size,
             "mtime": datetime.datetime.fromtimestamp(after.st_mtime).isoformat(timespec="seconds"),
             "changed_during_clone": (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns)
             or os.path.getsize(dst) != after.st_size}
    return dst, facts


def validate(sid, n_expected):
    path = os.path.join(RENDERS, f"{sid}.mp4")
    rec = {"id": sid, "path": os.path.relpath(path, P), "start_frame": START[sid], "frames_expected": n_expected,
           "film_range": f"{secs(START[sid])}–{secs(START[sid] + n_expected)}", "problems": [], "warnings": [], "convert_601_to_709": False}
    if not os.path.exists(path):
        rec["problems"].append("missing")
        return rec
    st = os.stat(path)
    age = time.time() - st.st_mtime
    rec["size_bytes"] = st.st_size
    rec["modified"] = datetime.datetime.fromtimestamp(st.st_mtime).isoformat(timespec="seconds")
    if st.st_size < 4096:
        rec["problems"].append(f"file is only {st.st_size} bytes (still being written?)")
        return rec
    if age < 90:
        rec["warnings"].append(f"modified {age:.0f} s ago - may still be rendering")
    snap, facts = snapshot(sid)
    if snap is None:
        rec["problems"].append("vanished or emptied while snapshotting")
        return rec
    rec["snapshot"] = snap
    rec["snapshot_source"] = facts
    if facts["changed_during_clone"]:
        rec["problems"].append("renders file changed while it was being cloned - run again")
    try:
        pr = probe(snap)
    except RuntimeError as e:
        rec["problems"].append(f"unreadable by ffprobe ({e}) - still being written?")
        return rec
    vs = [s for s in pr.get("streams", []) if s.get("codec_type") == "video"]
    if not vs:
        rec["problems"].append("no video stream")
        return rec
    v = vs[0]
    nfr = int(v.get("nb_read_frames") or -1)
    rec["probe"] = {k: v.get(k) for k in ("codec_name", "width", "height", "r_frame_rate", "avg_frame_rate", "pix_fmt", "color_space",
                                          "color_primaries", "color_transfer", "color_range", "sample_aspect_ratio")}
    rec["probe"]["frames"] = nfr
    rec["probe"]["duration"] = v.get("duration")
    if (v.get("width"), v.get("height")) != (W, H):
        rec["problems"].append(f"size {v.get('width')}x{v.get('height')} (expected {W}x{H})")
    if v.get("r_frame_rate") != "30/1" or v.get("avg_frame_rate") not in ("30/1",):
        rec["problems"].append(f"frame rate r={v.get('r_frame_rate')} avg={v.get('avg_frame_rate')} (expected 30/1 CFR)")
    if nfr != n_expected:
        rec["problems"].append(f"{nfr} frames (expected {n_expected}, {'+' if nfr > n_expected else ''}{nfr - n_expected})")
    if v.get("pix_fmt") != "yuv420p":
        rec["warnings"].append(f"pix_fmt {v.get('pix_fmt')} (converted to yuv420p)")
    if v.get("sample_aspect_ratio") not in (None, "1:1", "0:1", "N/A"):
        rec["warnings"].append(f"SAR {v.get('sample_aspect_ratio')} (forced to 1:1)")
    if any(s.get("codec_type") == "audio" for s in pr.get("streams", [])):
        rec["warnings"].append("has an audio stream (ignored)")
    cs = v.get("color_space")
    if cs in (None, "unknown", "smpte170m", "bt470bg"):
        rec["convert_601_to_709"] = True
        if cs in (None, "unknown"):
            rec["warnings"].append("untagged colour: treated as BT.601 matrix (lib/core.py writer) and converted to BT.709")
    elif cs != "bt709":
        rec["warnings"].append(f"colour space {cs}: passed through unchanged")
    return rec


# ----------------------------------------------------------------------------- placeholder cards (draft only)
def make_card(rec):
    os.makedirs(os.path.join(OUT, "draft_cards"), exist_ok=True)
    im = Image.new("RGB", (W, H), (21, 22, 28))
    d = ImageDraw.Draw(im)
    d.rectangle([40, 40, W - 41, H - 41], outline=(58, 61, 74), width=4)
    f_id, f_l, f_s = font(220, True), font(56), font(40)
    d.text((W // 2, 360), rec["id"], fill=(232, 230, 227), font=f_id, anchor="mm")
    d.text((W // 2, 560), f"{rec['film_range']}   ({rec['frames_expected']} frames, from frame {rec['start_frame']})", fill=(200, 198, 195),
           font=f_l, anchor="mm")
    why = "; ".join(rec["problems"]) or "?"
    d.text((W // 2, 680), why[:90], fill=(242, 168, 107), font=f_s, anchor="mm")
    d.text((W // 2, 800), "DRAFT PLACEHOLDER - shot not ready", fill=(140, 140, 150), font=f_s, anchor="mm")
    path = os.path.join(OUT, "draft_cards", f"{rec['id']}.png")
    im.save(path)
    return path


# ----------------------------------------------------------------------------- mix
def refresh_mix():
    r = subprocess.run([PY, os.path.join(HERE, "mix_audio.py")], cwd=P, capture_output=True, text=True)
    if r.returncode != 0:
        raise SystemExit("tools/mix_audio.py failed:\n" + r.stderr[-2000:])
    summary, notes = None, []
    for line in r.stdout.splitlines():
        line = line.strip()
        if line.startswith("{"):
            try:
                summary = json.loads(line)
            except json.JSONDecodeError:
                pass
        elif line.startswith("note:"):
            notes.append(line[5:].strip())
    return summary, notes


def mix_report_bits():
    """from the mixer's audio/analysis/mix_report.json (also valid with --skip-mix): UNMAPPED CUES (keys that became
    silence for lack of a rule), closest-sound guesses, the master limiter's top-5 gain reduction and its automatic
    budget fixes, the music peak taming, the cue files read (with mtimes) and the overview picture. {} if missing."""
    try:
        with open(os.path.join(P, "audio", "analysis", "mix_report.json")) as f:
            r = json.load(f)
    except (OSError, json.JSONDecodeError):
        return {}
    return {k: r.get(k) for k in ("unmapped_cues", "heuristic_cues", "limiter_budget_db", "limiter_top5", "limiter_budget_trims",
                                  "music_peak_taming", "cue_files_read", "overview_png")}


def check_mix():
    pr = probe(MIX, count=False)
    a = pr["streams"][0]
    ok = int(a.get("sample_rate", 0)) == 48000 and int(a.get("channels", 0)) == 2 and int(a.get("duration_ts", 0)) == 3840000
    return ok, {"sample_rate": a.get("sample_rate"), "channels": a.get("channels"), "samples": a.get("duration_ts")}


# ----------------------------------------------------------------------------- build
def frame_mean_rgb(path, n, bt601=True):
    vf = f"select='eq(n\\,{n})',scale=64:36:in_color_matrix={'bt601' if bt601 else 'bt709'}:in_range=tv,format=rgb24"
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-vf", vf, "-fps_mode", "passthrough", "-frames:v", "1", "-f", "rawvideo", "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(-1, 3).mean(0)


def white_out_colour(recs):
    """S07a fades in from the colour S06c's white-out actually ends on (measured #FCF6E6, a warm white), so the join has no step."""
    r = recs.get("S06c", {})
    if r.get("status") == "ok":
        rgb = frame_mean_rgb(r["snapshot"], dict(SHOTS)["S06c"] - 1, r.get("convert_601_to_709", True))
        if rgb.min() > 200:
            return "0x%02X%02X%02X" % tuple(int(round(c)) for c in rgb)
    return "white"


def build(recs, draft, small, out_main, out_small):
    inputs, chains = [], []
    fades = dict(FADES)
    fades["S07a"] = f"fade=t=in:s=0:n=8:color={white_out_colour(recs)}"
    recs["S07a"]["fade_in_from"] = fades["S07a"].split("color=")[1]
    for i, (sid, n) in enumerate(SHOTS):
        rec = recs[sid]
        if rec["status"] == "ok":
            inputs += ["-threads", "2", "-i", rec["snapshot"]]
            conv = TO709 if rec["convert_601_to_709"] else "format=yuv420p"
            ch = f"[{i}:v]trim=end_frame={n},settb=1/{FPS},setpts=N,{conv},format=yuv420p,setsar=1"
        else:
            inputs += ["-loop", "1", "-framerate", str(FPS), "-t", f"{n / FPS + 0.5:.3f}", "-i", rec["card"]]
            ch = (f"[{i}:v]trim=end_frame={n},settb=1/{FPS},setpts=N,"
                  f"scale=out_color_matrix=bt709:out_range=tv:flags=lanczos,format=yuv420p,setsar=1")
        if sid in fades:
            ch += "," + fades[sid]
        chains.append(ch + f"[v{i}]")
    ai = len(SHOTS)
    inputs += ["-i", MIX]
    # ffmpeg 9 takes colour tags from the frames, not from -color_primaries/-color_trc: stamp them on every frame
    stamp = "setparams=color_primaries=bt709:color_trc=bt709:colorspace=bt709:range=tv"
    cat = "".join(f"[v{i}]" for i in range(len(SHOTS))) + f"concat=n={len(SHOTS)}:v=1:a=0,{stamp}[vc]"
    if small:
        graph = ";".join(chains + [cat, "[vc]split=2[vm][vs0]", f"[vs0]scale=1280:720:flags=lanczos,setsar=1,{stamp}[vs]"])
    else:
        graph = ";".join(chains + [cat.replace("[vc]", "[vm]")])
    common_v = ["-r", str(FPS), "-fps_mode", "cfr", "-frames:v", str(TOTAL)] + TAGS709
    cmd = ["ffmpeg", "-hide_banner", "-v", "warning", "-stats", "-y"] + inputs + ["-filter_complex", graph]
    cmd += ["-map", "[vm]", "-map", f"{ai}:a"] + X264_MAIN + common_v + ["-threads", "6", "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
                                                                         "-ac", "2", "-map_metadata", "-1", "-movflags", "+faststart", out_main]
    if small:
        cmd += ["-map", "[vs]", "-map", f"{ai}:a"] + X264_SMALL + common_v + ["-threads", "3", "-c:a", "aac", "-b:a", "128k", "-ar", "48000",
                                                                              "-ac", "2", "-map_metadata", "-1", "-movflags", "+faststart", out_small]
    t0 = time.time()
    r = subprocess.run(cmd)
    if r.returncode != 0:
        raise SystemExit(f"ffmpeg failed ({r.returncode})")
    return cmd, time.time() - t0


def reencode_small(src, dst, maxrate_k):
    """fallback if the small copy came out over the limit: re-encode it from the finished film with a lower cap."""
    cmd = ["ffmpeg", "-hide_banner", "-v", "warning", "-y", "-i", src, "-vf",
           "scale=1280:720:flags=lanczos,setsar=1,setparams=color_primaries=bt709:color_trc=bt709:colorspace=bt709:range=tv",
           "-c:v", "libx264", "-preset", "slow", "-tune", "animation", "-crf", "28", "-maxrate", f"{maxrate_k}k", "-bufsize", f"{2 * maxrate_k}k",
           "-pix_fmt", "yuv420p"] + TAGS709 + ["-threads", "6", "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", dst]
    subprocess.run(cmd, check=True)


# ----------------------------------------------------------------------------- verify
def loudness(path):
    r = subprocess.run(["ffmpeg", "-nostats", "-hide_banner", "-i", path, "-map", "0:a:0", "-af", "ebur128=peak=true", "-f", "null", "-"],
                       capture_output=True, text=True)
    s = r.stderr[r.stderr.rfind("Summary:"):]
    g = lambda pat: (float(m.group(1)) if (m := re.search(pat, s, re.S)) else None)
    return {"integrated_lufs": g(r"I:\s*(-?[\d.]+) LUFS"), "lra_lu": g(r"LRA:\s*([\d.]+) LU"),
            "true_peak_dbtp": g(r"True peak:\s*Peak:\s*(-?[\d.]+)")}


def detect_still(path):
    r = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", path, "-map", "0:v:0", "-vf",
                        "freezedetect=n=-60dB:d=1.5,blackdetect=d=1.5:pix_th=0.10", "-f", "null", "-"], capture_output=True, text=True)
    err = r.stderr
    freezes, cur = [], {}
    for m in re.finditer(r"lavfi\.freezedetect\.freeze_(start|duration|end):\s*([\d.]+)", err):
        cur[m.group(1)] = float(m.group(2))
        if m.group(1) == "end":
            freezes.append((cur.get("start", 0.0), cur["end"]))
            cur = {}
    if "start" in cur:                      # frozen until the end of the file
        freezes.append((cur["start"], TOTAL / FPS))
    blacks = [(float(a), float(b)) for a, b in re.findall(r"black_start:\s*([\d.]+)\s+black_end:\s*([\d.]+)", err)]
    return freezes, blacks


def classify(spans, placeholders, holds):
    out = []
    for a, b in spans:
        kind = "check"
        for ha, hb, nm in holds:
            ov = max(0.0, min(b, hb) - max(a, ha))
            if ov >= 0.8 * (b - a):
                kind = f"intended hold ({nm})"
        for sid, pa, pb in placeholders:
            if max(0.0, min(b, pb) - max(a, pa)) > 0.5 * (b - a):
                kind = f"placeholder ({sid})"
        out.append({"start_s": round(a, 3), "end_s": round(b, 3), "seconds": round(b - a, 3), "kind": kind,
                    "shots": [s for s, n in SHOTS if START[s] / FPS < b and (START[s] + n) / FPS > a]})
    return out


def cue_holds():
    holds = list(INTENDED_HOLDS)
    for sid, n in SHOTS:
        fp = os.path.join(RENDERS, f"{sid}_cues.json")
        if not os.path.exists(fp):
            continue
        try:
            d = json.load(open(fp))
        except (OSError, json.JSONDecodeError):
            continue
        for h in d.get("holds", []) if isinstance(d, dict) else []:
            if isinstance(h, list) and len(h) >= 2 and all(isinstance(z, (int, float)) for z in h[:2]):
                holds.append(((START[sid] + h[0]) / FPS, (START[sid] + h[1] + 1) / FPS, f"{sid} hold {h[0]}-{h[1]}"))
    return holds


def stream_info(path):
    pr = probe(path)
    v = next(s for s in pr["streams"] if s["codec_type"] == "video")
    a = next((s for s in pr["streams"] if s["codec_type"] == "audio"), None)
    info = {"size_bytes": int(pr["format"]["size"]), "container_duration_s": float(pr["format"]["duration"]),
            "video": {"codec": v["codec_name"], "width": v["width"], "height": v["height"], "fps": v["avg_frame_rate"],
                      "frames": int(v["nb_read_frames"]), "duration_s": float(v.get("duration", 0)), "start_s": float(v.get("start_time", 0)),
                      "pix_fmt": v["pix_fmt"], "color": [v.get("color_space"), v.get("color_primaries"), v.get("color_transfer"), v.get("color_range")]}}
    if a:
        info["audio"] = {"codec": a["codec_name"], "sample_rate": int(a["sample_rate"]), "channels": a["channels"],
                         "bit_rate": int(a.get("bit_rate", 0) or 0), "duration_s": float(a.get("duration", 0)), "start_s": float(a.get("start_time", 0))}
        info["av_start_offset_s"] = round(info["audio"]["start_s"] - info["video"]["start_s"], 6)
    return info


# ----------------------------------------------------------------------------- review sheets
def grab_frames(path, idx, w=480, h=270):
    idx = sorted(set(i for i in idx if 0 <= i < TOTAL))
    expr = "+".join(f"eq(n\\,{i})" for i in idx)
    cmd = ["ffmpeg", "-v", "error", "-i", path, "-map", "0:v:0", "-vf",
           f"select='{expr}',scale={w}:{h}:in_color_matrix=bt709:in_range=tv:flags=bicubic,format=rgb24", "-fps_mode", "passthrough",
           "-f", "rawvideo", "-"]
    raw = subprocess.run(cmd, capture_output=True, check=True).stdout
    fr = np.frombuffer(raw, np.uint8).reshape(-1, h, w, 3)
    got = {i: Image.fromarray(f) for i, f in zip(idx, fr)}
    for i in idx[len(fr):]:                  # output shorter than expected: show the hole instead of crashing
        got[i] = Image.new("RGB", (w, h), (120, 0, 0))
    return got


def shot_at(frame):
    for sid, n in SHOTS:
        if START[sid] <= frame < START[sid] + n:
            return sid, frame - START[sid]
    return "?", 0


def review_sheets(path, recs, sheet_png, trans_png):
    sheet_idx = list(range(0, TOTAL, 2 * FPS))
    cut_idx = []
    for sid, n in SHOTS[1:]:
        s = START[sid]
        cut_idx += [s - 1, s, s + 1]
    frames = grab_frames(path, sheet_idx + cut_idx)
    fs, fb = font(17), font(20)
    # contact sheet: every 2 s
    cols, tw, th = 8, 320, 180
    rows = (len(sheet_idx) + cols - 1) // cols
    im = Image.new("RGB", (cols * (tw + 8) + 8, rows * (th + 30) + 46), (250, 250, 248))
    d = ImageDraw.Draw(im)
    d.text((10, 10), f"{os.path.basename(path)} - one frame every 2 s (timecode mm:ss:ff at 30 fps)", fill=(0, 0, 0), font=fb)
    for k, i in enumerate(sheet_idx):
        x, y = 8 + (k % cols) * (tw + 8), 42 + (k // cols) * (th + 30)
        im.paste(frames[i].resize((tw, th), Image.LANCZOS), (x, y))
        sid, lf = shot_at(i)
        ph = "" if recs[sid]["status"] == "ok" else "  [placeholder]"
        d.text((x, y + th + 4), f"{tc(i)}  {sid} f{lf}{ph}", fill=(30, 30, 30), font=fs)
    im.save(sheet_png)
    # transitions: last frame before each cut + first two after
    tw, th = 480, 270
    im = Image.new("RGB", (3 * (tw + 10) + 10, (len(SHOTS) - 1) * (th + 64) + 50), (250, 250, 248))
    d = ImageDraw.Draw(im)
    d.text((10, 10), f"{os.path.basename(path)} - every cut: last frame before | first frame after | second frame after", fill=(0, 0, 0), font=fb)
    for r_, (sid, n) in enumerate(SHOTS[1:]):
        s = START[sid]
        prev = SHOTS[r_][0]
        y = 46 + r_ * (th + 64)
        note = {"S07a": "  (8-frame fade from white)"}.get(sid, "")
        d.text((10, y), f"{prev} -> {sid}   cut at {secs(s)} = frame {s} ({tc(s)}){note}", fill=(20, 20, 120), font=fb)
        for c, i in enumerate((s - 1, s, s + 1)):
            x = 10 + c * (tw + 10)
            im.paste(frames[i], (x, y + 26))
            sh, lf = shot_at(i)
            ph = "" if recs[sh]["status"] == "ok" else " [placeholder]"
            d.text((x + 6, y + 30), f"{sh} f{lf}{ph}", fill=(255, 255, 255), font=fs, stroke_width=2, stroke_fill=(0, 0, 0))
    im.save(trans_png)


# ----------------------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--draft", action="store_true")
    ap.add_argument("--skip-mix", action="store_true")
    ap.add_argument("--no-small", action="store_true")
    ap.add_argument("--name", default=os.path.basename(P),
                    help="film name for out/<name>.mp4 and out/<name>_small.mp4 (default: the project folder name)")
    args = ap.parse_args()
    suf = "_draft" if args.draft else ""
    os.makedirs(OUT, exist_ok=True)
    out_main = os.path.join(OUT, f"{args.name}{suf}.mp4")
    out_small = os.path.join(OUT, f"{args.name}{suf}_small.mp4")
    sheet_png = os.path.join(REVIEW, f"final_sheet{suf}.png")
    trans_png = os.path.join(REVIEW, f"final_transitions{suf}.png")
    verify_json = os.path.join(OUT, f"verify{suf}.json")

    print(f"== shots ({'draft' if args.draft else 'final'} mode)")
    recs = {}
    for sid, n in SHOTS:
        rec = validate(sid, n)
        rec["status"] = "ok" if not rec["problems"] else "placeholder"
        recs[sid] = rec
        flag = "ok " if rec["status"] == "ok" else "!! "
        extra = "; ".join(rec["problems"] + rec["warnings"])
        print(f"  {flag}{sid:5s} {rec['film_range']:>14s}  {n:3d} f  {extra}")
    bad = [s for s, _ in SHOTS if recs[s]["status"] != "ok"]
    if bad and not args.draft:
        print(f"\nREFUSING the final build: {len(bad)} shot(s) missing or wrong: {', '.join(bad)}")
        print("  fix the renders, or run with --draft to see the film with placeholder cards.")
        sys.exit(2)
    for s in bad:
        recs[s]["card"] = make_card(recs[s])

    mix_summary, mix_notes = None, []
    if not args.skip_mix:
        print("== refreshing the sound mix (tools/mix_audio.py)")
        mix_summary, mix_notes = refresh_mix()
        print(f"  {json.dumps(mix_summary, ensure_ascii=False)}")
        for nn in mix_notes:
            print(f"  note: {nn}")
    ok, mix_info = check_mix()
    if not ok:
        raise SystemExit(f"audio/mix.wav is not 48 kHz stereo 3,840,000 samples: {mix_info}")

    print("== encoding (one decode, one encode per output)")
    cmd, secs_taken = build(recs, args.draft, not args.no_small, out_main, out_small)
    small_note = None
    if not args.no_small and os.path.getsize(out_small) > SMALL_LIMIT:
        small_note = f"first small encode was {os.path.getsize(out_small)} bytes; re-encoded from the finished film with a 1500k cap"
        reencode_small(out_main, out_small, 1500)

    print("== verifying")
    main_info = stream_info(out_main)
    complete = main_info["video"]["frames"] == TOTAL and abs(main_info.get("audio", {}).get("duration_s", 0) - TOTAL / FPS) < 0.05
    main_info["complete"] = complete
    if not complete:
        print(f"  !! output is INCOMPLETE: {main_info['video']['frames']} frames, audio {main_info.get('audio', {}).get('duration_s')} s "
              f"(expected {TOTAL} frames / {TOTAL / FPS:.3f} s)")
    main_info["loudness"] = loudness(out_main)
    freezes, blacks = detect_still(out_main)
    placeholders = [(s, START[s] / FPS, (START[s] + n) / FPS) for s, n in SHOTS if recs[s]["status"] != "ok"]
    holds = cue_holds()
    rep = {"mode": "draft" if args.draft else "final", "generated": datetime.datetime.now().isoformat(timespec="seconds"),
           "present": [s for s, _ in SHOTS if recs[s]["status"] == "ok"], "missing_or_wrong": bad,
           "shots": [recs[s] for s, _ in SHOTS], "main": dict(main_info, file=os.path.relpath(out_main, P)),
           "freezes_over_1.5s": classify(freezes, placeholders, holds), "black_over_1.5s": classify(blacks, placeholders, holds),
           "intended_holds": [{"start_s": round(a, 3), "end_s": round(b, 3), "what": nm} for a, b, nm in holds],
           "mix": {"refreshed": not args.skip_mix, "summary": mix_summary, "notes": mix_notes, "wav": mix_info},
           "encode_seconds": round(secs_taken, 1), "ffmpeg_cmd": " ".join(c if " " not in c else f"'{c}'" for c in cmd)}
    # cue keys the mixer could not map (silence) and the ones it mapped by name only - for a human decision
    mb = mix_report_bits()
    rep["unmapped_cues"], rep["heuristic_cues"] = mb.get("unmapped_cues"), mb.get("heuristic_cues")
    rep["mix"].update({k: mb.get(k) for k in ("limiter_budget_db", "limiter_top5", "limiter_budget_trims", "music_peak_taming",
                                              "cue_files_read", "overview_png")})
    rep["inputs_snapshotted"] = [recs[s].get("snapshot_source") for s, _ in SHOTS if recs[s].get("snapshot_source")]
    if not args.no_small:
        si = stream_info(out_small)
        si["loudness"] = loudness(out_small)
        si["under_25MB"] = si["size_bytes"] < SMALL_LIMIT
        si["file"] = os.path.relpath(out_small, P)
        if small_note:
            si["note"] = small_note
        rep["small"] = si
    print("== review sheets")
    review_sheets(out_main, recs, sheet_png, trans_png)
    rep["review"] = [os.path.relpath(sheet_png, P), os.path.relpath(trans_png, P)]
    with open(verify_json, "w") as f:
        json.dump(rep, f, indent=1, ensure_ascii=False)
    shutil.rmtree(SNAP, ignore_errors=True)

    m = rep["main"]
    print("\n================ summary ================")
    print(f"mode: {rep['mode']}   present {len(rep['present'])}/18: {', '.join(rep['present']) or '-'}")
    print(f"missing or wrong: {', '.join(bad) or 'none'}")
    for s in bad:
        print(f"   {s}: {'; '.join(recs[s]['problems'])}")
    print(f"film: {m['file']}  {m['size_bytes'] / 1e6:.1f} MB  {m['video']['width']}x{m['video']['height']} {m['video']['fps']} fps  "
          f"{m['video']['frames']} frames  video {m['video']['duration_s']:.3f} s  audio {m['audio']['duration_s']:.3f} s  "
          f"A/V start offset {m['av_start_offset_s']:+.4f} s  colour {'/'.join(str(c) for c in m['video']['color'])}")
    lo = m["loudness"]
    print(f"loudness (muxed AAC): I {lo['integrated_lufs']} LUFS  TP {lo['true_peak_dbtp']} dBTP  LRA {lo['lra_lu']} LU")
    um, hc = rep["unmapped_cues"], rep["heuristic_cues"]
    if um is None:
        print("UNMAPPED CUES: unknown (audio/analysis/mix_report.json missing)")
    else:
        print(f"UNMAPPED CUES: {len(um) or 'none'}" + "".join(f"\n   {u['shot']} {u['key']} = {u['value']} ({u['reason']})" for u in um))
        if hc:
            print(f"closest-sound guesses: {len(hc)}" + "".join(f"\n   {h['shot']} {h['key']} -> {h['sound']}" for h in hc))
    for u in rep["mix"].get("limiter_top5") or []:
        print(f"limiter GR {u['gr_db']:+.2f} dB at {u['t']:.3f} s ({u['shot']}, {u['dominant']})")
    print("inputs snapshotted:" + "".join(f"\n   {x['file']}  {x['size_bytes']} bytes  mtime {x['mtime']}"
                                          + ("  CHANGED DURING CLONE" if x["changed_during_clone"] else "") for x in rep["inputs_snapshotted"]))
    if "small" in rep:
        sm = rep["small"]
        print(f"small: {sm['file']}  {sm['size_bytes'] / 1e6:.2f} MB ({'under' if sm['under_25MB'] else 'OVER'} 25 MB)  "
              f"{sm['video']['width']}x{sm['video']['height']}  {sm['video']['frames']} frames  I {sm['loudness']['integrated_lufs']} LUFS  "
              f"TP {sm['loudness']['true_peak_dbtp']} dBTP")
    for key in ("freezes_over_1.5s", "black_over_1.5s"):
        lst = rep[key]
        print(f"{key}: {len(lst)}" + "".join(f"\n   {z['start_s']:.2f}-{z['end_s']:.2f} s ({z['seconds']:.2f} s) {z['kind']} {','.join(z['shots'])}" for z in lst))
    print(f"review: {rep['review'][0]}, {rep['review'][1]}\nverify: {os.path.relpath(verify_json, P)}   encode {secs_taken:.0f} s")
    if not complete:
        print("RESULT: INCOMPLETE OUTPUT (see above)")
        sys.exit(3)


if __name__ == "__main__":
    main()
