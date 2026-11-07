#!/usr/bin/env bash
# 06-false-nofindings.sh
# Scenario 6 (pseudo-harness scenario 6): false NO_FINDINGS reproduction.
#   The silent bug this whole task fixes: once the orchestrator's cwd is pinned to
#   main (HEAD=base) and the feature lives in a linked W_orch, `git diff base...HEAD`
#   collapses to empty -> the reviewer/verifier reports NO_FINDINGS on real changes.
#   The fix uses `git diff base...${WORKING_BRANCH:-HEAD}`; if WORKING_BRANCH is
#   not actually injected it degrades to HEAD -> false NO_FINDINGS. This test WALKS
#   into that bug on purpose and pins the correct/incorrect diffs.
# Self-contained: scratch git repo only. ~/.claude and real projects untouched.
set -uo pipefail

# --- Homebrew PATH 補強 (GUI 起動 Claude Code 子プロセス対策。~/.claude-knowledge/rules/homebrew-path-gui-subprocess.md) ---
case ":${PATH:-}:" in
  *:/opt/homebrew/bin:*) ;;
  *) PATH="${PATH:+${PATH}:}/opt/homebrew/bin" ;;
esac
case ":${PATH:-}:" in
  *:/usr/local/bin:*) ;;
  *) PATH="${PATH:+${PATH}:}/usr/local/bin" ;;
esac
export PATH

SCENARIO="06 false-nofindings"
FAILED=0
pass() { printf '  [PASS] %s\n' "$1"; }
fail() { printf '  [FAIL] %s\n' "$1"; FAILED=1; }

SCRATCH="$(mktemp -d "${TMPDIR:-/tmp}/orch-wt-06.XXXXXX")"
cleanup() { rm -rf "$SCRATCH" 2>/dev/null || true; }
trap cleanup EXIT

printf '=== Scenario %s ===\n' "$SCENARIO"

REPO="$SCRATCH/repo"           # main working tree; cwd stays here (orchestrator = main)
mkdir -p "$REPO"
git init -q -b main "$REPO"
git -C "$REPO" config user.email "harness@example.invalid"
git -C "$REPO" config user.name "orch harness"
printf 'base\n' > "$REPO/file.txt"
git -C "$REPO" add file.txt
git -C "$REPO" commit -q -m "base commit"

BASE="main"                    # base branch (checked out in main worktree)

# W_orch: linked worktree on `feature`, with 1 real commit (the change under review).
W_ORCH="$SCRATCH/w_orch"
git -C "$REPO" worktree add -q -b feature "$W_ORCH" main
printf 'changed by feature\n' >> "$W_ORCH/file.txt"
printf 'new feature file\n' > "$W_ORCH/feature.txt"
git -C "$W_ORCH" add -A
git -C "$W_ORCH" commit -q -m "feature change"

# Sanity: cwd repo (main) HEAD is still base; the change lives only in W_orch.
head_ref="$(git -C "$REPO" rev-parse --abbrev-ref HEAD)"
if [ "$head_ref" = "$BASE" ]; then
  pass "main worktree HEAD is still base ('$head_ref') — change isolated in W_orch"
else
  fail "main worktree HEAD unexpectedly '$head_ref' (expected '$BASE')"
fi

# --- CORRECT ref (WORKING_BRANCH=feature): git diff base...feature is NON-empty ---
WORKING_BRANCH="feature"
diff_correct="$(git -C "$REPO" diff "${BASE}...${WORKING_BRANCH:-HEAD}")"
if [ -n "$diff_correct" ]; then
  pass "git diff ${BASE}...\${WORKING_BRANCH:-HEAD} (=feature) is NON-empty (real change seen)"
else
  fail "git diff ${BASE}...feature was empty — change should be visible"
fi

# --- BUGGY degrade (WORKING_BRANCH empty -> HEAD): git diff base...HEAD is EMPTY ---
# This is the false NO_FINDINGS: HEAD=base on the main worktree => no diff at all.
WORKING_BRANCH=""
diff_degraded="$(git -C "$REPO" diff "${BASE}...${WORKING_BRANCH:-HEAD}")"
if [ -z "$diff_degraded" ]; then
  pass "git diff ${BASE}...\${WORKING_BRANCH:-HEAD} (empty->HEAD=base) is EMPTY (false NO_FINDINGS reproduced)"
else
  fail "git diff ${BASE}...HEAD was non-empty — degrade case not reproduced"
fi

# --- The two diffs must differ: proves the injection is load-bearing ---
if [ "$diff_correct" != "$diff_degraded" ]; then
  pass "correct(ref) vs degraded(HEAD) diffs differ => WORKING_BRANCH injection is load-bearing"
else
  fail "correct and degraded diffs identical — bug not demonstrated"
fi

if [ "$FAILED" -eq 0 ]; then
  printf 'RESULT: PASS (%s)\n' "$SCENARIO"
  exit 0
else
  printf 'RESULT: FAIL (%s)\n' "$SCENARIO"
  exit 1
fi
