# iterm-grid.sh — shared helpers for the iTerm2 4x2 session grid.
# Sourced (bash 3.2 compatible) by spawn-remote-session.sh, iterm-move-to-grid.sh,
# iterm-grid-restore.sh, remote-end-session.sh and the SessionEnd close hook.
#
# Model (design of this tool, an example of the author's setup):
# - Grid panes are TAGGED with the iTerm2 session variable user.asuGridSlot=<1..8>
#   when make_grid creates them. Only tagged panes are slots; a pane the user
#   opened by hand is never typed into.
# - The MAIN grid window is the window holding the most tagged panes (first on a
#   tie). New sessions always go there, whatever window is in front.
# - A slot is free when its tty runs nothing but login + shell. A slot whose
#   claude is gone but left orphans (e.g. an MCP server) is cleaned and reused.
# - Slot claiming is serialised with a lock so two launches never pick the
#   same pane.
# - The registry (state/grid-registry.json) lists the sessions running in the
#   grid so iterm-grid-restore.sh can reopen them after iTerm2 goes down.
#
# Callers must define LOG (a file path) before sourcing.

GRID_STATE="$HOME/.claude/state"
GRID_LOCK="$GRID_STATE/grid.lock"
GRID_REGISTRY="$GRID_STATE/grid-registry.json"
GRID_REG_LOCK="$GRID_STATE/grid-registry.lock"
GRID_SHELLRE='^(\/usr\/bin\/login|login|-?zsh|-?bash|\/bin\/zsh|\/bin\/bash)$'
GRID_CLAUDERE='\/claude$|^claude$'
# Any coding agent a pane may host, matched against `ps -o args=` (not comm).
# Codex runs as a native `codex` binary (npm vendor dir, or ChatGPT.app
# .../MacOS/codex) under a `node .../@openai/codex/bin/codex.js` launcher.
# Plain `node` is NOT an agent: claude's own MCP servers are node children, and
# they are exactly the orphans the slot cleanup exists to remove.
GRID_AGENTRE='(^|/)(claude|codex)( |$)|@openai/codex|codex\.js'

