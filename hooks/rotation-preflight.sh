#!/usr/bin/env bash
# rotation-preflight.sh — PreToolUse hook that blocks Vercel/Supabase/GCP/GitHub
# secret rotation commands when the target env is declared as a "human-input
# password" (env consumed by a human, not machine-to-machine).
#
# Rationale: rotating a secret that a human types (e.g. an admin password)
# without telling that person locks them out. Rotating human-input secrets
# requires a pre-notification evidence step that this hook enforces mechanically.
#
# Enforcement:
#   - Matches command regex: (vercel|supabase|gcloud|gh)\s+(env\s+)?(secrets?\s+)?(add|set|rm|delete)
#   - Extracts the target env key from the command (argument after the subcommand)
#   - If the key matches any regex in:
#       1. ~/.claude/human-input-secrets.txt (global list)
#       2. ## Human-input secrets section of nearest CLAUDE.md (walk up from CWD)
#     then exit 2 (block) UNLESS bypass passes.
#
# Bypass (only after the human has confirmed, in the same turn, that they
# received the new value):
#   - SKIP_HUMAN_PASSWORD_GUARD=<sha256-hex> env var must equal sha256 of the
#     new value extracted from the command.
#   - On successful bypass, appends a JSON line to ~/.claude/state/rotation-audit.log.
#   - If audit append fails, the hook exits 2 (fail-closed).
#
# Non-Bash tool invocations pass through (exit 0).
# Non-matching Bash commands pass through (exit 0).
# Internal errors (missing jq, etc.) exit 2 (fail-closed). exit 1 would NOT
# block — see die_internal().

set -uo pipefail

# Ensure Homebrew prefix is reachable. Claude Code GUI sessions inherit a slim PATH
# that omits /opt/homebrew/bin (Apple Silicon) and /usr/local/bin (Intel Mac), which
# would otherwise make `jq` (Homebrew-installed) unresolvable and cause this
# fail-closed security guard to be silently disabled. Append rather than prepend
# so user-customised PATH wins.
PATH_FORTIFIED=0
case ":${PATH:-}:" in
  *:/opt/homebrew/bin:*) ;;
  *) PATH="${PATH:+${PATH}:}/opt/homebrew/bin"; PATH_FORTIFIED=1 ;;
esac
case ":${PATH:-}:" in
  *:/usr/local/bin:*) ;;
  *) PATH="${PATH:+${PATH}:}/usr/local/bin"; PATH_FORTIFIED=1 ;;
esac
export PATH

HOOK_HEALTH_LOG="${HOOK_HEALTH_LOG:-${HOOK_STATE_DIR:-$HOME/.claude/state}/hook-health/rotation-preflight.log}"
HOOK_HEALTH_LOG_MAX_LINES="${HOOK_HEALTH_LOG_MAX_LINES:-10000}"
AUDIT_LOG="${HOOK_STATE_DIR:-$HOME/.claude/state}/rotation-audit.log"
GLOBAL_LIST="$HOME/.claude/human-input-secrets.txt"

iso8601() { date -u +"%Y-%m-%dT%H:%M:%SZ"; }

health_log() {
  local verdict="$1" reason="$2"
  local ts
  ts=$(iso8601)
  mkdir -p "$(dirname "$HOOK_HEALTH_LOG")" 2>/dev/null || true
  printf '{"ts":"%s","verdict":"%s","reason":"%s"}\n' \
    "$ts" "$verdict" "$(printf '%s' "$reason" | sed 's/"/\\"/g')" \
    >> "$HOOK_HEALTH_LOG" 2>/dev/null || true
  # Minimum rotation: when line count exceeds threshold, keep the latest half.
  # Protected by mkdir-based lock (Codex Phase 2.5 High reflect) since macOS
  # standard does not include `flock`. Append above relies on OS atomic write
  # (POSIX guarantees atomicity for writes <= PIPE_BUF, typically 4096 bytes).
  if [[ -f "$HOOK_HEALTH_LOG" ]]; then
    local lc
    lc=$(wc -l < "$HOOK_HEALTH_LOG" 2>/dev/null || echo 0)
    if [[ "$lc" -ge "$HOOK_HEALTH_LOG_MAX_LINES" ]]; then
      local lock_dir="${HOOK_HEALTH_LOG}.lock"
      if mkdir "$lock_dir" 2>/dev/null; then
        # PID stamp for stale lock diagnosis (and future PID-based liveness).
        echo $$ > "$lock_dir/.pid" 2>/dev/null || true
        local half=$((HOOK_HEALTH_LOG_MAX_LINES / 2))
        tail -n "$half" "$HOOK_HEALTH_LOG" > "${HOOK_HEALTH_LOG}.tmp" 2>/dev/null \
          && mv "${HOOK_HEALTH_LOG}.tmp" "$HOOK_HEALTH_LOG" 2>/dev/null \
          || rm -f "${HOOK_HEALTH_LOG}.tmp" 2>/dev/null
        # rm -rf (not rmdir) so the .pid file inside the lock dir is removed.
        rm -rf "$lock_dir" 2>/dev/null || true
      else
        # Lock acquisition failed. If the lock dir is older than 30 seconds
        # the previous holder likely crashed (Codex Phase 6 [High] stale-lock
        # mitigation): force-remove so the next invocation can retry rotation.
        local lock_age=0
        if [[ -d "$lock_dir" ]]; then
          local lock_mtime
          lock_mtime=$(stat -f %m "$lock_dir" 2>/dev/null || echo 0)
          if [[ "$lock_mtime" != "0" ]]; then
            lock_age=$(( $(date +%s) - lock_mtime ))
          fi
        fi
        if (( lock_age > 30 )); then
          rm -rf "$lock_dir" 2>/dev/null || true
        fi
        # If younger than 30s, another invocation is actively rotating; skip.
      fi
    fi
  fi
}

