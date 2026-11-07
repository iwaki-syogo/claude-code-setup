#!/usr/bin/env bash
# cba-focus-guard.sh - PreToolUse: stop CBA calls that bring Chrome to the front
#
# Blocks (exit 2):
#   - mcp__browser__cba_invoke with action "tabs_activate" (incl. detach: true)
#   - mcp__browser__set_device (device-stage opens/focuses its own window)
#   - Bash commands that raise Chrome: osascript ... Chrome ... activate /
#     frontmost / index, and `open -a ... Chrome` (repeated `activate` calls
#     are the usual source of the screen switching)
#
# Why: the user works on the same Mac while a session drives Chrome. These
# calls switch tabs / raise windows and break their focus. Blur-committed
# fields do not need focus: use `type` with `commit: true`.
#
# Escape hatch: after the user says YES in the same turn (AskUserQuestion),
#   touch ~/.claude/state/cba-focus-approval
# Allowed for 15 minutes after that touch. Codex runs this through
# ~/.codex/hooks/run.sh with HOOK_STATE_DIR=~/.codex/state, so its approval
# file lives there (a Codex session never writes Claude's state).
#
# No `set -e`: every deny path uses the printf builtin and ends in exit 2.
# If the payload cannot be evaluated (no jq), fail closed only for the
# tools this hook targets.

PATH="${PATH:+${PATH}:}/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"
APPROVAL="${HOOK_STATE_DIR:-$HOME/.claude/state}/cba-focus-approval"

input="$(cat 2>/dev/null)"

deny() {
  printf '%s\n' "BLOCKED by cba-focus-guard: $1" \
    "This brings Chrome to the front and takes the user's screen." \
    "- Blur-committed fields: use mcp__browser__type with commit: true (no focus needed)." \
    "- Frozen rendering: check with read_page / wait instead of activating." \
    "- If foreground is truly required: ask the user with AskUserQuestion, and only after a YES run" \
    "  'touch $APPROVAL' (valid 15 min), then retry." >&2
  exit 2
}

approved() {
  local f="$APPROVAL" now mt
  [[ -f "$f" ]] || return 1
  now=$(date +%s) || return 1
  mt=$(stat -f %m "$f" 2>/dev/null) || return 1
  (( now - mt <= 900 ))
}

if ! command -v jq >/dev/null 2>&1; then
  case "$input" in
    *'"mcp__browser__set_device"'*|*tabs_activate*|*osascript*Chrome*|*open\ -a*Chrome*) deny "jq unavailable; cannot evaluate payload" ;;
  esac
  exit 0
fi

tool="$(printf '%s' "$input" | jq -r '.tool_name // empty' 2>/dev/null)"
case "$tool" in
  mcp__browser__set_device)
    approved || deny "set_device opens and focuses a device window" ;;
  mcp__browser__cba_invoke)
    action="$(printf '%s' "$input" | jq -r '.tool_input.action // empty' 2>/dev/null)"
    if [[ "$action" == "tabs_activate" ]]; then
      approved || deny "cba_invoke tabs_activate switches the visible tab/window"
    fi ;;
  Bash)
    cmd="$(printf '%s' "$input" | jq -r '.tool_input.command // empty' 2>/dev/null)"
    if [[ "$cmd" =~ osascript.*Chrome.*(activate|set[[:space:]]+frontmost|set[[:space:]]+index) ]] \
       || [[ "$cmd" =~ osascript.*set[[:space:]]+frontmost.*Chrome ]] \
       || [[ "$cmd" =~ open[[:space:]]+(-[a-zA-Z]+[[:space:]]+)*-a[[:space:]]+[\"\']?(Google[[:space:]])?Chrome ]]; then
      approved || deny "this Bash command raises Chrome to the front"
    fi ;;
esac
exit 0
