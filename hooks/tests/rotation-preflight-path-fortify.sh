#!/usr/bin/env bash
# rotation-preflight-path-fortify.sh
# NOTE: This tests the installed copy under ~/.claude/hooks/ and writes to the real ~/.claude/state/ and similar directories.
#
# Unit tests for the Homebrew PATH fortification block expected to be inserted
# right after `set -uo pipefail` in ~/.claude/hooks/rotation-preflight.sh.
#
# Background: GUI-launched Claude Code child processes inherit
# a slim PATH that does NOT include /opt/homebrew/bin, so jq cannot be resolved
# and rotation-preflight.sh silently fails-closed. The fortification block must
# append (not prepend) /opt/homebrew/bin and /usr/local/bin to PATH using the
# template documented in ~/.claude-knowledge/rules/homebrew-path-gui-subprocess.md.
#
# Test strategy:
#   - Each test runs in a subshell so the parent shell PATH is not mutated.
#   - We extract the fortification block from rotation-preflight.sh (the lines
#     between `set -uo pipefail` and `HOOK_HEALTH_LOG=`) and `source` it in a
#     subshell with a controlled PATH, then assert on the post-source PATH.
#   - Cases 5 and 6 invoke the real script for syntax and pass-through checks.
#
# Usage:
#   bash ~/.claude/hooks/tests/rotation-preflight-path-fortify.sh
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

readonly TARGET_SCRIPT="$HOME/.claude/hooks/rotation-preflight.sh"
readonly TMP_FORTIFY_BLOCK="${TMPDIR:-/tmp}/rotation-preflight-fortify-block.$$"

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
# Strategy: read lines after `set -uo pipefail` up to (but not including) the
# first line that starts with `HOOK_HEALTH_LOG=`. If the block is empty (i.e.
# fortification not yet inserted), the extracted file will lack the marker
# `/opt/homebrew/bin`, and the path-related cases will FAIL as designed for RED.
awk '
  /^set -uo pipefail$/ { in_block=1; next }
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

# ---- Case 6: pass-through — non-rotation Bash command exits 0 ---------------
case_6_pass_through_dummy_bash() {
  local name="case6_pass_through_dummy_bash_exit_0"
  local payload='{"tool_name":"Bash","tool_input":{"command":"echo hello"}}'
  local rc
  printf '%s' "$payload" | bash "$TARGET_SCRIPT" >/dev/null 2>&1
  rc=$?
  if [[ "$rc" == "0" ]]; then
    pass "$name"
  else
    fail "$name" "exit=$rc (expected 0)"
  fi
}

# ---- Helpers for observation/rotation tests --------------------------------
# Returns the path to a temp HOOK_HEALTH_LOG file for this test pid.
isolated_health_log() {
  local slot="${1:-default}"
  printf '%s/rotation-preflight-test-%s-%s.log' "${TMPDIR:-/tmp}" "$slot" "$$"
}

# Invoke the target script with controlled env and capture HOOK_HEALTH_LOG.
# Args:
#   $1 = starting PATH
#   $2 = HOOK_HEALTH_LOG path (absolute)
#   $3 = HOOK_HEALTH_LOG_MAX_LINES (optional; empty -> use script default)
#   $4 = payload JSON for stdin (optional; defaults to a non-rotation bash cmd)
invoke_target() {
  local starting_path="$1"
  local log_path="$2"
  local max_lines="${3:-}"
  local payload="${4:-'{"tool_name":"Bash","tool_input":{"command":"echo hello"}}'}"
  local args=(
    "HOME=$HOME"
    "PATH=$starting_path"
    "HOOK_HEALTH_LOG=$log_path"
  )
  if [[ -n "$max_lines" ]]; then
    args+=("HOOK_HEALTH_LOG_MAX_LINES=$max_lines")
  fi
  printf '%s' "$payload" | env -i "${args[@]}" bash "$TARGET_SCRIPT" >/dev/null 2>&1
  return $?
}

# ---- Case 7: slim PATH triggers path_fortified verdict in HOOK_HEALTH_LOG ---
case_7_slim_path_records_fortified() {
  local name="case7_slim_path_records_path_fortified"
  local log
  log=$(isolated_health_log "case7")
  rm -f "$log"
  # Slim PATH lacking /opt/homebrew/bin and /usr/local/bin -> fortify should
  # fire and produce a path_fortified verdict line.
  invoke_target "/usr/bin:/bin" "$log" "" '{"tool_name":"Bash","tool_input":{"command":"echo hi"}}'
  if [[ ! -f "$log" ]]; then
    fail "$name" "HOOK_HEALTH_LOG was not created at $log"
    return
  fi
  if grep -q '"verdict":"info"' "$log" && grep -q 'path_fortified' "$log"; then
    pass "$name"
  else
    fail "$name" "path_fortified verdict not found in $log; contents=$(tr '\n' '|' < "$log")"
  fi
  rm -f "$log"
}

