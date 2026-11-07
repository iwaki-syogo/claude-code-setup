#!/usr/bin/env bash
# spawn-remote-session.sh — Launch a NEW Claude Code session in a new iTerm2
# pane (inside the iTerm2 window already on screen) WITH its instructions
# already handed over.
#
# Why: Claude Code has no tool that starts another session. ListAgents /
# SendMessage only reach sessions that are ALREADY running. The only launch
# path is the CLI, so the agent has to shell out — and the old version of this
# script stopped at `cd ~ && claude --remote-control [name]`, which opened a
# window but left the human to type the request by hand.
#
# Placement (design of this tool, an example of the author's setup: no window
# sprawl, a tidy 8-pane grid, always the MAIN grid): sessions live in fixed 4x2 grids of equal panes whose
# panes are tagged (user.asuGridSlot). The new session goes into the first free
# tagged pane of the main grid window (the window holding the most tagged
# panes), whatever window is in front. With no free slot, a new grid tab is
# added to that window (a new window only when there is no grid at all). A
# session that ends leaves its pane as an empty shell = a free slot again.
# Slot claiming is locked, so two launches never pick the same pane. Every
# launch is recorded in state/grid-registry.json for iterm-grid-restore.sh.
# Shared logic: ~/.claude/scripts/lib/iterm-grid.sh
#
# Encoding safety: AppleScript only ever receives ASCII. Non-ASCII project
# paths and non-ASCII instructions live in files written by bash; the text
# typed into the pane is just `/bin/bash <ascii-path>/launch.sh`.
#
# Usage:
#   spawn-remote-session.sh [--agent claude|codex] [--name N] [--dir D]
#                           [--prompt TEXT | --prompt-file F] [--no-remote-control] [--dry-run]
#   spawn-remote-session.sh --peek <session_id> [--peek-lines N]
#   spawn-remote-session.sh --enter <session_id>   # NOT for trust / MCP-enable / permission prompts (see send_enter)
#   spawn-remote-session.sh --close <session_id> [--timeout N] [--force]
#   spawn-remote-session.sh --resolve <registry_key>   # codex: print the thread id once known (or "pending")
#   spawn-remote-session.sh --forget <registry_key>    # drop a registry entry (launchers call it after a clean exit)
#   spawn-remote-session.sh --new-grid        # add an empty 4x2 grid tab to the main grid window
#   spawn-remote-session.sh <name>            # legacy: name only, no prompt
#
# --agent codex (2026-11-01) puts a Codex TUI in the slot instead of claude:
#   same slot, same instructions handoff (the bootstrap line becomes codex's
#   prompt argument), no Remote Control flags (Codex has none per session).
#   Codex has no --session-id, so the registry first gets a `pending:<key>`
#   entry that the Codex SessionStart hook (hooks/iterm-grid-register-codex.sh)
#   turns into the real thread id; the launcher runs `--forget <key>` after a
#   normal exit, so only crashes stay registered for iterm-grid-restore.sh.
#   A --dir that ~/.codex/config.toml does not trust is only warned about.
#
# Spawn mode prints key=value lines on stdout:
#   agent= session_id= tty= placement= claude_session_id=|codex_session_id= registry_key=
#   session_name= session_dir= work_dir= instructions= launcher=
#   placement is tab<T>-slot<N> (slot N, reading order, of tab T of the main grid window),
#   or new-grid-tab-slot1 / new-grid-window-slot1.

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

LOG="$HOME/.claude/state/spawn-remote-session.log"
mkdir -p "$(dirname "$LOG")" 2>/dev/null || true
log() { printf '[%s] %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*" >> "$LOG" 2>/dev/null || true; }

die() { echo "error: $*" >&2; log "ERROR $*"; exit 1; }

# shellcheck source=lib/iterm-grid.sh
. "$HOME/.claude/scripts/lib/iterm-grid.sh" || { echo "error: cannot load lib/iterm-grid.sh" >&2; exit 1; }


usage() {
  # The header comment block (everything up to the first non-comment line).
  awk 'NR > 1 { if ($0 ~ /^#/) { sub(/^# ?/, ""); print } else exit }' "$0"
}

# iTerm2 session ids are GUIDs; reject anything else before it reaches AppleScript.
check_sid() {
  case "$1" in
    ''|*[!A-Za-z0-9:-]*) die "$2 needs an iTerm2 session id (from session_id=)" ;;
  esac
}


