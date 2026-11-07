"""Final 80.000 s mix for otodoke-intro-handdrawn: music edit + per-shot ambience beds + SFX on the picture's cue frames.

usage (from the project root):
    ./.venv/bin/python tools/mix_audio.py                 # primary music edit, reads renders/<ID>_cues.json
    ./.venv/bin/python tools/mix_audio.py --music alt     # fallback edit (322 -> 587)
    ./.venv/bin/python tools/mix_audio.py --defaults-only # ignore the cue files (planned default times)
    ./.venv/bin/python tools/mix_audio.py --no-crow       # leave the distant crows out
writes audio/mix.wav (48 kHz stereo 24-bit), audio/stems/{music,amb,sfx}.wav (32-bit float, pre-limiter, master gain applied),
       audio/cue_sheet.md, audio/analysis/mix_report.json, audio/analysis/mix_spectrogram.png
       (with --music alt: mix_alt.wav, stems_alt/, cue_sheet_alt.md, analysis/mix_alt_*)

Cue files: renders/<ID>_cues.json for exact shot ids only (S07b_v2_cues.json and the like are listed as ignored: the
assembler uses renders/<ID>.mp4). Frames are shot-local, 0-based, at the file's fps (default 30).
  * "events": [{"frame": 8, "sfx": "robot_step_stone_3", "gain_db": -3, "pan": 0.2}, ...]
      -> REPLACE every default one-shot of the shot (the ambience bed stays). "sfx" is a file stem in audio/sfx/ (an unknown
         variant number falls back to the stems with the same base name), a loop stem (matched against the bed, never laid
         twice), a clock tick (an accented tick of the one clock track, never a second clock), a rail joint (S07b), or a
         cue key from KEYMAP.
  * every other key is looked up by its path in KEYMAP ("door_slide", "tap.touch_down", "bird.flaps", "sound_hints.rain" ...).
      values: a frame, a list of frames, [start, end], a list of [start, end], dicts and lists of dicts (walked by sub-key),
      and for a few hints a text with a frame range ("... may sit under 100-150").
      Impact keys put the sound's transient (its measured hit time, audio/sfx/index.json) on the frame: the sound is
      pre-rolled. Span keys fit the sound to [start, end]. The rest start on the frame.
      Keys without a sound are mapped explicitly to silence / metadata / "covered by <key>" / bed control.
      Unknown keys: a name heuristic picks the closest existing sound (listed for review), otherwise silence - every such key
      is listed under UNMAPPED CUES in cue_sheet.md and analysis/mix_report.json (tools/assemble.py copies the list into
      out/verify.json). cue_sheet.md lists every key with what it became: nothing is dropped silently.
  * if a shot has "events", its other keys are picture timing (listed as covered), except bed and clock controls.
Bed controls read from the cues: S04 seasons / season_crossfades / sound_hints / rain_on_glass / nights (the season layers
follow the picture), the clock (S03 head turn to the clock, clock_tick hint, clock_reads; S04 accelerate, then slow back
from f300), S06c door_slide_start (outside air floods in), S08b door_slide (the night outside comes in), S07b rail jolts
(notes "t=0.55+2.08k s, +0.16 s second bogie", or a jolts key, or rail events).

Levels: loudness targets on the final scale (BS.1770 momentary-max LUFS for one-shots, integrated LUFS for beds); the sum
is normalised to -16.0 LUFS and limited to <= -2.0 dBTP (4x oversampled peak detection). Nothing here listens.
"""
import argparse
import datetime
import glob
import json
import os
import re
import sys
import zlib
from collections import OrderedDict, defaultdict

import numpy as np
from scipy.ndimage import minimum_filter1d
from scipy.signal import fftconvolve, resample_poly, stft

HERE = os.path.dirname(os.path.abspath(__file__))
P = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(P, "audio", "scripts"))
import sfx_synth as S  # noqa: E402
from audio_common import decode_cached, ebur128, read_wav, write_wav  # noqa: E402

SR = 48000
FPS = 30
LEN = 80.0
N = int(LEN * SR)
A = os.path.join(P, "audio")
SFX = os.path.join(A, "sfx")
AMB = os.path.join(A, "amb")
RENDERS = os.path.join(P, "renders")
# '@name' sources: <name>.mp3 in the hyperframes plugin's bundled SFX (version-pinned path; override with BUNDLED_SFX_DIR)
BUNDLED = os.environ.get("BUNDLED_SFX_DIR") or os.path.expanduser(
    "~/.claude/plugins/cache/hyperframes/hyperframes/0.9.2/skills/media-use/audio/assets/sfx/")
TARGET_LUFS = -16.0
CEIL_DBTP = -2.0           # internal ceiling; spec is <= -1.5 dBTP
# per-event sample-peak cap before the master gain (dBFS); everything else -5 dBFS. The door slam is held by its cap
# (its -16 LUFS-M target would want more): +1.2 dBFS keeps it inside the 2 dB limiter budget (LIMITER_BUDGET_DB).
PEAK_CAP = {"door_slide_slam": 1.2, "door_slide_fast": 1.2, "gen:door_fast": 1.2, "intercom_pinpon": -1.5}

SHOTS = [("S01", 0.0, 5.0), ("S02a", 5.0, 8.5), ("S02b", 8.5, 11.0), ("S03", 11.0, 16.0), ("S04", 16.0, 27.0),
         ("S05a", 27.0, 31.0), ("S05b", 31.0, 35.0), ("S06a", 35.0, 37.0), ("S06b", 37.0, 41.5), ("S06c", 41.5, 44.0),
         ("S07a", 44.0, 48.5), ("S07b", 48.5, 52.5), ("S07c", 52.5, 55.5), ("S07d", 55.5, 60.0), ("S08a", 60.0, 63.5),
         ("S08b", 63.5, 68.0), ("S08c", 68.0, 71.0), ("S09", 71.0, 80.0)]
SHOT = {s: (a, b) for s, a, b in SHOTS}
ORDER = [s for s, _, _ in SHOTS]
LOCATION = {"S01": "town_spring_morning", "S02a": "house_ext_evening", "S02b": "house_ext_evening", "S03": "genkan_spring",
            "S04": "genkan_seasons", "S05a": "genkan_spring_late", "S05b": "genkan_spring_late", "S06a": "genkan_spring_late",
            "S06b": "genkan_spring_late", "S06c": "door_flood", "S07a": "steps_summer", "S07b": "train", "S07c": "house_ext_noon",
            "S07d": "meadow_summer", "S08a": "house_ext_sunset", "S08b": "genkan_night", "S08c": "genkan_night", "S09": "veranda_dusk"}
# one-shots keep their tails across cuts inside a group (same place, continuous action); at a change of group the
# tail is faded within 0.1 s and pre-roll before the shot start is cut
CUT_GROUP = {"S01": "town", "S02a": "house_eve", "S02b": "house_eve", "S03": "genkan", "S04": "genkan", "S05a": "genkan",
             "S05b": "genkan", "S06a": "genkan", "S06b": "genkan", "S06c": "genkan", "S07a": "steps", "S07b": "train",
             "S07c": "house_noon", "S07d": "meadow", "S08a": "house_sunset", "S08b": "genkan_night", "S08c": "genkan_night",
             "S09": "veranda"}
BED_LUFS = {"town_spring_morning": -29.0, "house_ext_evening": -33.0, "genkan_spring": -41.0, "genkan_seasons": -32.0,
            "genkan_spring_late": -41.0, "door_flood": -31.0, "steps_summer": -28.5, "train": -28.5, "house_ext_noon": -34.0,
            "meadow_summer": -30.0, "house_ext_sunset": -32.0, "genkan_night": -41.0, "veranda_dusk": -32.0}
# what each location bed already contains (audio/scripts/make_library.py location_beds / s04_layers)
BED_CONTENTS = {"town_spring_morning": {"wind_soft", "songbirds", "town_far", "sea_waves"},
                "house_ext_evening": {"wind_soft", "town_far", "songbirds"}, "genkan_spring": {"room_tone", "songbirds"},
                "genkan_seasons": {"room_tone", "songbirds", "rain", "aburazemi", "evening_insects", "winter_wind"},
                "genkan_spring_late": {"room_tone", "songbirds"}, "door_flood": {"wind_soft", "aburazemi", "songbirds"},
                "steps_summer": {"aburazemi", "minmin", "wind_soft", "sea_waves"}, "train": {"train"},
                "house_ext_noon": {"wind_soft", "town_far", "songbirds", "aburazemi"},
                "meadow_summer": {"grass_wind", "aburazemi", "minmin", "songbirds"}, "house_ext_sunset": {"higurashi", "wind_soft", "town_far"},
                "genkan_night": {"room_tone", "evening_insects"}, "veranda_dusk": {"sea_waves", "evening_insects", "town_far", "wind_soft"}}
LOOP_LAYER = {"wind_soft_loop": "wind_soft", "town_far_loop": "town_far", "aburazemi_loop": "aburazemi", "evening_insects_loop": "evening_insects",
              "suzumushi_loop": "evening_insects", "sea_waves_loop": "sea_waves", "grass_wind_loop": "grass_wind", "rain_roof_loop": "rain",
              "rain_window_loop": "rain", "room_tone_loop": "room_tone", "winter_wind_loop": "winter_wind", "train_interior_loop": "train"}
AMBIENCE_WORDS = {"minmin": "minmin", "aburazemi": "aburazemi", "cicadas": "aburazemi", "higurashi": "higurashi", "songbirds": "songbirds",
                  "birds": "songbirds", "crickets": "evening_insects", "insects": "evening_insects", "waves": "sea_waves"}
ROOM = {"S01": ("street", 0.12), "S02a": ("street", 0.18), "S02b": ("street", 0.15), "S03": ("genkan", 0.28), "S04": ("genkan", 0.28),
        "S05a": ("genkan", 0.2), "S05b": ("genkan", 0.15), "S06a": ("genkan", 0.2), "S06b": ("genkan", 0.28), "S06c": ("genkan", 0.25),
        "S07a": ("street", 0.15), "S07b": ("train", 0.2), "S07c": ("street", 0.18), "S07d": ("street", 0.08), "S08a": ("street", 0.18),
        "S08b": ("genkan", 0.28), "S08c": ("genkan", 0.2), "S09": ("veranda", 0.2)}
STEP_SURFACE = {"S02a": "stone", "S06b": "stone", "S06c": "stone", "S07c": "stone", "S08a": "stone", "S08b": "stone", "S08c": "stone",
                "S09": "wood"}

with open(os.path.join(SFX, "index.json")) as _f:
    LIB = {r["file"][:-4]: r for r in json.load(_f)}

# momentary-max LUFS targets on the final scale, by source name prefix (first match wins)
STEM_TARGETS = [("robot_step_", -29), ("robot_run_", -27), ("paper_bag_rustle", -34), ("paper_bag_short", -33), ("crow_far", -37),
                ("mailbox_open", -26), ("mailbox_clank", -29), ("paper_slip", -28), ("robot_beep_sad", -24), ("robot_beep_happy", -20),
                ("eyelid_shutter", -37), ("servo_whirr", -31), ("servo_", -31), ("joint_creak", -29), ("flock_takeoff", -24),
                ("debris_fall", -28), ("mejiro_call", -28), ("mejiro_warble", -29), ("wing_flutter", -31), ("wing_beat", -33),
                ("swallow_flyby", -27), ("swallow_twitter", -29), ("songbird", -31), ("box_set_down", -27), ("box_handover", -26),
                ("box_squeeze", -27), ("box_shift", -33), ("furin", -29), ("higurashi", -32), ("minmin", -31), ("screen_wake", -29),
                ("door_slide_gentle", -27), ("door_slide_slam", -16), ("door_slide_fast", -16), ("door_fast", -16), ("door_span", -27),
                ("intercom", -16), ("peck_glass", -28), ("school_chime", -31), ("wind_gust_synth", -23), ("robot_power_up", -20),
                ("power_up", -20), ("chick", -33), ("tiny_feet", -36), ("lamp_flicker", -34), ("antenna_boing", -31),
                ("mitten_touch", -34), ("hop_", -31), ("cloth_rustle", -35), ("body_shiver", -32), ("dust_rustle", -33),
                ("page_whoosh", -33), ("screen_hum", -46), ("rail_", -24), ("clock_t", -33), ("crumb", -36)]
IMPACT_PREFIXES = ("robot_step_", "robot_run_", "box_set_down_", "peck_glass", "mailbox_clank", "door_slide_slam", "door_slide_fast",
                   "box_handover", "box_squeeze", "eyelid_shutter", "tiny_feet", "hop_thump", "mitten_touch", "rail_clack", "lamp_flicker",
                   "intercom", "clock_t", "antenna_boing", "wing_beat")


def target_for(src):
    s = src[4:] if src.startswith("gen:") else src.lstrip("@")
    for pre, t in STEM_TARGETS:
        if s.startswith(pre):
            return float(t)
    return -30.0


# ----------------------------------------------------------------------------- mix-time synthesis (fitted to cue spans)
GEN = {
    "door_fast": lambda sd, d: S.sliding_door_fast(d if d else 0.167, sd),
    "door_span": lambda sd, d: S.sliding_door_span(max(d or 0.6, 0.15), sd),
    "servo_span": lambda sd, d: (S.servo_whirr(max(d or 0.3, 0.12), 150, 230, sd), 0.0),
    "servo_short": lambda sd, d: (S.servo_whirr(0.18, 190, 280, sd), 0.0),
    # a span spreads peeps over it; a single frame is one tiny peep
    "chick": lambda sd, d: ((S.chick_peeps(max(2, int(round(d / 0.09)) + 1), sd, max(d, 0.12)) if d else S.chick_peeps(1, sd)), 0.0),
    "wing_beat": lambda sd, d: S.wing_beat(sd),
    "tiny_feet": lambda sd, d: S.tiny_feet(sd),
    "lamp_flicker": lambda sd, d: S.lamp_flicker(sd),
    "antenna_boing": lambda sd, d: S.antenna_boing(sd, min(max(d or 0.4, 0.3), 0.6)),
    "body_shiver": lambda sd, d: S.body_shiver(max(d or 0.12, 0.06), sd),
    "dust_rustle": lambda sd, d: S.dust_rustle(max(d or 0.5, 0.25), sd),
    "page_whoosh": lambda sd, d: S.page_whoosh(max(d or 0.27, 0.12), sd),
    "screen_hum": lambda sd, d: S.screen_hum(max(d or 1.6, 0.5), sd),
    "mitten_touch": lambda sd, d: S.mitten_touch(sd),
    "hop_wood": lambda sd, d: S.hop_thump(sd, "wood"),
    "hop_stone": lambda sd, d: S.hop_thump(sd, "stone"),
    "cloth_rustle": lambda sd, d: S.cloth_rustle(0.35, sd),
    "box_shift": lambda sd, d: S.box_shift(sd),
    "box_squeeze": lambda sd, d: S.box_squeeze(sd),
    "rail_front": lambda sd, d: S.rail_clack(sd, False),
    "rail_rear": lambda sd, d: S.rail_clack(sd, True),
    "power_up_fit": lambda sd, d: S.power_up_fit(d[1], d[2], d[0], sd),      # d = (pre, rise, settle)
    "crumb_patter": lambda sd, d: S.crumb_patter(max(d or 0.45, 0.2), sd),
}


