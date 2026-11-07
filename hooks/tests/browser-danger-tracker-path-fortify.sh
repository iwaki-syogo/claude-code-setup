#!/usr/bin/env bash
# browser-danger-tracker-path-fortify.sh
# NOTE: This tests the installed copy under ~/.claude/hooks/ and writes to the real ~/.claude/state/ and similar directories.
#
# Unit tests for the Homebrew PATH fortification block + HOOK_HEALTH_LOG
# observability + minimal log rotation expected to be inserted right after
# `set -euo pipefail` in ~/.claude/hooks/browser-danger-tracker.sh.
#
# Background: GUI-launched Claude Code child processes inherit
# a slim PATH that does NOT include /opt/homebrew/bin, so jq cannot be resolved
# and browser-danger-tracker.sh silently fails-closed. The fortification block
# must append (not prepend) /opt/homebrew/bin and /usr/local/bin to PATH using
# the template documented in ~/.claude-knowledge/rules/homebrew-path-gui-subprocess.md.
#
# Test strategy:
#   - Each test runs in a subshell so the parent shell PATH is not mutated.
#   - We extract the fortification block from browser-danger-tracker.sh (the
#     lines between `set -euo pipefail` and `HOOK_HEALTH_LOG=`) and `source` it
#     in a subshell with a controlled PATH, then assert on the post-source PATH.
#   - Cases 5 and 6 invoke the real script for syntax and pass-through checks.
#   - Cases 7-9 inspect HOOK_HEALTH_LOG for the path_fortified verdict.
#   - Case 10 (Critical for set -e hooks) verifies that the script exits 0 even
#     when PATH is empty and PATH_FORTIFIED is set under set -euo pipefail.
#   - Case 11 verifies the minimal log-rotation (HOOK_HEALTH_LOG_MAX_LINES).
#   - Case 12 verifies the rotation race-safety via concurrent invocations.
#
# Usage:
#   bash ~/.claude/hooks/tests/browser-danger-tracker-path-fortify.sh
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

readonly TARGET_SCRIPT="$HOME/.claude/hooks/browser-danger-tracker.sh"
readonly TMP_FORTIFY_BLOCK="${TMPDIR:-/tmp}/browser-danger-tracker-fortify-block.$$"
readonly HEALTH_LOG="$HOME/.claude/state/hook-health/browser-danger-tracker.log"

PASS_COUNT=0
FAIL_COUNT=0
FAIL_NAMES=()

