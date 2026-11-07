#!/bin/bash
# codex-usage-bar.py (2026-11-02): Claude-style usage bars for Codex panes.
# Pure rendering from a rollout fixture (sample token_count lines), thresholds,
# expired windows, the rate-limit cache, partial lines, and the registry → rollout
# lookup. Sandbox HOME; no iTerm2 / osascript involved (--once never calls it).
# Run with /bin/bash (3.2), not zsh.
set -u
REAL="$HOME"
SANDBOX=$(mktemp -d "${TMPDIR:-/tmp}/cub.XXXXXX")
trap 'rm -rf "$SANDBOX"' EXIT
F="$SANDBOX/home"
mkdir -p "$F/.claude/state" "$F/.codex/sessions/2026/11/02"
SCRIPT="$REAL/.claude/scripts/codex-usage-bar.py"
FIX="$REAL/.claude/hooks/tests/fixtures/codex-rollout-token-count.jsonl"
PY=/usr/bin/python3
pass=0; fail=0
ok() { printf 'PASS  %s\n' "$1"; pass=$((pass+1)); }
ng() { printf 'FAIL  %s\n' "$1"; fail=$((fail+1)); }
check() { if [ "$2" = "$3" ]; then ok "$1"; else ng "$1 (got [$2], want [$3])"; fi; }
val() { $PY -I -c 'import json,sys; print(json.load(open(sys.argv[1]))[sys.argv[2]])' "$1" "$2"; }
nonempty() { $PY -I -c 'import json,sys; d=json.load(open(sys.argv[1])); print(" ".join(sorted(k for k,v in d.items() if v)))' "$1"; }

# Fixture facts (sample rollout): primary window 10080 min, used 4 %,
# resets_at 1793664000; last_token_usage.total_tokens 44123 of a 258400 window.
NOW=1793000000        # before resets_at → the window is live

# 1. render from the fixture ---------------------------------------------------
O="$SANDBOX/o1.json"; C="$SANDBOX/c1.json"
HOME="$F" $PY -I "$SCRIPT" --once --rollout "$FIX" --out "$O" --cache "$C" --now "$NOW"
check "fixture: weekly window → 7d Ok text" "$(val "$O" codexBar7dOk)" "📅  7d  [░░░░░░░░░░] 4%"
check "fixture: context 13 % used (Codex formula, baseline 12000)" "$(val "$O" codexBarCtxOk)" "📊 Ctx [█░░░░░░░░░] 13%"
check "fixture: no 5h window → 5h variables empty, only two set" "$(nonempty "$O")" "codexBar7dOk codexBarCtxOk"
[ -f "$C" ] && check "fixture: rate limits cached for the next start" "$($PY -I -c 'import json,sys; print(json.load(open(sys.argv[1]))["rate_limits"]["primary"]["used_percent"])' "$C")" "4.0" || ng "fixture: cache file written"

# 2. thresholds, 5h window with countdown, secondary window ---------------------
mk() {   # used_primary minutes_primary resets_primary used_secondary minutes_secondary total_tokens window
  $PY -I - "$@" <<'EOF'
import json, sys
up, mp, rp, us, ms, tot, win = sys.argv[1:8]
sec = None if us == "-" else {"used_percent": float(us), "window_minutes": int(ms), "resets_at": None}
print(json.dumps({"timestamp": "2026-11-02T00:00:00.000Z", "type": "event_msg", "payload": {
    "type": "token_count",
    "info": {"model_context_window": int(win),
             "total_token_usage": {"total_tokens": int(tot)},
             "last_token_usage": {"total_tokens": int(tot)}},
    "rate_limits": {"primary": {"used_percent": float(up), "window_minutes": int(mp), "resets_at": int(rp)},
                    "secondary": sec}}}))
EOF
}
R2="$SANDBOX/r2.jsonl"; mk 55 300 $((NOW + 2*3600 + 13*60 + 5)) 85 10080 $((12000 + 60 * 246400 / 100)) 258400 > "$R2"
O="$SANDBOX/o2.json"
HOME="$F" $PY -I "$SCRIPT" --once --rollout "$R2" --out "$O" --cache "$SANDBOX/c2.json" --now "$NOW"
check "5h window 55 % → Warn with countdown" "$(val "$O" codexBar5hWarn)" "⏱  5h  [█████░░░░░] 55% (2h13m)"
check "secondary weekly 85 % → 7d Crit" "$(val "$O" codexBar7dCrit)" "📅  7d  [████████░░] 85%"
check "context 60 % → Ctx Warn" "$(val "$O" codexBarCtxWarn)" "📊 Ctx [██████░░░░] 60%"
check "exactly one level per segment is set" "$(nonempty "$O")" "codexBar5hWarn codexBar7dCrit codexBarCtxWarn"

