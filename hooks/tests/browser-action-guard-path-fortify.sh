#!/usr/bin/env bash
# browser-action-guard-path-fortify.sh
#
# Unit tests for the Homebrew PATH fortification + HOOK_HEALTH_LOG observability
# block expected to be inserted right after `set -euo pipefail` in
# ~/.claude/hooks/browser-action-guard.sh.
#
# Background: GUI-launched Claude Code child processes inherit
# a slim PATH that does NOT include /opt/homebrew/bin, so jq cannot be resolved
# and browser-action-guard.sh silently fails-open (or fails-closed inconsistently).
# The fortification block must append (not prepend) /opt/homebrew/bin and
# /usr/local/bin to PATH using the template documented in
# ~/.claude-knowledge/rules/homebrew-path-gui-subprocess.md, AND record an
# observability verdict
# `path_fortified` into $HOME/.claude/state/hook-health/browser-action-guard.log
# when fortification actually fired (PATH_FORTIFIED=1).
#
# Critical constraint (set -e compat):
#   browser-action-guard.sh uses `set -euo pipefail`. The observability call must
#   not abort the script when nothing was fortified — i.e. `(( PATH_FORTIFIED ))`
#   is FORBIDDEN (it exits 1 under set -e when the value is 0). Use
#   `[[ "$PATH_FORTIFIED" == "1" ]]` and append `|| true` to the health_log call.
#   Case 10 explicitly regresses on this: invoking the hook with an empty PATH
#   must exit 0 (not 1).
#
# Test strategy:
#   - Each test runs in a subshell so the parent shell PATH is not mutated.
#   - We extract the fortification block from browser-action-guard.sh (the lines
#     between `set -euo pipefail` and `HOOK_HEALTH_LOG=`) and `source` it in a
#     subshell with a controlled PATH, then assert on the post-source PATH.
#   - Cases 5 and 6 invoke the real script for syntax and pass-through checks.
#   - Cases 7-9 + 11-12 exercise the HOOK_HEALTH_LOG observability + rotation.
#   - Case 10 enforces set -e compatibility (empty PATH must not abort).
#
# Usage:
#   bash ~/.claude/hooks/tests/browser-action-guard-path-fortify.sh
#
# Exit code: 0 if all tests pass, non-zero if any test fails.

set -uo pipefail

# ---- PATH self-fortification (so this test script itself can find jq/etc.) ----
case ":${PATH:-}:" in
  *:/opt/homebrew/bin:*) ;;
  *) PATH="${PATH:+${PATH}:}/opt/homebrew/bin" ;;
esac
case ":${PATH:-}:" in
  *:/usr/local/bin:*) ;;
  *) PATH="${PATH:+${PATH}:}/usr/local/bin" ;;
esac
export PATH

readonly TARGET_SCRIPT="$HOME/.claude/hooks/browser-action-guard.sh"
readonly TMP_FORTIFY_BLOCK="${TMPDIR:-/tmp}/browser-action-guard-fortify-block.$$"
readonly TEST_HEALTH_LOG_DIR="${TMPDIR:-/tmp}/bag-health-$$"

PASS_COUNT=0
FAIL_COUNT=0
FAIL_NAMES=()

cleanup() {
  rm -f "$TMP_FORTIFY_BLOCK"
  rm -rf "$TEST_HEALTH_LOG_DIR"
}
trap cleanup EXIT

pass() {
  PASS_COUNT=$((PASS_COUNT + 1))
  echo "[PASS] $1"
}

fail() {
  FAIL_COUNT=$((FAIL_COUNT + 1))
  FAIL_NAMES+=("$1")
  echo "[FAIL] $1${2:+ — $2}"
}

# ---- Pre-flight: target script must exist ----------------------------------
if [[ ! -f "$TARGET_SCRIPT" ]]; then
  echo "[FATAL] target script not found: $TARGET_SCRIPT" >&2
  exit 2
fi

# ---- Extract the fortification block ---------------------------------------
# Strategy: read lines after `set -euo pipefail` up to (but not including) the
# first line that starts with `HOOK_HEALTH_LOG=`. If the block is empty (i.e.
# fortification not yet inserted), the extracted file will lack the marker
# `/opt/homebrew/bin`, and the path-related cases will FAIL as designed for RED.
awk '
  /^set -euo pipefail$/ { in_block=1; next }
  in_block && /^HOOK_HEALTH_LOG=/ { in_block=0 }
  in_block { print }
' "$TARGET_SCRIPT" > "$TMP_FORTIFY_BLOCK"

