#!/bin/bash
# remote-end-session.sh — Cleanly end the CURRENT Claude Code session and close
# its terminal window (Terminal.app); in iTerm2 the pane is kept as an empty grid slot.
#
# Why: Claude Code "remote control" (claude.ai web/mobile) has NO way to end a
# session — typed /exit is just a text command and does not terminate (official
# limitation: https://code.claude.com/docs/en/remote-control#limitations). For a
# remote-controlled workflow this script is the bridge: the user sends "/end-session"
# remotely, the agent runs this, and the session is terminated + window closed +
# auto-archived.
#
# Execution-context note: the closing step has to run after this command has
# finished, so it is started detached from the calling process.
#
# Usage:
#   remote-end-session.sh --dry-run    # print the target tty/window, take NO action
#   remote-end-session.sh --self-test  # prove a detached closer survives (no kill/close)
#   remote-end-session.sh              # terminate the tty's processes and close the window

set -uo pipefail

# PATH fortification — GUI-launched Claude Code does not inherit ~/.zshrc.
case ":${PATH:-}:" in
  *:/opt/homebrew/bin:*) ;;
  *) PATH="${PATH:+${PATH}:}/opt/homebrew/bin" ;;
esac
case ":${PATH:-}:" in
  *:/usr/local/bin:*) ;;
  *) PATH="${PATH:+${PATH}:}/usr/local/bin" ;;
esac
export PATH