# ---------------------------------------------------------------- peek / enter

peek_session() {
  local sid="$1" lines="$2"
  check_sid "$sid" "--peek"
  local out
  out="$(/usr/bin/osascript 2>>"$LOG" <<APPLESCRIPT
tell application "iTerm"
$(find_session_as "$sid")
  return contents of s
end tell
APPLESCRIPT
)"
  case "$out" in
    __NO_SUCH_SESSION__*) die "session $sid not found (already closed?)" ;;
  esac
  printf '%s\n' "$out" | grep -v '^[[:space:]]*$' | tail -n "$lines"
}

send_enter() {
  local sid="$1"
  check_sid "$sid" "--enter"
  # Sends a lone CR straight to the pty (not a bracketed paste). Do NOT use it
  # for trust confirmations, MCP-enable confirmations or permission prompts:
  # leave those untouched and show them to the user. Only use it for screens
  # that are not safety confirmations. It does not submit text typed into
  # Claude Code's prompt box.
  local out
  out="$(/usr/bin/osascript 2>>"$LOG" <<APPLESCRIPT
tell application "iTerm"
$(find_session_as "$sid")
  tell s to write text ""
  return "ok"
end tell
APPLESCRIPT
)"
  local ec=$?
  [ "$ec" -eq 0 ] || die "osascript failed sending Enter to session $sid (exit=$ec)"
  case "$out" in __NO_SUCH_SESSION__*) die "session $sid not found (already closed?)" ;; esac
  log "enter sent session=$sid"
  echo "enter_sent=$sid"
}

session_state() {
  /usr/bin/osascript 2>/dev/null <<APPLESCRIPT
tell application "iTerm"
$(find_session_as "$1")
  return "open " & (tty of s)
end tell
APPLESCRIPT
}