# True when a session's working directory is a throwaway one: a temp dir
# (scratchpads, test repos) or a directory that no longer exists. Such sessions
# are neither registered nor reopened (otherwise test sessions run in scratchpad
# repos would stay in the registry and be reopened next to the real ones after
# iTerm2 restarts).
grid_cwd_is_throwaway() {
  local d="${1:-}"
  [ -n "$d" ] || return 1
  case "$d" in
    /tmp|/tmp/*|/private/tmp|/private/tmp/*|/var/folders/*|/private/var/folders/*) return 0 ;;
  esac
  [ -d "$d" ] || return 0
  return 1
}

# A bash line for generated launchers: clear the variables of the calling
# Claude Code process so the new session starts without inheriting the caller's
# environment. Also used before starting iTerm2 from a script.
GRID_ENV_SCRUB='for v in $(env | sed -nE '"'"'s/^(CLAUDECODE|CLAUDE_CODE_[A-Za-z0-9_]*|CLAUDE_PID|CLAUDE_PLUGIN_[A-Za-z0-9_]*|CLAUDE_EFFORT)=.*/\1/p'"'"'); do unset "$v"; done'

# ------------------------------------------------------------------ locking

# mkdir is atomic; a lock older than 60s is from a crashed holder and is taken.
_grid_lock_acquire() {
  local dir="$1" i
  for i in $(seq 1 300); do            # up to ~30s
    if mkdir "$dir" 2>/dev/null; then echo $$ > "$dir/pid"; return 0; fi
    local age=$(( $(date +%s) - $(stat -f %m "$dir" 2>/dev/null || date +%s) ))
    if [ "$age" -gt 60 ]; then rm -rf "$dir"; continue; fi
    sleep 0.1
  done
  return 1
}
grid_lock()   { _grid_lock_acquire "$GRID_LOCK"; }
grid_unlock() { rm -rf "$GRID_LOCK"; }

# ------------------------------------------------------------------ AppleScript bits

# AppleScript fragment: set `s` to the session whose id is $1, or return a marker.
find_session_as() {
  cat <<APPLESCRIPT
  set s to missing value
  repeat with w in windows
    repeat with t in tabs of w
      repeat with x in sessions of t
        if (id of x as text) is "$1" then set s to x
      end repeat
    end repeat
  end repeat
  if s is missing value then return "__NO_SUCH_SESSION__"
APPLESCRIPT
}

# Type $2 (ASCII only) into session $1, followed by Return.
grid_write() {
  /usr/bin/osascript >/dev/null 2>>"$LOG" <<APPLESCRIPT
tell application "iTerm"
$(find_session_as "$1")
  tell s to write text "$2"
end tell
APPLESCRIPT
}

# Wipe a pane after its claude has exited (screen + scrollback),
# so what is left is a clean shell. Only types when nothing but login + shell
# runs on the tty — never into a live program.
grid_clear_pane() {   # session_id tty
  tty_is_free "$2" || return 0
  # Screen first, then scrollback: iTerm2 moves an erased screen into the
  # scrollback, so the reverse order (what `clear` sends) leaves it behind.
  # Modes first: a killed TUI (Codex on SIGTERM) leaves mouse tracking on and
  # the shell then echoes every pointer move as `35;58;3M…` junk.
  printf '%s\033[H\033[2J\033[3J' "$GRID_TERM_RESET" > "$2" 2>/dev/null || return 0
  grid_write "$1" ""
}

# Every tagged slot, in window / tab / layout order:
#   "<window_id> <tab#> <slot#> <session_id> <tty>"
grid_slots() {
  /usr/bin/osascript 2>>"$LOG" <<'APPLESCRIPT'
tell application "iTerm"
  set out to ""
  repeat with w in windows
    set ti to 0
    repeat with t in tabs of w
      set ti to ti + 1
      repeat with x in sessions of t
        set v to ""
        try
          set v to (variable of x named "user.asuGridSlot")
        end try
        if v is not missing value and v is not "" then
          set out to out & (id of w as text) & " " & ti & " " & v & " " & (id of x as text) & " " & (tty of x as text) & linefeed
        end if
      end repeat
    end repeat
  end repeat
  return out
end tell
APPLESCRIPT
}

# Window id of the main grid (most tagged slots, first on a tie), or "".
grid_main_window() {
  grid_slots | awk 'NF { if (!($1 in c)) order[++n] = $1; c[$1]++ }
    END { best = ""; bc = 0; for (i = 1; i <= n; i++) if (c[order[i]] > bc) { bc = c[order[i]]; best = order[i] } print best }'
}

# Add a tab with an empty, tagged 4x2 grid to window $1 (or a new window when
# $1 is empty). Prints "<session_id> <tty>" for slots 1..8 (reading order).
# Build order keeps every split a clean halving: top/bottom first, then each row
# is cut in half and each half in half again.
make_grid() {
  /usr/bin/osascript 2>>"$LOG" <<APPLESCRIPT
on splitPane(x, vertical)
  tell application "iTerm"
    tell x
      if vertical then
        try
          set y to (split vertically with profile "Asu")
        on error
          set y to (split vertically with default profile)
        end try
      else
        try
          set y to (split horizontally with profile "Asu")
        on error
          set y to (split horizontally with default profile)
        end try
      end if
    end tell
  end tell
  return y
end splitPane

tell application "iTerm"
  if "$1" is "" then
    try
      set tw to (create window with profile "Asu")
    on error
      set tw to (create window with default profile)
    end try
    set nt to current tab of tw
  else
    -- ${1:-0}: AppleScript compiles both branches, so an empty $1 must still parse
    set tw to (first window whose id is ${1:-0})
    tell tw
      try
        set nt to (create tab with profile "Asu")
      on error
        set nt to (create tab with default profile)
      end try
    end tell
  end if
  set p1 to current session of nt
end tell
set p5 to my splitPane(p1, false)
set p3 to my splitPane(p1, true)
set p2 to my splitPane(p1, true)
set p4 to my splitPane(p3, true)
set p7 to my splitPane(p5, true)
set p6 to my splitPane(p5, true)
set p8 to my splitPane(p7, true)
tell application "iTerm"
  set out to ""
  set n to 0
  repeat with x in {p1, p2, p3, p4, p5, p6, p7, p8}
    set n to n + 1
    tell x to set variable named "user.asuGridSlot" to (n as text)
    set out to out & (id of x as text) & " " & (tty of x as text) & linefeed
  end repeat
  return out
end tell
APPLESCRIPT
}

# ------------------------------------------------------------------ tty state

tty_claude_pids() { /bin/ps -t "$(basename "$1")" -o pid=,comm= 2>/dev/null | awk -v re="$GRID_CLAUDERE" '$2 ~ re {print $1}'; }
tty_agent_pids()  { /bin/ps -t "$(basename "$1")" -o pid=,args= 2>/dev/null | awk -v re="$GRID_AGENTRE" '{ pid = $1; sub(/^[ \t]*[0-9]+[ \t]+/, ""); if ($0 ~ re) print pid }'; }
tty_other_pids()  { /bin/ps -t "$(basename "$1")" -o pid=,comm= 2>/dev/null | awk -v re="$GRID_SHELLRE" '$2 !~ re {print $1}'; }

# Free = the tty runs nothing but login + its shell.
tty_is_free() {
  local comms; comms="$(/bin/ps -t "$(basename "$1")" -o comm= 2>/dev/null)"
  [ -n "$comms" ] || return 1
  printf '%s\n' "$comms" | awk -v re="$GRID_SHELLRE" '{ if ($1 !~ re) bad = 1 } END { exit bad ? 1 : 0 }'
}

# Kill what is left on a tty besides login + shell (HUP, then KILL survivors).
tty_clear_orphans() {
  local p; p="$(tty_other_pids "$1" | tr '\n' ' ')"
  [ -n "${p// /}" ] || return 0
  kill -HUP $p 2>/dev/null; sleep 0.5
  p="$(tty_other_pids "$1" | tr '\n' ' ')"
  [ -n "${p// /}" ] && kill -KILL $p 2>/dev/null
  return 0
}

# ------------------------------------------------------------------ claiming

# Pick a free slot in the main grid (making a grid tab if there is none).
# MUST be called while holding grid_lock. Prints "<session_id> <tty> <placement>".
# $1 (optional): a tty to treat as free even though it is busy (the session
# being moved out of it lives there right now).
grid_claim_slot() {
  local self_tty="${1:-}" main slots line wid tab slot sid tty
  slots="$(grid_slots)"
  main="$(printf '%s\n' "$slots" | awk 'NF { if (!($1 in c)) order[++n] = $1; c[$1]++ }
    END { best = ""; bc = 0; for (i = 1; i <= n; i++) if (c[order[i]] > bc) { bc = c[order[i]]; best = order[i] } print best }')"
  if [ -n "$main" ]; then
    while read -r wid tab slot sid tty; do
      [ -n "$sid" ] && [ "$wid" = "$main" ] || continue
      [ "$tty" = "$self_tty" ] && continue
      if tty_is_free "$tty"; then echo "$sid $tty tab$tab-slot$slot"; return 0; fi
      # claude gone but something it spawned is still attached: clean and reuse.
      # Never when another agent (Codex, or a node-launched CLI) is on the tty:
      # those are live sessions, not orphans (2026-10-07: Codex panes in the grid).
      if [ -z "$(tty_agent_pids "$tty")" ]; then
        log "grid: clearing orphans on $tty (tab$tab-slot$slot)"
        tty_clear_orphans "$tty"
        if tty_is_free "$tty"; then echo "$sid $tty tab$tab-slot$slot"; return 0; fi
      fi
    done <<<"$(printf '%s\n' "$slots" | sort -k1,1 -s -k2,2n -k3,3n)"
  fi
  local grid
  grid="$(make_grid "$main")" || return 1
  read -r sid tty <<<"$(printf '%s\n' "$grid" | sed -n '1p')"
  sleep 1   # let the fresh shells print their prompt before typing into one
  [ -n "$main" ] && echo "$sid $tty new-grid-tab-slot1" || echo "$sid $tty new-grid-window-slot1"
}

# ------------------------------------------------------------------ registry

# Entry: { sessionId, name, cwd, remoteControl (bool), extraArgs (string), slot, at,
#          pid, pidStart }  (pid fields: set by grid_reg_set_pid once claude runs)
grid_reg_add() {   # sessionId name cwd rc(0/1) extraArgs slot [agent] [tty] [spawnKey]
  # Every writer comes through here, so throwaway dirs are refused once.
  grid_cwd_is_throwaway "$3" && return 0
  _grid_lock_acquire "$GRID_REG_LOCK" || return 1
  local cur; cur="$(cat "$GRID_REGISTRY" 2>/dev/null)"; [ -n "$cur" ] || cur='[]'
  # agent / tty / spawnKey (2026-11-01, Codex sessions) are written only when
  # given, so claude entries keep their shape. A re-add keeps what the old
  # entry carried (pid, pidStart, transcriptPath and those three).
  printf '%s' "$cur" | jq --arg id "$1" --arg name "$2" --arg cwd "$3" --argjson rc "$([ "$4" = 1 ] && echo true || echo false)" \
      --arg extra "$5" --arg slot "$6" --arg at "$(date '+%Y-%m-%dT%H:%M:%S')" \
      --arg agent "${7:-}" --arg tty "${8:-}" --arg key "${9:-}" \
      '([.[] | select(.sessionId == $id)] | first // {}) as $old
       | [.[] | select(.sessionId != $id)]
         + [ {sessionId:$id, name:$name, cwd:$cwd, remoteControl:$rc, extraArgs:$extra, slot:$slot, at:$at}
             + ($old | {pid, pidStart, transcriptPath, agent, tty, spawnKey} | with_entries(select(.value != null)))
             + (if $agent != "" then {agent:$agent} else {} end)
             + (if $tty != "" then {tty:$tty} else {} end)
             + (if $key != "" then {spawnKey:$key} else {} end) ]' \
      > "$GRID_REGISTRY.tmp" && mv -f "$GRID_REGISTRY.tmp" "$GRID_REGISTRY"
  rm -rf "$GRID_REG_LOCK"
}

# Record which claude process runs entry $1 (pid $2). No-op when $1 is not listed.
grid_reg_set_pid() {   # sessionId pid
  [ -f "$GRID_REGISTRY" ] || return 0
  local st; st="$(pid_start "$2")"; [ -n "$st" ] || return 0
  _grid_lock_acquire "$GRID_REG_LOCK" || return 1
  jq --arg id "$1" --arg p "$2" --arg s "$st" 'map(if .sessionId == $id then . + {pid:$p, pidStart:$s} else . end)' \
    "$GRID_REGISTRY" > "$GRID_REGISTRY.tmp" && mv -f "$GRID_REGISTRY.tmp" "$GRID_REGISTRY"
  rm -rf "$GRID_REG_LOCK"
}

grid_reg_remove() {   # sessionId
  [ -f "$GRID_REGISTRY" ] || return 0
  _grid_lock_acquire "$GRID_REG_LOCK" || return 1
  jq --arg id "$1" '[.[] | select(.sessionId != $id)]' "$GRID_REGISTRY" > "$GRID_REGISTRY.tmp" \
    && mv -f "$GRID_REGISTRY.tmp" "$GRID_REGISTRY"
  rm -rf "$GRID_REG_LOCK"
}

# ------------------------------------------------------------------ claude process facts
# Claude Code 2.1.28x no longer writes ~/.claude/sessions/<pid>.json for every
# process (only <pid>.<hash>.key), so each fact below reads that file when it is
# there and otherwise falls back to the grid registry (pid recorded by the
# SessionStart hook) and the process's own arguments.

# Start time of pid $1 as ps prints it ("" when gone): a pid + start time pair
# names one process, so a reused pid never matches an old registry entry.
pid_start() { LC_ALL=C "${GRID_PS:-/bin/ps}" -o lstart= -p "$1" 2>/dev/null | sed 's/ *$//'; }   # GRID_PS: test stub (2026-11-01)

# Session id of claude pid $1 (or "").
#   1. sessions/<pid>.json  2. registry entry carrying this pid + start time
#   (follows /clear, which changes the id but not the arguments)
#   3. --resume / -r / --session-id in the arguments.
pid_session_id() {
  local pid="$1" id="" st args
  id="$(jq -r '.sessionId // empty' "$HOME/.claude/sessions/$pid.json" 2>/dev/null)"
  if [ -z "$id" ] && [ -s "$GRID_REGISTRY" ]; then
    st="$(pid_start "$pid")"
    [ -n "$st" ] && id="$(jq -r --arg p "$pid" --arg s "$st" \
      '[.[] | select((.pid // "") == $p and (.pidStart // "") == $s)] | sort_by(.at) | last | .sessionId // empty' "$GRID_REGISTRY" 2>/dev/null)"
  fi
  if [ -z "$id" ]; then
    args="$(/bin/ps -o args= -p "$pid" 2>/dev/null)"
    id="$(printf '%s\n' "$args" | sed -nE 's/.*(--resume|-r|--session-id)[ =]([0-9a-fA-F-]{36}).*/\2/p' | head -1)"
  fi
  printf '%s' "$id"
}

# Session id of the claude running on tty $1.
tty_session_id() {
  local pid; pid="$(tty_claude_pids "$1" | head -1)"
  [ -n "$pid" ] && pid_session_id "$pid"
}

# Session ids of every claude process alive right now, one per line.
live_session_ids() {
  local pid
  for pid in $(/bin/ps -axo pid=,comm= | awk -v re="$GRID_CLAUDERE" '$2 ~ re {print $1}'); do
    pid_session_id "$pid"; echo
  done | grep -v '^$' | sort -u
}

# Transcript file of session id $1 (or "").
session_transcript() { [ -n "$1" ] && ls "$HOME"/.claude/projects/*/"$1".jsonl 2>/dev/null | head -1; }

# idle / busy / waiting for claude pid $1. From sessions/<pid>.json when present;
# otherwise from the transcript: idle only when the last turn record is an
# assistant reply that ended the turn and nothing was written for 5s. A pending
# tool call (permission prompt, AskUserQuestion) or an unanswered user message
# counts as busy, so callers never cut into it.
pid_status() {
  local pid="$1" st id t age
  st="$(jq -r '.status // empty' "$HOME/.claude/sessions/$pid.json" 2>/dev/null)"
  [ -n "$st" ] && { printf '%s' "$st"; return; }
  id="$(pid_session_id "$pid")"; t="$(session_transcript "$id")"
  [ -n "$t" ] || { printf unknown; return; }
  age=$(( $(date +%s) - $(stat -f %m "$t") ))
  st="$(tail -200 "$t" | jq -r 'select(.type == "user" or .type == "assistant") | "\(.type) \(.message.stop_reason // "")"' 2>/dev/null | tail -1)"
  case "$st" in
    "assistant end_turn"|"assistant stop_sequence") [ "$age" -ge 5 ] && printf idle || printf busy ;;
    *) printf busy ;;
  esac
}

# Display name of claude pid $1: sessions/<pid>.json, else --name / --remote-control=.
pid_name() {
  local pid="$1" n args
  n="$(jq -r '.name // empty' "$HOME/.claude/sessions/$pid.json" 2>/dev/null)"
  if [ -z "$n" ]; then
    args="$(/bin/ps -o args= -p "$pid" 2>/dev/null)"
    n="$(printf '%s\n' "$args" | sed -nE 's/.*--name[ =]([^ ]+).*/\1/p' | head -1)"
    [ -n "$n" ] || n="$(printf '%s\n' "$args" | sed -nE 's/.*--remote-control=([^ ]+).*/\1/p' | head -1)"
  fi
  printf '%s' "$n"
}

# Working directory of claude pid $1.
pid_cwd() {
  local c
  c="$(jq -r '.cwd // empty' "$HOME/.claude/sessions/$1.json" 2>/dev/null)"
  [ -n "$c" ] || c="$(/usr/sbin/lsof -a -p "$1" -d cwd -Fn 2>/dev/null | sed -n 's/^n//p' | head -1)"
  printf '%s' "$c"
}

# Single-quote for bash, UTF-8 safe (printf %q on bash 3.2 mangles multibyte).
sq() { printf "'%s'" "$(printf '%s' "$1" | sed "s/'/'\\\\''/g")"; }

# ------------------------------------------------------------------ codex (2026-11-01)
# A grid slot may host a Codex TUI instead of claude. Codex is a node launcher
# (`node .../@openai/codex/bin/codex.js`, matched by GRID_AGENTRE) that runs the
# native binary whose comm ends in `/codex`; the launcher forwards SIGINT/
# SIGTERM/SIGHUP to it. Codex TUIs are clients of a shared background daemon
# (`codex app-server`, no tty), and ChatGPT.app / the VS Code extension run
# their own app-servers under the same name — so a Codex *session* in the grid
# is "a native codex with a tty whose first subcommand is not a non-TUI one".
# Everything below is new; the claude functions above are untouched. New code
# calls ps / osascript through GRID_PS / GRID_OSASCRIPT so tests can stub them.
GRID_PS="${GRID_PS:-/bin/ps}"
GRID_OSASCRIPT="${GRID_OSASCRIPT:-/usr/bin/osascript}"
GRID_CODEX_HOME="${CODEX_HOME:-$HOME/.codex}"
GRID_CODEXRE='\/codex$|^codex$'
# Signal that ends a Codex TUI cleanly (claude keeps SIGHUP). TERM is the
# conventional graceful signal for the Rust binary; switch to HUP if the e2e
# shows a broken terminal after exit.
GRID_CODEX_CLOSE_SIG="${GRID_CODEX_CLOSE_SIG:-TERM}"
# Terminal modes a TUI leaves on when it is killed instead of exiting (Codex on
# SIGTERM, 2026-11-02: mouse tracking kept reporting into the shell as
# `35;58;3M…`): mouse (1000/1002/1003/1006/1015), focus events (1004),
# bracketed paste (2004), kitty keyboard flags, modifyOtherKeys, alternate
# screen (1049), hidden cursor, and the OSC 9;4 progress band codex-usage-bar.py
# shows while a Codex turn runs (in case the updater was SIGKILLed with it lit).
# All are "off" requests: harmless on a clean pane.
GRID_TERM_RESET_PRINTF='\033[?1000l\033[?1002l\033[?1003l\033[?1006l\033[?1015l\033[?1004l\033[?2004l\033[<u\033[>4;0m\033[?1049l\033[?25h\033]9;4;0\007'
GRID_TERM_RESET="$(printf "$GRID_TERM_RESET_PRINTF")"
# First non-option argument that means "not an interactive session".
GRID_CODEX_SUBCMDS=' exec e review login logout mcp plugin app-server remote-control app completion update doctor sandbox debug apply a queue archive delete migrate-rollouts unarchive cloud exec-server features help agents '
# Options of `codex` that take a value as the next token (so that token is not
# mistaken for a subcommand or prompt).
GRID_CODEX_VALOPTS=' -c --config -m --model -p --profile -s --sandbox -a --ask-for-approval -C --cd --add-dir -i --image --remote --local-provider --enable --disable --remote-auth-token-env '

# Native codex pids on tty $1 (the node launcher is not counted).
tty_codex_pids() { "$GRID_PS" -t "$(basename "$1")" -o pid=,comm= 2>/dev/null | awk -v re="$GRID_CODEXRE" '$2 ~ re {print $1}'; }

# claude / codex / "" for pid $1 (by comm).
pid_agent() {
  local c; c="$("$GRID_PS" -o comm= -p "$1" 2>/dev/null | sed 's/ *$//')"
  case "$c" in
    */claude|claude) printf claude ;;
    */codex|codex)   printf codex ;;
  esac
}

