#!/usr/bin/env bash
# browser-action-guard.sh - PreToolUse: block dangerous browser actions
# Triggers on: mcp__browser__click | mcp__browser__key | mcp__browser__type
#              | mcp__browser__monaco_set_value | mcp__browser__paste_secret
#              | mcp__browser__upload_file | mcp__browser__cba_invoke
#              | mcp__browser__select_option
#
# Why the matcher holds these tools:
#   - mcp__browser__cba_invoke dispatches ANY extension action, so a guard
#     wired only to first-class tools could be sidestepped through it.
#   - paste_secret / upload_file / monaco_set_value / select_option all put
#     operator-controlled data into a page, which is what this guard is for.
#     upload_file in particular sends a FILE out of the machine.
#   - Keep the matcher in step with the tools the browser MCP server actually
#     exposes: a name for a tool that does not exist reads as coverage and is
#     not.
#
# This guard only fires when browser-danger-tracker.sh has recorded a danger
# context. See that file's header for how to confirm the tracker really sees
# the tool result.

set -euo pipefail

# ---- Homebrew PATH fortification (GUI-launched Claude Code slim PATH workaround) ----
# Append /opt/homebrew/bin and /usr/local/bin if missing. PATH_FORTIFIED is set
# to "1" when at least one of the two paths was actually appended; observed
# below via health_log. See ~/.claude-knowledge/rules/homebrew-path-gui-subprocess.md.
PATH_FORTIFIED=0
case ":${PATH:-}:" in
  *:/opt/homebrew/bin:*) ;;
  *) PATH="${PATH:+${PATH}:}/opt/homebrew/bin"; PATH_FORTIFIED=1 ;;
esac
case ":${PATH:-}:" in
  *:/usr/local/bin:*) ;;
  *) PATH="${PATH:+${PATH}:}/usr/local/bin"; PATH_FORTIFIED=1 ;;
esac
# /usr/bin and /bin too, matching browser-danger-tracker.sh. jq may live
# in /usr/bin or under a Homebrew prefix depending on the setup, and an unresolvable jq here
# lands on `|| { exit 0; }` — a security guard that FAILS OPEN when its own
# dependency is missing. Appending (not prepending) keeps a user PATH winning.
case ":${PATH:-}:" in
  *:/usr/bin:*) ;;
  *) PATH="${PATH:+${PATH}:}/usr/bin"; PATH_FORTIFIED=1 ;;
esac
case ":${PATH:-}:" in
  *:/bin:*) ;;
  *) PATH="${PATH:+${PATH}:}/bin"; PATH_FORTIFIED=1 ;;
esac
export PATH

# ---- HOOK_HEALTH_LOG observability + minimal rotation (mkdir-based lock) ----
HOOK_HEALTH_LOG="${HOOK_HEALTH_LOG:-${HOOK_STATE_DIR:-$HOME/.claude/state}/hook-health/browser-action-guard.log}"
HOOK_HEALTH_LOG_MAX_LINES="${HOOK_HEALTH_LOG_MAX_LINES:-10000}"

iso8601() { date -u +"%Y-%m-%dT%H:%M:%SZ"; }

health_log() {
  local verdict="$1" reason="$2"
  local ts
  ts=$(iso8601)
  mkdir -p "$(dirname "$HOOK_HEALTH_LOG")" 2>/dev/null || true
  printf '{"ts":"%s","verdict":"%s","reason":"%s"}\n' \
    "$ts" "$verdict" "$(printf '%s' "$reason" | sed 's/"/\\"/g')" \
    >> "$HOOK_HEALTH_LOG" 2>/dev/null || true

  # Minimal rotation: when line count reaches max, keep the latter half.
  # Protected by a mkdir-based lock so concurrent invocations don't race.
  local line_count
  line_count=$(wc -l < "$HOOK_HEALTH_LOG" 2>/dev/null | tr -d ' ' || echo 0)
  if [[ -n "$line_count" ]] && (( line_count >= HOOK_HEALTH_LOG_MAX_LINES )); then
    local lock_dir="${HOOK_HEALTH_LOG}.lock"
    if mkdir "$lock_dir" 2>/dev/null; then
      # PID stamp for stale lock diagnosis (and future PID-based liveness).
      echo $$ > "$lock_dir/.pid" 2>/dev/null || true
      local half=$(( HOOK_HEALTH_LOG_MAX_LINES / 2 ))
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
}

# Observability: record when PATH fortification actually fired.
# `|| true` is REQUIRED under `set -e` so a verdict-not-recorded path does not
# abort the script. `[[ ]]` (not `(( ))`) is REQUIRED so PATH_FORTIFIED=0 does
# not trigger set -e abort.
if [[ "$PATH_FORTIFIED" == "1" ]]; then
  health_log "info" "path_fortified" || true
