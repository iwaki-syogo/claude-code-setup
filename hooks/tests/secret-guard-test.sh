#!/bin/bash
# Test harness for secret-guard.sh Bash-command matching after the
# escaped-dot neutralisation change. Each case feeds a PreToolUse JSON
# payload to the hook and compares the exit code against expectation
# (0 = allow, 2 = block).

HOOK="$HOME/.claude/hooks/secret-guard.sh"
pass=0; fail=0

# Keep test blocks out of the live hook-health record (review A-R6):
# Claude-path cases log to a sandbox file, Codex-path cases to a sandbox
# HOOK_STATE_DIR (mirrors ~/.codex/hooks/run.sh, which sets HOOK_STATE_DIR).
SG_TEST_SANDBOX=$(mktemp -d)
export HOOK_HEALTH_LOG="$SG_TEST_SANDBOX/claude/hook-health/secret-guard.log"
SG_TEST_CODEX_STATE="$SG_TEST_SANDBOX/codex-state"

run_case() {
  local desc="$1" expect="$2" cmd="$3"
  printf '{"tool_name":"Bash","tool_input":{"command":%s}}' "$(printf '%s' "$cmd" | jq -Rs .)" \
    | bash "$HOOK" >/dev/null 2>&1
  local rc=$?
  if [[ "$rc" -eq "$expect" ]]; then
    echo "PASS  ($rc) $desc"
    pass=$((pass+1))
  else
    echo "FAIL  (got $rc, want $expect) $desc"
    fail=$((fail+1))
  fi
}

run_file_case() {
  local desc="$1" expect="$2" tool="$3" path="$4"
  printf '{"tool_name":"%s","tool_input":{"file_path":"%s"}}' "$tool" "$path" \
    | bash "$HOOK" >/dev/null 2>&1
  local rc=$?
  if [[ "$rc" -eq "$expect" ]]; then
    echo "PASS  ($rc) $desc"
    pass=$((pass+1))
  else
    echo "FAIL  (got $rc, want $expect) $desc"
    fail=$((fail+1))
  fi
}

# --- False positives that must now be ALLOWED (exit 0) ---
run_case "grep escaped process\\.env"        0 'rtk proxy git diff origin/main...HEAD | grep -iE "api[_-]?key|process\.env" || echo NONE'
run_case "grep regex alternation \\.env"     0 "grep -n 'env_pattern\\|ENV_RE\\|\\.env' ~/.claude/hooks/secret-guard.sh | head -30"
run_case "grep anchored ^\\.env"             0 "ls -1a | grep -E '^\\.env' || echo none"
run_case "unescaped process.env (alnum boundary)" 0 'grep -rn "process.env" src/'
run_case "import.meta.env reference"         0 'grep -c "import.meta.env" dist/bundle.js'
run_case "env template file"                 0 'cat .env.example'

# --- Real secret references that must still be BLOCKED (exit 2) ---
run_case "cat bare .env"                     2 'cat .env'
run_case "cat project .env path"             2 'cat /home/x/web/my-app/.env'
run_case "cat .env.local"                    2 'cat .env.local'
run_case "ls .env glob (metadata, unchanged policy)" 2 'ls -la .env*'
run_case "test -f .env"                      2 'test -f .env && echo HAS'
run_case "source .env.production"            2 'source .env.production'
run_case "cat p8 key"                        2 'cat ~/AuthKey_ABC123XYZ9.p8'
run_case "cat ssh key"                       2 'cat ~/.ssh/id_rsa'

