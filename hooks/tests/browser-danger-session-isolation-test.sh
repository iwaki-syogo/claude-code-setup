#!/bin/bash
# Session isolation of the browser danger context (2026-10-07).
# Before: one machine-wide browser-danger-context.json. A later detection by
# session B overwrote A's record, and A's guard then skipped it as "another
# session's" — A's block was silently lifted. Also checks HOOK_STATE_DIR keeps
# a second agent (Codex) out of Claude's state.
set -u
HOOKS="$(cd "$(dirname "$0")/.." && pwd)"
TRACKER="$HOOKS/browser-danger-tracker.sh"
GUARD="$HOOKS/browser-action-guard.sh"
SANDBOX=$(mktemp -d "${TMPDIR:-/tmp}/bdsi.XXXXXX"); trap 'rm -rf "$SANDBOX"' EXIT
pass=0; fail=0
ok()  { printf 'PASS  %s\n' "$1"; pass=$((pass+1)); }
ng()  { printf 'FAIL  %s\n' "$1"; fail=$((fail+1)); }

track() { # <home> <sid> <page text> [extra env]
  jq -n --arg s "$2" --arg t "$3" '{session_id:$s, tool_name:"mcp__browser__read_page",
    tool_input:{url:"https://example.com/x"}, tool_response:{content:$t}}' \
  | env HOME="$1" ${4:-} bash "$TRACKER" >/dev/null 2>&1
}
guard() { # <home> <sid> [extra env] -> exit code
  jq -n --arg s "$2" '{session_id:$s, tool_name:"mcp__browser__click", tool_input:{}}' \
  | env HOME="$1" ${3:-} bash "$GUARD" >/dev/null 2>&1; echo $?
}

H="$SANDBOX/h1"; mkdir -p "$H/.claude/state"
track "$H" sess-A "Delete account"
[[ "$(guard "$H" sess-A)" == 2 ]] && ok "A blocked after own detection" || ng "A blocked after own detection"
track "$H" sess-B "Reset password"
[[ "$(guard "$H" sess-A)" == 2 ]] && ok "A still blocked after B's later detection (old bug)" || ng "A still blocked after B's later detection (old bug)"
[[ "$(guard "$H" sess-B)" == 2 ]] && ok "B blocked by own detection" || ng "B blocked by own detection"
[[ "$(guard "$H" sess-C)" == 0 ]] && ok "unrelated session C not blocked" || ng "unrelated session C not blocked"
[[ "$(guard "$H" "")" == 2 ]] && ok "empty session id is blocked by any record (fail-closed)" || ng "empty session id is blocked by any record (fail-closed)"

H="$SANDBOX/h2"; mkdir -p "$H/.claude/state"
track "$H" "" "Delete account"
[[ -f "$H/.claude/state/browser-danger/_any.json" ]] && ok "no session id -> _any.json" || ng "no session id -> _any.json"
[[ "$(guard "$H" sess-X)" == 2 ]] && ok "_any record blocks every session" || ng "_any record blocks every session"

H="$SANDBOX/h3"; mkdir -p "$H/.claude/state"
track "$H" "../../evil" "Delete account"
[[ -f "$H/.claude/state/browser-danger/evil.json" ]] && ok "session id sanitized to a plain file name" || ng "session id sanitized to a plain file name"

H="$SANDBOX/h4"; mkdir -p "$H/.claude/state"
track "$H" codex-1 "Delete account" "HOOK_STATE_DIR=$H/.codex/state"
[[ -f "$H/.codex/state/browser-danger/codex-1.json" ]] && ok "HOOK_STATE_DIR: written under the override" || ng "HOOK_STATE_DIR: written under the override"
[[ -z "$(ls -A "$H/.claude/state" 2>/dev/null)" ]] && ok "HOOK_STATE_DIR: nothing written to ~/.claude/state" || ng "HOOK_STATE_DIR: nothing written to ~/.claude/state"
[[ "$(guard "$H" codex-1 "HOOK_STATE_DIR=$H/.codex/state")" == 2 ]] && ok "HOOK_STATE_DIR: guard reads the override" || ng "HOOK_STATE_DIR: guard reads the override"

H="$SANDBOX/h5"; mkdir -p "$H/.claude/state/browser-danger"
jq -n --argjson t $(( $(date +%s) - 200 )) '{dangerous:true,category:"C",pattern:"x",url:"u",detected_at:$t,session_id:"old"}' > "$H/.claude/state/browser-danger/old.json"
[[ "$(guard "$H" old)" == 0 ]] && [[ ! -f "$H/.claude/state/browser-danger/old.json" ]] && ok "stale record expires and is removed" || ng "stale record expires and is removed"

now=$(date +%s)
mk() { # <home> <name> <category> <host> <age>
  jq -n --arg c "$3" --arg u "https://$4/x" --argjson t $(( now - $5 )) --arg s "$2" \
    '{dangerous:true,category:$c,pattern:"p",url:$u,detected_at:$t,session_id:$s}' > "$1/.claude/state/browser-danger/$2.json"
}
approve() { # <home> <category> <host> <sid>
  jq -n --argjson t "$now" --arg c "$2" --arg h "$3" --arg s "$4" \
    '{approved_at:($t+1),category:$c,url_host:$h,session_id:$s}' > "$1/.claude/state/browser-approval.json"
}

H="$SANDBOX/h6"; mkdir -p "$H/.claude/state/browser-danger"
mk "$H" A C ex.com 5; mk "$H" _any unknown unknown 3; approve "$H" C ex.com A
[[ "$(guard "$H" A)" == 2 ]] && ok "approval for own record does not release a live _any record" || ng "approval for own record does not release a live _any record"
rm "$H/.claude/state/browser-danger/_any.json"
[[ "$(guard "$H" A)" == 0 ]] && ok "approval releases own record when it is the only one" || ng "approval releases own record when it is the only one"

H="$SANDBOX/h7"; mkdir -p "$H/.claude/state/browser-danger"
mk "$H" A C ex.com 5; mk "$H" B B other.com 5; approve "$H" C ex.com ""
[[ "$(guard "$H" "")" == 2 ]] && ok "no sid: A approved but B live -> blocked" || ng "no sid: A approved but B live -> blocked"

H="$SANDBOX/h8"; mkdir -p "$H/.claude/state/browser-danger"
mk "$H" X C ex.com 5; approve "$H" C ex.com ""
[[ "$(guard "$H" X)" == 2 ]] && ok "approval without session id does not release session X" || ng "approval without session id does not release session X"
approve "$H" C ex.com X
[[ "$(guard "$H" X)" == 0 ]] && ok "approval with matching session id releases X" || ng "approval with matching session id releases X"

H="$SANDBOX/h9"; mkdir -p "$H/.claude/state"
LONG=$(printf 'a%.0s' $(seq 1 300))
track "$H" "$LONG" "Delete account"
[[ -n "$(ls "$H/.claude/state/browser-danger/" 2>/dev/null)" ]] && ok "300-char session id still writes a record" || ng "300-char session id still writes a record"
[[ "$(guard "$H" "$LONG")" == 2 ]] && ok "300-char session id is blocked" || ng "300-char session id is blocked"

echo "--- pass=$pass fail=$fail"
[[ $fail -eq 0 ]]
