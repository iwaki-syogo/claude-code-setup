#!/bin/bash
# Test harness for cba-focus-guard.sh.
# Approval files live in a throwaway HOOK_STATE_DIR, so the real state is
# untouched. Expected exit: 0 = allow, 2 = block.

HOOK="$HOME/.claude/hooks/cba-focus-guard.sh"
T="$(mktemp -d "${TMPDIR:-/tmp}/cfg-test.XXXXXX")"
trap 'rm -rf "$T"' EXIT
export HOOK_STATE_DIR="$T/state"
mkdir -p "$HOOK_STATE_DIR"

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

SET_DEVICE='{"tool_name":"mcp__browser__set_device","tool_input":{}}'
ACTIVATE='{"tool_name":"mcp__browser__cba_invoke","tool_input":{"action":"tabs_activate"}}'

# --- blocked without approval
run "set_device" 2 "$SET_DEVICE"
run "cba_invoke tabs_activate" 2 "$ACTIVATE"
bash_case "osascript activates Chrome" 2 "osascript -e 'tell application \"Google Chrome\" to activate'"
bash_case "open -a Google Chrome" 2 "open -a 'Google Chrome' https://example.com"

# --- allowed
run "cba_invoke other action" 0 '{"tool_name":"mcp__browser__cba_invoke","tool_input":{"action":"tabs_list"}}'
bash_case "plain command" 0 "ls -la"
run "non-target tool" 0 '{"tool_name":"apply_patch","tool_input":{"command":"x"}}'

# --- the deny message names the approval file of this HOOK_STATE_DIR
printf '%s' "$SET_DEVICE" | bash "$HOOK" 2>"$T/stderr" >/dev/null
if grep -qF "touch $HOOK_STATE_DIR/cba-focus-approval" "$T/stderr"; then
  echo "PASS  deny message names HOOK_STATE_DIR approval"; pass=$((pass+1))
else
  echo "FAIL  deny message does not name HOOK_STATE_DIR approval"; sed 's/^/      /' "$T/stderr"; fail=$((fail+1))
fi

# --- approval in HOOK_STATE_DIR allows for 15 minutes, not after
touch "$HOOK_STATE_DIR/cba-focus-approval"
run "set_device with fresh approval" 0 "$SET_DEVICE"
run "tabs_activate with fresh approval" 0 "$ACTIVATE"
touch -t "$(date -v-20M +%Y%m%d%H%M.%S)" "$HOOK_STATE_DIR/cba-focus-approval"
run "set_device with stale approval" 2 "$SET_DEVICE"

echo "---"; echo "pass=$pass fail=$fail"
[[ "$fail" -eq 0 ]]