# ----------------------------------------------------------------------------- key map
def SND(*sounds, span=False, note="", special=None, span_to=None, tail_fade=None, unless=()):
    """sounds: (src, target_lufs | None, align, dt). src: library stem, 'gen:<name>', '@bundled', 'cyc:<prefix>:<n>',
    'step:' (robot step on the shot's surface) or 'hop:' (soft weight on the shot's surface). dt: seconds after the cue
    time, or 'end' (end of the span). unless: if one of these keys is in the cue file, this key is covered by it."""
    return {"kind": "sound", "sounds": sounds, "span": span, "note": note, "special": special, "span_to": span_to,
            "tail_fade": tail_fade, "unless": unless}


def SIL(note):
    return {"kind": "silence", "note": note}


def COV(note, by=(), else_key=None):
    """covered by another key of the same file; if none of `by` is there, the hint becomes KEYMAP[else_key]."""
    return {"kind": "covered", "note": note, "by": by, "else_key": else_key}


def BED(note):
    return {"kind": "bed", "note": note}


META = {"kind": "meta", "note": "metadata"}
NOTES = {"kind": "notes", "note": "free text"}
CLOCK = {"kind": "clock", "note": "the one clock track"}

KEYMAP = {
    # metadata / picture only
    "shot": META, "fps": META, "frames": META, "global_start_frame": META, "id": META, "version": META, "clock": META,
    "bird.poses": META, "eye_flickers.glow": META, "ignition.glow": META, "ignition.expression": META, "head_turns.to": META,
    "head_turns.note": META, "bird_hops.where": META, "notes": NOTES, "note": NOTES,
    "camera": SIL("camera move"), "camera.*": SIL("camera move"), "push_in": SIL("camera move"), "holds": SIL("pose holds (picture)"),
    "screen": SIL("screen content (picture)"), "screen.*": SIL("screen content (picture)"), "insert": SIL("picture insert"),
    "cut": SIL("picture cut inside the shot"), "cuts": SIL("picture cuts inside the shot (events carry the sounds)"),
    "title.*": SIL("title card (picture)"), "card.*": SIL("logo card (picture)"), "readable_slip": SIL("the slip is legible (picture)"),
    "expressions.*": SIL("facial expression (picture)"), "growth.*": SIL("moss / ivy / nest growth (picture)"),
    "days.*": SIL("sun patches cross the floor (picture light)"), "screen_glow_fade": SIL("screen light fades (picture)"),
    "bird_head_turn": SIL("bird head turn - too small to hear"), "bird.head_turn": SIL("bird head turn - too small to hear"),
    "bird.sits_in_nest": SIL("the bird sits in the nest (picture)"), "anticipation": SIL("anticipation pose"),
    "head_lift.anticipation": SIL("anticipation pose"), "head_lift.settle": SIL("settles (the servo span covers it)"),
    "head_turns.anticipation": SIL("the eyes flick first (no sound)"), "bounce.peak": SIL("top of the bounce"),
    "tap.release": SIL("one click per touch"), "antenna_perk": SIL("same frame as the doorbell (the hero sound) - would be masked"),
    # covered by another key of the same file
    "head_turns.key": COV("head_turns.start (the servo spans start -> key)", ("head_turns.start",), "head_turn"),
    "head_turns.settle_end": COV("head_turns.start", ("head_turns.start", "head_turns.key")),
    "blinks.closed": COV("blinks.close (the shutter sound includes the open click)", ("blinks.close",), "blinks.close"),
    "blinks.open": COV("blinks.close", ("blinks.close", "blinks.closed")),
    "ignition.full": COV("ignition.start (the relay lands on the whine peak)", ("ignition.start",), "power_up"),
    "antenna_spring.snap": COV("antenna_boing (the boing is the snap)", ("antenna_boing", "antenna_spring.release"), "antenna_boing"),
    "antenna_spring.overshoot": COV("antenna_boing (its sway is the overshoot)", ("antenna_boing", "antenna_spring.release", "antenna_spring.snap")),
    "antenna_spring.wobbles": SIL("the wobble is in the boing's short decay - no extra boings (not cartoonish)"),
    "antenna_spring.rest": SIL("the antenna comes to rest (no sound)"), "antenna_spring.timing": META,
    "moss_crumbs": COV("sound_hints.moss_crumb_patter (the patter uses that span)", ("sound_hints.moss_crumb_patter",), "crumb_patter"),
    "antenna_spring.peak": COV("antenna_spring.release", ("antenna_spring.release", "antenna_boing")),
    "antenna_spring.settle": COV("antenna_spring.release", ("antenna_spring.release", "antenna_boing")),
    "hug_squeeze.start": COV("hug_squeeze.key", ("hug_squeeze.key",), "hug"),
    "hug_squeeze.settle": COV("hug_squeeze.key", ("hug_squeeze.key", "hug_squeeze.start")),
    "bird_hops.takeoff": COV("wing_flaps (one stroke per flap frame)", ("wing_flaps",), "wing_flaps"),
    "door_slide_start": COV("door_slam (the fast slide starts here)", ("door_slam",), "door_open"),
    "white_out_start": COV("white_out_full (the whoosh builds to it)", ("white_out_full",), "white_out_full"),
    "sound_hints.chick_peep": COV("chick_peeps", ("chick_peeps", "bird.chick_peeps"), "chick_peeps"),
    "sound_hints.tiny_feet_land": COV("bird_hops.land / bird_startle.land", ("bird_hops.land", "bird_startle.land"), "bird_hops.land"),
    "sound_hints.lamp_flicker_buzz": COV("eye_flickers", ("eye_flickers",), "eye_flickers"),
    "sound_hints.soft_tap": COV("tap.touch_down", ("tap.touch_down", "tap"), "tap"),
    "sound_hints.page_whoosh_soft": COV("page_change (uses this span)", ("page_change",), "page_whoosh"),
    "sound_hints.low_machine_hum_rises": COV("ignition (uses this span)", ("ignition.start",), "hum_rise"),
    "sound_hints.power_up_whine_peak": COV("ignition (peak)", ("ignition.start",), "power_up"),
    "sound_hints.dust_rustle": COV("dust_puff (uses this span)", ("dust_puff",), "dust"),
    "sound_hints.happy_chirp_electronic": COV("happy_eyes", ("happy_eyes",), "happy_eyes"),
    "sound_hints.box_cardboard_squeeze": COV("hug_squeeze.key", ("hug_squeeze.key", "hug"), "hug"),
    "sound_hints.soft_landing_on_box": COV("bird.lands_on_box", ("bird.lands_on_box",), "bird.lands_on_box"),
    "sound_hints.antenna_boing": COV("antenna_wiggle / antenna_boing / antenna_spring.release",
                                     ("antenna_wiggle", "antenna_boing", "antenna_spring.release"), "antenna_boing"),
    # bed controls
    "seasons": BED("S04 layers follow the picture's seasons"), "seasons.name": BED("S04 season -> layers"),
    "seasons.frames": BED("S04 season range"), "season_crossfades": BED("S04 layer crossfades"),
    "nights.dusk": BED("S04 day layers (birds, cicadas) dip"), "nights.dark": BED("S04 birds and cicadas 5 dB down while dark"),
    "nights.dawn": BED("S04 day layers return"), "sound_hints.rain": BED("S04 rain layer window"),
    "sound_hints.cicadas": BED("S04 cicada layer window"), "sound_hints.insects": BED("S04 cricket layer window"),
    "sound_hints.wind_snow": BED("S04 winter wind window"), "rain_on_glass": BED("S04 glass layer (rain on the door glass, under the rain layer)"),
    "sound_hints.rain_on_glass": BED("S04 glass layer (rain on the door glass, under the rain layer)"),
    "sound_hints.clock_ticks_accelerate": BED("clock track accelerates"), "sound_hints.ticks_slow_to_normal": BED("clock track slows back"),
    "sound_hints.clock_tick": BED("clock track: ticks forward during the range in the text"),
    "sound_hints.room_tone": BED("room tone is in the bed"), "sound_hints.room_tone_dust": BED("room tone is in the bed"),
    "sound_hints.night_room_tone": BED("room tone is in the bed"), "jolts": BED("S07b rail clacks"), "rail_joints": BED("S07b rail clacks"),
    "rail_jolts": BED("S07b rail clacks"),
    # the one clock track
    "clock_reads": CLOCK, "clock_tick": CLOCK, "clock_ticks": CLOCK,
    # hints that are sounds
    "sound_hints.screen_glow_hum": SND(("gen:screen_hum", None, "start", 0.0), span=True, note="faint screen hum over the range"),
    "sound_hints.bird_chirp": SND(("cyc:mejiro_call:4", -29, "start", 0.0), note="mejiro call"),
    "sound_hints.moss_crumb_patter": SND(("gen:crumb_patter", None, "start", 0.0), span=True, note="light patter of moss crumbs over the range"),
    "sound_hints.outside": SND(("school_chime_far_4note", None, "start", 0.0), special="text_range", tail_fade=1.2,
                               note="birds are in the bed; the distant school chime starts at the first frame of the range in the text"),
    # robot
    "steps": SND(("step:", None, "impact", 0.0), note="robot step, transient on the contact frame"),
    "stop": SND(("step:", -32, "impact", 0.0), note="final foot plant (soft step)"),
    "landing": SND(("step:", -31, "impact", 0.0), note="soft robot step on landing"),
    "hop_up": SND(("gen:servo_short", -32, "start", 0.0), ("hop:", -32, "impact", 0.0), note="short servo + soft push-off thump"),
    "hand_on_handle": SND(("gen:mitten_touch", -34, "impact", 0.0), note="mitten touches the wooden pull"),
    "door_slam": SND(("gen:door_fast", -16, "impact", 0.0), special="door_slam",
                     note="fast slide from door_slide_start into a hard wooden impact on this frame + glass/wood rattle"),
    "door_slide": SND(("gen:door_span", -27, "start", 0.0), span=True, note="slide fitted exactly to [start, fully open]"),
    "doorbell": SND(("intercom_pinpon", None, "impact", 0.0), note="first strike on the frame"),
    "sleeve_enters": SND(("gen:cloth_rustle", -35, "start", 0.0), note="uniform sleeve rustle"),
    "glove_withdraws": SND(("gen:cloth_rustle", -36, "start", 0.0), note="sleeve rustle"),
    "box_offered": SND(("gen:box_shift", -33, "start", 0.0), note="cardboard flexing in the hands"),
    "box_handover": SND(("box_handover", None, "impact", 0.0), note="grip thump on the frame"),
    "bow": SND(("gen:servo_span", -37, "start", 0.0), span=True, note="very soft servo over the bow"),
    "blinks.close": SND(("cyc:eyelid_shutter:2", None, "impact", 0.0), note="lamp shutter blink"),
    "blinks": SND(("cyc:eyelid_shutter:2", None, "impact", 0.0), note="lamp shutter blink"),
    "head_turns.start": SND(("gen:servo_span", -33, "start", 0.0), span_to="key", note="servo over start -> key"),
    "head_turn": SND(("gen:servo_span", -33, "start", 0.0), span=True, note="servo"),
    "head_tilt": SND(("gen:servo_span", -36, "start", 0.0), span=True, note="soft servo over the tilt"),
    "head_lift.up": SND(("gen:servo_span", -34, "start", 0.0), span=True, note="servo over the lift"),
    "eye_flickers": SND(("gen:lamp_flicker", None, "impact", 0.0), note="lamp flicker tick + buzz"),
    "eye_flickers.on": SND(("gen:lamp_flicker", None, "impact", 0.0), note="lamp flicker"),
    "eye_flickers.off": SND(("gen:lamp_flicker", -36, "impact", 0.0), note="lamp flicker (going off / coming back)"),
    "eye_flickers.full": SND(("gen:lamp_flicker", None, "impact", 0.0), note="the lamp catches"),
    "ignition.start": SND(("gen:power_up_fit", -20, "impact", 0.0), special="ignition",
                          note="power-up fitted to the picture: hum from the hint start, rise from ignition.start, relay on the whine peak"),
    "antenna_spring.release": SND(("gen:antenna_boing", None, "impact", 0.0), unless=("antenna_boing",),
                                  note="short, soft, low mechanical boing"),
    "antenna_boing": SND(("gen:antenna_boing", None, "impact", 0.0), note="short, soft, low mechanical boing (the spring snaps free)"),
    "antenna_wiggle": SND(("gen:antenna_boing", -32, "impact", 0.0), span=True, note="soft boing at the start of the wiggle"),
    "power_shiver": SND(("gen:body_shiver", None, "start", 0.0), span=True, note="enamel body shiver over the range"),
    "dust_puff": SND(("gen:dust_rustle", None, "start", 0.0), special="dust_puff", note="dust rustle (length from sound_hints.dust_rustle)"),
    "dust": SND(("gen:dust_rustle", None, "start", 0.0), span=True, note="dust rustle over the range"),
    "hum_rise": SND(("gen:power_up_fit", -22, "start", 0.0), special="hum_rise", note="machine hum rising over the range"),
    "chick_peeps": SND(("gen:chick", None, "start", 0.0), span=True, note="tiny high chick peeps (a span spreads them; one per listed frame)"),
    "chicks_peep": SND(("gen:chick", None, "start", 0.0), span=True, note="tiny high chick peeps spread over the range"),
    "bird.chick_peeps": SND(("gen:chick", None, "start", 0.0), span=True, note="tiny high chick peeps, one per frame"),
    "chicks_peek": SND(("gen:chick", None, "start", 0.0), span=True, unless=("chick_peeps", "bird.chick_peeps"),
                       note="chicks visible: peeps over the range (only if no chick_peeps key)"),
    "bird.chicks_peek": SND(("gen:chick", None, "start", 0.0), span=True, unless=("chick_peeps", "bird.chick_peeps"),
                            note="chicks visible: peeps over the range (only if no chick_peeps key)"),
    "chick": SND(("gen:chick", None, "start", 0.0), span=True, note="tiny high chick peeps"),
    "hug_squeeze.key": SND(("gen:box_squeeze", None, "impact", 0.0), note="box squeeze, grip on the key frame"),
    "hug": SND(("gen:box_squeeze", None, "impact", 0.0), note="box squeeze"),
    "happy_eyes": SND(("robot_beep_happy", None, "start", 0.0), note="happy beep (non-verbal)"),
    "bounce.up": SND(("gen:servo_short", -35, "start", 0.0), note="tiny servo"),
    "bounce.land": SND(("hop:", -31, "impact", 0.0), note="soft landing thump"),
    # birds
    "wing_flaps": SND(("gen:wing_beat", None, "impact", 0.0), note="one wing stroke per frame"),
    "bird.flaps": SND(("gen:wing_beat", None, "impact", 0.0), note="one wing stroke per frame"),
    "pecks": SND(("cyc:peck_glass:3", None, "impact", 0.0), note="beak on the phone glass"),
    "screen_wake": SND(("screen_wake", None, "start", 0.0), note="soft one-note glow (not a notification)"),
    "bird_hops.land": SND(("gen:tiny_feet", None, "impact", 0.0), note="tiny feet"),
    "bird_startle.jump": SND(("mejiro_call_1", -30, "start", 0.0), note="startled chirp (the strokes come from wing_flaps)"),
    "bird_startle.land": SND(("gen:tiny_feet", None, "impact", 0.0), note="tiny feet"),
    "bird.visit": SND(("gen:wing_beat", None, "impact", 0.0), ("gen:wing_beat", -34, "impact", 0.07), ("cyc:mejiro_call:4", -31, "start", 0.12),
                      ("gen:wing_beat", -34, "impact", "end"), span=True,
                      note="quick visit [arrive, leave]: two strokes + a soft call on arrival, a stroke on leaving"),
    "bird.lands_on_box": SND(("gen:tiny_feet", -35, "impact", 0.0), note="tiny feet on cardboard"),
    # S06c wind / white-out, S05b tap and page
    "wind_petals_burst": SND(("wind_gust_synth", None, "start", 0.0), tail_fade=0.6, note="gust rises from the burst"),
    "white_out_full": SND(("@whoosh-cinematic", -21, "peak", 0.0), note="whoosh peak on the full white-out"),
    "tap.touch_down": SND(("@click-soft", -28, "impact", 0.0), note="soft mitten tap"),
    "page_change": SND(("gen:page_whoosh", None, "start", 0.0), special="page_change", note="soft page swish (length from sound_hints.page_whoosh_soft)"),
    "page_whoosh": SND(("gen:page_whoosh", None, "start", 0.0), span=True, note="soft page swish over the range"),
    # older key names (still accepted) and heuristic targets
    "door_open": SND(("door_slide_gentle", None, "start", 0.0), note="gentle door"), "door_gentle": SND(("door_slide_gentle", None, "start", 0.0), note="gentle door"),
    "intercom": SND(("intercom_pinpon", None, "impact", 0.0), note="intercom"), "box_place": SND(("cyc:box_set_down:3", None, "impact", 0.0), note="box set down"),
    "beep_sad": SND(("robot_beep_sad", None, "start", 0.0), note="sad beep"), "beep_happy": SND(("robot_beep_happy", None, "start", 0.0), note="happy beep"),
    "furin": SND(("cyc:furin:3", None, "start", 0.0), note="wind chime"), "chime": SND(("school_chime_far_4note", None, "start", 0.0), tail_fade=1.2, note="distant school chime"),
    "swallow": SND(("swallow_flyby", None, "start", 0.0), note="swallow fly-by"), "songbird": SND(("cyc:songbird:4", None, "start", 0.0), note="songbird"),
    "crow": SND(("cyc:crow_far:2", None, "start", 0.0), note="distant crow"),
    "bird_visit": SND(("wing_flutter", -30, "start", 0.0), ("cyc:mejiro_call:4", -27, "start", 0.35), note="wing flutter + call"),
    "bird_call": SND(("cyc:mejiro_call:4", None, "start", 0.0), note="mejiro call"),
    "bird_down": SND(("cyc:mejiro_call:4", -27, "start", 0.0), ("wing_flutter", -31, "start", 0.08), note="call + flutter"),
    "peck": SND(("peck_glass_seq", None, "start", 0.0), note="three pecks"), "tap": SND(("@click-soft", -28, "impact", 0.0), note="soft tap"),
    "power_up": SND(("robot_power_up", None, "impact", 0.0), note="power-up (relay on the frame)"),
    "stand_up": SND(("joint_creak_1", -27, "start", 0.0), ("servo_whirr_3", -29, "start", 0.35), ("joint_creak_2", -28, "start", 0.9), note="creaks + servo"),
    "creak": SND(("cyc:joint_creak:3", None, "start", 0.0), note="joint creak"),
    "debris": SND(("debris_fall", None, "start", 0.0), note="moss and dust fall"), "flock": SND(("flock_takeoff", None, "start", 0.0), note="flock takes off"),
    "gust": SND(("wind_gust_synth", None, "start", 0.0), ("@whoosh-cinematic", -21, "peak", 2.5), tail_fade=0.6, note="gust + whoosh"),
    "run": SND(("cyc:robot_run_stone:4", None, "impact", 0.0), note="running step"),
    "bag": SND(("paper_bag_rustle", None, "start", 0.0), note="paper bag"), "mailbox": SND(("mailbox_open", None, "start", 0.0), note="mailbox"),
    "mailbox_close": SND(("mailbox_clank", None, "impact", 0.0), note="mailbox clank"), "slip": SND(("paper_slip", None, "start", 0.0), note="paper slip"),
    "servo": SND(("cyc:servo_whirr:3", None, "start", 0.0), note="servo whirr"), "rustle": SND(("gen:cloth_rustle", -35, "start", 0.0), note="soft rustle"),
    "crumb_patter": SND(("gen:crumb_patter", None, "start", 0.0), span=True, note="light patter of crumbs over the range"),
}
ALIASES = {"head_turns": "head_turn", "footsteps": "steps", "step": "steps", "taps": "tap", "door": "door_open", "boxes": "box_place",
           "box_down": "box_place", "happy": "beep_happy", "sad": "beep_sad", "wind_chime": "furin", "birds_fly": "flock",
           "eyes_on": "power_up", "pecks_glass": "pecks", "bird_land": "bird_visit", "blink": "blinks"}
