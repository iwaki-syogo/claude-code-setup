#!/usr/bin/env python3
"""Japanese text-to-speech through the local AivisSpeech Engine.

Start the engine first with ~/.claude/skills/make-video/scripts/aivis-start.sh.

Usage:
  aivis-tts.py --list
  aivis-tts.py "text" -o out.wav [--style-id N] [--speed 1.0] [--intonation 1.0]
  aivis-tts.py script.txt -o out.wav
"""
import argparse
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

BASE = "http://127.0.0.1:10101"
DEFAULT_STYLE_ID = 1878365376  # Kohaku, normal style (chosen for the hackathon demo)


def call(path, params=None, body=None, method="GET"):
    url = BASE + path
    if params:
        url += "?" + urllib.parse.urlencode(params)
    data = json.dumps(body).encode() if body is not None else None
    headers = {"Content-Type": "application/json"} if data else {}
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=300) as res:
        return res.read()


def speakers():
    return json.loads(call("/speakers"))


def main():
    parser = argparse.ArgumentParser(description="Local Japanese TTS (AivisSpeech Engine)")
    parser.add_argument("input", nargs="?", help="Text to speak, or a path to a .txt file")
    parser.add_argument("-o", "--output", default="speech.wav")
    parser.add_argument("--style-id", type=int, help="Default: Kohaku (normal). See --list")
    parser.add_argument("--speed", type=float, default=1.0)
    parser.add_argument("--intonation", type=float, default=1.0)
    parser.add_argument("--list", action="store_true")
    args = parser.parse_args()

    try:
        found = speakers()
    except (urllib.error.URLError, OSError) as err:
        print(f"error: engine not reachable at {BASE} ({err}); run aivis-start.sh", file=sys.stderr)
        return 1

    if args.list:
        for speaker in found:
            for style in speaker["styles"]:
                print(f'{style["id"]}\t{speaker["name"]}\t{style["name"]}')
        return 0

    if not args.input:
        parser.error("input is required unless --list is given")
    if not found:
        print("error: no voice models installed", file=sys.stderr)
        return 1

    is_file = args.input.endswith(".txt") and os.path.isfile(args.input)
    text = open(args.input, encoding="utf-8").read().strip() if is_file else args.input.strip()
    style_id = args.style_id if args.style_id is not None else DEFAULT_STYLE_ID

    query = json.loads(call("/audio_query", {"text": text, "speaker": style_id}, method="POST"))
    query["speedScale"] = args.speed
    query["intonationScale"] = args.intonation
    wav = call("/synthesis", {"speaker": style_id}, body=query, method="POST")
    with open(args.output, "wb") as out:
        out.write(wav)
    print(f"{args.output}: {len(wav)} bytes, style {style_id}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
