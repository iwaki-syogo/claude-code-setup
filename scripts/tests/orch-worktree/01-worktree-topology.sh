#!/usr/bin/env bash
# 01-worktree-topology.sh
# Scenario 1 (pseudo-harness scenario 1): worktree topology invariants.
#   - Two `git worktree add` in a throwaway scratch repo.
#   - Assert `git worktree list --porcelain` returns the SAME global list from
#     both the main worktree cwd and a linked worktree cwd.
#   - Assert double-checkout of an already-checked-out branch is rejected (exit != 0).
# Self-contained: builds its own scratch git repo under mktemp -d and cleans up.
# Touches NEITHER ~/.claude git repo NOR any real project.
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

SCENARIO="01 worktree-topology"
FAILED=0
pass() { printf '  [PASS] %s\n' "$1"; }
fail() { printf '  [FAIL] %s\n' "$1"; FAILED=1; }

SCRATCH="$(mktemp -d "${TMPDIR:-/tmp}/orch-wt-01.XXXXXX")"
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

WT1="$SCRATCH/wt1"
WT2="$SCRATCH/wt2"
git -C "$REPO" worktree add -q -b topo-a "$WT1" main
git -C "$REPO" worktree add -q -b topo-b "$WT2" main

# --- Assert: worktree list is the same global set from any worktree cwd ---
# Expected: sorted porcelain output from main cwd == from linked worktree cwd.
list_main="$(git -C "$REPO" worktree list --porcelain | sort)"
list_linked="$(git -C "$WT1" worktree list --porcelain | sort)"
if [ "$list_main" = "$list_linked" ]; then
  pass "worktree list --porcelain identical from main and linked worktree cwd"
else
  fail "worktree list differs between cwds"
  printf '    --- from main ---\n%s\n    --- from linked ---\n%s\n' "$list_main" "$list_linked"
fi

# Sanity: the global list actually contains all three worktrees.
n_wt="$(git -C "$REPO" worktree list --porcelain | grep -c '^worktree ')"
if [ "$n_wt" -eq 3 ]; then
  pass "global list contains all 3 worktrees (main + 2 linked)"
else
  fail "expected 3 worktrees, got $n_wt"
fi

# --- Assert: double-checkout of an already-checked-out branch is rejected ---
# 'main' is checked out in the main worktree; adding another worktree on 'main'
# must fail. Expected: exit != 0.
DUP="$SCRATCH/dup"
git -C "$REPO" worktree add -q "$DUP" main >/dev/null 2>&1
rc=$?
if [ "$rc" -ne 0 ]; then
  pass "double-checkout of 'main' rejected (exit=$rc, != 0)"
else
  fail "double-checkout of 'main' unexpectedly succeeded (exit=0)"
fi

if [ "$FAILED" -eq 0 ]; then
  printf 'RESULT: PASS (%s)\n' "$SCENARIO"
  exit 0
else
  printf 'RESULT: FAIL (%s)\n' "$SCENARIO"
  exit 1
fi