# claude / codex / both / "" for tty $1.
tty_agent() {
  local comms c k
  comms="$("$GRID_PS" -t "$(basename "$1")" -o comm= 2>/dev/null)"
  c="$(printf '%s\n' "$comms" | awk -v re="$GRID_CLAUDERE" '$1 ~ re' | head -1)"
  k="$(printf '%s\n' "$comms" | awk -v re="$GRID_CODEXRE" '$1 ~ re' | head -1)"
  if [ -n "$c" ] && [ -n "$k" ]; then printf both
  elif [ -n "$c" ]; then printf claude
  elif [ -n "$k" ]; then printf codex
  fi
}

# True when codex pid $1 is an interactive session (TUI): its first argument
# that is neither an option nor an option's value is absent, `resume`, `fork`,
# or free text — not one of GRID_CODEX_SUBCMDS.
codex_pid_is_tui() {
  local args; args="$("$GRID_PS" -o args= -p "$1" 2>/dev/null)"
  [ -n "$args" ] || return 1
  printf '%s\n' "$args" | awk -v subs="$GRID_CODEX_SUBCMDS" -v vals="$GRID_CODEX_VALOPTS" '
    { skip = 0
      for (i = 2; i <= NF; i++) {
        if (skip) { skip = 0; continue }
        if ($i ~ /^-/) { if ($i !~ /=/ && index(vals, " " $i " ")) skip = 1; continue }
        if (index(subs, " " $i " ")) exit 1
        exit 0
      }
      exit 0 }'
}

