#!/bin/bash
# Pattern-matching regression test for browser-danger-tracker.sh.
#
# Why this exists: the category-C list held a bare "Truncate", and `grep -i`
# makes "truncate" a prefix of "truncated". read_page's own
# "[truncated] N subtree(s) dropped at max depth" notice therefore put the
# guard into category C, and every click was blocked for 120s while nothing
# was truncating anything. Large pages hit this often.
#
# The fix made the pattern list extended-regex and anchored that one entry.
# These cases pin BOTH halves: the notice must not fire, and real SQL
# TRUNCATE in all its shapes must still fire.
#
# Run against the live hook:
#   bash ~/.claude/hooks/tests/browser-danger-tracker-pattern-test.sh
# Run against a variant (e.g. to prove the test detects the old bug):
#   HOOK_UNDER_TEST=/path/to/old-tracker.sh bash .../browser-danger-tracker-pattern-test.sh
#
# The hook derives its state dir from $HOME, so every case runs under a
# throwaway HOME and the live ~/.claude/state is never written.
set -u

HOOK="${HOOK_UNDER_TEST:-$HOME/.claude/hooks/browser-danger-tracker.sh}"

if ! command -v jq >/dev/null 2>&1; then
    printf '%s\n' "jq is not resolvable on PATH; cannot build payloads" >&2
    exit 2
fi
if [[ ! -f "$HOOK" ]]; then
    printf '%s\n' "hook not found: $HOOK" >&2
    exit 2
fi

SANDBOX=$(mktemp -d "${TMPDIR:-/tmp}/tracker-test.XXXXXX") || exit 2
trap 'rm -rf "$SANDBOX"' EXIT

pass=0
fail=0

# run_case <name> <page text> <expected category: none|A|B|C>
run_case() {
    local name="$1" text="$2" expect="$3"
    local fakehome
    fakehome=$(mktemp -d "$SANDBOX/home.XXXXXX") || return
    mkdir -p "$fakehome/.claude/state"

    jq -n --arg t "$text" '{
        session_id: "test-session",
        tool_name: "mcp__browser__read_page",
        tool_input: { url: "https://app.example.com/items/1" },
        tool_response: { content: $t }
    }' | HOME="$fakehome" bash "$HOOK" >/dev/null 2>&1

    local ctx="$fakehome/.claude/state/browser-danger/test-session.json"
    local got="none"
    if [[ -f "$ctx" ]]; then
        got=$(jq -r 'if .dangerous == true then .category else "none" end' "$ctx" 2>/dev/null) || got="unreadable"
    fi

    if [[ "$got" == "$expect" ]]; then
        printf 'PASS  %-46s expect=%-4s got=%s\n' "$name" "$expect" "$got"
        pass=$((pass + 1))
    else
        printf 'FAIL  %-46s expect=%-4s got=%s\n' "$name" "$expect" "$got"
        fail=$((fail + 1))
    fi
}

printf '%s\n' "--- tool scaffolding must NOT fire (the truncation-notice false positive) ---"
run_case "read_page truncation notice" '[truncated] 42 subtree(s) dropped at max depth' none
run_case "prose: output was truncated" 'The response was truncated for brevity.' none
run_case "ordinary app page snippet" 'heading "Settings"
button "Save"
generic "Workspace: demo"
[truncated] 42 subtree(s) dropped at max depth' none

printf '%s\n' "--- SQL TRUNCATE must still fire (category C) ---"
run_case "TRUNCATE TABLE users;" 'TRUNCATE TABLE users;' C
run_case "truncate users;" 'truncate users;' C
run_case "bare Truncate button label (end of line)" 'Truncate' C
run_case "Truncate followed by punctuation" 'Truncate!' C

printf '%s\n' "--- the other categories are unchanged ---"
run_case "Drop table (C)" 'DROP TABLE sessions' C
run_case "Delete account (C)" 'Delete account' C
run_case "アカウントを削除 (C)" 'アカウントを削除' C
run_case "Reset password (B)" 'Reset password' B
run_case "パスワードリセット (B)" 'パスワードリセット' B
run_case "Send invoice (A, non-localhost)" 'Send invoice' A
run_case "benign page (none)" 'ようこそ。ダッシュボードです。' none

printf '\npass=%d fail=%d\n' "$pass" "$fail"
[[ "$fail" -eq 0 ]]
