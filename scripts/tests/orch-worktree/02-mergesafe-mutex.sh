#!/usr/bin/env bash
# 02-mergesafe-mutex.sh
# Scenario 2 (pseudo-harness scenario 2): merge-safe per-repo mutex 同値.
#   - Show `git rev-parse --show-toplevel` differs between the main worktree and a
#     linked worktree (=> "REPO=main 固定なら REPO_HASH 不変" の根拠).
#   - Invoke the REAL ~/.claude/scripts/orchestrate-merge-safe.sh
#     TWICE concurrently in the background with REPO=main toplevel, each merging a
#     different feature branch (1 commit each) into base.
#   - Assert the mkdir mutex serialized them and BOTH feature commits landed on base
#     with no drops, and both STATUS lines are OK.
# Self-contained: scratch git repo only. The real script's lock lives under
#   $HOME/.claude/state/orchestrate-merge-<REPO_HASH>.lock.d — keyed on the SCRATCH
#   repo toplevel, so it never collides with a real orchestration; we also sweep it
#   in cleanup. The ~/.claude git repo and real projects are never touched.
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

SCENARIO="02 mergesafe-mutex"
FAILED=0
pass() { printf '  [PASS] %s\n' "$1"; }
fail() { printf '  [FAIL] %s\n' "$1"; FAILED=1; }

MERGE_SAFE="$HOME/.claude/scripts/orchestrate-merge-safe.sh"

SCRATCH="$(mktemp -d "${TMPDIR:-/tmp}/orch-wt-02.XXXXXX")"
LOCK_HASH=""
cleanup() {
  # Sweep the transient per-repo lock dir the real script may leave on crash.
  if [ -n "$LOCK_HASH" ]; then
    rm -rf "$HOME/.claude/state/orchestrate-merge-$LOCK_HASH.lock.d" 2>/dev/null || true
  fi
  rm -rf "$SCRATCH" 2>/dev/null || true
}
trap cleanup EXIT

printf '=== Scenario %s ===\n' "$SCENARIO"

if [ ! -x "$MERGE_SAFE" ] && [ ! -f "$MERGE_SAFE" ]; then
  fail "real merge-safe script not found at $MERGE_SAFE"
  printf 'RESULT: FAIL (%s)\n' "$SCENARIO"
  exit 1
fi

REPO="$SCRATCH/repo"
mkdir -p "$REPO"
git init -q -b main "$REPO"
git -C "$REPO" config user.email "harness@example.invalid"
git -C "$REPO" config user.name "orch harness"
printf 'base\n' > "$REPO/base.txt"
git -C "$REPO" add base.txt
git -C "$REPO" commit -q -m "base commit"

TOPLEVEL_MAIN="$(git -C "$REPO" rev-parse --show-toplevel)"
# Pre-compute the same REPO_HASH the real script derives, for lock cleanup.
LOCK_HASH="$(printf '%s' "$TOPLEVEL_MAIN" | shasum 2>/dev/null | cut -c1-12)"
[ -n "$LOCK_HASH" ] || LOCK_HASH="$(printf '%s' "$TOPLEVEL_MAIN" | cksum | cut -d' ' -f1)"

# --- Part A: toplevel differs between main and a linked worktree ---
WT_LINK="$SCRATCH/wt-demo"
git -C "$REPO" worktree add -q -b wt-demo "$WT_LINK" main
TOPLEVEL_LINK="$(git -C "$WT_LINK" rev-parse --show-toplevel)"
if [ "$TOPLEVEL_MAIN" != "$TOPLEVEL_LINK" ]; then
  pass "show-toplevel differs: main='$TOPLEVEL_MAIN' link='$TOPLEVEL_LINK' (=> REPO=main fixed => REPO_HASH stable)"
else
  fail "show-toplevel unexpectedly identical between main and linked worktree"
fi

# --- Part B: two feature branches, each 1 commit off base ---
git -C "$REPO" branch featureA main
git -C "$REPO" branch featureB main
# Commit on featureA via a throwaway worktree, then remove the worktree (branch ref stays).
WTA="$SCRATCH/wa"
git -C "$REPO" worktree add -q "$WTA" featureA
printf 'A\n' > "$WTA/a.txt"
git -C "$WTA" add a.txt
git -C "$WTA" commit -q -m "feature A commit"
git -C "$REPO" worktree remove "$WTA"
WTB="$SCRATCH/wb"
git -C "$REPO" worktree add -q "$WTB" featureB
printf 'B\n' > "$WTB/b.txt"
git -C "$WTB" add b.txt
git -C "$WTB" commit -q -m "feature B commit"
git -C "$REPO" worktree remove "$WTB"

featA_sha="$(git -C "$REPO" rev-parse featureA)"
featB_sha="$(git -C "$REPO" rev-parse featureB)"

# --- Invoke the REAL merge-safe twice, concurrently, REPO=main toplevel ---
outA="$SCRATCH/outA.txt"
outB="$SCRATCH/outB.txt"
bash "$MERGE_SAFE" "$TOPLEVEL_MAIN" featureA main "merge featureA into main" >"$outA" 2>&1 &
pidA=$!
bash "$MERGE_SAFE" "$TOPLEVEL_MAIN" featureB main "merge featureB into main" >"$outB" 2>&1 &
pidB=$!
wait "$pidA"; rcA=$?
wait "$pidB"; rcB=$?

statusA="$(grep -E '^STATUS:' "$outA" | head -1)"
statusB="$(grep -E '^STATUS:' "$outB" | head -1)"

# Expected: both exit 0 and STATUS: OK (independent commits => neither is NOOP).
if [ "$rcA" -eq 0 ] && [ "$rcB" -eq 0 ]; then
  pass "both merge-safe invocations exited 0 (rcA=$rcA rcB=$rcB)"
else
  fail "merge-safe non-zero exit (rcA=$rcA rcB=$rcB); A='$statusA' B='$statusB'"
fi

okA=0; okB=0
case "$statusA" in *"STATUS: OK"*|*"NOOP_ALREADY_MERGED"*) okA=1;; esac
case "$statusB" in *"STATUS: OK"*|*"NOOP_ALREADY_MERGED"*) okB=1;; esac
if [ "$okA" -eq 1 ] && [ "$okB" -eq 1 ]; then
  pass "both STATUS lines OK/NOOP (A='$statusA' B='$statusB')"
else
  fail "unexpected STATUS (A='$statusA' B='$statusB')"
fi

# --- Assert: BOTH feature commits are now reachable from base (no drops) ---
git -C "$REPO" merge-base --is-ancestor "$featA_sha" main
anc_a=$?
git -C "$REPO" merge-base --is-ancestor "$featB_sha" main
anc_b=$?
if [ "$anc_a" -eq 0 ] && [ "$anc_b" -eq 0 ]; then
  pass "both feature commits landed on base with no drops (mkdir mutex serialized)"
else
  fail "commit drop detected: featureA ancestor=$anc_a featureB ancestor=$anc_b"
  printf '    main log:\n'
  git -C "$REPO" log --oneline main | sed 's/^/      /'
fi

if [ "$FAILED" -eq 0 ]; then
  printf 'RESULT: PASS (%s)\n' "$SCENARIO"
  exit 0
else
  printf 'RESULT: FAIL (%s)\n' "$SCENARIO"
  exit 1
fi