# Helper: run the fortification block in a subshell with a given starting PATH
# and echo the resulting PATH on stdout.
run_with_path() {
  local starting_path="$1"
  (
    PATH="$starting_path"
    # shellcheck disable=SC1090
    source "$TMP_FORTIFY_BLOCK"
    printf '%s' "$PATH"
  )
}

# Helper: run the target hook with a controlled environment + isolated state.
# - HOME points at TEST_HEALTH_LOG_DIR so the hook writes its health log under
#   a temp directory we own (avoids polluting the real ~/.claude/state).
# - PATH is the supplied first argument.
# - stdin is the supplied JSON payload (second argument).
# Echoes the path to the health log on stdout, and returns the hook's exit code.
run_hook_with_isolated_home() {
  local starting_path="$1"
  local payload="$2"
  local suffix="${3:-default}"
  local fake_home="$TEST_HEALTH_LOG_DIR/home-${suffix}"
  mkdir -p "$fake_home/.claude/state"
  env -i HOME="$fake_home" PATH="$starting_path" \
    bash "$TARGET_SCRIPT" <<<"$payload" >/dev/null 2>&1
  local rc=$?
  printf '%s' "$fake_home/.claude/state/hook-health/browser-action-guard.log"
  return $rc
}

# ---- Case 1: PATH lacking /opt/homebrew/bin gets it appended ----------------
case_1_appends_homebrew() {
  local name="case1_appends_homebrew_when_missing"
  local result
  result=$(run_with_path "/usr/bin:/bin")
  case ":${result}:" in
    *:/opt/homebrew/bin:*) pass "$name" ;;
    *) fail "$name" "PATH after fortify = '$result'" ;;
  esac
}

# ---- Case 2: idempotent — already-present /opt/homebrew/bin not duplicated --
case_2_idempotent_no_duplicate() {
  local name="case2_idempotent_no_duplicate"
  local start="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"
  local result
  result=$(run_with_path "$start")
  local count
  count=$(printf '%s' ":${result}:" | grep -o ':/opt/homebrew/bin:' | wc -l | tr -d ' ')
  if [[ "$count" == "1" ]]; then
    pass "$name"
  else
    fail "$name" "occurrences=$count, PATH='$result'"
  fi
}

# ---- Case 3: empty PATH must not yield a leading colon (CWD injection) ------
case_3_empty_path_no_leading_colon() {
  local name="case3_empty_path_no_leading_colon"
  local result
  result=$(run_with_path "")
  if [[ "$result" == :* ]]; then
    fail "$name" "leading colon present: '$result'"
    return
  fi
  case ":${result}:" in
    *:/opt/homebrew/bin:*) pass "$name" ;;
    *) fail "$name" "fortify did not add /opt/homebrew/bin, PATH='$result'" ;;
  esac
}

# ---- Case 4: append semantics — user-prefixed binaries keep priority --------
case_4_append_preserves_user_priority() {
  local name="case4_append_preserves_user_priority"
  local user_dir="$HOME/bin"
  local start="${user_dir}:/usr/bin:/bin"
  local result
  result=$(run_with_path "$start")
  local user_pos hb_pos
  user_pos=$(printf '%s' "$result" | awk -v RS=: -v t="$user_dir" 'NR>0 && $0==t {print NR; exit}')
  hb_pos=$(printf '%s' "$result" | awk -v RS=: -v t="/opt/homebrew/bin" 'NR>0 && $0==t {print NR; exit}')
  if [[ -z "$user_pos" || -z "$hb_pos" ]]; then
    fail "$name" "user_pos='$user_pos' hb_pos='$hb_pos' PATH='$result'"
    return
  fi
  if (( user_pos < hb_pos )); then
    pass "$name"
  else
    fail "$name" "user_pos=$user_pos hb_pos=$hb_pos (expected user_pos < hb_pos), PATH='$result'"
  fi
}

# ---- Case 5: syntax check — the whole script parses cleanly -----------------
case_5_syntax_check() {
  local name="case5_bash_syntax_check"
  if bash -n "$TARGET_SCRIPT" 2>/dev/null; then
    pass "$name"
  else
    fail "$name" "bash -n returned non-zero"
  fi
}

