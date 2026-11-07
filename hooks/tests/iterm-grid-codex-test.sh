#!/bin/bash
# Codex sessions in the iTerm2 4x2 grid (2026-11-01): lib/iterm-grid.sh codex
# helpers and registry fields, spawn-remote-session.sh --agent codex launchers,
# iterm-grid-restore.sh codex entries, and the two Codex hook workers.
# Sandbox HOME; ps / osascript are stubbed where the real ones would see the
# machine; a real pty (script(1)) is used where `ps -t` must work.
# NOTE: This tests the installed copy under ~/.claude/hooks/ and writes to the real ~/.claude/state/ and similar directories.
# Run with /bin/bash (3.2), not zsh.
set -u
REAL="$HOME"
SANDBOX=$(mktemp -d "${TMPDIR:-/tmp}/igc.XXXXXX")
PIDS_TO_KILL=""
cleanup() { [ -n "$PIDS_TO_KILL" ] && kill $PIDS_TO_KILL 2>/dev/null; rm -rf "$SANDBOX"; }
trap cleanup EXIT
F="$SANDBOX/home"
mkdir -p "$F/.claude/scripts/lib" "$F/.claude/hooks" "$F/.claude/state" "$F/.claude/projects/p" \
         "$F/.codex/sessions/2026/11/01" "$F/.codex/state" "$F/bin"
cp "$REAL/.claude/scripts/lib/iterm-grid.sh" "$F/.claude/scripts/lib/"
cp "$REAL/.claude/scripts/spawn-remote-session.sh" "$REAL/.claude/scripts/iterm-grid-restore.sh" "$F/.claude/scripts/"
cp "$REAL/.claude/hooks/iterm-grid-register-codex.sh" "$REAL/.claude/hooks/iterm-grid-end-codex.sh" "$F/.claude/hooks/"
pass=0; fail=0
ok() { printf 'PASS  %s\n' "$1"; pass=$((pass+1)); }
ng() { printf 'FAIL  %s\n' "$1"; fail=$((fail+1)); }
check() { if [ "$2" = "$3" ]; then ok "$1"; else ng "$1 (got [$2], want [$3])"; fi; }

# A cwd that exists and is not a temp dir: the registry refuses throwaway cwds.
# ~/.claude/plans is Claude Code's own plans folder; create it if this machine
# has none yet so the test does not depend on it.
CWD_OK="$REAL/.claude/plans"
mkdir -p "$CWD_OK"

# ---------------------------------------------------------------- ps stub
# Table lines: pid|tty|comm|args|lstart|ppid. Understands the forms the lib uses.
cat > "$F/bin/ps" <<'EOF'
#!/bin/bash
cols=""; pid=""; tty=""
while [ $# -gt 0 ]; do
  case "$1" in
    -o) cols="$2"; shift 2 ;;
    -p) pid="$2"; shift 2 ;;
    -t) tty="$2"; shift 2 ;;
    -axo) cols="$2"; shift 2 ;;
    *) shift ;;
  esac
done
awk -F'|' -v cols="$cols" -v pid="$pid" -v tty="$tty" '
  { p=$1; t=$2; c=$3; a=$4; ls=$5; pp=$6 }
  pid != "" && p != pid { next }
  tty != "" && t != tty { next }
  { n = split(cols, cs, ","); out = ""
    for (i = 1; i <= n; i++) { k = cs[i]; sub(/=$/, "", k)
      v = (k == "pid") ? p : (k == "tty") ? t : (k == "comm") ? c : (k == "args") ? a : (k == "lstart") ? ls : (k == "ppid") ? pp : ""
      out = out (i > 1 ? " " : "") v }
    print out }' "$PS_TABLE"
EOF
chmod +x "$F/bin/ps"
export PS_TABLE="$SANDBOX/ps.table"
cat > "$PS_TABLE" <<EOF
101|ttys010|/opt/x/bin/codex|/opt/x/bin/codex Read /home/u/.claude/state/spawn-sessions/K1/instructions.md and follow it|Sun Nov  1 10:00:00 2026|100
102|??|/Applications/ChatGPT.app/Contents/MacOS/codex|/Applications/ChatGPT.app/Contents/MacOS/codex -c features.code_mode_host=true app-server|Sun Nov  1 09:00:00 2026|1
103|ttys011|/opt/x/bin/codex|/opt/x/bin/codex exec do things|Sun Nov  1 10:01:00 2026|1
104|ttys012|/home/u/.local/bin/claude|/home/u/.local/bin/claude --session-id 00000000-0000-0000-0000-000000000004|Sun Nov  1 10:02:00 2026|1
105|ttys013|/opt/x/bin/codex|/opt/x/bin/codex resume 11111111-1111-1111-1111-111111111111|Sun Nov  1 10:03:00 2026|1
106|ttys013|/usr/bin/login|/usr/bin/login -fp u|Sun Nov  1 09:59:00 2026|1
107|ttys013|-zsh|-zsh|Sun Nov  1 09:59:01 2026|106
108|ttys014|/opt/x/bin/codex|/opt/x/bin/codex -c model=x --cd /tmp/p|Sun Nov  1 10:04:00 2026|1
109|??|/opt/x/bin/codex-code-mode-host|/opt/x/bin/codex-code-mode-host|Sun Nov  1 09:00:00 2026|1
110|ttys015|/home/u/.local/bin/claude|/home/u/.local/bin/claude|Sun Nov  1 10:05:00 2026|1
111|ttys015|/opt/x/bin/codex|/opt/x/bin/codex|Sun Nov  1 10:05:01 2026|1
EOF