# Pids of every Codex TUI alive right now (native, with a tty, interactive).
codex_tui_pids() {
  local pid
  "$GRID_PS" -axo pid=,tty=,comm= 2>/dev/null | awk -v re="$GRID_CODEXRE" '$2 != "??" && $2 != "?" && $3 ~ re {print $1}' \
  | while read -r pid; do codex_pid_is_tui "$pid" && echo "$pid"; done
}

# Session (thread) id of codex pid $1: the registry entry carrying this pid +
# start time, else a `resume <uuid>` argument. Codex writes no sessions/<pid>.json.
pid_codex_session_id() {
  local pid="$1" id="" st args
  if [ -s "$GRID_REGISTRY" ]; then
    st="$(pid_start "$pid")"
    [ -n "$st" ] && id="$(jq -r --arg p "$pid" --arg s "$st" \
      '[.[] | select((.agent // "") == "codex" and (.pid // "") == $p and (.pidStart // "") == $s)] | sort_by(.at) | last | .sessionId // empty' "$GRID_REGISTRY" 2>/dev/null)"
  fi
  if [ -z "$id" ]; then
    args="$("$GRID_PS" -o args= -p "$pid" 2>/dev/null)"
    id="$(printf '%s\n' "$args" | sed -nE 's/.*[[:space:]](resume|fork)[[:space:]]+([0-9a-fA-F-]{36}).*/\2/p' | head -1)"
  fi
  printf '%s' "$id"
}

