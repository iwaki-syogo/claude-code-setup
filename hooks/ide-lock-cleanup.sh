#!/usr/bin/env bash
# Removes stale ~/.claude/ide/*.lock files whose process is no longer running.
# Runs on SessionStart to prevent "Remote Control: Session creation failed".

LOCK_DIR="$HOME/.claude/ide"
removed=0
kept=0

for lock_file in "$LOCK_DIR"/*.lock; do
    [[ -f "$lock_file" ]] || continue
    pid=$(basename "$lock_file" .lock)
    if ! kill -0 "$pid" 2>/dev/null; then
        rm -f "$lock_file"
        ((removed++))
    else
        ((kept++))
    fi
done

if [[ $removed -gt 0 ]]; then
    echo "ide-lock-cleanup: removed $removed stale lock(s), kept $kept active" >&2
fi