# ---------------------------------------------------------------- lib helpers
(
  export HOME="$F" GRID_PS="$F/bin/ps" LOG="$SANDBOX/lib.log"
  . "$F/.claude/scripts/lib/iterm-grid.sh"
  check "tty_codex_pids: native codex on its tty" "$(tty_codex_pids /dev/ttys010 | tr '\n' ' ')" "101 "
  check "tty_codex_pids: login/zsh on the tty are not counted" "$(tty_codex_pids /dev/ttys013 | tr '\n' ' ')" "105 "
  check "pid_agent: claude" "$(pid_agent 104)" "claude"
  check "pid_agent: codex" "$(pid_agent 101)" "codex"
  check "pid_agent: codex-code-mode-host is neither" "$(pid_agent 109)" ""
  check "tty_agent: claude pane" "$(tty_agent /dev/ttys012)" "claude"
  check "tty_agent: codex pane" "$(tty_agent /dev/ttys010)" "codex"
  check "tty_agent: both on one tty" "$(tty_agent /dev/ttys015)" "both"
  check "tty_agent: empty pane" "$(tty_agent /dev/ttys099)" ""
  codex_pid_is_tui 101 && ok "codex_pid_is_tui: prompt argument = TUI" || ng "codex_pid_is_tui: prompt argument = TUI"
  codex_pid_is_tui 103 && ng "codex_pid_is_tui: exec is not a TUI" || ok "codex_pid_is_tui: exec is not a TUI"
  codex_pid_is_tui 102 && ng "codex_pid_is_tui: app-server after -c k=v is not a TUI" || ok "codex_pid_is_tui: app-server after -c k=v is not a TUI"
  codex_pid_is_tui 105 && ok "codex_pid_is_tui: resume <uuid> = TUI" || ng "codex_pid_is_tui: resume <uuid> = TUI"
  codex_pid_is_tui 108 && ok "codex_pid_is_tui: options only = TUI" || ng "codex_pid_is_tui: options only = TUI"
  check "codex_tui_pids: with a tty, interactive, native only" "$(codex_tui_pids | tr '\n' ' ')" "101 105 108 111 "
  check "pid_codex_session_id: resume <uuid> from the arguments" "$(pid_codex_session_id 105)" "11111111-1111-1111-1111-111111111111"

  # registry fields
  rm -f "$GRID_REGISTRY"
  grid_reg_add s1 名前 "$CWD_OK" 1 "" tab1-slot1
  check "grid_reg_add (6 args): no agent/tty/spawnKey keys" "$(jq -r '.[0] | has("agent"), has("tty"), has("spawnKey")' "$GRID_REGISTRY" | tr '\n' ' ')" "false false false "
  grid_reg_add "pending:K1" ロン "$CWD_OK" 0 "" tab1-slot2 codex /dev/ttys010 K1
  check "grid_reg_add (9 args): agent tty spawnKey written" "$(jq -r '.[1] | .agent, .tty, .spawnKey' "$GRID_REGISTRY" | tr '\n' ' ')" "codex /dev/ttys010 K1 "
  grid_reg_set_pid "pending:K1" 101
  check "grid_reg_set_pid on a pending entry (stub lstart)" "$(jq -r '.[1].pid + " " + .[1].pidStart' "$GRID_REGISTRY")" "101 Sun Nov  1 10:00:00 2026"
  check "pid_codex_session_id: registry pid+start wins" "$(pid_codex_session_id 101)" "pending:K1"
  check "grid_reg_find_pending_codex by tty" "$(grid_reg_find_pending_codex /dev/ttys010)" "pending:K1"
  check "grid_reg_id_for_pid" "$(grid_reg_id_for_pid 101)" "pending:K1"
  grid_reg_rename_id "pending:K1" U1
  check "grid_reg_rename_id keeps pid/tty/spawnKey" "$(jq -r '.[1] | .sessionId, .pid, .tty, .spawnKey' "$GRID_REGISTRY" | tr '\n' ' ')" "U1 101 /dev/ttys010 K1 "
  check "no pending left after rename" "$(grid_reg_find_pending_codex /dev/ttys010)" ""
  grid_reg_set_field U1 transcriptPath /x/rollout.jsonl
  check "grid_reg_set_field" "$(jq -r '.[1].transcriptPath' "$GRID_REGISTRY")" "/x/rollout.jsonl"
  grid_reg_add U1 ロン "$CWD_OK" 0 "" tab1-slot2 codex
  check "re-add keeps pid/transcriptPath/spawnKey from the old entry" "$(jq -r '.[1] | .pid, .transcriptPath, .spawnKey' "$GRID_REGISTRY" | tr '\n' ' ')" "101 /x/rollout.jsonl K1 "
  check "grid_reg_entry" "$(grid_reg_entry U1 | jq -r .name)" "ロン"
  check "live_codex_session_ids (pid+start match + resume arg)" "$(live_codex_session_ids | tr '\n' ' ')" "11111111-1111-1111-1111-111111111111 U1 "
  grid_reg_remove_key K1
  check "grid_reg_remove_key removes by spawnKey" "$(jq -r 'map(.sessionId) | join(" ")' "$GRID_REGISTRY")" "s1"
  grid_reg_add "pending:K2" x "/var/folders/throwaway" 0 "" tab1-slot3 codex /dev/ttys020 K2
  check "throwaway cwd still refused for codex entries" "$(jq -r 'map(.sessionId) | join(" ")' "$GRID_REGISTRY")" "s1"

  # transcripts / names / trust
  : > "$F/.codex/sessions/2026/11/01/rollout-2026-11-01T10-00-00-U2.jsonl"
  printf '{"id":"U3","thread_name":"名前つき","updated_at":"x"}\n' > "$F/.codex/session_index.jsonl"
  check "codex_session_transcript: rollout glob" "$(codex_session_transcript U2)" "$F/.codex/sessions/2026/11/01/rollout-2026-11-01T10-00-00-U2.jsonl"
  check "codex_session_transcript: index only" "$(codex_session_transcript U3)" "index:U3"
  check "codex_session_transcript: unknown" "$(codex_session_transcript U9)" ""
  check "codex_thread_name from the index" "$(codex_thread_name U3)" "名前つき"
  printf '[projects."/x/trusted"]\ntrust_level = "trusted"\n\n[projects."/x/untrusted"]\ntrust_level = "untrusted"\n\n[other]\nk = 1\n' > "$F/.codex/config.toml"
  codex_trusted_dir /x/trusted && ok "codex_trusted_dir: trusted" || ng "codex_trusted_dir: trusted"
  codex_trusted_dir /x/untrusted && ng "codex_trusted_dir: untrusted" || ok "codex_trusted_dir: untrusted"
  codex_trusted_dir /x/other && ng "codex_trusted_dir: unlisted" || ok "codex_trusted_dir: unlisted"
  codex_trusted_dir /x/trusted/sub && ng "codex_trusted_dir: child of a trusted dir does not inherit" || ok "codex_trusted_dir: child of a trusted dir does not inherit"
  exit $fail
) ; sub=$?; fail=$((fail + sub)); pass=$((pass + 40 - sub))

