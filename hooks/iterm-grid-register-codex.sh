#!/usr/bin/env bash
# Codex SessionStart hook (wired through ~/.codex/hooks/run.sh, advisory):
# record a Codex TUI that runs in an iTerm2 grid pane in the shared grid
# registry (~/.claude/state/grid-registry.json), so --close / /end-session /
# iterm-grid-restore.sh can find it, and so a `pending:<key>` entry written by
# spawn-remote-session.sh learns its real thread id.
#
# Codex TUIs are clients of a shared daemon, so this hook may run in the
# daemon, not under the TUI. The pane's process is found by layered
# correlation: L1 our own parent chain → L2 the spawn-remote bootstrap prompt
# (spawn-sessions/<key>/instructions.md) in the rollout and in the TUI's
# arguments → L3 `resume <id>` in the arguments → L4 the single unregistered
# TUI with the same cwd. Nothing is registered when no layer decides: a codex
# entry without a pid would make the restore reopen a session that is still
# running. Threads of ChatGPT.app / the VS Code extension (they run the same
# hooks.json) are skipped by the rollout's originator.
# Never blocks: exits 0 at once; the work runs fully detached.
# Log: $HOOK_STATE_DIR/iterm-grid-codex.log (run.sh sets ~/.codex/state).

command -v jq >/dev/null 2>&1 || PATH="/opt/homebrew/bin:/usr/bin:/bin:$PATH"
STATE_DIR="${HOOK_STATE_DIR:-$HOME/.codex/state}"
mkdir -p "$STATE_DIR" 2>/dev/null
LOG="$STATE_DIR/iterm-grid-codex.log"
log() { printf '[%s] %s\n' "$(date '+%F %T')" "$*" >> "$LOG" 2>/dev/null || true; }
. "$HOME/.claude/scripts/lib/iterm-grid.sh" 2>>"$LOG" || exit 0

if [[ "${1:-}" != "__worker" ]]; then
  INPUT="$(cat 2>/dev/null || true)"
  # L1 candidate: a native codex with a tty in our own parent chain (the hook
  # ran under the TUI itself, e.g. --no-daemon).
  CPID=""; p=$$
  for _ in 1 2 3 4 5 6 7 8; do
    p="$("$GRID_PS" -o ppid= -p "$p" 2>/dev/null | tr -d ' ')"
    [[ -n "$p" && "$p" != 1 ]] || break
    if [[ "$(pid_agent "$p")" == codex ]]; then
      t="$("$GRID_PS" -o tty= -p "$p" 2>/dev/null | tr -d ' ')"
      case "$t" in ''|'?'|'??') ;; *) CPID="$p" ;; esac
      break
    fi
  done
  HOOK_INPUT="$INPUT" GRID_DETACH_LOG="$LOG" grid_detach /bin/bash "$0" __worker "$CPID"
  exit 0
fi

# ------------------------------------------------------------ detached worker
INPUT="${HOOK_INPUT:-}"; L1PID="${2:-}"
SID="$(printf '%s' "$INPUT" | jq -r '.session_id // empty' 2>/dev/null)"
CWD="$(printf '%s' "$INPUT" | jq -r '.cwd // empty' 2>/dev/null)"
SRC="$(printf '%s' "$INPUT" | jq -r '.source // empty' 2>/dev/null)"
TP="$(printf '%s' "$INPUT" | jq -r '.transcript_path // empty' 2>/dev/null)"
[[ -n "$SID" ]] || exit 0
[[ "$SRC" == compact ]] && exit 0

# Originator of the thread: skip what is not the CLI's (ChatGPT.app writes
# "Codex Desktop"). The rollout may appear a moment after the hook fires.
orig=""
for _ in 1 2 3 4 5 6; do
  [[ -n "$TP" ]] || break   # no rollout path: nothing to wait for
  if [[ -s "$TP" ]]; then
    orig="$(head -1 "$TP" 2>/dev/null | jq -r '.payload.originator // empty' 2>/dev/null)"; break
  fi
  sleep 0.5
done
case "$orig" in
  *Desktop*|*desktop*|*"VS Code"*|*vscode*|*VSCode*) log "skip $SID: originator=[$orig]"; exit 0 ;;
esac

# Already registered with a live process: a daemon reconnect's
# SessionStart(resume) for the same id, or a repeated hook. Nothing to resolve.
entry="$(grid_reg_entry "$SID")"
if [[ -n "$entry" ]]; then
  epid="$(printf '%s' "$entry" | jq -r '.pid // ""')"
  epst="$(printf '%s' "$entry" | jq -r '.pidStart // ""')"
  if [[ -n "$epid" && -n "$epst" && "$(pid_start "$epid")" == "$epst" ]]; then
    [[ -n "$TP" ]] && grid_reg_set_field "$SID" transcriptPath "$TP"
    log "kept $SID: already registered with live pid $epid (source=$SRC)"
    exit 0
  fi
