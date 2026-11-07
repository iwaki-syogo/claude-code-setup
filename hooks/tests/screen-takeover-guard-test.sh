#!/bin/bash
# Test harness for screen-takeover-guard.sh.
# Approval files live in a throwaway HOOK_STATE_DIR, so the real state is
# untouched. Expected exit: 0 = allow, 2 = block.

HOOK="$HOME/.claude/hooks/screen-takeover-guard.sh"
T="$(mktemp -d "${TMPDIR:-/tmp}/stg-test.XXXXXX")"
trap 'rm -rf "$T"' EXIT
export HOOK_STATE_DIR="$T/state"
mkdir -p "$HOOK_STATE_DIR"
APPROVAL="$HOOK_STATE_DIR/screen-approval.json"

pass=0; fail=0
run() {
  local desc="$1" expect="$2" payload="$3"
  printf '%s' "$payload" | bash "$HOOK" >/dev/null 2>"$T/stderr"
  local rc=$?
  if [[ "$rc" -eq "$expect" ]]; then
    echo "PASS  ($rc) $desc"; pass=$((pass+1))
  else
    echo "FAIL  (got $rc, want $expect) $desc"; sed 's/^/      /' "$T/stderr"; fail=$((fail+1))
  fi
}
bash_case() {  # desc expect command
  run "$1" "$2" "$(printf '{"tool_name":"Bash","tool_input":{"command":%s}}' "$(printf '%s' "$3" | jq -Rs .)")"
}
grant() {  # seconds granted_at
  printf '{"what":"test","seconds":%s,"granted_at":%s}' "$1" "$2" > "$APPROVAL"
}

FILE_SCRIPT="osascript /tmp/x/reload.applescript reload"
INLINE_UI="osascript -e 'tell application \"Google Chrome\" to activate'"
INLINE_RO="osascript -e 'tell application \"Google Chrome\" to get URL of active tab of window 1'"

# --- blocked without approval
bash_case "osascript from a file" 2 "$FILE_SCRIPT"
bash_case "osascript heredoc" 2 "osascript <<'EOF'
tell application \"Finder\" to get name of window 1
EOF"
bash_case "inline osascript activate" 2 "$INLINE_UI"
bash_case "inline osascript System Events keystroke" 2 "osascript -e 'tell application \"System Events\" to keystroke \"a\"'"
bash_case "cliclick" 2 "/opt/homebrew/bin/cliclick c:100,200"
bash_case "cliclick after pipe" 2 "echo x | cliclick c:1,1"

# --- allowed
bash_case "read-only inline osascript" 0 "$INLINE_RO"
bash_case "plain command" 0 "ls -la"
bash_case "word containing cliclick is not the tool" 0 "cat notes-about-cliclick.md"
run "non-Bash tool" 0 '{"tool_name":"Read","tool_input":{"file_path":"/tmp/osascript.txt"}}'

# --- approval window
grant 600 "$(date +%s)"
bash_case "file script with fresh approval" 0 "$FILE_SCRIPT"
bash_case "cliclick with fresh approval" 0 "/opt/homebrew/bin/cliclick c:100,200"
grant 600 "$(( $(date +%s) - 700 ))"
bash_case "file script with expired approval" 2 "$FILE_SCRIPT"
grant 0 "$(date +%s)"
bash_case "approval with zero seconds" 2 "$FILE_SCRIPT"
printf '{"what":"test","seconds":"soon"}' > "$APPROVAL"
bash_case "malformed approval" 2 "$FILE_SCRIPT"
rm -f "$APPROVAL"

# --- the deny message names the approval file of this HOOK_STATE_DIR
printf '%s' "$(printf '{"tool_name":"Bash","tool_input":{"command":%s}}' "$(printf '%s' "$FILE_SCRIPT" | jq -Rs .)")" | bash "$HOOK" 2>"$T/stderr" >/dev/null
if grep -qF "$APPROVAL" "$T/stderr"; then
  echo "PASS  deny message names HOOK_STATE_DIR approval"; pass=$((pass+1))
else
  echo "FAIL  deny message does not name HOOK_STATE_DIR approval"; sed 's/^/      /' "$T/stderr"; fail=$((fail+1))
fi

# --- cannot-evaluate paths
run "broken JSON mentioning osascript" 2 '{"tool_name":"Bash","tool_input":{"command":"osascript x.scpt"'
run "broken JSON without a target" 0 '{"tool_name":"Bash","tool_input":{"command":"ls"'
# No jq: a copy of the hook minus its PATH line, run with an empty PATH.
# The harness checks that the only removed line is the PATH append.
grep -v '^PATH="\${PATH:+\${PATH}:}' "$HOOK" > "$T/hook-nopath.sh"
if [[ "$(diff "$HOOK" "$T/hook-nopath.sh" | grep -c '^<')" -eq 1 ]]; then
  printf '%s' "$(printf '{"tool_name":"Bash","tool_input":{"command":%s}}' "$(printf '%s' "$FILE_SCRIPT" | jq -Rs .)")" | PATH="/nonexistent" /bin/bash "$T/hook-nopath.sh" >/dev/null 2>"$T/stderr"
  rc=$?
  if [[ "$rc" -eq 2 ]]; then echo "PASS  (2) no jq on PATH with osascript blocks"; pass=$((pass+1)); else echo "FAIL  (got $rc, want 2) no jq on PATH with osascript blocks"; sed 's/^/      /' "$T/stderr"; fail=$((fail+1)); fi
else
  echo "FAIL  could not isolate the PATH line for the no-jq measurement"; fail=$((fail+1))
fi

# --- health log records allow and deny
if [[ -f "$HOOK_STATE_DIR/hook-health/screen-takeover-guard.log" ]] && grep -q '"verdict":"deny"' "$HOOK_STATE_DIR/hook-health/screen-takeover-guard.log" && grep -q '"verdict":"allow-approved"' "$HOOK_STATE_DIR/hook-health/screen-takeover-guard.log"; then
  echo "PASS  health log has deny and allow-approved lines"; pass=$((pass+1))
else
  echo "FAIL  health log missing"; fail=$((fail+1))
fi

echo "---"; echo "pass=$pass fail=$fail"
[[ "$fail" -eq 0 ]]