# ---------------------------------------------------------------- spawn --dry-run
printf '#!/bin/bash\necho "--remote-control"\n' > "$F/bin/claude"; chmod +x "$F/bin/claude"
printf '#!/bin/bash\nexit 0\n' > "$F/bin/codex"; chmod +x "$F/bin/codex"
SP="$F/.claude/scripts/spawn-remote-session.sh"
out="$(HOME="$F" PATH="$F/bin:$PATH" /bin/bash "$SP" --agent codex --name t --dir "$CWD_OK" --prompt hi --dry-run 2>"$SANDBOX/spawn.err")"
L="$(printf '%s\n' "$out" | sed -n 's/^launcher=//p')"
[ -n "$L" ] && grep -q "^'$F/bin/codex' 'Read .*instructions.md and follow" "$L" && ok "codex launcher: codex + bootstrap prompt argument" || ng "codex launcher: codex + bootstrap prompt argument"
grep -q -- "--forget '[0-9]*-[0-9]*-t'" "$L" && ok "codex launcher: --forget <key> epilogue" || ng "codex launcher: --forget <key> epilogue"
grep -q -- '--session-id\|--remote-control' "$L" && ng "codex launcher: no claude flags" || ok "codex launcher: no claude flags"
grep -q -- '?1003l.*?1049l' "$L" && ok "codex launcher: terminal reset (mouse off) after exit" || ng "codex launcher: terminal reset (mouse off) after exit"
grep -q -- "codex-usage-bar.py' --tty \"\$(tty)\" --iterm-session" "$L" && ok "codex launcher: starts the usage-bar updater" || ng "codex launcher: starts the usage-bar updater"
awk '/codex-usage-bar.py/{u=NR} /bin\/codex. .Read/{c=NR} /kill "\$ASU_BAR_PID"/{k=NR} END{exit !(u && c && k && u<c && c<k)}' "$L" && ok "codex launcher: updater before codex, killed after" || ng "codex launcher: updater before codex, killed after"
printf '%s\n' "$out" | grep -q '^agent=codex$' && ok "dry-run prints agent=codex" || ng "dry-run prints agent=codex"
grep -q 'not a trusted project' "$SANDBOX/spawn.err" && ok "untrusted --dir warns on stderr" || ng "untrusted --dir warns on stderr"
out="$(HOME="$F" PATH="$F/bin:$PATH" /bin/bash "$SP" --name t --dir "$CWD_OK" --prompt hi --dry-run 2>/dev/null)"
L="$(printf '%s\n' "$out" | sed -n 's/^launcher=//p')"
grep -q "^'$F/bin/claude' --session-id [0-9a-f-]* --remote-control='t' --name 't' 'Read " "$L" && ok "claude launcher unchanged in shape" || ng "claude launcher unchanged in shape: $(grep claude "$L")"
grep -q -- '--forget' "$L" && ng "claude launcher has no --forget" || ok "claude launcher has no --forget"
grep -q -- '?1003l' "$L" && ng "claude launcher has no terminal reset line" || ok "claude launcher has no terminal reset line"
grep -q -- 'codex-usage-bar' "$L" && ng "claude launcher has no usage-bar updater" || ok "claude launcher has no usage-bar updater"
HOME="$F" PATH="$F/bin:$PATH" /bin/bash "$SP" --agent bogus --dry-run >/dev/null 2>&1 && ng "--agent bogus refused" || ok "--agent bogus refused"
rm -rf "$F/.claude/state/spawn-sessions"

