#!/usr/bin/env bash
# Codex SessionEnd hook (through ~/.codex/hooks/run.sh, advisory, timeout 3s):
# when a Codex TUI in the grid ends on purpose (/quit, /exit), forget it in the
# grid registry and leave its pane as a clean empty slot — but KEEP the entry
# when the pane is gone (iTerm2 died, or this is the daemon's 30-minute idle
# SessionEnd after a crash), so iterm-grid-restore.sh can reopen it.
# spawn-remote-session.sh's launcher already runs `--forget` after a normal
# exit; this hook covers hand-started TUIs and is harmless when both run.
# Never blocks: returns at once and works detached.

command -v jq >/dev/null 2>&1 || PATH="/opt/homebrew/bin:/usr/bin:/bin:$PATH"
STATE_DIR="${HOOK_STATE_DIR:-$HOME/.codex/state}"
mkdir -p "$STATE_DIR" 2>/dev/null
LOG="$STATE_DIR/iterm-grid-codex.log"
log() { printf '[%s] %s\n' "$(date '+%F %T')" "$*" >> "$LOG" 2>/dev/null || true; }
. "$HOME/.claude/scripts/lib/iterm-grid.sh" 2>>"$LOG" || exit 0

if [[ "${1:-}" != "__worker" ]]; then
  INPUT="$(cat 2>/dev/null || true)"
  HOOK_INPUT="$INPUT" GRID_DETACH_LOG="$LOG" grid_detach /bin/bash "$0" __worker
  exit 0
fi

# ------------------------------------------------------------ detached worker
INPUT="${HOOK_INPUT:-}"
SID="$(printf '%s' "$INPUT" | jq -r '.session_id // empty' 2>/dev/null)"
[[ -n "$SID" ]] || exit 0
entry="$(grid_reg_entry "$SID")"
[[ -n "$entry" ]] || exit 0
[[ "$(printf '%s' "$entry" | jq -r '.agent // ""')" == codex ]] || exit 0
pid="$(printf '%s' "$entry" | jq -r '.pid // ""')"
pst="$(printf '%s' "$entry" | jq -r '.pidStart // ""')"
tty="$(printf '%s' "$entry" | jq -r '.tty // ""')"
sleep 1
# The TUI process is still there: either /new replaced the thread (the next
# SessionStart renames the entry by pid), or the TUI just reconnected to the
# daemon — that fires SessionEnd + SessionStart(resume) for the SAME id
# (seen 2026-11-01, 13s into a session). Keep the entry either way; dropping it
# here lost the registration on every reconnect.
if [[ -n "$pid" && -n "$pst" && "$(pid_start "$pid")" == "$pst" ]]; then
  log "end $SID: pid $pid still runs (thread replaced or daemon reconnect) → entry kept, pane kept"
  exit 0
fi
pane=""
[[ -n "$tty" ]] && pane="$(grid_pane_for_tty "$tty")"
if [[ -z "$pane" ]]; then
  log "end $SID: no pane for tty [$tty] (iTerm2 gone or idle timeout) → entry kept for restore"
  exit 0
fi
grid_reg_remove "$SID"
waited=0
while [[ "$waited" -lt 20 ]]; do   # up to 10s for the TUI to leave the tty
  [[ -z "$(tty_codex_pids "$tty")" ]] && break
  sleep 0.5; waited=$((waited + 1))
done
if [[ -z "$(tty_agent_pids "$tty")" ]]; then
  tty_clear_orphans "$tty"
  sleep 0.3
  grid_clear_pane "$pane" "$tty"
fi
log "end $SID: deliberate exit → entry removed, pane $pane cleared (waited ${waited}x0.5s)"
exit 0
