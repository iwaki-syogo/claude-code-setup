#!/usr/bin/env python3
"""Claude-Code-style usage bars for a Codex TUI running in an iTerm2 grid pane.

The pane's profile switches to "Asu Codex" while a `codex` job is in the
foreground (iTerm2 Automatic Profile Switching, rule `&codex*`); that profile
has a per-pane status bar whose nine Interpolated String components show the
user variables written here:

    user.codexBar5h{Ok,Warn,Crit}   primary usage window  (⏱, cyan)
    user.codexBar7d{Ok,Warn,Crit}   secondary window      (📅, magenta)
    user.codexBarCtx{Ok,Warn,Crit}  context window used   (📊, green)

Only one of the three level variables per segment is non-empty; the others
are "" and the status bar drops empty components. Thresholds and bar glyphs
mirror ~/.claude/scripts/statusline.sh (yellow >= 50 %, red >= 80 %, 10 cells).

Data comes from the thread's rollout (~/.codex/sessions/**/rollout-*-<id>.jsonl):
every `token_count` event carries `info.last_token_usage.total_tokens`,
`info.model_context_window` and `rate_limits` (used_percent / window_minutes /
resets_at per window). Context % uses Codex's own formula
(codex-rs/protocol: BASELINE_TOKENS = 12000 reserved for prompts/tools/compact).
The rollout is found through the grid registry entry for this pane's tty
(`transcriptPath`, written by hooks/iterm-grid-register-codex.sh), so a thread
replaced with /new is followed. Before the first response the rate limits come
from the cache the last run left in ~/.claude/state/codex-usage-cache.json,
like statusline.sh does for Claude.

Variables are set through AppleScript (not by writing escape sequences into
the pty, which would race the TUI's own output). The process ends when codex
leaves the tty, when the launcher that started it dies, or on SIGTERM; it
clears the variables on the way out.

Busy band (2026-11-04): like Claude Code, the pane shows iTerm2's animated
progress band while a turn runs. The rollout's last turn event decides it
(`task_started` → busy; `task_complete` / `turn_aborted` → idle; a start stamped
before this process began is a dead process's leftover → idle). Only a change is
written to the tty, as one OSC 9;4;3 (show) / 9;4;0 (hide) write; every exit
path hides a band it showed (the launcher's terminal reset hides it after a kill).

    codex-usage-bar.py --tty /dev/ttys007 [--iterm-session w0t0p0:UUID]
    codex-usage-bar.py --once --rollout FILE --out FILE [--now EPOCH] [--cache FILE]
"""
import argparse
import calendar
import datetime
import glob
import json
import os
import signal
import subprocess
import sys
import time

HOME = os.path.expanduser("~")
REGISTRY = os.path.join(HOME, ".claude", "state", "grid-registry.json")
CACHE = os.path.join(HOME, ".claude", "state", "codex-usage-cache.json")
SESSIONS = os.path.join(HOME, ".codex", "sessions")
BASELINE_TOKENS = 12000
BAR_WIDTH = 10
SEGMENTS = ("5h", "7d", "Ctx")
LEVELS = ("Ok", "Warn", "Crit")
POLL_SECONDS = 1         # busy band reacts within a second; osascript runs only on change
GONE_CHECKS = 6          # consecutive polls without a codex job on the tty → exit (~6 s)
OSC_BUSY = b"\x1b]9;4;3\x07"     # indeterminate progress: iTerm2's animated band
OSC_IDLE = b"\x1b]9;4;0\x07"     # remove it
TURN_EVENTS = {"task_started": True, "task_complete": False, "turn_aborted": False}
SINCE_SLACK = 5          # seconds; timestamps are truncated, never wrongly call a fresh turn stale


# ----------------------------------------------------------------- rendering

def bar(pct):
    pct = max(0, min(100, int(pct)))
    filled = pct * BAR_WIDTH // 100
    return "█" * filled + "░" * (BAR_WIDTH - filled)


def level(pct):
    if pct >= 80:
        return "Crit"
    if pct >= 50:
        return "Warn"
    return "Ok"


def window_label(minutes):
    if minutes is None:
        return "?"
    minutes = int(minutes)
    if minutes == 300:
        return "5h"
    if minutes == 10080:
        return "7d"
    if minutes < 1440:
        return "%dh" % max(1, round(minutes / 60))
    return "%dd" % max(1, round(minutes / 1440))