# --resolve / --forget on a fixture registry
cat > "$F/.claude/state/grid-registry.json" <<EOF
[{"sessionId":"pending:K5","name":"","cwd":"$CWD_OK","remoteControl":false,"extraArgs":"","slot":"tab1-slot5","at":"2026-11-01T10:00:00","agent":"codex","tty":"/dev/ttys050","spawnKey":"K5"},
 {"sessionId":"U6","name":"","cwd":"$CWD_OK","remoteControl":false,"extraArgs":"","slot":"tab1-slot6","at":"2026-11-01T10:00:00","agent":"codex","tty":"/dev/ttys060","spawnKey":"K6"}]
EOF
check "--resolve prints pending" "$(HOME="$F" PATH="$F/bin:$PATH" /bin/bash "$SP" --resolve K5)" "pending"
check "--resolve prints the uuid by spawnKey" "$(HOME="$F" PATH="$F/bin:$PATH" /bin/bash "$SP" --resolve K6)" "U6"
HOME="$F" PATH="$F/bin:$PATH" /bin/bash "$SP" --forget K6 >/dev/null
check "--forget drops the entry by spawnKey" "$(jq -r 'map(.sessionId) | join(" ")' "$F/.claude/state/grid-registry.json")" "pending:K5"

# ---------------------------------------------------------------- restore --dry-run
: > "$F/.claude/projects/p/c1000000-0000-0000-0000-000000000001.jsonl"
cat > "$F/.claude/state/grid-registry.json" <<EOF
[{"sessionId":"c1000000-0000-0000-0000-000000000001","name":"クロ","cwd":"$CWD_OK","remoteControl":true,"extraArgs":"","slot":"tab1-slot1","at":"2026-11-01T09:00:00"},
 {"sessionId":"U2","name":"","cwd":"$CWD_OK","remoteControl":false,"extraArgs":"","slot":"tab1-slot2","at":"2026-11-01T09:00:00","agent":"codex","tty":"/dev/ttys020"},
 {"sessionId":"U3","name":"旧名","cwd":"$CWD_OK","remoteControl":false,"extraArgs":"","slot":"tab1-slot3","at":"2026-11-01T09:00:00","agent":"codex"},
 {"sessionId":"U9","name":"","cwd":"$CWD_OK","remoteControl":false,"extraArgs":"","slot":"tab1-slot4","at":"2026-11-01T09:00:00","agent":"codex"},
 {"sessionId":"pending:K7","name":"","cwd":"$CWD_OK","remoteControl":false,"extraArgs":"","slot":"tab1-slot7","at":"2026-11-01T09:00:00","agent":"codex","spawnKey":"K7"}]
