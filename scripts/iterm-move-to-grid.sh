#!/bin/bash
# iterm-move-to-grid.sh — Move a running Claude Code session into a free slot
# of the MAIN iTerm2 4x2 grid, keeping its conversation.
#
# iTerm2 cannot move a live session between panes from a script, so the move is
# a clean restart: SIGHUP claude and wait for it to exit on its own (that also
# deregisters Remote Control), reopen the same conversation with
# `claude --resume <id>` in the first free slot of the main grid (same
# --remote-control / --name, plus --model / --add-dir / --permission-mode /
# --agent when they were given), then close the old pane unless it is itself a
# grid slot (then it is just left free).
#
# Usage:
#   iterm-move-to-grid.sh /dev/ttysNNN             # move now (refuses unless idle)
#   iterm-move-to-grid.sh --wait-idle /dev/ttysNNN # wait (up to 6h) until idle, then move
#   iterm-move-to-grid.sh --force /dev/ttysNNN     # move even if busy (interrupts it)
# Moving the calling session itself works: the work runs fully detached.
# "waiting" (Claude is asking the user something) is NOT idle — never moved.
# If --wait-idle gives up after 6h it posts a macOS notification.

set -uo pipefail
PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"

LOG="$HOME/.claude/state/iterm-move-to-grid.log"
mkdir -p "$(dirname "$LOG")"
log() { printf '[%s] %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*" >> "$LOG"; }
die() { echo "error: $*" >&2; log "ERROR $*"; exit 1; }

# shellcheck source=lib/iterm-grid.sh
. "$HOME/.claude/scripts/lib/iterm-grid.sh" || die "cannot load lib/iterm-grid.sh"

notify() {
  local body="${1//\"/\\\"}"
  /usr/bin/osascript -e "display notification \"$body\" with title \"iTerm2 の枠\" sound name \"Glass\"" 2>/dev/null || true
}

# Re-emit selected flags from a claude command line (ps args are already
# space-split, so only simple values survive — good enough for these flags).
extra_flags() {
  local args="$1" out="" want="" tok
  for tok in $args; do
    if [ -n "$want" ]; then out="$out $(sq "$tok")"; want=""; continue; fi
    case "$tok" in
      --model|--permission-mode|--agent|--add-dir) out="$out $tok"; want=1 ;;
      --model=*|--permission-mode=*|--agent=*|--add-dir=*) out="$out $(sq "$tok")" ;;
    esac
  done
  printf '%s' "$out"
}

# ---------------------------------------------------------------- the worker
if [ "${1:-}" = "__worker" ]; then
  MODE="$2"; TTYP="$3"
  PID="$(tty_claude_pids "$TTYP" | head -1)"
  [ -n "$PID" ] || { log "no claude on $TTYP"; exit 1; }
  SESSION_ID="$(pid_session_id "$PID")"
  NAME="$(pid_name "$PID")"
  CWD="$(pid_cwd "$PID")"; [ -n "$CWD" ] || CWD="$HOME"
  ARGS="$(/bin/ps -o args= -p "$PID")"
  [ -n "$SESSION_ID" ] || { log "no session id for pid $PID"; exit 1; }

  if [ "$MODE" = "wait-idle" ]; then
    ok=0
    for _ in $(seq 1 4320); do   # 4320 x 5s = 6h
      kill -0 "$PID" 2>/dev/null || { log "pid $PID ($NAME) gone while waiting; nothing to move"; exit 0; }
      [ "$(pid_status "$PID")" = "idle" ] && { ok=1; break; }
      sleep 5
    done
    if [ "$ok" -ne 1 ]; then
      log "gave up waiting for $NAME to go idle (6h)"
      notify "「${NAME}」は 6 時間待っても手が空かなかったので、枠への移動を取りやめました"
      exit 1
    fi
    sleep 3   # let a just-finished turn settle
    [ "$(pid_status "$PID")" = "idle" ] || { log "$NAME became busy again; retrying later"; exec "$0" __worker wait-idle "$TTYP"; }
  fi

  RC=0; case "$ARGS" in *--remote-control*) RC=1 ;; esac
  EXTRA="$(extra_flags "$ARGS")"

  # Launcher file so AppleScript only ever sees an ASCII path.
  D="$HOME/.claude/state/grid-move"; mkdir -p "$D"
  L="$D/$SESSION_ID.sh"
  {
    echo '#!/bin/bash'
    printf '%s\n' "$GRID_ENV_SCRUB"
    printf 'cd %s || cd ~\n' "$(sq "$CWD")"
    printf 'claude --resume %s' "$(sq "$SESSION_ID")"
    [ "$RC" = 1 ] && printf ' %s' "$(sq "--remote-control=$NAME")"
    [ -n "$NAME" ] && printf ' --name %s' "$(sq "$NAME")"
    printf '%s\n' "$EXTRA"
    echo "printf '\\033[H\\033[2J\\033[3J'"   # wipe claude's leftovers: screen, then scrollback
  } > "$L"
  chmod +x "$L"

  # Remember the old pane (and whether it is a grid slot) before anything dies.
  OLD="$(/usr/bin/osascript 2>>"$LOG" <<APPLESCRIPT