# name fragments -> closest existing sound for keys nobody mapped (listed for review in the report)
HEURISTICS = [("clock", "clock_reads"), ("step", "steps"), ("foot", "steps"), ("land", "landing"), ("flap", "wing_flaps"),
              ("wing", "wing_flaps"), ("peck", "pecks"), ("blink", "blinks"), ("tilt", "head_tilt"), ("turn", "head_turn"),
              ("nod", "head_turn"), ("chirp", "sound_hints.bird_chirp"), ("peep", "chick_peeps"), ("chick", "chick_peeps"),
              ("boing", "antenna_boing"), ("antenna", "antenna_boing"), ("bell", "doorbell"), ("door", "door_open"), ("box", "box_place"),
              ("beep", "beep_happy"), ("servo", "servo"), ("creak", "creak"), ("tap", "tap"), ("rustle", "rustle"), ("chime", "chime"),
              ("furin", "furin"), ("crumb", "crumb_patter"), ("patter", "crumb_patter"), ("moss", "crumb_patter"), ("dust", "dust")]


def lookup(path):
    """exact path, then 'parent.*', then (single-component paths only) aliases. -> (rule, key) or (None, None)."""
    if path in KEYMAP:
        return KEYMAP[path], path
    parts = path.split(".")
    for i in range(len(parts) - 1, 0, -1):
        wc = ".".join(parts[:i]) + ".*"
        if wc in KEYMAP:
            return KEYMAP[wc], wc
    if len(parts) == 1 and ALIASES.get(path) in KEYMAP:
        return KEYMAP[ALIASES[path]], ALIASES[path]
    return None, None


def heuristic(path):
    last = path.split(".")[-1].lower()
    for frag, k in HEURISTICS:
        if frag in last:
            return KEYMAP[k], k
    return None, None


def has_path(d, path):
    cur = [d]
    for part in path.split("."):
        nxt = []
        for c in cur:
            if isinstance(c, dict) and part in c:
                nxt.append(c[part])
            elif isinstance(c, list):
                nxt += [it[part] for it in c if isinstance(it, dict) and part in it]
        if not nxt:
            return False
        cur = nxt
    return True


def has_cue(data, key):
    evs = data.get("events") if isinstance(data.get("events"), list) else []
    return has_path(data, key) or any(isinstance(e, dict) and str(e.get("sfx") or e.get("key") or "") == key for e in evs)


# ----------------------------------------------------------------------------- planned defaults for shots without cue files
# (key, frames, opts); design=True: environmental, kept when a free-form cue file does not cover its family
DEFAULTS = {
    "S01": [("swallow", [42], {"design": True}), ("songbird", [95], {"pan": 0.4, "design": True})],
    "S02a": [("steps", [4, 19, 34, 49, 64, 79], {"pan_path": (-0.7, 0.25)}), ("bag", [0], {}), ("crow", [24], {"design": True}), ("mailbox", [86], {})],
    "S02b": [("slip", [8], {}), ("mailbox_close", [30], {}), ("beep_sad", [48], {})],
    "S03": [("chime", [100], {"design": True})],
    "S05a": [("bird_down", [8], {}), ("peck", [52], {}), ("screen_wake", [64], {}), ("bird_call", [96], {})],
    "S05b": [("tap", [45], {})],
    "S06a": [("power_up", [50], {})],
    "S06b": [("stand_up", [6], {}), ("debris", [34], {}), ("flock", [58], {}), ("bird_call", [80], {"gain_db": -3}), ("steps", [112], {"gain_db": -3})],
    "S06c": [("door_slam", [33], {}), ("wind_petals_burst", [31], {"design": True}), ("white_out_full", [73], {"design": True})],
    "S07a": [("run", list(range(0, 129, 8)), {})],
    "S07c": [("box_place", [25, 55], {})],
    "S07d": [("bird_visit", [86], {})],
    "S08a": [("steps", [0, 14, 28], {"pan_path": (0.6, 0.1), "gain_db": -2}), ("crow", [20], {"gain_db": -3, "design": True}),
             ("head_turn", [52], {}), ("door_open", [80], {})],
    "S08b": [("doorbell", [24], {}), ("servo", [45], {}), ("steps", [56, 66], {}), ("door_open", [74], {"gain_db": 2}), ("box_handover", [104], {})],
    "S08c": [("hug", [6], {}), ("beep_happy", [30], {}), ("bird_visit", [58], {})],
    "S09": [("furin", [45, 150, 228], {"design": True}), ("bird_call", [96], {"gain_db": -4})],
}
FAMILY = {"door_open": "door", "door_slam": "door", "door_gentle": "door", "door_slide": "door", "intercom": "bell", "doorbell": "bell",
          "gust": "gust", "wind_petals_burst": "gust", "white_out_full": "gust", "chime": "chime", "sound_hints.outside": "chime"}


def fam(k):
    return FAMILY.get(k, k)


CUE_FILES_READ = []      # (file, size, mtime) of every cue file the mix used - copied into the report


def read_cues(defaults_only):
    found, ignored = {}, []
    if defaults_only or not os.path.isdir(RENDERS):
        return found, ignored
    for fp in sorted(glob.glob(os.path.join(RENDERS, "*_cues.json"))):
        sid = os.path.basename(fp)[:-len("_cues.json")]
        if sid not in SHOT:
            ignored.append(os.path.basename(fp))
            continue
        try:
            st = os.stat(fp)
            with open(fp) as f:
                found[sid] = json.load(f)
            CUE_FILES_READ.append({"file": os.path.relpath(fp, P), "size_bytes": st.st_size,
                                   "mtime": datetime.datetime.fromtimestamp(st.st_mtime).isoformat(timespec="seconds")})
        except (OSError, json.JSONDecodeError) as e:
            ignored.append(f"{os.path.basename(fp)} (unreadable: {e})")
    return found, ignored


# ----------------------------------------------------------------------------- cue interpretation
def is_num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def seed_of(*parts):
    return zlib.crc32(repr(parts).encode()) % 100000


def leaves(path, v, parent=None):
    """walk a cue value: yields (path, value, parent_dict) for numbers, number lists, span lists and strings."""
    if isinstance(v, dict):
        for k, x in v.items():
            yield from leaves(f"{path}.{k}", x, parent)
    elif isinstance(v, list) and v and all(isinstance(it, dict) for it in v):
        for it in v:
            for k, x in it.items():
                for lp, lv, _ in leaves(f"{path}.{k}", x, it):
                    yield lp, lv, it
    else:
        yield path, v, parent


def times_of(v, span):
    """-> list of (start_frame, end_frame or None)."""
    if is_num(v):
        return [(float(v), None)]
    if isinstance(v, list):
        if span and len(v) == 2 and is_num(v[0]) and is_num(v[1]):
            return [(float(v[0]), float(v[1]))]
        out = []
        for it in v:
            if is_num(it):
                out.append((float(it), None))
            elif isinstance(it, list) and len(it) >= 2 and is_num(it[0]) and is_num(it[1]):
                out.append((float(it[0]), float(it[1])))
            elif isinstance(it, dict):
                f0 = next((it[k] for k in ("frame", "at", "start", "f") if is_num(it.get(k))), None)
                f1 = next((it[k] for k in ("end", "to", "stop") if is_num(it.get(k))), None)
                if f0 is not None:
                    out.append((float(f0), float(f1) if f1 is not None else None))
        return out
    return []


def text_range(v):
    m = re.search(r"(\d+)\s*(?:-|–|to)\s*(\d+)", str(v))
    return (int(m.group(1)), int(m.group(2))) if m else None


def summarise(v):
    s = json.dumps(v, ensure_ascii=False)
    return s if len(s) <= 64 else s[:61] + "..."


