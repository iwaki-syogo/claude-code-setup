#!/usr/bin/env bash
# Close the host Terminal.app window when a Claude Code session ends via /exit.
# In iTerm2 the pane is kept as an empty grid slot; only leftovers are cleared.
# Safe-by-default: skips when not Apple_Terminal / iTerm.app, when reason is
# /clear, when TTY is unknown, or when no window/pane matches the current TTY.

set -uo pipefail

# PATH augmentation — GUI-launched Claude Code does not inherit ~/.zshrc.
case ":${PATH:-}:" in
  *:/opt/homebrew/bin:*) ;;
  *) PATH="${PATH:+${PATH}:}/opt/homebrew/bin" ;;
esac
case ":${PATH:-}:" in
  *:/usr/local/bin:*) ;;
  *) PATH="${PATH:+${PATH}:}/usr/local/bin" ;;
esac
export PATH

LOG_FILE="$HOME/.claude/state/session-end-close-terminal.log"
mkdir -p "$(dirname "$LOG_FILE")" 2>/dev/null || true

log() {
  printf '[%s] %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*" >> "$LOG_FILE" 2>/dev/null || true
}

# Read SessionEnd payload from stdin (non-blocking-ish; SessionEnd always provides JSON).
INPUT="$(cat 2>/dev/null || true)"
REASON="$(printf '%s' "$INPUT" | jq -r '.reason // empty' 2>/dev/null || true)"

# 1) Only act inside Apple Terminal or iTerm2. Skip VS Code integrated terminal, tmux-launched, etc.
#    In iTerm2 only the session's own pane is closed, never the shared window.
HOST="${TERM_PROGRAM:-}"
if [[ "$HOST" != "Apple_Terminal" && "$HOST" != "iTerm.app" ]]; then
  log "skip: TERM_PROGRAM='${HOST}' reason='${REASON}'"
  exit 0
fi

# 2) Only act on real user exit. /clear must not close the window — but the
#    conversation it ends is over, so drop it from the iTerm2 grid registry.
case "$REASON" in
  logout|prompt_input_exit|exit) ;;
  clear)
    CSID="$(printf '%s' "$INPUT" | jq -r '.session_id // empty' 2>/dev/null || true)"
    if [[ -n "$CSID" ]] && LOG="$LOG_FILE" . "$HOME/.claude/scripts/lib/iterm-grid.sh" 2>>"$LOG_FILE"; then
      LOG="$LOG_FILE" grid_reg_remove "$CSID" && log "registry removed $CSID (clear)"
    fi
    exit 0
    ;;
  *)
    log "skip: reason='${REASON}' not a user-exit"
    exit 0
    ;;
esac

# 3) Need a real TTY to match the Terminal tab / iTerm2 session.
#    `tty` reads stdin per POSIX, but Claude Code pipes JSON into hook stdin,
#    so a bare `tty` always reports "not a tty". The hook process and its
#    immediate parent (zsh) also report "??" because Claude Code detaches
#    them from the controlling terminal. The real tty lives a few hops up
#    the parent chain (claude → login zsh → login → Terminal.app / iTerm2), so walk
#    the chain and grab the first non-"??" tty.
CURRENT_TTY=""
walk_pid=$$
for _ in 1 2 3 4 5 6 7 8; do
  read -r walk_ppid walk_tty < <(ps -p "$walk_pid" -o ppid=,tty= 2>/dev/null || echo "")
  if [[ -n "$walk_tty" && "$walk_tty" != "?" && "$walk_tty" != "??" ]]; then
    CURRENT_TTY="/dev/$walk_tty"
    break
  fi
  [[ -z "$walk_ppid" || "$walk_ppid" == "0" || "$walk_ppid" == "1" ]] && break
  walk_pid="$walk_ppid"
done
if [[ -z "$CURRENT_TTY" ]]; then
  log "skip: no tty (walked parent chain)"
  exit 0
fi

TTY_BASENAME="$(/usr/bin/basename "$CURRENT_TTY")"
log "arm: reason='${REASON}' tty='${CURRENT_TTY}' (basename=${TTY_BASENAME})"

# A deliberate exit: forget the session in the iTerm2 grid registry so
# iterm-grid-restore.sh does not reopen it.
CSID="$(printf '%s' "$INPUT" | jq -r '.session_id // empty' 2>/dev/null || true)"
if [[ -n "$CSID" ]] && LOG="$LOG_FILE" . "$HOME/.claude/scripts/lib/iterm-grid.sh" 2>>"$LOG_FILE"; then
  LOG="$LOG_FILE" grid_reg_remove "$CSID" && log "registry removed $CSID"
fi