fi

pid=""; how=""
# L1: the hook ran under the TUI.
if [[ -n "$L1PID" ]] && codex_pid_is_tui "$L1PID"; then pid="$L1PID"; how=L1; fi
# L2: a spawn-remote launch — the bootstrap prompt names spawn-sessions/<key>/instructions.md.
# Wait for that prompt only when L2 can hit: a rollout to read, and an
# unregistered TUI whose arguments carry spawn-sessions/. A hand-started or
# promptless (⌥⌘X) codex has no such argument; waiting the full 10s there held
# its registration — and the transcriptPath codex-usage-bar.py follows — past
# a short first turn (2026-11-04).
l2=""
if [[ -z "$pid" && "$SRC" != resume && -n "$TP" ]]; then
  for c in $(codex_tui_pids); do
    [[ -n "$(grid_reg_id_for_pid "$c")" ]] && continue
    if "$GRID_PS" -o args= -p "$c" 2>/dev/null | grep -qF 'spawn-sessions/'; then l2=1; break; fi
  done
fi
if [[ -n "$l2" ]]; then
  key=""
  for _ in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20; do   # up to 10s for the first user message
    if [[ -n "$TP" && -s "$TP" ]]; then
      key="$(head -200 "$TP" 2>/dev/null | grep -oE 'spawn-sessions/[A-Za-z0-9._-]+/instructions\.md' | head -1 | sed -E 's#spawn-sessions/([^/]+)/.*#\1#')"
    fi
    [[ -n "$key" ]] && break
    sleep 0.5
  done
  if [[ -n "$key" ]]; then
    for c in $(codex_tui_pids); do
      if "$GRID_PS" -o args= -p "$c" 2>/dev/null | grep -qF "spawn-sessions/$key/"; then pid="$c"; how="L2:$key"; break; fi
    done
  fi
fi
# L3: resumed / forked with an explicit id.
if [[ -z "$pid" ]]; then
  for c in $(codex_tui_pids); do
    if "$GRID_PS" -o args= -p "$c" 2>/dev/null | grep -qE "[[:space:]](resume|fork)[[:space:]]+$SID([[:space:]]|\$)"; then pid="$c"; how=L3; break; fi
  done
fi
# L4: exactly one unregistered TUI whose cwd matches.
if [[ -z "$pid" ]]; then
  cands=""
  for c in $(codex_tui_pids); do
    [[ -n "$(grid_reg_id_for_pid "$c")" ]] && continue
    [[ "$(pid_cwd "$c")" == "$CWD" ]] || continue
    cands="$cands $c"
  done
  set -- $cands
  [[ $# -eq 1 ]] && { pid="$1"; how=L4; }
fi
if [[ -z "$pid" ]]; then
  log "unresolved $SID source=$SRC cwd=[$CWD] originator=[$orig] l1=[$L1PID] tuis=[$(codex_tui_pids | tr '\n' ' ')]"
  exit 0
fi

tty="$("$GRID_PS" -o tty= -p "$pid" 2>/dev/null | tr -d ' ')"
case "$tty" in ''|'?'|'??') log "no tty for pid $pid ($SID)"; exit 0 ;; esac
tty="/dev/$tty"
if grid_cwd_is_throwaway "$CWD"; then log "skip $SID: throwaway cwd $CWD"; exit 0; fi

pending="$(grid_reg_find_pending_codex "$tty")"
old="$(grid_reg_id_for_pid "$pid")"
if [[ -n "$pending" ]]; then
  grid_reg_rename_id "$pending" "$SID"; what="pending→uuid"
elif [[ -n "$(grid_reg_entry "$SID")" ]]; then
  what="existing"
elif [[ -n "$old" && "$old" != "$SID" ]]; then
  grid_reg_rename_id "$old" "$SID"; what="renamed from $old"
else
  slot="$(grid_slot_for_tty "$tty")"
  grid_reg_add "$SID" "" "${CWD:-$HOME}" 0 "" "$slot" codex "$tty" ""; what="new slot=[$slot]"
fi
grid_reg_set_pid "$SID" "$pid"
grid_reg_set_field "$SID" tty "$tty"
[[ -n "$TP" ]] && grid_reg_set_field "$SID" transcriptPath "$TP"
log "registered $SID via $how pid=$pid tty=$tty source=$SRC originator=[$orig] $what"
exit 0