class Cues:
    def __init__(self, no_crow=False):
        self.no_crow = no_crow
        self.places = []        # one-shot placements
        self.rows = []          # mapping table rows
        self.unmapped = []      # keys that became silence for lack of a rule
        self.guessed = []       # keys mapped by the name heuristic (closest existing sound)
        self.warnings = []
        self.ctrl = defaultdict(dict)
        self.count = defaultdict(int)

    def row(self, sid, key, value, mapping, n=""):
        self.rows.append({"shot": sid, "key": key, "value": value, "mapping": mapping, "placed": n})

    def flag(self, sid, key, value, reason):
        self.unmapped.append({"shot": sid, "key": key, "value": value, "reason": reason})
        self.row(sid, key, value, f"**UNMAPPED** - silence ({reason})")

    def resolve_src(self, sid, src, i):
        if src.startswith("cyc:"):
            _, pre, n = src.split(":")
            return f"{pre}_{i % int(n) + 1}"
        if src == "step:":
            surf = STEP_SURFACE.get(sid, "stone")
            return f"robot_step_{surf}_{i % (4 if surf == 'stone' else 3) + 1}"
        if src == "hop:":
            return "gen:hop_" + STEP_SURFACE.get(sid, "stone")
        return src

    def add(self, sid, t, src, target, align, key, origin, dur=None, gain_db=0.0, pan=0.0, note="", tail_fade=None):
        a, b = SHOT[sid]
        if t > b + 0.02 or t < a - 0.02:
            self.warnings.append(f"{sid} {key}: cue at {t:.3f} s is outside the shot ({a:.2f}-{b:.2f} s)")
        self.places.append({"t": t, "src": src, "target": (target if target is not None else target_for(src)) + gain_db, "align": align,
                            "key": key, "shot": sid, "origin": origin, "dur": dur, "pan": pan, "note": note, "tail_fade": tail_fade,
                            "seed": seed_of(sid, key, round(t, 3), src)})

    def apply_rule(self, sid, a, fps, path, rule, value, parent, data, origin, gain_db=0.0, pan_fn=None):
        """place the sounds of a rule for every time in value; returns the number placed."""
        sp = rule.get("special")
        hints = data.get("sound_hints") if isinstance(data.get("sound_hints"), dict) else {}
        if sp == "text_range":
            r = text_range(value)
            spans = [(float(r[0]), None)] if r else []
        else:
            spans = times_of(value, rule["span"])
        placed = 0
        for k_t, (f0, f1) in enumerate(spans):
            t0 = a + f0 / fps
            dur = (f1 - f0) / fps if f1 is not None else None
            if rule.get("span_to") and parent is not None and is_num(parent.get(rule["span_to"])):
                dur = max((parent[rule["span_to"]] - f0) / fps, 0.1)
            if sp == "door_slam":
                st = data.get("door_slide_start")
                dur = (f0 - st) / fps if is_num(st) and st < f0 else 0.167
            elif sp == "ignition":
                ign = data.get("ignition") if isinstance(data.get("ignition"), dict) else {}
                peak = hints.get("power_up_whine_peak")
                if not is_num(peak):
                    peak = ign.get("full") if is_num(ign.get("full")) else f0 + 4
                hum = hints.get("low_machine_hum_rises")
                hum = hum if isinstance(hum, list) and len(hum) == 2 else [f0 - 2, peak + 4]
                dur = (max((f0 - hum[0]) / fps, 0.0), max((peak - f0) / fps, 0.06), max((hum[1] - peak) / fps, 0.1) + 0.4)
                t0 = a + peak / fps           # impact = the whine peak / relay
            elif sp == "hum_rise":
                d_ = dur or 0.33
                dur = (0.0, max(d_ * 0.7, 0.06), max(d_ * 0.3, 0.1) + 0.3)
            elif sp == "dust_puff":
                h = hints.get("dust_rustle")
                dur = (h[1] - h[0]) / fps if isinstance(h, list) and len(h) == 2 else 0.45
            elif sp == "page_change":
                h = hints.get("page_whoosh_soft")
                dur = (h[1] - h[0]) / fps if isinstance(h, list) and len(h) == 2 else 0.25
            for j, (src, target, align, dt) in enumerate(rule["sounds"]):
                if dt == "end":
                    if dur is None or isinstance(dur, tuple):
                        continue
                    tt = t0 + dur
                else:
                    tt = t0 + dt
                i = self.count[(sid, path, j)]
                self.count[(sid, path, j)] += 1
                self.add(sid, tt, self.resolve_src(sid, src, i), target, align, path, origin, dur=dur, gain_db=gain_db,
                         pan=pan_fn(k_t) if pan_fn else 0.0, note=rule.get("note", ""), tail_fade=rule.get("tail_fade"))
                placed += 1
        return placed

    # ------------------------------------------------------------------ events lists
    def event_group(self, sid, a, fps, name, lst, data, placed_fams):
        frames = [e["frame"] for e in lst]
        fr_s = summarise(frames)
        label = f"events: {name}"
        if self.no_crow and name.startswith("crow"):
            self.row(sid, label, fr_s, "silence (--no-crow)")
            return
        if name in LOOP_LAYER:
            layer = LOOP_LAYER[name]
            if layer == "train":
                self.row(sid, label, fr_s, "bed: the train rumble is amb/S07b.wav (smooth, no joints); the joints are laid on the jolts (rail table)")
            elif layer in BED_CONTENTS[LOCATION[sid]]:
                self.row(sid, label, fr_s, f"bed: '{layer}' is already in amb/{sid}.wav (not laid twice)")
            else:
                self.ctrl[sid].setdefault("extra_layers", []).append(name)
                self.row(sid, label, fr_s, f"bed: '{layer}' added for the shot (it is not in the location bed)", 1)
            return
        if name.startswith("clock_t") or name in ("clock", "clock_reads"):
            self.ctrl[sid].setdefault("clock_anchors", []).extend(a + f / fps for f in frames)
            self.row(sid, label, fr_s, "clock track: an accented tick lands on each frame (the clock is one track, not doubled)", len(frames))
            return
        if sid == "S07b" and re.match(r"(rail|train_joint|joint_clack)", name):
            kind = "rear" if "rear" in name else ("front" if "front" in name else "pair")
            self.ctrl["S07b"].setdefault("rail_events", []).extend((a + f / fps, kind) for f in frames)
            self.row(sid, label, fr_s, "rail joint clacks laid exactly on these frames (replaces the notes rhythm)", len(frames))
            return
        if sid == "S06c" and name.startswith("door_"):
            self.ctrl["S06c"]["door_open_t"] = a + min(frames) / fps
        if sid == "S08b" and name.startswith("door_"):
            self.ctrl["S08b"]["door_span"] = (a + min(frames) / fps, a + min(frames) / fps + 0.6)
        exact_key = name not in LIB and lookup(name)[0] is not None and lookup(name)[0]["kind"] == "sound"
        cands = [] if exact_key else ([name] if name in LIB else sorted(s for s in LIB if re.sub(r"_\d+$", "", s) == re.sub(r"_\d+$", "", name)))
        if cands:
            for i, e in enumerate(lst):
                stem = cands[i % len(cands)]
                align = "impact" if stem.startswith(IMPACT_PREFIXES) else "start"
                self.add(sid, a + e["frame"] / fps, stem, None, align, label, "events", gain_db=float(e.get("gain_db", 0.0)),
                         pan=float(e.get("pan", 0.0)))
            align = "impact" if cands[0].startswith(IMPACT_PREFIXES) else "start"
            how = "transient on the frame" if align == "impact" else "starts on the frame"
            if name in LIB:
                self.row(sid, label, fr_s, f"sound `{name}` ({how})", len(lst))
            else:
                self.guessed.append({"shot": sid, "key": label, "value": fr_s, "sound": ", ".join(cands)})
                self.row(sid, label, fr_s, f"sound: closest library files {', '.join(cands)} ({how}) - no file named '{name}'", len(lst))
            placed_fams.add(fam(name))
            return
        rule, kp = lookup(name)
        guess = False
        if rule is None:
            rule, kp = heuristic(name)
            guess = rule is not None
        if rule and rule["kind"] == "sound":
            n = self.apply_rule(sid, a, fps, kp, rule, frames, None, data, "events")
            self.row(sid, label, fr_s, f"key '{kp}'{' (closest by name)' if guess else ''}: {rule.get('note', '')}", n)
            if guess:
                self.guessed.append({"shot": sid, "key": label, "value": fr_s, "sound": kp})
            placed_fams.add(fam(kp))
        elif rule and rule["kind"] == "clock":
            self.ctrl[sid].setdefault("clock_anchors", []).extend(a + f / fps for f in frames)
            self.row(sid, label, fr_s, "clock track: an accented tick lands on each frame", len(frames))
        elif rule:
            self.row(sid, label, fr_s, f"{rule['kind']}: {rule['note']}")
        else:
            self.flag(sid, label, fr_s, "unknown sfx name: no library file, no cue key")

    # ------------------------------------------------------------------ free-form keys
    def key_path(self, sid, a, fps, path, items, data, has_events, placed_fams):
        vals = [v for v, _ in items]
        vs = summarise(vals[0] if len(vals) == 1 else vals)
        rule, kp = lookup(path)
        guess = False
        if rule is None and not all(isinstance(v, str) for v in vals):
            rule, kp = heuristic(path)
            guess = rule is not None
        if rule is None:
            self.flag(sid, path, vs, "no rule for this key")
            return
        kind = rule["kind"]
        note_pre = ""
        if kind == "covered":
            by = rule.get("by") or ()
            if has_events or not by or any(has_cue(data, b) for b in by):
                self.row(sid, path, vs, f"covered by {rule['note']}")
                return
            if not rule.get("else_key"):
                self.row(sid, path, vs, f"covered by {rule['note']} (that key is absent; nothing else to place)")
                return
            kp = rule["else_key"]
            rule = KEYMAP[kp]
            kind = rule["kind"]
            note_pre = f"(no {' / '.join(by)} key) -> key '{kp}': "
        if kind == "sound":
            cover = next((u for u in rule.get("unless", ()) if has_cue(data, u)), None)
            if cover:
                self.row(sid, path, vs, f"covered by '{cover}' (same sound, not doubled)")
                return
            if all(isinstance(v, str) for v in vals) and rule.get("special") != "text_range":
                self.flag(sid, path, vs, f"key '{kp}' has a text value, no frame")
                return
            if has_events:
                self.row(sid, path, vs, "covered by the events list (picture timing; no extra sound)")
                return
            if self.no_crow and kp == "crow":
                self.row(sid, path, vs, "silence (--no-crow)")
                return
            n = sum(self.apply_rule(sid, a, fps, kp, rule, v, parent, data, "cue key") for v, parent in items)
            if n == 0:
                self.flag(sid, path, vs, f"key '{kp}' has no usable frame numbers")
                return
            placed_fams.add(fam(kp))
            self.row(sid, path, vs, f"sound{' (closest by name)' if guess else ''}: {note_pre}{rule.get('note', '') or kp}", n)
            if guess:
                self.guessed.append({"shot": sid, "key": path, "value": vs, "sound": kp})
        elif kind == "clock":
            frames = [f for v in vals for f, _ in times_of(v, False)]
            if frames:
                self.ctrl[sid].setdefault("clock_anchors", []).extend(a + f / fps for f in frames)
                self.row(sid, path, vs, "clock track: an accented (soft) tick lands on each frame; the 1 Hz grid is phased on it", len(frames))
            else:
                self.row(sid, path, vs, "metadata: what the clock reads (no frame); the tick grid is phased on the head turn to the clock")
            if guess:
                self.guessed.append({"shot": sid, "key": path, "value": vs, "sound": "clock track"})
        elif kind == "notes":
            self.row(sid, path, vs, self.ambience_check(sid, " ".join(str(v) for v in vals)))
        elif kind == "meta":
            self.row(sid, path, vs, "metadata")
        else:
            label = {"silence": "silence", "bed": "bed control"}[kind]
            self.row(sid, path, vs, f"{label}: {rule['note']}")

    def ambience_check(self, sid, text):
        m = re.search(r"ambience:\s*(.*?)(?:\.\s|$)", text)
        if not m:
            return "metadata (free text)"
        part = m.group(1)
        named = [LOOP_LAYER.get(x, x[:-5]) for x in re.findall(r"\b([a-z]+(?:_[a-z]+)*_loop)\b", part)]
        named += [AMBIENCE_WORDS[w] for w in re.findall(r"\b([a-z]+)\b", part) if w in AMBIENCE_WORDS]
        named = list(OrderedDict.fromkeys(named))
        bed = BED_CONTENTS[LOCATION[sid]]
        missing = [x for x in named if x not in bed]
        for x in missing:
            self.unmapped.append({"shot": sid, "key": "notes (ambience)", "value": x, "reason": "named in the notes, not in the location bed"})
        ok = ", ".join(f"{x} {'in the bed' if x in bed else 'MISSING'}" for x in named)
        return f"metadata; ambience named: {ok}" + (f" (amb/{sid}.wav)" if not missing else "")

    # ------------------------------------------------------------------ one shot
    def interpret(self, sid, data):
        a = SHOT[sid][0]
        fps = float(data["fps"]) if is_num(data.get("fps")) and data["fps"] > 0 else FPS
        evs = data.get("events")
        has_events = isinstance(evs, list)
        placed_fams = set()
        if has_events:
            self.row(sid, "events", f"{len(evs)} entries", "REPLACE all default one-shots of the shot (the ambience bed stays)")
            groups = OrderedDict()
            for ev in evs:
                if not isinstance(ev, dict):
                    self.flag(sid, "events[?]", summarise(ev), "entry is not an object")
                    continue
                fr = ev.get("frame")
                if is_num(fr):
                    frs = [fr]
                elif isinstance(ev.get("frames"), list):
                    frs = [f for f in ev["frames"] if is_num(f)]
                else:
                    frs = []
                name = str(ev.get("sfx") or ev.get("key") or ev.get("name") or ev.get("file") or "")
                name = os.path.splitext(os.path.basename(name))[0]
                if not frs or not name:
                    self.flag(sid, f"events: {name or '?'}", summarise(ev), "entry without a frame or a name")
                    continue
                for f in frs:
                    groups.setdefault(name, []).append(dict(ev, frame=f))
            for name, lst in groups.items():
                self.event_group(sid, a, fps, name, lst, data, placed_fams)
        by_path = OrderedDict()
        for key, val in data.items():
            if key == "events":
                continue
            for path, v, parent in leaves(key, val):
                by_path.setdefault(path, []).append((v, parent))
        for path, items in by_path.items():
            self.key_path(sid, a, fps, path, items, data, has_events, placed_fams)
        # bed and clock controls
        if sid == "S03":
            ht = data.get("head_turns")
            for h in ht if isinstance(ht, list) else []:
                if isinstance(h, dict) and str(h.get("to", "")).startswith("clock") and is_num(h.get("key")):
                    self.ctrl["S03"]["clock_phase"] = a + h["key"] / fps
                    break
            hint = data.get("sound_hints", {}).get("clock_tick") if isinstance(data.get("sound_hints"), dict) else None
            r = text_range(hint) if isinstance(hint, str) else (tuple(hint) if isinstance(hint, list) and len(hint) == 2 else None)
            if r:
                self.ctrl["S03"]["clock_look"] = (a + r[0] / fps, a + r[1] / fps)
        if sid == "S04":
            s04, unknown = parse_s04(data, fps)
            self.ctrl["S04"]["s04"] = s04
            for nm in unknown:
                self.flag(sid, "seasons.name", nm, "season name has no layer")
        if sid == "S06c" and is_num(data.get("door_slide_start")):
            self.ctrl["S06c"]["door_open_t"] = a + data["door_slide_start"] / fps
        if sid == "S08b" and isinstance(data.get("door_slide"), list) and len(data["door_slide"]) == 2:
            self.ctrl["S08b"]["door_span"] = (a + data["door_slide"][0] / fps, a + data["door_slide"][1] / fps)
        if sid == "S07b":
            self.ctrl["S07b"]["rail_parsed"] = parse_rail(data, a, fps)
        return has_events, placed_fams

    def defaults(self, sid, mode, covered=frozenset()):
        """mode 'all' (no cue file) or 'design' (free-form cue file: environmental defaults whose family it does not cover)."""
        a = SHOT[sid][0]
        for key, frames, opts in DEFAULTS.get(sid, []):
            fr_s = summarise(frames)
            if mode == "design":
                if not opts.get("design"):
                    self.row(sid, f"(default) {key}", fr_s, "replaced: the cue file gives the picture's own timing")
                    continue
                if fam(key) in covered:
                    self.row(sid, f"(default) {key}", fr_s, "dropped: the cue file covers it")
                    continue
            if self.no_crow and key == "crow":
                self.row(sid, f"(default) {key}", fr_s, "silence (--no-crow)")
                continue
            nfr = len(frames)
            pan_fn = None
            if "pan_path" in opts:
                p0, p1 = opts["pan_path"]
                pan_fn = lambda i, p0=p0, p1=p1: p0 + (p1 - p0) * (i / max(nfr - 1, 1))
            elif "pan" in opts:
                pan_fn = lambda i, p=opts["pan"]: p
            n = self.apply_rule(sid, a, FPS, key, KEYMAP[key], frames, None, {}, "default", gain_db=float(opts.get("gain_db", 0.0)), pan_fn=pan_fn)
            self.row(sid, f"(default) {key}", fr_s, "planned default" + (" (design: environmental)" if opts.get("design") else ""), n)