def countdown(resets_at, now):
    if not resets_at:
        return ""
    d = int(resets_at) - int(now)
    if d <= 0:
        return ""
    return " (%dh%dm)" % (d // 3600, (d % 3600) // 60)


def context_used_percent(total_tokens, context_window):
    """Codex's own number (codex-rs/protocol/src/protocol.rs), as "used"."""
    if not total_tokens or not context_window or context_window <= BASELINE_TOKENS:
        return None
    effective = context_window - BASELINE_TOKENS
    used = max(int(total_tokens) - BASELINE_TOKENS, 0)
    return max(0, min(100, round(100.0 * used / effective)))


def segment_of(window):
    """Which status bar segment a rate-limit window belongs to."""
    minutes = window.get("window_minutes")
    if minutes is not None and int(minutes) <= 1440:
        return "5h"
    return "7d"


def render(state, now):
    """state → {variable name: text} for all nine variables ("" = hidden)."""
    out = {"codexBar%s%s" % (seg, lv): "" for seg in SEGMENTS for lv in LEVELS}
    limits = state.get("rate_limits") or {}
    for key in ("primary", "secondary"):
        w = limits.get(key)
        if not w or w.get("used_percent") is None:
            continue
        resets = w.get("resets_at")
        if resets and int(resets) <= int(now):
            continue                      # the window has rolled over; the number is stale
        pct = round(float(w["used_percent"]))
        seg = segment_of(w)
        if out["codexBar%sOk" % seg] or out["codexBar%sWarn" % seg] or out["codexBar%sCrit" % seg]:
            continue                      # two windows of the same class: keep the first
        label = window_label(w.get("window_minutes"))
        if seg == "5h":
            text = "⏱  %s  [%s] %d%%%s" % (label, bar(pct), pct, countdown(resets, now))
        else:
            text = "📅  %s  [%s] %d%%" % (label, bar(pct), pct)
        out["codexBar%s%s" % (seg, level(pct))] = text
    pct = context_used_percent(state.get("total_tokens"), state.get("context_window"))
    if pct is not None:
        out["codexBarCtx%s" % level(pct)] = "📊 Ctx [%s] %d%%" % (bar(pct), pct)
    return out


# ------------------------------------------------------------ rollout reading

class Rollout:
    """Incremental reader of one rollout file; keeps the latest values."""

    def __init__(self, path, since=None):
        self.path = path
        self.since = since                # turns started before this epoch are history
        self.offset = 0
        self.partial = ""

    def read_new(self, state):
        """Apply every complete new line; return True when something changed."""
        try:
            size = os.path.getsize(self.path)
        except OSError:
            return False
        if size < self.offset:            # truncated/replaced: start over
            self.offset, self.partial = 0, ""
        if size == self.offset:
            return False
        changed = False
        with open(self.path, "r", encoding="utf-8", errors="replace") as f:
            f.seek(self.offset)
            chunk = f.read()
            self.offset = f.tell()
        data = self.partial + chunk
        lines = data.split("\n")
        self.partial = lines.pop()        # "" when the chunk ended with a newline
        for line in lines:
            if ('"token_count"' not in line and '"task_' not in line
                    and '"turn_aborted"' not in line):
                continue
            try:
                d = json.loads(line)
            except ValueError:
                continue
            if apply_token_count(d, state):
                changed = True
            apply_turn_event(d, state, self.since)   # busy band; not part of `changed`
        return changed


def started_epoch(d):
    """Epoch seconds a task_started line was stamped, or None when unknown."""
    ts = d.get("timestamp")               # "2026-11-02T00:00:00.500Z" (UTC, ms)
    if isinstance(ts, str):
        for fmt in ("%Y-%m-%dT%H:%M:%S.%fZ", "%Y-%m-%dT%H:%M:%SZ"):
            try:
                t = datetime.datetime.strptime(ts, fmt)
            except ValueError:
                continue
            return calendar.timegm(t.timetuple()) + t.microsecond / 1e6
    p = d.get("payload") or {}
    if isinstance(p.get("started_at"), (int, float)):
        return float(p["started_at"])     # whole seconds
    return None


def apply_turn_event(d, state, since=None):
    """Fold a turn start/end line into state["working"]; True when it changed.

    The last turn event wins. A start stamped before `since` (this updater's
    start) belongs to a process that is gone (a crash, or a thread resumed
    after one) and counts as idle, so the band never lights up for it."""
    p = d.get("payload") or {}
    if d.get("type") != "event_msg" or p.get("type") not in TURN_EVENTS:
        return False
    working = TURN_EVENTS[p["type"]]
    if working and since is not None:
        at = started_epoch(d)
        if at is not None and at < since - SINCE_SLACK:
            working = False
    changed = bool(state.get("working")) != working
    state["working"] = working
    return changed


def apply_token_count(d, state):
    """Fold one token_count rollout line into state; True when values changed."""
    p = d.get("payload") or {}
    if d.get("type") != "event_msg" or p.get("type") != "token_count":
        return False
    changed = False
    info = p.get("info") or {}
    last = info.get("last_token_usage") or {}
    if last.get("total_tokens") is not None:
        if state.get("total_tokens") != last["total_tokens"]:
            state["total_tokens"] = last["total_tokens"]
            changed = True
    if info.get("model_context_window"):
        if state.get("context_window") != info["model_context_window"]:
            state["context_window"] = info["model_context_window"]
            changed = True
    rl = p.get("rate_limits")
    if rl and (rl.get("primary") or rl.get("secondary")):
        snap = {"primary": rl.get("primary"), "secondary": rl.get("secondary")}
        if state.get("rate_limits") != snap:
            state["rate_limits"] = snap
            state["rate_limits_cache_dirty"] = True
            changed = True
    return changed


def load_cache(path):
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        rl = d.get("rate_limits")
        if isinstance(rl, dict):
            return rl
    except (OSError, ValueError):
        pass
    return None


def save_cache(path, rate_limits):
    tmp = "%s.%d.tmp" % (path, os.getpid())
    try:
        if os.path.dirname(path):
            os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"rate_limits": rate_limits, "updated_at": int(time.time())}, f)
        os.replace(tmp, path)
    except OSError:
        try:
            os.unlink(tmp)
        except OSError:
            pass


