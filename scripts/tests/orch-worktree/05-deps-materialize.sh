#!/usr/bin/env bash
# 05-deps-materialize.sh
# Scenario 5 (pseudo-harness scenario 5): deps materialization + blocked transition.
#   - After `git worktree add`, assert node_modules is absent (freshly added tree).
#   - Unit-assert the lockfile -> package-manager selection function:
#       bun.lockb          -> bun install
#       pnpm-lock.yaml     -> pnpm i --frozen-lockfile
#       yarn.lock          -> yarn --frozen-lockfile
#       package-lock.json  -> npm ci
#       (no lockfile)      -> npm install
#   - Simulate a failing deps command (`false`) -> function returns `blocked`;
#     a succeeding command (`true`) -> returns `ready`.
#   NO real npm install / Next16 build is executed (mechanism reproduction only).
# Self-contained: scratch git repo + temp dirs only. ~/.claude and real projects untouched.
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

SCENARIO="05 deps-materialize"
FAILED=0
pass() { printf '  [PASS] %s\n' "$1"; }
fail() { printf '  [FAIL] %s\n' "$1"; FAILED=1; }

SCRATCH="$(mktemp -d "${TMPDIR:-/tmp}/orch-wt-05.XXXXXX")"
cleanup() { rm -rf "$SCRATCH" 2>/dev/null || true; }
trap cleanup EXIT

printf '=== Scenario %s ===\n' "$SCENARIO"

# --- lockfile -> pkg mgr selection (lockfile precedence order) ---
select_pkg_cmd() {
  local dir="$1"
  if   [ -f "$dir/bun.lockb" ];         then printf 'bun install\n'
  elif [ -f "$dir/pnpm-lock.yaml" ];    then printf 'pnpm i --frozen-lockfile\n'
  elif [ -f "$dir/yarn.lock" ];         then printf 'yarn --frozen-lockfile\n'
  elif [ -f "$dir/package-lock.json" ]; then printf 'npm ci\n'
  else                                       printf 'npm install\n'
  fi
}

# --- deps materialization with blocked-on-failure transition ---
# Returns 'ready' on success, 'blocked' on non-zero deps command (plan: deps 失敗は blocked).
materialize_deps() {
  local wt="$1" deps_cmd="$2"
  if ( cd "$wt" && eval "$deps_cmd" ) >/dev/null 2>&1; then
    printf 'ready\n'
  else
    printf 'blocked\n'
  fi
}

# --- Scratch repo + committed dummy package.json + committed lockfile ---
REPO="$SCRATCH/repo"
mkdir -p "$REPO"
git init -q -b main "$REPO"
git -C "$REPO" config user.email "harness@example.invalid"
git -C "$REPO" config user.name "orch harness"
printf '{ "name": "dummy", "private": true }\n' > "$REPO/package.json"
printf '{}\n' > "$REPO/package-lock.json"
git -C "$REPO" add package.json package-lock.json
git -C "$REPO" commit -q -m "dummy node project"

# --- Assert: freshly added worktree has no node_modules ---
WT="$SCRATCH/wt"
git -C "$REPO" worktree add -q -b feature "$WT" main
if [ ! -e "$WT/node_modules" ]; then
  pass "node_modules absent immediately after worktree add (deps not yet materialized)"
else
  fail "node_modules unexpectedly present in fresh worktree"
fi

# --- Unit-assert lockfile -> pkg mgr selection (one lockfile per temp dir) ---
assert_pkg() {
  local d="$SCRATCH/lf-$1" expect="$2" lockfile="$3"
  mkdir -p "$d"
  printf '{}\n' > "$d/package.json"
  [ -n "$lockfile" ] && printf 'x\n' > "$d/$lockfile"
  local got; got="$(select_pkg_cmd "$d")"
  if [ "$got" = "$expect" ]; then
    pass "lockfile='${lockfile:-<none>}' -> '$got'"
  else
    fail "lockfile='${lockfile:-<none>}' expected '$expect', got '$got'"
  fi
}
assert_pkg bun  "bun install"               "bun.lockb"
assert_pkg pnpm "pnpm i --frozen-lockfile"  "pnpm-lock.yaml"
assert_pkg yarn "yarn --frozen-lockfile"    "yarn.lock"
assert_pkg npm  "npm ci"                     "package-lock.json"
assert_pkg none "npm install"                ""

# --- Assert: deps failure -> blocked; success -> ready ---
# `false` models a failed `npm ci`; expected transition -> 'blocked' (no build/test).
got="$(materialize_deps "$WT" "false")"
if [ "$got" = "blocked" ]; then
  pass "failing deps command -> 'blocked' (build/test skipped)"
else
  fail "failing deps command expected 'blocked', got '$got'"
fi
# `true` models a successful install; expected transition -> 'ready'.
got="$(materialize_deps "$WT" "true")"
if [ "$got" = "ready" ]; then
  pass "succeeding deps command -> 'ready'"
else
  fail "succeeding deps command expected 'ready', got '$got'"
fi

if [ "$FAILED" -eq 0 ]; then
  printf 'RESULT: PASS (%s)\n' "$SCENARIO"
  exit 0
else
  printf 'RESULT: FAIL (%s)\n' "$SCENARIO"
  exit 1
fi