cleanup() {
  rm -f "$TMP_FORTIFY_BLOCK"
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
  # Count occurrences of /opt/homebrew/bin as a colon-delimited token.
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
  # The user dir must appear BEFORE /opt/homebrew/bin in PATH.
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

# ---- Case 6: pass-through — PostToolUse input with no danger pattern --------
case_6_pass_through_no_danger() {
  local name="case6_pass_through_no_danger_exit_0"
  local payload='{"tool_name":"mcp__browser__read_page","tool_input":{},"tool_output":"hello"}'
  local rc
  printf '%s' "$payload" | bash "$TARGET_SCRIPT" >/dev/null 2>&1
  rc=$?
  if [[ "$rc" == "0" ]]; then
    pass "$name"
  else
    fail "$name" "exit=$rc (expected 0)"
  fi
}

# ---- Case 7: slim PATH triggers `path_fortified` verdict in health log ------
case_7_path_fortified_recorded_on_slim_path() {
  local name="case7_path_fortified_recorded_on_slim_path"
  local tmp_home
  tmp_home=$(mktemp -d "${TMPDIR:-/tmp}/bdt-fortify-h7.XXXXXX") || {
    fail "$name" "mktemp -d failed"
    return
  }
  local log="$tmp_home/.claude/state/hook-health/browser-danger-tracker.log"
  local payload='{"tool_name":"mcp__browser__read_page","tool_input":{},"tool_output":"hello"}'
  # Slim PATH (no /opt/homebrew/bin) — fortification should fire and record.
  env -i HOME="$tmp_home" PATH="/usr/bin:/bin" bash "$TARGET_SCRIPT" <<<"$payload" >/dev/null 2>&1 || true
  if [[ -f "$log" ]] && grep -q '"verdict":"info"' "$log" && grep -q '"reason":"path_fortified"' "$log"; then
    pass "$name"
  else
    local snippet="(missing)"
    [[ -f "$log" ]] && snippet=$(tr '\n' '|' < "$log" | head -c 200)
    fail "$name" "log content='$snippet'"
  fi
  rm -rf "$tmp_home"
}

# ---- Case 8: normal PATH (with /opt/homebrew/bin) → no path_fortified -------
case_8_no_record_when_already_fortified() {
  local name="case8_no_record_when_already_fortified"
  local tmp_home
  tmp_home=$(mktemp -d "${TMPDIR:-/tmp}/bdt-fortify-h8.XXXXXX") || {
    fail "$name" "mktemp -d failed"
    return
  }
  local log="$tmp_home/.claude/state/hook-health/browser-danger-tracker.log"
  local payload='{"tool_name":"mcp__browser__read_page","tool_input":{},"tool_output":"hello"}'
  env -i HOME="$tmp_home" PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin" \
    bash "$TARGET_SCRIPT" <<<"$payload" >/dev/null 2>&1 || true
  if [[ -f "$log" ]] && grep -q '"reason":"path_fortified"' "$log"; then
    fail "$name" "path_fortified unexpectedly recorded"
    rm -rf "$tmp_home"
    return
  fi
  pass "$name"
  rm -rf "$tmp_home"
}

# ---- Case 9: HOOK_HEALTH_LOG directory is created automatically -------------
case_9_health_log_dir_autocreated() {
  local name="case9_health_log_dir_autocreated"
  local tmp_home
  tmp_home=$(mktemp -d "${TMPDIR:-/tmp}/bdt-fortify-h9.XXXXXX") || {
    fail "$name" "mktemp -d failed"
    return
  }
  local dir="$tmp_home/.claude/state/hook-health"
  local payload='{"tool_name":"mcp__browser__read_page","tool_input":{},"tool_output":"hello"}'
  # Confirm directory does not exist yet.
  if [[ -d "$dir" ]]; then
    fail "$name" "dir pre-existed in tmp_home"
    rm -rf "$tmp_home"
    return
  fi
  env -i HOME="$tmp_home" PATH="/usr/bin:/bin" bash "$TARGET_SCRIPT" <<<"$payload" >/dev/null 2>&1 || true
  if [[ -d "$dir" ]]; then
    pass "$name"
  else
    fail "$name" "directory was not created: $dir"
  fi
  rm -rf "$tmp_home"
}

# ---- Case 10: set -e compatibility — slim PATH (no homebrew) + PostToolUse → rc=0
# Critical because browser-danger-tracker.sh uses `set -euo pipefail`. The
# `[[ "$PATH_FORTIFIED" == "1" ]]; health_log ... || true` pattern must NOT
# trigger ERR / EXIT on the fortification observability call.
# NOTE: PATH="" cannot be used because macOS BSD env(1) fails to resolve bash
# itself (exit 127 before the hook even starts). Use slim PATH instead so bash
# and jq are resolvable, while still triggering the fortification block.
case_10_set_e_compat_empty_path() {
  local name="case10_set_e_compat_empty_path_exits_0"
  local tmp_home
  tmp_home=$(mktemp -d "${TMPDIR:-/tmp}/bdt-fortify-h10.XXXXXX") || {
    fail "$name" "mktemp -d failed"
    return
  }
  local payload='{"tool_name":"mcp__browser__read_page","tool_input":{}}'
  local rc
  env -i HOME="$tmp_home" PATH="/usr/bin:/bin" bash "$TARGET_SCRIPT" <<<"$payload" >/dev/null 2>&1
  rc=$?
  if [[ "$rc" == "0" ]]; then
    pass "$name"
  else
    fail "$name" "exit=$rc (expected 0 under set -euo pipefail with slim PATH)"
  fi
  rm -rf "$tmp_home"
}

# ---- Case 11: minimal log rotation truncates log at HOOK_HEALTH_LOG_MAX_LINES
# Set HOOK_HEALTH_LOG_MAX_LINES=10 and invoke the hook 20 times. After the runs,
# the log line count must be <= 10 (the rotate step trims to half — i.e. 5).
case_11_minimal_log_rotation() {
  local name="case11_minimal_log_rotation_truncates_to_half"
  local tmp_home
  tmp_home=$(mktemp -d "${TMPDIR:-/tmp}/bdt-fortify-h11.XXXXXX") || {
    fail "$name" "mktemp -d failed"
    return
  }
  local log="$tmp_home/.claude/state/hook-health/browser-danger-tracker.log"
  local payload='{"tool_name":"mcp__browser__read_page","tool_input":{},"tool_output":"hello"}'
  local i
  for i in $(seq 1 20); do
    env -i HOME="$tmp_home" PATH="/usr/bin:/bin" \
      HOOK_HEALTH_LOG_MAX_LINES=10 \
      bash "$TARGET_SCRIPT" <<<"$payload" >/dev/null 2>&1 || true
  done
  if [[ ! -f "$log" ]]; then
    fail "$name" "log file was not created"
    rm -rf "$tmp_home"
    return
  fi
  local lines
  lines=$(wc -l < "$log" | tr -d ' ')
  # Expect <= 10 (post-rotation kept half == 5, plus any append before next rotate).
  if (( lines <= 10 )); then
    pass "$name"
  else
    fail "$name" "log lines=$lines (expected <=10 after rotation)"
  fi
  rm -rf "$tmp_home"
}

# ---- Case 12: concurrent invocations keep log consistent (rotation race) ----
# Spawn 50 concurrent invocations with HOOK_HEALTH_LOG_MAX_LINES=10. After all
# children finish, the log must exist, have line count <= 10, and every line
# must be a complete JSON object (verifiable via jq, no partial writes).
case_12_concurrent_health_log_rotation_safe() {
  local name="case12_concurrent_health_log_rotation_safe"
  local tmp_home
  tmp_home=$(mktemp -d "${TMPDIR:-/tmp}/bdt-fortify-h12.XXXXXX") || {
    fail "$name" "mktemp -d failed"
    return
  }
  local log="$tmp_home/.claude/state/hook-health/browser-danger-tracker.log"
  local payload='{"tool_name":"mcp__browser__read_page","tool_input":{},"tool_output":"hello"}'
  local i
  for i in $(seq 1 50); do
    env -i HOME="$tmp_home" PATH="/usr/bin:/bin" \
      HOOK_HEALTH_LOG_MAX_LINES=10 \
      bash "$TARGET_SCRIPT" <<<"$payload" >/dev/null 2>&1 &
  done
  wait
  if [[ ! -f "$log" ]]; then
    fail "$name" "log file was not created"
    rm -rf "$tmp_home"
    return
  fi
  local lines
  lines=$(wc -l < "$log" | tr -d ' ')
  if (( lines > 10 )); then
    fail "$name" "post-concurrent lines=$lines (expected <=10)"
    rm -rf "$tmp_home"
    return
  fi
  # Each line must parse as a JSON object via jq (no partial writes).
  if ! jq -e . "$log" >/dev/null 2>&1; then
    fail "$name" "log contains malformed JSON line(s) after concurrent rotate"
    rm -rf "$tmp_home"
    return
  fi
  pass "$name"
  rm -rf "$tmp_home"
}

# ---- Run all cases ----------------------------------------------------------
case_1_appends_homebrew
case_2_idempotent_no_duplicate
case_3_empty_path_no_leading_colon
case_4_append_preserves_user_priority
case_5_syntax_check
case_6_pass_through_no_danger
case_7_path_fortified_recorded_on_slim_path
case_8_no_record_when_already_fortified
case_9_health_log_dir_autocreated
case_10_set_e_compat_empty_path
case_11_minimal_log_rotation
case_12_concurrent_health_log_rotation_safe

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