close_session() {
  local sid="$1" timeout="$2" force="$3"
  check_sid "$sid" "--close"

  local state ttypath
  state="$(session_state "$sid")"
  case "$state" in
    open*) ttypath="$(printf '%s' "${state#open }" | tr -d '[:space:]')" ;;
    *) die "session $sid not found (already closed?)" ;;
  esac

  # A Codex pane (2026-11-01) is closed by close_codex_pane; a pane that runs
  # both agents is left alone. Everything below is the unchanged claude path.
  if [ -n "$ttypath" ]; then
    case "$(tty_agent "$ttypath")" in
      both)  die "$ttypath runs both claude and codex; not closing it (check with --peek)" ;;
      codex) close_codex_pane "$sid" "$ttypath" "$timeout" "$force"; return $? ;;
    esac
  fi

  local csid=""
  [ -n "$ttypath" ] && csid="$(tty_session_id "$ttypath")"
  if [ -n "$ttypath" ]; then
    local tb; tb="$(basename "$ttypath")"
    # HUP only the claude process, never `login`/`-zsh`. Killing the shell first
    # would take claude down with it; claude needs its own SIGHUP to archive the
    # transcript AND deregister its Remote Control session. A SIGKILL skips both
    # and leaves the session stranded as "offline" in the claude.ai session list.
    # The launcher runs `exec claude`, so once
    # claude exits its pane drops back to the shell = a free slot.
    local cpids
    cpids="$(/bin/ps -t "$tb" -o pid=,comm= 2>/dev/null | awk '$2 ~ /\/claude$|^claude$/ {print $1}' | tr '\n' ' ')"
    if [ -n "${cpids// /}" ]; then
      echo "closing: SIGHUP -> $cpids (tty $tb), waiting up to ${timeout}s for a clean exit"
      kill -HUP $cpids 2>/dev/null
      local waited=0
      while [ "$waited" -lt "$timeout" ]; do
        sleep 1; waited=$((waited + 1))
        [ -z "$(/bin/ps -t "$tb" -o pid=,comm= 2>/dev/null | awk '$2 ~ /\/claude$|^claude$/')" ] && break
      done
    fi
    local left
    left="$(/bin/ps -t "$tb" -o pid=,comm= 2>/dev/null | awk '$2 ~ /\/claude$|^claude$/ {print $1}' | tr '\n' ' ')"
    if [ -n "${left// /}" ]; then
      if [ "$force" -eq 1 ]; then
        echo "warning: still alive after ${timeout}s; SIGKILL $left" >&2
        echo "warning: a killed session stays listed as offline on claude.ai until you delete it there" >&2
        kill -KILL $left 2>/dev/null
        sleep 1
      else
        log "close aborted: tty=$tb still busy pids=[$left]"
        echo "error: session on $tb did not exit within ${timeout}s (pids: $left)." >&2
        echo "       It is probably mid-turn or waiting on a prompt — check with --peek $sid." >&2
        echo "       Re-run with --force to SIGKILL, but that strands the Remote Control" >&2
        echo "       session as offline on claude.ai (deletable only from claude.ai / the app)." >&2
        exit 1
      fi
    fi
  fi

  # Another agent (Codex) on this tty is a live session, not an orphan: the
  # orphan sweep below would SIGKILL it with no clean exit. Refuse unless --force.
  if [ -n "$ttypath" ] && [ -n "$(tty_agent_pids "$ttypath" | tr -d '[:space:]')" ]; then
    if [ "$force" -ne 1 ]; then
      log "close aborted: tty=$ttypath runs another agent pids=[$(tty_agent_pids "$ttypath" | tr '\n' ' ')]"
      echo "error: $ttypath still runs a coding agent (e.g. Codex); not clearing it. Use --force to kill it." >&2
      exit 1
    fi
  fi

  # Keep the pane: it goes back to being an empty grid slot (user preference
  # 2026-10-02, a stable 4x2 grid). Clear out anything but the shell that is
  # still attached to the tty (e.g. an MCP server that outlived claude).
  [ -n "$ttypath" ] && tty_clear_orphans "$ttypath"
  [ -n "$ttypath" ] && { sleep 0.5; grid_clear_pane "$sid" "$ttypath"; }
  [ -n "$csid" ] && grid_reg_remove "$csid"
  log "close session=$sid tty=[$ttypath] result=slot-freed"
  echo "slot_freed=$sid"
}