if [[ "$PATH_FORTIFIED" == "1" ]]; then
  health_log "info" "path_fortified" || true
fi

die_internal() {
  local msg="$1"
  echo "rotation-preflight: internal error: $msg" >&2
  health_log "error" "$msg"
  # exit 2, NOT 1. This path is "fail-closed with error", and exit 1 would not
  # be: Claude Code documents that "only exit code 2 blocks the action ...
  # treats exit code 1 as a non-blocking error and proceeds with the action,
  # even though 1 is the conventional Unix failure code." With exit 1,
  # `jq not found` would print a scary line and then let the command run.
  exit 2
}

sha256_of_stdin() {
  if command -v sha256sum >/dev/null 2>&1; then
    sha256sum | awk '{print $1}'
  elif command -v shasum >/dev/null 2>&1; then
    shasum -a 256 | awk '{print $1}'
  else
    return 1
  fi
}

command -v jq >/dev/null 2>&1 || die_internal "jq not found"

INPUT=$(cat)
TOOL_NAME=$(printf '%s' "$INPUT" | jq -r '.tool_name // empty' 2>/dev/null || true)

if [[ "$TOOL_NAME" != "Bash" ]]; then
  health_log "pass" "non-bash-tool:$TOOL_NAME"
  exit 0
fi

CMD=$(printf '%s' "$INPUT" | jq -r '.tool_input.command // empty' 2>/dev/null || true)
if [[ -z "$CMD" ]]; then
  health_log "pass" "empty-command"
  exit 0
fi

TARGET_RE='(^|[[:space:]]|;|&&|\|\|)(vercel|supabase|gcloud|gh)[[:space:]]+(env[[:space:]]+)?(secrets?[[:space:]]+)?(add|set|rm|delete)\b'

if ! printf '%s' "$CMD" | grep -qE "$TARGET_RE"; then
  health_log "pass" "non-rotation-command"
  exit 0
fi

KEY=""
read -ra TOKENS <<<"$CMD"
VERB_IDX=-1
for i in "${!TOKENS[@]}"; do
  case "${TOKENS[$i]}" in
    add|set|rm|delete)
      VERB_IDX=$i
      break
      ;;
  esac
done