# 3. an expired window is dropped; odd durations get Nh / Nd labels -------------
R3="$SANDBOX/r3.jsonl"; mk 40 180 $((NOW - 1)) 10 20160 $((12000 + 90 * 246400 / 100)) 258400 > "$R3"
O="$SANDBOX/o3.json"
HOME="$F" $PY -I "$SCRIPT" --once --rollout "$R3" --out "$O" --cache "$SANDBOX/c3.json" --now "$NOW"
check "primary window whose resets_at passed is hidden" "$(val "$O" codexBar5hOk)" ""
check "20160-minute window is labelled 14d" "$(val "$O" codexBar7dOk)" "📅  14d  [█░░░░░░░░░] 10%"
check "context 90 % → Ctx Crit" "$(val "$O" codexBarCtxCrit)" "📊 Ctx [█████████░] 90%"

# 4. no rollout yet: limits come from the cache, context stays empty -----------
O="$SANDBOX/o4.json"
HOME="$F" $PY -I "$SCRIPT" --once --out "$O" --cache "$C" --now "$NOW"
check "cache fallback: weekly bar shown before the first response" "$(val "$O" codexBar7dOk)" "📅  7d  [░░░░░░░░░░] 4%"
check "cache fallback: no context value → Ctx empty" "$(nonempty "$O")" "codexBar7dOk"
O="$SANDBOX/o4b.json"
HOME="$F" $PY -I "$SCRIPT" --once --out "$O" --cache "$C" --now 1800000000
check "cache fallback: a cached window past its reset is not shown" "$(nonempty "$O")" ""

# 5. partial last line is not applied until the newline arrives -----------------
R5="$SANDBOX/r5.jsonl"; head -c -1 "$R2" > "$R5" 2>/dev/null || { tr -d '\n' < "$R2" > "$R5"; }
O="$SANDBOX/o5.json"
HOME="$F" $PY -I "$SCRIPT" --once --rollout "$R5" --out "$O" --cache "$SANDBOX/c5.json" --now "$NOW"
check "incomplete trailing line is ignored" "$(nonempty "$O")" ""

# 6. registry → rollout lookup ---------------------------------------------------
REG="$F/.claude/state/grid-registry.json"
T1="$F/.codex/sessions/2026/11/02/rollout-2026-11-02T00-00-00-aaaaaaaa-aaaa-7aaa-aaaa-aaaaaaaaaaaa.jsonl"
T2="$F/.codex/sessions/2026/11/02/rollout-2026-11-02T00-10-00-bbbbbbbb-bbbb-7bbb-bbbb-bbbbbbbbbbbb.jsonl"
: > "$T1"; : > "$T2"
cat > "$REG" <<EOF
[{"sessionId":"pending:K1","agent":"codex","tty":"/dev/ttys050","transcriptPath":null},
 {"sessionId":"cccccccc-0000-0000-0000-000000000000","agent":"claude","tty":"/dev/ttys051","transcriptPath":"$T1"},
 {"sessionId":"aaaaaaaa-aaaa-7aaa-aaaa-aaaaaaaaaaaa","agent":"codex","tty":"/dev/ttys052","transcriptPath":"$T1"},
 {"sessionId":"bbbbbbbb-bbbb-7bbb-bbbb-bbbbbbbbbbbb","agent":"codex","tty":"/dev/ttys052","transcriptPath":"/nonexistent/x.jsonl"}]