# --close for a pane that runs a Codex TUI (2026-11-01). Ends the native codex
# with GRID_CODEX_CLOSE_SIG (TERM; the node launcher follows its child out),
# waits for it like the claude path waits for claude, then frees the slot and
# forgets the registry entry (its uuid, or the pending:<key> one when the
# session never reported its thread id).
close_codex_pane() {   # session_id tty timeout force
  local sid="$1" ttypath="$2" timeout="$3" force="$4" tb kpids csid pending waited left
  tb="$(basename "$ttypath")"
  csid="$(tty_codex_session_id "$ttypath")"
  pending="$(grid_reg_find_pending_codex "$ttypath")"
  kpids="$(tty_codex_pids "$ttypath" | tr '\n' ' ')"
  if [ -n "${kpids// /}" ]; then
    echo "closing codex: SIG$GRID_CODEX_CLOSE_SIG -> $kpids (tty $tb), waiting up to ${timeout}s for a clean exit"
    kill -"$GRID_CODEX_CLOSE_SIG" $kpids 2>/dev/null
    waited=0
    while [ "$waited" -lt "$timeout" ]; do
      sleep 1; waited=$((waited + 1))
      [ -z "$(tty_codex_pids "$ttypath")" ] && break
    done
  fi
  left="$(tty_codex_pids "$ttypath" | tr '\n' ' ')"
  if [ -n "${left// /}" ]; then
    if [ "$force" -eq 1 ]; then
      echo "warning: codex still alive after ${timeout}s; SIGKILL $left" >&2
      kill -KILL $left 2>/dev/null
      sleep 1
    else
      log "close aborted: tty=$tb codex still busy pids=[$left]"
      echo "error: codex on $tb did not exit within ${timeout}s (pids: $left)." >&2
      echo "       It is probably mid-turn or waiting on an approval — check with --peek $sid." >&2
      echo "       Re-run with --force to SIGKILL it." >&2
      exit 1
    fi
  fi
  sleep 0.5   # the node launcher exits right after its child
  if [ -n "$(tty_agent_pids "$ttypath" | tr -d '[:space:]')" ] && [ "$force" -ne 1 ]; then
    log "close aborted: tty=$ttypath still runs an agent pids=[$(tty_agent_pids "$ttypath" | tr '\n' ' ')]"
    echo "error: $ttypath still runs a coding agent; not clearing it. Use --force to kill it." >&2
    exit 1
  fi
  tty_clear_orphans "$ttypath"
  sleep 0.5; grid_clear_pane "$sid" "$ttypath"
  [ -n "$csid" ] && grid_reg_remove_key "$csid"
  [ -n "$pending" ] && grid_reg_remove "$pending"
  log "close codex session=$sid tty=[$ttypath] codex=[$csid] pending=[$pending] result=slot-freed"
  echo "slot_freed=$sid"
}

# --resolve: the session id behind a registry key (a spawnKey or a sessionId).
# Prints "pending" while a codex launch has not reported its thread id yet.
resolve_key() {
  local key="$1" id
  [ -n "$key" ] || die "--resolve needs a registry key"
  id="$(jq -r --arg k "$key" '[.[] | select(.sessionId == $k or (.spawnKey // "") == $k)] | sort_by(.at) | last | .sessionId // empty' "$GRID_REGISTRY" 2>/dev/null)"
  [ -n "$id" ] || die "no registry entry for $key"
  case "$id" in pending:*) echo "pending" ;; *) echo "$id" ;; esac
}

# --forget: drop the entry. Codex launchers call it after codex exits normally,
# so a deliberate end is not reopened by iterm-grid-restore.sh.
forget_key() {
  local key="$1"
  [ -n "$key" ] || die "--forget needs a registry key"
  grid_reg_remove_key "$key"
  log "forget key=[$key]"
  echo "forgot=$key"
}

# ------------------------------------------------------------------ arg parse

MODE="spawn"
AGENT="claude"
RESOLVE_KEY=""
FORGET_KEY=""
NAME=""
WORK_DIR=""
PROMPT_TEXT=""
PROMPT_FILE=""
REMOTE_CONTROL=1
DRY_RUN=0
PEEK_SID=""
PEEK_LINES=60
ENTER_SID=""
CLOSE_SID=""
CLOSE_TIMEOUT=20
CLOSE_FORCE=0