if (( VERB_IDX >= 0 )); then
  for (( j = VERB_IDX + 1; j < ${#TOKENS[@]}; j++ )); do
    tok="${TOKENS[$j]}"
    [[ -z "$tok" ]] && continue
    [[ "$tok" == -* ]] && continue
    case "$tok" in
      production|preview|development) continue ;;
    esac
    KEY="$tok"
    break
  done
fi

if [[ -z "$KEY" ]]; then
  health_log "pass" "rotation-without-key"
  exit 0
fi

KEY="${KEY%\"}"; KEY="${KEY#\"}"
KEY="${KEY%\'}"; KEY="${KEY#\'}"

declared_patterns=()

if [[ -f "$GLOBAL_LIST" ]]; then
  while IFS= read -r line || [[ -n "$line" ]]; do
    line="${line#"${line%%[![:space:]]*}"}"
    line="${line%"${line##*[![:space:]]}"}"
    [[ -z "$line" ]] && continue
    [[ "$line" == \#* ]] && continue
    declared_patterns+=("$line")
  done < "$GLOBAL_LIST"
fi

dir="$PWD"
while [[ "$dir" != "/" && -n "$dir" ]]; do
  f="$dir/CLAUDE.md"
  if [[ -f "$f" ]]; then
    tmpf="/tmp/rotation-preflight.proj.$$"
    awk '
      /^##[[:space:]]+Human-input secrets[[:space:]]*$/ { in_sec=1; next }
      /^##[[:space:]]/ { in_sec=0 }
      in_sec { print }
    ' "$f" | while IFS= read -r sline; do
      if [[ "$sline" =~ \`([A-Za-z_][A-Za-z0-9_]*)\` ]]; then
        echo "^${BASH_REMATCH[1]}$"
      fi
    done > "$tmpf" 2>/dev/null
    if [[ -s "$tmpf" ]]; then
      while IFS= read -r pat; do
        declared_patterns+=("$pat")
      done < "$tmpf"
    fi
    rm -f "$tmpf"
    break
  fi
  dir="$(dirname "$dir")"
done

is_declared=0
for pat in "${declared_patterns[@]}"; do
  if printf '%s' "$KEY" | grep -qE "$pat"; then
    is_declared=1
    break
  fi
done

if (( is_declared == 0 )); then
  health_log "pass" "key-not-declared:$KEY"
  exit 0
fi

if [[ -z "${SKIP_HUMAN_PASSWORD_GUARD:-}" ]]; then
  cat >&2 <<EOF
⚠️ HUMAN_INPUT_PASSWORD_ROTATION_DETECTED: $KEY
This env is declared as a human-input password. Rotating it silently will
lock the human out. Before proceeding:
  1. Notify the human of the new value (deliver via a secure channel).
  2. Only after the human has confirmed, in the same turn, that they were told
     the new value: compute sha256 of the EXACT new value and pass it as:
       SKIP_HUMAN_PASSWORD_GUARD=<sha256-hex-of-new-value> <command>
The hook compares the hash to the value extracted from the command; they
must match byte-for-byte (including trailing newlines/quoting).
EOF
  health_log "block" "declared-no-bypass:$KEY"
  exit 2
fi

NEW_VALUE=""
for (( j = 0; j < ${#TOKENS[@]}; j++ )); do
  tok="${TOKENS[$j]}"
  case "$tok" in
    --value=*)
      NEW_VALUE="${tok#--value=}"
      break
      ;;
    --value)
      if (( j + 1 < ${#TOKENS[@]} )); then
        NEW_VALUE="${TOKENS[$((j+1))]}"
      fi
      break
      ;;
  esac
done

if [[ -z "$NEW_VALUE" ]]; then
  for (( j = ${#TOKENS[@]} - 1; j >= 0; j-- )); do
    tok="${TOKENS[$j]}"
    [[ -z "$tok" ]] && continue
    [[ "$tok" == -* ]] && continue
    [[ "$tok" == "$KEY" ]] && continue
    case "$tok" in
      add|set|rm|delete|vercel|supabase|gcloud|gh|env|secrets|secret|production|preview|development) continue ;;
    esac
    NEW_VALUE="$tok"
    break
  done
fi

NEW_VALUE="${NEW_VALUE%\"}"; NEW_VALUE="${NEW_VALUE#\"}"
NEW_VALUE="${NEW_VALUE%\'}"; NEW_VALUE="${NEW_VALUE#\'}"

if [[ -z "$NEW_VALUE" ]]; then
  echo "rotation-preflight: could not extract new value from command for hash check" >&2
  health_log "block" "bypass-no-value:$KEY"
  exit 2
fi

EXPECTED=$(printf '%s' "$NEW_VALUE" | sha256_of_stdin 2>/dev/null) || die_internal "no sha256 tool"

if [[ "$EXPECTED" != "$SKIP_HUMAN_PASSWORD_GUARD" ]]; then
  cat >&2 <<EOF
⚠️ HUMAN_INPUT_PASSWORD_ROTATION_DETECTED: $KEY
bypass: SKIP_HUMAN_PASSWORD_GUARD=sha256(new_value) required
Provided hash did not match the sha256 of the command's new value.
EOF
  health_log "block" "bypass-hash-mismatch:$KEY"
  exit 2
fi

TS=$(iso8601)
CMD_HEAD="${CMD:0:120}"
CMD_HEAD_ESC=$(printf '%s' "$CMD_HEAD" | sed 's/\\/\\\\/g; s/"/\\"/g' | tr -d '\n')
KEY_ESC=$(printf '%s' "$KEY" | sed 's/\\/\\\\/g; s/"/\\"/g')
HASH_ESC=$(printf '%s' "$SKIP_HUMAN_PASSWORD_GUARD" | sed 's/"/\\"/g')

LINE=$(printf '{"ts":"%s","key":"%s","command":"%s","user_notified_evidence":"%s"}' \
  "$TS" "$KEY_ESC" "$CMD_HEAD_ESC" "$HASH_ESC")

mkdir -p "$(dirname "$AUDIT_LOG")" 2>/dev/null || true
if ! printf '%s\n' "$LINE" >> "$AUDIT_LOG" 2>/dev/null; then
  echo "rotation-preflight: FAILED to append rotation audit log — blocking" >&2
  health_log "block" "audit-append-failed:$KEY"
  exit 2
fi

health_log "pass" "bypass-ok:$KEY"
exit 0