# ------------------------------------------------------------- pane / thread

def registry_rollout(tty, registry=REGISTRY, sessions=SESSIONS):
    """Rollout path for the live Codex thread on this tty, or None."""
    try:
        with open(registry, encoding="utf-8") as f:
            entries = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(entries, list):
        return None
    hits = [e for e in entries
            if isinstance(e, dict) and e.get("tty") == tty and e.get("agent") == "codex"
            and not str(e.get("sessionId", "")).startswith("pending:")]
    if not hits:
        return None
    e = hits[-1]
    tp = e.get("transcriptPath")
    if tp and os.path.isfile(tp):
        return tp
    sid = e.get("sessionId")
    if sid:
        found = sorted(glob.glob(os.path.join(sessions, "*", "*", "*", "rollout-*-%s.jsonl" % sid)))
        if found:
            return found[-1]
    return None


def codex_on_tty(tty):
    """True while a codex process runs on the pane's tty (ps -t)."""
    short = tty.replace("/dev/", "")
    try:
        out = subprocess.run(["/bin/ps", "-t", short, "-o", "comm="], capture_output=True,
                             text=True, timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return True                       # cannot tell; do not kill ourselves on a ps hiccup
    return any(line.strip().endswith("/codex") or line.strip() == "codex" for line in out.splitlines())


def applescript_set(values, session_id=None, tty=None):
    """Set the user variables on the pane (by iTerm2 unique id, else by tty)."""
    def q(s):
        return s.replace("\\", "\\\\").replace('"', '\\"')
    sets = "\n".join('set variable named "user.%s" to "%s"' % (k, q(v)) for k, v in values.items())
    if session_id:
        cond = 'unique id of s is "%s"' % q(session_id)
    else:
        cond = '(tty of s as text) is "%s"' % q(tty or "")
    script = """tell application "iTerm"
  repeat with w in windows
    repeat with t in tabs of w
      repeat with s in sessions of t
        if %s then
          tell s
%s
          end tell
        end if
      end repeat
    end repeat
  end repeat
end tell
""" % (cond, sets)
    try:
        subprocess.run(["/usr/bin/osascript", "-"], input=script, capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        pass


class BusyBand:
    """iTerm2's progress band (OSC 9;4) on the pane's tty, written only on change.

    Each change is one short os.write on a fresh write-only, non-blocking
    descriptor (a flow-stopped tty must not hang the updater, and Codex's own
    descriptor is untouched). A failed write leaves `shown` as it was, so the
    next poll retries; nothing here raises."""

    def __init__(self, tty):
        self.tty = tty
        self.shown = False

    def _write(self, seq):
        try:
            fd = os.open(self.tty, os.O_WRONLY | os.O_APPEND | os.O_NOCTTY | os.O_NONBLOCK)
        except OSError:
            return False
        try:
            return os.write(fd, seq) == len(seq)
        except OSError:
            return False
        finally:
            os.close(fd)

    def sync(self, working):
        working = bool(working)
        if working != self.shown and self._write(OSC_BUSY if working else OSC_IDLE):
            self.shown = working

    def close(self):
        """Hide the band if this process showed it (a no-op when idle)."""
        if self.shown and self._write(OSC_IDLE):
            self.shown = False


# -------------------------------------------------------------------- main

def once(args):
    state = {}
    cached = load_cache(args.cache)
    if cached:
        state["rate_limits"] = cached
    if args.rollout:
        Rollout(args.rollout).read_new(state)
    now = args.now or time.time()
    values = render(state, now)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(values, f, ensure_ascii=False, indent=1, sort_keys=True)
    if state.get("rate_limits_cache_dirty"):
        save_cache(args.cache, state["rate_limits"])
    return 0


def serve(args):
    tty = args.tty
    session_id = (args.iterm_session or "").split(":")[-1] or None
    parent = os.getppid()
    stop = {"flag": False}

    def on_term(_sig, _frm):
        stop["flag"] = True
    signal.signal(signal.SIGTERM, on_term)
    signal.signal(signal.SIGHUP, on_term)
    # Started with `&` from the launcher: with `stty tostop` a background write
    # to the tty would stop us (SIGTTOU) with the band still lit. Ignored, the
    # write simply goes through.
    signal.signal(signal.SIGTTOU, signal.SIG_IGN)

    started = time.time()
    band = BusyBand(tty)
    setter = (lambda *_a: None) if args.no_applescript else applescript_set
    state = {}
    cached = load_cache(args.cache)
    if cached:
        state["rate_limits"] = cached
    rollout = None
    last_values = None
    gone = 0
    empty = {"codexBar%s%s" % (seg, lv): "" for seg in SEGMENTS for lv in LEVELS}
    try:
        while not stop["flag"]:
            if not args.no_parent_guard and os.getppid() != parent:
                break
            if codex_on_tty(tty):
                gone = 0
            else:
                gone += 1
                if gone >= GONE_CHECKS:
                    break
            path = registry_rollout(tty, args.registry, args.sessions)
            if path and (rollout is None or rollout.path != path):
                rollout = Rollout(path, since=started)
                state.pop("total_tokens", None)       # a new thread starts with an empty context
                state.pop("context_window", None)
                state.pop("working", None)            # re-decided from the new thread's events
            if rollout is not None:
                rollout.read_new(state)
            band.sync(state.get("working"))
            if state.pop("rate_limits_cache_dirty", False):
                save_cache(args.cache, state["rate_limits"])
            values = render(state, time.time())
            if values != last_values:
                setter(values, session_id, tty)
                last_values = values
            time.sleep(POLL_SECONDS)
    finally:
        try:
            band.close()                  # first: a band left lit is the worst outcome
        finally:
            setter(empty, session_id, tty)
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--tty", help="pane tty, e.g. /dev/ttys007")
    ap.add_argument("--iterm-session", help="iTerm2 ITERM_SESSION_ID (w0t0p0:UUID) of the pane")
    ap.add_argument("--no-parent-guard", action="store_true", help="keep running when the parent exits")
    ap.add_argument("--once", action="store_true", help="render once from --rollout into --out and exit")
    ap.add_argument("--rollout", help="(--once) rollout file to read")
    ap.add_argument("--out", help="(--once) write the nine variable values as JSON here")
    ap.add_argument("--now", type=int, help="(--once) epoch seconds to use as 'now'")
    ap.add_argument("--no-applescript", action="store_true", help="(tests) leave the status bar alone")
    ap.add_argument("--cache", default=CACHE)
    ap.add_argument("--registry", default=REGISTRY)
    ap.add_argument("--sessions", default=SESSIONS)
    args = ap.parse_args(argv)
    if args.once:
        if not args.out:
            ap.error("--once needs --out")
        return once(args)
    if not args.tty:
        ap.error("--tty is required")
    return serve(args)


if __name__ == "__main__":
    sys.exit(main())
