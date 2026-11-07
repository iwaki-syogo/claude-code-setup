# Agent to= desc=町の遠景の作り直しと夏の石段 summary=

You are a background painter-engineer on a short hand-drawn-style Japanese anime rendered entirely by Python code (no image-generation AI, no downloaded images). You paint two exterior backgrounds of the same hillside town by the sea.

## Read first (mandatory)
- `~/videos/otodoke-intro-handdrawn/BIBLE.md` (Japanese) — §2 art standard + forbidden looks + color script, §3 settings, §4 shots S01 and S07a, §6 rules. Also `PLAN.md` (file ownership).
- `research/chetaslua-prompt.md` (a private copy of the reference prompt; not included in this repo) and the reference frames `research/sheet_01.png`…`sheet_03.png` (Read tool).
- API docs at the top of `lib/paint.py`, `lib/core.py`, `lib/fx.py` (owned by another agent who is revising them right now — use them READ-ONLY; if you need new helpers, write them in your own files). Also look at `tools/bg_town.py` and `review/paint/town_spring_frame_start.png` / `_end.png`: that is the previous attempt at S01, which did not meet the bar (see below). Reuse whatever is good (sky gradient, distant mountains/islands, foliage clumps, cherry trees, power poles/wires, petals), but redesign the town.
Project root P = `~/videos/otodoke-intro-handdrawn/`. Python `P/.venv/bin/python` (numpy, scipy, pillow, opencv). Import with `sys.path` += P, `from lib import core, paint, fx`.

## Looks to avoid in the town (found in the first attempt)
- Houses were plain boxes with flat walls → looked like a procedural low-poly village.
- The far town was a band of white noise between the sea and the houses → read as a glitch. If detail is too small, simplify it to clean shapes in haze; never use noise to stand in for detail.
- Clouds had blocky, pixelated edges. Anime clouds are big soft-but-defined forms: lit tops, lavender-blue shaded undersides, soft edges, gentle brush texture.
- The ground was a flat lawn with a winding path → read as a park, not a hillside town.
- Too much grain/paper noise overall (the fx owner is reducing it globally; keep your own textures subtle too).

## Your files
`P/lib/sets/town.py` (create `P/lib/sets/__init__.py` if missing — empty), `P/tools/bg_town2.py` (render script), layers in `P/cache/bg/town2_spring/` and `P/cache/bg/stairs_summer/`, review images in `P/review/town2/`. Write nothing else, nowhere else.

## 1) town2_spring — shot S01 (5.0 s establishing shot, slow push-in with parallax)
A high vantage point on the hillside on a spring morning, looking down over old houses stepping down the slope toward a calm bay — the "sea of roofs" motif of Japanese anime backgrounds.
- Foreground: a blossoming cherry branch entering from the top-left (out of focus), the top of a stone stairway with an old metal handrail at the bottom-left, a wooden power pole at the right with wires crossing the sky.
- Mid-ground: 14–20 old wooden houses on terraces, seen from above at about 25–35°, so mostly their kawara roofs: dark blue-grey glazed tiles (a few rust/terracotta), gables facing different directions, ridge tiles, tile rows drawn as fine parallel lines with highlight edges, roof planes shaded by the sun direction. Visible wall slivers: dark wooden boards, small windows. Stone retaining walls (ishigaki) between terraces, little gardens with trees and 4–6 cherry trees in bloom, a laundry pole, one or two old TV antennas. Vary every house and tree.
- The robot's house: a small old one-storey wooden house with its own cherry tree, closer, at the lower-right third; the push-in ends on it (it should be ≥ 300 px wide in the final frame).
- Background: the town continues down to a small harbor (tiny boats), calm bay with a sparkle path, islands and mountains in morning haze. Sky: spring blue #9CC7E6 → horizon #EAF2F0 with big soft cumulus. Sun from the upper-left, warm #FFF1C9 highlights, blue-violet shadows.
- Paint at 2880×1620 (1.5×) with separate depth layers (sky, sea+far, town far, town mid, town near incl. the robot's house, foreground) and a `render_view(layers, layout, t)` function (t 0..1 → 1920×1080 frame with parallax push-in, ease in/out) in your module. Swallows/petals can come from `fx`.
- Review: `review/town2/S01_start.png`, `S01_mid.png`, `S01_end.png` (with `fx.finish(..., 'spring_morning', i)`), and `S01_test.mp4` (5 s, 30 fps) + a 12-frame sheet using `core.render_video` / `core.contact_sheet`.

## 2) stairs_summer — shot S07a (4.5 s)
Same town in high summer. The robot runs DOWN a long stone stairway between houses toward the sea, seen from behind; the camera tilts down following it.
- One-point perspective looking down the stairway: worn stone steps with moss in the cracks, stone walls and wooden fences on both sides, roofs and summer trees, the stairway landing on a street far below, then the sea (#3F86C4) with a huge cumulonimbus (入道雲, bright white with #A9B8D8 shadows) and deep summer sky #4FA3E0 → #BFE3F5. Strong sun, hard shadows from the right, cicada-summer feeling.
- The robot (another module draws it) starts near the top-center at ~450 px tall and runs down to ~250 px tall. Give in `layout.json` the screen-space center of each visible step tread along the stairway path (so the shot script can plant the feet), the px-per-meter at those steps, the sun direction, and the tilt range of the camera.
- Canvas tall enough for a downward tilt (e.g. 2304×1800), layered for parallax (sky+sea, far town, stair walls left/right, steps).
- Review: `review/town2/S07a_start.png`, `S07a_end.png` (finished with `fx.finish(..., 'summer', i)`).

## Art bar
Theatrical Japanese anime background art: design the big shapes and values first, then deliberate gouache-like brushwork; crisp anti-aliased edges on man-made things, broken edges only on foliage and clouds; hue-tinted shadows; atmospheric perspective; no tree duplicated as-is; no dull gray-brown color mixes; no smooth gradient standing in for painting; no glow everywhere, no lens flares, no bokeh spam. Open every PNG you make with the Read tool, compare with the reference sheets and the rejected attempt, and iterate at least twice on the weakest part before you return.

## Rules
- No image-generation AI, no downloaded images or textures, no network.
- Do not run `ps` or `pgrep -fl` (command-line arguments can contain secrets); refer to processes by pid only. No recursive grep in the home directory or repositories.
- At most 4 parallel processes, under ~5 GB RAM (several agents share this Mac). No files on the Desktop. Do not spawn subagents. Do not modify files you do not own.
- Time budget: about 75 minutes.

## Return (concise)
Files, how to call `render_view` / load layers, the layout.json keys, render timings, and your honest view of what still looks weak.