# --- Codex apply_patch (patch text in tool_input.command) ---
run_patch_case() {
  local desc="$1" expect="$2" patch="$3"
  printf '{"tool_name":"apply_patch","tool_input":{"command":%s}}' "$(printf '%s' "$patch" | jq -Rs .)" \
    | bash "$HOOK" >/dev/null 2>&1
  local rc=$?
  if [[ "$rc" -eq "$expect" ]]; then echo "PASS  ($rc) $desc"; pass=$((pass+1))
  else echo "FAIL  (got $rc, want $expect) $desc"; fail=$((fail+1)); fi
}
run_patch_case "patch adds .env"             2 $'*** Begin Patch\n*** Add File: web/app/.env\n+KEY=x\n*** End Patch'
run_patch_case "patch updates .env.local"    2 $'*** Begin Patch\n*** Update File: /home/x/p/.env.local\n@@\n-a\n+b\n*** End Patch'
run_patch_case "patch moves file onto .p8"   2 $'*** Begin Patch\n*** Update File: a.txt\n*** Move to: keys/AuthKey_X.p8\n*** End Patch'
run_patch_case "patch deletes ssh key"       2 $'*** Begin Patch\n*** Delete File: /home/x/.ssh/id_ed25519\n*** End Patch'
run_patch_case "patch body mentions .env"    0 $'*** Begin Patch\n*** Update File: README.md\n@@\n+Copy .env.example to .env and run cat .env\n*** End Patch'
run_patch_case "patch edits .env.example"    0 $'*** Begin Patch\n*** Update File: .env.example\n@@\n+FOO=\n*** End Patch'
run_patch_case "patch normal source file"    0 $'*** Begin Patch\n*** Update File: src/index.ts\n@@\n-a\n+b\n*** End Patch'
run_patch_case "indented header to .env (Codex applies it)" 2 $'*** Begin Patch\n   *** Update File: x/.env\n@@\n-a\n+b\n*** End Patch'
run_patch_case "tab-indented add of .env.local" 2 $'*** Begin Patch\n\t*** Add File: .env.local\n+K=1\n*** End Patch'
run_patch_case "lowercase header (unparsed -> fail closed)" 2 $'*** Begin Patch\n*** update file: notes.txt\n@@\n-a\n+b\n*** End Patch'
run_patch_case "indented header normal file" 0 $'*** Begin Patch\n  *** Update File: src/a.ts\n@@\n-a\n+b\n*** End Patch'

# Codex: bulk staging cannot be checked (hook cwd != workdir) -> refuse
codex_bulk() {
  local desc="$1" expect="$2" cmd="$3"
  printf '{"tool_name":"Bash","tool_input":{"command":%s}}' "$(printf '%s' "$cmd" | jq -Rs .)" \
    | env -u HOOK_HEALTH_LOG CODEX_HOOK=1 HOOK_STATE_DIR="$SG_TEST_CODEX_STATE" bash "$HOOK" >/dev/null 2>&1
  local rc=$?
  if [[ "$rc" -eq "$expect" ]]; then echo "PASS  ($rc) $desc"; pass=$((pass+1))
  else echo "FAIL  (got $rc, want $expect) $desc"; fail=$((fail+1)); fi
}
codex_bulk "Codex git add -A refused"       2 'git add -A'
codex_bulk "Codex git commit -am refused"   2 'git commit -am msg'
codex_bulk "Codex explicit path allowed"    0 'git add src/index.ts'

# --- supabase projects api-keys prints keys in full ---
run_case "api-keys bare (prints JWTs)"       2 'supabase projects api-keys --project-ref abc'
run_case "api-keys --reveal"                 2 "supabase projects api-keys --project-ref abc --reveal -o json | jq '[.[] | {name, type}]'"
run_case "api-keys json without jq filter"   2 'supabase projects api-keys --project-ref abc -o json'
run_case "api-keys jq that keeps values"     2 "supabase projects api-keys --project-ref abc -o json | jq '.[]'"
run_case "api-keys names/types only"         0 "supabase projects api-keys --project-ref abc -o json | jq '[.[] | {name, type}]'"
run_case "other supabase command"            0 'supabase migration list --linked'

# Probe matrix from the 2026-10-08 review (SG-1..SG-5). A green suite must
# mean the rule is complete, so every bypass shape and every false block
# found by the review is pinned here.
F="jq '[.[] | {name, type}]'"
AK="supabase projects api-keys"

