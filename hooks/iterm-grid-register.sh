#!/usr/bin/env bash
# SessionStart hook: record every Claude Code session that runs inside iTerm2 in
# the grid registry (state/grid-registry.json), so iterm-grid-restore.sh can
# reopen it after iTerm2 goes down — however the session was started (⌘N,
# /spawn-remote, typed by hand, resumed). Entries the launch scripts already
# wrote (with their slot) are left as they are.
# Removal happens on deliberate ends only (SessionEnd hook, --close,
# /end-session); a crash or iTerm2 quitting leaves the entry for the restore.
# Never blocks: always exits 0; the work runs fully detached.

command -v jq >/dev/null 2>&1 || PATH="/opt/homebrew/bin:$PATH"
LOG="$HOME/.claude/state/iterm-grid-register.log"

if [[ "${1:-}" != "__worker" ]]; then
  INPUT="$(cat 2>/dev/null || true)"
  [[ "${TERM_PROGRAM:-}" == "iTerm.app" ]] || exit 0
  # Claude Code tears down a hook's background children when the hook returns,
  # so the work is re-run fully detached (perl setsid double fork). The claude
  # pid is passed along because the detached worker is no longer its child.
  CPID=""; p=$$
  for _ in 1 2 3 4 5 6; do
    p="$(ps -o ppid= -p "$p" 2>/dev/null | tr -d ' ')"
    [[ -n "$p" && "$p" != 1 ]] || break
    if ps -o comm= -p "$p" 2>/dev/null | grep -qE '(^|/)claude$'; then CPID="$p"; break; fi
  done
  [[ -n "$CPID" ]] || exit 0
  HOOK_INPUT="$INPUT" /usr/bin/perl -e '
    use POSIX qw(setsid);
    exit 0 if fork();
    POSIX::setsid();
    exit 0 if fork();
    open STDIN, "<", "/dev/null"; open STDOUT, ">", "/dev/null"; open STDERR, ">>", $ENV{HOME} . "/.claude/state/iterm-grid-register.log";
    exec @ARGV or exit 127;
  ' /bin/bash "$0" __worker "$CPID"
  exit 0
fi

# ------------------------------------------------------------ detached worker
INPUT="${HOOK_INPUT:-}"
pid="${2:-}"
SID="$(printf '%s' "$INPUT" | jq -r '.session_id // empty' 2>/dev/null)"
CWD="$(printf '%s' "$INPUT" | jq -r '.cwd // empty' 2>/dev/null)"
[[ -n "$SID" && -n "$pid" ]] || exit 0
. "$HOME/.claude/scripts/lib/iterm-grid.sh" || exit 0
# Already listed (a launch script wrote it with its slot): only record which
# process runs it — that is how the session is recognised later (also after a
# /clear, which changes the id but not the process arguments).
if [[ -f "$GRID_REGISTRY" ]] && jq -e --arg id "$SID" 'any(.[]; .sessionId == $id)' "$GRID_REGISTRY" >/dev/null 2>&1; then
  grid_reg_set_pid "$SID" "$pid"
  exit 0
fi
args="$(ps -o args= -p "$pid" 2>/dev/null)"
[[ -n "$args" ]] || exit 0
# The session's display name (also auto names like "<user>-86") is in
# ~/.claude/sessions/<pid>.json, which may appear a moment after start.
name=""
for _ in 1 2 3 4 5 6; do
  name="$(jq -r '.name // empty' "$HOME/.claude/sessions/$pid.json" 2>/dev/null)"
  [[ -n "$name" ]] && break; sleep 1
done
[[ -z "$name" && "$args" =~ --name[[:space:]]+([^[:space:]]+) ]] && name="${BASH_REMATCH[1]}"
rc=0; [[ "$args" == *--remote-control* ]] && rc=1
extra=""; want=""
for tok in $args; do
  if [[ -n "$want" ]]; then extra="$extra $(sq "$tok")"; want=""; continue; fi
  case "$tok" in
    --model|--permission-mode|--agent|--add-dir) extra="$extra $tok"; want=1 ;;
    --model=*|--permission-mode=*|--agent=*|--add-dir=*) extra="$extra $(sq "$tok")" ;;
  esac
done
grid_reg_add "$SID" "$name" "${CWD:-$HOME}" "$rc" "$extra" "" \
  && grid_reg_set_pid "$SID" "$pid" \
  && printf '[%s] registered %s name=[%s] rc=%s\n' "$(date '+%F %T')" "$SID" "$name" "$rc" >> "$LOG"
exit 0