EOF
rout="$(HOME="$F" PATH="$F/bin:$PATH" /bin/bash "$F/.claude/scripts/iterm-grid-restore.sh" --dry-run 2>&1)"
printf '%s\n' "$rout" | grep -qF 'would reopen: クロ  (was tab1-slot1, rc=true)  c1000000-0000-0000-0000-000000000001' && ok "restore dry-run: claude line unchanged" || ng "restore dry-run: claude line unchanged: $rout"
printf '%s\n' "$rout" | grep -qF 'would reopen: <unnamed>  (was tab1-slot2, rc=false, codex)  U2' && ok "restore dry-run: codex with a rollout" || ng "restore dry-run: codex with a rollout: $rout"
printf '%s\n' "$rout" | grep -qF 'would reopen: 名前つき  (was tab1-slot3, rc=false, codex)  U3' && ok "restore dry-run: index name wins" || ng "restore dry-run: index name wins: $rout"
printf '%s\n' "$rout" | grep -qF 'skip (no rollout): <unnamed> U9' && ok "restore dry-run: codex without a rollout skipped" || ng "restore dry-run: codex without a rollout skipped: $rout"
printf '%s\n' "$rout" | grep -qF 'skip (pending codex launch): <unnamed> pending:K7' && ok "restore dry-run: pending skipped" || ng "restore dry-run: pending skipped: $rout"

# ---------------------------------------------------------------- end-codex worker
# osascript stub: grid_pane_for_tty returns $OSA_PANE (set per case).
printf '#!/bin/bash\nprintf "%%s" "${OSA_PANE:-}"\n' > "$F/bin/osascript"; chmod +x "$F/bin/osascript"
sleep 300 & ALIVE=$!; PIDS_TO_KILL="$PIDS_TO_KILL $ALIVE"
ALIVE_START="$(LC_ALL=C /bin/ps -o lstart= -p "$ALIVE" | sed 's/ *$//')"
sleep 300 & DEAD=$!; DEAD_START="$(LC_ALL=C /bin/ps -o lstart= -p "$DEAD" | sed 's/ *$//')"; kill "$DEAD"; wait "$DEAD" 2>/dev/null
mkreg() {   # sessionId pid pidStart
  cat > "$F/.claude/state/grid-registry.json" <<EOF
[{"sessionId":"$1","name":"","cwd":"$CWD_OK","remoteControl":false,"extraArgs":"","slot":"tab1-slot2","at":"2026-11-01T09:00:00","agent":"codex","tty":"/dev/ttys099","pid":"$2","pidStart":"$3"},
 {"sessionId":"other","name":"","cwd":"$CWD_OK","remoteControl":true,"extraArgs":"","slot":"tab1-slot1","at":"2026-11-01T09:00:00"}]
EOF
}
END="$F/.claude/hooks/iterm-grid-end-codex.sh"
mkreg E1 "$ALIVE" "$ALIVE_START"
HOOK_INPUT='{"session_id":"E1","reason":"other"}' HOME="$F" GRID_OSASCRIPT="$F/bin/osascript" OSA_PANE="PANE1" /bin/bash "$END" __worker
check "end: pid alive (thread replaced or reconnect) → entry kept" "$(jq -r 'map(.sessionId) | join(" ")' "$F/.claude/state/grid-registry.json")" "E1 other"
mkreg E2 "$DEAD" "$DEAD_START"
HOOK_INPUT='{"session_id":"E2","reason":"other"}' HOME="$F" GRID_OSASCRIPT="$F/bin/osascript" OSA_PANE="" /bin/bash "$END" __worker
check "end: pid gone and no pane (iTerm2 gone) → entry kept" "$(jq -r 'map(.sessionId) | join(" ")' "$F/.claude/state/grid-registry.json")" "E2 other"
HOOK_INPUT='{"session_id":"E2","reason":"other"}' HOME="$F" GRID_OSASCRIPT="$F/bin/osascript" OSA_PANE="PANE1" /bin/bash "$END" __worker
check "end: pid gone and pane present (deliberate exit) → entry removed" "$(jq -r 'map(.sessionId) | join(" ")' "$F/.claude/state/grid-registry.json")" "other"
HOOK_INPUT='{"session_id":"nope","reason":"other"}' HOME="$F" GRID_OSASCRIPT="$F/bin/osascript" OSA_PANE="PANE1" /bin/bash "$END" __worker
check "end: unknown session → nothing happens" "$(jq -r 'map(.sessionId) | join(" ")' "$F/.claude/state/grid-registry.json")" "other"
mkreg E3 "$DEAD" "$DEAD_START"
t0=$(date +%s); printf '{"session_id":"E3"}' | HOME="$F" GRID_OSASCRIPT="$F/bin/osascript" OSA_PANE="PANE1" /bin/bash "$END" >/dev/null 2>&1; t1=$(date +%s)
[ $((t1 - t0)) -le 1 ] && ok "end: foreground returns within 1s (detached worker)" || ng "end: foreground returns within 1s (took $((t1 - t0))s)"
sleep 2.5
check "end: detached worker did the work" "$(jq -r 'map(.sessionId) | join(" ")' "$F/.claude/state/grid-registry.json")" "other"
grep -q 'end E3' "$F/.codex/state/iterm-grid-codex.log" && ok "end: worker logs under HOOK_STATE_DIR default (~/.codex/state)" || ng "end: worker logs under ~/.codex/state"