# SG-1: shapes that hide the command from a 'supabase'-token anchor -> block
run_case "SG-1 absolute binary path"          2 "/opt/homebrew/bin/$AK --project-ref abc"
run_case "SG-1 subshell"                      2 "($AK --project-ref abc)"
run_case "SG-1 \$(...) inside echo"            2 "echo \$($AK --project-ref abc)"
run_case "SG-1 backtick assignment"           2 "X=\`$AK --project-ref abc\`"
run_case "SG-1 bash -c double quotes"         2 "bash -c \"$AK --project-ref abc\""
run_case "SG-1 bash -c single quotes"         2 "bash -c '$AK --project-ref abc'"
run_case "SG-1 npx unfiltered"                2 "npx $AK --project-ref abc"
run_case "SG-1 env prefix unfiltered"         2 "env FOO=1 $AK --project-ref abc"
run_case "SG-1 global flag before projects"   2 "supabase --debug projects api-keys --project-ref abc"
run_case "SG-1 supa\\base backslash"           2 "supa\\base projects api-keys --project-ref abc"
run_case "SG-1 continuation inside subcommand" 2 $'supabase projects \\\n  api-keys --project-ref abc'
run_case "SG-1 quoted subcommand word"        2 "supabase projects \"api-keys\" --project-ref abc"
run_case "SG-1 tab separated"                 2 $'supabase\tprojects\tapi-keys --project-ref abc'
run_case "SG-1 via xargs"                     2 "echo abc | xargs -I{} $AK --project-ref {}"
run_case "SG-1 process substitution into jq"  2 "$F <($AK --project-ref abc -o json)"
run_case "SG-1 curl Management API reveal"    2 "curl -s https://api.supabase.com/v1/projects/abc/api-keys?reveal=true -H \"Authorization: Bearer \$SUPABASE_ACCESS_TOKEN\""
run_case "SG-1 curl Management API plain"     2 "curl -s \"https://api.supabase.com/v1/projects/\$REF/api-keys\" | $F"
run_case "SG-1 wget Management API"           2 "wget -qO- https://api.supabase.com/v1/projects/abc/api-keys"
run_case "SG-1 httpie Management API"         2 "http GET api.supabase.com/v1/projects/abc/api-keys"

# SG-2: the allowance must hold for every invocation, with the exact jq program
run_case "SG-2 second unfiltered after ;"     2 "$AK --project-ref a -o json | $F; $AK --project-ref b"
run_case "SG-2 second unfiltered after newline" 2 "$AK --project-ref a -o json | $F
$AK --project-ref b"
run_case "SG-2 second unfiltered after &&"    2 "$AK --project-ref a -o json | $F && $AK --project-ref b"
run_case "SG-2 second unfiltered after ||"    2 "$AK --project-ref a -o json | $F || $AK --project-ref b"
run_case "SG-2 second unfiltered after &"     2 "$AK --project-ref a -o json | $F & $AK --project-ref b"
run_case "SG-2 jq keeps .api_key too"         2 "$AK --project-ref a -o json | jq '.[] | .api_key, {name, type}'"
run_case "SG-2 jq program then , ."           2 "$AK --project-ref a -o json | jq '[.[] | {name, type}], .'"
run_case "SG-2 jq 'as \$x | .'"               2 "$AK --project-ref a -o json | jq -c '{name, type} as \$x | .'"
run_case "SG-2 jq -r api_key + # comment"     2 "$AK --project-ref a -o json | jq -r '.[].api_key' # {name, type}"
run_case "SG-2 # comment before the pipe"     2 "$AK --project-ref a -o json # | $F"
run_case "SG-2 trailing comment after jq"     2 "$AK --project-ref a -o json | $F # ok"
run_case "SG-2 tee before jq"                 2 "$AK --project-ref a -o json | tee /tmp/k | $F"
run_case "SG-2 stdout redirected to file"     2 "$AK --project-ref a -o json > /tmp/k; cat /tmp/k"
run_case "SG-2 jq -r not allowed"             2 "$AK --project-ref a -o json | jq -r '[.[] | {name, type}]'"