def parse_rail(data, a, fps):
    """S07b rail clacks: a jolts key (frames, or {t0, period, second}), else the notes 't=0.55+2.08k s ... +0.16 s second
    bogie', else the coordinator's numbers (0.55 + 2.08k s, +0.16 s)."""
    b = SHOT["S07b"][1]
    for k in ("jolts", "rail_joints", "rail_jolts"):
        v = data.get(k)
        if isinstance(v, list) and any(is_num(f) for f in v):
            out = []
            for f in v:
                if is_num(f):
                    out += [(a + f / fps, "front"), (a + f / fps + 0.16, "rear")]
            return out, f"{k} key (frames), second bogie +0.16 s"
        if isinstance(v, dict):
            t0 = next((v[x] for x in ("t0", "first_s", "offset_s", "first") if is_num(v.get(x))), None)
            per = next((v[x] for x in ("period", "period_s") if is_num(v.get(x))), None)
            off = next((v[x] for x in ("second", "second_bogie_s", "bogie_s", "second_s") if is_num(v.get(x))), 0.16)
            if t0 is not None and per:
                return rail_grid(a, b, t0, per, off), f"{k} key: t = {t0} + {per}k s, second bogie +{off} s"
    t0, per, off, src = 0.55, 2.08, 0.16, "coordinator's numbers"
    txt = " ".join(str(data.get(k, "")) for k in ("notes", "note"))
    m = re.search(r"t\s*=\s*([\d.]+)\s*\+\s*([\d.]+)\s*k", txt)
    if m:
        t0, per, src = float(m.group(1)), float(m.group(2)), "notes"
        m2 = re.search(r"\+\s*([\d.]+)\s*s\s+second bogie", txt)
        if m2:
            off = float(m2.group(1))
    return rail_grid(a, b, t0, per, off), f"{src}: t = {t0} + {per}k s from the shot start, second bogie +{off} s"


def rail_grid(a, b, t0, per, off):
    out, k = [], 0
    while a + t0 + per * k < b:
        t = a + t0 + per * k
        out += [(t, "front"), (t + off, "rear")]
        k += 1
    return out


S04_LAYERS = ("birds", "rain", "glass", "cicadas", "insects", "winter")
S04_LAYER_DB = {"birds": -6.0, "rain": 0.0, "glass": -7.0, "cicadas": -3.0, "insects": -4.0, "winter": -5.0}
S04_DEFAULT_WINDOWS = {"birds": [(0, 54), (288, 330)], "rain": [(54, 138)], "glass": [(54, 138)], "cicadas": [(69, 128)],
                       "insects": [(138, 216)], "winter": [(216, 288)]}


def season_layers(name):
    n = str(name).lower()
    out = []
    if "spring" in n:
        out.append("birds")
    if "summer" in n:
        out += ["rain", "glass", "cicadas"]
    elif "rain" in n:
        out += ["rain", "glass"]
    if "autumn" in n or "fall" in n:
        out.append("insects")
    if "winter" in n or "snow" in n:
        out.append("winter")
    return out


def parse_s04(data, fps):
    """windows (S04-local frames) per layer, crossfade spans, night dips, clock schedule; and unknown season names."""
    win = {k: list(v) for k, v in S04_DEFAULT_WINDOWS.items()}
    src = "default"
    unknown = []
    seasons = data.get("seasons")
    if isinstance(seasons, list) and seasons:
        win = {k: [] for k in S04_LAYERS}
        for s in seasons:
            if isinstance(s, dict) and isinstance(s.get("frames"), list) and len(s["frames"]) == 2:
                lays = season_layers(s.get("name", ""))
                if not lays:
                    unknown.append(str(s.get("name")))
                for layer in lays:
                    win[layer].append(tuple(s["frames"]))
        src = "seasons"
    hints = data.get("sound_hints", {}) if isinstance(data.get("sound_hints"), dict) else {}

    def rng2(v):
        return tuple(v) if isinstance(v, list) and len(v) == 2 and all(is_num(z) for z in v) else None

    for hk, layer in (("rain", "rain"), ("cicadas", "cicadas"), ("insects", "insects"), ("wind_snow", "winter")):
        if rng2(hints.get(hk)):
            win[layer] = [rng2(hints[hk])]
            src = "seasons + sound_hints"
    g = rng2(data.get("rain_on_glass")) or rng2(hints.get("rain_on_glass"))
    win["glass"] = [g] if g else list(win["rain"])
    xf = [tuple(x) for x in data.get("season_crossfades", []) if isinstance(x, list) and len(x) == 2]
    dips = []
    for nt in data.get("nights", []) if isinstance(data.get("nights"), list) else []:
        if isinstance(nt, dict) and isinstance(nt.get("dark"), list) and len(nt["dark"]) == 2:
            d0, d1 = nt["dark"]
            dips.append((nt.get("dusk", d0 - 3), d0, d1, nt.get("dawn", d1 + 2)))
    clock = {"accel": rng2(hints.get("clock_ticks_accelerate")), "slow": rng2(hints.get("ticks_slow_to_normal"))}
    return {"windows": win, "crossfades": xf, "dips": dips, "clock": clock, "fps": fps, "src": src}, unknown


# ----------------------------------------------------------------------------- sources
_cache = {}


def bundled(name):
    if name not in _cache:
        x = decode_cached(os.path.join(BUNDLED, name + ".mp3"))
        env = np.convolve(np.abs(x).mean(1), np.ones(480) / 480, "same")
        _cache[name] = (x, S.lufs_momentary_max(x), float(20 * np.log10(np.abs(x).max())), float(np.argmax(env) / SR))
    return _cache[name]


def library(stem):
    if stem not in _cache:
        x, sr = read_wav(os.path.join(SFX, stem + ".wav"))
        assert sr == SR
        x = x[:, 0] if x.shape[1] == 1 else x
        _cache[stem] = (x, S.lufs_momentary_max(x), float(20 * np.log10(np.abs(x).max())), float(LIB.get(stem, {}).get("hit_s", 0.0)))
    return _cache[stem]


def refine_hit(x, hit, before=0.010, after=0.015):
    """the transient peak (2 ms envelope) near a recipe's nominal hit time: the peak, not the nominal onset, goes on the
    frame. The window is short so that a later, louder part (a second wheel, a bounce) is never taken for the hit."""
    m = np.abs(x) if x.ndim == 1 else np.abs(x).max(1)
    e = np.convolve(m, np.ones(96) / 96, "same")
    i0, i1 = max(int((hit - before) * SR), 0), min(int((hit + after) * SR), len(e))
    return (i0 + int(np.argmax(e[i0:i1]))) / SR if i1 > i0 else hit


def source(src, seed, dur):
    """-> (signal, mmax_lufs, peak_db, hit_s, label)"""
    if src.startswith("@"):
        x, mm, pk, hit = bundled(src[1:])
        return x, mm, pk, hit, "bundled:" + src[1:]
    if src.startswith("gen:"):
        name = src[4:]
        x, hit = GEN[name](seed, dur)
        x = S.peak_norm(x, -3.0)
        hit = refine_hit(x, hit)
        if isinstance(dur, tuple):
            lab = f"synth:{name} (%.2f/%.2f/%.2f s)" % dur
        elif isinstance(dur, float):
            lab = f"synth:{name} ({dur:.2f} s)"
        else:
            lab = f"synth:{name}"
        return x, S.lufs_momentary_max(x), -3.0, float(hit), lab
    x, mm, pk, hit = library(src)
    return x, mm, pk, hit, src + ".wav"


# ----------------------------------------------------------------------------- rendering
def group_changes_next(sid):
    i = ORDER.index(sid)
    return i + 1 < len(ORDER) and CUT_GROUP[ORDER[i + 1]] != CUT_GROUP[sid]


def group_changes_prev(sid):
    i = ORDER.index(sid)
    return i > 0 and CUT_GROUP[ORDER[i - 1]] != CUT_GROUP[sid]


def render_places(places, bus):
    out = np.zeros((N + SR * 4, 2))
    rows = []
    for e in sorted(places, key=lambda z: z["t"]):
        x, mmax, pk, hit, label = source(e["src"], e["seed"], e["dur"])
        cap = PEAK_CAP.get(e["src"], -5.0)
        g_db = min(e["target"] - mmax, cap - pk) + e.get("trim_db", 0.0)     # trim_db: limiter-budget trim (main)
        y = x * 10 ** (g_db / 20)
        if y.ndim == 1:
            st = S.pan(y, e["pan"])
        else:
            th = (e["pan"] + 1) * np.pi / 4
            st = y * np.array([np.cos(th), np.sin(th)]) * np.sqrt(2)
        preset, wet = e.get("room_override") or ROOM.get(e["shot"], ("genkan", 0.2))
        if e["src"].startswith("@whoosh") or e["src"].startswith("school_chime"):
            wet = 0.0
        if wet > 0:
            ir = S.ir_preset(preset)
            st = S.tail_pad(st, len(ir) / SR)
            st = st + wet * np.stack([fftconvolve(st[:, c], ir[:, c])[:len(st)] for c in range(2)], axis=1)
        t0 = e["t"] - (hit if e["align"] in ("impact", "peak") else 0.0)
        a, b = SHOT[e["shot"]]
        n = len(st)
        tt = t0 + np.arange(n) / SR
        env = np.ones(n)
        trim = []
        if e["src"].startswith("@whoosh"):
            env *= np.clip((tt - a) / 0.25, 0, 1) * np.clip(1 - (tt - (b + 0.15)) / 0.7, 0, 1)
            trim.append(f"whoosh: in from the cut {a:.2f}, out by {b + 0.85:.2f}")
        elif not e.get("no_cut"):
            if group_changes_prev(e["shot"]) and t0 < a - 0.004:
                env *= np.clip((tt - (a - 0.004)) / 0.004, 0, 1)
                trim.append("pre-roll cut at the shot start")
            if e.get("tail_fade") is not None and tt[-1] > b:
                env *= np.clip(1 - (tt - b) / e["tail_fade"], 0, 1)
                trim.append(f"tail faded over {e['tail_fade']:.1f} s from the cut")
            elif group_changes_next(e["shot"]) and tt[-1] > b:
                env *= np.clip(1 - (tt - b) / 0.1, 0, 1)
                trim.append("tail faded at the cut (new place/time)")
        sig = st * env[:, None]
        S.place(out, sig, t0)
        mm = np.abs(sig).max(1)
        nb = len(mm) // 48
        rows.append({"t_cue": round(e["t"], 3), "t_start": round(t0, 3), "shot": e["shot"], "frame": round((e["t"] - a) * FPS, 2),
                     "key": e["key"], "file": label, "align": e["align"], "hit_s": round(hit, 3) if e["align"] in ("impact", "peak") else None,
                     "target": round(e["target"], 1), "gain_db": round(g_db, 1), "pan": round(e["pan"], 2), "room": f"{preset} {wet:.2f}",
                     "bus": bus, "origin": e["origin"], "trim": "; ".join(trim), "budget_trim_db": round(e.get("trim_db", 0.0), 2),
                     "_env": mm[:nb * 48].reshape(nb, 48).max(1).astype(np.float32), "_t0": t0, "_place": e})
    return out[:N], rows


def hot_moments(trace, budget, sep=0.25):
    """distinct moments (sep s apart) where the limiter needs more than budget dB."""
    out = []
    for i in np.argsort(trace):
        if trace[i] >= -budget:
            break
        t = i / 1000.0
        if all(abs(t - u) > sep for u, _ in out):
            out.append((t, float(trace[i])))
    return out


def budget_fix(hot, sfx_rows, music, beds, budget):
    """for each moment over the limiter budget: if the one-shots carry the peak, turn those one-shots down just enough;
    if the music carries it, dip the music there with a short smooth envelope (20 ms in, 40 ms held, 200 ms out).
    In-phase estimate with 0.1 dB to spare, at most 3 dB per pass; the caller re-masters and repeats.
    Returns (one-shot trims, music dips as duck() spans, log rows)."""
    trims, dips, log = [], [], []
    for t, gdb in hot:
        k = int(t * 1000)
        seg = slice(int(max(t - 0.01, 0) * SR), int((t + 0.01) * SR))
        m_pk, b_pk = float(np.abs(music[seg]).max()), float(np.abs(beds[seg]).max())
        contrib = []
        for r in sfx_rows:
            i = k - int(round(r["_t0"] * 1000))
            if 0 <= i < len(r["_env"]):
                contrib.append((float(r["_env"][max(i - 10, 0):i + 11].max()), r))
        e_pk = max([v for v, _ in contrib] or [0.0])
        x = -gdb - budget + 0.1
        want = (m_pk + b_pk + e_pk) * 10 ** (-x / 20)
        if e_pk >= m_pk:
            e_new = max(want - m_pk - b_pk, e_pk * 10 ** (-3 / 20))
            trim = float(20 * np.log10(e_new / e_pk))
            for v, r in contrib:
                if v >= e_pk * 10 ** (-6 / 20):
                    pl = r["_place"]
                    pl["trim_db"] = pl.get("trim_db", 0.0) + trim
                    trims.append(pl)
                    log.append({"t": round(t, 3), "gr_db": round(gdb, 2), "what": f"{pl['shot']} {pl['key']} ({pl['src']})", "db": round(trim, 2),
                                "how": "one-shot trimmed"})
        elif m_pk > 0:
            m_new = max(want - b_pk - e_pk, m_pk * 10 ** (-3 / 20))
            d = float(20 * np.log10(m_new / m_pk))
            dips.append((t - 0.03, t + 0.04, d, 0.02, 0.2))
            log.append({"t": round(t, 3), "gr_db": round(gdb, 2), "what": "music", "db": round(d, 2), "how": "music dipped (20 ms in, 200 ms out)"})
    return trims, dips, log