LOG="$HOME/.claude/state/remote-end-session.log"
mkdir -p "$(dirname "$LOG")" 2>/dev/null || true
log() { printf '[%s] %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*" >> "$LOG" 2>/dev/null || true; }

# ---- Detached worker branches (re-exec'd into a no-controlling-tty process) ----
# These run AFTER the launcher has returned, fully detached. They intentionally
# skip the TERM_PROGRAM gate (a detached process has no TERM_PROGRAM).

if [ "${1:-}" = "__detached_kill" ] && [ "${3:-}" = "iTerm.app" ]; then
  # iTerm2: the session is a pane (or tab) of a shared window, so close only
  # that session — never the window, which holds the user's other sessions.
  TTY_BASENAME="$2"
  CURRENT_TTY="/dev/$TTY_BASENAME"
  AGENT="${4:-claude}"   # claude (SIGHUP) or codex (SIGTERM), decided by the launcher
  log "detached_kill(iterm): start tty=$CURRENT_TTY pid=$$ agent=$AGENT"
  sleep 1.2             # let the launching Bash tool return and the agent reply flush
  SID="$(/usr/bin/osascript 2>>"$LOG" <<APPLESCRIPT
tell application "iTerm"
  repeat with w in windows
    repeat with t in tabs of w
      repeat with s in sessions of t
        if (tty of s as text) is "$CURRENT_TTY" then return (id of s as text)
      end repeat
    end repeat
  end repeat
  return ""
end tell
APPLESCRIPT
)"
  SID="$(printf '%s' "$SID" | tr -d '[:space:]')"
  log "detached_kill(iterm): matched session id=[$SID]"
  # Forget it in the grid registry (it is ending on purpose, not crashing).
  if . "$HOME/.claude/scripts/lib/iterm-grid.sh" 2>>"$LOG"; then
    if [ "$AGENT" = codex ]; then
      CSID="$(tty_codex_session_id "$CURRENT_TTY")"
      [ -n "$CSID" ] && grid_reg_remove_key "$CSID" && log "detached_kill(iterm): registry removed $CSID"
      PEND="$(grid_reg_find_pending_codex "$CURRENT_TTY")"
      [ -n "$PEND" ] && grid_reg_remove "$PEND" && log "detached_kill(iterm): registry removed $PEND"
    else
      CSID="$(tty_session_id "$CURRENT_TTY")"
      [ -n "$CSID" ] && grid_reg_remove "$CSID" && log "detached_kill(iterm): registry removed $CSID"
    fi
  fi
  PIDS="$(ps -t "$TTY_BASENAME" -o pid= 2>/dev/null | tr -d ' ' | tr '\n' ' ')"
  log "detached_kill(iterm): tty pids=[$PIDS]"
  if [ -n "${PIDS// /}" ]; then
    # Signal the agent ONLY and let it exit on its own. claude gets SIGHUP: it
    # needs that time to archive the transcript and deregister Remote Control,
    # and a KILL before that leaves the session listed as "offline" on
    # claude.ai. codex gets GRID_CODEX_CLOSE_SIG (TERM), which its
    # node launcher forwards to the native binary.
    if [ "$AGENT" = codex ]; then AGRE='\/codex$|^codex$'; SIG="${GRID_CODEX_CLOSE_SIG:-TERM}"; else AGRE='\/claude$|^claude$'; SIG=HUP; fi
    CPIDS="$(ps -t "$TTY_BASENAME" -o pid=,comm= 2>/dev/null | awk -v re="$AGRE" '$2 ~ re {print $1}' | tr '\n' ' ')"
    if [ -n "${CPIDS// /}" ]; then
      kill -"$SIG" $CPIDS 2>/dev/null || true
      waited=0
      while [ "$waited" -lt 30 ]; do   # 30 x 0.5s = 15s
        [ -z "$(ps -t "$TTY_BASENAME" -o pid=,comm= 2>/dev/null | awk -v re="$AGRE" '$2 ~ re')" ] && break
        sleep 0.5; waited=$((waited + 1))
      done
      log "detached_kill(iterm): $AGENT exited=$([ "$waited" -lt 30 ] && echo yes || echo no) after ${waited}x0.5s (SIG$SIG)"
    fi
    # Leave login + shell alone: the pane stays as an empty slot of the 4x2
    # grid (user preference 2026-10-02). Only clear out other leftovers.
    PIDS2="$(ps -t "$TTY_BASENAME" -o pid=,comm= 2>/dev/null | awk '$2 !~ /^(\/usr\/bin\/login|login|-?zsh|-?bash|\/bin\/zsh|\/bin\/bash)$/ {print $1}' | tr '\n' ' ')"
    if [ -n "${PIDS2// /}" ]; then
      kill -HUP $PIDS2 2>/dev/null || true
      sleep 0.4
      PIDS3="$(ps -t "$TTY_BASENAME" -o pid=,comm= 2>/dev/null | awk '$2 !~ /^(\/usr\/bin\/login|login|-?zsh|-?bash|\/bin\/zsh|\/bin\/bash)$/ {print $1}' | tr '\n' ' ')"
      [ -n "${PIDS3// /}" ] && { log "detached_kill(iterm): KILL survivors [$PIDS3]"; kill -KILL $PIDS3 2>/dev/null || true; }
    fi
    sleep 0.5
  fi
  # Keep the pane (it is a grid slot now); wipe claude's leftovers so what is
  # left is a clean shell. A pane whose shell exited on its own is already gone.
  if [ -n "$SID" ] && . "$HOME/.claude/scripts/lib/iterm-grid.sh" 2>>"$LOG"; then
    sleep 0.3
    grid_clear_pane "$SID" "$CURRENT_TTY"
  fi
  log "detached_kill(iterm): done tty=$CURRENT_TTY session=[$SID] (pane kept as a free slot)"
  exit 0
fi

if [ "${1:-}" = "__detached_kill" ]; then
  TTY_BASENAME="$2"      # e.g. ttys001
  CURRENT_TTY="/dev/$TTY_BASENAME"
  AGENT="${4:-claude}"
  log "detached_kill: start tty=$CURRENT_TTY pid=$$ agent=$AGENT ownTTY=$(ps -p $$ -o tty= 2>/dev/null | tr -d ' ')"
  sleep 1.2             # let the launching Bash tool return and the agent reply flush
  # A Codex pane: ask the native codex to exit (TERM) and give it up to 15s
  # before the tty-wide HUP/KILL below, like the iTerm2 branch does.
  if [ "$AGENT" = codex ]; then
    CPIDS="$(ps -t "$TTY_BASENAME" -o pid=,comm= 2>/dev/null | awk '$2 ~ /\/codex$|^codex$/ {print $1}' | tr '\n' ' ')"
    if [ -n "${CPIDS// /}" ]; then
      kill -"${GRID_CODEX_CLOSE_SIG:-TERM}" $CPIDS 2>/dev/null || true
      waited=0
      while [ "$waited" -lt 30 ]; do
        [ -z "$(ps -t "$TTY_BASENAME" -o pid=,comm= 2>/dev/null | awk '$2 ~ /\/codex$|^codex$/')" ] && break
        sleep 0.5; waited=$((waited + 1))
      done
      log "detached_kill: codex exited=$([ "$waited" -lt 30 ] && echo yes || echo no) after ${waited}x0.5s"
    fi
  fi
  # Capture the Terminal window id matching this tty BEFORE killing processes.
  # Once the controlling shell dies, `tty of t` goes empty and a tty-based match
  # finds nothing — so we must remember the window NOW and close it by id later.
  WIN_ID="$(/usr/bin/osascript 2>>"$LOG" <<APPLESCRIPT