# ---- Case 8: normal PATH (already has homebrew) -> no path_fortified verdict
case_8_normal_path_no_fortified_record() {
  local name="case8_normal_path_no_path_fortified_record"
  local log
  log=$(isolated_health_log "case8")
  rm -f "$log"
  # Normal PATH containing both homebrew dirs -> fortify must be a no-op and
  # MUST NOT emit a path_fortified verdict. We require the HOOK_HEALTH_LOG
  # override to be honoured: a non-rotation Bash command must produce a
  # "non-rotation-command" verdict line in the test log. This prevents a
  # false GREEN where the implementation ignores HOOK_HEALTH_LOG and writes
  # to the hard-coded default path.
  invoke_target "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin" "$log" "" '{"tool_name":"Bash","tool_input":{"command":"echo hi"}}'
  if [[ ! -f "$log" ]]; then
    fail "$name" "HOOK_HEALTH_LOG override not honoured: $log was not created"
    return
  fi
  if ! grep -q '"reason":"non-rotation-command"' "$log"; then
    fail "$name" "HOOK_HEALTH_LOG override not honoured or non-rotation verdict missing; contents=$(tr '\n' '|' < "$log")"
    rm -f "$log"
    return
  fi
  if grep -q 'path_fortified' "$log"; then
    fail "$name" "path_fortified verdict unexpectedly present in $log; contents=$(tr '\n' '|' < "$log")"
  else
    pass "$name"
  fi
  rm -f "$log"
}

# ---- Case 9: HOOK_HEALTH_LOG parent directory is auto-created --------------
case_9_health_log_dir_auto_created() {
  local name="case9_health_log_dir_auto_created"
  local base
  base="${TMPDIR:-/tmp}/rotation-preflight-test-case9-$$"
  local nested_dir="$base/nested/sub"
  local log="$nested_dir/rotation-preflight.log"
  rm -rf "$base"
  # Parent dir does not exist; the hook's health_log() must `mkdir -p` it.
  invoke_target "/usr/bin:/bin" "$log" "" '{"tool_name":"Bash","tool_input":{"command":"echo hi"}}'
  if [[ -d "$nested_dir" && -f "$log" ]]; then
    pass "$name"
  else
    fail "$name" "expected dir=$nested_dir and file=$log; dir_exists=$([[ -d "$nested_dir" ]] && echo y || echo n) file_exists=$([[ -f "$log" ]] && echo y || echo n)"
  fi
  rm -rf "$base"
}

# ---- Case 11: minimal rotation — MAX_LINES=10, 20 invocations, <=5 lines ----
case_11_min_rotate_keeps_half_or_less() {
  local name="case11_min_rotate_keeps_half_or_less"
  local log
  log=$(isolated_health_log "case11")
  rm -f "$log"
  local i
  for (( i = 0; i < 20; i++ )); do
    invoke_target "/usr/bin:/bin" "$log" "10" '{"tool_name":"Bash","tool_input":{"command":"echo hi"}}'
  done
  if [[ ! -f "$log" ]]; then
    fail "$name" "HOOK_HEALTH_LOG was not created"
    return
  fi
  local lines
  lines=$(wc -l < "$log" | tr -d ' ')
  # half of MAX_LINES=10 is 5. After 20 invocations with rotation each emitting
  # >=1 line, the file must be truncated to <=5 lines on its most recent rotate.
  if (( lines <= 5 )); then
    pass "$name"
  else
    fail "$name" "lines=$lines (expected <=5 after rotation with MAX=10)"
  fi
  rm -f "$log"
}

# ---- Case 12: concurrent health_log invocations preserve rotation invariant -
case_12_concurrent_health_log_integrity() {
  local name="case12_concurrent_health_log_integrity"
  local log
  log=$(isolated_health_log "case12")
  rm -f "$log"
  local pids=()
  local i
  # Fire 30 concurrent invocations with MAX=10. The mkdir-based lock in
  # health_log() must ensure: (a) the file exists, (b) the file is not left
  # absurdly larger than the threshold after the dust settles, and (c) no
  # stray .tmp/.lock artifacts remain.
  for (( i = 0; i < 30; i++ )); do
    invoke_target "/usr/bin:/bin" "$log" "10" '{"tool_name":"Bash","tool_input":{"command":"echo hi"}}' &
    pids+=($!)
  done
  for pid in "${pids[@]}"; do
    wait "$pid" 2>/dev/null || true
  done
  if [[ ! -f "$log" ]]; then
    fail "$name" "HOOK_HEALTH_LOG was not created after concurrent invocations"
    return
  fi
  local lines
  lines=$(wc -l < "$log" | tr -d ' ')
  # Allow some slack: with N=30 concurrent writers and MAX=10, the post-settle
  # line count should be roughly bounded above by MAX_LINES (10). Accept up to
  # MAX_LINES because race windows can leave append-then-not-yet-rotated state.
  if (( lines > 10 )); then
    fail "$name" "post-concurrent lines=$lines exceeds MAX_LINES=10 (rotation lost integrity)"
    rm -f "$log" "${log}.tmp"
    rmdir "${log}.lock" 2>/dev/null || true
    return
  fi
  if [[ -e "${log}.tmp" ]]; then
    fail "$name" "stray .tmp file left at ${log}.tmp"
    rm -f "$log" "${log}.tmp"
    rmdir "${log}.lock" 2>/dev/null || true
    return
  fi
  if [[ -e "${log}.lock" ]]; then
    fail "$name" "stray .lock dir left at ${log}.lock"
    rm -f "$log"
    rmdir "${log}.lock" 2>/dev/null || true
    return
  fi
  pass "$name"
  rm -f "$log"
}

# ---- Run all cases ----------------------------------------------------------
case_1_appends_homebrew
case_2_idempotent_no_duplicate
case_3_empty_path_no_leading_colon
case_4_append_preserves_user_priority
case_5_syntax_check
case_6_pass_through_dummy_bash
case_7_slim_path_records_fortified
case_8_normal_path_no_fortified_record
case_9_health_log_dir_auto_created
case_11_min_rotate_keeps_half_or_less
case_12_concurrent_health_log_integrity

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
