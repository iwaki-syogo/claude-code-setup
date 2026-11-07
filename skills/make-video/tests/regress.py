"""Regression test for the seams the independent tests found. Builds a throwaway project."""
import json
import re
import os
import subprocess
import tempfile
from pathlib import Path

VK = str(Path.home() / ".claude/skills/make-video/scripts/vk")
# A fresh temp folder, so the test never touches real projects.
os.environ["VK_VIDEOS_DIR"] = tempfile.mkdtemp(prefix="vk-regress-")
base = Path(os.environ["VK_VIDEOS_DIR"]).resolve() / "zz-regress"


def vk(*args):
    r = subprocess.run([VK, *map(str, args)], capture_output=True, text=True)
    return r.returncode, r.stdout + r.stderr


def write_spec(lines):
    spec = {
        "limit_seconds": 60, "voice": {"speed": 1.05}, "lines": lines,
        "sfx": [{"name": "click", "line": "press", "mark": "tap"}, {"name": "chime", "line": "close", "offset": 1.0}],
        "music": {"id": 33},
    }
    (base / "audio.json").write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")


code, out = vk("new", "zz-regress")
assert code == 0, out
page = (base / "index.html").read_text(encoding="utf-8")
assert "A scene:" in page and "window.__t" in page, "template"
assert "publish" not in (base / "package.json").read_text() and "HeyGen" in (base / "CLAUDE.md").read_text()
scenes = """
      <div id="s-hook" class="clip scene" data-line="hook" data-track-index="0"><p id="a" class="big">問いかけ</p></div>
      <div id="s-press" class="clip scene" data-line="press" data-track-index="0"><p id="b" class="big">押す</p></div>
      <div id="s-close" class="clip scene" data-line="close" data-track-index="0"><p id="c" class="big">締め</p></div>"""
page = page.replace("<!-- audio:begin -->", scenes.strip() + "\n      <!-- audio:begin -->")
page = page.replace("</style>", ".scene{position:absolute;inset:0;display:flex;align-items:center;justify-content:center}.big{color:#fff;font-size:120px;font-weight:700}</style>")
page = page.replace('window.__timelines["main"] = tl;', 'tl.fromTo("#b",{scale:.9},{scale:1,duration:.3},T["press.tap"]);\n      window.__timelines["main"] = tl;')
(base / "index.html").write_text(page, encoding="utf-8")

v1 = [
    {"id": "hook", "text": "傘、また置いてきましたか？"},
    {"id": "press", "text": "玄関で大きなボタンを一度押すだけ。", "marks": {"tap": "一度"}},
    {"id": "close", "text": "傘を忘れない毎日を、カサメモで。"},
]
write_spec(v1)
code, out = vk("build", base)
print(out[-1400:])
assert code == 0, "first build"
assert f"video: {base}" in out, "mp4 path shown"
assert not (base / "zz-regress.new.mp4").exists(), "candidate promoted after passing"
good = (base / "zz-regress.mp4").read_bytes()
t1 = json.loads((base / "cues.json").read_text(encoding="utf-8"))["cues"]
html = (base / "index.html").read_text(encoding="utf-8")
assert re.search(r'id="s-hook"[^>]*data-start="0.0"', html), "first scene starts at frame 0"

# Insert a line and lengthen another without touching anything else.
v2 = [
    v1[0],
    {"id": "new", "text": "新しく差し込んだ行が、ここに入ります。"},
    {"id": "press", "text": "朝、玄関で、大きなボタンを一度押すだけで、あとはおまかせです。", "marks": {"tap": "一度"}},
    v1[2],
]
write_spec(v2)
code, out = vk("mix", base) if vk("voice", base)[0] == 0 else (1, "voice failed")
print(out[-700:])
assert "new has" in out and "no scene on screen" in out, "the uncovered inserted line is reported"
html = (base / "index.html").read_text(encoding="utf-8")
t2 = {c["id"]: c for c in json.loads((base / "cues.json").read_text(encoding="utf-8"))["cues"]}
assert re.search(rf'id="s-press"[^>]*data-start="{t2["press"]["start"]}"', html), "scene follows its line by id"
assert re.search(rf'id="s-close"[^>]*data-start="{t2["close"]["start"]}"', html), "last scene follows its line by id"
assert t2["press"]["marks"]["tap"] > t2["press"]["start"] + 1, "mark follows the word"
click = re.search(r'src="assets/sfx/click.mp3" data-start="([\d.]+)"', html).group(1)
assert abs(float(click) + 0.045 - t2["press"]["marks"]["tap"]) < 0.02, f"effect follows the mark: {click}"

# The render must now fail on the empty screen.
code, out = vk("build", base)
print(out[-500:])
assert code != 0 and "no scene on screen" in out, "build stops when a spoken line has no scene"
assert (base / "zz-regress.mp4").read_bytes() == good, "a failed build leaves the good video alone"

# verify alone also fails on the same project, using the last good video.
code, out = vk("verify", base, base / "zz-regress.mp4")
assert code == 1 and "FAIL  scene coverage" in out, "verify fails when a spoken line has no scene"

# Wrong references must stop loudly, not shift silently.
page = html.replace('data-line="close"', 'data-line="closing"')
(base / "index.html").write_text(page, encoding="utf-8")
code, out = vk("mix", base)
assert code != 0 and "no line has id 'closing'" in out, "unknown id stops"
print("ALL REGRESSION CHECKS PASSED")