EOF
lookup() { HOME="$F" $PY -I -c '
import importlib.util, sys
spec = importlib.util.spec_from_file_location("cub", sys.argv[1]); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
print(m.registry_rollout(sys.argv[2], sys.argv[3], sys.argv[4]) or "")' "$SCRIPT" "$1" "$REG" "$F/.codex/sessions"; }
check "pending entry only → no rollout yet" "$(lookup /dev/ttys050)" ""
check "claude entry on the tty is ignored" "$(lookup /dev/ttys051)" ""
check "last codex entry wins; missing transcriptPath falls back to the sessions glob" "$(lookup /dev/ttys052)" "$T2"
check "unknown tty → nothing" "$(lookup /dev/ttys099)" ""

# 7. the bar glyphs match statusline.sh's bar(): width 10, pct*10/100 filled ----
glyph() { HOME="$F" $PY -I -c '
import importlib.util, sys
spec = importlib.util.spec_from_file_location("cub", sys.argv[1]); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
print(m.bar(int(sys.argv[2])))' "$SCRIPT" "$1"; }
check "bar(0)" "$(glyph 0)" "░░░░░░░░░░"
check "bar(49) rounds down like the shell version" "$(glyph 49)" "████░░░░░░"
check "bar(100)" "$(glyph 100)" "██████████"

# 8. busy band (OSC 9;4), unit level: Rollout + BusyBand on a plain file -------
# Output is shown as B (ESC]9;4;3 BEL, band on) / I (ESC]9;4;0 BEL, band off);
# anything else would appear as its repr and fail the comparison.
BAND="$SANDBOX/band"; mkdir -p "$BAND"
HOME="$F" $PY -I - "$SCRIPT" "$BAND" > "$SANDBOX/band-unit.txt" 2>&1 <<'EOF'
import importlib.util, json, os, sys, time
spec = importlib.util.spec_from_file_location("cub", sys.argv[1]); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
d = sys.argv[2]
NOW = time.time()
def iso(t): return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(t)) + ".000Z"
def ev(kind, t=None):
    t = NOW if t is None else t
    return json.dumps({"timestamp": iso(t), "type": "event_msg",
                       "payload": {"type": kind, "turn_id": "t", "started_at": int(t)}}) + "\n"
TOKEN = json.dumps({"timestamp": iso(NOW), "type": "event_msg", "payload": {"type": "token_count",
                    "info": {"last_token_usage": {"total_tokens": 20000}, "model_context_window": 258400}}}) + "\n"
n = [0]
class Case:
    """One pane: a rollout, a fake tty file, the state, the band."""
    def __init__(self, since=None):
        n[0] += 1
        self.rollout = os.path.join(d, "r%d.jsonl" % n[0]); open(self.rollout, "w").close()
        self.tty = os.path.join(d, "t%d" % n[0]); open(self.tty, "w").close()
        self.r = m.Rollout(self.rollout, since=since); self.state = {}; self.band = m.BusyBand(self.tty)
    def add(self, *lines):
        with open(self.rollout, "a") as f:
            f.write("".join(lines))
        return self
    def poll(self):
        self.r.read_new(self.state); self.band.sync(self.state.get("working")); return self
    def out(self):
        raw = open(self.tty, "rb").read().replace(m.OSC_BUSY, b"B").replace(m.OSC_IDLE, b"I")
        return raw.decode() if all(c in b"BI" for c in raw) else repr(raw)
def show(name, got, want): print("%s|%s|%s" % (name, got, want))

c = Case().add(ev("task_started")).poll()
show("task_started → band on (one write)", c.out(), "B")
c.add(ev("task_complete")).poll()
show("task_complete → band off", c.out(), "BI")
c = Case().add(ev("task_started")).poll().add(ev("turn_aborted")).poll()
show("turn_aborted (Esc) → band off", c.out(), "BI")
c = Case().add(ev("task_started"), ev("task_complete"), ev("task_started"), ev("turn_aborted"), ev("task_started")).poll()
show("first read of a busy thread: last event decides, written once", c.out(), "B")
c = Case().add(ev("task_started"), TOKEN, ev("task_complete")).poll()
show("first read of an idle thread: nothing written", c.out(), "")
c = Case().add(ev("task_started")).poll().add(TOKEN).poll().add(ev("task_started")).poll().poll()
show("same state across polls / repeated start: no resend", c.out(), "B")
c = Case().add(ev("task_started")).poll(); c.band.close(); c.band.close()
show("close while busy → band off once", c.out(), "BI")
c = Case().add(ev("task_started"), ev("task_complete")).poll(); c.band.close()
show("close while idle → no write at all", c.out(), "")
c = Case().add(ev("task_started")).poll().add(ev("task_complete")).poll(); c.band.close()
show("close after the turn ended → no second off", c.out(), "BI")
c = Case(since=NOW).add(ev("task_started", NOW - 3600)).poll()
show("start stamped before this process (crashed/resumed turn) → idle", c.out(), "")
c = Case(since=NOW).add(ev("task_started", NOW - 1)).poll()
show("start a second before this process (truncated stamp) still counts", c.out(), "B")
msg = json.dumps({"type": "response_item", "payload": {"type": "message", "content": "\"task_started\" \"turn_aborted\""}}) + "\n"
c = Case().add(msg).poll()
show("event names inside message text do not flip the band", c.out(), "")
c = Case().add(ev("task_started")[:-1]).poll()
show("incomplete trailing task_started is not applied yet", c.out(), "")
b = m.BusyBand(os.path.join(d, "no-such-dir", "tty")); b.sync(True); b.close()
show("unwritable tty: no exception, band stays unshown", str(b.shown), "False")
show("rollout timestamp parsed as UTC with ms",
     "%.3f" % m.started_epoch({"timestamp": "2026-11-02T00:00:00.500Z", "payload": {"started_at": 1793577599}}), "1793577600.500")
EOF
while IFS='|' read -r name got want; do
  check "band: $name" "$got" "$want"
done < "$SANDBOX/band-unit.txt"
[ -s "$SANDBOX/band-unit.txt" ] || ng "band unit driver produced no output"
/usr/bin/grep -q 'Traceback' "$SANDBOX/band-unit.txt" && ng "band unit driver crashed: $(tail -1 "$SANDBOX/band-unit.txt")"

# 9. busy band through the real serve loop on our own ptys (no iTerm2) ---------
# X: thread switches + SIGTERM; Y: codex leaves the tty while busy; Z: stale
# start only (never lit, exits quietly); W: the launcher (parent) dies while busy.
# A fake `codex` (/bin/sleep exec'd with argv[0] ".../bin/codex": ps shows
# argv[0], while a copied system binary is SIGKILLed by code signing) holds X's
# and Y's pty as its controlling terminal so `ps -t` sees it. Only processes
# started here are signalled.
HOME="$F" $PY -I - "$SCRIPT" "$SANDBOX" > "$SANDBOX/band-serve.txt" 2>&1 <<'EOF'
import json, os, pty, select, signal, subprocess, sys, threading, time
script, sb = sys.argv[1:3]
PY = "/usr/bin/python3"
BUSY, IDLE = b"\x1b]9;4;3\x07", b"\x1b]9;4;0\x07"
DN = subprocess.DEVNULL
def iso(t): return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(t)) + ".000Z"
def ev(kind, t=None):
    t = time.time() if t is None else t
    return json.dumps({"timestamp": iso(t), "type": "event_msg",
                       "payload": {"type": kind, "turn_id": "t", "started_at": int(t)}}) + "\n"
