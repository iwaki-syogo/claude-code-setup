#!/bin/bash
# Test harness for recursive-search-env-guard.sh.
# Builds a throwaway tree (a fake repo root with .env.local, a clean src/, a
# template-only dir, a nested monorepo env file) and feeds PreToolUse payloads
# to the hook. Expected exit: 0 = allow, 2 = block.
# Nothing here reads a real env file: the fixture values are dummies.

HOOK="$HOME/.claude/hooks/recursive-search-env-guard.sh"
T="$(mktemp -d "${TMPDIR:-/tmp}/rseg-test.XXXXXX")"
trap 'rm -rf "$T"' EXIT
export HOOK_HEALTH_LOG="$T/health.log"

mkdir -p "$T/repo/src/lib" "$T/repo/tmpl" "$T/repo/apps/web" "$T/repo/node_modules/pkg" "$T/clean/a/b"
printf 'SECRET=dummy\n' > "$T/repo/.env.local"
printf 'x\n' > "$T/repo/src/lib/a.ts"
printf 'KEY=\n' > "$T/repo/tmpl/.env.example"
printf 'SECRET=dummy\n' > "$T/repo/apps/web/.env"
printf 'SECRET=dummy\n' > "$T/repo/node_modules/pkg/.env"
printf 'x\n' > "$T/clean/a/b/c.md"
mkdir -p "$T/tmplonly"; printf 'KEY=\n' > "$T/tmplonly/.env.example"
mkdir -p "$T/nm/node_modules/pkg" "$T/nm/src"; printf 'SECRET=dummy\n' > "$T/nm/node_modules/pkg/.env"; printf 'x\n' > "$T/nm/src/a.ts"
mkdir -p "$T/nested/web";printf 'SECRET=dummy\n' > "$T/nested/web/.env"

pass=0; fail=0
run_case() {
  local desc="$1" expect="$2" cwd="$3" cmd="$4"
  printf '{"tool_name":"Bash","cwd":%s,"tool_input":{"command":%s}}' \
    "$(printf '%s' "$cwd" | jq -Rs .)" "$(printf '%s' "$cmd" | jq -Rs .)" \
    | bash "$HOOK" >/dev/null 2>"$T/stderr"
  local rc=$?
  if [[ "$rc" -eq "$expect" ]]; then
    echo "PASS  ($rc) $desc"; pass=$((pass+1))
  else
    echo "FAIL  (got $rc, want $expect) $desc"; sed 's/^/      /' "$T/stderr"; fail=$((fail+1))
  fi
}

R="$T/repo"
# --- the typical shape
run_case "typical: grep -rn KEY over repo root" 2 "$R" "grep -rn 'SOME_API_KEY' ."
run_case "typical: absolute root path" 2 "/" "/usr/bin/grep -rn 'X' $R"
run_case "grep -r with no path defaults to cwd" 2 "$R" "grep -r X"
run_case "grep -R cluster -lRn" 2 "$R" "grep -lRn X $R"
run_case "grep --recursive long form" 2 "$R" "grep --recursive X ."
run_case "grep -d recurse" 2 "$R" "grep -d recurse X ."
run_case "egrep -r" 2 "$R" "egrep -r X ."
run_case "rtk proxy grep -r" 2 "$R" "rtk proxy grep -r X ."
run_case "inside a pipeline after cd &&" 2 "$R" "cd $R && grep -rn X . | head"
run_case "inside \$( )" 2 "$R" "echo \$(grep -rl X .)"
run_case "nested monorepo env file" 2 "$T" "grep -rn X nested"
run_case "git grep --no-index" 2 "$R" "git grep --no-index X"
# --- exclusions and safe narrowing
run_case "grep --exclude='.env*' excludes .env.local and apps/web/.env" 0 "$R" "grep -rn --exclude='.env*' X ."
run_case "grep --exclude=.env* only matches basenames .env.*, but .env itself too" 0 "$R" "grep -rn --exclude=.env --exclude='.env.*' X ."
run_case "grep --include='*.ts' only searches ts" 0 "$R" "grep -rn --include='*.ts' X ."
run_case "grep --exclude-dir=apps plus --exclude for root still needed" 2 "$R" "grep -rn --exclude-dir=apps X ."
run_case "grep -r over src only" 0 "$R" "grep -rn X src"
run_case "grep -r over template-only dir" 0 "$T" "grep -rn X tmplonly"
run_case "a node_modules dir BELOW the root is not walked (deliberate: size; third-party env files)" 0 "$T" "grep -rn X nm"
run_case "but a root that IS inside node_modules is still checked" 2 "$R" "grep -rn X node_modules/pkg/.."
run_case "non-recursive grep on a file" 0 "$R" "grep -n X src/lib/a.ts"
run_case "grep -e pattern with explicit clean path" 0 "$R" "grep -r -e X src"
run_case "nonexistent path" 0 "$R" "grep -rn X does-not-exist"
# --- rg / ag
run_case "rg default skips hidden" 0 "$R" "rg X ."
run_case "rg --hidden" 2 "$R" "rg --hidden X ."
run_case "rg -uu" 2 "$R" "rg -uu X ."
run_case "rg -u -u" 2 "$R" "rg -u -u X"
run_case "rg -u (no-ignore only) still skips hidden" 0 "$R" "rg -u X ."
run_case "rg --hidden -g '!.env*'" 0 "$R" "rg --hidden -g '!.env*' X ."
run_case "rg --hidden -g '*.ts'" 0 "$R" "rg --hidden -g '*.ts' X ."
run_case "ag --hidden" 2 "$R" "ag --hidden X ."
# --- find
run_case "find -exec grep" 2 "$R" "find . -type f -exec grep -l X {} +"
run_case "find | xargs cat" 2 "$R" "find . -type f | xargs cat"
run_case "find ! -name '.env*' -exec grep" 0 "$R" "find . -type f ! -name '.env*' -exec grep -l X {} +"
run_case "find -name '*.ts' -exec grep" 0 "$R" "find . -name '*.ts' -exec grep -l X {} +"
run_case "find listing only (no reader)" 0 "$R" "find . -name '*.ts'"
# --- cannot evaluate -> block
run_case "variable root path" 2 "$R" "grep -rn X \"\$D\""
run_case "unbalanced quote" 2 "$R" "grep -rn 'X ."
run_case "tree deeper than limit" 2 "$T" "grep -rn --exclude='.env*' X /usr/share/doc/../../.."
# --- unrelated commands
run_case "ls" 0 "$R" "ls -la"
run_case "word containing ag (stage) is not ag" 0 "$R" "git add -p src/stage.ts"
run_case "npx vitest" 0 "$R" "npx vitest run src/lib"

printf '{"tool_name":"Bash","tool_input":' | bash "$HOOK" >/dev/null 2>&1
rc=$?
if [[ $rc -eq 0 ]]; then
  echo "PASS  ($rc) truncated payload with no search word is allowed by the pre-filter"; pass=$((pass+1))
else
  echo "FAIL  (got $rc, want 0) truncated payload with no search word"; fail=$((fail+1))
fi
printf '{"tool_name":"Bash","tool_input":{"command":"grep -rn X .' | bash "$HOOK" >/dev/null 2>&1
rc=$?
if [[ $rc -eq 2 ]]; then
  echo "PASS  ($rc) truncated payload that mentions grep cannot be evaluated -> block"; pass=$((pass+1))
else
  echo "FAIL  (got $rc, want 2) truncated payload that mentions grep"; fail=$((fail+1))
fi

echo "---"
echo "pass=$pass fail=$fail"
[[ $fail -eq 0 ]]