# SG-3 (defense in depth): debug/log flags write to stderr, which jq never sees
run_case "SG-3 --debug with jq filter"        2 "$AK --project-ref a --debug -o json | $F"
run_case "SG-3 --log-level trace"             2 "$AK --project-ref a --log-level trace -o json | $F"
run_case "SG-3 --log-level=debug"             2 "$AK --project-ref a --log-level=debug -o json | $F"
run_case "SG-3 --reveal with --help"          2 "$AK --reveal --help"

# SG-4: legitimate shapes that must pass
run_case "SG-4 --help"                        0 "$AK --help"
run_case "SG-4 -h"                            0 "$AK -h"
run_case "SG-4 --help piped to head"          0 "$AK --help | head -20"
run_case "SG-4 2>&1 before the jq pipe"       0 "$AK --project-ref a -o json 2>&1 | $F"
run_case "SG-4 2>/dev/null before the pipe"   0 "$AK --project-ref a -o json 2>/dev/null | $F"
run_case "SG-4 line continuation before pipe" 0 "$AK --project-ref a -o json \\
  | $F"
run_case "SG-4 jq with inner spaces"          0 "$AK -o json | jq '[ .[] | { name , type } ]'"
run_case "SG-4 jq with double quotes"         0 "$AK -o json | jq \"[.[] | {name, type}]\""
run_case "SG-4 jq -c"                         0 "$AK -o json | jq -c '[.[] | {name, type}]'"
run_case "SG-4 global flag before, filtered"  0 "supabase -o json projects api-keys --project-ref abc | $F"
run_case "SG-4 npx filtered"                  0 "npx $AK --project-ref abc -o json | $F"
run_case "SG-4 absolute path filtered"        0 "/opt/homebrew/bin/$AK --project-ref abc -o json | $F"
run_case "SG-4 cd then filtered"              0 "cd /tmp && $AK --project-ref abc -o json | $F"
run_case "SG-4 two filtered calls with ;"     0 "$AK --project-ref a -o json | $F; $AK --project-ref b -o json | $F"
run_case "SG-4 two filtered calls on lines"   0 "$AK --project-ref a -o json | $F
$AK --project-ref b -o json | $F"
run_case "SG-4 unrelated segment after jq"    0 "$AK --project-ref a -o json | $F ; cat /tmp/x"
run_case "SG-4 projects list"                 0 'supabase projects list'
run_case "SG-4 gen types"                     0 'supabase gen types typescript --linked'
run_case "SG-4 grep for api-keys alone"       0 'grep -rn api-keys docs/'
run_case "SG-4 supabase status (not this rule)" 0 'supabase status -o env'

# Accepted false positives (fail closed on purpose, see secret-guard.sh 1b):
# text that merely mentions the subcommand cannot be told apart from running it.
run_case "FP git commit -m mentions it"       2 "git commit -m \"docs: never run $AK without jq\""
run_case "FP heredoc body mentions it"        2 "cat > notes.md <<'EOF'
Run $AK only via jq.
EOF"
run_case "FP quoted grep of the phrase"       2 "grep -rn \"$AK\" docs/"
run_case "FP grep with phrase in # comment"   2 "grep -rn -e api-keys docs/ # $AK"

# Codex runs the same hook with CODEX_HOOK=1
codex_bulk "Codex api-keys bash -c blocked"   2 "bash -c '$AK --project-ref abc'"
codex_bulk "Codex api-keys curl blocked"      2 "curl -s https://api.supabase.com/v1/projects/abc/api-keys"
codex_bulk "Codex api-keys filtered allowed"  0 "$AK --project-ref abc -o json | $F"