# 4) Detach and let Claude Code finish exiting first, then:
#    (a) kill remaining processes on the tty so Terminal.app does NOT show the
#        "プロセスがまだアクティブです / Closing this window will terminate ..."
#        confirmation sheet. `close ... saving no` only bypasses the document-save
#        dialog, not the active-process sheet.
#    (b) close just the matching Terminal window / iTerm2 session (pane).
(
  # iTerm2: remember the session id NOW. Once the shell is gone `tty of s`
  # can read empty and a tty match would miss the pane.
  SID=""
  if [[ "$HOST" == "iTerm.app" ]]; then
    SID="$(/usr/bin/osascript 2>>"$LOG_FILE" <<APPLESCRIPT
tell application "iTerm"
  repeat with w in windows
    repeat with t in tabs of w
      repeat with s in sessions of t
        if (tty of s as text) is equal to "$CURRENT_TTY" then return (id of s as text)
      end repeat
    end repeat
  end repeat
  return ""
end tell
APPLESCRIPT
)"
    SID="$(printf '%s' "$SID" | tr -d '[:space:]')"
  fi
  # claude is already on its way out. Give it time to archive the transcript
  # and deregister Remote Control before anything is killed: a KILL that lands
  # first leaves the session listed as "offline" on claude.ai.
  waited=0
  while [[ "$waited" -lt 30 ]]; do   # 30 x 0.5s = 15s
    [[ -z "$(/bin/ps -t "$TTY_BASENAME" -o pid=,comm= 2>/dev/null | awk '$2 ~ /\/claude$|^claude$/')" ]] && break
    sleep 0.5; waited=$((waited + 1))
  done
  log "close: claude gone=$([[ "$waited" -lt 30 ]] && echo yes || echo no) after ${waited}x0.5s host=${HOST} session=[${SID}]"
  # iTerm2: keep login + shell so the pane stays as an empty slot of the 4x2
  # grid (design choice 2026-10-02); only clear out other leftovers.
  if [[ "$HOST" == "iTerm.app" ]]; then
    PIDS="$(/bin/ps -t "$TTY_BASENAME" -o pid=,comm= 2>/dev/null | awk '$2 !~ /^(\/usr\/bin\/login|login|-?zsh|-?bash|\/bin\/zsh|\/bin\/bash)$/ {print $1}' | tr '\n' ' ')"
    [[ -n "${PIDS// /}" ]] && kill -HUP $PIDS 2>/dev/null || true
    sleep 0.3
    PIDS="$(/bin/ps -t "$TTY_BASENAME" -o pid=,comm= 2>/dev/null | awk '$2 !~ /^(\/usr\/bin\/login|login|-?zsh|-?bash|\/bin\/zsh|\/bin\/bash)$/ {print $1}' | tr '\n' ' ')"
    [[ -n "${PIDS// /}" ]] && kill -KILL $PIDS 2>/dev/null || true
    # Wipe claude's leftovers so the pane is a clean shell (design choice 2026-10-02).
    sleep 0.5
    if [[ -n "$SID" ]] && LOG="$LOG_FILE" . "$HOME/.claude/scripts/lib/iterm-grid.sh" 2>>"$LOG_FILE"; then
      LOG="$LOG_FILE" grid_clear_pane "$SID" "$CURRENT_TTY"
    fi
    exit 0
  fi
  # Terminal.app: SIGHUP whatever is left on the tty (login shell + descendants)
  # and SIGKILL survivors. macOS `pkill -t ttysNNN` matches nothing (see
  # remote-end-session.sh), so enumerate with `ps -t` and kill by pid.
  PIDS="$(/bin/ps -t "$TTY_BASENAME" -o pid= 2>/dev/null | tr -d ' ' | tr '\n' ' ')"
  [[ -n "${PIDS// /}" ]] && kill -HUP $PIDS 2>/dev/null || true
  sleep 0.15
  PIDS="$(/bin/ps -t "$TTY_BASENAME" -o pid= 2>/dev/null | tr -d ' ' | tr '\n' ' ')"
  [[ -n "${PIDS// /}" ]] && kill -KILL $PIDS 2>/dev/null || true
  sleep 0.05
  if [[ "$HOST" == "iTerm.app" ]]; then
    # The pane usually disappears once its shell is gone; close it if it stayed.
    sleep 0.5
    [[ -n "$SID" ]] && /usr/bin/osascript <<APPLESCRIPT 2>>"$LOG_FILE"
tell application "iTerm"
  repeat with w in windows
    repeat with t in tabs of w
      repeat with s in sessions of t
        if (id of s as text) is equal to "$SID" then
          tell s to close
          return
        end if
      end repeat
    end repeat
  end repeat
end tell
APPLESCRIPT
    exit 0
  fi
  /usr/bin/osascript <<APPLESCRIPT 2>>"$LOG_FILE"
tell application "Terminal"
  repeat with w in windows
    repeat with t in tabs of w
      try
        if (tty of t as text) is equal to "$CURRENT_TTY" then
          close w saving no
          return
        end if
      end try
    end repeat
  end repeat
end tell
APPLESCRIPT
) </dev/null >/dev/null 2>&1 &
disown 2>/dev/null || true

exit 0