results = []
class Pane:
    def __init__(self, name):
        self.m, self.s = pty.openpty()
        self.tty = os.ttyname(self.s)
        self.buf = b""; self.lock = threading.Lock()
        self.dir = os.path.join(sb, "pane-" + name); os.makedirs(self.dir)
        self.reg = os.path.join(self.dir, "reg.json")
        self.codex = None; self.pid = None
        threading.Thread(target=self._pump, daemon=True).start()
    def _pump(self):
        while True:
            r, _, _ = select.select([self.m], [], [], 0.2)
            if r:
                try:
                    data = os.read(self.m, 4096)
                except OSError:
                    return
                with self.lock:
                    self.buf += data
    def out(self):
        with self.lock:
            raw = self.buf.replace(BUSY, b"B").replace(IDLE, b"I")
        return raw.decode() if all(c in b"BI" for c in raw) else repr(raw)
    def wait_out(self, want, timeout=6):
        end = time.time() + timeout
        while time.time() < end and self.out() != want:
            time.sleep(0.1)
        return self.out()
    def rollout(self, name, *lines):
        p = os.path.join(self.dir, name)
        with open(p, "a") as f:
            f.write("".join(lines))
        return p
    def register(self, path):
        with open(self.reg + ".tmp", "w") as f:
            json.dump([{"sessionId": "s-" + os.path.basename(path), "agent": "codex",
                        "tty": self.tty, "transcriptPath": path}], f)
        os.replace(self.reg + ".tmp", self.reg)
    def fake_codex(self):
        # The helper plays the pane's shell (session leader owning the tty, so
        # the tty is not revoked when codex exits); its child plays codex.
        self.codex = subprocess.Popen([PY, "-I", "-c",
            "import fcntl,os,sys,termios,time; os.setsid(); fd=os.open(sys.argv[1], os.O_RDWR);"
            " fcntl.ioctl(fd, termios.TIOCSCTTY, 0); pid=os.fork()\n"
            "if pid == 0: os.execv('/bin/sleep', [sys.argv[2], '60'])\n"
            "print(pid, flush=True); os.waitpid(pid, 0); time.sleep(60)",
            self.tty, os.path.join(sb, "bin", "codex")], stdin=DN, stdout=subprocess.PIPE, stderr=DN, text=True)
        self.codex_pid = int(self.codex.stdout.readline().strip())
        end = time.time() + 5
        while time.time() < end:
            ps = subprocess.run(["/bin/ps", "-t", self.tty.replace("/dev/", ""), "-o", "comm="],
                                capture_output=True, text=True).stdout
            if "/codex" in ps:
                return True
            time.sleep(0.1)
        return False
    def cmd(self, guard=False):
        c = [PY, "-I", script, "--tty", self.tty, "--registry", self.reg, "--sessions", self.dir,
             "--cache", os.path.join(self.dir, "cache.json"), "--no-applescript"]
        return c if guard else c + ["--no-parent-guard"]
    def start(self):
        self.proc = subprocess.Popen(self.cmd(), stdin=DN, stdout=DN, stderr=DN); self.pid = self.proc.pid
    def alive(self):
        try:
            os.kill(self.pid, 0); return True
        except OSError:
            return False
    def wait_exit(self, timeout):
        end = time.time() + timeout
        while time.time() < end:
            if getattr(self, "proc", None) is not None and self.proc.poll() is not None:
                return True
            if getattr(self, "proc", None) is None and not self.alive():
                return True
            time.sleep(0.1)
        return False