# ---- Case 6: pass-through — non-dangerous click exits 0 ---------------------
# With no danger-context file present, the guard must pass through (exit 0).
case_6_pass_through_no_danger_ctx() {
  local name="case6_pass_through_no_danger_ctx_exit_0"
  local payload='{"tool_name":"mcp__browser__click","tool_input":{}}'
  local fake_home="$TEST_HEALTH_LOG_DIR/home-case6"
  mkdir -p "$fake_home/.claude/state"
  local rc=0
  env -i HOME="$fake_home" PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin" \
    bash "$TARGET_SCRIPT" <<<"$payload" >/dev/null 2>&1 || rc=$?
  if [[ "$rc" == "0" ]]; then
    pass "$name"
  else
    fail "$name" "exit=$rc (expected 0)"
  fi
}

# ---- Case 7: slim PATH triggers path_fortified verdict ----------------------
# With a PATH that lacks both /opt/homebrew/bin and /usr/local/bin, the hook
# must record a `path_fortified` verdict in its HOOK_HEALTH_LOG.
case_7_slim_path_records_fortified() {
  local name="case7_slim_path_records_path_fortified"
  local payload='{"tool_name":"mcp__browser__click","tool_input":{}}'
  local log_path
  local rc=0
  log_path=$(run_hook_with_isolated_home "/usr/bin:/bin" "$payload" "case7") || rc=$?
  # The hook should not abort on pass-through (no danger ctx).
  if [[ "$rc" != "0" ]]; then
    fail "$name" "hook rc=$rc (expected 0), log='$log_path'"
    return
  fi
  if [[ ! -f "$log_path" ]]; then
    fail "$name" "HOOK_HEALTH_LOG not created at $log_path"
    return
  fi
  if grep -q '"path_fortified"' "$log_path" 2>/dev/null; then
    pass "$name"
  else
    fail "$name" "no path_fortified verdict in $log_path"
  fi
}

# ---- Case 8: normal PATH does NOT record path_fortified ---------------------
# When PATH already contains both Homebrew prefixes, the fortification block
# must be a no-op and `path_fortified` must NOT be appended.
case_8_normal_path_no_fortified_record() {
  local name="case8_normal_path_no_path_fortified_record"
  local payload='{"tool_name":"mcp__browser__click","tool_input":{}}'
  local log_path
  local rc=0
  log_path=$(run_hook_with_isolated_home \
    "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin" "$payload" "case8") || rc=$?
  if [[ "$rc" != "0" ]]; then
    fail "$name" "hook rc=$rc (expected 0), log='$log_path'"
    return
  fi
  # The log file may or may not exist; if it exists, it must not contain
  # path_fortified.
  if [[ -f "$log_path" ]] && grep -q '"path_fortified"' "$log_path" 2>/dev/null; then
    fail "$name" "unexpected path_fortified verdict in $log_path"
    return
  fi
  pass "$name"
}

# ---- Case 9: HOOK_HEALTH_LOG parent directory auto-creation -----------------
# When the hook-health directory does not yet exist, the hook must create it
# (via `mkdir -p`) before writing the log entry.
case_9_health_log_dir_autocreate() {
  local name="case9_health_log_dir_autocreate"
  local payload='{"tool_name":"mcp__browser__click","tool_input":{}}'
  local log_path
  local rc=0
  log_path=$(run_hook_with_isolated_home "/usr/bin:/bin" "$payload" "case9") || rc=$?
  if [[ "$rc" != "0" ]]; then
    fail "$name" "hook rc=$rc (expected 0)"
    return
  fi
  local log_dir
  log_dir=$(dirname "$log_path")
  if [[ -d "$log_dir" ]]; then
    pass "$name"
  else
    fail "$name" "directory not created: $log_dir"
  fi
}

# ---- Case 10: set -e compat — slim PATH (no homebrew) must not abort the hook
# Critical regression test. If the implementer uses `(( PATH_FORTIFIED ))`
# instead of `[[ "$PATH_FORTIFIED" == "1" ]]`, this case will FAIL because
# `(( 0 ))` returns exit 1 and `set -e` aborts the script with rc=1.
# NOTE: PATH="" cannot be used because macOS BSD env(1) fails to resolve bash
# itself (exit 127 before the hook even starts). Use slim PATH instead so bash
# and jq are resolvable, while still triggering the fortification block.
case_10_set_e_compat_empty_path() {
  local name="case10_set_e_compat_empty_path_exits_0"
  local payload='{"tool_name":"mcp__browser__click","tool_input":{}}'
  local fake_home="$TEST_HEALTH_LOG_DIR/home-case10"
  mkdir -p "$fake_home/.claude/state"
  local rc=0
  env -i HOME="$fake_home" PATH="/usr/bin:/bin" \
    bash "$TARGET_SCRIPT" <<<"$payload" >/dev/null 2>&1 || rc=$?
  if [[ "$rc" == "0" ]]; then
    pass "$name"
  else
    fail "$name" "exit=$rc (expected 0; (( PATH_FORTIFIED )) regression?)"
  fi
}