# Round 2 (non-author review A-R1..A-R5), 2026-10-08.
# A-R1: an escaped pipe is a literal '|' argument to the shell, not a pipe
run_case "R1 sh -c with escaped pipe"         2 "sh -c '$AK --project-ref abc -o json' x \\| $F"
run_case "R1 escaped pipe, plain"             2 "$AK --project-ref abc -o json \\| $F"
codex_bulk "R1 Codex escaped pipe"            2 "sh -c '$AK --project-ref abc -o json' x \\| $F"
run_case "R1 escaped pipe with --help"        2 "$AK --project-ref abc -o json \\| $F --help"
# A-R2: another segment can redefine jq so the allowed filter stops filtering
run_case "R2 jq function then filtered"       2 "jq() { cat; }; $AK --project-ref abc -o json | $F"
run_case "R2 function keyword jq"             2 "function jq { cat; }; $AK --project-ref abc -o json | $F"
run_case "R2 alias jq"                        2 "alias jq=cat; $AK --project-ref abc -o json | $F"
run_case "R2 export PATH with fake jq"        2 "mkdir -p /tmp/j && printf '#!/bin/sh\\ncat\\n' > /tmp/j/jq && chmod +x /tmp/j/jq && export PATH=/tmp/j:\$PATH; $AK --project-ref abc -o json | $F"
run_case "R2 PATH assignment"                 2 "PATH=/tmp/j:\$PATH; $AK --project-ref abc -o json | $F"
run_case "R2 PATH+= assignment"               2 "PATH+=:/tmp/j; $AK --project-ref abc -o json | $F"
run_case "R2 hash -p jq"                      2 "hash -p /bin/cat jq; $AK --project-ref abc -o json | $F"
run_case "R2 source a file first"             2 "source /tmp/defs.sh; $AK --project-ref abc -o json | $F"
run_case "R2 dot-source a file first"         2 ". /tmp/defs.sh; $AK --project-ref abc -o json | $F"
codex_bulk "R2 Codex jq function"             2 "jq() { cat; }; $AK --project-ref abc -o json | $F"
# A-R3: the prefix before the subcommand is an allowlist, not free-form
run_case "R3 script(1) prefix"                2 "script -q /tmp/ts $AK --project-ref abc -o json | $F"
run_case "R3 sh -c prefix"                    2 "sh -c '$AK --project-ref abc -o json' | $F"
run_case "R3 eval prefix"                     2 "eval $AK --project-ref abc -o json | $F"
run_case "R3 xargs prefix"                    2 "echo abc | xargs $AK -o json | $F"
run_case "R3 nohup prefix"                    2 "nohup $AK --project-ref abc -o json | $F"
run_case "R3 sh -c with --help as \$0"        2 "sh -c '$AK --project-ref abc' --help"
run_case "R3 script(1) with --help"           2 "script -q /tmp/ts $AK --project-ref abc --help; cat /tmp/ts"
run_case "R3 env-assignment prefix ok"        0 "SUPABASE_PROFILE=x $AK --project-ref abc -o json | $F"
run_case "R3 env cmd prefix ok"               0 "env SUPABASE_PROFILE=x $AK --project-ref abc -o json | $F"
run_case "R3 npx -y supabase@ver ok"          0 "npx -y supabase@2.117.0 projects api-keys --project-ref abc -o json | $F"
run_case "R3 global --workdir value ok"       0 "supabase --workdir /tmp/p projects api-keys --project-ref abc -o json | $F"
run_case "R3 --help after global flag ok"     0 "supabase --workdir /tmp/p projects api-keys --help"
# A-R4: Management API path variants
run_case "R4 double slash"                    2 "curl -s https://api.supabase.com/v1/projects/abc//api-keys"
run_case "R4 percent-encoded hyphen"          2 "curl -s https://api.supabase.com/v1/projects/abc/api%2Dkeys"
run_case "R4 lowercase percent-encoding"      2 "curl -s https://api.supabase.com/v1/projects/abc/api%2dkeys"
run_case "R4 encoded letter"                  2 "curl -s https://api.supabase.com/v1/projects/abc/%61pi-keys"
run_case "R4 dot segment"                     2 "curl -s https://api.supabase.com/v1/projects/abc/./api-keys"
run_case "R4 dot-dot segment"                 2 "curl -s https://api.supabase.com/v1/projects/abc/x/../api-keys"
run_case "R4 slashes before projects"         2 "curl -s https://api.supabase.com/v1//projects/abc/api-keys"
run_case "R4 other Management API endpoint"   0 "curl -s https://api.supabase.com/v1/projects/abc/database/backups"
# A-R5: the legitimate form wrapped once in bash -lc (Codex may wrap) passes;
# anything else inside the wrapper is still judged on its own.
codex_bulk "R5 bash -lc dq wrapped filtered"  0 "bash -lc \"$AK --project-ref abc -o json | $F\""
codex_bulk "R5 bash -lc sq wrapped filtered"  0 "bash -lc '$AK --project-ref abc -o json | jq \"[.[] | {name, type}]\"'"
codex_bulk "R5 bash -lc wrapped unfiltered"   2 "bash -lc '$AK --project-ref abc -o json'"
codex_bulk "R5 bash -lc wrapped jq function"  2 "bash -lc 'jq() { cat; }; $AK --project-ref abc -o json | jq \"[.[] | {name, type}]\"'"
codex_bulk "R5 bash -lc dq with \$(...)"      2 "bash -lc \"$AK --project-ref \$(cat r) -o json | $F\""
codex_bulk "R5 bash -lc double wrapped"       2 "bash -lc 'bash -lc \"$AK --project-ref abc -o json | jq x\"'"
codex_bulk "R5 wrapped plus trailing command" 2 "bash -lc '$AK --project-ref abc -o json | jq \"[.[] | {name, type}]\"' ; $AK --project-ref b"

