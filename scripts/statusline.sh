#!/bin/bash
# Claude Code statusLine: usage limits (5h / weekly 7d) + context + git + dir.
#
# Reads the session JSON that Claude Code pipes on stdin and prints a
# multi-line status bar. Fully local: uses only jq / git / date.
# No network calls, no credential/keychain access.
#
# Schema reference: https://code.claude.com/docs/en/statusline
# Note: `rate_limits` is present only for Claude.ai Pro/Max subscribers, and
# only after the first API response in a session; each window may be absent.

RED=$'\033[31m'
GREEN=$'\033[32m'
YELLOW=$'\033[33m'
MAGENTA=$'\033[35m'
CYAN=$'\033[36m'
GRAY=$'\033[90m'
RESET=$'\033[0m'

input=$(cat)

# Bail out quietly on malformed / empty input.
if ! printf '%s' "$input" | jq -e . >/dev/null 2>&1; then
  exit 0
fi

jqr() { printf '%s' "$input" | jq -r "$1" 2>/dev/null; }

# Pick a color from a usage percentage (int): green/base < 50 <= yellow < 80 <= red.
color_for() {
  local pct=$1 base=${2:-$CYAN}
  if   [ "$pct" -ge 80 ]; then printf '%s' "$RED"
  elif [ "$pct" -ge 50 ]; then printf '%s' "$YELLOW"
  else                         printf '%s' "$base"
  fi
}

# Render a 10-wide progress bar for an int percentage.
bar() {
  local pct=$1 width=${2:-10} filled i out=""
  [ "$pct" -lt 0 ]   && pct=0
  [ "$pct" -gt 100 ] && pct=100
  filled=$((pct * width / 100))
  for ((i = 0; i < filled; i++)); do out+="█"; done
  for ((i = filled; i < width; i++)); do out+="░"; done
  printf '%s' "$out"
}

# rate_limits arrive only after a session's first API response, so a freshly
# resumed session would show no 5h/7d lines. Cache the latest object any
# session saw and fall back to it; a window whose reset time has passed is
# dropped instead of showing a stale number.
RL_CACHE="$HOME/.claude/state/statusline-rate-limits.json"
rl=$(jqr '.rate_limits // empty | tojson')
if [ -n "$rl" ]; then
  tmp=$(mktemp "${RL_CACHE}.XXXXXX" 2>/dev/null) && printf '%s' "$rl" > "$tmp" && mv -f "$tmp" "$RL_CACHE"
else
  rl=$(cat "$RL_CACHE" 2>/dev/null)
fi
rlq() { printf '%s' "$rl" | jq -r "$1" 2>/dev/null; }
# Print the used percentage of a window unless its reset time has already passed.
rl_pct() {
  local p r
  p=$(rlq ".$1.used_percentage // empty")
  [ -z "$p" ] && return
  r=$(rlq ".$1.resets_at // empty")
  if [ -n "$r" ] && [ "${r%.*}" -le "$(date +%s)" ]; then return; fi
  printf '%s' "$p"
}

model=$(jqr '.model.display_name // "Claude"')
cwd=$(jqr '.workspace.current_dir // .cwd // empty')

# --- Line 1: model | git branch | short dir ---
line1="${CYAN}${model}${RESET}"

# git is the costly part of this script and it now runs every 30s in every
# session (refreshInterval). Cache "<branch> <dirty>" per directory for 20s;
# `git status` is skipped entirely while the cache is fresh.
git_info() {
  local dir="$1" key cache now age info branch dirty
  key=$(printf '%s' "$dir" | cksum | cut -d' ' -f1)
  cache="${TMPDIR:-/tmp}/statusline-git-$key"
  now=$(date +%s)
  if [ -f "$cache" ]; then
    age=$(( now - $(stat -f %m "$cache" 2>/dev/null || echo 0) ))
    if [ "$age" -lt 20 ]; then cat "$cache"; return; fi
  fi
  info=""
  if git -C "$dir" rev-parse --git-dir >/dev/null 2>&1; then
    branch=$(git -C "$dir" branch --show-current 2>/dev/null)
    [ -z "$branch" ] && branch=$(git -C "$dir" rev-parse --short HEAD 2>/dev/null)
    if [ -n "$branch" ]; then
      dirty=0
      [ -n "$(git -C "$dir" status --porcelain --untracked-files=normal 2>/dev/null | head -1)" ] && dirty=1
      info="$branch $dirty"
    fi
  fi
  printf '%s' "$info" > "$cache.$$" && mv -f "$cache.$$" "$cache"
  printf '%s' "$info"
}

if [ -n "$cwd" ]; then
  gi=$(git_info "$cwd")
  if [ -n "$gi" ]; then
    branch="${gi% *}"
    if [ "${gi##* }" = 1 ]; then
      line1+=" ${GRAY}|${RESET} ${MAGENTA}⎇ ${branch}${YELLOW}*${RESET}"
    else
      line1+=" ${GRAY}|${RESET} ${GREEN}⎇ ${branch}${RESET}"
    fi
  fi
fi

if [ -n "$cwd" ]; then
  parent=$(basename "$(dirname "$cwd")")
  current=$(basename "$cwd")
  case "$parent" in
    / | .) short="$current" ;;
    *)     short="$parent/$current" ;;
  esac
  [ ${#short} -gt 24 ] && short="…${short: -23}"
  line1+=" ${GRAY}|${RESET} ${GRAY}${short}${RESET}"
fi
printf '%s\n' "$line1"

# --- Line 2: 5-hour rate limit (+ time until reset) ---
p=$(rl_pct five_hour)
if [ -n "$p" ]; then
  i=$(printf '%.0f' "$p")
  c=$(color_for "$i" "$CYAN")
  left=""
  r=$(rlq '.five_hour.resets_at // empty')
  if [ -n "$r" ]; then
    d=$((r - $(date +%s)))
    [ "$d" -gt 0 ] && left=" ${GRAY}($((d / 3600))h$(((d % 3600) / 60))m)${RESET}"
  fi
  printf '%s\n' "⏱  5h  [${c}$(bar "$i" 10)${RESET}] ${c}${i}%${RESET}${left}"
fi

# --- Line 3: weekly (7-day) rate limit ---
p=$(rl_pct seven_day)
if [ -n "$p" ]; then
  i=$(printf '%.0f' "$p")
  c=$(color_for "$i" "$MAGENTA")
  printf '%s\n' "📅  7d  [${c}$(bar "$i" 10)${RESET}] ${c}${i}%${RESET}"
fi

# --- Line 4: context window usage ---
p=$(jqr '.context_window.used_percentage // empty')
if [ -n "$p" ]; then
  i=$(printf '%.0f' "$p")
  c=$(color_for "$i" "$GREEN")
  printf '%s\n' "📊 Ctx [${c}$(bar "$i" 10)${RESET}] ${c}${i}%${RESET}"
fi
