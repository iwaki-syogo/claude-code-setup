#!/usr/bin/env bash
# SessionStart / Diagnostic hook for Claude Code.
# Emits a lightweight digest of the user's Obsidian Context Vault plus a
# manifest so Claude can self-check that personal context was actually loaded.
#
# Usage:
#   context-preflight.sh                # normal hook mode (stdout -> Claude context)
#   context-preflight.sh --diagnose     # human-readable diagnostic
#   context-preflight.sh --dry-run      # same as --diagnose but exit 0 only

set -u

MODE="hook"
case "${1:-}" in
  --diagnose) MODE="diagnose" ;;
  --dry-run)  MODE="dry-run"  ;;
esac

# Set the CONTEXT_VAULT_ROOT environment variable to the folder where you keep your own context vault.
VAULT_ROOT="${CONTEXT_VAULT_ROOT:-${HOME}/ContextVault/Context}"
MYCONTEXT="${VAULT_ROOT}/MyContext.md"
MANIFEST_DIR="${HOOK_STATE_DIR:-${HOME}/.claude/state}"
MANIFEST="${MANIFEST_DIR}/context-manifest.json"
mkdir -p "$MANIFEST_DIR"

now="$(date -u +%Y-%m-%dT%H:%M:%SZ)"

# Required files: paths that must exist for a healthy preflight.
required_paths=(
  "${MYCONTEXT}"
)

# Personal context files (optional): set CONTEXT_INDEX_FILES to a
# whitespace-separated list of file names inside the vault. Default: none.
index_paths=()
for _f in ${CONTEXT_INDEX_FILES:-}; do
  index_paths+=("${VAULT_ROOT}/${_f}")
done

# --- health check: do required files exist? ------------------------------
missing_count=0
for p in "${required_paths[@]}"; do
  [ -f "$p" ] || missing_count=$((missing_count + 1))
done

# --- emit manifest (always, even on failure) -----------------------------
{
  printf '{\n'
  printf '  "generated_at": "%s",\n' "$now"
  printf '  "vault_root": "%s",\n' "$VAULT_ROOT"
  printf '  "required": [\n'
  first=1
  for p in "${required_paths[@]}"; do
    [ $first -eq 1 ] || printf ',\n'
    first=0
    if [ -f "$p" ]; then
      sz="$(wc -c < "$p" | tr -d ' ')"
      mt="$(stat -f '%Sm' -t '%Y-%m-%dT%H:%M:%SZ' "$p" 2>/dev/null || echo 'unknown')"
      hash="$(shasum -a 256 "$p" 2>/dev/null | awk '{print $1}')"
      printf '    {"path":"%s","status":"ok","size":%s,"mtime":"%s","sha256":"%s"}' \
        "$p" "$sz" "$mt" "$hash"
    else
      printf '    {"path":"%s","status":"MISSING"}' "$p"
    fi
  done
  printf '\n  ],\n'
  printf '  "index": [\n'
  first=1
  for p in ${index_paths[@]+"${index_paths[@]}"}; do
    [ $first -eq 1 ] || printf ',\n'
    first=0
    if [ -f "$p" ]; then
      printf '    {"path":"%s","status":"ok"}' "$p"
    else
      printf '    {"path":"%s","status":"absent"}' "$p"
    fi
  done
  printf '\n  ],\n'
  printf '  "missing_required_count": %d\n' "$missing_count"
  printf '}\n'
} > "$MANIFEST"

# --- emit context block (stdout = Claude context in hook mode) -----------
emit() { printf '%s\n' "$*"; }

if [ "$MODE" = "hook" ]; then
  emit "<context-preflight>"
fi

if [ "$missing_count" -gt 0 ]; then
  emit ""
  emit "🚨 FATAL CONTEXT PREFLIGHT FAILURE"
  emit ""
  emit "Required personal-context file(s) missing:"
  for p in "${required_paths[@]}"; do
    [ -f "$p" ] || emit "  - $p"
  done
  emit ""
  emit "Possible causes:"
  emit "  1. iCloud Drive not synced yet (wait a minute, then re-run)."
  emit "  2. ContextVault renamed or relocated."
  emit "  3. User has not created MyContext.md yet."
  emit ""
  emit "→ Required AI response: STOP work and notify the user before proceeding."
  emit "→ Manifest written to: $MANIFEST"
else
  # Happy path: surface MyContext.md in full (it is small by design) so the
  # index is guaranteed loaded. Large vault files are NOT inlined — Claude
  # follows the MyContext index to Read only what the current task needs.
  if [ "$MODE" = "hook" ]; then
    emit "Context preflight OK. MyContext.md index inlined below; Read full file or specific context files as needed."
    emit ""
    emit "--- BEGIN MyContext.md (index only) ---"
    awk -v stop="${CONTEXT_INDEX_END_HEADING:-}" 'stop != "" && index($0, stop) == 1 {exit} 1' "$MYCONTEXT"
    emit "--- END MyContext.md (index only) ---"
  else
    emit "Context preflight OK."
    emit "MyContext.md found at: $MYCONTEXT"
    emit "Index files available: ${#index_paths[@]}"
  fi
fi

if [ "$MODE" = "hook" ]; then
  emit ""
  emit "Manifest: $MANIFEST"
  emit "</context-preflight>"
fi

exit 0