tell application "Terminal"
  repeat with w in windows
    repeat with t in tabs of w
      try
        if (tty of t as text) is equal to "$CURRENT_TTY" then
          return (id of w as text)
        end if
      end try
    end repeat
  end repeat
  return ""
end tell
APPLESCRIPT
)"
  WIN_ID="$(printf '%s' "$WIN_ID" | tr -d '[:space:]')"
  log "detached_kill: matched window id=[$WIN_ID]"
  # Kill every process on the tty so Terminal won't show the "processes still
  # active" sheet. NOTE: macOS `pkill -t ttysNNN` does NOT match (the kernel tty
  # name pkill expects differs from the ps TTY column), so we ENUMERATE with
  # `ps -t` (which is reliable) and kill by PID. HUP first (lets claude archive
  # cleanly), then KILL any survivors. This detached worker is setsid'd off the
  # tty, so it is never in the list and never kills itself.
  PIDS="$(ps -t "$TTY_BASENAME" -o pid= 2>/dev/null | tr -d ' ' | tr '\n' ' ')"
  log "detached_kill: tty pids=[$PIDS]"
  if [ -n "${PIDS// /}" ]; then
    kill -HUP $PIDS 2>/dev/null || true
    sleep 0.4
    PIDS2="$(ps -t "$TTY_BASENAME" -o pid= 2>/dev/null | tr -d ' ' | tr '\n' ' ')"
    [ -n "${PIDS2// /}" ] && kill -KILL $PIDS2 2>/dev/null || true
    sleep 0.1
  fi
  # Close by the window id captured before the kill. If we never matched a tty
  # (WIN_ID empty), fall back to the legacy tty-match close as a best effort.
  if [ -n "$WIN_ID" ]; then
    /usr/bin/osascript 2>>"$LOG" <<APPLESCRIPT
tell application "Terminal"
  try
    close (every window whose id is $WIN_ID) saving no
  end try
end tell
APPLESCRIPT
  else
    /usr/bin/osascript 2>>"$LOG" <<APPLESCRIPT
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
  fi
  log "detached_kill: done tty=$CURRENT_TTY winId=[$WIN_ID]"
  exit 0
fi

if [ "${1:-}" = "__detached_bg" ]; then
  # Background session (see "Background session" in the launcher): close the
  # pane the conversation was moved out of, then stop the job itself.
  JOB_ID="$2"; PANE_TTY="${3:-}"; PANE_HOST="${4:-}"
  log "detached_bg: start job=$JOB_ID pane_tty=[$PANE_TTY] host=[$PANE_HOST] pid=$$"
  sleep 1.5             # let the launching Bash tool return and the goodbye reach the remote screen
  if [ -n "$PANE_TTY" ] && [ -n "$PANE_HOST" ]; then
    "$0" __detached_kill "$PANE_TTY" "$PANE_HOST"   # same pane handling as a normal session
  fi
  # Drop what the job exported so `claude stop` runs as a plain CLI call.
  for v in $(env | sed -nE 's/^(CLAUDECODE|CLAUDE_CODE_[A-Za-z0-9_]*|CLAUDE_JOB_DIR|CLAUDE_PID|CLAUDE_PLUGIN_[A-Za-z0-9_]*|CLAUDE_EFFORT)=.*/\1/p'); do unset "$v"; done
  CLAUDE_BIN="$(command -v claude 2>/dev/null || echo "$HOME/.local/bin/claude")"
  out="$(/usr/bin/perl -e 'alarm shift; exec @ARGV' 30 "$CLAUDE_BIN" stop "$JOB_ID" 2>&1)"; rc=$?
  log "detached_bg: claude stop $JOB_ID rc=$rc out=[$(printf '%s' "$out" | tr '\n' ' ' | cut -c1-200)]"
  log "detached_bg: done job=$JOB_ID"
  exit 0
