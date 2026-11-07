#!/bin/bash
# iterm-grid-autorestore.sh — Run iterm-grid-restore.sh once per iTerm2 launch.
#
# Called (detached) from ~/.zshrc by every interactive shell inside iTerm2.
# Only the first shell after a new iTerm2 process starts does anything: the
# iTerm2 pid is remembered, so later shells (new panes, the grid's own panes)
# see the same pid and exit at once.

set -uo pipefail
PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"

STATE="$HOME/.claude/state"
LOG="$STATE/iterm-grid-autorestore.log"
PIDFILE="$STATE/iterm-grid-autorestore.pid"
LOCK="$STATE/iterm-grid-autorestore.lock"
log() { printf '[%s] %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*" >> "$LOG"; }

# Not pgrep: run from a shell inside iTerm2 it does not list iTerm2 itself.
ITERM_PID="$(/bin/ps -axo pid=,comm= | awk '$2 ~ /\/iTerm\.app\/Contents\/MacOS\/iTerm2$/ { print $1; exit }')"
[ -n "$ITERM_PID" ] || exit 0
[ "$(cat "$PIDFILE" 2>/dev/null)" = "$ITERM_PID" ] && exit 0

# Many shells start together when iTerm2 opens; one wins the lock.
mkdir "$LOCK" 2>/dev/null || exit 0
trap 'rm -rf "$LOCK"' EXIT
[ "$(cat "$PIDFILE" 2>/dev/null)" = "$ITERM_PID" ] && exit 0
echo "$ITERM_PID" > "$PIDFILE"

sleep 3   # let iTerm2 finish opening its first window
log "iTerm2 pid=$ITERM_PID started; restoring"
bash "$HOME/.claude/scripts/iterm-grid-restore.sh" >> "$LOG" 2>&1
log "restore exit=$?"
