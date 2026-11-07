#!/usr/bin/env bash
# browser-danger-tracker.sh - PostToolUse: detect dangerous browser contexts
# Triggers on: mcp__browser__read_page | mcp__browser__navigate | mcp__browser__screenshot
#              | mcp__browser__cba_invoke | mcp__browser__select_option
#
# ---------------------------------------------------------------------------
# The tool result field is `tool_response`. It is NOT `tool_output`.
# ---------------------------------------------------------------------------
# `.tool_output` does not exist in the payload. Reading it makes every pattern
# grep run against an EMPTY STRING, so the tracker detects nothing while the
# guard downstream looks armed, which is worse than being obviously off.
#
# How to check the field names WITHOUT guessing (the docs do not show a
# PostToolUse example):
#
#   B=$(readlink -f ~/.local/bin/claude)          # the version bundle
#   strings -n 12 "$B" | grep -oE 'hook_event_name:"PostToolUse",[^;]{0,160}'
#   # -> hook_event_name:"PostToolUse",tool_name:e,tool_input:r,
#   #    tool_response:n,tool_use_id:t,duration_ms:l
#
# Do that again after a Claude Code upgrade before trusting this file.
#
# ---------------------------------------------------------------------------
# stdin is read in full, into a temp file — never `head -c` into a variable
# ---------------------------------------------------------------------------
# `INPUT=$(head -c 102400)` would not do: a read_page of a large page exceeds
# that, and truncating JSON mid-object makes every jq call fail, which sends
# this script down write_fail_closed() on ordinary reads. The 100KB cap applies
# to the EXTRACTED TEXT that gets grepped, not to the JSON that gets parsed.

set -euo pipefail

# Ensure Homebrew prefix and base system bins are reachable. Claude Code GUI
# sessions inherit a slim PATH that omits /opt/homebrew/bin (Apple Silicon) and
# /usr/local/bin (Intel Mac), which would otherwise make `jq` (Homebrew-installed)
# unresolvable and cause this fail-closed security tracker to be silently
# disabled. We also append /usr/bin and /bin so that an entirely empty PATH (e.g.
# under `env -i`) does not strand the hook without `date`/`mkdir`/`sed`. Append
# rather than prepend so user-customised PATH wins. Critical: initialize
# PATH_FORTIFIED=0 BEFORE the case statements so observability records only when
# a fortification actually fired.
PATH_FORTIFIED=0
case ":${PATH:-}:" in
  *:/opt/homebrew/bin:*) ;;
  *) PATH="${PATH:+${PATH}:}/opt/homebrew/bin"; PATH_FORTIFIED=1 ;;
esac
case ":${PATH:-}:" in
  *:/usr/local/bin:*) ;;
  *) PATH="${PATH:+${PATH}:}/usr/local/bin"; PATH_FORTIFIED=1 ;;
esac
case ":${PATH:-}:" in
  *:/usr/bin:*) ;;
  *) PATH="${PATH:+${PATH}:}/usr/bin"; PATH_FORTIFIED=1 ;;
esac
case ":${PATH:-}:" in
  *:/bin:*) ;;
  *) PATH="${PATH:+${PATH}:}/bin"; PATH_FORTIFIED=1 ;;
esac
export PATH

HOOK_HEALTH_LOG="${HOOK_HEALTH_LOG:-${HOOK_STATE_DIR:-$HOME/.claude/state}/hook-health/browser-danger-tracker.log}"
HOOK_HEALTH_LOG_MAX_LINES="${HOOK_HEALTH_LOG_MAX_LINES:-10000}"

iso8601() { date -u +"%Y-%m-%dT%H:%M:%SZ"; }