fi

if [ "${1:-}" = "__detached_selftest" ]; then
  # Survival/detachment proof: no kill, no close. After a delay (past the Bash
  # tool return) record that we're still alive and our controlling tty (expect ?? ).
  sleep 1.2
  log "selftest: ALIVE pid=$$ ownTTY=$(ps -p $$ -o tty= 2>/dev/null | tr -d ' ') ppid=$(ps -p $$ -o ppid= 2>/dev/null | tr -d ' ')"
  exit 0
fi

# ---- Launcher (foreground; what the agent actually invokes) ----

# Launch a fully-detached worker (perl setsid double-fork). `exec @ARGV` runs the
# script's executable shebang, so the worker is this same file in a new session
# with no controlling tty — surviving both the Bash tool return and pkill -t.
detach() {
  /usr/bin/perl -e '
    use POSIX qw(setsid);
    exit 0 if fork();      # launcher returns
    POSIX::setsid();       # become session leader: drop controlling tty
    exit 0 if fork();      # double-fork: cannot reacquire a tty
    exec @ARGV or exit 127;
  ' "$0" "$@"
}

# tty basename of the live interactive claude that moved job $1 to the
# background (its ~/.claude/sessions/<pid>.json carries parkedJobId), or "".
parked_pane_tty() {
  local f pid comm tty
  for f in "$HOME/.claude/sessions/"*.json; do
    [ -f "$f" ] || continue
    pid="$(jq -r --arg j "$1" 'select(.parkedJobId == $j) | .pid // empty' "$f" 2>/dev/null)"
    [ -n "$pid" ] || continue
    comm="$(ps -p "$pid" -o comm= 2>/dev/null)"
    printf '%s' "$comm" | grep -Eq '/claude$|^claude$' || continue
    tty="$(ps -p "$pid" -o tty= 2>/dev/null | tr -d ' ')"
    case "$tty" in ''|'?'|'??') continue ;; esac
    printf '%s\n' "$tty"
    return 0
  done
}

# Which terminal app shows /dev/ttysNNN: iTerm.app, Apple_Terminal or "".
# Neither app is launched when it is not already running.
tty_host_app() {
  /usr/bin/osascript 2>>"$LOG" <<APPLESCRIPT
if application "iTerm" is running then
  tell application "iTerm"
    repeat with w in windows
      repeat with t in tabs of w
        repeat with s in sessions of t
          if (tty of s as text) is "$1" then return "iTerm.app"
        end repeat
      end repeat
    end repeat
  end tell
end if
if application "Terminal" is running then
  tell application "Terminal"
    repeat with w in windows
      repeat with t in tabs of w
        try
          if (tty of t as text) is "$1" then return "Apple_Terminal"
        end try
      end repeat
    end repeat
  end tell
end if
return ""
APPLESCRIPT
}