def show(name, got, want): results.append("%s|%s|%s" % (name, got, want))

def scenario_x(p):
    show("X fake codex visible to ps -t", str(p.fake_codex()), "True")
    p.start(); time.sleep(0.3)
    p.register(p.rollout("x1.jsonl", ev("task_started")))
    show("X serve: turn starts → band on", p.wait_out("B"), "B")
    p.register(p.rollout("x2.jsonl", ev("task_started")))
    time.sleep(2.5)
    show("X serve: switch to another busy thread → no resend", p.out(), "B")
    x3 = p.rollout("x3.jsonl")
    p.register(x3)
    show("X serve: switch to an idle thread → band off", p.wait_out("BI"), "BI")
    p.rollout("x3.jsonl", ev("task_started"))
    show("X serve: next turn → band on again", p.wait_out("BIB"), "BIB")
    p.proc.send_signal(signal.SIGTERM)
    show("X serve: SIGTERM while busy → exits", str(p.wait_exit(10)), "True")
    show("X serve: SIGTERM while busy → band off on the way out", p.wait_out("BIBI", 2), "BIBI")

def scenario_y(p):
    show("Y fake codex visible to ps -t", str(p.fake_codex()), "True")
    p.start(); time.sleep(0.3)
    y = p.rollout("y.jsonl", ev("task_started")); p.register(y)
    show("Y serve: band on", p.wait_out("B"), "B")
    p.rollout("y.jsonl", ev("turn_aborted"))
    show("Y serve: turn_aborted → band off", p.wait_out("BI"), "BI")
    p.rollout("y.jsonl", ev("task_started"))
    show("Y serve: band on again", p.wait_out("BIB"), "BIB")
    os.kill(p.codex_pid, signal.SIGKILL)          # codex leaves; the "shell" keeps the tty
    show("Y serve: codex gone → exits by itself", str(p.wait_exit(15)), "True")
    show("Y serve: codex gone while busy → band off", p.wait_out("BIBI", 2), "BIBI")