tell application "iTerm"
  repeat with w in windows
    repeat with t in tabs of w
      repeat with x in sessions of t
        if (tty of x as text) is "$TTYP" then
          set v to ""
          try
            set v to (variable of x named "user.asuGridSlot")
          end try
          if v is missing value then set v to ""
          return (id of x as text) & " " & v
        end if
      end repeat
    end repeat
  end repeat
  return ""
end tell
APPLESCRIPT
)"
  read -r OLD_SID OLD_SLOT <<<"$OLD"

  log "move: name=[$NAME] id=$SESSION_ID tty=$TTYP mode=$MODE rc=$RC extra=[$EXTRA] old=[$OLD_SID slot=${OLD_SLOT:-none}]"
  kill -HUP "$PID" 2>/dev/null
  for _ in $(seq 1 30); do [ -z "$(tty_claude_pids "$TTYP")" ] && break; sleep 0.5; done
  if [ -n "$(tty_claude_pids "$TTYP")" ]; then
    log "claude on $TTYP did not exit within 15s; aborting move"
    notify "「${NAME}」の移動を中止しました（終了しませんでした）"
    exit 1
  fi
  tty_clear_orphans "$TTYP"

  grid_lock || { log "could not take grid lock"; notify "「${NAME}」を止めましたが枠に開き直せませんでした: claude --resume $SESSION_ID"; exit 1; }
  CLAIM="$(grid_claim_slot)"
  read -r SID NEW_TTY PLACE <<<"$CLAIM"
  if [ -z "$SID" ]; then
    grid_unlock
    log "no slot for $NAME"
    notify "「${NAME}」を止めましたが枠に開き直せませんでした: claude --resume $SESSION_ID"
    exit 1
  fi
  grid_write "$SID" "/bin/bash $L"
  grid_reg_add "$SESSION_ID" "$NAME" "$CWD" "$RC" "$EXTRA" "$PLACE"
  sleep 0.5
  grid_unlock
  log "move: $NAME -> $PLACE session=$SID"

  # Close the old pane when it is not a grid slot.
  if [ -n "$OLD_SID" ] && [ "$OLD_SID" != "$SID" ] && [ -z "${OLD_SLOT:-}" ]; then
    sleep 1
    p="$(/bin/ps -t "$(basename "$TTYP")" -o pid= 2>/dev/null | tr '\n' ' ')"
    [ -n "${p// /}" ] && kill -HUP $p 2>/dev/null
    sleep 0.5
    /usr/bin/osascript >/dev/null 2>>"$LOG" <<APPLESCRIPT
tell application "iTerm"
$(find_session_as "$OLD_SID")
  tell s to close
end tell
APPLESCRIPT
    log "move: closed old pane $OLD_SID"
  fi
  exit 0
fi

# ---------------------------------------------------------------- the launcher
MODE="now"
case "${1:-}" in
  --wait-idle) MODE="wait-idle"; shift ;;
  --force)     MODE="force"; shift ;;
esac
TTYP="${1:-}"
[[ "$TTYP" =~ ^/dev/ttys[0-9]+$ ]] || die "usage: $0 [--wait-idle|--force] /dev/ttysNNN"
PID="$(tty_claude_pids "$TTYP" | head -1)"
[ -n "$PID" ] || die "no claude process on $TTYP"
ST="$(pid_status "$PID")"
if [ "$MODE" = "now" ] && [ "$ST" != "idle" ]; then
  die "session on $TTYP is '$ST', not idle (use --wait-idle, or --force to interrupt it)"
fi

# Start detached, so the move still runs after this command has finished
# (including a long --wait-idle).
LOGF="$LOG" /usr/bin/perl -e '
  use POSIX qw(setsid);
  exit 0 if fork();
  POSIX::setsid();
  exit 0 if fork();
  open STDIN, "<", "/dev/null"; open STDOUT, ">>", $ENV{LOGF}; open STDERR, ">>", $ENV{LOGF};
  exec @ARGV or exit 127;
' "$0" __worker "$MODE" "$TTYP"
echo "scheduled: $TTYP ($ST) mode=$MODE — see $LOG"