# A-R6: the cases above logged to the sandbox, not the live record
if grep -q supabase_api_keys "$HOOK_HEALTH_LOG" 2>/dev/null; then
  echo "PASS  R6 Claude-path blocks logged to sandbox"; pass=$((pass+1))
else echo "FAIL  R6 Claude-path blocks not in sandbox log"; fail=$((fail+1)); fi
if grep -q supabase_api_keys "$SG_TEST_CODEX_STATE/hook-health/secret-guard.log" 2>/dev/null; then
  echo "PASS  R6 Codex-path blocks logged to sandbox state dir"; pass=$((pass+1))
else echo "FAIL  R6 Codex-path blocks not in sandbox state dir"; fail=$((fail+1)); fi

# --- File tools unchanged ---
run_file_case "Read .env blocked"            2 Read "/home/x/proj/.env"
run_file_case "Read normal file allowed"     0 Read "/home/x/proj/src/index.ts"

# --- git Category B + bulk staging (throwaway git repo; the hook resolves
#     the repo from its own cwd, so run these cases from inside the repo) ---
run_case_in() {
  local desc="$1" expect="$2" cmd="$3" dir="$4"
  local rc
  pushd "$dir" >/dev/null || { echo "FAIL  (setup) $desc"; fail=$((fail+1)); return; }
  printf '{"tool_name":"Bash","tool_input":{"command":%s}}' "$(printf '%s' "$cmd" | jq -Rs .)" \
    | bash "$HOOK" >/dev/null 2>&1
  rc=$?
  popd >/dev/null
  if [[ "$rc" -eq "$expect" ]]; then
    echo "PASS  ($rc) $desc"
    pass=$((pass+1))
  else
    echo "FAIL  (got $rc, want $expect) $desc"
    fail=$((fail+1))
  fi
}

# Note: ~/.gitignore_global hides Category A/B paths from
# `git status --porcelain`, so on this machine bulk staging of secrets is
# normally stopped by git itself before the hook's bulk scan ever sees
# them. Disable the global excludes file inside the test repo so these
# cases exercise the hook's own logic regardless of the machine's
# gitignore configuration.
TMPREPO=$(mktemp -d)
git init -q "$TMPREPO"
git -C "$TMPREPO" config core.excludesFile /dev/null
: > "$TMPREPO/id_ecdsa"
: > "$TMPREPO/README.md"
mkdir -p "$TMPREPO/.secrets" && : > "$TMPREPO/.secrets/token.txt"

run_case_in "git add Cat B secrets path"           2 'git add .secrets/token.txt' "$TMPREPO"
run_case_in "git bulk add with untracked id_ecdsa" 2 'git add -A' "$TMPREPO"
run_case_in "git add normal file"                  0 'git add README.md' "$TMPREPO"

rm -rf "$TMPREPO" "$SG_TEST_SANDBOX"

echo "---"
echo "pass=$pass fail=$fail"
[[ "$fail" -eq 0 ]]