while [ $# -gt 0 ]; do
  case "$1" in
    --peek)         MODE="peek";  PEEK_SID="${2:-}";  shift 2 || die "--peek needs a session id" ;;
    --peek-lines)   PEEK_LINES="${2:-60}";            shift 2 || die "--peek-lines needs a number" ;;
    --enter)        MODE="enter"; ENTER_SID="${2:-}"; shift 2 || die "--enter needs a session id" ;;
    --close)        MODE="close"; CLOSE_SID="${2:-}"; shift 2 || die "--close needs a session id" ;;
    --timeout)      CLOSE_TIMEOUT="${2:-20}";          shift 2 || die "--timeout needs a number" ;;
    --force)        CLOSE_FORCE=1; shift ;;
    --new-grid)     MODE="new-grid"; shift ;;
    --agent)        AGENT="${2:-}";       shift 2 || die "--agent needs claude or codex" ;;
    --resolve)      MODE="resolve"; RESOLVE_KEY="${2:-}"; shift 2 || die "--resolve needs a registry key" ;;
    --forget)       MODE="forget";  FORGET_KEY="${2:-}";  shift 2 || die "--forget needs a registry key" ;;
    --name)         NAME="${2:-}";        shift 2 || die "--name needs a value" ;;
    --dir)          WORK_DIR="${2:-}";    shift 2 || die "--dir needs a value" ;;
    --prompt)       PROMPT_TEXT="${2:-}"; shift 2 || die "--prompt needs a value" ;;
    --prompt-file)  PROMPT_FILE="${2:-}"; shift 2 || die "--prompt-file needs a path" ;;
    --no-remote-control) REMOTE_CONTROL=0; shift ;;
    --dry-run)      DRY_RUN=1; shift ;;
    -h|--help)      usage; exit 0 ;;
    --*)            die "unknown option: $1" ;;
    *)              # legacy positional: session name
                    [ -z "$NAME" ] || die "unexpected argument: $1"
                    NAME="$1"; shift ;;
  esac
done

case "$MODE" in
  peek)  peek_session "$PEEK_SID" "$PEEK_LINES"; exit 0 ;;
  enter) send_enter "$ENTER_SID"; exit 0 ;;
  close) close_session "$CLOSE_SID" "$CLOSE_TIMEOUT" "$CLOSE_FORCE"; exit 0 ;;
  resolve) resolve_key "$RESOLVE_KEY"; exit 0 ;;
  forget)  forget_key "$FORGET_KEY"; exit 0 ;;
esac

# ---------------------------------------------------------------- preflight

[ -n "$PROMPT_TEXT" ] && [ -n "$PROMPT_FILE" ] && die "use either --prompt or --prompt-file, not both"

case "$NAME" in
  *\'*|*\"*|*\\*) die "session name cannot contain quotes or backslashes" ;;
  *$'\n'*)        die "session name cannot contain newlines" ;;
esac

[ -d /Applications/iTerm.app ] || die "iTerm2 is not installed (/Applications/iTerm.app)"

case "$AGENT" in claude|codex) ;; *) die "--agent must be claude or codex (got '$AGENT')" ;; esac
CLAUDE_BIN=""; CODEX_BIN=""
if [ "$AGENT" = claude ]; then
  command -v claude >/dev/null 2>&1 || { echo "PATH=$PATH" >&2; die "claude CLI not found in PATH"; }
  CLAUDE_BIN="$(command -v claude)"

  if [ "$REMOTE_CONTROL" -eq 1 ] && ! claude --help 2>/dev/null | grep -q -- '--remote-control'; then
    die "this claude CLI does not support --remote-control (update Claude Code, or pass --no-remote-control)"
  fi
else
  command -v codex >/dev/null 2>&1 || { echo "PATH=$PATH" >&2; die "codex CLI not found in PATH"; }
  CODEX_BIN="$(command -v codex)"
  # Codex has no per-session Remote Control (its remote control is a setting
  # of the shared daemon), so the flags are simply not applied.
  [ "$REMOTE_CONTROL" -eq 1 ] || echo "note: --no-remote-control is implied for codex (no per-session remote control)" >&2
  REMOTE_CONTROL=0
fi

if [ -z "$WORK_DIR" ]; then
  WORK_DIR="$HOME"
else
  # expand a leading ~ so callers can pass ~/projects/... literally
  case "$WORK_DIR" in "~") WORK_DIR="$HOME" ;; "~/"*) WORK_DIR="$HOME/${WORK_DIR#\~/}" ;; esac
