#!/usr/bin/env bash
# secret-guard-path-fortify.sh
# NOTE: This tests the installed copy under ~/.claude/hooks/ and writes to the real ~/.claude/state/ and similar directories.
#
# Unit tests for the Homebrew PATH fortification block + HOOK_HEALTH_LOG
# observability + minimal rotation expected to be inserted right after
# `set -uo pipefail` in ~/.claude/hooks/secret-guard.sh.
#
# Background: GUI-launched Claude Code child processes inherit
# a slim PATH that does NOT include /opt/homebrew/bin, so `jq` cannot be
# resolved and secret-guard.sh silently fails-open. The fortification block
# must append (not prepend) /opt/homebrew/bin and /usr/local/bin to PATH using
# the template documented in ~/.claude-knowledge/rules/homebrew-path-gui-subprocess.md,
# and emit a `path_fortified` health_log verdict so we can detect the slim PATH
# case in production.
#
# Test strategy:
#   - Each test runs in a subshell so the parent shell PATH is not mutated.
#   - We extract the fortification block from secret-guard.sh (the lines
#     between `set -uo pipefail` and `INPUT=$(cat)`) and `source` it in a
#     subshell with a controlled PATH, then assert on the post-source PATH or
#     the resulting HOOK_HEALTH_LOG contents.
#   - secret-guard.sh runs under `set -uo pipefail` (NO `-e`), so case 10
#     (set -e compatibility) is NOT required for this hook.
#
# Usage:
#   bash ~/.claude/hooks/tests/secret-guard-path-fortify.sh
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

readonly TARGET_SCRIPT="$HOME/.claude/hooks/secret-guard.sh"
readonly TMP_FORTIFY_BLOCK="${TMPDIR:-/tmp}/secret-guard-fortify-block.$$"
readonly TMP_HEALTH_DIR="${TMPDIR:-/tmp}/secret-guard-health.$$"

PASS_COUNT=0
FAIL_COUNT=0
FAIL_NAMES=()

