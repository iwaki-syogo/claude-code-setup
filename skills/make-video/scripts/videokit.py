#!/usr/bin/env python3
"""Audio pipeline and checks for HyperFrames videos. Run through the `vk` wrapper.

  vk doctor                      check every dependency
  vk new <slug> [--portrait]     create a project under ~/videos/
  vk voice <project>             narration from audio.json -> assets/vo.wav, cues.json
  vk music-search [--tag T]      list tracks whose license allows online ads
  vk music-fetch <id>            download one track into the shared library, analyse it
  vk mix <project>               place voice, music and effects into index.html
  vk verify <project> <mp4>      measure the render; exit 1 on a failed check
  vk build <project> [--no-render]   voice + mix + check + render + verify, quietly
"""
import argparse
import difflib
import hashlib
import html as htmllib
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
import wave
from datetime import date
from pathlib import Path

import numpy as np

HOME = Path.home()
ENGINE = "http://127.0.0.1:10101"
VIDEOS = Path(os.environ.get("VK_VIDEOS_DIR", HOME / "videos"))
LIBRARY = HOME / ".hyperframes/music-library"
PLUGIN_ROOT = HOME / ".claude/plugins/cache/hyperframes/hyperframes"
SKILL_DIR = Path(__file__).resolve().parent.parent
DEFAULT_STYLE = 1878365376  # Kohaku, normal
RATE = 48000
FREE_LICENSE = "Mixkit Stock Music Free License"
BEGIN, END = "<!-- audio:begin -->", "<!-- audio:end -->"
USER_AGENT = {"User-Agent": "Mozilla/5.0"}


def die(message):
    print(f"error: {message}", file=sys.stderr)
    sys.exit(2)


def run(*cmd, **kw):
    return subprocess.run([str(c) for c in cmd], capture_output=True, text=True, check=True, **kw)


def plugin_dir():
    versions = sorted(
        (p for p in PLUGIN_ROOT.glob("*") if p.is_dir()),
        key=lambda p: [int(x) if x.isdigit() else 0 for x in p.name.split(".")],
    )
    if not versions:
        die(f"HyperFrames plugin not found under {PLUGIN_ROOT}")
    return versions[-1]


def hf(*args, cwd=None):
    cli = plugin_dir() / "skills/hyperframes/scripts/plugin-cli.mjs"
    return subprocess.run(["node", str(cli), *map(str, args)], capture_output=True, text=True, cwd=cwd)


def db(value):
    return 20 * np.log10(max(float(value), 1e-9))


def rms(x):
    return float(np.sqrt(np.mean(np.square(x)))) if len(x) else 0.0


def load(path, channels=1, start=None, length=None):
    cmd = ["ffmpeg", "-v", "error"]
    if start is not None:
        cmd += ["-ss", str(start)]
    if length is not None:
        cmd += ["-t", str(length)]
    cmd += ["-i", str(path)]
    source = int(run("ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries", "stream=channels", "-of", "csv=p=0", path).stdout.strip())
    if channels == 1 and source == 2:
        # "-ac 1" with float output sums at 0.707 each, which reads 3 dB too loud.
        cmd += ["-af", "pan=mono|c0=0.5*c0+0.5*c1"]
    elif channels == 2 and source == 1:
        cmd += ["-af", "pan=stereo|c0=c0|c1=c0"]
    elif channels != source and channels != 1:
        cmd += ["-ac", str(channels)]
    elif channels == 1 and source > 2:
        cmd += ["-ac", "1"]
    cmd += ["-ar", str(RATE), "-f", "f32le", "-"]
    pcm = subprocess.run(cmd, capture_output=True, check=True).stdout
    data = np.frombuffer(pcm, dtype=np.float32).copy()
    return data.reshape(-1, channels) if channels > 1 else data


def save(path, data):
    channels = data.shape[1] if data.ndim == 2 else 1
    with wave.open(str(path), "wb") as out:
        out.setnchannels(channels)
        out.setsampwidth(2)
        out.setframerate(RATE)
        out.writeframes((np.clip(data, -1, 1) * 32767).astype(np.int16).tobytes())


def engine(path, params=None, body=None, method="GET"):
    url = ENGINE + path + ("?" + urllib.parse.urlencode(params) if params else "")
    data = json.dumps(body).encode() if body is not None else None
    headers = {"Content-Type": "application/json"} if data else {}
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(request, timeout=300) as response:
        return response.read()


def engine_up():
    try:
        engine("/version")
        return True
    except (urllib.error.URLError, OSError):
        return False


def project_paths(project):
    base = Path(project).expanduser().resolve()
    if not (base / "index.html").is_file():
        die(f"{base} has no index.html")
    return base


def read_spec(base):
    path = base / "audio.json"
    if not path.is_file():
        die(f"{path} not found; see references/audio-json.md")
    return json.loads(path.read_text(encoding="utf-8"))


def speech_mask(length, cues):
    mask = np.zeros(length, dtype=bool)
    for cue in cues:
        mask[int(cue["start"] * RATE): int(cue["end"] * RATE)] = True
    return mask


# ---------------------------------------------------------------- doctor


def cmd_doctor(_args):
    problems = 0
    for tool in ("ffmpeg", "ffprobe", "node"):
        found = shutil.which(tool)
        print(("ok  " if found else "FAIL"), tool, found or "not on PATH")
        problems += not found
    print("ok  ", "HyperFrames", plugin_dir().name)
    if engine_up():
        print("ok  ", "voice engine", json.loads(engine("/version")))
    else:
        problems += 1
        print("FAIL", "voice engine not running. Ask the person to run:")
        print("     ! ~/.claude/skills/make-video/scripts/aivis-start.sh")
    plist = HOME / "Library/LaunchAgents/com.user.aivis-engine.plist"
    print("ok  " if plist.exists() else "note", "autostart", "installed" if plist.exists() else "not installed (scripts/install-engine-autostart.sh)")
    telemetry = HOME / ".hyperframes/config.json"
    off = telemetry.exists() and json.loads(telemetry.read_text()).get("telemetryEnabled") is False
    print("ok  " if off else "FAIL", "telemetry", "off" if off else "ON; run hyperframes telemetry disable")
    problems += not off
    tracks = sorted(LIBRARY.glob("*.json")) if LIBRARY.exists() else []
    print("ok  ", "music library", f"{len(tracks)} track(s) in {LIBRARY}")
    sys.exit(1 if problems else 0)


# ---------------------------------------------------------------- new