fi
[ -d "$WORK_DIR" ] || die "working directory does not exist: $WORK_DIR"
WORK_DIR="$(cd "$WORK_DIR" && pwd -P)" || die "cannot resolve working directory: $WORK_DIR"
if [ "$AGENT" = codex ] && ! codex_trusted_dir "$WORK_DIR"; then
  # Codex opens an untrusted project with a trust prompt. Not fatal: the user
  # decides on the trust prompt (watch it with --peek).
  echo "warning: $WORK_DIR is not a trusted project in ~/.codex/config.toml; the Codex TUI will show a trust prompt that the user decides on (watch it with --peek)" >&2
fi

if [ -n "$PROMPT_FILE" ]; then
  case "$PROMPT_FILE" in "~/"*) PROMPT_FILE="$HOME/${PROMPT_FILE#\~/}" ;; esac
  [ -f "$PROMPT_FILE" ] || die "prompt file not found: $PROMPT_FILE"
  [ -s "$PROMPT_FILE" ] || die "prompt file is empty: $PROMPT_FILE"
fi

# The tty of the calling session, found by walking up the parent chain (the
# Bash tool's own process has no controlling tty). Used to pick its window.
CALLER_TTY=""
walk_pid=$$
for _ in 1 2 3 4 5 6 7 8; do
  read -r walk_ppid walk_tty < <(ps -p "$walk_pid" -o ppid=,tty= 2>/dev/null || echo "")
  if [ -n "${walk_tty:-}" ] && [ "$walk_tty" != "?" ] && [ "$walk_tty" != "??" ]; then
    CALLER_TTY="/dev/$walk_tty"
    break
  fi
  { [ -z "${walk_ppid:-}" ] || [ "$walk_ppid" = "0" ] || [ "$walk_ppid" = "1" ]; } && break
  walk_pid="$walk_ppid"
done

if [ "$MODE" = "new-grid" ]; then
  WIN_ID="$(grid_main_window)"
  GRID="$(make_grid "$WIN_ID")" || die "osascript failed building the 4x2 grid"
  log "new-grid window=[$WIN_ID]"
  printf '%s\n' "$GRID" | awk 'NF { printf "slot%d=%s %s\n", ++n, $1, $2 }'
  exit 0
fi

# ------------------------------------------------------- session working files

TS="$(date '+%Y%m%d-%H%M%S')"
# ASCII-only slug: the session dir path is embedded in the AppleScript string.
asciify() { printf '%s' "$1" | LC_ALL=C tr -c 'A-Za-z0-9._-' '-' | sed 's/-\{2,\}/-/g; s/^-*//; s/-*$//'; }
SLUG="$(asciify "${NAME:-}")"
# A fully non-ASCII name (Japanese, emoji) slugs to nothing — fall back to the
# project directory name so the audit trail is still readable.
[ -n "$SLUG" ] || SLUG="$(asciify "$(basename "$WORK_DIR")")"
[ -n "$SLUG" ] || SLUG="session"
SESSION_DIR="$HOME/.claude/state/spawn-sessions/$TS-$SLUG"
mkdir -p "$SESSION_DIR" || die "cannot create $SESSION_DIR"

INSTRUCTIONS=""
if [ -n "$PROMPT_FILE" ]; then
  INSTRUCTIONS="$SESSION_DIR/instructions.md"
  cp "$PROMPT_FILE" "$INSTRUCTIONS" || die "cannot copy prompt file"
elif [ -n "$PROMPT_TEXT" ]; then
  INSTRUCTIONS="$SESSION_DIR/instructions.md"
  printf '%s\n' "$PROMPT_TEXT" > "$INSTRUCTIONS" || die "cannot write instructions"
fi

# Fixed ASCII bootstrap prompt. Everything variable lives in the file, so no
# quoting/newline/UTF-8 ever rides on the command line or AppleScript. The
# language line is there because this prompt is the session's first input, and
# an English first input pulls replies into English even when the instructions
# file is Japanese (2026-09-13).
BOOTSTRAP="Read $INSTRUCTIONS and follow the instructions in it. Do not wait for further confirmation to begin. Reply to the user in Japanese."

