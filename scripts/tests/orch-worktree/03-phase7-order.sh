#!/usr/bin/env bash
# 03-phase7-order.sh
# Scenario 3 (pseudo-harness scenario 3): Phase 7 cleanup ordering constraints.
#   - With `feature` checked out in a linked worktree:
#       `git branch -d feature` -> exit != 0 (used by worktree).
#   - Correct order: `git worktree remove` -> `git branch -d` -> success.
#   - dirty worktree (generated artifact) -> `git worktree remove` (non --force)
#       fails; after deleting the artifact OR using --force -> succeeds.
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

SCENARIO="03 phase7-order"
FAILED=0
pass() { printf '  [PASS] %s\n' "$1"; }
fail() { printf '  [FAIL] %s\n' "$1"; FAILED=1; }

SCRATCH="$(mktemp -d "${TMPDIR:-/tmp}/orch-wt-03.XXXXXX")"
cleanup() { rm -rf "$SCRATCH" 2>/dev/null || true; }
trap cleanup EXIT

printf '=== Scenario %s ===\n' "$SCENARIO"

REPO="$SCRATCH/repo"
mkdir -p "$REPO"
git init -q -b main "$REPO"
git -C "$REPO" config user.email "harness@example.invalid"
git -C "$REPO" config user.name "orch harness"
printf 'base\n' > "$REPO/file.txt"
git -C "$REPO" add file.txt
git -C "$REPO" commit -q -m "base commit"

# feature == main (same commit) so `git branch -d` won't complain about "not merged";
# the SOLE blocker we test is "branch used by worktree".
WT="$SCRATCH/wt"
git -C "$REPO" worktree add -q -b feature "$WT" main

# --- Assert: branch -d while checked out in a worktree is rejected ---
# Expected: exit != 0 (git returns 1: "Cannot delete branch ... used by worktree").
git -C "$REPO" branch -d feature >/dev/null 2>&1
rc=$?
if [ "$rc" -ne 0 ]; then
  pass "git branch -d feature rejected while used by worktree (exit=$rc, != 0)"
else
  fail "git branch -d feature unexpectedly succeeded while checked out (exit=0)"
fi

# --- dirty worktree blocks non --force removal ---
touch "$WT/generated.artifact"   # untracked build-output style artifact
git -C "$REPO" worktree remove "$WT" >/dev/null 2>&1
rc=$?
if [ "$rc" -ne 0 ]; then
  pass "git worktree remove (non --force) rejected on dirty worktree (exit=$rc, != 0)"
else
  fail "git worktree remove removed a dirty worktree without --force (exit=0)"
fi

# --- After removing the artifact, non --force removal succeeds ---
rm -f "$WT/generated.artifact"
git -C "$REPO" worktree remove "$WT" >/dev/null 2>&1
rc=$?
if [ "$rc" -eq 0 ]; then
  pass "git worktree remove succeeds after artifact deleted (exit=0)"
else
  fail "git worktree remove failed on clean worktree (exit=$rc)"
fi

# --- Correct order completes: now branch -d succeeds (feature == main => merged) ---
git -C "$REPO" branch -d feature >/dev/null 2>&1
rc=$?
if [ "$rc" -eq 0 ]; then
  pass "git branch -d feature succeeds after worktree removed (exit=0)"
else
  fail "git branch -d feature failed after worktree removed (exit=$rc)"
fi

# --- variant: --force removes a dirty worktree directly ---
WT2="$SCRATCH/wt2"
git -C "$REPO" worktree add -q -b feature2 "$WT2" main
touch "$WT2/generated.artifact"
git -C "$REPO" worktree remove --force "$WT2" >/dev/null 2>&1
rc=$?
if [ "$rc" -eq 0 ]; then
  pass "git worktree remove --force removes a dirty worktree (exit=0)"
else
  fail "git worktree remove --force failed on dirty worktree (exit=$rc)"
fi

if [ "$FAILED" -eq 0 ]; then
  printf 'RESULT: PASS (%s)\n' "$SCENARIO"
  exit 0
else
  printf 'RESULT: FAIL (%s)\n' "$SCENARIO"
  exit 1
fi