def clock_track(c):
    """the entryway clock, one track S03 -> S05b: 1 Hz tick/tock in S03 (phased on clock_reads, else on the head turn to
    the clock; forward during the clock_tick hint's range), S04 follows the picture (accelerate, then slow back to normal
    from f300), 1 Hz again in S05a/S05b, fading out 34.0-35.0 as the robot wakes. Anchors get a soft accent (+2.5 dB)."""
    s03 = c.ctrl.get("S03", {})
    ctrl_s04 = c.ctrl.get("S04", {}).get("s04")
    anchors = sorted(t for sid in ("S03", "S04", "S05a", "S05b") for t in c.ctrl.get(sid, {}).get("clock_anchors", []))
    a3, b3 = SHOT["S03"]
    a4, b4 = SHOT["S04"]
    look = s03.get("clock_look")
    a_s03 = [t for t in anchors if a3 <= t < b3]
    ph = a_s03[0] if a_s03 else s03.get("clock_phase", a3 + 6 / FPS)
    phase_src = "clock_reads" if a_s03 else ("head turn to the clock" if "clock_phase" in s03 else "default")
    t = ph - np.floor((ph - (a3 + 0.15)) / 1.0) * 1.0
    times = []
    while t < b3:
        lvl = (-33.0 if look[0] - 0.05 <= t <= look[1] + 0.05 else -36.5) if look else -33.0
        times.append([t, lvl])
        t += 1.0
    clk = ctrl_s04.get("clock", {}) if ctrl_s04 else {}
    acc, slow = clk.get("accel"), clk.get("slow")
    fps = ctrl_s04.get("fps", FPS) if ctrl_s04 else FPS
    imin = 0.1
    if acc:
        ta0, ta1 = a4 + acc[0] / fps, a4 + acc[1] / fps
        ts1 = a4 + slow[1] / fps if slow else ta1 + 1.0
        while t < ta1:
            u = float(np.clip((t - ta0) / (ta1 - ta0), 0, 1))
            times.append([t, -31.0 - 4.0 * u])
            t += 1.0 * imin ** (u ** 0.8)
        while t < ts1:
            v = float(np.clip((t - ta1) / max(ts1 - ta1, 0.1), 0, 1))
            times.append([t, -35.0 + 2.0 * v])
            t += imin * (1.0 / imin) ** v
        sched = (f"S04 from the cue: faster over f{acc[0]}-f{acc[1]} (1.0 s -> 0.1 s between ticks), "
                 f"slows back to 1 tick/s over f{slow[0] if slow else acc[1]}-f{slow[1] if slow else acc[1] + 30}")
    else:
        while t < a4 + 10.4:
            u = (t - a4) / 10.4
            times.append([t, -31.0 - 4.0 * u])
            t += 1.0 * (0.12 / 1.0) ** (u ** 0.8)
        while t < b4:
            times.append([t, -35.0])
            t += 0.12
        sched = "S04 default: 1.0 s -> 0.12 s between ticks"
    a5 = SHOT["S05a"][0]
    a_s05 = [x for x in anchors if a5 <= x < SHOT["S06a"][0]]
    t = max(t, a5)
    if a_s05:
        t = a_s05[0] - np.floor((a_s05[0] - t) / 1.0) * 1.0
    while t < SHOT["S06a"][0]:
        fade_db = 0.0 if t < 34.0 else 20 * np.log10(max(1e-3, 1 - (t - 34.0)))
        times.append([t, -37.0 + fade_db])
        t += 1.0
    accented = []
    for ta in anchors:
        k = int(np.argmin([abs(x[0] - ta) for x in times]))
        if abs(times[k][0] - ta) < 0.5:
            times[k][0] = ta
            times[k][1] += 2.5
            accented.append(round(ta, 3))
    places = []
    for k, (tk, lvl) in enumerate(times):
        sid = next(s for s, a, b in SHOTS if a <= tk < b)
        stem = f"clock_{'tick' if k % 2 == 0 else 'tock'}_{'abc'[(k // 2) % 3]}"
        places.append({"t": tk, "src": stem, "target": lvl, "align": "impact", "key": "clock track", "shot": sid, "origin": "clock track",
                       "dur": None, "pan": -0.25, "note": "", "seed": k, "room_override": ("genkan", 0.28), "no_cut": True})
    info = {"ticks": len(times), "s03_phase": f"{phase_src} ({ph:.3f} s)", "s03_forward": [round(x, 3) for x in look] if look else None,
            "schedule": sched, "accented": accented, "s05": "1 tick/s, fading out 34.0-35.0"}
    return places, info


def rail_places(c):
    a, b = SHOT["S07b"]
    ctrl = c.ctrl.get("S07b", {})
    if ctrl.get("rail_events"):
        hits = []
        for t, kind in ctrl["rail_events"]:
            if kind in ("front", "pair"):
                hits.append((t, "front"))
            if kind == "rear":
                hits.append((t, "rear"))
            if kind == "pair":
                hits.append((t + 0.16, "rear"))
        src = "S07b events"
    else:
        hits, src = ctrl.get("rail_parsed") or parse_rail({}, a, FPS)
    places = []
    for k, (t, kind) in enumerate(hits):
        places.append({"t": t, "src": f"gen:rail_{kind}", "target": -24.0 if kind == "front" else -26.5, "align": "impact",
                       "key": f"rail joint ({'front' if kind == 'front' else 'rear'} bogie)", "shot": "S07b", "origin": "S07b jolts",
                       "dur": None, "pan": 0.15 if kind == "front" else -0.1, "note": "", "seed": 4700 + k, "room_override": ("train", 0.2)})
    return places, {"source": src, "hits": [(round(t, 3), kind) for t, kind in hits]}


def s04_bed(ctrl):
    lay = {}
    missing = []
    for k in ("room",) + S04_LAYERS:
        fp = os.path.join(AMB, f"S04_{k}.wav")
        if os.path.exists(fp):
            lay[k] = read_wav(fp)[0]
        else:
            missing.append(k)
    n = len(lay["room"])
    a4 = SHOT["S04"][0]
    fps = ctrl["fps"] if ctrl else FPS
    t = 15.0 + np.arange(n) / SR
    f = (t - a4) * fps                      # S04-local frame position
    out = lay["room"] * 10 ** (-4.0 / 20)
    wins = ctrl["windows"] if ctrl else S04_DEFAULT_WINDOWS
    xfs = ctrl["crossfades"] if ctrl else []

    def edge_ramp(edge, rising):
        for x0, x1 in xfs:
            if x0 - 1 <= edge <= x1 + 1:
                lo, hi = x0, x1
                break
        else:
            lo, hi = edge - 5, edge + 5
        u = np.clip((f - lo) / max(hi - lo, 1), 0, 1)
        return u if rising else 1 - u

    rows = []
    for name in S04_LAYERS:
        if name in missing:
            rows.append({"layer": name, "windows_frames": [list(w) for w in wins.get(name, [])], "level_db": S04_LAYER_DB[name],
                         "note": "file missing - not laid"})
            continue
        g = np.zeros(n)
        for w0, w1 in wins.get(name, []):
            gi = (edge_ramp(w0, True) if w0 > 0 else np.ones(n)) * (edge_ramp(w1, False) if w1 < 330 else np.ones(n))
            g = np.maximum(g, gi)
        g = np.sin(np.pi / 2 * g)
        if name in ("birds", "cicadas") and ctrl:
            for dusk, d0, d1, dawn in ctrl["dips"]:
                down = np.clip((f - dusk) / max(d0 - dusk, 1), 0, 1) * np.clip((dawn - f) / max(dawn - d1, 1), 0, 1)
                g = g * (1 - (1 - 10 ** (-5 / 20)) * down)
        out = out + lay[name] * (g * 10 ** (S04_LAYER_DB[name] / 20))[:, None]
        rows.append({"layer": name, "windows_frames": [list(w) for w in wins.get(name, [])], "level_db": S04_LAYER_DB[name],
                     "note": "dips 5 dB in the dark of each night" if name in ("birds", "cicadas") and ctrl and ctrl["dips"] else ""})
    return out * 10 ** ((-23.0 - S.lufs_integrated(out)) / 20), rows


def render_beds(c):
    out = np.zeros((N + 2 * SR, 2))
    rows = []
    prev_loc = None
    ctrl = c.ctrl
    s04_rows = []
    for idx, (sid, a, b) in enumerate(SHOTS):
        loc = LOCATION[sid]
        if sid == "S04":
            x, s04_rows = s04_bed(ctrl.get("S04", {}).get("s04"))
        else:
            x = read_wav(os.path.join(AMB, f"{sid}.wav"))[0]
        x = x * 10 ** ((BED_LUFS[loc] + 23.0) / 20)
        t0 = a - 1.0
        n = len(x)
        tt = t0 + np.arange(n) / SR
        env = np.ones(n)
        same_prev = prev_loc == loc
        nxt = SHOTS[idx + 1] if idx + 1 < len(SHOTS) else None
        same_next = nxt is not None and LOCATION[nxt[0]] == loc
        if same_prev:
            env[tt < a] = 0.0
        else:
            env *= np.sin(np.pi / 2 * np.clip((tt - (a - 0.5)) / 1.0, 0, 1))
        if nxt is not None:
            if same_next:
                env[tt >= b] = 0.0
            else:
                env *= np.cos(np.pi / 2 * np.clip((tt - (b - 0.5)) / 1.0, 0, 1))
        else:
            env *= np.cos(np.pi / 2 * np.clip((tt - (LEN - 1.0)) / 1.0, 0, 1))
        note = ""
        if sid == "S06c":
            t_open = ctrl.get("S06c", {}).get("door_open_t", a + 0.05)
            env *= 0.15 + 0.85 * np.sin(np.pi / 2 * np.clip((tt - t_open) / 0.35, 0, 1))
            note = f"outside floods in from {t_open:.3f} s (door_slide_start)"
        if sid == "S07b":
            note = "smooth rumble (no joints in the bed); clacks laid on the picture's jolts"
        if sid == "S04":
            note = "season layers composed from the cue (S04 layer table)"
        S.place(out, x * env[:, None], t0)
        rows.append({"shot": sid, "location": loc, "file": "S04 layers" if sid == "S04" else f"amb/{sid}.wav", "lufs_i": BED_LUFS[loc],
                     "in": "cut (same place)" if same_prev else "1.0 s equal-power",
                     "out": ("cut (same place)" if same_next else "1.0 s equal-power") if nxt else "1.0 s fade to 80.0", "note": note})
        prev_loc = loc
        for lp in ctrl.get(sid, {}).get("extra_layers", []):
            fp = os.path.join(SFX, lp + ".wav")
            if not os.path.exists(fp):
                c.flag(sid, f"events: {lp}", "", "loop file missing")
                continue
            y = read_wav(fp)[0][:int((b - a + 1.0) * SR)] * 10 ** ((-37.0 + 23.0) / 20)
            r = int(0.5 * SR)
            y[:r] *= np.linspace(0, 1, r)[:, None]
            y[-r:] *= np.linspace(1, 0, r)[:, None]
            S.place(out, y, a)
            rows.append({"shot": sid, "location": "extra layer", "file": f"sfx/{lp}.wav", "lufs_i": -37.0, "in": "0.5 s", "out": "0.5 s",
                         "note": "named in the events, not in the location bed"})
    # S08b: the night outside comes in while the door slides open
    ds = ctrl.get("S08b", {}).get("door_span", (SHOT["S08b"][0] + 2.4, SHOT["S08b"][0] + 2.9))
    x = read_wav(os.path.join(AMB, "night_outside.wav"))[0] * 10 ** ((-35.0 + 23.0) / 20)
    t0 = 62.5
    tt = t0 + np.arange(len(x)) / SR
    env = np.clip((tt - ds[0]) / max(ds[1] - ds[0], 0.1), 0, 1) * np.clip((69.5 - tt) / 1.5, 0, 1)
    S.place(out, x * env[:, None], t0)
    rows.append({"shot": "S08b", "location": "night_outside", "file": "amb/night_outside.wav", "lufs_i": -35.0,
                 "in": f"rises with the door slide {ds[0]:.3f}-{ds[1]:.3f} s", "out": "68.0-69.5", "note": "the open door"})
    return out[:N], rows, s04_rows


# ----------------------------------------------------------------------------- music
def music_stem(which):
    path = os.path.join(A, "music_edit.wav" if which == "primary" else "music_edit_alt.wav")
    x, sr = read_wav(path)
    assert sr == SR and len(x) == N, (sr, len(x))
    return x, path


def duck(n, spans):
    g = np.ones(n)
    t = np.arange(n) / SR
    for a, b, db_, att, rel in spans:
        d = 10 ** (db_ / 20)
        e = np.clip((t - a) / att, 0, 1) * np.clip(1 - (t - b) / rel, 0, 1)
        e = 0.5 - 0.5 * np.cos(np.pi * e)
        g *= 1 - (1 - d) * e
    return g


# ----------------------------------------------------------------------------- mastering
def true_peak_env(x):
    up = resample_poly(x, 4, 1, axis=0)
    p = np.abs(up).max(1)
    p = p[:len(x) * 4].reshape(-1, 4).max(1)
    return np.maximum(p, np.abs(x).max(1))