cleanup() {
  rm -f "$TMP_FORTIFY_BLOCK"
  rm -rf "$TMP_HEALTH_DIR"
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
# first line that starts with `INPUT=$(cat)`. If the block is empty (i.e.
# fortification not yet inserted), the extracted file will lack the marker
# `/opt/homebrew/bin`, and the path-related cases will FAIL as designed for RED.
awk '
  /^set -uo pipefail$/ { in_block=1; next }
  in_block && /^INPUT=\$\(cat\)/ { in_block=0 }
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

# ---- Case 6: pass-through — Bash with a harmless command exits 0 ------------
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

# ---- Case 7: slim PATH triggers `path_fortified` health_log record ----------
case_7_slim_path_records_fortified() {
  local name="case7_slim_path_records_path_fortified"
  local sandbox="$TMP_HEALTH_DIR/case7"
  rm -rf "$sandbox"
  mkdir -p "$sandbox"
  local log_path="$sandbox/.claude/state/hook-health/secret-guard.log"
  local payload='{"tool_name":"Read","tool_input":{"file_path":"/tmp/dummy-not-secret"}}'
  # Run the real hook with a slim PATH so fortification fires. Override HOME so
  # the resulting log lands in our sandbox.
  env -i HOME="$sandbox" PATH=/usr/bin:/bin bash "$TARGET_SCRIPT" <<<"$payload" >/dev/null 2>&1
  if [[ ! -f "$log_path" ]]; then
    fail "$name" "log not created at $log_path"
    return
  fi
  if grep -q 'path_fortified' "$log_path"; then
    pass "$name"
  else
    fail "$name" "log present but no path_fortified verdict: $(tr -d '\n' < "$log_path" | head -c 200)"
  fi
}

# ---- Case 8: normal PATH (already has homebrew) does NOT record fortified ---
case_8_normal_path_no_fortified_record() {
  local name="case8_normal_path_no_path_fortified"
  local sandbox="$TMP_HEALTH_DIR/case8"
  rm -rf "$sandbox"
  mkdir -p "$sandbox"
  local log_path="$sandbox/.claude/state/hook-health/secret-guard.log"
  local payload='{"tool_name":"Read","tool_input":{"file_path":"/tmp/dummy-not-secret"}}'
  # Provide a PATH that already contains both homebrew dirs.
  env -i HOME="$sandbox" PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin" \
    bash "$TARGET_SCRIPT" <<<"$payload" >/dev/null 2>&1
  if [[ -f "$log_path" ]] && grep -q 'path_fortified' "$log_path"; then
    fail "$name" "path_fortified verdict recorded despite full PATH: $(tr -d '\n' < "$log_path" | head -c 200)"
    return
  fi
  pass "$name"
}

# ---- Case 9: HOOK_HEALTH_LOG directory is auto-created ----------------------
case_9_health_log_dir_auto_created() {
  local name="case9_health_log_dir_auto_created"
  local sandbox="$TMP_HEALTH_DIR/case9"
  rm -rf "$sandbox"
  # Intentionally do NOT pre-create $sandbox/.claude/state/hook-health.
  mkdir -p "$sandbox"
  local log_dir="$sandbox/.claude/state/hook-health"
  local payload='{"tool_name":"Read","tool_input":{"file_path":"/tmp/dummy-not-secret"}}'
  env -i HOME="$sandbox" PATH=/usr/bin:/bin bash "$TARGET_SCRIPT" <<<"$payload" >/dev/null 2>&1
  if [[ -d "$log_dir" ]]; then
    pass "$name"
  else
    fail "$name" "directory not auto-created: $log_dir"
  fi
}

# ---- Case 11: minimal rotation — repeated health_log calls truncate log -----
# Strategy: source the entire target script up to (but not including) `INPUT=$(cat)`
# so we get the `health_log` function definition without the body executing.
# Then call health_log 20 times with HOOK_HEALTH_LOG_MAX_LINES=10 and assert
# the resulting file has <= 5 lines (half of MAX_LINES after rotation).
case_11_minimal_rotation_truncates() {
  local name="case11_minimal_rotation_truncates_to_half"
  local sandbox="$TMP_HEALTH_DIR/case11"
  rm -rf "$sandbox"
  mkdir -p "$sandbox/.claude/state/hook-health"
  local log_path="$sandbox/.claude/state/hook-health/secret-guard.log"

  # Extract the prelude (everything up to but not including `INPUT=$(cat)`).
  local prelude="$TMP_HEALTH_DIR/prelude-case11.sh"
  awk '
    /^INPUT=\$\(cat\)/ { exit }
    { print }
  ' "$TARGET_SCRIPT" > "$prelude"

  (
    HOME="$sandbox"
    HOOK_HEALTH_LOG_MAX_LINES=10
    export HOME HOOK_HEALTH_LOG_MAX_LINES
    # shellcheck disable=SC1090
    source "$prelude"
    # If health_log was not defined by the prelude, exit so the test FAILs.
    if ! declare -F health_log >/dev/null 2>&1; then
      exit 99
    fi
    for i in $(seq 1 20); do
      health_log "info" "rotation-test-$i"
    done
  )
  local rc=$?
  if [[ "$rc" == "99" ]]; then
    fail "$name" "health_log function not defined in prelude (RED expected)"
    return
  fi
  if [[ ! -f "$log_path" ]]; then
    fail "$name" "log file not created at $log_path"
    return
  fi
  local lines
  lines=$(wc -l < "$log_path" | tr -d ' ')
  # MAX_LINES=10 → half=5. After 20 appends, the most recent rotation should
  # leave at most 5 lines (i.e., half).
  if (( lines <= 5 )); then
    pass "$name"
  else
    fail "$name" "expected <= 5 lines after rotation, got $lines"
  fi
}

# ---- Case 12: rotation integrity under concurrent health_log calls ----------
# Codex Phase 2.5 [High] mitigation. 50 concurrent background health_log calls
# must result in exactly 50 total append records AND, after rotation, the file
# size must remain at or below the MAX_LINES threshold.
case_12_concurrent_rotation_integrity() {
  local name="case12_concurrent_rotation_integrity"
  local sandbox="$TMP_HEALTH_DIR/case12"
  rm -rf "$sandbox"
  mkdir -p "$sandbox/.claude/state/hook-health"
  local log_path="$sandbox/.claude/state/hook-health/secret-guard.log"

  local prelude="$TMP_HEALTH_DIR/prelude-case12.sh"
  awk '
    /^INPUT=\$\(cat\)/ { exit }
    { print }
  ' "$TARGET_SCRIPT" > "$prelude"

  (
    HOME="$sandbox"
    HOOK_HEALTH_LOG_MAX_LINES=200
    export HOME HOOK_HEALTH_LOG_MAX_LINES
    # shellcheck disable=SC1090
    source "$prelude"
    if ! declare -F health_log >/dev/null 2>&1; then
      exit 99
    fi
    # Spawn 50 concurrent appends. Each writes one JSON record. Total writes
    # should be 50 (atomic POSIX append). MAX_LINES is comfortably above 50 so
    # no rotation should drop records here — we verify the append count
    # itself is correct under concurrency.
    for i in $(seq 1 50); do
      health_log "info" "concurrent-$i" &
    done
    wait
  )
  local rc=$?
  if [[ "$rc" == "99" ]]; then
    fail "$name" "health_log function not defined in prelude (RED expected)"
    return
  fi
  if [[ ! -f "$log_path" ]]; then
    fail "$name" "log file not created at $log_path"
    return
  fi
  local count
  count=$(wc -l < "$log_path" | tr -d ' ')
  if [[ "$count" != "50" ]]; then
    fail "$name" "expected 50 concurrent append records, got $count"
    return
  fi

  # Second sub-test: with a tight MAX_LINES, concurrent rotation must not
  # leave the file larger than MAX_LINES (allowing a small grace because
  # rotation is best-effort under the mkdir lock — we allow up to MAX_LINES
  # lines, not exceeding it).
  local sandbox2="$TMP_HEALTH_DIR/case12b"
  rm -rf "$sandbox2"
  mkdir -p "$sandbox2/.claude/state/hook-health"
  local log_path2="$sandbox2/.claude/state/hook-health/secret-guard.log"
  (
    HOME="$sandbox2"
    HOOK_HEALTH_LOG_MAX_LINES=10
    export HOME HOOK_HEALTH_LOG_MAX_LINES
    # shellcheck disable=SC1090
    source "$prelude"
    for i in $(seq 1 50); do
      health_log "info" "concurrent-rot-$i" &
    done
    wait
  )
  if [[ ! -f "$log_path2" ]]; then
    fail "$name" "log file not created at $log_path2 in tight-rotation sub-test"
    return
  fi
  local rotated_lines
  rotated_lines=$(wc -l < "$log_path2" | tr -d ' ')
  # After concurrent rotation with MAX_LINES=10, the file must not exceed
  # MAX_LINES (allowing for the half-rotation policy). We assert <= 10.
  if (( rotated_lines <= 10 )); then
    pass "$name"
  else
    fail "$name" "post-concurrent rotation file has $rotated_lines lines (> MAX_LINES=10)"
  fi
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
case_11_minimal_rotation_truncates
case_12_concurrent_rotation_integrity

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