def scenario_z(p):
    p.register(p.rollout("z.jsonl", ev("task_started", time.time() - 3600)))
    p.start()
    show("Z serve: no codex on the tty → exits by itself", str(p.wait_exit(15)), "True")
    show("Z serve: stale start never lights the band, nothing written", p.out(), "")

def scenario_w(p):
    sh = subprocess.Popen(["/bin/sh", "-c", '"$@" </dev/null >/dev/null 2>&1 & echo $!; sleep 3', "sh"] + p.cmd(guard=True),
                          stdin=DN, stdout=subprocess.PIPE, stderr=DN, text=True)
    p.pid = int(sh.stdout.readline().strip()); p.proc = None
    p.register(p.rollout("w.jsonl", ev("task_started")))
    show("W serve: band on", p.wait_out("B"), "B")
    sh.wait()
    show("W serve: launcher dies → exits", str(p.wait_exit(10)), "True")
    show("W serve: launcher dies while busy → band off", p.wait_out("BI", 2), "BI")

panes = {k: Pane(k) for k in "XYZW"}
fns = {"X": scenario_x, "Y": scenario_y, "Z": scenario_z, "W": scenario_w}
def run(k):
    try:
        fns[k](panes[k])
    except Exception as e:
        show("%s scenario raised" % k, repr(e), "")
ts = [threading.Thread(target=run, args=(k,)) for k in "XYZW"]
for t in ts: t.start()
for t in ts: t.join(60)
for k, p in panes.items():          # never leave our own processes behind
    for proc in (p.codex, getattr(p, "proc", None)):
        if proc is not None and proc.poll() is None:
            proc.kill()
    if p.pid and p.alive():
        os.kill(p.pid, signal.SIGKILL)
print("\n".join(sorted(results)))
EOF
while IFS='|' read -r name got want; do
  check "band: $name" "$got" "$want"
done < "$SANDBOX/band-serve.txt"
[ "$(/usr/bin/grep -c 'serve' "$SANDBOX/band-serve.txt")" -ge 15 ] || ng "band serve driver: missing results ($(tail -1 "$SANDBOX/band-serve.txt"))"

printf -- '--- pass=%d fail=%d\n' "$pass" "$fail"
[ "$fail" -eq 0 ]