tty_codex_session_id() {
  local pid; pid="$(tty_codex_pids "$1" | head -1)"
  [ -n "$pid" ] && pid_codex_session_id "$pid"
}

# Session ids of every live Codex TUI (pending:<key> entries included).
live_codex_session_ids() {
  local pid
  for pid in $(codex_tui_pids); do pid_codex_session_id "$pid"; echo; done | grep -v '^$' | sort -u
}

# Session ids of every live claude AND codex session.
live_agent_session_ids() { { live_session_ids; live_codex_session_ids; } | grep -v '^$' | sort -u; }

# Rollout (transcript) of Codex session $1, or "" when it cannot be resumed:
# the registry's transcriptPath, else ~/.codex/sessions/**/rollout-*-<id>.jsonl(.zst),
# else "index:<id>" when ~/.codex/session_index.jsonl knows the id.
codex_session_transcript() {
  local id="$1" t
  [ -n "$id" ] || return 0
  t="$(jq -r --arg id "$id" '[.[] | select(.sessionId == $id)] | first | .transcriptPath // empty' "$GRID_REGISTRY" 2>/dev/null)"
  if [ -n "$t" ]; then
    [ -f "$t" ] && { printf '%s' "$t"; return 0; }
    [ -f "$t.zst" ] && { printf '%s' "$t.zst"; return 0; }
  fi
  t="$(ls "$GRID_CODEX_HOME"/sessions/*/*/*/rollout-*-"$id".jsonl* 2>/dev/null | head -1)"
  [ -n "$t" ] && { printf '%s' "$t"; return 0; }
  grep -q -F "\"id\":\"$id\"" "$GRID_CODEX_HOME/session_index.jsonl" 2>/dev/null && printf 'index:%s' "$id"
  return 0
}