fi

# A gate that cannot evaluate its policy must BLOCK. Every `jq` call below
# falls back to `|| { exit 0; }` or `|| true`, which is right for a missing
# FIELD and wrong for a missing INTERPRETER: with jq unresolvable this guard
# would allow every click, type, paste and upload.
if ! command -v jq >/dev/null 2>&1; then
  # printf, not `cat <<EOF`. This file runs under `set -e`, and in the very
  # environment this branch exists for — a PATH so slim jq is unreachable —
  # /bin/cat may be unreachable too. A failing `cat` would make `set -e` abort
  # with 127, and 127 is a NON-BLOCKING exit code: the refusal would turn
  # itself back into an allow. printf is a shell builtin and needs no PATH.
  printf '%s\n' \
    '🚨 BLOCKED: browser-action-guard could not evaluate this call (jq is not resolvable on PATH).' \
    '' \
    'This guard blocks browser actions while a dangerous context is live. It cannot' \
    'read that context, so it refuses instead of allowing the action.' \
    '' \
    "Fix the guard's own dependency, then retry:" \
    '  - `command -v jq`  — must resolve (expected /usr/bin/jq or a Homebrew prefix)' \
    '  - if jq is missing:  `brew install jq`' >&2
  exit 2
fi

# HOOK_STATE_DIR lets another agent (Codex) run this same script without
# reading/writing Claude's state. Claude never sets it.
STATE_DIR="${HOOK_STATE_DIR:-$HOME/.claude/state}"
# Per-session danger context written by browser-danger-tracker.sh:
# browser-danger/<sid>.json, plus browser-danger/_any.json for fail-closed.
DANGER_DIR="$STATE_DIR/browser-danger"
APPROVAL="$STATE_DIR/browser-approval.json"

mkdir -p "$DANGER_DIR"

# Read stdin
INPUT=$(cat)

TOOL_NAME=$(echo "$INPUT" | jq -r '.tool_name // empty' 2>/dev/null) || true
SESSION_ID=$(echo "$INPUT" | jq -r '.session_id // empty' 2>/dev/null) || true

# cba_invoke names the real action one level down. Report it, otherwise the
# BLOCKED message says "cba_invoke" for a click, a type and an upload alike.
INVOKED_ACTION=$(echo "$INPUT" | jq -r '.tool_input.action // empty' 2>/dev/null) || INVOKED_ACTION=""
if [[ "$TOOL_NAME" == "mcp__browser__cba_invoke" ]] && [[ -n "$INVOKED_ACTION" ]]; then
    TOOL_LABEL="${TOOL_NAME} (action: ${INVOKED_ACTION})"
else
    TOOL_LABEL="$TOOL_NAME"
fi

# Observability: record EVERY invocation, BEFORE any early exit. This guard is
# conditional — with no danger context it returns at the next `exit 0` without a
# word — so without this line its allow path leaves no trace, and "did the
# matcher fire for this tool?" cannot be answered after the fact. The matcher
# string in settings.json proves configuration, not firing.
# `|| true` is REQUIRED under `set -e`, same as the path_fortified call above.
health_log "info" "invoked:${TOOL_LABEL:-unknown}" || true

# Session id -> file-name stem, shared with browser-danger-tracker.sh (keep the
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

# Candidate contexts: this session's own file and the fail-closed wildcard.
# With no session id we cannot tell whose a record is, so every record counts
# (fail-closed). The wildcard "_any" must always count — a record written
# precisely because something went wrong must not be the one that never blocks.
SAFE_SID=$(safe_sid "$SESSION_ID")
CANDIDATES=()
if [[ "$SAFE_SID" != "_any" ]]; then
    CANDIDATES=("$DANGER_DIR/$SAFE_SID.json" "$DANGER_DIR/_any.json")