# Fix the session id up front so the registry can name it before claude starts.
# Codex has no such flag: its entry starts as pending:<key> (see the header).
CLAUDE_SESSION_ID=""; SPAWN_KEY=""; REG_ID=""
if [ "$AGENT" = claude ]; then
  CLAUDE_SESSION_ID="$(uuidgen | tr 'A-Z' 'a-z')"; REG_ID="$CLAUDE_SESSION_ID"
else
  SPAWN_KEY="$TS-$SLUG"; REG_ID="pending:$SPAWN_KEY"
fi
SELF="$(cd "$(dirname "$0")" && pwd -P)/$(basename "$0")"

LAUNCHER="$SESSION_DIR/launch.sh"
{
  echo '#!/bin/bash'
  echo "# generated by spawn-remote-session.sh at $TS (agent: $AGENT)"
  printf '%s\n' "$GRID_ENV_SCRUB"
  printf 'cd %s || exit 1\n' "$(sq "$WORK_DIR")"
  if [ "$AGENT" = claude ]; then
    printf '%s --session-id %s' "$(sq "$CLAUDE_BIN")" "$CLAUDE_SESSION_ID"
    if [ "$REMOTE_CONTROL" -eq 1 ]; then
      if [ -n "$NAME" ]; then
        # `=` binds the name to the flag; `--remote-control NAME PROMPT` would let
        # the optional-arg option and the positional prompt fight over the words.
        printf ' --remote-control=%s' "$(sq "$NAME")"
      else
        printf ' --remote-control'
      fi
    fi
    if [ -n "$NAME" ]; then
      # --remote-control names the Remote Control entry; --name is what shows up
      # in `claude agents` / ListAgents, which is how this session addresses it
      # later with SendMessage. Both are needed.
      printf ' --name %s' "$(sq "$NAME")"
    fi
    if [ -n "$INSTRUCTIONS" ]; then
      printf ' %s' "$(sq "$BOOTSTRAP")"
    fi
    printf '\n'
  else
    # Codex: the bootstrap line is the TUI's positional prompt. After a normal
    # exit the launcher forgets its registry entry itself; a crash never gets
    # here, so the entry stays for iterm-grid-restore.sh.
    # Claude-style usage bars: iTerm2 switches the pane to the "Asu Codex"
    # profile while codex is the foreground job (Automatic Profile Switching
    # rule `&codex*`), and codex-usage-bar.py fills that profile's status bar
    # until codex exits (2026-11-02).
    printf '/usr/bin/python3 -I %s --tty "$(tty)" --iterm-session "${ITERM_SESSION_ID:-}" >/dev/null 2>&1 &\n' "$(sq "$HOME/.claude/scripts/codex-usage-bar.py")"
    printf 'ASU_BAR_PID=$!\n'
    printf '%s' "$(sq "$CODEX_BIN")"
    [ -n "$INSTRUCTIONS" ] && printf ' %s' "$(sq "$BOOTSTRAP")"
    printf '\n'
    printf 'kill "$ASU_BAR_PID" 2>/dev/null; wait "$ASU_BAR_PID" 2>/dev/null\n'
    # SIGTERM (--close / end-session) kills the TUI before it restores the
    # terminal; without this the shell echoes mouse moves as `35;58;3M…`.
    printf '%s\n' "printf '$GRID_TERM_RESET_PRINTF'"
    printf '/bin/bash %s --forget %s >/dev/null 2>&1\n' "$(sq "$SELF")" "$(sq "$SPAWN_KEY")"
  fi
  # Once the agent exits, the slot goes back to a clean, empty shell (user request 2026-10-02).
  echo "printf '\\033[H\\033[2J\\033[3J'"   # wipe the leftovers: screen, then scrollback
} > "$LAUNCHER" || die "cannot write launcher"
chmod +x "$LAUNCHER"

CMD="/bin/bash $LAUNCHER"

