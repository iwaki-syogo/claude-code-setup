#!/usr/bin/env bash
# screen-takeover-guard.sh - PreToolUse (Bash): stop commands that take over the
# user's screen unless the user approved it for a stated number of seconds.
#
# Targets (exit 2 without a valid approval):
#   - cliclick                      synthetic mouse / keyboard events
#   - osascript <file> / heredoc    the script body is invisible here: fail closed
#   - osascript -e '...' that contains activate / System Events / keystroke /
#     key code / click / frontmost  (inline, so it can be read)
# Read-only inline osascript (e.g. `get URL of active tab`) passes.
#
# Why: AppleScript run from a file can raise windows while the user is at the
# Mac. File-based osascript is also stopped here. Every screen
# takeover is approved with "what" and "about how many seconds".
#
# Approval file: ${HOOK_STATE_DIR:-~/.claude/state}/screen-approval.json
#   {"what":"<what will be done>","seconds":<N>,"granted_at":<epoch seconds>}
# Valid while granted_at <= now <= granted_at + seconds. Write it only after the
# user said YES, in the same turn, to a question that named both the action and
# the duration. One approval = one attempt; a retry needs a new question.
#
# No `set -e`: every deny path uses the printf builtin and ends in exit 2.
# "Cannot evaluate" (no jq, broken payload) is exit 2 when the raw input even
# mentions a target, never a silent allow. stdin is read with the `read`
# builtin: `cat` is not resolvable on an empty PATH, and an empty input would
# let the target checks pass silently.

PATH="${PATH:+${PATH}:}/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"
STATE_DIR="${HOOK_STATE_DIR:-$HOME/.claude/state}"
APPROVAL="$STATE_DIR/screen-approval.json"
HEALTH="$STATE_DIR/hook-health/screen-takeover-guard.log"

input=""
IFS= read -r -d "" input || true

health() {  # verdict reason
  local ts
  ts=$(date +%Y-%m-%dT%H:%M:%S%z 2>/dev/null) || ts="unknown"
  mkdir -p "${HEALTH%/*}" 2>/dev/null || true
  printf '{"ts":"%s","verdict":"%s","reason":"%s"}\n' "$ts" "$1" "$2" >> "$HEALTH" 2>/dev/null || true
}

deny() {
  health "deny" "$1"
  printf '%s\n' "BLOCKED by screen-takeover-guard: $1" \
    "This command takes over the user's screen (mouse, keyboard or window focus)." \
    "Before running it: ask with AskUserQuestion what you will do and about how many seconds" \
    "the screen will be taken. Only after a YES in the same turn, write the approval file:" \
    "  $APPROVAL" \
    "  {\"what\":\"<what>\",\"seconds\":<N>,\"granted_at\":<epoch seconds now>}" \
    "It expires granted_at + seconds later. One approval covers one attempt: ask again before a retry." >&2
  exit 2
}

approved() {
  [[ -f "$APPROVAL" ]] || return 1
  local now g s
  now=$(date +%s) || return 1
  g=$(jq -r '.granted_at // empty' "$APPROVAL" 2>/dev/null) || return 1
  s=$(jq -r '.seconds // empty' "$APPROVAL" 2>/dev/null) || return 1
  [[ "$g" =~ ^[0-9]+$ && "$s" =~ ^[0-9]+$ ]] || return 1
  (( s > 0 && now >= g && now <= g + s ))
}

mentions_target() { [[ "$input" == *cliclick* || "$input" == *osascript* ]]; }

if ! command -v jq >/dev/null 2>&1; then
  mentions_target && deny "jq is not resolvable on PATH; cannot evaluate payload"
  exit 0
fi
if ! printf '%s' "$input" | jq -e . >/dev/null 2>&1; then
  mentions_target && deny "payload was not parseable JSON"
  exit 0
fi

tool="$(printf '%s' "$input" | jq -r '.tool_name // empty' 2>/dev/null)"
[[ "$tool" == "Bash" ]] || exit 0
cmd="$(printf '%s' "$input" | jq -r '.tool_input.command // empty' 2>/dev/null)"

needs=""
if [[ "$cmd" =~ (^|[^[:alnum:]_.-])cliclick([^[:alnum:]_-]|$) ]]; then
  needs="cliclick sends real mouse/keyboard events"
elif [[ "$cmd" =~ (^|[^[:alnum:]_.-])osascript([^[:alnum:]_-]|$) ]]; then
  if [[ "$cmd" =~ \.applescript|\.scpt|\<\< ]] \
     || ! [[ "$cmd" =~ osascript[[:space:]]+(-[[:alpha:]]+[[:space:]]+)*-e[[:space:]] ]]; then
    needs="osascript from a file or stdin cannot be inspected here"
  elif [[ "$cmd" =~ activate|System\ Events|keystroke|key\ code|click|frontmost ]]; then
    needs="inline osascript drives the UI"
  fi
fi

if [[ -n "$needs" ]]; then
  approved || deny "$needs"
  health "allow-approved" "$needs"
else
  health "allow" "no-target"
fi
exit 0
