#!/bin/bash
# Record the sha256 of every Claude hook script that Codex runs through
# ~/.codex/hooks/run.sh. run.sh refuses (exit 2) to run a script whose hash
# differs, to detect tampering with a guard by the process it checks.
# Re-run this (from Claude or a plain shell, never from Codex)
# after changing any of these hooks.
set -euo pipefail
HOOKS="$HOME/.claude/hooks"
OUT="$HOME/.codex/hooks/manifest.sha256"
# A name ending in .py is the file itself; others are <name>.sh.
NAMES=(secret-guard recursive-search-env-guard tool-install-audit rotation-preflight
       browser-action-guard browser-danger-tracker context-preflight
       desktop-guard cba-focus-guard japanese-reply-guard.py
       iterm-grid-register-codex iterm-grid-end-codex)
tmp=$(mktemp "$OUT.tmp.XXXXXX")
for n in "${NAMES[@]}"; do
  case "$n" in *.py) f="$HOOKS/$n" ;; *) f="$HOOKS/$n.sh" ;; esac
  /usr/bin/shasum -a 256 "$f" | awk -v n="$n" '{print $1, n}'
done > "$tmp"
chmod 644 "$tmp"; mv "$tmp" "$OUT"
echo "wrote $OUT"; cat "$OUT"