# ---- Background session (Claude Code agents view / `claude --bg`) ----
# 2026-11-01: a conversation can be moved to the background. It then runs in a
# daemon-hosted pty (no TERM_PROGRAM, not the pane's tty) while the pane it came
# from keeps a claude showing the agents list. The TERM_PROGRAM gate below made
# /end-session abort there, the session then killed its own processes, and the
# pane was left showing the agents list. Ending such a session = close the pane
# it was moved out of like a normal session, then `claude stop <job>` (the
# conversation is kept; `claude attach <job>` reopens it).
if [ -n "${CLAUDE_JOB_DIR:-}" ]; then
  JOB_ID="$(/usr/bin/basename "$CLAUDE_JOB_DIR")"
  if ! printf '%s' "$JOB_ID" | grep -Eq '^[0-9a-f]{6,64}$'; then
    log "abort(bg): unexpected job id [$JOB_ID] from CLAUDE_JOB_DIR"
    echo "remote-end-session: unexpected background job id '$JOB_ID'; aborting." >&2
    exit 0
  fi
  PANE_TTY="$(parked_pane_tty "$JOB_ID")"
  PANE_HOST=""
  [ -n "$PANE_TTY" ] && PANE_HOST="$(tty_host_app "/dev/$PANE_TTY" | tr -d '[:space:]')"
  if [ "${1:-}" = "--dry-run" ]; then
    log "dry-run(bg): job=$JOB_ID pane_tty=[$PANE_TTY] host=[$PANE_HOST]"
    echo "remote-end-session DRY RUN (background session, no action taken):"
    echo "  job        : $JOB_ID  -> would run: claude stop $JOB_ID"
    if [ -n "$PANE_TTY" ] && [ -n "$PANE_HOST" ]; then
      echo "  pane       : /dev/$PANE_TTY on $PANE_HOST (the pane this conversation was moved out of) -> ended like a normal session"
    else
      echo "  pane       : none found (started with --bg, or its pane is already gone)"
    fi
    exit 0
  fi
  log "launch(bg): job=$JOB_ID pane_tty=[$PANE_TTY] host=[$PANE_HOST]"
  detach __detached_bg "$JOB_ID" "$PANE_TTY" "$PANE_HOST"
  echo "Ending this background session (job $JOB_ID${PANE_TTY:+, and its pane /dev/$PANE_TTY})…"
  exit 0
fi

# Find the controlling tty by walking the parent chain (this → claude / codex →
# login zsh → login → Terminal.app / iTerm2); a bare `tty` reports "not a tty"
# under Claude Code.
CURRENT_TTY=""
walk_pid=$$
for _ in 1 2 3 4 5 6 7 8; do
  read -r walk_ppid walk_tty < <(ps -p "$walk_pid" -o ppid=,tty= 2>/dev/null || echo "")
  if [ -n "${walk_tty:-}" ] && [ "$walk_tty" != "?" ] && [ "$walk_tty" != "??" ]; then
    CURRENT_TTY="/dev/$walk_tty"
    break
  fi
  [ -z "${walk_ppid:-}" ] || [ "$walk_ppid" = "0" ] || [ "$walk_ppid" = "1" ] && break
  walk_pid="$walk_ppid"
done
if ! . "$HOME/.claude/scripts/lib/iterm-grid.sh" 2>>"$LOG"; then
  log "abort: cannot load lib/iterm-grid.sh"
  echo "remote-end-session: cannot load ~/.claude/scripts/lib/iterm-grid.sh; aborting." >&2
  exit 0
fi
# A Codex session runs its commands under the shared daemon, not under its
# pane, so the parent chain has no tty. Codex exports CODEX_THREAD_ID into
# every command, and the grid registry maps that thread to the pane's tty
# (2026-11-01; the SessionStart hook iterm-grid-register-codex.sh writes it).
if [ -z "$CURRENT_TTY" ] && [ -n "${CODEX_THREAD_ID:-}" ]; then
  CURRENT_TTY="$(jq -r --arg id "$CODEX_THREAD_ID" '[.[] | select(.sessionId == $id and (.agent // "") == "codex")] | last | .tty // empty' "$GRID_REGISTRY" 2>/dev/null)"
  [ -n "$CURRENT_TTY" ] && log "tty from the grid registry for codex thread $CODEX_THREAD_ID: $CURRENT_TTY"
fi
if [ -z "$CURRENT_TTY" ]; then
  log "abort: no tty found (walked parent chain; codex thread=[${CODEX_THREAD_ID:-}])"
  echo "remote-end-session: could not determine the controlling tty; aborting.${CODEX_THREAD_ID:+ (Codex thread $CODEX_THREAD_ID is not in the grid registry — was it started in an iTerm2 grid pane?)}" >&2
  exit 0
fi
TTY_BASENAME="$(/usr/bin/basename "$CURRENT_TTY")"

# Only meaningful inside Apple Terminal or iTerm2 (the close uses their
# AppleScript). TERM_PROGRAM says which under Claude Code; a Codex session
# passes only a core environment to its commands (2026-11-01), so when it is
# missing ask the terminal apps which of them owns the tty.
HOST="${TERM_PROGRAM:-}"
case "$HOST" in
  Apple_Terminal|iTerm.app) ;;
  *) HOST="$(tty_host_app "$CURRENT_TTY" | tr -d '[:space:]')" ;;