# ---------------------------------------------------------------- register-codex worker (real pty)
# A fake "codex" (comm ends in /codex) on a pty, with TUI-like args. A copy of
# /bin/bash or /bin/sleep is SIGKILLed by macOS (moved platform binary), so a
# tiny C program is compiled instead; script(1) needs a tty on its own stdin,
# so the pty comes from pty.fork().
cat > "$F/bin/ptyrun.py" <<'EOF'
import os, pty, sys, time
pid, fd = pty.fork()
if pid == 0:
    os.chdir(sys.argv[1])
    os.execv(sys.argv[2], sys.argv[2:])
while True:   # keep the pty master open until the child exits
    try:
        w, _ = os.waitpid(pid, os.WNOHANG)
    except ChildProcessError:
        break
    if w:
        break
    time.sleep(0.2)
EOF
rm -f "$F/bin/codex"
printf '#include <unistd.h>\nint main(void){for(;;)sleep(1);return 0;}\n' > "$SANDBOX/idle.c"
cc -o "$F/bin/codex" "$SANDBOX/idle.c" 2>/dev/null || echo "NOTE  cc unavailable: pty fixture will fail"
REG="$F/.claude/hooks/iterm-grid-register-codex.sh"
KEY="20261101-000000-igc"
/usr/bin/python3 "$F/bin/ptyrun.py" "$CWD_OK" "$F/bin/codex" "Read $F/.claude/state/spawn-sessions/$KEY/instructions.md and follow the instructions in it." </dev/null >/dev/null 2>&1 &
PIDS_TO_KILL="$PIDS_TO_KILL $!"
sleep 1
TUIPID="$(/bin/ps -axo pid=,args= | awk -v k="spawn-sessions/$KEY/" -v b="$F/bin/codex" 'index($0, k) && index($2, b) {print $1; exit}')"
PIDS_TO_KILL="$PIDS_TO_KILL $TUIPID"
TUITTY="$(/bin/ps -o tty= -p "$TUIPID" 2>/dev/null | tr -d ' ')"
if [ -n "$TUIPID" ] && [ -n "$TUITTY" ] && [ "$TUITTY" != "??" ]; then
  ok "pty fixture: fake codex TUI has a tty ($TUITTY)"
  RL="$F/.codex/sessions/2026/11/01/rollout-2026-11-01T10-00-00-S1.jsonl"
  printf '{"type":"session_meta","payload":{"id":"S1","cwd":"%s","originator":"codex_cli_rs"}}\n{"type":"response_item","payload":{"role":"user","content":[{"text":"Read %s/.claude/state/spawn-sessions/%s/instructions.md and follow"}]}}\n' "$CWD_OK" "$F" "$KEY" > "$RL"
  cat > "$F/.claude/state/grid-registry.json" <<EOF