if [ "$DRY_RUN" -eq 1 ]; then
  echo "dry_run=1"
  echo "agent=$AGENT"
  echo "session_dir=$SESSION_DIR"
  echo "work_dir=$WORK_DIR"
  echo "session_name=${NAME:-<default>}"
  echo "instructions=${INSTRUCTIONS:-<none>}"
  echo "launcher=$LAUNCHER"
  echo "caller_tty=${CALLER_TTY:-<none>}"
  echo "--- launch.sh ---"
  cat "$LAUNCHER"
  echo "--- typed into the new pane ---"
  echo "$CMD"
  exit 0
fi

# --------------------------------------------------------------------- launch

log "spawn agent=[$AGENT] name=[$NAME] dir=[$WORK_DIR] instructions=[$INSTRUCTIONS] caller_tty=[$CALLER_TTY]"

grid_lock || die "could not take the grid lock ($GRID_LOCK)"
CLAIM="$(grid_claim_slot)"
read -r SID NEW_TTY PLACEMENT <<<"$CLAIM"
if [ -z "$SID" ]; then grid_unlock; die "could not find or create a grid slot (Automation permission for iTerm2?)"; fi
OUT="$(/usr/bin/osascript 2>>"$LOG" <<APPLESCRIPT
tell application "iTerm"
$(find_session_as "$SID")
  tell s to write text "$CMD"
  return "$SID $NEW_TTY $PLACEMENT"
end tell
APPLESCRIPT
)"
ec=$?
if [ "$AGENT" = claude ]; then
  grid_reg_add "$CLAUDE_SESSION_ID" "$NAME" "$WORK_DIR" "$REMOTE_CONTROL" "" "$PLACEMENT"
else
  # A pending entry left on this pane by a launch that never reported is stale.
  old_pending="$(grid_reg_find_pending_codex "$NEW_TTY")"
  [ -n "$old_pending" ] && grid_reg_remove "$old_pending"
  grid_reg_add "$REG_ID" "$NAME" "$WORK_DIR" 0 "" "$PLACEMENT" codex "$NEW_TTY" "$SPAWN_KEY"
fi
sleep 0.5   # the shell has the command; a second launch may now look for a slot
grid_unlock

if [ "$ec" -ne 0 ]; then
  grid_reg_remove "$REG_ID"
  echo "error: osascript failed (exit=$ec)." >&2
  echo "       Check System Settings > Privacy & Security > Automation:" >&2
  echo "       the parent process must be allowed to control iTerm2." >&2
  log "ERROR osascript exit=$ec"
  exit "$ec"
fi

read -r SID NEW_TTY PLACEMENT <<<"$OUT"
log "spawned agent=[$AGENT] session=[$SID] tty=[$NEW_TTY] placement=[$PLACEMENT] registry=[$REG_ID]"

echo "agent=$AGENT"
echo "session_id=${SID:-unknown}"
echo "tty=${NEW_TTY:-unknown}"
echo "placement=${PLACEMENT:-unknown}"
if [ "$AGENT" = claude ]; then
  echo "claude_session_id=$CLAUDE_SESSION_ID"
else
  # The Codex SessionStart hook reports the thread id a few seconds after the
  # TUI starts; wait up to 8s for it, else print "pending" (see --resolve).
  cid="pending"; i=0
  while [ "$i" -lt 16 ]; do
    r="$(jq -r --arg k "$SPAWN_KEY" '[.[] | select((.spawnKey // "") == $k)] | last | .sessionId // empty' "$GRID_REGISTRY" 2>/dev/null)"
    case "$r" in ''|pending:*) sleep 0.5; i=$((i + 1)) ;; *) cid="$r"; break ;; esac
  done
  echo "codex_session_id=$cid"
  echo "registry_key=$SPAWN_KEY"
fi
echo "session_name=${NAME:-<default>}"
echo "session_dir=$SESSION_DIR"
echo "work_dir=$WORK_DIR"
echo "instructions=${INSTRUCTIONS:-<none>}"
echo "launcher=$LAUNCHER"