# Name of Codex session $1 as last written to session_index.jsonl (a /rename).
codex_thread_name() {
  grep -F "\"id\":\"$1\"" "$GRID_CODEX_HOME/session_index.jsonl" 2>/dev/null | tail -1 | jq -r '.thread_name // empty' 2>/dev/null
}

# True when ~/.codex/config.toml trusts directory $1 (exact project path, or
# the git top level that contains it). An untrusted cwd makes the TUI open
# with a trust prompt. Trust is per project root, so ancestors do not count.
codex_trusted_dir() {
  local d="$1" cfg="$GRID_CODEX_HOME/config.toml" trusted top
  [ -n "$d" ] && [ -f "$cfg" ] || return 1
  trusted="$(awk '
    /^\[projects\."/ { p = $0; sub(/^\[projects\."/, "", p); sub(/"\][[:space:]]*$/, "", p); cur = p; next }
    /^\[/ { cur = ""; next }
    cur != "" && $0 ~ /^trust_level[[:space:]]*=[[:space:]]*"trusted"/ { print cur }
  ' "$cfg")"
  printf '%s\n' "$trusted" | grep -qxF "$d" && return 0
  top="$(git -C "$d" rev-parse --show-toplevel 2>/dev/null)"
  [ -n "$top" ] && printf '%s\n' "$trusted" | grep -qxF "$top" && return 0
  return 1
}

# iTerm2 session id of the pane whose tty is $1 ("" when iTerm2 is not running
# or no pane has that tty). Never launches iTerm2.
grid_pane_for_tty() {
  "$GRID_OSASCRIPT" 2>>"$LOG" <<APPLESCRIPT | tr -d '[:space:]'
if application "iTerm" is running then
  tell application "iTerm"
    repeat with w in windows
      repeat with t in tabs of w
        repeat with x in sessions of t
          if (tty of x as text) is "$1" then return (id of x as text)
        end repeat
      end repeat
    end repeat
  end tell
end if
return ""
APPLESCRIPT
}

# "tab<T>-slot<N>" of the tagged grid pane on tty $1, or "".
grid_slot_for_tty() { grid_slots | awk -v t="$1" '$5 == t { printf "tab%s-slot%s", $2, $3; exit }'; }

# Run "$@" detached from the caller, so it still runs after this command has
# finished.
# stderr goes to $GRID_DETACH_LOG (default: $LOG).
grid_detach() {
  GRID_DETACH_LOG="${GRID_DETACH_LOG:-$LOG}" /usr/bin/perl -e '
    use POSIX qw(setsid);
    exit 0 if fork();
    POSIX::setsid();
    exit 0 if fork();
    open STDIN, "<", "/dev/null"; open STDOUT, ">", "/dev/null";
    open STDERR, ">>", ($ENV{GRID_DETACH_LOG} || "/dev/null");
    exec @ARGV or exit 127;
  ' "$@"
}

# ---- registry additions (entries may carry agent / tty / spawnKey / transcriptPath)

# Set one string field of entry $1.
grid_reg_set_field() {   # sessionId key value
  [ -f "$GRID_REGISTRY" ] || return 0
  _grid_lock_acquire "$GRID_REG_LOCK" || return 1
  jq --arg id "$1" --arg k "$2" --arg v "$3" 'map(if .sessionId == $id then . + {($k): $v} else . end)' \
    "$GRID_REGISTRY" > "$GRID_REGISTRY.tmp" && mv -f "$GRID_REGISTRY.tmp" "$GRID_REGISTRY"
  rm -rf "$GRID_REG_LOCK"
}

# Give entry $1 the session id $2 (a pending:<key> entry learning its uuid, or
# a thread replaced by /new). Everything else (pid, slot, name…) is kept; an
# existing entry with id $2 is merged into it and dropped.
grid_reg_rename_id() {   # oldId newId
  [ -f "$GRID_REGISTRY" ] || return 0
  _grid_lock_acquire "$GRID_REG_LOCK" || return 1
  jq --arg o "$1" --arg n "$2" '
    ([.[] | select(.sessionId == $n)] | first // {}) as $dup
    | [.[] | select(.sessionId != $n)]
    | map(if .sessionId == $o then ($dup + . + {sessionId: $n}) else . end)' \
    "$GRID_REGISTRY" > "$GRID_REGISTRY.tmp" && mv -f "$GRID_REGISTRY.tmp" "$GRID_REGISTRY"
  rm -rf "$GRID_REG_LOCK"
}

# Remove entries whose sessionId OR spawnKey is $1.
grid_reg_remove_key() {   # key
  [ -f "$GRID_REGISTRY" ] || return 0
  _grid_lock_acquire "$GRID_REG_LOCK" || return 1
  jq --arg k "$1" '[.[] | select(.sessionId != $k and (.spawnKey // "") != $k)]' "$GRID_REGISTRY" > "$GRID_REGISTRY.tmp" \
    && mv -f "$GRID_REGISTRY.tmp" "$GRID_REGISTRY"
  rm -rf "$GRID_REG_LOCK"
}

# sessionId of the newest pending codex entry on tty $1 (or "").
grid_reg_find_pending_codex() {   # tty
  [ -s "$GRID_REGISTRY" ] || return 0
  jq -r --arg t "$1" '[.[] | select((.agent // "") == "codex" and (.sessionId | startswith("pending:")) and (.tty // "") == $t)] | sort_by(.at) | last | .sessionId // empty' "$GRID_REGISTRY" 2>/dev/null
}

# The entry with sessionId $1 as one JSON object (or "").
grid_reg_entry() {   # sessionId
  [ -s "$GRID_REGISTRY" ] || return 0
  jq -c --arg id "$1" '[.[] | select(.sessionId == $id)] | first // empty' "$GRID_REGISTRY" 2>/dev/null
}

# sessionId of the entry carrying pid $1 (any agent), by pid + start time.
grid_reg_id_for_pid() {   # pid
  local st; st="$(pid_start "$1")"
  [ -n "$st" ] && [ -s "$GRID_REGISTRY" ] || return 0
  jq -r --arg p "$1" --arg s "$st" '[.[] | select((.pid // "") == $p and (.pidStart // "") == $s)] | sort_by(.at) | last | .sessionId // empty' "$GRID_REGISTRY" 2>/dev/null
}