[{"sessionId":"pending:$KEY","name":"ロン","cwd":"$CWD_OK","remoteControl":false,"extraArgs":"","slot":"tab1-slot2","at":"2026-11-01T09:00:00","agent":"codex","tty":"/dev/$TUITTY","spawnKey":"$KEY"}]
EOF
  HOOK_INPUT="$(jq -nc --arg c "$CWD_OK" --arg t "$RL" '{session_id:"S1",cwd:$c,source:"startup",transcript_path:$t,hook_event_name:"SessionStart"}')" \
    HOME="$F" GRID_OSASCRIPT="$F/bin/osascript" OSA_PANE="" /bin/bash "$REG" __worker ""
  check "register L2: pending → uuid, pid and tty recorded" "$(jq -r '.[0] | .sessionId, .pid, .tty, .spawnKey, .name' "$F/.claude/state/grid-registry.json" | tr '\n' ' ')" "S1 $TUIPID /dev/$TUITTY $KEY ロン "
  check "register L2: transcriptPath saved" "$(jq -r '.[0].transcriptPath' "$F/.claude/state/grid-registry.json")" "$RL"
  grep -q 'registered S1 via L2' "$F/.codex/state/iterm-grid-codex.log" && ok "register L2: logged" || ng "register L2: logged"
  # A daemon reconnect: SessionStart(resume) for the same id while the pid lives → kept as is
  HOOK_INPUT="$(jq -nc --arg c "$CWD_OK" --arg t "$RL" '{session_id:"S1",cwd:$c,source:"resume",transcript_path:$t}')" \
    HOME="$F" GRID_OSASCRIPT="$F/bin/osascript" /bin/bash "$REG" __worker ""
  check "register: same id with a live pid (reconnect) → kept" "$(jq -r '.[0] | .sessionId, .pid' "$F/.claude/state/grid-registry.json" | tr '\n' ' ')" "S1 $TUIPID "
  grep -q 'kept S1: already registered' "$F/.codex/state/iterm-grid-codex.log" && ok "register: reconnect logged as kept" || ng "register: reconnect logged as kept"
  # Desktop thread: skipped
  RL2="$F/.codex/sessions/2026/11/01/rollout-2026-11-01T10-00-00-S2.jsonl"
  printf '{"type":"session_meta","payload":{"id":"S2","originator":"Codex Desktop"}}\n' > "$RL2"
  HOOK_INPUT="$(jq -nc --arg c "$CWD_OK" --arg t "$RL2" '{session_id:"S2",cwd:$c,source:"startup",transcript_path:$t}')" \
    HOME="$F" GRID_OSASCRIPT="$F/bin/osascript" /bin/bash "$REG" __worker ""
  check "register: Codex Desktop originator not registered" "$(jq -r 'map(.sessionId) | join(" ")' "$F/.claude/state/grid-registry.json")" "S1"
  # compact: nothing
  HOOK_INPUT="$(jq -nc --arg c "$CWD_OK" --arg t "$RL" '{session_id:"S3",cwd:$c,source:"compact",transcript_path:$t}')" \
    HOME="$F" GRID_OSASCRIPT="$F/bin/osascript" /bin/bash "$REG" __worker ""
  check "register: source=compact does nothing" "$(jq -r 'map(.sessionId) | join(" ")' "$F/.claude/state/grid-registry.json")" "S1"
  # /new on the same TUI: the registered pid now carries a new thread id → renamed
  RL4="$F/.codex/sessions/2026/11/01/rollout-2026-11-01T10-00-00-S4.jsonl"
  printf '{"type":"session_meta","payload":{"id":"S4","originator":"codex_cli_rs"}}\n' > "$RL4"
  HOOK_INPUT="$(jq -nc --arg c "$CWD_OK" --arg t "$RL4" '{session_id:"S4",cwd:$c,source:"clear",transcript_path:$t}')" \
    HOME="$F" GRID_OSASCRIPT="$F/bin/osascript" /bin/bash "$REG" __worker "$TUIPID"
  check "register L1 after /new: same pid, entry renamed to the new id" "$(jq -r '.[] | .sessionId + " " + .pid' "$F/.claude/state/grid-registry.json" | tr '\n' ' ')" "S4 $TUIPID "
  # L4: a second, unregistered TUI in a cwd of its own, no key, not resumed
  mkdir -p "$REAL/.claude/state/igc-l4-cwd"
  /usr/bin/python3 "$F/bin/ptyrun.py" "$REAL/.claude/state/igc-l4-cwd" "$F/bin/codex" plain-start </dev/null >/dev/null 2>&1 &
  PIDS_TO_KILL="$PIDS_TO_KILL $!"
  sleep 1
  TUI2="$(/bin/ps -axo pid=,args= | awk -v b="$F/bin/codex" '$2 == b && index($0, "plain-start") {print $1; exit}')"
  PIDS_TO_KILL="$PIDS_TO_KILL $TUI2"
  RL5="$F/.codex/sessions/2026/11/01/rollout-2026-11-01T10-00-00-S5.jsonl"
  printf '{"type":"session_meta","payload":{"id":"S5","originator":"codex_cli_rs"}}\n' > "$RL5"
  # The only spawn-sessions/ TUI (TUIPID) is registered by now, so L2 cannot
  # hit and must not wait its 10s (otherwise a hand-started codex would be
  # registered late and codex-usage-bar.py would miss its first turn).
  # Note: a real, still-unregistered spawn-remote codex on this machine would
  # (correctly) make the hook wait here.
  t0=$(date +%s)
  HOOK_INPUT="$(jq -nc --arg c "$REAL/.claude/state/igc-l4-cwd" --arg t "$RL5" '{session_id:"S5",cwd:$c,source:"startup",transcript_path:$t}')" \
    HOME="$F" GRID_OSASCRIPT="$F/bin/osascript" /bin/bash "$REG" __worker ""
  t1=$(date +%s)
  check "register L4: the single unregistered TUI with that cwd" "$(jq -r '.[] | select(.sessionId == "S5") | .pid' "$F/.claude/state/grid-registry.json")" "$TUI2"
  [ $((t1 - t0)) -le 3 ] && ok "register L4: no spawn-sessions TUI unregistered → no L2 wait (≤3s)" || ng "register L4: no L2 wait (took $((t1 - t0))s, want ≤3s)"
  # No transcript_path at all: neither the originator nor the L2 wait applies.
  t0=$(date +%s)
  HOOK_INPUT="$(jq -nc '{session_id:"S8",cwd:"/nonexistent/cwd",source:"startup"}')" \
    HOME="$F" GRID_OSASCRIPT="$F/bin/osascript" /bin/bash "$REG" __worker ""
  t1=$(date +%s)
  [ $((t1 - t0)) -le 2 ] && ok "register: no transcript_path → resolved without waiting (≤2s)" || ng "register: no transcript_path → no wait (took $((t1 - t0))s, want ≤2s)"
  grep -q 'unresolved S8' "$F/.codex/state/iterm-grid-codex.log" && ok "register: no transcript_path → unresolved logged" || ng "register: no transcript_path → unresolved logged"
  # An unregistered spawn-remote TUI whose bootstrap prompt reaches the rollout
  # late: L2 still waits for it and wins (not L4, even though the cwd matches).
  KEY2="20261101-000002-igc"
  /usr/bin/python3 "$F/bin/ptyrun.py" "$REAL/.claude/state/igc-l4-cwd" "$F/bin/codex" "Read $F/.claude/state/spawn-sessions/$KEY2/instructions.md and follow the instructions in it." </dev/null >/dev/null 2>&1 &
  PIDS_TO_KILL="$PIDS_TO_KILL $!"
  sleep 1
  TUI3="$(/bin/ps -axo pid=,args= | awk -v k="spawn-sessions/$KEY2/" -v b="$F/bin/codex" 'index($0, k) && index($2, b) {print $1; exit}')"
  PIDS_TO_KILL="$PIDS_TO_KILL $TUI3"
  TUI3TTY="$(/bin/ps -o tty= -p "$TUI3" 2>/dev/null | tr -d ' ')"
  tmpreg="$(jq --arg c "$REAL/.claude/state/igc-l4-cwd" --arg t "/dev/$TUI3TTY" --arg k "$KEY2" \
    '. + [{sessionId:("pending:" + $k),name:"",cwd:$c,remoteControl:false,extraArgs:"",slot:"tab1-slot3",at:"2026-11-01T09:00:00",agent:"codex",tty:$t,spawnKey:$k}]' \
    "$F/.claude/state/grid-registry.json")" && printf '%s\n' "$tmpreg" > "$F/.claude/state/grid-registry.json"
  RL7="$F/.codex/sessions/2026/11/01/rollout-2026-11-01T10-00-00-S7.jsonl"
  printf '{"type":"session_meta","payload":{"id":"S7","originator":"codex_cli_rs"}}\n' > "$RL7"
  ( sleep 2; printf '{"type":"response_item","payload":{"role":"user","content":[{"text":"Read %s/.claude/state/spawn-sessions/%s/instructions.md and follow"}]}}\n' "$F" "$KEY2" >> "$RL7" ) & LATE=$!
  HOOK_INPUT="$(jq -nc --arg c "$REAL/.claude/state/igc-l4-cwd" --arg t "$RL7" '{session_id:"S7",cwd:$c,source:"startup",transcript_path:$t}')" \
    HOME="$F" GRID_OSASCRIPT="$F/bin/osascript" /bin/bash "$REG" __worker ""
  wait "$LATE" 2>/dev/null
  check "register L2 (late prompt): pending → uuid on the spawn TUI" "$(jq -r '.[] | select(.sessionId == "S7") | .pid + " " + .spawnKey' "$F/.claude/state/grid-registry.json")" "$TUI3 $KEY2"
  grep -q "registered S7 via L2:$KEY2" "$F/.codex/state/iterm-grid-codex.log" && ok "register L2 (late prompt): logged via L2" || ng "register L2 (late prompt): logged via L2"
  # no candidate at all → nothing registered
  HOOK_INPUT="$(jq -nc --arg c "/nonexistent/cwd" --arg t "$RL5" '{session_id:"S6",cwd:$c,source:"startup",transcript_path:$t}')" \
    HOME="$F" GRID_OSASCRIPT="$F/bin/osascript" /bin/bash "$REG" __worker ""
  jq -e 'any(.[]; .sessionId == "S6")' "$F/.claude/state/grid-registry.json" >/dev/null 2>&1 && ng "register: no candidate → not registered" || ok "register: no candidate → not registered"
  grep -q 'unresolved S6' "$F/.codex/state/iterm-grid-codex.log" && ok "register: unresolved logged" || ng "register: unresolved logged"
  rmdir "$REAL/.claude/state/igc-l4-cwd" 2>/dev/null
else
  ng "pty fixture: could not start a fake codex TUI on a pty (script(1))"
fi

echo "--- pass=$pass fail=$fail"
[ "$fail" -eq 0 ]