# Append a single JSON line to HOOK_HEALTH_LOG and, when the line count exceeds
# HOOK_HEALTH_LOG_MAX_LINES, truncate the log to half its limit. The rotation
# step is guarded by an mkdir-based advisory lock to avoid the wc->tail->mv
# race when multiple hook invocations land concurrently (macOS lacks flock).
# Coexists with the unrelated `write_fail_closed()` defined later; they target
# distinct files and serve distinct purposes (observability vs. fail-closed).
health_log() {
  local verdict="$1" reason="$2"
  local ts
  ts=$(iso8601)
  mkdir -p "$(dirname "$HOOK_HEALTH_LOG")" 2>/dev/null || true
  printf '{"ts":"%s","verdict":"%s","reason":"%s"}\n' \
    "$ts" "$verdict" "$(printf '%s' "$reason" | sed 's/"/\\"/g')" \
    >> "$HOOK_HEALTH_LOG" 2>/dev/null || true

  # Minimal rotation: when the line count exceeds the cap, keep the bottom half.
  local max="$HOOK_HEALTH_LOG_MAX_LINES"
  if [[ -f "$HOOK_HEALTH_LOG" ]]; then
    local lines
    lines=$(wc -l < "$HOOK_HEALTH_LOG" 2>/dev/null | tr -d ' ')
    lines="${lines:-0}"
    if [[ "$lines" =~ ^[0-9]+$ ]] && (( lines > max )); then
      local lock_dir="${HOOK_HEALTH_LOG}.lock"
      if mkdir "$lock_dir" 2>/dev/null; then
        # PID stamp for stale lock diagnosis (and future PID-based liveness).
        echo $$ > "$lock_dir/.pid" 2>/dev/null || true
        local half=$(( max / 2 ))
        (( half < 1 )) && half=1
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

# HOOK_STATE_DIR lets another agent (Codex) run this same script without
# writing into Claude's state. Claude never sets it.
STATE_DIR="${HOOK_STATE_DIR:-$HOME/.claude/state}"
# Danger context is kept PER SESSION (browser-danger/<sid>.json). A single
# machine-wide file let any later detection by another session overwrite the
# record of an earlier one, and the guard then skipped it as "another
# session's" — silently lifting the first session's block. "_any.json" is the
# fail-closed wildcard written when no session id could be read.
DANGER_DIR="$STATE_DIR/browser-danger"
LAST_URL="$STATE_DIR/browser-last-url.json"
MAX_BYTES=102400  # 100KB limit to prevent OOM on large pages

mkdir -p "$DANGER_DIR"

# Session id -> file-name stem, shared with browser-action-guard.sh (keep the
# two copies identical). Only [A-Za-z0-9_-]; ids longer than 64 chars are
# hashed so mktemp can never fail on ENAMETOOLONG (that path wrote nothing,
# i.e. failed open). Empty -> "_any" (fail-closed wildcard).
safe_sid() {
    local sid
    sid=$(printf '%s' "${1:-}" | tr -cd 'A-Za-z0-9_-')
    if [[ -z "$sid" ]] || [[ "$sid" == "_any" ]]; then
        printf '_any'
    elif (( ${#sid} > 64 )); then
        printf 'h_%s' "$(printf '%s' "$sid" | shasum -a 256 | cut -c1-32)"
    else
        printf '%s' "$sid"
    fi
}
danger_ctx_for() {
    printf '%s/%s.json' "$DANGER_DIR" "$(safe_sid "${1:-}")"
}
DANGER_CTX="$(danger_ctx_for "")"

# Fail-closed: on any error write dangerous:true to force guard to block.
#
# The record goes to <sid>.json, or to the file `_any.json` when the session id
# is empty or that file cannot be created. The guard always counts `_any.json`
# (its fail-closed wildcard, see browser-action-guard.sh). The `session_id`
# field is the real id when known, otherwise "*" — NOT "unknown": "unknown"
# never equals a real session id, so such a record would be silently inert,
# and the one path that exists to stop work could not stop anything.
write_fail_closed() {
    local reason="${1:-unknown}"
    local sid="${SESSION_ID:-}"
    local tmp
    DANGER_CTX="$(danger_ctx_for "$sid")"
    # If even the per-session file cannot be created, fall back to the wildcard
    # so the failure still blocks (never return having written nothing).
    tmp=$(mktemp "${DANGER_CTX}.tmp.XXXXXX" 2>/dev/null) \
        || { DANGER_CTX="$DANGER_DIR/_any.json"; tmp=$(mktemp "${DANGER_CTX}.tmp.XXXXXX"); } || return
    jq -n \
        --arg reason "$reason" \
        --argjson ts "$(date +%s)" \
        --arg sid "${sid:-*}" \
        '{"dangerous":true,"category":"unknown","pattern":"tracker_error","url":"unknown","detected_at":$ts,"session_id":$sid,"reason":$reason}' \
        > "$tmp" 2>/dev/null && mv "$tmp" "$DANGER_CTX" || rm -f "$tmp"
}

# Read ALL of stdin to a temp file. See the header: capping the JSON itself
# breaks the parse on any large read_page.
PAYLOAD=$(mktemp "${TMPDIR:-/tmp}/browser-danger-tracker.XXXXXX") || exit 0
trap 'rm -f "$PAYLOAD"' EXIT
cat > "$PAYLOAD"

SESSION_ID=$(jq -r '.session_id // empty' "$PAYLOAD" 2>/dev/null) || SESSION_ID=""
DANGER_CTX="$(danger_ctx_for "$SESSION_ID")"

# Parse JSON - fail-closed on parse error
TOOL_NAME=$(jq -r '.tool_name // empty' "$PAYLOAD" 2>/dev/null) || { write_fail_closed "jq_parse_tool_name"; exit 0; }

# cba_invoke is a dispatcher: the real action and the real params sit one level
# down (`{action, params}`). Without this the dispatcher would reach the
# browser with no detection running at all.
INVOKED_ACTION=$(jq -r '.tool_input.action // empty' "$PAYLOAD" 2>/dev/null) || INVOKED_ACTION=""
if [[ "$TOOL_NAME" == "mcp__browser__cba_invoke" ]] && [[ -n "$INVOKED_ACTION" ]]; then
    EFFECTIVE_ACTION="$INVOKED_ACTION"
else
    EFFECTIVE_ACTION="${TOOL_NAME#mcp__browser__}"
fi

# Observability: record EVERY invocation, BEFORE the detection branches. Like the
# PreToolUse guard, this tracker is silent on the ordinary path — it writes a
# danger context only when a pattern matches — so "did the PostToolUse matcher
# fire for this tool?" would have no answer after the fact. Matched pair with
# browser-action-guard.sh's `invoked:` line; the two together are
# what make a matcher regression visible instead of silent.
# `|| true` is REQUIRED under `set -e`, same as the path_fortified call above.
health_log "info" "invoked:${TOOL_NAME:-unknown} (action: ${EFFECTIVE_ACTION:-unknown})" || true

# Flatten every string leaf of the result so patterns match the page text
# itself, not a JSON-escaped rendering of it. The 100KB cap lands HERE.
#
# jq writes to a FILE and head reads that file — deliberately not
# `jq ... | head -c`. Under `set -o pipefail` head closes the pipe at the cap,
# jq dies of SIGPIPE, the pipeline reports failure and this line takes the
# fail-closed branch for every page larger than the cap. Measured: a 300KB
# page produced pattern "tracker_error" with the pipe in place, and nothing
# with it removed.
RESPONSE_TEXT=$(mktemp "${TMPDIR:-/tmp}/browser-danger-text.XXXXXX") || exit 0
trap 'rm -f "$PAYLOAD" "$RESPONSE_TEXT"' EXIT
jq -r '[(.tool_response // empty) | .. | strings] | join("\n")' "$PAYLOAD" > "$RESPONSE_TEXT" 2>/dev/null \
    || { write_fail_closed "jq_parse_tool_response"; exit 0; }
TOOL_OUTPUT=$(head -c "$MAX_BYTES" "$RESPONSE_TEXT")
TOOL_INPUT_URL=$(jq -r '.tool_input.url // .tool_input.params.url // empty' "$PAYLOAD" 2>/dev/null) || true

# Extract current URL (multi-source, fallback chain)
CURRENT_URL=""
if [[ -n "$TOOL_INPUT_URL" ]]; then
    CURRENT_URL="$TOOL_INPUT_URL"
elif URL_LINE=$(echo "$TOOL_OUTPUT" | grep '^URL: ' | head -1); [[ -n "$URL_LINE" ]]; then
    CURRENT_URL="${URL_LINE#URL: }"
elif [[ -f "$LAST_URL" ]]; then
    CURRENT_URL=$(jq -r '.url // empty' "$LAST_URL" 2>/dev/null) || true
fi

# Always record last-url for navigate (used as fallback by guard). Keyed on the
# EFFECTIVE action so cba_invoke({action:"navigate"}) records it too.
if [[ "$EFFECTIVE_ACTION" == "navigate" ]] && [[ -n "$CURRENT_URL" ]]; then
    tmp=$(mktemp "${LAST_URL}.tmp.XXXXXX") || true
    if [[ -n "$tmp" ]]; then
        jq -n --arg url "$CURRENT_URL" '{"url":$url}' > "$tmp" 2>/dev/null && mv "$tmp" "$LAST_URL" || rm -f "$tmp"
    fi
fi

NOW=$(date +%s)

# Patterns below are matched with `grep -qiE` (extended regex), not as fixed
# strings. Plain words still work, but a new entry containing ( ) [ ] | + ? . *
# changes meaning — escape it or it will silently match something else.
#
# Why regex: a bare "Truncate" matched read_page's own
# "[truncated] N subtree(s) dropped at max depth" notice, because -i makes
# "truncate" a prefix of "truncated". That put the guard into category C on any
# page large enough to be truncated, and blocked every click for 120s while
# nothing was truncating anything.

# Category B: identity actions (password reset, auth changes, key issuance)
CATEGORY_B_PATTERNS=(
    "設定リンクを送る" "パスワードをお忘れ" "パスワードを忘れた" "パスワードリセット"
    "Send reset" "Reset password" "Forgot password" "Forgot your password"
    "Send verification" "Verify email" "Resend confirmation" "Magic link"
    "change email" "Change email address" "revoke token" "revoke session"
    "logout all devices" "Sign out everywhere" "APIキー発行" "Issue API key"
    "OAuth consent" "同意して続行"
)

# Category C: irreversible operations
CATEGORY_C_PATTERNS=(
    "Delete account" "Deactivate account" "Permanently delete" "アカウントを削除"
    "退会" "Drop table" "truncate([^a-zA-Z]|$)"
)

# Category A: external side effects (only on non-localhost URLs)
CATEGORY_A_PATTERNS=(
    "Send invoice" "Charge customer" "Send SMS" "Send email"
    "Notify customer" "Webhook"
)

DETECTED_CATEGORY=""
DETECTED_PATTERN=""

# Check Category B
for pattern in "${CATEGORY_B_PATTERNS[@]}"; do
    if echo "$TOOL_OUTPUT" | grep -qiE "$pattern" || echo "$CURRENT_URL" | grep -qiE "$pattern"; then
        DETECTED_CATEGORY="B"
        DETECTED_PATTERN="$pattern"
        break
    fi
done

# Check Category C
if [[ -z "$DETECTED_CATEGORY" ]]; then
    for pattern in "${CATEGORY_C_PATTERNS[@]}"; do
        if echo "$TOOL_OUTPUT" | grep -qiE "$pattern" || echo "$CURRENT_URL" | grep -qiE "$pattern"; then
            DETECTED_CATEGORY="C"
            DETECTED_PATTERN="$pattern"
            break
        fi
    done
fi

# Check Category A (non-localhost only to reduce false positives)
if [[ -z "$DETECTED_CATEGORY" ]]; then
    URL_HOST=$(echo "$CURRENT_URL" | sed -n 's|.*://\([^/]*\).*|\1|p' | sed 's/:.*//')
    if [[ "$URL_HOST" != "localhost" ]] && [[ "$URL_HOST" != "127.0.0.1" ]] && [[ -n "$URL_HOST" ]]; then
        for pattern in "${CATEGORY_A_PATTERNS[@]}"; do
            if echo "$TOOL_OUTPUT" | grep -qiE "$pattern"; then
                DETECTED_CATEGORY="A"
                DETECTED_PATTERN="$pattern"
                break
            fi
        done
    fi
fi

# Write danger context only on match (do NOT clear on no-match)
if [[ -n "$DETECTED_CATEGORY" ]]; then
    tmp=$(mktemp "${DANGER_CTX}.tmp.XXXXXX") || { write_fail_closed "mktemp_failed"; exit 0; }
    jq -n \
        --arg cat "$DETECTED_CATEGORY" \
        --arg pat "$DETECTED_PATTERN" \
        --arg url "$CURRENT_URL" \
        --argjson ts "$NOW" \
        --arg sid "$SESSION_ID" \
        '{"dangerous":true,"category":$cat,"pattern":$pat,"url":$url,"detected_at":$ts,"session_id":$sid}' \
        > "$tmp" 2>/dev/null && mv "$tmp" "$DANGER_CTX" || { rm -f "$tmp"; write_fail_closed "atomic_write_failed"; }
fi

exit 0