def limiter(x, ceil_dbtp, la_ms=3.0, hold_ms=8.0, rel_ms=120.0):
    c = 10 ** (ceil_dbtp / 20)
    p = true_peak_env(x)
    B = 48
    nb = len(p) // B + 1
    pb = np.pad(p, (0, nb * B - len(p))).reshape(nb, B).max(1)
    req = np.minimum(1.0, c / np.maximum(pb, 1e-12))
    la, hold = int(la_ms / 1.0), int(hold_ms / 1.0)
    g = minimum_filter1d(req, size=la + hold + 1, origin=(hold - la) // 2, mode="nearest")
    g = np.minimum(g, minimum_filter1d(req, size=2 * la + 1, mode="nearest"))
    a = np.exp(-1.0 / rel_ms)
    y = g.copy()
    for i in range(1, nb):     # 1 ms blocks: attack is the min-filter look-ahead, release is exponential
        y[i] = min(g[i], 1.0 - (1.0 - y[i - 1]) * a)
    centres = (np.arange(nb) + 0.5) * B
    gs = np.interp(np.arange(len(x)), centres, y)
    return x * gs[:, None], float(20 * np.log10(y.min())), 20 * np.log10(y)     # + gain reduction per 1 ms block (dB)


def master(mix):
    gain = TARGET_LUFS - S.lufs_integrated(mix)
    lim_gr, trace = 0.0, None
    for _ in range(5):
        y = mix * 10 ** (gain / 20)
        y, lim_gr, trace = limiter(y, CEIL_DBTP)
        L = S.lufs_integrated(y)
        if abs(L - TARGET_LUFS) <= 0.03:
            break
        gain += TARGET_LUFS - L
    return y, gain, lim_gr, trace


LIMITER_BUDGET_DB = 2.0     # the master limiter should never need more than this anywhere in the film


def limiter_top(trace, stems, n=5, sep=0.25):
    """the n deepest gain-reduction moments (at least sep s apart) and which stem peaks there."""
    picked = []
    for i in np.argsort(trace):
        if trace[i] > -0.05:
            break
        t = i / 1000.0
        if all(abs(t - u["t"]) > sep for u in picked):
            seg = slice(int(max(t - 0.01, 0) * SR), int((t + 0.01) * SR))
            pk = {k: float(20 * np.log10(np.abs(v[seg]).max() + 1e-12)) for k, v in stems.items()}
            picked.append({"t": round(t, 3), "gr_db": round(float(trace[i]), 2), "shot": next(s for s, a, b in SHOTS if a <= t < b or s == "S09"),
                           "dominant": max(pk, key=pk.get), "peaks_dbfs": {k: round(v, 1) for k, v in pk.items()}})
        if len(picked) == n:
            break
    return picked


# ----------------------------------------------------------------------------- report
def tc(t):
    f = int(round(t * FPS))
    return f"{f // (FPS * 60):02d}:{(f // FPS) % 60:02d}:{f % FPS:02d}"


def spectrogram_png(x, path, meas):
    from PIL import Image, ImageDraw, ImageFont
    m = x.mean(1)
    f, t, Z = stft(m, SR, nperseg=4096, noverlap=4096 - 1200)
    Sdb = 20 * np.log10(np.abs(Z) + 1e-9)
    Sdb -= Sdb.max()
    H, W = 520, 1800
    fr = np.geomspace(30, 20000, H)
    rows = np.searchsorted(f, fr).clip(0, len(f) - 1)
    img = np.clip((Sdb[rows][::-1] + 90) / 90, 0, 1)
    cols = np.linspace(0, len(t) - 1, W).astype(int)
    img = img[:, cols]
    rgb = np.stack([255 * img ** 0.8, 255 * img ** 1.6, 255 * (0.25 + 0.75 * img) * (1 - img) + 255 * img ** 3], -1).astype(np.uint8)
    top, bot = 60, 90
    im = Image.new("RGB", (W + 60, H + top + bot), "white")
    im.paste(Image.fromarray(rgb), (50, top))
    dr = ImageDraw.Draw(im)
    font = ImageFont.truetype("/System/Library/Fonts/Supplemental/Arial.ttf", 13)
    X = lambda s: 50 + W * s / LEN
    for i, (sid, a, b) in enumerate(SHOTS):
        dr.line([(X(a), top - 8), (X(a), top + H)], fill=(255, 255, 255), width=1)
        dr.text((X(a) + 2, top - 22 - 12 * (i % 2)), sid, fill=(30, 30, 120), font=font)
    for hz in (50, 100, 300, 1000, 3000, 10000):
        yy = top + int((1 - np.log(hz / 30) / np.log(20000 / 30)) * H)
        dr.text((4, yy - 7), f"{hz if hz < 1000 else str(hz // 1000) + 'k'}", fill=(0, 0, 0), font=font)
    st = S.lufs_short_series(x, 0.1)
    ys = lambda v: top + H + bot - 8 - (bot - 24) * (np.clip(v, -40, -8) + 40) / 32
    pts = [(X(1.5 + i * 0.1), ys(v)) for i, v in enumerate(st)]
    dr.line(pts, fill=(200, 40, 40), width=2)
    for v in (-16, -24, -32):
        dr.line([(50, ys(v)), (50 + W, ys(v))], fill=(220, 220, 220))
        dr.text((4, ys(v) - 7), f"{v}", fill=(160, 40, 40), font=font)
    dr.text((50, 4), f"mix.wav  I {meas['integrated_lufs']} LUFS  TP {meas['true_peak_dbtp']} dBTP  LRA {meas['lra_lu']} LU   "
            f"(spectrogram 30 Hz-20 kHz log, 90 dB range; red = short-term loudness 3 s, LUFS)", fill=(0, 0, 0), font=font)
    im.save(path)


def overview_png(y, stems, trace, path, meas, music_plan, title):
    """for a visual check without listening: waveform, short-term loudness (mix and stems), limiter gain reduction;
    vertical lines at every shot cut, the music joints (crossfade bands), the sync anchors and the music's tamed hits."""
    from PIL import Image, ImageDraw, ImageFont
    W, L, R = 2400, 70, 2370
    lanes = {"wave": (120, 400), "loud": (450, 870), "gr": (920, 1060)}
    H = 1120
    im = Image.new("RGB", (W, H), "white")
    dr = ImageDraw.Draw(im)
    font = ImageFont.truetype("/System/Library/Fonts/Supplemental/Arial.ttf", 15)
    small = ImageFont.truetype("/System/Library/Fonts/Supplemental/Arial.ttf", 13)
    X = lambda sec: L + (R - L) * sec / LEN
    # markers first (behind the curves)
    for j in music_plan.get("joints", []):
        a, b = X(j["centre"] - j["xfade"] / 2), X(j["centre"] + j["xfade"] / 2)
        for top, bot in lanes.values():
            dr.rectangle([a, top, b, bot], fill=(255, 232, 205))
        dr.line([(X(j["centre"]), lanes["wave"][0]), (X(j["centre"]), H - 40)], fill=(220, 120, 20), width=2)
        dr.text((X(j["centre"]) + 4, lanes["wave"][0] + 4), f"music joint {j['centre']:.2f} s ({j['xfade']} s xfade)", fill=(190, 90, 0), font=small)
    for i, (sid, a, b) in enumerate(SHOTS):
        dr.line([(X(a), 70), (X(a), H - 40)], fill=(150, 160, 205), width=1)
        dr.text((X(a) + 3, 72 + 16 * (i % 2)), f"{sid} {a:g}", fill=(40, 50, 140), font=font)
    for nm, t in music_plan.get("anchors", []):
        dr.line([(X(t), lanes["loud"][0]), (X(t), lanes["loud"][1])], fill=(215, 40, 40), width=2)
    an = music_plan.get("anchors", [])
    for k, (nm, t) in enumerate(an):
        dr.text((X(t) + 3, lanes["loud"][0] + 4 + 15 * k), f"{t:.2f} {nm.split(' ')[0]} {nm.split(' ')[1] if len(nm.split(' ')) > 1 else ''}",
                fill=(200, 30, 30), font=small)
    for ev in music_plan.get("peak_taming", {}).get("events", []):
        dr.line([(X(ev["film_s"]), lanes["wave"][0] + 22), (X(ev["film_s"]), lanes["wave"][1])], fill=(140, 40, 160), width=1)
        dr.text((X(ev["film_s"]) + 3, lanes["wave"][0] + 22), f"music hit {ev['gain_db']:+.1f} dB", fill=(140, 40, 160), font=small)
    # lane 1: waveform (peak envelope of the final mix, linear), ceiling at -2 dBTP
    top, bot = lanes["wave"]
    mid, half = (top + bot) / 2, (bot - top) / 2 - 4
    m = np.abs(y).max(1)
    cols = R - L
    edges = np.linspace(0, len(m), cols + 1).astype(int)
    pk = np.array([m[edges[i]:edges[i + 1]].max() for i in range(cols)])
    rms = np.array([np.sqrt(np.mean(y[edges[i]:edges[i + 1]] ** 2)) for i in range(cols)])
    for i in range(cols):
        dr.line([(L + i, mid - half * pk[i]), (L + i, mid + half * pk[i])], fill=(150, 150, 150))
        dr.line([(L + i, mid - half * rms[i]), (L + i, mid + half * rms[i])], fill=(70, 70, 70))
    c = 10 ** (CEIL_DBTP / 20)
    for yy in (mid - half * c, mid + half * c):
        dr.line([(L, yy), (R, yy)], fill=(215, 40, 40))
    dr.text((8, top), "wave", fill=(0, 0, 0), font=font)
    dr.text((8, mid - half * c - 8), "-2 dB", fill=(200, 30, 30), font=small)
    # lane 2: short-term loudness (3 s, centred) of the mix and of each stem; momentary (0.4 s) of the mix, faint
    top, bot = lanes["loud"]
    lo, hi = -50.0, -8.0
    Y = lambda v: bot - (bot - top) * (min(max(v, lo), hi) - lo) / (hi - lo)
    for v in range(-50, -7, 6):
        dr.line([(L, Y(v)), (R, Y(v))], fill=(232, 232, 232))
        dr.text((8, Y(v) - 8), f"{v}", fill=(90, 90, 90), font=small)
    dr.line([(L, Y(TARGET_LUFS)), (R, Y(TARGET_LUFS))], fill=(120, 190, 120), width=1)
    mom = -0.691 + 10 * np.log10(S._block_power(y, 0.4, 0.1) + 1e-20)
    dr.line([(X(0.2 + 0.1 * i), Y(v)) for i, v in enumerate(mom)], fill=(205, 205, 205), width=1)
    colours = {"music": (40, 110, 210), "amb": (40, 160, 70), "sfx": (230, 120, 20)}
    for k, v in stems.items():
        st = S.lufs_short_series(v, 0.1)
        dr.line([(X(1.5 + 0.1 * i), Y(z)) for i, z in enumerate(st)], fill=colours[k], width=1)
    st = S.lufs_short_series(y, 0.1)
    dr.line([(X(1.5 + 0.1 * i), Y(z)) for i, z in enumerate(st)], fill=(0, 0, 0), width=3)
    dr.text((8, top - 20), "LUFS", fill=(0, 0, 0), font=font)
    dr.text((L + 4, bot + 6), "short-term loudness 3 s: black = mix, blue = music, green = ambience, orange = SFX; grey = momentary 0.4 s; "
            "green line = -16 target; red = sync anchors", fill=(0, 0, 0), font=small)
    # lane 3: limiter gain reduction
    top, bot = lanes["gr"]
    G = lambda v: top + (bot - top) * min(-v, 5.0) / 5.0
    for v in (0, -1, -2, -3, -4, -5):
        dr.line([(L, G(v)), (R, G(v))], fill=(232, 232, 232) if v != -LIMITER_BUDGET_DB else (215, 40, 40),
                width=1 if v != -LIMITER_BUDGET_DB else 2)
        dr.text((8, G(v) - 8), f"{v} dB", fill=(90, 90, 90) if v != -LIMITER_BUDGET_DB else (200, 30, 30), font=small)
    tg = np.minimum.reduceat(trace, np.linspace(0, len(trace) - 1, cols + 1).astype(int)[:-1])
    for i, v in enumerate(tg):
        if v < -0.01:
            dr.line([(L + i, G(0)), (L + i, G(v))], fill=(170, 40, 40))
    dr.text((L + 4, bot + 6), f"master limiter gain reduction (budget {LIMITER_BUDGET_DB:.0f} dB, red line); deepest {trace.min():.2f} dB",
            fill=(0, 0, 0), font=small)
    for s_ in range(0, 81, 5):
        dr.text((X(s_) - 8, H - 34), f"{s_} s", fill=(60, 60, 60), font=small)
    dr.text((L, 10), f"{title}   I {meas['integrated_lufs']} LUFS   TP {meas['true_peak_dbtp']} dBTP   LRA {meas['lra_lu']} LU   "
            f"(80.000 s; blue lines = shot cuts, orange = music joints)", fill=(0, 0, 0), font=font)
    dr.text((L, 34), "made by tools/mix_audio.py from the final mix and its pre-limiter stems; nothing here listens", fill=(90, 90, 90), font=small)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    im.save(path)


def md(s):
    return str(s).replace("|", "\\|")


def write_cue_sheet(rep, c, sfx_rows, bed_rows, s04_rows, args, suf=""):
    L = ["# キューシート（`tools/mix_audio.py` が自動で書く。手で直さない）", "",
         f"- 曲: `{rep['music']}`（{'主案 322 のみ' if args.music == 'primary' else '予備案 322→587'}）。80.000 s、{rep['frames']} サンプル（48 kHz）",
         f"- 測定（ffmpeg ebur128）: 統合 **{rep['integrated_lufs']} LUFS**、真のピーク **{rep['true_peak_dbtp']} dBTP**、LRA {rep['lra_lu']} LU、サンプルピーク {rep['sample_peak_dbfs']} dBFS",
         f"- マスターのゲイン {rep['master_gain_db']:+.2f} dB、リミッターの最大の下げ幅 {rep['limiter_max_gr_db']:.2f} dB（上限 −2.0 dBTP、4 倍オーバーサンプリングで検出）",
         f"- 各ステムの統合ラウドネス（最終の尺度）: 曲 {rep['stems_lufs_i']['music']} / 環境音 {rep['stems_lufs_i']['amb']} / 効果音 {rep['stems_lufs_i']['sfx']} LUFS",
         f"- 使ったキューファイル: {', '.join(rep['cue_files_used']) if rep['cue_files_used'] else 'なし（全部 既定の時刻）'}",
         f"- 使わなかったファイル: {', '.join(rep['cue_files_ignored']) if rep['cue_files_ignored'] else 'なし'}（ショット名ちょうどのファイルだけ読む。組み立ては `renders/<ID>.mp4` を使う）",
         f"- キューファイルがまだ無いショット（既定の時刻）: {', '.join(rep['shots_without_cues']) or 'なし'}",
         "- 曲を下げた所（効果音を前に出す）: " + ("、".join(f"{a:.2f}–{b:.2f} s を {d:.1f} dB" for a, b, d, _, _ in rep["ducks"]) or "なし"),
         "- 「目標」は効果音 1 つの最大の瞬間ラウドネス（BS.1770、400 ms）を、マスターのゲインをかける前の尺度で書いた値。",
         "- 「合わせ方」: impact = 音の山（hit、ファイルの頭からの秒）をその時刻に置く（その分だけ早く鳴り始める）／ start = ファイルの頭をその時刻に置く／ peak = 全体の山をその時刻に置く。",
         "- 「フレーム」はショットの頭からのフレーム（30 fps、0 始まり）。", ""]
    L += ["## UNMAPPED CUES（対応する音が決まらず無音にしたキー）", ""]
    L += [f"- {u['shot']} `{md(u['key'])}` = `{md(u['value'])}` … {u['reason']}" for u in c.unmapped] or ["- なし（全部のキーに音・無音・ベッド・メタデータのどれかを割り当てた）"]
    L += ["", "## 名前から一番近い音を当てたキー（確かめてほしい）", ""]
    L += [f"- {g['shot']} `{md(g['key'])}` = `{md(g['value'])}` → {g['sound']}" for g in c.guessed] or ["- なし"]
    if c.warnings:
        L += ["", "## 注意", ""] + [f"- {w}" for w in c.warnings]
    L += ["", "## キーの対応表（キューファイルのキー → どうしたか）", "", "| ショット | キー | 値 | 対応 | 置いた数 |", "|---|---|---|---|---|"]
    for r in c.rows:
        L.append(f"| {r['shot']} | `{md(r['key'])}` | `{md(r['value'])}` | {md(r['mapping'])} | {r['placed']} |")
    L += ["", "## 効果音（時刻順。時計とレールの継ぎ目は環境音のバス）", "",
          "| 時刻 (s) | TC (30fps) | ショット | フレーム | キー | ファイル | 合わせ方 | hit (s) | 鳴り始め (s) | 目標 (LUFS-M) | ゲイン (dB) | パン | 残響 | バス | 出どころ | 切り方 |",
          "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in sorted(sfx_rows, key=lambda z: z["t_cue"]):
        fr = f"f{r['frame']:g}"
        L.append(f"| {r['t_cue']:.3f} | {tc(r['t_cue'])} | {r['shot']} | {fr} | {md(r['key'])} | `{md(r['file'])}` | {r['align']} | "
                 f"{'' if r['hit_s'] is None else format(r['hit_s'], '.3f')} | {r['t_start']:.3f} | {r['target']:.1f} | {r['gain_db']:+.1f} | "
                 f"{r['pan']:+.2f} | {r['room']} | {r['bus']} | {r['origin']} | {md(r['trim'])} |")
    L += ["", f"## マスターのリミッターが一番働いた所（上位 5。目安は {rep['limiter_budget_db']:.0f} dB 以内）", "",
          "| 時刻 (s) | ショット | 下げ幅 (dB) | 一番大きいステム | 曲 / 環境音 / 効果音のピーク (dBFS) |", "|---|---|---|---|---|"]
    for u in rep["limiter_top5"]:
        pk = u["peaks_dbfs"]
        L.append(f"| {u['t']:.3f} | {u['shot']} | {u['gr_db']:+.2f} | {u['dominant']} | {pk['music']:+.1f} / {pk['amb']:+.1f} / {pk['sfx']:+.1f} |")
    if rep.get("limiter_budget_trims"):
        L += ["", "- リミッターを目安の中に収めるために直した所（自動）: " + "、".join(f"{u['t']:.3f} s で {u['what']} を {u['db']:+.2f} dB（{u['how']}）"
                                                        for u in rep["limiter_budget_trims"])]
    mt = rep.get("music_peak_taming") or {}
    if mt.get("events"):
        L += ["", f"- 曲の大きすぎる打音を下げた所（`audio/scripts/music_edit.py`、曲の統合 {mt['edit_integrated_lufs']} LUFS ＋ {mt['plr_max_db']} dB を超えた山）: "
              + "、".join(f"{e['film_s']:.3f} s を {e['gain_db']:+.2f} dB" for e in mt["events"])]
    L += [f"- 全体の絵（波形・ラウドネス・リミッター・カットと曲のつなぎの線）: `{rep['overview_png']}`"]
    ck = rep["clock"]
    L += ["", "## 置き時計（S03〜S05b を通した 1 本の音）", "",
          f"- 刻み {ck['ticks']} 回。S03 は 1 秒に 1 回、位相は {ck['s03_phase']}"
          + (f"、{ck['s03_forward'][0]:.2f}–{ck['s03_forward'][1]:.2f} s（時計を見ている間）は 3.5 dB 前に出す" if ck["s03_forward"] else ""),
          f"- {ck['schedule']}", f"- S05a・S05b: {ck['s05']}",
          f"- 強めた刻み（キューの時刻ちょうど）: {', '.join(f'{x:.3f} s' for x in ck['accented']) or 'なし'}"]
    rl = rep["rail"]
    L += ["", "## 電車のレールの継ぎ目（S07b）", "", f"- 決め方: {rl['source']}",
          "- " + "、".join(f"{t:.3f} s（{'前の台車' if k == 'front' else '後ろの台車'}、f{(t - SHOT['S07b'][0]) * FPS:.1f}）" for t, k in rl["hits"])]
    L += ["", "## S04 の層（絵の季節に合わせて開け閉めする）", "", f"- 決め方: {rep['s04_source']}", "",
          "| 層 | 開く範囲（S04 のフレーム） | 相対レベル (dB) | メモ |", "|---|---|---|---|"]
    for r in s04_rows:
        L.append(f"| {r['layer']} | {', '.join(f'f{int(w[0])}–f{int(w[1])}' for w in r['windows_frames']) or '閉じたまま'} | {r['level_db']:+.1f} | {r['note']} |")
    L += ["", "## 環境音ベッド", "", "| ショット | 場所 | ファイル | 統合 (LUFS、マスター前) | 入り | 抜け | メモ |", "|---|---|---|---|---|---|---|"]
    for r in bed_rows:
        L.append(f"| {r['shot']} | {r['location']} | `{r['file']}` | {r['lufs_i']:.1f} | {r['in']} | {r['out']} | {r.get('note', '')} |")
    L += ["", "## 曲のつなぎ（`audio/scripts/music_edit.py`）", ""]
    try:
        with open(os.path.join(A, "analysis", "music_edit_report.json")) as f:
            mr = json.load(f)["primary" if args.music == "primary" else "fallback"]
        for j in mr["joints"]:
            L.append(f"- つなぎ {j['centre']:.3f} s（{j['xfade']} s の等パワー・クロスフェード、B 側 {j['b_ramp_db']} dB から {j['b_ramp_s']} s で戻す）")
        for nm, t in mr["anchors"]:
            L.append(f"- 合わせ: {nm} → film {t:.3f} s")
    except (OSError, KeyError):
        pass
    with open(os.path.join(A, f"cue_sheet{suf}.md"), "w") as f:
        f.write("\n".join(L) + "\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--music", choices=["primary", "alt"], default="primary")
    ap.add_argument("--defaults-only", action="store_true")
    ap.add_argument("--no-crow", action="store_true")
    args = ap.parse_args()

    cues, ignored = read_cues(args.defaults_only)
    c = Cues(args.no_crow)
    no_cues = []
    for sid in ORDER:
        if sid in cues:
            has_ev, fams = c.interpret(sid, cues[sid])
            if not has_ev:
                c.defaults(sid, "design", fams)
        else:
            no_cues.append(sid)
            c.row(sid, "(no cue file)", "", "planned defaults until the picture's cue file lands")
            c.defaults(sid, "all")
    clock_pl, clock_info = clock_track(c)
    rail_pl, rail_info = rail_places(c)

    music, mpath = music_stem(args.music)
    MUSIC_LUFS = -17.0
    music = music * 10 ** ((MUSIC_LUFS - S.lufs_integrated(music)) / 20)
    # hero punch-through: short, shallow dips of the music after the door impact and under the intercom
    door_t = next((p["t"] for p in c.places if p["src"] in ("gen:door_fast", "door_slide_slam", "door_slide_fast")), None)
    ic_t = next((p["t"] for p in c.places if p["src"] == "intercom_pinpon"), None)
    ducks = ([(door_t + 0.03, door_t + 0.4, -2.5, 0.03, 0.4)] if door_t else []) + ([(ic_t - 0.05, ic_t + 1.2, -4.0, 0.08, 0.6)] if ic_t else [])
    music = music * duck(N, ducks)[:, None]
    bed_ev, bed_ev_rows = render_places(clock_pl + rail_pl, "amb")
    beds, bed_rows, s04_rows = render_beds(c)
    beds = beds + bed_ev
    trims, dips = [], []           # keep the master limiter inside LIMITER_BUDGET_DB (see budget_fix)
    music_base, sfx = music, None
    for attempt in range(6):
        music = music_base * duck(N, dips)[:, None] if dips else music_base
        if sfx is None or new_trims:
            sfx, sfx_rows = render_places(c.places, "sfx")
        mix = music + beds + sfx
        y, gain, gr, trace = master(mix)
        hot = hot_moments(trace, LIMITER_BUDGET_DB)
        if not hot or attempt == 5:
            break
        new_trims, new_dips, log = budget_fix(hot, sfx_rows, music * 10 ** (gain / 20), beds * 10 ** (gain / 20), LIMITER_BUDGET_DB)
        if not new_trims and not new_dips:
            break
        dips += new_dips
        trims += log
    y[-1] = 0.0
    suf = "" if args.music == "primary" else "_alt"
    out = os.path.join(A, f"mix{suf}.wav")
    write_wav(out, y)
    os.makedirs(os.path.join(A, f"stems{suf}"), exist_ok=True)
    g = 10 ** (gain / 20)
    from scipy.io import wavfile
    for name, s in (("music", music), ("amb", beds), ("sfx", sfx)):   # 32-bit float, pre-limiter, master gain applied
        wavfile.write(os.path.join(A, f"stems{suf}", f"{name}.wav"), SR, (s * g).astype(np.float32))
    meas = ebur128(out)
    s04c = c.ctrl.get("S04", {}).get("s04")
    stems_g = {"music": music * g, "amb": beds * g, "sfx": sfx * g}
    top5 = limiter_top(trace, stems_g)
    try:
        with open(os.path.join(A, "analysis", "music_edit_report.json")) as f:
            music_plan = json.load(f)["primary" if args.music == "primary" else "fallback"]
    except (OSError, KeyError, json.JSONDecodeError):
        music_plan = {}
    overview = os.path.join(P, "review", "audio_overview.png") if args.music == "primary" else os.path.join(A, "analysis", "mix_alt_overview.png")
    rep = {"file": out, "music": os.path.relpath(mpath, P), "frames": len(y), "seconds": len(y) / SR,
           "integrated_lufs": meas["integrated_lufs"], "lra_lu": meas["lra_lu"], "true_peak_dbtp": meas["true_peak_dbtp"],
           "sample_peak_dbfs": round(float(20 * np.log10(np.abs(y).max())), 2), "master_gain_db": round(gain, 2),
           "limiter_max_gr_db": round(gr, 2),
           "stems_lufs_i": {"music": round(S.lufs_integrated(music * g), 1), "amb": round(S.lufs_integrated(beds * g), 1),
                            "sfx": round(S.lufs_integrated(sfx * g), 1)},
           "cue_files_used": sorted(cues.keys(), key=ORDER.index), "cue_files_ignored": ignored, "shots_without_cues": no_cues,
           "cue_files_read": CUE_FILES_READ,
           "unmapped_cues": c.unmapped, "heuristic_cues": c.guessed, "warnings": c.warnings, "ducks": ducks,
           "limiter_budget_db": LIMITER_BUDGET_DB, "limiter_top5": top5, "limiter_budget_trims": trims,
           "overview_png": os.path.relpath(overview, P),
           "music_peak_taming": music_plan.get("peak_taming"),
           "clock": clock_info, "rail": rail_info, "s04_source": s04c["src"] if s04c else "default (no S04 cue file)",
           "s04_layers": s04_rows, "mapping": c.rows, "beds": bed_rows,
           "events": [{k: v for k, v in r.items() if not k.startswith("_")} for r in sorted(sfx_rows + bed_ev_rows, key=lambda z: z["t_cue"])]}
    os.makedirs(os.path.join(A, "analysis"), exist_ok=True)
    with open(os.path.join(A, "analysis", f"mix{suf}_report.json"), "w") as f:
        json.dump(rep, f, indent=1, ensure_ascii=False)
    spectrogram_png(y, os.path.join(A, "analysis", f"mix{suf}_spectrogram.png"), meas)
    overview_png(y, stems_g, trace, overview, meas, music_plan, f"mix{suf}.wav ({'primary 322' if args.music == 'primary' else 'fallback 322 -> 587'})")
    write_cue_sheet(rep, c, sfx_rows + bed_ev_rows, bed_rows, s04_rows, args, suf)
    summary = {k: rep[k] for k in ("integrated_lufs", "true_peak_dbtp", "lra_lu", "sample_peak_dbfs", "master_gain_db", "limiter_max_gr_db",
                                   "stems_lufs_i", "cue_files_used", "seconds")}
    summary["unmapped_cues"] = len(c.unmapped)
    print(json.dumps(summary, ensure_ascii=False))
    notes = []
    if c.unmapped:
        notes.append(f"UNMAPPED CUES ({len(c.unmapped)}): " + " | ".join(f"{u['shot']} {u['key']}={u['value']} ({u['reason']})" for u in c.unmapped))
    else:
        notes.append("UNMAPPED CUES: none")
    if c.guessed:
        notes.append("closest-sound guesses, please check: " + " | ".join(f"{g_['shot']} {g_['key']} -> {g_['sound']}" for g_ in c.guessed))
    if ignored:
        notes.append("ignored cue files (not a shot id): " + ", ".join(ignored))
    if no_cues:
        notes.append("no cue file yet (planned defaults): " + ", ".join(no_cues))
    if trims:
        notes.append("limiter budget fixes: " + " | ".join(f"{u['t']:.3f} s {u['what']} {u['db']:+.2f} dB ({u['how']})" for u in trims))
    notes.append(f"limiter: deepest {top5[0]['gr_db'] if top5 else 0.0} dB; top 5: "
                 + " | ".join(f"{u['t']:.3f} s {u['gr_db']} dB ({u['dominant']}, {u['shot']})" for u in top5))
    over = [u for u in top5 if u["gr_db"] < -LIMITER_BUDGET_DB]
    if over:
        notes.append(f"LIMITER OVER BUDGET ({LIMITER_BUDGET_DB} dB): " + " | ".join(f"{u['t']:.3f} s {u['gr_db']} dB ({u['dominant']})" for u in over))
    notes += c.warnings
    for nn in notes:
        print("note:", nn)


if __name__ == "__main__":
    main()