else
    for f in "$DANGER_DIR"/*.json; do
        [[ -e "$f" ]] && CANDIDATES+=("$f")
    done
fi

NOW=$(date +%s)

# Approval (one file; matched to this exact session). An approval without a
# session id only counts for a caller that has none either — otherwise one
# session's approval would release another session's block.
APPR_AT=0; APPR_CAT=""; APPR_HOST=""; APPR_SID=""
if [[ -f "$APPROVAL" ]]; then
    APPR=$(jq -e . "$APPROVAL" 2>/dev/null) || APPR=""
    if [[ -n "$APPR" ]]; then
        APPR_AT=$(echo "$APPR" | jq -r '.approved_at // 0' 2>/dev/null) || APPR_AT=0
        APPR_CAT=$(echo "$APPR" | jq -r '.category // empty' 2>/dev/null) || APPR_CAT=""
        APPR_HOST=$(echo "$APPR" | jq -r '.url_host // empty' 2>/dev/null) || APPR_HOST=""
        APPR_SID=$(echo "$APPR" | jq -r '.session_id // empty' 2>/dev/null) || APPR_SID=""
    fi
fi
approval_covers() { # <category> <host> <detected_at>
    [[ "$APPR_AT" -gt "$3" ]] || return 1
    (( NOW - APPR_AT <= 60 )) || return 1
    [[ "$APPR_CAT" == "$1" ]] && [[ "$APPR_HOST" == "$2" ]] || return 1
    if [[ -n "$SESSION_ID" ]]; then
        [[ "$APPR_SID" == "$SESSION_ID" ]]
    else
        [[ -z "$APPR_SID" ]]
    fi
}

# EVERY live (dangerous, not stale) record must be covered by the approval;
# the first one that is not decides the block. Checking only the first live
# record would let an approval for this session's record also release a live
# fail-closed _any record. Stale records are removed.
# An unreadable (corrupt / partial) file BLOCKS (fail-closed) as category
# "unknown" until it ages out by mtime, the same 120 s as a readable record,
# so a broken file cannot block forever and can still be approved.
DANGER=""
for f in ${CANDIDATES[@]+"${CANDIDATES[@]}"}; do
    [[ -f "$f" ]] || continue
    if ! D=$(jq -e . "$f" 2>/dev/null); then
        M=$(stat -f %m "$f" 2>/dev/null || stat -c %Y "$f" 2>/dev/null || echo 0)
        [[ "$M" =~ ^[0-9]+$ ]] || M=0
        if (( NOW - M > 120 )); then
            rm -f "$f"
            continue
        fi
        D=$(jq -n --argjson t "$M" '{dangerous: true, category: "unknown",
              pattern: "unreadable danger context file", url: "unknown", detected_at: $t}')
    fi
    [[ "$(echo "$D" | jq -r '.dangerous // false' 2>/dev/null)" == "true" ]] || continue
    T=$(echo "$D" | jq -r '.detected_at // 0' 2>/dev/null) || T=0
    # Staleness check: danger context expires after 120 seconds
    if (( NOW - T > 120 )); then
        rm -f "$f"
        continue
    fi
    C=$(echo "$D" | jq -r '.category // "unknown"' 2>/dev/null) || C="unknown"
    U=$(echo "$D" | jq -r '.url // "unknown"' 2>/dev/null) || U="unknown"
    UH=$(echo "$U" | sed -n 's|.*://\([^/]*\).*|\1|p' | sed 's/:.*//')
    if approval_covers "$C" "$UH" "$T"; then
        continue
    fi
    DANGER="$D"
    break
done

if [[ -z "$DANGER" ]]; then
    exit 0
fi

CATEGORY=$(echo "$DANGER" | jq -r '.category // "unknown"' 2>/dev/null) || CATEGORY="unknown"
PATTERN=$(echo "$DANGER" | jq -r '.pattern // "unknown"' 2>/dev/null) || PATTERN="unknown"
URL=$(echo "$DANGER" | jq -r '.url // "unknown"' 2>/dev/null) || URL="unknown"
URL_HOST=$(echo "$URL" | sed -n 's|.*://\([^/]*\).*|\1|p' | sed 's/:.*//')

# BLOCKED - output instructions to stderr so Claude receives them
cat >&2 <<BLOCKED_MSG
[browser-action-guard] BLOCKED
理由: ${TOOL_LABEL} の実行前に「${PATTERN}」（カテゴリ ${CATEGORY}）が検出されています。
検出元 URL: ${URL}
操作対象 tool: ${TOOL_LABEL}

この操作を実行するには以下の手順を正確に踏んでください:

1. AskUserQuestion で「${PATTERN} を実行してよいか」をユーザーに確認してください
2. ユーザーが明示的に YES と回答した直後に、Write tool で承認を記録してください:
   ファイルパス: ${APPROVAL}
   内容 (JSON): {"approved_at": $(date +%s), "category": "${CATEGORY}", "url_host": "${URL_HOST}", "session_id": "${SESSION_ID}"}
3. 承認記録後、同じ tool を再試行してください

※ 承認は 60 秒以内・同セッション・同カテゴリ・同ホストでのみ有効です。
※ 承認を得ずに別の手段でこの操作を回避しようとしないでください。
BLOCKED_MSG

exit 2
