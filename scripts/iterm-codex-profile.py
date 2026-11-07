#!/usr/bin/env python3
"""Write the iTerm2 dynamic profile "Asu Codex" (2026-11-02).

The profile is "Asu" plus a per-pane status bar that shows the Claude-Code-style
usage bars written by ~/.claude/scripts/codex-usage-bar.py, and an Automatic
Profile Switching rule so iTerm2 applies it only while `codex` is the pane's
foreground job (and restores Asu when the job ends):

    ⏱  5h  [██████░░░░] 60% (2h13m)   📅  7d  [░░░░░░░░░░] 4%   📊 Ctx [█░░░░░░░░░] 13%

Nine Interpolated String components (3 segments x Ok/Warn/Crit) read the
user variables user.codexBar{5h,7d,Ctx}{Ok,Warn,Crit}; only one per segment is
non-empty and "remove empty components" hides the rest. Colours, font and
background come from the Asu profile so the bar blends into the pane like
Claude's own statusline (cyan / magenta / green, yellow >= 50 %, red >= 80 %).

Key names were taken from an exported iTerm2 profile and the iTerm2 3.7.3
binary ("Status Bar Layout", "components", "class", "configuration", "knobs",
"expression", "base: priority", "shared text color", "advanced configuration",
"remove empty components", "draw separator between status bar and terminal",
"Bound Hosts"). The app-wide settings that make the bar per pane and put it at
the bottom are separate: `defaults write com.googlecode.iterm2
SeparateStatusBarsPerPane -bool true` and `StatusBarPosition -int 1`.

Prerequisite: a dynamic profile named "Asu" in asu-default.json under the
DynamicProfiles folder (see PARENT below). It is the parent this profile
inherits from and the source of its colours and font. It is not shipped with
this setup: without it the script stops with a message and writes nothing.
Rename PARENT and "Dynamic Profile Parent Name" to use your own profile.

Idempotent: run it again after changing the Asu profile's colours or font.
Remove the written file to switch the feature off.
"""
import json
import os
import sys

PROFILES = os.path.expanduser("~/Library/Application Support/iTerm2/DynamicProfiles")
PARENT = os.path.join(PROFILES, "asu-default.json")
OUT = os.path.join(PROFILES, "asu-codex.json")
SEGMENTS = ("5h", "7d", "Ctx")
LEVELS = ("Ok", "Warn", "Crit")


def srgb(c):
    return {"Red Component": c["Red Component"], "Green Component": c["Green Component"],
            "Blue Component": c["Blue Component"], "Alpha Component": 1, "Color Space": "sRGB"}


def build(asu):
    ansi = {n: srgb(asu["Ansi %d Color" % n]) for n in (1, 2, 3, 5, 6)}
    base = {"5h": ansi[6], "7d": ansi[5], "Ctx": ansi[2]}        # cyan, magenta, green
    warn, crit = ansi[3], ansi[1]                                # yellow, red
    bg = srgb(asu["Background Color"])
    fg = srgb(asu["Foreground Color"])
    font = asu.get("Normal Font", "SFMono-Regular 11")
    components = []
    for seg in SEGMENTS:
        for lv in LEVELS:
            components.append({
                "class": "iTermStatusBarSwiftyStringComponent",
                "configuration": {
                    "knobs": {
                        "expression": "\\(user.codexBar%s%s)" % (seg, lv),
                        "base: priority": 5,
                        "base: compression resistance": 1,
                        "shared text color": base[seg] if lv == "Ok" else (warn if lv == "Warn" else crit),
                        "shared background color": bg,
                    },
                    "layout advanced configuration dictionary value": {"font": font, "algorithm": 1},
                },
            })
    return {
        "Name": "Asu Codex",
        "Guid": "asu-codex-profile",
        "Dynamic Profile Parent Name": "Asu",
        "Description": "Asu + per-pane usage bar for Codex panes (auto-switched by the &codex* job rule)",
        "Bound Hosts": ["&codex*"],
        "Show Status Bar": True,
        "Status Bar Layout": {
            "components": components,
            "advanced configuration": {
                "font": font,
                "algorithm": 1,
                "remove empty components": True,
                "background color": bg,
                "default text color": fg,
                "draw separator between status bar and terminal": False,
            },
        },
    }


def main():
    try:
        with open(PARENT, encoding="utf-8") as f:
            asu = json.load(f)["Profiles"][0]
    except (OSError, ValueError, KeyError, IndexError) as e:
        print("iterm-codex-profile: cannot read the parent profile %s (%s)." % (PARENT, e),
              file=sys.stderr)
        print("  This script needs a dynamic profile named \"Asu\" there (see the docstring)."
              " Nothing was written.", file=sys.stderr)
        return 1
    profile = build(asu)
    text = json.dumps({"Profiles": [profile]}, indent=2, ensure_ascii=False) + "\n"
    try:
        with open(OUT, encoding="utf-8") as f:
            if f.read() == text:
                print("unchanged:", OUT)
                return 0
    except OSError:
        pass
    with open(OUT, "w", encoding="utf-8") as f:
        f.write(text)
    print("wrote:", OUT)
    return 0


if __name__ == "__main__":
    sys.exit(main())