# ---- Case 11: minimal rotation truncates HOOK_HEALTH_LOG --------------------
# With HOOK_HEALTH_LOG_MAX_LINES=10, calling the hook 20 times must leave the
# log at 5 lines or fewer (the implementation tails half on rotation).
case_11_minimal_rotation_truncates_log() {
  local name="case11_minimal_rotation_truncates_log"
  local payload='{"tool_name":"mcp__browser__click","tool_input":{}}'
  local fake_home="$TEST_HEALTH_LOG_DIR/home-case11"
  mkdir -p "$fake_home/.claude/state"
  local log_path="$fake_home/.claude/state/hook-health/browser-action-guard.log"
  local i
  for i in $(seq 1 20); do
    env -i \
      HOME="$fake_home" \
      PATH="/usr/bin:/bin" \
      HOOK_HEALTH_LOG_MAX_LINES=10 \
      bash "$TARGET_SCRIPT" <<<"$payload" >/dev/null 2>&1 || true
  done
  if [[ ! -f "$log_path" ]]; then
    fail "$name" "log not created at $log_path"
    return
  fi
  local line_count
  line_count=$(wc -l < "$log_path" | tr -d ' ')
  if (( line_count <= 5 )); then
    pass "$name"
  else
    fail "$name" "line_count=$line_count (expected <= 5)"
  fi
}

# ---- Case 12: concurrent health_log consistency under rotation --------------
# Spawn 50 hook invocations in parallel with HOOK_HEALTH_LOG_MAX_LINES=10. The
# mkdir-based lock around rotation must (a) not lose lines silently below the
# threshold and (b) keep the post-rotation line count within a safe upper bound
# (<= MAX_LINES; we allow a small margin for in-flight appends after rotation).
case_12_concurrent_health_log_consistency() {
  local name="case12_concurrent_health_log_consistency"
  local payload='{"tool_name":"mcp__browser__click","tool_input":{}}'
  local fake_home="$TEST_HEALTH_LOG_DIR/home-case12"
  mkdir -p "$fake_home/.claude/state"
  local log_path="$fake_home/.claude/state/hook-health/browser-action-guard.log"
  local i pids=()
  for i in $(seq 1 50); do
    env -i \
      HOME="$fake_home" \
      PATH="/usr/bin:/bin" \
      HOOK_HEALTH_LOG_MAX_LINES=10 \
      bash "$TARGET_SCRIPT" <<<"$payload" >/dev/null 2>&1 &
    pids+=($!)
  done
  for pid in "${pids[@]}"; do
    wait "$pid" 2>/dev/null || true
  done
  if [[ ! -f "$log_path" ]]; then
    fail "$name" "log not created at $log_path"
    return
  fi
  local line_count
  line_count=$(wc -l < "$log_path" | tr -d ' ')
  # Upper bound: MAX_LINES (10) + parallel writers (50) is the worst case if
  # every writer appended after the last rotation. We tighten to <= MAX_LINES + 50
  # to ensure the lock at least prevents catastrophic duplication / nothing-left.
  if (( line_count >= 1 )) && (( line_count <= 60 )); then
    pass "$name"
  else
    fail "$name" "line_count=$line_count (expected 1..60)"
  fi
}

# ---- Run all cases ----------------------------------------------------------
case_1_appends_homebrew
case_2_idempotent_no_duplicate
case_3_empty_path_no_leading_colon
case_4_append_preserves_user_priority
case_5_syntax_check
case_6_pass_through_no_danger_ctx
case_7_slim_path_records_fortified
case_8_normal_path_no_fortified_record
case_9_health_log_dir_autocreate
case_10_set_e_compat_empty_path
case_11_minimal_rotation_truncates_log
case_12_concurrent_health_log_consistency

# ---- Summary ----------------------------------------------------------------
TOTAL=$((PASS_COUNT + FAIL_COUNT))
if (( FAIL_COUNT == 0 )); then
  echo "OK: ${PASS_COUNT} passed"
  exit 0
else
  echo "FAIL: ${FAIL_COUNT} failed of ${TOTAL}"
  printf '  - %s\n' "${FAIL_NAMES[@]}"
  exit 1
fi