esac
case "$HOST" in
  Apple_Terminal|iTerm.app) ;;
  *)
    log "abort: TERM_PROGRAM='${TERM_PROGRAM:-}' and no terminal app owns $CURRENT_TTY"
    echo "remote-end-session: not under Apple Terminal or iTerm2 (TERM_PROGRAM=${TERM_PROGRAM:-unset}); aborting." >&2
    exit 0
    ;;
esac

# Which agent runs on the tty: claude (SIGHUP) or codex (SIGTERM). A pane with
# neither — or with both — is refused: the worker would otherwise kill another
# agent's session with no clean exit (2026-10-07: Codex panes in the grid).
AGENT="$(tty_agent "$CURRENT_TTY")"
SIG=""
case "$AGENT" in claude) SIG=HUP ;; codex) SIG="${GRID_CODEX_CLOSE_SIG:-TERM}" ;; esac

if [ "${1:-}" = "--dry-run" ]; then
  case "$AGENT" in
    claude|codex) ;;
    *)
      log "dry-run: would refuse, agent=[$AGENT] on tty=$CURRENT_TTY"
      echo "remote-end-session DRY RUN: would REFUSE — no single coding agent on $CURRENT_TTY (found: ${AGENT:-none})."
      exit 0
      ;;
  esac
  log "dry-run: target tty=$CURRENT_TTY agent=$AGENT host=$HOST"
  echo "remote-end-session DRY RUN (no action taken):"
  echo "  target tty : $CURRENT_TTY (basename $TTY_BASENAME)"
  echo "  agent      : $AGENT"
  echo "  signal     : $SIG"
  if [ "$HOST" = "iTerm.app" ]; then
    echo "  would run  : detached SIG$SIG to $AGENT (wait for a clean exit), clear non-shell leftovers, keep the iTerm2 pane as an empty grid slot."
    /usr/bin/osascript 2>/dev/null <<APPLESCRIPT || true
tell application "iTerm"
  repeat with w in windows
    repeat with t in tabs of w
      repeat with s in sessions of t
        if (tty of s as text) is "$CURRENT_TTY" then return "  matched iTerm2 session: " & (name of s) & " (" & (id of s) & ")"
      end repeat
    end repeat
  end repeat
  return "  matched iTerm2 session: (none found for $CURRENT_TTY)"
end tell
APPLESCRIPT
    exit 0
  fi
  echo "  would run  : detached pkill -HUP/-KILL -t $TTY_BASENAME, then osascript close the matching window."
  /usr/bin/osascript 2>/dev/null <<APPLESCRIPT || true
tell application "Terminal"
  repeat with w in windows
    repeat with t in tabs of w
      try
        if (tty of t as text) is equal to "$CURRENT_TTY" then
          return "  matched window: " & (name of w)
        end if
      end try
    end repeat
  end repeat
  return "  matched window: (none found for $CURRENT_TTY)"
end tell
APPLESCRIPT
  exit 0
fi

if [ "${1:-}" = "--self-test" ]; then
  : > "$LOG"
  detach __detached_selftest
  echo "remote-end-session self-test: launched detached worker; check $LOG in ~2s."
  exit 0
fi

# Real run — for a Claude Code or a Codex session. The worker signals that
# agent and waits for it, then kills every other non-shell process on the tty.
# Run from a pane with no agent, or with both, that would SIGKILL something
# with no clean exit, so refuse instead.
case "$AGENT" in
  claude|codex) ;;
  *)
    log "abort: agent=[$AGENT] on tty=$CURRENT_TTY (refusing to kill another agent's pane)"
    echo "remote-end-session: no single coding agent on $CURRENT_TTY (found: ${AGENT:-none}); refusing to end this pane." >&2
    exit 0
    ;;
esac
log "launch: detaching killer for tty=$CURRENT_TTY agent=$AGENT host=$HOST"
detach __detached_kill "$TTY_BASENAME" "$HOST" "$AGENT"
echo "Ending this session (Terminal.app: closing its window / iTerm2: leaving an empty pane)…"
exit 0