def cmd_new(args):
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", args.slug):
        die("slug must be lowercase letters, digits and hyphens")
    VIDEOS.mkdir(parents=True, exist_ok=True)
    base = VIDEOS / args.slug
    if base.exists():
        die(f"{base} already exists")
    cmd = ["init", args.slug, "--non-interactive", "--skip-transcribe", "--example", "blank"]
    if args.portrait:
        cmd += ["--resolution", "portrait"]
    result = hf(*cmd, cwd=VIDEOS)
    if result.returncode or not (base / "index.html").is_file():
        die(result.stdout + result.stderr)
    page = (base / "index.html").read_text(encoding="utf-8")
    page = page.replace('<html lang="en">', '<html lang="ja">')
    page = page.replace("--font-display: sans-serif;", '--font-display: "Noto Sans JP", sans-serif;')
    page = re.sub(r"(\n\s*)</div>(\s*<script>)", rf"\1  {BEGIN}\1  {END}\1</div>\2", page, count=1)
    page = re.sub(
        r'\s*<h1 id="title".*?</h1>',
        '\n      <!-- A scene: <div id="s-hook" class="clip scene" data-line="hook" data-to-line="hook" data-track-index="0">...</div> -->',
        page, flags=re.S,
    )
    page = page.replace("const tl = gsap.timeline({ paused: true });", 'const tl = gsap.timeline({ paused: true });\n      const T = window.__t; // T["hook"], T["hook.end"], T["press.tap"]: seconds from audio.json, filled in by vk mix')
    (base / "index.html").write_text(page, encoding="utf-8")
    guide = (
        "# Video project\n\nBuilt with the make-video skill (~/.claude/skills/make-video/SKILL.md). "
        "Follow that skill. Use its `vk` and `hf` wrappers, not npx. No HeyGen, no publish, no cloud render.\n"
    )
    (base / "CLAUDE.md").write_text(guide, encoding="utf-8")
    (base / "AGENTS.md").write_text(guide, encoding="utf-8")
    package = json.loads((base / "package.json").read_text(encoding="utf-8"))
    package["scripts"] = {}
    (base / "package.json").write_text(json.dumps(package, indent=2) + "\n", encoding="utf-8")
    (base / "assets").mkdir(exist_ok=True)
    (base / "audio.json").write_text(
        json.dumps({"voice": {"speed": 1.1}, "lines": [], "sfx": [], "music": None}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(base)


# ---------------------------------------------------------------- voice


def synthesize(text, style, speed, intonation, cache):
    key = hashlib.sha256(json.dumps([text, style, speed, intonation]).encode()).hexdigest()[:16]
    wav, kana_file = cache / f"{key}.wav", cache / f"{key}.json"
    if not (wav.exists() and kana_file.exists()):
        if not engine_up():
            die("voice engine not running. Ask the person to run: ! ~/.claude/skills/make-video/scripts/aivis-start.sh")
        query = json.loads(engine("/audio_query", {"text": text, "speaker": style}, method="POST"))
        query["speedScale"] = speed
        query["intonationScale"] = intonation
        wav.write_bytes(engine("/synthesis", {"speaker": style}, body=query, method="POST"))
        phrases = ["".join(m["text"] for m in p["moras"]) for p in query["accent_phrases"]]
        kana_file.write_text(json.dumps(phrases, ensure_ascii=False), encoding="utf-8")
    return wav, json.loads(kana_file.read_text(encoding="utf-8"))


def phrase_starts(audio, phrases):
    """Estimate when each phrase begins. The engine reports no durations, so split the real
    sound segments between pauses by mora count. Accurate to roughly 0.1-0.2 s."""
    frame = int(0.01 * RATE)
    usable = len(audio) - len(audio) % frame
    energy = np.sqrt(np.mean(np.square(audio[:usable].reshape(-1, frame)), axis=1))
    loud = energy > 10 ** (-40 / 20)
    segments, begin, quiet = [], None, 0
    for i, on in enumerate(loud):
        if on:
            if begin is None:
                begin = i
            quiet = 0
        elif begin is not None:
            quiet += 1
            if quiet >= 8:
                segments.append((begin, i - quiet + 1))
                begin = None
    if begin is not None:
        segments.append((begin, len(loud)))
    if not segments:
        return [0.0] * len(phrases)
    count = [max(len(re.sub(r"[,.?!、。？！]", "", p)), 1) for p in phrases]
    groups, current = [], []
    for i, phrase in enumerate(phrases):
        current.append(i)
        if re.search(r"[,.?!、。？！]$", phrase):
            groups.append(current)
            current = []
    if current:
        groups.append(current)
    if len(groups) != len(segments):
        groups, segments = [list(range(len(phrases)))], [(segments[0][0], segments[-1][1])]
    out = [0.0] * len(phrases)
    for group, (first, last) in zip(groups, segments):
        span, total, used = last - first, sum(count[i] for i in group), 0
        for i in group:
            out[i] = (first + span * used / total) * 0.01
            used += count[i]
    return out


KANA_MARKS = r"[,.?!、。？！\\s]"


def word_kana(word, style, cache):
    """The engine's reading of a word, so a mark can be written in ordinary Japanese."""
    key = cache / ("word-" + hashlib.sha256(f"{word}|{style}".encode()).hexdigest()[:16] + ".txt")
    if not key.exists():
        if not engine_up():
            die("voice engine not running. Ask the person to run: ! ~/.claude/skills/make-video/scripts/aivis-start.sh")
        query = json.loads(engine("/audio_query", {"text": word, "speaker": style}, method="POST"))
        key.write_text("".join(m["text"] for p in query["accent_phrases"] for m in p["moras"]), encoding="utf-8")
    return re.sub(KANA_MARKS, "", key.read_text(encoding="utf-8"))


def mark_time(kana, marks, line_end):
    """Time of `kana` inside a line: find it in the line's reading, then interpolate within its phrase."""
    chars = []
    for index, mark in enumerate(marks):
        clean = re.sub(KANA_MARKS, "", mark["kana"])
        next_start = marks[index + 1]["start"] if index + 1 < len(marks) else line_end
        for position in range(len(clean)):
            chars.append(mark["start"] + (next_start - mark["start"]) * position / max(len(clean), 1))
    joined = "".join(re.sub(KANA_MARKS, "", m["kana"]) for m in marks)
    at = joined.find(kana)
    return None if at < 0 or not kana else round(chars[at], 3)


def trim_tail(audio, threshold_db=-40):
    level = 10 ** (threshold_db / 20)
    frame = int(0.01 * RATE)
    usable = len(audio) - len(audio) % frame
    energy = np.sqrt(np.mean(np.square(audio[:usable].reshape(-1, frame)), axis=1))
    loud = np.nonzero(energy > level)[0]
    if not len(loud):
        return audio[:0]
    end = min((loud[-1] + 2) * frame, len(audio))
    out = audio[:end].copy()
    fade = min(int(0.03 * RATE), len(out))
    out[-fade:] *= np.linspace(1, 0, fade)
    return out


def cmd_voice(args):
    base = project_paths(args.project)
    spec = read_spec(base)
    if not spec.get("lines"):
        die("audio.json has no lines")
    voice = spec.get("voice", {})
    style = voice.get("style_id", DEFAULT_STYLE)
    speed = voice.get("speed", 1.1)
    intonation = voice.get("intonation", 1.0)
    gap, start, tail = voice.get("gap", 0.12), voice.get("start", 0.25), voice.get("tail", 1.3)
    cache = base / ".cache/voice"
    cache.mkdir(parents=True, exist_ok=True)

    cues, pieces, t = [], [], start
    used_ids = set()
    for i, raw in enumerate(spec["lines"], 1):
        line = {"text": raw} if isinstance(raw, str) else raw
        spoken = line.get("say", line["text"])
        wav, phrases = synthesize(spoken, line.get("style_id", style), line.get("speed", speed), intonation, cache)
        audio = trim_tail(load(wav))
        if line.get("at") is not None:
            if line["at"] < t - 0.001:
                die(f"line {i} is pinned at {line['at']}s but the previous line ends at {t:.2f}s")
            t = line["at"]
        marks = [{"kana": k, "start": round(t + o, 3)} for k, o in zip(phrases, phrase_starts(audio, phrases))]
        end = round(t + len(audio) / RATE, 3)
        line_id = line.get("id")
        if line_id is not None:
            if not re.fullmatch(r"[a-z][a-z0-9_-]*", line_id):
                die(f"line {i}: id {line_id!r} must be lowercase letters, digits, - or _, starting with a letter")
            if line_id in used_ids:
                die(f"line {i}: id {line_id!r} is used twice")
            used_ids.add(line_id)
        named = {}
        for name, word in line.get("marks", {}).items():
            reading = word_kana(word, line.get("style_id", style), cache)
            when = mark_time(reading, marks, end)
            if when is None:
                die(f"line {i}: mark {name!r}: {word!r} reads {reading}, not found in {' '.join(phrases)}. Write the mark in kana taken from this line.")
            named[name] = when
        cues.append({
            "line": i, "id": line_id, "text": line["text"], "kana": " ".join(phrases), "start": round(t, 3),
            "end": end, "phrases": marks, "marks": named,
        })
        pieces.append((t, audio))
        t += len(audio) / RATE + line.get("gap_after", gap)
        if re.search(r"[A-Za-z0-9]", spoken):
            print(f"warn line {i}: letters or digits are read unpredictably; check the kana below or add \"say\"")
    total = round(cues[-1]["end"] + tail, 1)
    if spec.get("duration"):
        total = max(total, float(spec["duration"]))

    track = np.zeros(int(total * RATE) + 1, dtype=np.float32)
    for begin, audio in pieces:
        at = int(begin * RATE)
        track[at: at + len(audio)] += audio
    peak = float(np.abs(track).max()) or 1.0
    track *= 10 ** (-3 / 20) / peak
    (base / "assets").mkdir(exist_ok=True)
    save(base / "assets/vo.wav", track)
    (base / "cues.json").write_text(json.dumps({"total": total, "cues": cues}, ensure_ascii=False, indent=1), encoding="utf-8")

    print(f"total {total}s, {len(cues)} lines")
    if spec.get("limit_seconds") and total > spec["limit_seconds"]:
        print(f"warn: {total}s is over the limit of {spec['limit_seconds']}s; shorten the script before building scenes")
    for cue in cues:
        marks = " | ".join(f"{m['kana']}@{m['start']:.2f}" for m in cue["phrases"])
        label = cue.get("id") or f"#{cue['line']}"
        named = "  marks: " + ", ".join(f"{k}@{v:.2f}" for k, v in cue["marks"].items()) if cue["marks"] else ""
        print(f"{label:>10} {cue['start']:7.2f}-{cue['end']:7.2f}  {cue['text']}\n{'':30}{marks}{named}")


# ---------------------------------------------------------------- music


def parse_tracks(page):
    pattern = (
        r'"name":"([^"]+)","genre":"([^"]+)","byArtist":"([^"]+)","duration":"PT(?:(\d+)M)?(?:(\d+)S)?",'
        r'"url":"(https://assets\.mixkit\.co/music/(\d+)/\d+\.mp3)".{0,120}?"copyrightNotice":"([^"]+)"'
    )
    out = []
    for name, genre, artist, mins, secs, url, track_id, notice in re.findall(pattern, page):
        out.append({
            "id": int(track_id), "title": htmllib.unescape(name), "genre": genre.encode().decode("unicode_escape"),
            "artist": artist, "seconds": int(mins or 0) * 60 + int(secs or 0), "url": url, "license": notice,
        })
    return out


def fetch_text(url):
    request = urllib.request.Request(url, headers=USER_AGENT)
    with urllib.request.urlopen(request, timeout=30) as response:
        return response.read().decode("utf-8", "replace")


def listing(tag, page):
    url = f"https://mixkit.co/free-stock-music/tag/{tag}/" + (f"?page={page}" if page > 1 else "")
    return url, parse_tracks(fetch_text(url))


def cmd_music_search(args):
    if args.local:
        for meta_file in sorted(LIBRARY.glob("*.json")):
            m = json.loads(meta_file.read_text(encoding="utf-8"))
            print(f"{m['id']:>5}  {m['seconds']:>5.0f}s  {m['bpm']:>5} BPM  {m['genre'][:18]:18}  {m['title']} / {m['artist']}")
        return
    seen = {}
    for page in range(1, args.pages + 1):
        _url, tracks = listing(args.tag, page)
        for track in tracks:
            seen[track["id"]] = track
    if not seen:
        die(f"no tracks parsed for tag {args.tag!r}; the page layout may have changed")
    wanted = args.genre.lower() if args.genre else None
    for track in seen.values():
        if wanted and wanted not in track["genre"].lower():
            continue
        mark = "" if track["license"] == FREE_LICENSE else "  [NOT THE FREE LICENSE: do not use]"
        print(f"{track['id']:>5}  {track['seconds']:>4}s  {track['genre'][:18]:18}  {track['title']} / {track['artist']}{mark}")


def analyse_music(path):
    audio = load(path)
    second = RATE
    levels = np.array([db(rms(audio[i: i + second])) for i in range(0, len(audio) - second, second)])
    window = min(16, max(len(levels) - 1, 1))
    candidates = range(max(len(levels) - window, 1))
    best = max(candidates, key=lambda i: float(np.mean(levels[i: i + window])) / 10 - float(np.std(levels[i: i + window])))
    hop = 1024
    usable = len(audio) - len(audio) % hop
    envelope = np.sqrt(np.mean(np.square(audio[:usable].reshape(-1, hop)), axis=1))
    flux = np.maximum(np.diff(envelope), 0)
    flux = flux - flux.mean()
    spectrum = np.fft.rfft(flux, 2 * len(flux))
    corr = np.fft.irfft(spectrum * np.conj(spectrum))[: len(flux)]
    low, high = int(60 / 180 * RATE / hop), int(60 / 70 * RATE / hop)
    lag = low + int(np.argmax(corr[low:high]))
    loud = np.nonzero(levels > float(np.median(levels)) - 10)[0]
    return {
        "seconds": round(len(audio) / RATE, 2),
        "steady_start": int(best),
        "body_end": int(loud[-1]) + 1 if len(loud) else len(levels),
        "section_rms_db": round(float(np.mean(levels[best: best + window])), 1),
        "bpm": round(60 * RATE / hop / lag, 1),
    }


def cmd_music_fetch(args):
    LIBRARY.mkdir(parents=True, exist_ok=True)
    meta_path = LIBRARY / f"mixkit-{args.id}.json"
    if meta_path.exists() and not args.force:
        print(meta_path.read_text(encoding="utf-8"))
        return
    found, source = None, None
    for tag in [args.tag, "corporate", "business", "happy", "upbeat", "electronic"]:
        if not tag:
            continue
        for page in range(1, 6):
            try:
                source, tracks = listing(tag, page)
            except urllib.error.HTTPError:
                break
            found = next((t for t in tracks if t["id"] == args.id), None)
            if found or not tracks:
                break
        if found:
            break
    if not found:
        die(f"track {args.id} not on the listing pages searched; pass --tag with the tag you found it under")
    if found["license"] != FREE_LICENSE:
        die(f"track {args.id} carries {found['license']!r}, not the free license; do not use it")
    target = LIBRARY / f"mixkit-{args.id}.mp3"
    request = urllib.request.Request(found["url"], headers=USER_AGENT)
    with urllib.request.urlopen(request, timeout=120) as response:
        target.write_bytes(response.read())
    found.update(analyse_music(target))
    excerpt = LIBRARY / f".excerpt-{args.id}.wav"
    save(excerpt, load(target, start=found["steady_start"], length=30))
    result = hf("transcribe", excerpt, "--model", "small", "--language", "ja", "--json", cwd=LIBRARY)
    words = None
    for row in result.stdout.splitlines():
        if row.startswith('{"ok"'):
            words = json.loads(row).get("wordCount")
    found["whisper_words_in_30s"] = words
    excerpt.unlink(missing_ok=True)
    (LIBRARY / "transcript.json").unlink(missing_ok=True)
    found.update({
        "source_page": source, "license_url": "https://mixkit.co/license/#musicFree",
        "file": target.name, "fetched_on": date.today().isoformat(),
    })
    meta_path.write_text(json.dumps(found, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(found, ensure_ascii=False, indent=1))
    if words and words > 8:
        print(f"warn: whisper heard {words} words in 30 s, so this track may have vocals; prefer another under narration")


def build_music(meta, offset, length):
    audio = load(LIBRARY / meta["file"], channels=2)
    begin = int(offset * RATE)
    body = audio[begin: int(meta["body_end"] * RATE)]
    need = int(length * RATE)
    if len(body) >= need:
        return body[:need]
    fade = int(2 * RATE)
    if len(body) <= fade * 2:
        die("track is too short to loop")
    ramp_in = np.linspace(0, 1, fade)[:, None]
    result = body
    while len(result) < need:
        head = result[:-fade]
        joint = result[-fade:] * (1 - ramp_in) + body[:fade] * ramp_in
        result = np.concatenate([head, joint, body[fade:]])
    return result[:need]


def ducking_points(cues, total, bed, lift, ramp=0.3, min_gap=1.2):
    """Volume points: bed under speech, lifted across silences long enough to notice."""
    points = [(0.0, lift if cues[0]["start"] >= min_gap else bed)]
    if cues[0]["start"] >= min_gap:
        points += [(cues[0]["start"] - ramp, lift), (cues[0]["start"], bed)]
    for current, following in zip(cues, cues[1:]):
        if following["start"] - current["end"] >= min_gap:
            points += [
                (current["end"], bed), (current["end"] + ramp, lift),
                (following["start"] - ramp, lift), (following["start"], bed),
            ]
    points.append((cues[-1]["end"], bed))
    if total - cues[-1]["end"] > ramp:
        points.append((cues[-1]["end"] + ramp, lift))
    return [(round(t, 3), round(v, 4)) for t, v in points]


def automation_attr(points):
    lane = {"target": "volume", "points": [{"t": t, "v": v} for t, v in points]}
    return htmllib.escape(json.dumps({"version": 1, "lanes": [lane]}, separators=(",", ":")), quote=True)


# ---------------------------------------------------------------- mix


def sfx_library():
    folder = plugin_dir() / "skills/media-use/audio/assets/sfx"
    return folder, json.loads((folder / "manifest.json").read_text(encoding="utf-8"))


def sound_onset(path):
    audio = load(path)
    loud = np.nonzero(np.abs(audio) > 10 ** (-40 / 20))[0]
    return float(loud[0]) / RATE if len(loud) else 0.0


def active_db(path):
    """Loudness while the sound is actually sounding, so a short click and a long boom compare fairly."""
    audio = load(path)
    frame = int(0.01 * RATE)
    usable = len(audio) - len(audio) % frame
    if not usable:
        return -60.0
    energy = np.sqrt(np.mean(np.square(audio[:usable].reshape(-1, frame)), axis=1))
    on = energy[energy > 10 ** (-40 / 20)]
    return db(np.sqrt(np.mean(np.square(on)))) if len(on) else -60.0


def audio_tags(page):
    tags = []
    for tag in re.findall(r"<audio\b[^>]*>", page):
        attrs = dict(re.findall(r'([\w-]+)="([^"]*)"', tag))
        tags.append(attrs)
    return tags


def contributions(base, cues, total):
    """How loud each non-voice clip is across the spoken parts, largest first, plus the combined level."""
    page = (base / "index.html").read_text(encoding="utf-8")
    size = int(total * RATE) + 1
    mask = speech_mask(size, cues)
    spoken = max(int(mask.sum()), 1)
    rows, energy = [], 0.0
    for attrs in audio_tags(page):
        if attrs.get("id") == "vo":
            continue
        audio = load(base / attrs["src"])
        at = int(float(attrs.get("data-start", 0)) * RATE)
        audio = audio[: max(size - at, 0)]
        gain = np.full(len(audio), float(attrs.get("data-volume", 1)), dtype=np.float32)
        if attrs.get("data-automation"):
            lane = json.loads(htmllib.unescape(attrs["data-automation"]))["lanes"][0]["points"]
            times = np.arange(len(audio)) / RATE
            gain = gain * np.interp(times, [p["t"] for p in lane], [p["v"] for p in lane])
        part = float(np.sum(np.square(audio * gain)[mask[at: at + len(audio)]]))
        energy += part
        rows.append((part, attrs.get("id"), Path(attrs["src"]).stem))
    rows.sort(reverse=True, key=lambda r: r[0])
    named = [(db(np.sqrt(part / spoken)), clip, stem) for part, clip, stem in rows if part > 0]
    return named, db(np.sqrt(energy / spoken))


def line_index(cues, ref, where):
    """Zero-based index for a line id, or for a 1-based number (numbers shift when lines are inserted)."""
    text = str(ref)
    if text.isdigit():
        number = int(text)
        if not 1 <= number <= len(cues):
            die(f"{where}: line {number} does not exist; the script has {len(cues)} lines")
        print(f"warn: {where} uses line number {number}; give the line an id, because numbers shift when lines are inserted")
        return number - 1
    for index, cue in enumerate(cues):
        if cue.get("id") == text:
            return index
    die(f"{where}: no line has id {text!r}; ids are {[c.get('id') for c in cues if c.get('id')]}")


def scene_coverage(page, cues, total):
    """Spoken lines that no .scene element covers. Returns None when the project has no .scene elements."""
    spans = []
    for tag in re.findall(r"<[a-zA-Z][^<>]*>", re.sub(r"<!--.*?-->", "", page, flags=re.S)):
        attrs = dict(re.findall(r'([\w-]+)="([^"]*)"', tag))
        if "scene" in attrs.get("class", "").split() and "data-start" in attrs and "data-duration" in attrs:
            start = float(attrs["data-start"])
            spans.append((start, start + float(attrs["data-duration"]), attrs.get("id", "?")))
    if not spans:
        return None
    grid = np.zeros(int(total * 100) + 2, dtype=bool)
    for start, end, _ in spans:
        grid[int(start * 100): int(end * 100)] = True
    missing = []
    for cue in cues:
        window = grid[int(cue["start"] * 100): int(cue["end"] * 100)]
        hole = float((~window).sum()) / 100
        if hole > 0.3:
            missing.append((cue, hole))
    end_hole = float((~grid[int(cues[-1]["end"] * 100): int(total * 100)]).sum()) / 100 if cues else 0
    return {"missing": missing, "tail": end_hole, "spans": sorted(spans)}


def bind_cues(page, cues, total):
    """Resolve data-line attributes into data-start and data-duration, so scenes follow the script."""
    starts = [c["start"] for c in cues]

    def resolve(match):
        tag = match.group(0)
        attrs = dict(re.findall(r'([\w-]+)="([^"]*)"', tag))
        name = attrs.get("id", "?")
        index = line_index(cues, attrs["data-line"], f"#{name} data-line")
        cue = cues[index]
        begin = starts[index]
        if attrs.get("data-mark"):
            if attrs["data-mark"] not in cue["marks"]:
                die(f"#{name}: line {attrs['data-line']} has no mark {attrs['data-mark']!r}; it has {list(cue['marks'])}")
            begin = cue["marks"][attrs["data-mark"]]
        elif index == 0 and "data-line-offset" not in attrs:
            begin = 0.0  # the first scene shows from the first frame, before the voice starts
        begin += float(attrs.get("data-line-offset", 0))
        last = line_index(cues, attrs.get("data-to-line", attrs["data-line"]), f"#{name} data-to-line") + 1
        if last - 1 < index:
            die(f"#{name}: data-to-line comes before data-line")
        finish = starts[last] if last < len(cues) else total
        tag = re.sub(r'\sdata-(start|duration)="[^"]*"', "", tag)
        return re.sub(r"(\s*/?>)$", f' data-start="{round(max(begin, 0), 3)}" data-duration="{round(finish - max(begin, 0), 3)}"\\1', tag)

    parts = re.split(r"(<!--.*?-->)", page, flags=re.S)
    bound = 0
    for index, part in enumerate(parts):
        if not part.startswith("<!--"):
            parts[index], count = re.subn(r'<[a-zA-Z][^<>]*\bdata-line="[^"]+"[^<>]*>', resolve, part)
            bound += count
    page = "".join(parts)
    times = {"total": total}
    for cue in cues:
        if cue.get("id"):
            times[cue["id"]] = cue["start"]
            times[cue["id"] + ".end"] = cue["end"]
            for mark, when in cue["marks"].items():
                times[f"{cue['id']}.{mark}"] = when
    data = json.dumps(times, ensure_ascii=False, separators=(",", ":"))
    block = (
        '<script id="cues">window.__t=new Proxy(' + data + ',{get(o,k){if(typeof k==="string"&&!(k in o))'
        'throw new Error("unknown line or mark: "+k);return o[k];}});</script>'
    )
    page = re.sub(r'<script id="cues">.*?</script>\s*', "", page, flags=re.S)
    page = re.sub(r"(<script>)", block.replace("\\", "\\\\") + "\n    \\1", page, count=1)
    return page, bound


def cmd_mix(args):
    base = project_paths(args.project)
    spec = read_spec(base)
    page = (base / "index.html").read_text(encoding="utf-8")
    if BEGIN not in page or END not in page:
        die(f"index.html needs {BEGIN} and {END} inside the root element")
    cue_file = base / "cues.json"
    cues = json.loads(cue_file.read_text(encoding="utf-8"))["cues"] if cue_file.exists() else []
    if cues:
        total = json.loads(cue_file.read_text(encoding="utf-8"))["total"]
    elif spec.get("duration"):
        total = float(spec["duration"])
    else:
        die("no cues.json and no duration in audio.json")

    tags, credits = [], []
    if cues:
        tags.append(f'<audio id="vo" class="clip" src="assets/vo.wav" data-start="0" data-duration="{total}" data-track-index="1"></audio>')
        voice = load(base / "assets/vo.wav")
        speech = voice[speech_mask(len(voice), cues)]
        voice_db = db(rms(speech))
        style = spec.get("voice", {}).get("style_id", DEFAULT_STYLE)
        speaker = "コハク" if style == DEFAULT_STYLE else f"style {style}"
        # License wording is deliberately not asserted: the per-model license of the voice
        # was not verified against its AivisHub page (checked 2026-11-07; only the ACML
        # explainer was reachable). Confirm the model's terms at the distribution page.
        credits.append(f"- Narration: AivisSpeech Engine, {speaker} (ACML 1.0; check the usage terms at the distribution page)")

    music = spec.get("music")
    if music:
        meta_path = LIBRARY / f"mixkit-{music['id']}.json"
        if not meta_path.exists():
            die(f"track {music['id']} not in the library; run: vk music-fetch {music['id']}")
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        offset = music.get("offset", "auto")
        offset = meta["steady_start"] if offset == "auto" else float(offset)
        bed_audio = build_music(meta, offset, total)
        save(base / "assets/bgm.wav", bed_audio)
        margin = music.get("margin_db", 15)
        music_db = db(rms(bed_audio.mean(axis=1)))
        if cues:
            bed = 10 ** ((voice_db - margin - music_db) / 20)
            points = ducking_points(cues, total, bed, min(bed * music.get("lift", 2.4), 1.0))
        else:
            bed = 10 ** ((-20 - music_db) / 20)
            points = [(0.0, round(bed, 4))]
        fade = music.get("fade_out", 0.9)
        tags.append(
            f'<audio id="bgm" class="clip" src="assets/bgm.wav" data-start="0" data-duration="{total}" '
            f'data-track-index="2" data-fade-out="{fade}" data-automation="{automation_attr(points)}"></audio>'
        )
        credits.append(
            f"- Music: \"{meta['title']}\" by {meta['artist']}, {meta['license']} ({meta['license_url']}), "
            f"from {meta['source_page']}, fetched {meta['fetched_on']}. Allowed: web, social, online ads. "
            "Not allowed: TV/radio, CD/DVD, games, remixing, registering with rights-management services."
        )
        print(f"music: {meta['title']} from {offset}s, bed gain {bed:.3f}, {margin} dB under the voice")

    folder, manifest = sfx_library()
    ends_by_track = {}
    sfx_entries = []
    for entry in spec.get("sfx", []):
        name = entry["name"]
        if name not in manifest:
            die(f"unknown effect {name!r}; choices: {', '.join(sorted(manifest))}")
        if "line" in entry:
            if not cues:
                die("sfx uses \"line\" but there is no narration")
            cue = cues[line_index(cues, entry["line"], f"sfx {name}")]
            if "mark" in entry:
                if entry["mark"] not in cue["marks"]:
                    die(f"sfx {name}: line {entry['line']} has no mark {entry['mark']!r}; it has {list(cue['marks'])}")
                at = cue["marks"][entry["mark"]] + entry.get("offset", 0)
            else:
                at = cue["start"] + entry.get("offset", 0)
        else:
            at = entry["at"]
        sfx_entries.append((at, name, entry))
    if sfx_entries:
        (base / "assets/sfx").mkdir(parents=True, exist_ok=True)
        credits.append("- Sound effects: HyperFrames bundled library, Pixabay Content License (commercial use, no attribution)")
    mask = speech_mask(int(total * RATE) + 1, cues) if cues else None
    for number, (at, name, entry) in enumerate(sorted(sfx_entries, key=lambda e: e[0]), 1):
        source = folder / manifest[name]["file"]
        shutil.copy(source, base / "assets/sfx" / source.name)
        length = manifest[name]["duration"]
        start = max(round(at - sound_onset(source), 3), 0)
        if at > total:
            die(f"effect {name} at {at}s is past the end ({total}s)")
        talking = bool(mask is not None and mask[min(int(at * RATE), len(mask) - 1)])
        if "volume" in entry:
            volume = entry["volume"]
        else:
            reference = voice_db if cues else -18.0
            target = reference - (12 if talking else 8)
            volume = round(float(np.clip(10 ** ((target - active_db(source)) / 20), 0.02, 0.5)), 3)
        print(f"  sfx {at:7.2f}s  {name:18} volume {volume}" + ("  (over speech)" if talking else ""))
        track = next(t for t in range(10, 100) if ends_by_track.get(t, -1) <= start)
        ends_by_track[track] = start + length
        tags.append(
            f'<audio id="sfx-{number}" class="clip" src="assets/sfx/{source.name}" data-start="{start}" '
            f'data-duration="{length}" data-track-index="{track}" data-volume="{volume}"></audio>'
        )

    indent = re.search(rf"(\n[ \t]*){re.escape(BEGIN)}", page).group(1)
    block = BEGIN + "".join(indent + tag for tag in tags) + indent + END
    page = page[: page.index(BEGIN)] + block + page[page.index(END) + len(END):]
    bound = 0
    if cues:
        page, bound = bind_cues(page, cues, total)
    page, count = re.subn(
        r'(<[^>]*data-composition-id="main"[^>]*?data-duration=")[\d.]+(")', rf"\g<1>{total}\g<2>", page, count=1, flags=re.S
    )
    if not count:
        print('warn: could not set data-duration on the root; set it by hand to', total)
    (base / "index.html").write_text(page, encoding="utf-8")
    (base / "CREDITS.md").write_text("# Credits and licenses\n\n" + "\n".join(credits) + "\n", encoding="utf-8")
    print(f"placed {len(tags)} audio clips, {bound} element(s) bound to lines, root duration {total}s; CREDITS.md written")
    if cues:
        coverage = scene_coverage(page, cues, total)
        if coverage:
            for start, end, name in coverage["spans"]:
                spoken = [c.get("id") or f"#{c['line']}" for c in cues if min(c["end"], end) - max(c["start"], start) > 0.05]
                print(f"  scene {name:14} {start:7.2f}-{end:7.2f}  lines: {', '.join(spoken) or '(none)'}")
            for cue, hole in coverage["missing"]:
                print(f"warn: line {cue.get('id') or cue['line']} has {hole:.1f}s with no scene on screen: {cue['text']}")
            if coverage["tail"] > 0.3:
                print(f"warn: the last {coverage['tail']:.1f}s after the voice has no scene")
    if cues:
        named, others = contributions(base, cues, total)
        margin = voice_db - others
        print(f"predicted voice margin {margin:.1f} dB (want 12 or more)")
        if margin < 12:
            top = ", ".join(f"{stem} {level:.1f} dB" for level, _clip, stem in named[:3])
            print(f"warn: too loud under the voice: {top}. Lower that clip's volume or move it off the speech.")


# ---------------------------------------------------------------- verify


def best_offset(reference, signal, lead):
    """Lag in seconds of `reference` inside `signal`, which starts `lead` samples before it."""
    size = len(signal) + len(reference)
    corr = np.fft.irfft(np.fft.rfft(signal, size) * np.conj(np.fft.rfft(reference, size)), size)
    return (int(np.argmax(corr[: lead + int(0.5 * RATE)])) - lead) / RATE


def hear_lines(base, cues):
    """Transcribe each narration line on its own: whole-track whisper drifts and loops on long videos."""
    cache = base / ".cache/heard"
    cache.mkdir(parents=True, exist_ok=True)
    voice = load(base / "assets/vo.wav")
    out = {}
    for cue in cues:
        key = hashlib.sha256(f"{cue['text']}|{cue['kana']}".encode()).hexdigest()[:16]
        text_file = cache / f"{key}.txt"
        if not text_file.exists():
            clip = cache / f"{key}.wav"
            save(clip, voice[int(cue["start"] * RATE): int(cue["end"] * RATE)])
            result = hf("transcribe", clip, "--model", "small", "--language", "ja", "--json", cwd=cache)
            summary = next((json.loads(r) for r in result.stdout.splitlines() if r.startswith('{"ok"')), None)
            if not summary or not summary.get("ok"):
                return None
            data = json.loads(Path(summary["transcriptPath"]).read_text(encoding="utf-8"))
            words = data if isinstance(data, list) else data.get("words", [])
            text_file.write_text("".join(w.get("text", "") for w in words).replace("�", ""), encoding="utf-8")
            clip.unlink(missing_ok=True)
            Path(summary["transcriptPath"]).unlink(missing_ok=True)
        out[cue["line"]] = text_file.read_text(encoding="utf-8")
    return out


DIGITS = {
    "0": "01110 10001 10011 10101 11001 10001 01110", "1": "00100 01100 00100 00100 00100 00100 01110",
    "2": "01110 10001 00001 00110 01000 10000 11111", "3": "11110 00001 00001 01110 00001 00001 11110",
    "4": "00010 00110 01010 10010 11111 00010 00010", "5": "11111 10000 11110 00001 00001 10001 01110",
    "6": "00110 01000 10000 11110 10001 10001 01110", "7": "11111 00001 00010 00100 01000 01000 01000",
    "8": "01110 10001 10001 01110 10001 10001 01110", "9": "01110 10001 10001 01111 00001 00010 01100",
    ".": "00000 00000 00000 00000 00000 01100 01100",
}


def stamp_time(frame, value):
    """Draw seconds in the corner with a tiny bitmap font; this ffmpeg build has no drawtext."""
    text, scale = f"{value:.1f}", 3
    frame[0: 7 * scale + 8, 0: len(text) * 6 * scale + 8] = 0
    for position, char in enumerate(text):
        for row, bits in enumerate(DIGITS[char].split()):
            for col, bit in enumerate(bits):
                if bit == "1":
                    y, x = 4 + row * scale, 4 + (position * 6 + col) * scale
                    frame[y: y + scale, x: x + scale] = 255


def review_sheet(video, times, path, width, guide):
    frames = []
    for moment in times:
        cmd = ["ffmpeg", "-v", "error", "-ss", str(moment), "-i", str(video), "-frames:v", "1", "-vf", f"{guide}scale={width}:-2", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
        raw = subprocess.run(cmd, capture_output=True, check=True).stdout
        if not raw:
            continue
        height = len(raw) // (width * 3)
        frame = np.frombuffer(raw, dtype=np.uint8).reshape(height, width, 3).copy()
        stamp_time(frame, moment)
        frames.append(frame)
    if not frames:
        return
    columns, gap = 6, 4
    height = frames[0].shape[0]
    rows = (len(frames) + columns - 1) // columns
    canvas = np.full((rows * (height + gap), columns * (width + gap), 3), 40, dtype=np.uint8)
    for index, frame in enumerate(frames):
        y, x = (index // columns) * (height + gap), (index % columns) * (width + gap)
        canvas[y: y + height, x: x + width] = frame
    size = f"{canvas.shape[1]}x{canvas.shape[0]}"
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", size, "-i", "-", "-frames:v", "1", "-update", "1", str(path)],
        input=canvas.tobytes(), capture_output=True, check=True,
    )


def cmd_verify(args):
    base = project_paths(args.project)
    video = Path(args.video).expanduser().resolve()
    if not video.is_file():
        die(f"{video} not found")
    results = []

    def report(level, name, detail):
        results.append({"level": level, "check": name, "detail": detail})
        print(f"{level:5} {name}: {detail}")

    probe = json.loads(run("ffprobe", "-v", "error", "-show_streams", "-of", "json", video).stdout)["streams"]
    streams = {s["codec_type"]: s for s in probe}
    root = re.search(r'data-composition-id="main"[^>]*?data-duration="([\d.]+)"', (base / "index.html").read_text(encoding="utf-8"), re.S)
    expected = float(root.group(1)) if root else None
    v_dur = float(streams["video"]["duration"]) if "video" in streams else 0
    a_dur = float(streams["audio"]["duration"]) if "audio" in streams else 0
    if not a_dur:
        report("FAIL", "audio stream", "the render has no audio")
    good = expected is None or (abs(v_dur - expected) < 0.1 and abs(a_dur - expected) < 0.1)
    report("ok" if good else "FAIL", "length", f"video {v_dur:.2f}s, audio {a_dur:.2f}s, composition {expected}s")
    limit = read_spec(base).get("limit_seconds") if (base / "audio.json").exists() else None
    if limit:
        report("ok" if v_dur <= limit else "FAIL", "time limit", f"{v_dur:.1f}s against a limit of {limit}s")
    report("info", "picture", f"{streams['video']['width']}x{streams['video']['height']}")

    review = base / "review"
    review.mkdir(exist_ok=True)
    mix = load(video) if a_dur else np.zeros(1, dtype=np.float32)
    peak = db(np.abs(mix).max())
    report("ok" if peak <= -0.5 else "FAIL", "peak", f"{peak:.1f} dBFS (clipping risk above -0.5)")

    cue_file = base / "cues.json"
    cues = json.loads(cue_file.read_text(encoding="utf-8"))["cues"] if cue_file.exists() else []
    if cues:
        coverage = scene_coverage((base / "index.html").read_text(encoding="utf-8"), cues, expected or v_dur)
        if coverage is None:
            report("warn", "scene coverage", 'no element has class "scene", so empty screens cannot be detected')
        else:
            holes = [f"{c.get('id') or c['line']} ({h:.1f}s)" for c, h in coverage["missing"]]
            bad = holes or coverage["tail"] > 0.3
            report("FAIL" if bad else "ok", "scene coverage", f"no scene during: {holes}, after the voice: {coverage['tail']:.1f}s" if bad else "every spoken line has a scene")

    if cues and a_dur:
        voice = load(base / "assets/vo.wav")
        length = min(len(voice), len(mix))
        voice, mix_cut = voice[:length], mix[:length]
        drift = []
        inside = [c for c in cues if c["end"] <= length / RATE]
        if len(inside) < len(cues):
            report("FAIL", "stale video", f"{len(cues) - len(inside)} line(s) end after this video stops; it is older than the script, so rebuild it")
        picks = [inside[0], inside[len(inside) // 2], inside[-1]] if inside else []
        for cue in picks:
            a, b = int(cue["start"] * RATE), int(cue["end"] * RATE)
            lead = min(int(0.5 * RATE), a)
            drift.append(best_offset(voice[a:b], mix_cut[a - lead: b + int(0.5 * RATE)], lead) * 1000)
        spread = max(drift, default=0) - min(drift, default=0)
        worst = max((abs(d) for d in drift), default=0)
        fine = worst <= 45 and spread <= 25
        report("ok" if fine else "FAIL", "voice timing", f"offsets at start/middle/end {[round(d, 1) for d in drift]} ms")

        mask = speech_mask(length, cues)
        residual = mix_cut - voice
        voice_db, others_db = db(rms(voice[mask])), db(rms(residual[mask]))
        margin = voice_db - others_db
        level = "ok" if margin >= 12 else ("warn" if margin >= 8 else "FAIL")
        report(level, "voice over other sound", f"voice {voice_db:.1f} dB, music and effects {others_db:.1f} dB, margin {margin:.1f} dB")
        if level != "ok":
            named, _ = contributions(base, cues, length / RATE)
            report("info", "loudest under the voice", ", ".join(f"{stem} {lv:.1f} dB" for lv, _c, stem in named[:4]))
        gain = float(np.dot(mix_cut[mask], voice[mask]) / np.dot(voice[mask], voice[mask]))
        report("ok" if abs(db(gain)) <= 1 else "FAIL", "voice level", f"{db(gain):+.2f} dB against assets/vo.wav")

        heard_by_line = hear_lines(base, cues)
        if heard_by_line is not None:
            clean = lambda s: re.sub(r"[\s、。！？!?,.・「」]", "", s)
            flagged = 0
            for cue in cues:
                heard = heard_by_line[cue["line"]]
                if difflib.SequenceMatcher(None, clean(cue["text"]), clean(heard)).ratio() < 0.6:
                    flagged += 1
                    report("warn", f"listen to line {cue['line']}", f"script \"{cue['text']}\", machine heard \"{heard}\" (kana: {cue['kana']})")
            report("ok", "transcription", f"{len(cues)} lines compared, {flagged} flagged for listening")
        else:
            report("warn", "transcription", "could not run; have the person listen to every line")

    for label, flt, key in (("black frames", "blackdetect=d=0.5:pix_th=0.05", "black_start"), ("frozen picture", f"freezedetect=n=-60dB:d={args.freeze}", "freeze_start")):
        err = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(video), "-vf", flt, "-an", "-f", "null", "-"], capture_output=True, text=True).stderr
        hits = re.findall(rf"{key}[:= ]\s*([\d.]+)", err)
        report("warn" if hits else "ok", label, f"at {hits[:8]} s" if hits else "none")

    step = max(round(v_dur / 24, 2), 0.5)
    portrait = int(streams["video"]["height"]) > int(streams["video"]["width"])
    guide = "drawbox=x=48:y=288:w=840:h=960:color=red@0.8:t=6," if portrait else ""
    width = 240 if portrait else 400
    sheet = review / "contact-sheet.png"
    times = [round(i * step, 2) for i in range(24) if i * step < v_dur]
    review_sheet(video, times, sheet, width, guide)
    report("info", "frames", f"{sheet} (seconds stamped on each frame" + ("; red box = ad safe band" if portrait else "") + "); open it and look")

    err = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(video), "-vf", "select='gt(scene,0.12)',showinfo", "-an", "-f", "null", "-"], capture_output=True, text=True).stderr
    moments = sorted(set([round(float(t), 2) for t in re.findall(r"pts_time:([\d.]+)", err)] + [c["start"] for c in cues]))
    moments = [round(t + 0.45, 2) for t in moments if t + 0.45 < v_dur]
    moments = [t for i, t in enumerate(moments) if i == 0 or t - moments[i - 1] >= 0.15]
    if len(moments) > 48:
        moments = [moments[int(i * len(moments) / 48)] for i in range(48)]
    if moments:
        cuts = review / "transitions.png"
        review_sheet(video, moments, cuts, width, guide)
        report("info", "transitions", f"{cuts} ({len(moments)} frames, 0.45s after each cut and line start; overlaps hide here)")

    (review / "verify.json").write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    failed = [r for r in results if r["level"] == "FAIL"]
    print(f"\n{len(failed)} failed, {sum(r['level'] == 'warn' for r in results)} warnings. Numbers cannot judge taste: the person still has to listen.")
    sys.exit(1 if failed else 0)


def cmd_build(args):
    base = project_paths(args.project)
    spec = read_spec(base)
    review = base / "review"
    review.mkdir(exist_ok=True)
    if spec.get("lines"):
        cmd_voice(args)
    cmd_mix(args)
    check = hf("check", cwd=base)
    (review / "check.log").write_text(check.stdout + check.stderr, encoding="utf-8")
    log_text = check.stdout + check.stderr
    errors = [r.strip()[:220] for r in log_text.splitlines() if "✗" in r]
    print("\n".join(dict.fromkeys(errors)))
    kinds = {}
    for row in log_text.splitlines():
        found = re.search(r"⚠\s*(?:\[[^\]]*\]\s*)?(?:t=[\d., ]+s?\s*)?([a-z_]+)", row)
        if found:
            kinds.setdefault(found.group(1), []).append(row.strip())
    for kind, rows in kinds.items():
        detail = re.sub(r"^⚠\s*(\[[^\]]*\]\s*)?", "", rows[0])
        print(f"warning {kind} x{len(rows)}: {detail[:200]}")
    print("Check passed" if check.returncode == 0 else "Check FAILED")
    print(f"full log: {review / 'check.log'}")
    if check.returncode:
        die("check failed; fix the lines above")
    if args.no_render:
        return
    cue_file = base / "cues.json"
    if cue_file.exists():
        data = json.loads(cue_file.read_text(encoding="utf-8"))
        coverage = scene_coverage((base / "index.html").read_text(encoding="utf-8"), data["cues"], data["total"])
        if coverage and (coverage["missing"] or coverage["tail"] > 0.3):
            die("a spoken line has no scene on screen (see the warnings above); add a scene before rendering")
    # Render beside the current video: a build that fails its checks must not replace a good one.
    output = base / f"{base.name}.mp4"
    candidate = base / f"{base.name}.new.mp4"
    render = hf("render", "-o", candidate, cwd=base)
    (review / "render.log").write_text(render.stdout + render.stderr, encoding="utf-8")
    if render.returncode or not candidate.exists():
        print(render.stdout[-1500:] + render.stderr[-1500:])
        die(f"render failed; full log: {review / 'render.log'}")
    args.video = str(candidate)
    try:
        cmd_verify(args)
    except SystemExit as stop:
        if stop.code:
            print(f"checks failed; the previous video is untouched. Failed candidate: {candidate}")
            raise
    if output.exists():
        shutil.move(output, review / "previous.mp4")
    shutil.move(candidate, output)
    print(f"video: {output}")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("doctor").set_defaults(func=cmd_doctor)
    p = sub.add_parser("new")
    p.add_argument("slug")
    p.add_argument("--portrait", action="store_true")
    p.set_defaults(func=cmd_new)
    p = sub.add_parser("voice")
    p.add_argument("project")
    p.set_defaults(func=cmd_voice)
    p = sub.add_parser("music-search")
    p.add_argument("--tag", default="corporate", help="mixkit.co tag: corporate, happy, upbeat, business, electronic, ambient, ...")
    p.add_argument("--genre", help="keep only this genre, e.g. 'Corporate Music'")
    p.add_argument("--local", action="store_true", help="list tracks already downloaded, with tempo")
    p.add_argument("--pages", type=int, default=1)
    p.set_defaults(func=cmd_music_search)
    p = sub.add_parser("music-fetch")
    p.add_argument("id", type=int)
    p.add_argument("--tag")
    p.add_argument("--force", action="store_true")
    p.set_defaults(func=cmd_music_fetch)
    p = sub.add_parser("mix")
    p.add_argument("project")
    p.set_defaults(func=cmd_mix)
    p = sub.add_parser("verify")
    p.add_argument("project")
    p.add_argument("video")
    p.add_argument("--freeze", type=float, default=8)
    p.set_defaults(func=cmd_verify)
    p = sub.add_parser("build")
    p.add_argument("project")
    p.add_argument("--no-render", action="store_true")
    p.add_argument("--freeze", type=float, default=8)
    p.set_defaults(func=cmd_build)
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
