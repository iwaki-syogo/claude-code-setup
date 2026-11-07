#!/usr/bin/env bash
# 04-resume-resolution.sh
# Scenario 4 (pseudo-harness scenario 4): resume tree resolution.
#   Reproduce the resume tree-selection logic in a minimal shell function and prove
#   it selects by status.json.worktree_dir (NOT by HEAD matching):
#     - worktree_dir non-null  -> select that path (a linked worktree)
#     - worktree_dir null      -> select toplevel (in-place / main)
#   Two status.json where worktree_dir and HEAD DIVERGE (HEAD=base) are the input;
#   HEAD-based matching would wrongly pick main, so this pins the correct behavior.
# Self-contained: scratch dir (+ a real linked worktree for realism). ~/.claude and
#   real projects untouched.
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

SCENARIO="04 resume-resolution"
FAILED=0
pass() { printf '  [PASS] %s\n' "$1"; }
fail() { printf '  [FAIL] %s\n' "$1"; FAILED=1; }

SCRATCH="$(mktemp -d "${TMPDIR:-/tmp}/orch-wt-04.XXXXXX")"
cleanup() { rm -rf "$SCRATCH" 2>/dev/null || true; }
trap cleanup EXIT

printf '=== Scenario %s ===\n' "$SCENARIO"

# --- Minimal reproduction of the resume tree-selection logic ---
# Reads status.json.worktree_dir; null/empty => toplevel (main, in-place), else the
# worktree_dir value. NEVER consults HEAD (the plan's [10] fix: HEAD 一致判定を廃止).
select_tree() {
  local status_file="$1" toplevel="$2" wd
  wd="$(jq -r '.worktree_dir // "null"' "$status_file")"
  if [ "$wd" = "null" ] || [ -z "$wd" ]; then
    printf '%s\n' "$toplevel"
  else
    printf '%s\n' "$wd"
  fi
}

# Real scratch repo so `toplevel` is genuine, plus a real linked worktree.
REPO="$SCRATCH/repo"
mkdir -p "$REPO"
git init -q -b main "$REPO"
git -C "$REPO" config user.email "harness@example.invalid"
git -C "$REPO" config user.name "orch harness"
printf 'base\n' > "$REPO/file.txt"
git -C "$REPO" add file.txt
git -C "$REPO" commit -q -m "base commit"
TOPLEVEL="$(git -C "$REPO" rev-parse --show-toplevel)"
BASE_SHA="$(git -C "$REPO" rev-parse HEAD)"

W_ORCH="$SCRATCH/w_orch"
git -C "$REPO" worktree add -q -b feature "$W_ORCH" main

# status_A: worktree_dir = linked worktree, HEAD = base (DIVERGES from worktree tip).
# HEAD-based matching would pick main; correct answer is the worktree_dir path.
cat > "$SCRATCH/status_A.json" <<JSON
{
  "phase": "ready",
  "feature_branch": "feature",
  "worktree_dir": "$W_ORCH",
  "head": "$BASE_SHA"
}
JSON

# status_B: worktree_dir = null (in-place / git-non-operation), HEAD = base.
cat > "$SCRATCH/status_B.json" <<JSON
{
  "phase": "ready",
  "feature_branch": null,
  "worktree_dir": null,
  "head": "$BASE_SHA"
}
JSON

# --- Assert A: expected exit 0, output == worktree_dir ($W_ORCH), NOT toplevel ---
got_a="$(select_tree "$SCRATCH/status_A.json" "$TOPLEVEL")"
if [ "$got_a" = "$W_ORCH" ]; then
  pass "status_A -> worktree_dir selected ('$got_a'), NOT HEAD-based main"
else
  fail "status_A expected worktree_dir '$W_ORCH', got '$got_a'"
fi
if [ "$got_a" != "$TOPLEVEL" ]; then
  pass "status_A did NOT fall back to toplevel despite HEAD==base"
else
  fail "status_A wrongly selected toplevel (HEAD-matching regression)"
fi

# --- Assert B: expected exit 0, output == toplevel (in-place) ---
got_b="$(select_tree "$SCRATCH/status_B.json" "$TOPLEVEL")"
if [ "$got_b" = "$TOPLEVEL" ]; then
  pass "status_B (worktree_dir=null) -> toplevel selected ('$got_b') = in-place"
else
  fail "status_B expected toplevel '$TOPLEVEL', got '$got_b'"
fi

if [ "$FAILED" -eq 0 ]; then
  printf 'RESULT: PASS (%s)\n' "$SCENARIO"
  exit 0
else
  printf 'RESULT: FAIL (%s)\n' "$SCENARIO"
  exit 1
fi
